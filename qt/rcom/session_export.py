"""Stream a bounded session snapshot to a verified USB volume without pausing logging."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import time
from uuid import uuid4
import zipfile

from .sessions import stamp
from .storage import directory


def export_zip(sessions,storage,message,loop):
    sid=message.get("sessionId") or sessions.session_id
    if not isinstance(sid,str) or len(sid)>100:
        raise ValueError("Select a valid session")
    volume=storage.volume(message.get("device"),mounted=True)
    if volume["readonly"]:
        raise ValueError("This USB volume is read-only")
    if str(volume.get("uuid",""))!=str(message.get("uuid","")):
        raise ValueError("The selected USB volume changed; refresh and select it again")
    root=directory(Path(volume["mount"]),"")
    if root.resolve().is_relative_to(storage.data) or storage.data.is_relative_to(root.resolve()):
        raise ValueError("USB and local storage must be separate locations")
    with sessions.connect(readonly=True) as db:
        row=db.execute("SELECT id,started,lastSeen,ended,state FROM sessions WHERE id=?",(sid,)).fetchone()
        if not row:
            raise ValueError("This session is no longer retained")
        maximum,count=db.execute("SELECT coalesce(max(id),0),count(*) FROM events WHERE session=?",(sid,)).fetchone()
    if shutil.disk_usage(root).free < 1024*1024:
        raise OSError("Insufficient free space on the USB drive for this session")
    manifest=dict(schemaVersion=1,sessionId=sid,startedAt=stamp(row[1]),lastSeenAt=stamp(row[2]),
        endedAt=stamp(row[3]) if row[3] else None,state=row[4],exportedAt=stamp(time.time()),
        throughEventId=maximum,eventCount=count,telemetryHz=1,retentionDays=sessions.days,
        units=dict(velocity="RPM",position="10^-3 rev",acceleration="RPM/s"),
        journalStatus=sessions.journal_status,droppedEntries=sessions.dropped,
        scope="All retained modules and levels; current UI filters do not restrict export")
    name="session-"+time.strftime("%Y%m%d-%H%M%S",time.gmtime(row[1]))+"-"+re.sub(r"[^a-zA-Z0-9_-]","",sid)[:16]+"-"+uuid4().hex[:8]+".zip"
    root_fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    created=committed=False
    def check():
        storage.check_cancel()
        storage.volume(message.get("device"),mounted=True)
        if os.stat(root).st_dev!=os.fstat(root_fd).st_dev:
            raise OSError("The USB drive was removed or replaced")
    def progress(done,phase):
        loop.call_soon_threadsafe(lambda: sessions.state.update(exportDone=done,exportTotal=count,exportPhase=phase))
    try:
        check()
        fd=os.open(name,os.O_RDWR|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=root_fd)
        created=True
        with os.fdopen(fd,"w+b") as output:
            identity=os.fstat(output.fileno())
            with zipfile.ZipFile(output,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=3,allowZip64=True) as archive:
                archive.writestr("session.json",json.dumps(manifest,indent=2,allow_nan=False))
                archive.writestr("README.txt","RCOM boot session export\n\nsession.json: session summary and export cutoff.\nevents.jsonl: one JSON object per event, oldest first, UTC timestamps.\nIncludes all retained modules/levels and 1 Hz instrument telemetry.\nCredentials are redacted during collection. Running sessions continue after this snapshot.\n")
                last=done=0
                with archive.open("events.jsonl","w",force_zip64=True) as entries:
                    while True:
                        check()
                        # Each short read releases the database lock before USB IO.
                        with sessions.connect(readonly=True) as db:
                            rows=db.execute("SELECT id,at,module,level,kind,message,data FROM events WHERE session=? AND id>? AND id<=? ORDER BY id LIMIT 250",(sid,last,maximum)).fetchall()
                        if not rows: break
                        for event in rows:
                            storage.check_cancel()
                            record=dict(id=event[0],time=stamp(event[1]),module=event[2],level=event[3],kind=event[4],message=event[5],details=json.loads(event[6]))
                            entries.write((json.dumps(record,allow_nan=False,separators=(",",":"))+"\n").encode())
                        last=rows[-1][0]
                        done+=len(rows)
                        progress(done,"Exporting logs")
                if done!=count:
                    raise RuntimeError("Retention changed this session during export; retry the export")
            output.flush()
            os.fsync(output.fileno())
            progress(done,"Verifying archive")
            output.seek(0)
            with zipfile.ZipFile(output,"r") as archive:
                for member in archive.infolist():
                    with archive.open(member) as saved:
                        while saved.read(1024*1024):
                            check()
            check()
            final=os.stat(name,dir_fd=root_fd,follow_symlinks=False)
            if (final.st_dev,final.st_ino)!=(identity.st_dev,identity.st_ino):
                raise OSError("The export file changed during verification")
            os.fsync(root_fd)
            committed=True
        return name,count
    finally:
        if created and not committed:
            try: os.unlink(name,dir_fd=root_fd)
            except OSError: pass
        os.close(root_fd)


def start_export(sessions,storage,message):
    if sessions.state.get("exportBusy") or storage.state["busy"]:
        raise ValueError("Wait for the current export or storage operation")
    if not isinstance(message.get("device"),str) or not message["device"]:
        raise ValueError("Select a mounted USB volume")
    storage.volume(message["device"],mounted=True)
    sessions.state.update(exportBusy=True,exportError="",exportNotice="",exportDone=0,exportTotal=0,exportPhase="Preparing export")
    storage.state["busy"]=True
    storage.cancel.clear()
    sessions.add("system","info","export","Session USB export requested",dict(sessionId=message.get("sessionId") or sessions.session_id,device=message.get("device")))
    async def work():
        try:
            await storage.discover()
            name,count=await storage.worker(export_zip,sessions,storage,message,asyncio.get_running_loop())
            sessions.state.update(exportNotice=f"Exported {count} entries to USB: {name}",exportPhase="Completed")
            sessions.add("system","info","export","Session exported to USB",dict(sessionId=message.get("sessionId") or sessions.session_id,file=name,entries=count))
        except (OSError,ValueError,RuntimeError,sqlite3.Error,zipfile.BadZipFile) as exc:
            sessions.state.update(exportError=str(exc),exportPhase="Failed")
            sessions.add("system","error","export","Session USB export failed: "+str(exc))
        finally:
            sessions.state["exportBusy"]=False
            storage.state["busy"]=False
    sessions.export_task=storage.task=asyncio.create_task(work())
    return dict(accepted=True)
