"""Private local camera API and bounded binary preview stream."""
from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import logging
import os
import signal
from pathlib import Path

from .camera import CameraWorker, camera_socket
from .config import default_data
from .sessions import clean


async def serve(args):
    path = Path(args.socket)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame_path = Path(str(path)+".frames")
    lock = open(str(path)+".lock", "a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    worker = CameraWorker(args.data, args.simulate)
    clients = set()
    frame_clients = set()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)

    async def write(writer, message):
        writer.write(json.dumps(message, allow_nan=False, separators=(",", ":")).encode()+b"\n")
        await asyncio.wait_for(writer.drain(), 1)

    async def client(reader, writer):
        clients.add(writer)
        write_lock = asyncio.Lock()
        want_features = False
        recording_owner = None
        feature_revision = -1
        def snapshot():
            nonlocal feature_revision
            state = worker.snapshot(include_features=False)
            if want_features and state["featureRevision"] != feature_revision:
                state = worker.snapshot()
                feature_revision = state["featureRevision"]
            return state
        async def snapshots():
            while True:
                async with write_lock:
                    await write(writer, snapshot())
                await asyncio.sleep(0.5)
        publishing = asyncio.create_task(snapshots())
        try:
            while not publishing.done():
                line = await reader.readline()
                if not line:
                    break
                ident = None
                try:
                    payload = {}
                    message = json.loads(line)
                    if not isinstance(message, dict):
                        raise ValueError("Camera request must be an object")
                    ident = message.get("id")
                    # Once accepted, an operation runs to completion even if its client leaves.
                    if message.get("action") == "features_subscribe":
                        enabled = message.get("enabled")
                        if type(enabled) is not bool:
                            raise ValueError("Feature subscription must be true or false")
                        mode = message.get("mode", "basic") if enabled else "none"
                        if mode not in ("none", "basic", "advanced"):
                            raise ValueError("Invalid camera feature mode")
                        want_features = enabled
                        feature_revision = -1
                        await asyncio.shield(asyncio.wrap_future(worker.submit(dict(action="feature_mode", mode=mode))))
                    else:
                        if message.get("action") == "start_recording":
                            recording_owner = message.get("token")
                        if message.get("action") != "recording_metadata":
                            logging.getLogger("rcom.camera").info("Camera request: %s",clean(message))
                        payload = await asyncio.shield(asyncio.wrap_future(worker.submit(message)))
                    result = dict(type="result", id=ident, ok=True, **payload)
                except (ValueError, OSError, RuntimeError) as exc:
                    result = dict(type="result", id=ident, ok=False, error=str(exc))
                async with write_lock:
                    await write(writer, result)
                    await write(writer, snapshot())
        except (ConnectionError, asyncio.TimeoutError, ValueError, OSError):
            pass
        finally:
            publishing.cancel()
            await asyncio.gather(publishing, return_exceptions=True)
            if recording_owner and worker.recording_token == recording_owner:
                try:
                    await asyncio.shield(asyncio.wrap_future(worker.submit(dict(
                        action="finish_recording", token=recording_owner, outcome="controller_disconnected"))))
                except (ValueError, RuntimeError):
                    logging.exception("Recipe recording cleanup failed")
            clients.discard(writer)
            writer.close()

    async def frames(reader, writer):
        frame_clients.add(writer)
        worker.preview_requested = True
        sequence = -1
        try:
            # One request produces at most one frame. The GUI requests another
            # only after consuming the preceding payload, so it cannot fall behind.
            while await reader.readline():
                current, frame = worker.latest()
                header = dict(sequence=current, length=0, width=0, height=0, unchanged=current == sequence)
                pixels = b""
                if current != sequence:
                    sequence = current
                    if frame:
                        pixels = frame["pixels"]
                        header.update(width=frame["width"], height=frame["height"], length=len(pixels))
                writer.write(json.dumps(header, separators=(",", ":")).encode()+b"\n"+pixels)
                await asyncio.wait_for(writer.drain(), 2)
        except (ConnectionError, asyncio.TimeoutError, OSError, ValueError):
            pass
        finally:
            frame_clients.discard(writer)
            worker.preview_requested = bool(frame_clients)
            writer.close()

    listeners = []
    try:
        for endpoint, callback in ((path, client), (frame_path, frames)):
            if endpoint.exists():
                if not endpoint.is_socket():
                    raise RuntimeError(f"Refusing to replace non-socket {endpoint}")
                endpoint.unlink()
            listeners.append(await asyncio.start_unix_server(callback, path=str(endpoint), limit=65536))
            os.chmod(endpoint, 0o600)
        worker.thread.start()
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), 0.5)
            except asyncio.TimeoutError:
                if not worker.thread.is_alive():
                    raise RuntimeError("Camera worker stopped unexpectedly")
    finally:
        worker.shutdown.set()
        for listener in listeners:
            listener.close()
            await listener.wait_closed()
        for writer in clients | frame_clients:
            writer.close()
        if worker.thread.is_alive():
            await asyncio.to_thread(worker.thread.join, 5)
        for endpoint in (path, frame_path):
            if endpoint.is_socket():
                endpoint.unlink()
        lock.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", default=camera_socket())
    parser.add_argument("--data", type=Path, default=default_data())
    parser.add_argument("--simulate", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(serve(args))
    except (OSError, RuntimeError, ValueError) as exc:
        parser.exit(1, f"rcom-camera: {exc}\n")


if __name__ == "__main__":
    main()
