"""Guided, unprivileged PlatformIO firmware updates with exclusive serial access."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sys
import time

from .config import save_json
from .serial_ports import enumerate_ports
from .standstill import require_update_idle


PIO = Path("/opt/rcom/.venv-pio/bin/pio")


def load_config(path):
    metadata = path.stat()
    if metadata.st_uid != 0 or metadata.st_mode & 0o022:
        raise ValueError("Firmware configuration must be owned by root and not writable by other users")
    values = json.loads(path.read_text())
    if not isinstance(values, dict) or set(values) != {"repository", "branch", "environment", "project"}:
        raise ValueError("Firmware configuration requires repository, branch, environment and project")
    if not isinstance(values["repository"], str) or not re.fullmatch(
            r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", values["repository"]):
        raise ValueError("Use an HTTPS GitHub repository URL without credentials")
    for key in ("branch", "environment"):
        if not isinstance(values[key], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", values[key]):
            raise ValueError(f"Invalid firmware {key}")
    if "/" in values["environment"] or values["environment"] in {".", ".."}:
        raise ValueError("Invalid PlatformIO environment")
    project = values["project"]
    if not isinstance(project, str) or not project or Path(project).is_absolute() or ".." in Path(project).parts:
        raise ValueError("Firmware project must be a relative directory inside the repository")
    return values


def port_identity(port):
    fields = {key: port.get(key) for key in ("device", "vid", "pid", "serialNumber", "location")}
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


class FirmwareUpdates:
    actions = {"firmware_prepare", "firmware_cancel", "firmware_ports", "firmware_flash", "firmware_reconnect", "firmware_exit"}

    def __init__(self, data, controller, config=Path("/etc/rcom/firmware.json"), pio=PIO,
                 discover=enumerate_ports, runner=None):
        self.root = data / "firmware"
        self.path = self.root / "status.json"
        self.stage = self.root / "staging"
        self.controller, self.config_path, self.pio = controller, config, Path(pio)
        self.discover = discover
        self.runner = runner or self.command
        self.task = None
        self.values = None
        self.session_config = None
        self.state = dict(available=False, reason="Checking firmware updater…", phase="idle", active=False,
                          busy=False, serialPaused=False, ports=[], log="", error="", message="",
                          repository="", branch="", environment="", commit="", uploadedCommit="")
        try:
            saved = json.loads(self.path.read_text())
            if isinstance(saved, dict):
                self.session_config = saved.get("sessionConfig")
                for key in ("uploadedCommit", "commit", "log", "message", "error", "phase", "serialPaused"):
                    if key in saved:
                        self.state[key] = saved[key]
                if saved.get("active"):
                    if saved.get("serialPaused"):
                        self.state.update(active=True, phase="reset" if saved.get("phase") == "reset" else "bootloader",
                            error="The previous session ended. No flash was restarted automatically.")
                    else:
                        self.state.update(phase="failed", message="Firmware preparation was interrupted; download again.")
        except (OSError, ValueError):
            pass

    def setup(self):
        """Called after the controller's serial device is assigned, before its pump starts."""
        if self.state["serialPaused"] and not self.controller.device.simulated:
            self.controller.maintenance = "firmware"
            self.controller.device.suspend()
        self.refresh_setup()

    def refresh_setup(self):
        try:
            if sys.platform != "linux":
                raise ValueError("Firmware flashing runs on the Raspberry Pi.")
            if self.controller is None or self.controller.device is None or self.controller.device.simulated:
                raise ValueError("Connect a real RCOM module to update its firmware.")
            values = load_config(self.config_path)
            if self.state["active"] and self.session_config != values:
                raise ValueError("Firmware configuration changed. Close this update flow and download again.")
            if not self.pio.is_file() or not os.access(self.pio, os.X_OK) or not shutil.which("git"):
                raise ValueError("Install Git and the PlatformIO CLI on the Pi first.")
            self.values = values
            self.state.update(available=True, reason="", **{k: values[k] for k in ("repository", "branch", "environment")})
        except (OSError, ValueError) as exc:
            self.state.update(available=False, reason=str(exc))

    def change(self, **values):
        save_json(self.path, dict(self.state, **values))
        self.state.update(values)

    def require_idle(self):
        require_update_idle(self.controller.snapshot())

    async def command(self, *args, timeout=180):
        """Stream bounded output; terminate the entire compiler/uploader group on interruption."""
        environment = dict(os.environ, LC_ALL="C", GIT_TERMINAL_PROMPT="0",
            PLATFORMIO_CORE_DIR=str(self.root / "platformio"), PLATFORMIO_RUN_JOBS="2",
            PLATFORMIO_SETTING_ENABLE_TELEMETRY="No", PLATFORMIO_DISABLE_UPGRADE_CHECK="true")
        process = await asyncio.create_subprocess_exec(*map(str, args), stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            env=environment, start_new_session=True)
        captured = bytearray()

        async def collect():
            while True:
                chunk = await process.stdout.read(4096)
                if not chunk:
                    break
                captured.extend(chunk)
                del captured[:-12000]
                decoded = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", chunk.decode(errors="replace")).replace("\r", "\n")
                self.state["log"] = (self.state["log"] + decoded)[-8000:]
            await process.wait()

        try:
            await asyncio.wait_for(collect(), timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(process.wait(), 5)
            except asyncio.TimeoutError:
                pass
            finally:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await process.wait()
            if isinstance(exc, asyncio.TimeoutError):
                raise asyncio.TimeoutError(
                    f"{Path(str(args[0])).name} timed out after {timeout:g} seconds; see the update log."
                ) from exc
            raise
        if process.returncode:
            raise RuntimeError(f"{Path(str(args[0])).name} exited with code {process.returncode}; see the update log.")
        return captured.decode(errors="replace").strip()

    def project(self):
        if not self.values:
            raise ValueError("Firmware updater is not configured")
        project = (self.stage / self.values["project"]).resolve()
        if not project.is_relative_to(self.stage.resolve()) or not (project / "platformio.ini").is_file():
            raise ValueError("Staged repository has no PlatformIO project at the configured path")
        return project

    def pio_args(self):
        return (self.pio, "run", "--project-dir", self.project(), "--environment", self.values["environment"], "--jobs", "2")

    async def prepare(self):
        # Snapshot config for this session; uploads never refetch source/config.
        await self.runner("git", "check-ref-format", "--branch", self.values["branch"], timeout=10)
        if self.controller.online:
            await self.controller.stop()
        self.change(message="Downloading firmware source from GitHub…")
        self.root.mkdir(parents=True, exist_ok=True)
        if self.stage.exists():
            await asyncio.to_thread(shutil.rmtree, self.stage)
        await self.runner("git", "-c", "credential.interactive=false", "clone", "--depth", "1", "--single-branch",
                          "--branch", self.values["branch"], "--", self.values["repository"], self.stage, timeout=180)
        commit = await self.runner("git", "-C", self.stage, "rev-parse", "HEAD", timeout=10)
        if not re.fullmatch(r"[0-9a-f]{40,64}", commit):
            raise ValueError("Git did not return a valid firmware commit")
        self.change(commit=commit, message="Installing dependencies and building firmware. First-time toolchain downloads can be slow; up to two hours allowed…")
        # PlatformIO installs large toolchains before compiling on the first run.
        # Keep a generous deadline for slow connections; completed packages persist
        # outside staging and are reused on retries and subsequent updates.
        await self.runner(*self.pio_args(), timeout=7200)
        self.require_idle()
        if self.controller.online:
            await self.controller.stop()
        self.controller.device.suspend()
        self.change(phase="bootloader", busy=False, serialPaused=True, ports=[], message="Firmware ready. Put the RCOM module into bootloader mode.")

    async def ports(self):
        ports = await asyncio.to_thread(self.discover)
        # RCOM uses the ESP32-S3 native USB interface. Do not offer unrelated UARTs.
        candidates = [dict(port, id=port_identity(port)) for port in ports if port.get("vid") == 0x303A]
        self.change(ports=candidates, busy=False,
                    message="Select the RCOM module, then flash." if candidates else "No Espressif USB device detected. Repeat the RST/BOOT sequence and refresh.")

    async def flash(self, ident):
        selected = next((p for p in self.state["ports"] if p["id"] == ident), None)
        if not selected:
            raise ValueError("Refresh devices and select the RCOM module before flashing")
        current = await asyncio.to_thread(self.discover)
        port = next((p for p in current if p.get("vid") == 0x303A and port_identity(p) == ident), None)
        if port is None:
            self.state["ports"] = []
            raise ValueError("The selected module disconnected or changed; refresh devices and select it again")
        if not self.controller.device.suspended:
            raise ValueError("The control service has not released the serial port")
        self.project()
        self.change(message="Flashing firmware. Keep USB and power connected…")
        await self.runner(*self.pio_args(), "--target", "nobuild", "--target", "upload",
                          "--upload-port", port["device"], timeout=300)
        self.change(phase="reset", busy=False, uploadedCommit=self.state["commit"], ports=[],
                    message="Firmware upload succeeded. Press and release RST only, then reconnect.")

    async def reconnect(self):
        self.change(serialPaused=False, message="Reconnecting to the module's normal serial port…")
        self.controller.device.resume()
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self.controller.online and not self.controller.busy:
                self.finish("completed", "Firmware uploaded and module reconnected. Recover the connection before motion.")
                return
            await asyncio.sleep(0.25)
        self.finish("uploaded", "Firmware uploaded; normal communication is not yet verified. Check the runtime serial port under Instrument → Connection.")

    def finish(self, phase, message):
        self.change(phase=phase, active=False, busy=False, serialPaused=False, ports=[], message=message)
        self.controller.device.resume()
        self.controller.maintenance = ""
        self.controller.recovery_required = True

    def dispatch(self, message):
        action = message["action"]
        if action == "firmware_cancel":
            if not self.state["active"] or self.state["phase"] != "preparing" or self.state["serialPaused"]:
                raise ValueError("Only firmware download/build can be cancelled; wait for flashing or reconnection to finish")
            preparation = self.task
            self.change(phase="cancelling", busy=True, message="Cancelling firmware download/build…")
            if preparation and not preparation.done():
                preparation.cancel()

            async def cancel_preparation():
                if preparation:
                    # The command runner terminates its process group before the
                    # instrument reservation can be released or a retry accepted.
                    await asyncio.gather(preparation, return_exceptions=True)
                self.finish("cancelled", "Firmware download/build cancelled. Completed packages are kept for the next attempt.")
                self.change(error="")

            self.task = asyncio.create_task(cancel_preparation())
            return dict(accepted=True)
        if self.task and not self.task.done():
            raise ValueError("Wait for the current firmware operation to finish")
        if action == "firmware_exit":
            if self.state["busy"]:
                raise ValueError("Wait for the current firmware operation to finish")
            self.finish("idle", "Update flow closed. Press RST only if needed; recover the connection before motion.")
            return dict(accepted=True)
        if action == "firmware_prepare":
            if self.state["active"]:
                raise ValueError("Finish or close the current firmware update first")
            self.refresh_setup()
            if not self.state["available"]:
                raise ValueError(self.state["reason"])
            if message.get("physicalStopped") is not True:
                raise ValueError("Confirm that the instrument is physically stopped before updating")
            self.require_idle()
            self.session_config = dict(self.values)
            self.change(active=True, busy=True, phase="preparing", error="", log="", ports=[], commit="", sessionConfig=self.session_config, message="Preparing firmware update…")
            self.controller.maintenance = "firmware"
            work = self.prepare
        elif action in {"firmware_ports", "firmware_flash"}:
            if self.state["phase"] not in {"bootloader", "flash_failed"} or not self.state["active"]:
                raise ValueError("Download and build the firmware before selecting a bootloader device")
            if action == "firmware_flash" and not self.state["available"]:
                raise ValueError(self.state["reason"])
            if action == "firmware_flash" and not any(p["id"] == message.get("portId") for p in self.state["ports"]):
                raise ValueError("Select the RCOM module from the refreshed device list")
            self.change(busy=True, phase="flashing" if action == "firmware_flash" else "bootloader", error="")
            work = (lambda: self.flash(message.get("portId"))) if action == "firmware_flash" else self.ports
        elif action == "firmware_reconnect":
            if self.state["phase"] != "reset":
                raise ValueError("Flash the module before reconnecting")
            self.change(busy=True, phase="reconnecting", error="")
            work = self.reconnect
        else:
            raise ValueError("Unknown firmware update action")

        async def perform():
            try:
                await work()
            except asyncio.CancelledError:
                if self.state["phase"] != "cancelling":
                    self.change(busy=False, error="Firmware operation interrupted. No automatic flash retry was attempted.")
                raise
            except (OSError, RuntimeError, ValueError, asyncio.TimeoutError) as exc:
                error = str(exc)[:1000] or "Firmware operation timed out; see the update log."
                if self.state["serialPaused"]:
                    self.change(phase="flash_failed", busy=False, error=error, message="Update did not finish. Refresh devices to retry, or close the update flow.")
                else:
                    self.finish("failed", "Firmware update did not finish.")
                    self.change(error=error)
        self.task = asyncio.create_task(perform())
        return dict(accepted=True)

    async def close(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
