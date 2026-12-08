from __future__ import annotations

import argparse
import asyncio
import fcntl
import json
import logging
import os
import signal
from pathlib import Path

from .config import Config, default_data, default_socket
from .controller import Controller
from .protocol import SerialDevice
from .recipes import RecipeStore
from .simulator import SimulatedDevice
from .settings import HostSettings
from .sessions import Sessions

LOG = logging.getLogger(__name__)


class Server:
    def __init__(self, controller, settings=None):
        self.controller = controller
        self.settings = settings
        self.clients = set()

    def snapshot(self):
        snapshot = self.controller.snapshot()
        if self.settings:
            snapshot["hostSettings"] = self.settings.snapshot()
        return snapshot

    async def send(self, writer, message):
        writer.write((json.dumps(message, allow_nan=False, separators=(",", ":"))+"\n").encode())
        await asyncio.wait_for(writer.drain(), 1)

    async def client(self, reader, writer):
        self.clients.add(writer)
        try:
            await self.send(writer, self.snapshot())
            while True:
                line = await reader.readline()
                if not line:
                    break
                ident = None
                action = ""
                sessions = self.settings.sessions if self.settings else None
                try:
                    message = json.loads(line)
                    if not isinstance(message, dict):
                        raise ValueError("Console request must be an object")
                    ident = message.get("id")
                    if not isinstance(message.get("action"),str):
                        raise ValueError("An action is required")
                    action = message["action"]
                    if sessions and action not in Sessions.actions:
                        sessions.add("update" if "update" in action or action.startswith("firmware") else "control", "info", "command", "Request: "+str(action), message)
                    if self.settings and message.get("action") in self.settings.actions:
                        result = self.settings.dispatch(message)
                    else:
                        if self.settings and self.settings.updates.state["busy"] and message.get("action") != "stop":
                            raise ValueError("Wait for the software update to finish")
                        if self.settings and self.settings.firmware.state["active"] and message.get("action") != "stop":
                            raise ValueError("Finish the module firmware update first")
                        result = await self.controller.dispatch(message)
                    reply = dict(type="result", id=ident, ok=True, **result)
                except (ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
                    reply = dict(type="result", id=ident, ok=False, error=str(exc))
                if sessions and action not in Sessions.actions:
                    sessions.add("update" if "update" in action or action.startswith("firmware") else "control", "info" if reply["ok"] else "error", "result", "Result: "+str(action),reply)
                await self.send(writer, reply)
        except (ConnectionError, asyncio.TimeoutError, ValueError, OSError):
            pass
        finally:
            self.clients.discard(writer)
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    async def broadcast(self):
        while True:
            snapshot = self.snapshot()
            for writer in tuple(self.clients):
                try:
                    await self.send(writer, snapshot)
                except (ConnectionError, asyncio.TimeoutError, OSError):
                    writer.close()
                    self.clients.discard(writer)
            await asyncio.sleep(0.2)


async def serve(args):
    data = Path(args.data)
    settings_path = data / ("simulation-instrument.json" if args.simulate else "instrument.json")
    config = Config.load(args.config, settings_path)
    if args.simulate and config.homing_method is None:
        from dataclasses import replace
        config = replace(config, homing_method=35)
    # Deliberately isolate simulation recipes from instrument recipes.
    store = RecipeStore(data / ("simulation-recipes" if args.simulate else "recipes"), config)
    controller = Controller(config, store, settings_path)
    settings = HostSettings(data, controller)
    controller.device = (SimulatedDevice(controller.on_status, controller.on_link) if args.simulate else
        SerialDevice(config.port, config.baud, controller.on_status, controller.on_link))
    settings.firmware.setup()
    socket = Path(args.socket)
    socket.parent.mkdir(parents=True, exist_ok=True)
    lock = open(str(socket)+".lock", "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise RuntimeError(f"A control service already owns {socket}")
    tasks = []
    try:
        try:
            settings.sessions=Sessions(data/("simulation-sessions" if args.simulate else "sessions"),controller)
            settings.sessions.settings=settings
        except Exception as exc:
            LOG.error("Session logging could not start: %s",exc)
        if socket.exists():
            if not socket.is_socket():
                raise RuntimeError(f"Refusing to replace a non-socket file: {socket}")
            socket.unlink()
        server = Server(controller, settings)
        listener = await asyncio.start_unix_server(server.client, path=str(socket), limit=65536)
        os.chmod(socket, 0o600)
        shutdown = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, shutdown.set)
        tasks = [asyncio.create_task(controller.device.run()), asyncio.create_task(controller.monitor()),
                 asyncio.create_task(server.broadcast()), asyncio.create_task(settings.run()),
                 asyncio.create_task(settings.updates.run()),
                 asyncio.create_task(settings.serial.run())]
        if settings.sessions:
            tasks.extend((asyncio.create_task(settings.sessions.sample()),asyncio.create_task(settings.sessions.journal())))
        # An unexpected worker failure must restart the whole service under systemd.
        for task in tasks[:6]:
            task.add_done_callback(lambda task: shutdown.set())
        LOG.info("RCOM service listening at %s (%s)", socket, "SIMULATION" if args.simulate else config.port)
        async with listener:
            await shutdown.wait()
            try:
                await asyncio.wait_for(controller.stop(), 20)
            except Exception as exc:
                LOG.error("Shutdown stop could not be verified: %s", exc)
        failures = [task.exception() for task in tasks if task.done() and not task.cancelled()]
        if any(failures):
            raise RuntimeError(f"Service worker failed: {failures}")
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await settings.close()
        if socket.is_socket():
            socket.unlink()
        lock.close()


def main():
    parser = argparse.ArgumentParser(description="RCOM headless instrument service")
    parser.add_argument("--config", default=os.environ.get("RCOM_CONFIG"))
    parser.add_argument("--socket", default=default_socket())
    parser.add_argument("--data", default=str(default_data()))
    parser.add_argument("--simulate", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(serve(args))
    except (ValueError, RuntimeError, OSError) as exc:
        parser.exit(1, f"RCOM: {exc}\n")


if __name__ == "__main__":
    main()
