"""Boot-scoped sessions, bounded asynchronous persistence and journal ingestion."""
from __future__ import annotations

import argparse
import asyncio
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import logging
import math
import os
from pathlib import Path
import queue
import re
import shutil
import sqlite3
import sys
import threading
import time

TOTAL_BYTES = 2*1024**3
JOURNAL_BYTES = 512*1024**2
ARCHIVE_BYTES = TOTAL_BYTES-JOURNAL_BYTES
RETENTION_DAYS = 14
MODULES = ("control", "camera", "console", "update", "kernel", "network", "storage", "system")
UNITS = {"rcom-control.service":"control", "rcom-camera.service":"camera",
         "rcom-console.service":"console", "rcom-update.service":"update",
         "NetworkManager.service":"network", "udisks2.service":"storage", "systemd-udevd.service":"system"}
SECRET = re.compile(r"password|passwd|secret|token|credential|authorization|psk", re.I)


def clean(value):
    if isinstance(value, dict):
        protected=any(SECRET.search(str(value.get(key,""))) for key in ("key","name"))
        return {str(k): "[redacted]" if SECRET.search(str(k)) or (protected and k=="value") else clean(v) for k,v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value[:100]]
    if isinstance(value, str):
        return re.sub(r"(?i)((?:password|passwd|secret|token|psk)\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|\S+)", r"\1[redacted]", value)[:8000]
    return value if value is None or type(value) in (bool,int,float) else str(value)[:1000]


def stamp(seconds):
    return datetime.fromtimestamp(seconds,timezone.utc).isoformat(timespec="milliseconds")


def boot_identity():
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip().replace("-", "")
    except OSError:
        # Development hosts retain a stable identity across control restarts.
        import subprocess
        try:
            value=subprocess.check_output(["sysctl","-n","kern.boottime"],text=True)
            seconds=re.search(r"sec = (\d+)",value).group(1)
            return "dev-"+seconds
        except (OSError,ValueError,AttributeError,subprocess.CalledProcessError):
            return "dev-"+str(round((time.time()-time.monotonic())/60))


def boot_started():
    try:
        return float(next(line.split()[1] for line in Path("/proc/stat").read_text().splitlines() if line.startswith("btime ")))
    except (OSError,ValueError,StopIteration):
        return time.time()-time.monotonic()


