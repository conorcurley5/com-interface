"""Exercise camera protocol handlers in memory; no local socket permission needed."""
import asyncio
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from rcom.camera import CameraWorker
from rcom.camera_daemon import serve
from rcom.recipe_imaging import RecipeImaging
from test_recipe_imaging import Recorder


class Writer:
    def __init__(self, on_drain=None, slow=False):
        self.data = bytearray()
        self.closed = False
        self.on_drain = on_drain
        self.slow = slow
    def write(self, data):
        self.data.extend(data)
    async def drain(self):
        if self.slow:
            await asyncio.sleep(5)
        if self.on_drain:
            self.on_drain()
        await asyncio.sleep(0)
    def close(self):
        self.closed = True


class PipeWriter:
    def __init__(self, peer):
        self.peer = peer
    def write(self, data):
        self.peer.feed_data(data)
    async def drain(self):
        await asyncio.sleep(0)
    def close(self):
        if not self.peer.at_eof():
            self.peer.feed_eof()
    async def wait_closed(self):
        pass


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.callbacks = {}
        self.worker = CameraWorker(self.directory.name, simulate=True)
        self.path = str(Path(self.directory.name) / "camera.sock")
        async def listen(callback, path, limit):
            self.callbacks[path] = callback
            async def wait_closed():
                pass
            return SimpleNamespace(close=lambda: None, wait_closed=wait_closed)
        self.patchers = [patch("rcom.camera_daemon.CameraWorker", return_value=self.worker),
                         patch("rcom.camera_daemon.asyncio.start_unix_server", side_effect=listen),
                         patch("rcom.camera_daemon.os.chmod"),
                         patch.object(asyncio.get_running_loop(), "add_signal_handler")]
        for patcher in self.patchers:
            patcher.start()
        self.task = asyncio.create_task(serve(SimpleNamespace(socket=self.path, data=self.directory.name, simulate=True)))
        await self.until(lambda: len(self.callbacks) == 2 and self.worker.latest()[1] is not None)

    async def asyncTearDown(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)
        for patcher in reversed(self.patchers):
            patcher.stop()
        self.directory.cleanup()

    async def until(self, predicate):
        for _ in range(200):
            if predicate():
                return
            if self.task.done():
                self.task.result()
            await asyncio.sleep(0.01)
        self.fail("Camera protocol timed out")

    async def test_command_completion_and_feature_snapshot(self):
        reader, writer = asyncio.StreamReader(), Writer()
        client = asyncio.create_task(self.callbacks[self.path](reader, writer))
        reader.feed_data(b'{"id":6,"action":"features_subscribe","enabled":true}\n')
        await self.until(lambda: b'"features":' in writer.data)
        reader.feed_data(b'{"id":7,"action":"set","key":"camera:ExposureTime","value":1234}\n')
        await self.until(lambda: b'"id":7' in writer.data)
        reader.feed_eof()
        await client
        messages = [json.loads(line) for line in writer.data.splitlines()]
        self.assertTrue(any(m.get("id") == 7 and m.get("ok") for m in messages))
        self.assertTrue(any(m.get("type") == "snapshot" and m.get("features") for m in messages))
        features = next(m["features"] for m in messages if m.get("features"))
        self.assertEqual(len(features), 11)
        self.assertNotIn("DeviceUserID", [f["name"] for f in features])
        self.assertEqual(self.worker.backend.values["ExposureTime"], 1234)
        self.assertTrue(writer.closed)

    async def test_advanced_subscription_does_not_discover_until_requested(self):
        reader, writer = asyncio.StreamReader(), Writer()
        client = asyncio.create_task(self.callbacks[self.path](reader, writer))
        with patch.object(self.worker.backend, "features", wraps=self.worker.backend.features) as discover:
            reader.feed_data(b'{"id":1,"action":"features_subscribe","enabled":true,"mode":"advanced"}\n')
            await self.until(lambda: b'"id":1' in writer.data)
            discover.assert_not_called()
            messages = [json.loads(line) for line in writer.data.splitlines()]
            self.assertFalse(any(m.get("features") for m in messages))
            reader.feed_data(b'{"id":2,"action":"request_parameters"}\n')
            await self.until(lambda: b'"id":2' in writer.data)
            discover.assert_called_once()
            reader.feed_eof()
            await client
        messages = [json.loads(line) for line in writer.data.splitlines()]
        features = next(m["features"] for m in messages if m.get("features"))
        self.assertIn("DeviceUserID", [f["name"] for f in features])

    async def test_recipe_client_records_independently_of_display_connection(self):
        server_reader, client_reader = asyncio.StreamReader(), asyncio.StreamReader()
        client_writer, server_writer = PipeWriter(server_reader), PipeWriter(client_reader)
        async def connect(*args, **kwargs):
            return client_reader, client_writer
        server_task = asyncio.create_task(self.callbacks[self.path](server_reader, server_writer))
        session = RecipeImaging(self.path)
        import time
        sample=dict(step=1,total=2,mode="Velocity",target=500,velocity=480,position=123,observedAt=time.monotonic())
        session.metadata_source=lambda: sample
        with patch("rcom.recipe_imaging.asyncio.open_unix_connection", side_effect=connect), \
                patch("rcom.camera.VideoRecorder", side_effect=Recorder), \
                patch.object(self.worker.backend, "features", side_effect=AssertionError("No discovery during recording")):
            try:
                await session.start(dict(id="test", name="Video", imaging=dict(trigger_mode="Off", exposure_time=100)), True)
                self.assertTrue(self.worker.snapshot()["recording"]["active"])
                self.assertEqual(self.worker.recorder.metadata, sample)
                watch = asyncio.create_task(session.watch())
                try:
                    sample = dict(sample,step=2,target=1500,velocity=1234)
                    await self.until(lambda: self.worker.recorder.metadata.get("velocity")==1234)
                finally:
                    watch.cancel()
                    await asyncio.gather(watch,return_exceptions=True)
                reader, writer = asyncio.StreamReader(), Writer()
                reader.feed_eof()
                await self.callbacks[self.path](reader, writer)
                self.assertTrue(self.worker.snapshot()["recording"]["active"])
                result = await session.finish("completed")
                video = next(Path(self.directory.name).glob("simulation-files/videos/*.mp4"))
                self.assertEqual(result["url"], video.resolve().as_uri())
                self.assertEqual(result["file"], video.name)
                self.assertFalse(result["active"])
                self.assertFalse(self.worker.snapshot()["recording"]["active"])
                self.assertEqual(self.worker.backend.values["ExposureTime"], 5000)
            finally:
                client_writer.close()
                await server_task

    async def test_recording_owner_disconnect_finalizes_and_restores_settings(self):
        reader, writer = asyncio.StreamReader(), Writer()
        with patch("rcom.camera.VideoRecorder", side_effect=Recorder):
            task = asyncio.create_task(self.callbacks[self.path](reader, writer))
            reader.feed_data(json.dumps(dict(id=1, action="start_recording", token="b"*32,
                simulated=True, trigger_mode="Off", exposure_time=100)).encode()+b"\n")
            await self.until(lambda: self.worker.snapshot()["recording"]["active"])
            reader.feed_eof()
            await task
        self.assertFalse(self.worker.snapshot()["recording"]["active"])
        self.assertEqual(self.worker.backend.values["ExposureTime"], 5000)
        metadata = next(Path(self.directory.name).glob("simulation-files/videos/*.json"))
        self.assertEqual(json.loads(metadata.read_text())["outcome"], "controller_disconnected")

    async def test_invalid_command_returns_error_and_connection_survives(self):
        reader, writer = asyncio.StreamReader(), Writer()
        client = asyncio.create_task(self.callbacks[self.path](reader, writer))
        reader.feed_data(b'[]\n{"id":8,"action":"nonexistent"}\n')
        await self.until(lambda: b'"id":8' in writer.data)
        reader.feed_eof()
        await client
        errors = [json.loads(line) for line in writer.data.splitlines() if b'"type":"result"' in line]
        self.assertEqual(len(errors), 2)
        self.assertTrue(all(not e["ok"] for e in errors))
        self.assertTrue(self.worker.thread.is_alive())

    async def test_preview_header_matches_binary_rgb_payload(self):
        reader = asyncio.StreamReader()
        reader.feed_data(b"next\n")
        writer = Writer(on_drain=reader.feed_eof)
        await self.callbacks[self.path+".frames"](reader, writer)
        header, _, pixels = writer.data.partition(b"\n")
        header = json.loads(header)
        self.assertEqual(header["length"], header["width"]*header["height"]*3)
        self.assertEqual(len(pixels), header["length"])
        self.assertGreater(header["length"], 0)
        self.assertFalse(self.worker.preview_requested)
        self.assertTrue(writer.closed)

    async def test_custom_resolution_command_and_larger_preview_payload(self):
        reader, writer = asyncio.StreamReader(), Writer()
        client = asyncio.create_task(self.callbacks[self.path](reader, writer))
        reader.feed_data(b'{"id":9,"action":"set_preview","width":1024,"height":1024}\n')
        await self.until(lambda: b'"id":9' in writer.data)
        reader.feed_eof()
        await client
        messages = [json.loads(line) for line in writer.data.splitlines()]
        self.assertTrue(any(m.get("id") == 9 and m.get("ok") for m in messages))
        self.assertTrue(any(m.get("previewWidth") == 1024 for m in messages))
        pixels = b"rgb" * 1024**2
        self.worker.latest = lambda: (7, dict(width=1024, height=1024, pixels=pixels))
        reader = asyncio.StreamReader()
        reader.feed_data(b"next\n")
        writer = Writer(on_drain=reader.feed_eof)
        await self.callbacks[self.path+".frames"](reader, writer)
        header, _, payload = writer.data.partition(b"\n")
        self.assertEqual(json.loads(header)["length"], len(pixels))
        self.assertEqual(payload, pixels)

    async def test_slow_preview_consumer_is_disconnected_without_stopping_camera(self):
        reader, writer = asyncio.StreamReader(), Writer(slow=True)
        reader.feed_data(b"next\n")
        await self.callbacks[self.path+".frames"](reader, writer)
        self.assertTrue(writer.closed)
        self.assertTrue(self.worker.thread.is_alive())
        self.assertTrue(self.worker.snapshot()["acquiring"])

    async def test_hidden_settings_tree_is_never_sent_in_heartbeats(self):
        self.worker.update(features=[dict(name=str(i), description="x"*1000) for i in range(1000)])
        reader, writer = asyncio.StreamReader(), Writer()
        client = asyncio.create_task(self.callbacks[self.path](reader, writer))
        await self.until(lambda: bool(writer.data))
        reader.feed_eof()
        await client
        self.assertNotIn(b'"features":', writer.data)
        self.assertLess(len(writer.data), 8192)

    async def test_preview_waits_for_next_request_instead_of_pushing_frames(self):
        reader, writer = asyncio.StreamReader(), Writer()
        client = asyncio.create_task(self.callbacks[self.path+".frames"](reader, writer))
        await asyncio.sleep(0.15)
        self.assertFalse(writer.data)
        reader.feed_data(b"next\n")
        await self.until(lambda: bool(writer.data))
        size = len(writer.data)
        await asyncio.sleep(0.25)
        self.assertEqual(len(writer.data), size)
        reader.feed_eof()
        await client

    async def test_unchanged_preview_does_not_resend_pixels(self):
        self.worker.preview_requested = False
        reader, writer = asyncio.StreamReader(), Writer()
        reader.feed_data(b"next\nnext\n")
        calls = 0
        def finish():
            nonlocal calls
            calls += 1
            if calls == 2:
                reader.feed_eof()
        writer.on_drain = finish
        self.worker.latest = lambda: (7, dict(width=1, height=1, pixels=b"rgb"))
        await self.callbacks[self.path+".frames"](reader, writer)
        first, _, rest = writer.data.partition(b"\n")
        header = json.loads(first)
        second = json.loads(rest[header["length"]:])
        self.assertTrue(second["unchanged"])
        self.assertEqual(second["length"], 0)


if __name__ == "__main__":
    unittest.main()
