import asyncio
import json
from pathlib import Path
import sqlite3
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from unittest.mock import AsyncMock

from rcom.sessions import Sessions, clean, end_boot, ARCHIVE_BYTES, JOURNAL_BYTES, TOTAL_BYTES
from rcom.daemon import Server
from rcom.config import Config
from rcom.controller import Controller
from rcom.recipes import RecipeStore
from rcom.storage import StorageSettings


class SessionsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)
        self.stores=[]
    async def asyncTearDown(self):
        for store in self.stores:
            if store.handler:
                await store.close()
                store.handler=None
        self.temp.cleanup()
    def store(self,boot="boot-a",**fields):
        store=Sessions(self.path,boot_id=boot,**fields)
        self.stores.append(store)
        return store
    async def until(self,predicate):
        for _ in range(300):
            if predicate(): return
            await asyncio.sleep(.01)
        self.fail("Session condition timed out")
    async def flushed(self,store,message):
        await self.until(lambda: any(e["message"]==message for e in store.query()["entries"]))

    async def test_same_boot_resumes_across_service_restarts_and_new_boot_marks_interruption(self):
        s=self.store()
        s.add("control","info","command","original")
        await self.flushed(s,"original")
        await s.close();s.handler=None
        resumed=self.store()
        self.assertEqual(len(resumed.query()["history"]),0)
        self.assertTrue(any(e["message"]=="original" for e in resumed.query()["entries"]))
        await resumed.close();resumed.handler=None
        new=self.store("boot-b")
        old=new.query()["history"][0]
        self.assertEqual(old["id"],"boot-a")
        self.assertEqual(old["state"],"interrupted")

    async def test_shutdown_hook_closes_only_matching_boot(self):
        s=self.store()
        await self.flushed(s,"Control service attached to boot session")
        await s.close();s.handler=None
        with patch("rcom.sessions.boot_identity",return_value="boot-a"):
            end_boot(self.path)
        new=self.store("boot-b")
        old=new.query()["history"][0]
        self.assertEqual(old["state"],"completed")
        self.assertTrue(old["endedAt"])

    async def test_module_level_search_and_pagination(self):
        s=self.store()
        for i in range(220): s.add("camera","warning","journal",f"Camera fault {i}")
        s.add("kernel","error","journal","USB detached")
        await self.flushed(s,"USB detached")
        page=s.query(module="camera",level="warning",text="fault")
        self.assertEqual(len(page["entries"]),200)
        self.assertTrue(page["hasMore"])
        older=s.query(module="camera",before=page["olderBefore"])
        self.assertEqual(len(older["entries"]),20)
        self.assertFalse(older["hasMore"])
        self.assertEqual(s.query(module="kernel")["entries"][0]["message"],"USB detached")
        self.assertEqual(s.query(text="%_")["entries"],[])
        with self.assertRaises(ValueError):
            s.dispatch(dict(action="sessions_query",module="invalid"))

    async def test_credentials_are_redacted_in_requests_and_later_messages(self):
        s=self.store()
        s.add("control","info","command","Network connect",dict(password="a private secret",nested=dict(token="token-string"),flag=True))
        s.add("system","error","journal","Failure for a private secret",dict(message="token-string",flag=True))
        s.add("control","info","command","Complete",dict(key="camera:DevicePassword",value="sensitive"))
        await self.flushed(s,"Complete")
        payload=json.dumps(s.query())
        for value in ("a private secret","token-string","sensitive"):
            self.assertNotIn(value,payload)
        self.assertIn("[redacted]",payload)
        for e in s.query()["entries"]: json.loads(e["details"])

    async def test_journal_module_boot_cursor_and_deduplication(self):
        s=self.store("newboot")
        entry=dict(_BOOT_ID="old-boot",__CURSOR="unique",__REALTIME_TIMESTAMP=str(int(time.time()*1e6)),
                   _SYSTEMD_UNIT="rcom-camera.service",PRIORITY="3",MESSAGE="Lost image")
        s.journal_entry(entry);s.journal_entry(entry)
        s.journal_entry(dict(entry,_BOOT_ID="newboot",__CURSOR="second",_TRANSPORT="kernel",MESSAGE="USB"))
        await self.flushed(s,"USB")
        rows=s.query(sessionId="oldboot")["entries"]
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]["module"],rows[0]["level"]),("camera","error"))
        self.assertEqual(s.journal_cursor,"second")

    async def test_one_hz_sampling_is_independent_of_ui(self):
        s=self.store()
        s.controller=SimpleNamespace(online=True,ready=lambda:True,status=dict(velocityActual=500),run=dict(state="idle"),last_status=time.monotonic())
        task=asyncio.create_task(s.sample())
        await asyncio.sleep(2.15)
        task.cancel();await asyncio.gather(task,return_exceptions=True)
        await asyncio.sleep(.1)
        entries=[e for e in s.query()["entries"] if e["kind"]=="telemetry"]
        self.assertEqual(len(entries),3)

    async def test_retention_and_cap_prune_old_data_while_current_remains(self):
        s=self.store(max_bytes=160*1024)
        for i in range(250):
            s.add("control","info","journal","entry "+str(i),dict(payload="x"*1000))
        await asyncio.sleep(.5)
        s.add("control","info","journal","last")
        await self.flushed(s,"last")
        self.assertLessEqual(s.path.stat().st_size,s.max_bytes)
        self.assertTrue(s.query()["current"])
        with s.connect() as db:
            db.execute("INSERT INTO events(session,at,module,level,kind,message,data) VALUES(?,?,?,?,?,?,?)",("expired",time.time()-15*86400,"control","info","journal","old","{}"))
            db.commit();s.prune(db)
        self.assertFalse(s.query(sessionId="expired")["entries"])
        self.assertEqual(ARCHIVE_BYTES+JOURNAL_BYTES,TOTAL_BYTES)

    async def test_disk_writer_failure_does_not_block_control_or_grow_queue(self):
        s=self.store()
        s.stopping.set()
        await asyncio.to_thread(s.thread.join,2)
        for i in range(5000): s.add("control","info","journal","noise")
        self.assertLessEqual(s.queue.qsize(),4096)
        self.assertGreater(s.dropped,0)

    async def test_server_commands_results_and_console_interactions_are_captured(self):
        s=self.store()
        c=Controller(Config(),RecipeStore(self.path/"recipes",Config()))
        settings=SimpleNamespace(sessions=s,actions=Sessions.actions,dispatch=s.dispatch,
            updates=SimpleNamespace(state=dict(busy=False)),firmware=SimpleNamespace(state=dict(active=False)),snapshot=lambda:{})
        class Writer:
            def __init__(self): self.messages=[]
            def write(self,data): self.messages.append(json.loads(data))
            async def drain(self): pass
            def close(self): pass
            async def wait_closed(self): pass
        reader=asyncio.StreamReader()
        for request in [dict(id=1,action="session_event",event="Settings page",details=dict(section="sessions")),
                        dict(id=2,action="save_recipe",recipe=dict(name="Logged",steps=[dict(kind="stop")]))]:
            reader.feed_data(json.dumps(request).encode()+b"\n")
        reader.feed_eof()
        writer=Writer()
        await Server(c,settings).client(reader,writer)
        await self.flushed(s,"Result: save_recipe")
        entries=s.query()["entries"]
        self.assertTrue(any(e["module"]=="console" and e["message"]=="Settings page" for e in entries))
        self.assertTrue(any(e["kind"]=="command" and e["message"]=="Request: save_recipe" for e in entries))
        self.assertTrue(writer.messages[-1]["ok"])

    async def test_history_paginates_and_systemd_messages_follow_subject_module(self):
        s=self.store("boota")
        with s.connect() as db:
            now=time.time()
            db.executemany("INSERT INTO sessions VALUES(?,?,?,?,?)",[(f"old-{i}",now-i-1,now,now,"completed") for i in range(120)])
        page=s.query()
        self.assertEqual(len(page["history"]),100)
        self.assertTrue(page["historyMore"])
        self.assertEqual(len(s.query(historyBefore=page["historyOlderBefore"])["history"]),20)
        s.journal_entry(dict(_BOOT_ID="boot-a",__CURSOR="supervisor",_SYSTEMD_UNIT="init.scope",UNIT="rcom-control.service",MESSAGE="Service failed"))
        await self.flushed(s,"Service failed")
        self.assertEqual(next(e for e in s.query()["entries"] if e["message"]=="Service failed")["module"],"control")

    def usb_storage(self):
        storage=StorageSettings(self.path/"local")
        usb=self.path/"usb"
        usb.mkdir(exist_ok=True)
        storage.state["volumes"]=[dict(device="/dev/sda1",uuid="usb-test",label="Test USB",mount=str(usb),mounted=True,readonly=False,reason="")]
        async def discover(): pass
        storage.discover=discover
        return storage,usb

    async def test_usb_export_contains_all_modules_and_not_only_view_filters(self):
        import zipfile
        s=self.store()
        storage,usb=self.usb_storage()
        s.settings=SimpleNamespace(storage=storage,updates=SimpleNamespace(state=dict(busy=False)),firmware=SimpleNamespace(state=dict(active=False)))
        s.add("camera","error","journal","Camera fault")
        s.add("kernel","info","journal","USB connected")
        await self.flushed(s,"USB connected")
        s.filters.update(module="camera",level="error")
        with patch("rcom.storage.Path.is_mount",return_value=True):
            s.dispatch(dict(action="sessions_export",sessionId=s.session_id,device="/dev/sda1",uuid="usb-test"))
            await s.export_task
        self.assertFalse(s.state.get("exportError"),s.state)
        self.assertFalse(storage.state["busy"])
        path=next(usb.glob("*.zip"))
        with zipfile.ZipFile(path) as archive:
            self.assertIsNone(archive.testzip())
            manifest=json.loads(archive.read("session.json"))
            entries=[json.loads(line) for line in archive.read("events.jsonl").splitlines()]
        self.assertEqual(manifest["eventCount"],len(entries))
        self.assertEqual(manifest["sessionId"],s.session_id)
        self.assertEqual(manifest["units"]["velocity"],"RPM")
        self.assertTrue(any(e["module"]=="camera" for e in entries))
        self.assertTrue(any(e["module"]=="kernel" for e in entries))
        self.assertEqual([e["id"] for e in entries],sorted(e["id"] for e in entries))

    async def test_usb_export_rejects_replaced_readonly_and_unmounted_volumes(self):
        from rcom.session_export import start_export
        s=self.store()
        storage,usb=self.usb_storage()
        message=dict(sessionId=s.session_id,device="/dev/sda1",uuid="wrong")
        with patch("rcom.storage.Path.is_mount",return_value=True):
            start_export(s,storage,message);await s.export_task
            self.assertIn("changed",s.state["exportError"])
            storage.state["volumes"][0]["readonly"]=True
            start_export(s,storage,dict(message,uuid="usb-test"));await s.export_task
            self.assertIn("read-only",s.state["exportError"])
        with patch("rcom.storage.Path.is_mount",return_value=False),self.assertRaisesRegex(ValueError,"no longer mounted"):
            start_export(s,storage,message)
        self.assertEqual(list(usb.iterdir()),[])

    async def test_cancelled_usb_export_removes_partial_archive(self):
        from rcom.session_export import start_export
        s=self.store()
        s.add("control","info","journal","Ready")
        await self.flushed(s,"Ready")
        storage,usb=self.usb_storage()
        calls=[]
        def disconnected():
            calls.append(1)
            if len(calls)>2: raise OSError("USB disconnected")
        storage.check_cancel=disconnected
        with patch("rcom.storage.Path.is_mount",return_value=True):
            start_export(s,storage,dict(sessionId=s.session_id,device="/dev/sda1",uuid="usb-test"))
            await s.export_task
        self.assertIn("USB disconnected",s.state["exportError"])
        self.assertEqual(list(usb.iterdir()),[])
        self.assertFalse(storage.state["busy"])

    async def test_journal_reader_backfills_without_tail_and_preserves_service_severity(self):
        s=self.store("boota")
        stdout,stderr=asyncio.StreamReader(),asyncio.StreamReader()
        stdout.feed_data(json.dumps(dict(_BOOT_ID="boota",__CURSOR="camera-warning",_SYSTEMD_UNIT="rcom-camera.service",PRIORITY="6",MESSAGE="WARNING:rcom.camera:Image timeout")).encode()+b"\n")
        stdout.feed_eof();stderr.feed_eof()
        process=SimpleNamespace(stdout=stdout,stderr=stderr,returncode=0,wait=AsyncMock(return_value=0))
        create=AsyncMock(return_value=process)
        with patch("rcom.sessions.sys.platform","linux"),patch("rcom.sessions.shutil.which",return_value="/usr/bin/journalctl"),patch("rcom.sessions.asyncio.create_subprocess_exec",create):
            task=asyncio.create_task(s.journal())
            try:
                await self.flushed(s,"WARNING:rcom.camera:Image timeout")
            finally:
                task.cancel();await asyncio.gather(task,return_exceptions=True)
        self.assertIn("--no-tail",create.call_args.args)
        self.assertIn("_TRANSPORT=kernel",create.call_args.args)
        self.assertIn("COREDUMP_UNIT=rcom-console.service",create.call_args.args)
        record=next(e for e in s.query()["entries"] if e["message"].endswith("Image timeout"))
        self.assertEqual((record["module"],record["level"]),("camera","warning"))
