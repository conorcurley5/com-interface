"""Recipe-owned camera connection; display restarts do not end recordings."""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from uuid import uuid4

from .camera import MAX_MESSAGE, camera_socket


class RecipeImaging:
    def __init__(self, path=None):
        installed = "/run/rcom-camera/camera.sock"
        self.path = path or os.environ.get("RCOM_CAMERA_SOCKET") or (installed if Path(installed).is_socket() else camera_socket())
        self.token = uuid4().hex
        self.writer = self.reader_task = None
        self.pending = {}
        self.state = {}
        self.last_snapshot = 0
        self.error = ""
        self.ident = 0
        self.active = False
        self.metadata_source = None

    async def start(self, recipe, simulated):
        try:
            self.reader, self.writer = await asyncio.wait_for(
                asyncio.open_unix_connection(self.path, limit=MAX_MESSAGE), 3)
            self.reader_task = asyncio.create_task(self.read())
            await self.command("start_recording", token=self.token, recipe=dict(id=recipe["id"], name=recipe["name"]),
                               simulated=simulated, sample=self.metadata_source() if self.metadata_source else None,
                               **recipe["imaging"])
            self.active = True
        except (OSError, asyncio.TimeoutError) as exc:
            raise ValueError("Recipe imaging could not connect to the camera service: "+str(exc)) from exc

    async def command(self, action, **fields):
        self.ident += 1
        ident = self.ident
        future = asyncio.get_running_loop().create_future()
        self.pending[ident] = future
        try:
            self.writer.write(json.dumps(dict(id=ident, action=action, **fields), allow_nan=False).encode()+b"\n")
            await self.writer.drain()
            return await asyncio.wait_for(future, 15)
        finally:
            self.pending.pop(ident, None)

    async def read(self):
        try:
            while line := await self.reader.readline():
                message = json.loads(line)
                if message.get("type") == "snapshot":
                    self.state = message
                    self.last_snapshot = time.monotonic()
                elif message.get("type") == "result":
                    future = self.pending.get(message.get("id"))
                    if future and not future.done():
                        if message.get("ok"):
                            future.set_result(message)
                        else:
                            future.set_exception(ValueError(message.get("error", "Camera operation failed")))
        except (OSError, ValueError) as exc:
            self.error = str(exc)
        finally:
            self.error = self.error or "Camera service disconnected during recipe imaging"
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(ValueError(self.error))

    async def watch(self):
        while True:
            await asyncio.sleep(0.1)
            recording = self.state.get("recording", {})
            if self.error or time.monotonic()-self.last_snapshot > 5:
                raise ValueError(self.error or "Camera service stopped responding during recipe imaging")
            if not self.state.get("connected") or not recording.get("active"):
                raise ValueError(recording.get("error") or self.state.get("error") or "Recipe recording stopped unexpectedly")
            if self.metadata_source:
                await self.command("recording_metadata", token=self.token, sample=self.metadata_source())

    async def finish(self, outcome):
        try:
            if self.writer and not self.error:
                result = await self.command("finish_recording", token=self.token, outcome=outcome)
                return result.get("recording", {})
        finally:
            self.active = False
            try:
                if self.writer:
                    self.writer.close()
                    await self.writer.wait_closed()
            finally:
                if self.reader_task:
                    self.reader_task.cancel()
                    await asyncio.gather(self.reader_task, return_exceptions=True)