class Sessions:
    actions={"sessions_query", "session_event", "sessions_export"}

    def __init__(self, directory, controller=None, *, boot_id=None, max_bytes=ARCHIVE_BYTES, days=RETENTION_DAYS):
        self.directory=Path(directory)
        self.directory.mkdir(parents=True,exist_ok=True,mode=0o700)
        self.path=self.directory/"sessions.sqlite3"
        self.controller=controller
        self.session_id=boot_id or boot_identity()
        self.max_bytes=max_bytes
        self.days=days
        self.queue=queue.Queue(maxsize=4096)
        self.stopping=threading.Event()
        self.dropped=0
        self.error=""
        self.settings=None
        self.secrets=deque(maxlen=50)
        self.journal_status="Checking system journal…"
        self.journal_cursor=""
        self.task=None
        self.export_task=None
        self.generation=0
        self.filters=dict(sessionId=self.session_id,module="all",level="all",text="",before=0)
        self.state=dict(available=True,busy=False,error="",journalStatus=self.journal_status,currentId=self.session_id,
            current={},history=[],entries=[],selectedId=self.session_id,hasMore=False,olderBefore=0,
            modules=list(MODULES),retentionDays=days,limitBytes=TOTAL_BYTES,archiveLimitBytes=max_bytes,usedBytes=0,dropped=0)
        with self.connect() as db:
            db.execute("PRAGMA auto_vacuum=FULL")
            db.executescript('''
                CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,started REAL,lastSeen REAL,ended REAL,state TEXT);
                CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,session TEXT,at REAL,module TEXT,level TEXT,kind TEXT,message TEXT,data TEXT,cursor TEXT UNIQUE);
                CREATE INDEX IF NOT EXISTS events_session ON events(session,id);
                CREATE INDEX IF NOT EXISTS events_module ON events(session,module,id);
                CREATE INDEX IF NOT EXISTS events_retention ON events(at,id);
                CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT);
            ''')
            self.prune(db)
            now=time.time()
            db.execute("UPDATE sessions SET state='interrupted',ended=lastSeen WHERE id<>? AND ended IS NULL",(self.session_id,))
            db.execute("INSERT OR IGNORE INTO sessions VALUES(?,?,?,NULL,'active')",(self.session_id,boot_started(),now))
            db.execute("UPDATE sessions SET state='active',ended=NULL WHERE id=?",(self.session_id,))
            result=db.execute("SELECT value FROM meta WHERE key='cursor'").fetchone()
            self.journal_cursor=result[0] if result else ""
        self.thread=threading.Thread(target=self.write_loop,name="session-writer",daemon=True)
        self.thread.start()
        self.add("control","info","lifecycle","Control service attached to boot session")
        self.handler=SessionHandler(self)
        logging.getLogger().addHandler(self.handler)
        if controller:
            controller.audit_sink=self.add

    @contextmanager
    def connect(self,readonly=False):
        db=sqlite3.connect(self.path.resolve().as_uri()+"?mode=ro",uri=True,timeout=5) if readonly else sqlite3.connect(self.path,timeout=5)
        try:
            db.execute("PRAGMA busy_timeout=5000")
            if not readonly:
                db.execute("PRAGMA journal_mode=TRUNCATE")
                db.execute("PRAGMA synchronous=FULL")
                db.execute("PRAGMA max_page_count="+str(max(32,self.max_bytes//4096)))
            yield db
            db.commit()
        finally:
            db.close()

    def add(self,module,level,kind,message,data=None,*,at=None,session=None,cursor=None):
        def remember(value):
            if isinstance(value,dict):
                for key,item in value.items():
                    if SECRET.search(str(key)) and isinstance(item,str) and item:
                        if item not in self.secrets: self.secrets.append(item)
                    else: remember(item)
            elif isinstance(value,list):
                for item in value[:100]: remember(item)
        remember(data)
        text=clean(str(message))
        secrets=list(self.secrets)
        def redact(value):
            if isinstance(value,dict): return {k:redact(v) for k,v in value.items()}
            if isinstance(value,list): return [redact(v) for v in value]
            if isinstance(value,str):
                for secret in secrets: value=value.replace(secret,"[redacted]")
            return value
        text=redact(text)
        payload=json.dumps(redact(clean(data or {})),allow_nan=False,separators=(",",":"))
        if len(payload)>8000:
            payload=json.dumps(dict(truncated=True,summary=payload[:7000]))
        row=(session or self.session_id,at if at is not None else time.time(),module,level,kind,
             text,payload,cursor)
        try:
            self.queue.put_nowait(row)
        except queue.Full:
            self.dropped+=1

    def prune(self,db,force=False):
        cutoff=time.time()-self.days*86400
        # Small transactions bound the rollback journal and keep reads responsive.
        while True:
            used=db.execute("PRAGMA page_count").fetchone()[0]*4096
            low=used>self.max_bytes*0.9 or force
            ids=db.execute("SELECT id FROM events WHERE at<? ORDER BY at,id LIMIT 500",(cutoff,)).fetchall()
            if not ids and low:
                ids=db.execute("SELECT id FROM events ORDER BY at,id LIMIT 500").fetchall()
            if not ids:
                break
            db.executemany("DELETE FROM events WHERE id=?",ids)
            db.commit()
            force=False
            if low and used<=self.max_bytes*0.85:
                break
        db.execute("DELETE FROM sessions WHERE lastSeen<? AND id<>?",(cutoff,self.session_id))
        db.commit()

    def write_loop(self):
        try:
            with self.connect() as db:
                last_prune=0
                while not self.stopping.is_set() or not self.queue.empty():
                    batch=[]
                    try:
                        batch.append(self.queue.get(timeout=0.2))
                    except queue.Empty:
                        pass
                    while len(batch)<200:
                        try: batch.append(self.queue.get_nowait())
                        except queue.Empty: break
                    if not batch:
                        continue
                    for attempt in range(2):
                        try:
                            db.executemany("INSERT OR IGNORE INTO events(session,at,module,level,kind,message,data,cursor) VALUES(?,?,?,?,?,?,?,?)",batch)
                            for sid,at,*rest in batch:
                                db.execute("INSERT OR IGNORE INTO sessions VALUES(?,?,?,?,'imported')",(sid,at,at,at))
                                db.execute("UPDATE sessions SET started=min(started,?),lastSeen=max(lastSeen,?) WHERE id=?",(at,at,sid))
                                db.execute("UPDATE sessions SET ended=max(coalesce(ended,?),?) WHERE id=? AND state IN ('interrupted','imported')",(at,at,sid))
                            cursors=[row[-1] for row in batch if row[-1]]
                            if cursors:
                                db.execute("INSERT OR REPLACE INTO meta VALUES('cursor',?)",(cursors[-1],))
                                self.journal_cursor=cursors[-1]
                            db.commit()
                            self.error=""
                            break
                        except sqlite3.Error as exc:
                            db.rollback()
                            self.error="Session log write failed: "+str(exc)
                            self.prune(db,force=True)
                    else:
                        self.dropped+=len(batch)
                    if time.monotonic()-last_prune>10:
                        self.prune(db)
                        last_prune=time.monotonic()
        except (OSError,sqlite3.Error) as exc:
            self.error="Session logging unavailable: "+str(exc)

    def query(self, sessionId="",module="all",level="all",text="",before=0,historyBefore=0):
        sid=sessionId or self.session_id
        where=["session=?"]
        values=[sid]
        if module!="all": where.append("module=?"); values.append(module)
        if level!="all": where.append("level=?"); values.append(level)
        if text: where.append("message LIKE ? ESCAPE '\\'"); values.append("%"+text.replace("\\","\\\\").replace("%",r"\%").replace("_",r"\_")+"%")
        if before: where.append("id<?"); values.append(before)
        with self.connect(readonly=True) as db:
            deadline=time.monotonic()+2
            db.set_progress_handler(lambda: int(time.monotonic()>deadline),10000)
            rows=db.execute("SELECT id,at,module,level,kind,message,data FROM events WHERE "+" AND ".join(where)+" ORDER BY id DESC LIMIT 201",values).fetchall()
            summaries=db.execute("SELECT id,started,lastSeen,ended,state FROM sessions WHERE id<>? AND (?=0 OR started<?) ORDER BY started DESC LIMIT 101",(self.session_id,historyBefore,historyBefore)).fetchall()
            current=db.execute("SELECT id,started,lastSeen,ended,state FROM sessions WHERE id=?",(self.session_id,)).fetchone()
        def summary(row):
            return dict(id=row[0],startedAt=stamp(row[1]),lastSeenAt=stamp(row[2]),endedAt=stamp(row[3]) if row[3] else "",state=row[4],current=row[0]==self.session_id)
        history=[summary(row) for row in summaries[:100]]
        entries=[dict(id=row[0],time=stamp(row[1]),module=row[2],level=row[3],kind=row[4],message=row[5],details=row[6]) for row in rows[:200]]
        return dict(entries=entries,history=history,historyMore=len(summaries)>100,
            historyOlderBefore=summaries[99][1] if len(summaries)>100 else 0,
            current=summary(current) if current else {},selectedId=sid,hasMore=len(rows)>200,
            olderBefore=entries[-1]["id"] if entries else 0,usedBytes=self.path.stat().st_size)

    def dispatch(self,message):
        if message.get("action")=="sessions_export":
            if not self.settings:
                raise ValueError("USB storage is unavailable")
            if self.settings.updates.state["busy"] or self.settings.firmware.state["active"]:
                raise ValueError("Wait for the software or firmware update before exporting")
            from .session_export import start_export
            return start_export(self,self.settings.storage,message)
        if message.get("action")=="session_event":
            level=message.get("level","info")
            if level not in ("debug","info","warning","error"):
                raise ValueError("Invalid console event severity")
            self.add("console",level,"interaction",str(message.get("event","Console interaction"))[:200],message.get("details",{}))
            return {}
        fields={k:message.get(k,v) for k,v in dict(sessionId="",module="all",level="all",text="",before=0,historyBefore=0).items()}
        if (not isinstance(fields["sessionId"],str) or len(fields["sessionId"])>100
                or fields["module"] not in ("all",*MODULES) or fields["level"] not in ("all","debug","info","warning","error")
                or not isinstance(fields["text"],str) or len(fields["text"])>120
                or type(fields["before"]) is not int or fields["before"]<0
                or type(fields["historyBefore"]) not in (int,float) or not math.isfinite(fields["historyBefore"]) or fields["historyBefore"]<0):
            raise ValueError("Invalid session filters")
        self.filters=fields
        self.generation+=1
        generation=self.generation
        if self.task: self.task.cancel()
        self.state.update(busy=True,error="")
        async def work():
            try:
                result=await asyncio.to_thread(self.query,**fields)
                if generation==self.generation: self.state.update(result)
            except (OSError,sqlite3.Error) as exc:
                if generation==self.generation:
                    self.state["error"]="Search took too long. Select a module or narrower search and retry." if str(exc)=="interrupted" else str(exc)
            finally:
                if generation==self.generation: self.state["busy"]=False
        self.task=asyncio.create_task(work())
        return dict(accepted=True)

    def snapshot(self):
        return dict(self.state,journalStatus=self.journal_status,dropped=self.dropped,loggingError=self.error)

    async def sample(self):
        seen={}
        while True:
            if self.controller:
                c=self.controller
                self.add("control","info","telemetry","Instrument telemetry (1 Hz)",
                    dict(online=c.online,ready=c.ready(),status=c.status,
                         run={k:c.run.get(k) for k in ("runId","recipeId","state","step","total","phase")},
                         telemetryAge=round(time.monotonic()-c.last_status,3) if c.last_status else None))
            if self.settings:
                for name,component in (("system",self.settings),("storage",self.settings.storage),("update",self.settings.updates),("firmware",self.settings.firmware)):
                    state=component.state if hasattr(component,"state") else dict(error=component.error,notice=component.notice)
                    for field in ("error","notice","message","phase"):
                        value=state.get(field)
                        key=(name,field)
                        if value and value!=seen.get(key):
                            self.add("update" if name in ("update","firmware") else "system","error" if field=="error" else "info","state",name+": "+str(value))
                        seen[key]=value
            await asyncio.sleep(1)

    def journal_entry(self,entry):
        def scalar(key,default=""):
            value=entry.get(key,default)
            if isinstance(value,list) and all(type(v) is int for v in value):
                return bytes(value).decode(errors="replace")
            return value[0] if isinstance(value,list) and value else value
        candidates=[scalar(key) for key in ("_SYSTEMD_UNIT","UNIT","COREDUMP_UNIT")]
        unit=next((u for u in candidates if u in UNITS),next((u for u in candidates if u),""))
        module="kernel" if scalar("_TRANSPORT")=="kernel" else UNITS.get(unit,"system")
        level={"0":"error","1":"error","2":"error","3":"error","4":"warning","5":"info","6":"info","7":"debug"}.get(str(scalar("PRIORITY")),"info")
        message=str(scalar("MESSAGE"))
        prefix=re.match(r"^(?:\d{4}-\d\d-\d\d[ T][\d:.,]+\s+)?(CRITICAL|ERROR|WARNING|DEBUG|INFO)(?::|\s)",message)
        if prefix:
            level={"CRITICAL":"error","ERROR":"error","WARNING":"warning","DEBUG":"debug","INFO":"info"}[prefix.group(1)]
        elif module=="console" and re.search(r"\b(?:TypeError|ReferenceError|SyntaxError):",message):
            level="error"
        sid=str(scalar("_BOOT_ID",self.session_id)).replace("-","")
        at=int(scalar("__REALTIME_TIMESTAMP",int(time.time()*1e6)))/1e6
        self.add(module,level,"journal",message,dict(unit=unit,pid=scalar("_PID"),bootId=sid),
                 at=at,session=sid,cursor=str(scalar("__CURSOR")) or None)

    async def journal(self):
        if sys.platform!="linux" or not shutil.which("journalctl"):
            self.journal_status="System journal capture requires systemd on Linux. App events and 1 Hz telemetry are available."
            return
        while True:
            process=None
            try:
                args=["journalctl","--output=json","--follow","--no-tail","--no-pager","--all"]
                args += ["--after-cursor="+self.journal_cursor] if self.journal_cursor else ["--since=@"+str(int(time.time()-self.days*86400))]
                matches=[]
                for field in ("_SYSTEMD_UNIT","UNIT","COREDUMP_UNIT"):
                    for unit in UNITS:
                        if matches: matches.append("+")
                        matches.append(field+"="+unit)
                matches += ["+","_TRANSPORT=kernel"]
                process=await asyncio.create_subprocess_exec(*args,*matches,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,limit=1024*1024)
                self.journal_status="Capturing service and kernel journal entries"
                async def errors():
                    while line:=await process.stderr.readline():
                        self.journal_status="Journal: "+line.decode(errors="replace").strip()[:300]
                error_task=asyncio.create_task(errors())
                try:
                    while line:=await process.stdout.readline():
                        # Backfill can be much faster than SD-card commits. Keep
                        # space for live app events and let the journal pipe wait.
                        while self.queue.qsize()>3000 and not self.error:
                            await asyncio.sleep(0.01)
                        try: self.journal_entry(json.loads(line))
                        except (ValueError,TypeError,KeyError): self.dropped+=1
                    code=await process.wait()
                    self.journal_status="Journal reader exited ("+str(code)+"); retrying"
                    # A vacuumed cursor can no longer be followed; bounded time replay is deduplicated.
                    if code: self.journal_cursor=""
                finally:
                    error_task.cancel()
                    await asyncio.gather(error_task,return_exceptions=True)
            except (OSError,ValueError) as exc:
                self.journal_status="Journal capture unavailable: "+str(exc)
            finally:
                if process and process.returncode is None:
                    process.terminate()
                    await process.wait()
            await asyncio.sleep(5)

    async def close(self):
        if self.controller and getattr(self.controller,"audit_sink",None)==self.add:
            self.controller.audit_sink=None
        if self.export_task and not self.export_task.done():
            self.export_task.cancel()
            await asyncio.gather(self.export_task,return_exceptions=True)
        logging.getLogger().removeHandler(self.handler)
        self.add("control","info","lifecycle","Control service detached; boot session remains open")
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task,return_exceptions=True)
        self.stopping.set()
        await asyncio.to_thread(self.thread.join,5)


class SessionHandler(logging.Handler):
    def __init__(self,sessions):
        super().__init__(logging.INFO)
        self.sessions=sessions
    def emit(self,record):
        try:
            module="camera" if "camera" in record.name else "update" if "update" in record.name else "control"
            self.sessions.add(module,"error" if record.levelno>=logging.ERROR else record.levelname.lower(),"application",self.format(record))
        except Exception:
            self.sessions.dropped+=1


def end_boot(directory):
    path=Path(directory)/"sessions.sqlite3"
    if not path.exists(): return
    db=sqlite3.connect(path,timeout=5)
    try:
        with db:
            db.execute("UPDATE sessions SET ended=?,lastSeen=?,state='completed' WHERE id=?",(time.time(),time.time(),boot_identity()))
            db.execute("INSERT INTO events(session,at,module,level,kind,message,data) VALUES(?,?,'system','info','lifecycle','Instrument clean shutdown','{}')",(boot_identity(),time.time()))
    finally:
        db.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--end-boot",required=True)
    args=parser.parse_args()
    end_boot(args.end_boot)
