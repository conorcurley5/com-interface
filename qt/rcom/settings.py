"""Pi host settings. Slow OS calls never run on the motion command path."""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from .config import save_json
from .notifications import NotificationSettings
from .sessions import Sessions
from .power import PowerSettings
from .storage import StorageSettings
from .serial_ports import SerialPorts
from .software_update import SoftwareUpdates
from .firmware_update import FirmwareUpdates


async def run_command(*args, timeout=20, environment=None):
    process = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, env=dict(os.environ, LC_ALL="C", **(environment or {})))
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        if process.returncode is None:
            process.kill()
        await process.communicate()
        raise
    if process.returncode:
        raise RuntimeError(stderr.decode(errors="replace").strip() or "System command failed")
    return stdout.decode(errors="replace").strip()


def split_nmcli(line):
    """Parse terse nmcli output, including escaped colons and backslashes."""
    fields, value, escaped = [], [], False
    for char in line:
        if escaped:
            value.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append("".join(value))
            value = []
        else:
            value.append(char)
    fields.append("".join(value))
    return fields


class NetworkSettings:
    def __init__(self, runner=run_command):
        self.runner = runner
        self.state = dict(available=False, reason="Checking Wi-Fi…", interfaces=[], interface="",
                          enabled=False, networks=[], address="", connection="")

    async def nm(self, *args):
        return await self.runner("nmcli", "--wait", "30", *args, timeout=40)

    async def refresh(self, scan=False, interface=None):
        if sys.platform != "linux" or not shutil.which("nmcli"):
            self.state = dict(available=False, reason="Wi-Fi controls require NetworkManager on the Pi.",
                interfaces=[], interface="", enabled=False, networks=[], address="", connection="")
            return
        devices = await self.nm("-t", "-f", "DEVICE,TYPE,STATE", "device", "status")
        interfaces = [row[0] for row in map(split_nmcli, devices.splitlines()) if len(row) == 3 and row[1] == "wifi"]
        if not interfaces:
            self.state.update(available=False, reason="No Wi-Fi adapter detected.", interfaces=[], networks=[], interface="")
            return
        interface = interface or self.state["interface"] or interfaces[0]
        if interface not in interfaces:
            interface = interfaces[0]
        enabled = (await self.nm("radio", "wifi")) == "enabled"
        self.state.update(available=True, reason="", interfaces=interfaces, interface=interface, enabled=enabled)
        if scan and enabled:
            await self.nm("device", "wifi", "rescan", "ifname", interface)
        output = await self.nm("-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY,BSSID", "device", "wifi", "list",
                               "ifname", interface, "--rescan", "no")
        networks = []
        for line in output.splitlines():
            row = split_nmcli(line)
            if len(row) != 5 or not row[1]:
                continue
            networks.append(dict(active=row[0] == "*", ssid=row[1], strength=int(row[2] or 0),
                                 security=row[3] or "Open", bssid=row[4]))
        strongest = {}
        connected_ssids = {network["ssid"] for network in networks if network["active"]}
        for network in networks:
            previous = strongest.get(network["ssid"])
            if previous is None or (network["strength"], network["active"]) > (previous["strength"], previous["active"]):
                strongest[network["ssid"]] = network
        # A connection belongs to the SSID even if another AP has a stronger
        # signal. Keep its connected badge while showing the strongest AP.
        visible = [dict(network, active=ssid in connected_ssids) for ssid, network in strongest.items()]
        self.state["networks"] = sorted(visible, key=lambda n: (not n["active"], -n["strength"], n["ssid"]))
        details = await self.nm("-t", "-f", "IP4.ADDRESS,GENERAL.CONNECTION", "device", "show", interface)
        values = [split_nmcli(line) for line in details.splitlines()]
        self.state["address"] = ", ".join(row[1] for row in values if len(row) == 2 and row[0].startswith("IP4.ADDRESS"))
        self.state["connection"] = next((row[1] for row in values if len(row) == 2 and row[0] == "GENERAL.CONNECTION"), "")

    def interface(self, value):
        if not isinstance(value, str) or value not in self.state["interfaces"]:
            raise ValueError("Select an available Wi-Fi adapter")
        return value

    async def connect(self, message):
        interface = self.interface(message.get("interface"))
        bssid, password = message.get("bssid"), message.get("password", "")
        target = next((n for n in self.state["networks"] if n["bssid"] == bssid), None)
        if not target or not re.fullmatch(r"[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}", bssid):
            raise ValueError("Scan and select a visible network first")
        if not isinstance(password, str) or any(c in password for c in "\n\r\x00") or len(password) > 128:
            raise ValueError("Invalid Wi-Fi password")
        # Reuse NetworkManager's saved profile when no replacement password was entered.
        if not password:
            await self.nm("device", "wifi", "connect", bssid, "ifname", interface)
            return
        security = target["security"]
        if "802.1X" in security or "EAP" in security or "WEP" in security:
            raise ValueError("This network requires a profile configured by your network administrator")
        if not (8 <= len(password) <= 63 or (len(password) == 64 and re.fullmatch(r"[0-9a-fA-F]+", password))):
            raise ValueError("WPA passwords must contain 8–63 characters or 64 hexadecimal digits")
        ident = str(uuid4())
        key_management = "sae" if "WPA3" in security and "WPA2" not in security else "wpa-psk"
        await self.nm("connection", "add", "type", "wifi", "ifname", interface,
            "con-name", "RCOM " + target["ssid"], "connection.uuid", ident,
            "ssid", target["ssid"], "wifi-sec.key-mgmt", key_management, "connection.autoconnect", "no")
        try:
            # Passwords never appear in process arguments, logs or snapshots.
            with tempfile.TemporaryDirectory(prefix="rcom-wifi-") as directory:
                path = Path(directory) / "credentials"
                path.write_text("802-11-wireless-security.psk:" + password + "\n")
                path.chmod(0o600)
                await self.nm("connection", "up", "uuid", ident, "ifname", interface,
                              "ap", bssid, "passwd-file", str(path))
            await self.nm("connection", "modify", "uuid", ident, "connection.autoconnect", "yes")
        except BaseException:
            try:
                await self.nm("connection", "delete", "uuid", ident)
            except (OSError, RuntimeError, asyncio.TimeoutError):
                pass
            raise

    async def action(self, action, message):
        if not self.state["available"]:
            raise ValueError(self.state["reason"])
        interface = self.interface(message.get("interface"))
        if action == "network_connect":
            await self.connect(message)
        elif action == "network_disconnect":
            await self.nm("device", "disconnect", interface)
        elif action == "network_radio":
            if type(message.get("enabled")) is not bool:
                raise ValueError("Wi-Fi enabled must be a boolean")
            await self.nm("radio", "wifi", "on" if message["enabled"] else "off")
        await self.refresh(scan=action == "network_scan", interface=interface)


class DisplaySettings:
    def __init__(self, path, backlight_root=Path("/sys/class/backlight"), runner=run_command):
        self.path, self.root, self.runner = path, backlight_root, runner
        self.preferences = dict(idleDimSeconds=0)
        if path.exists():
            import json
            self.preferences.update(json.loads(path.read_text()))
        if self.preferences["idleDimSeconds"] not in (0, 60, 120, 300, 600):
            raise ValueError("Invalid saved display dim timeout")
        self.state = dict(backlights=[], reason="Checking display controls…", **self.preferences)
        self.ddc_discovered = False
        self.ddc_displays = []

    async def refresh(self):
        controls = []
        for path in sorted(self.root.glob("*")):
            try:
                maximum = int((path / "max_brightness").read_text())
                current = int((path / "brightness").read_text())
                if maximum > 0:
                    controls.append(dict(id=path.name, name=path.name, kind="backlight",
                        brightness=round(current * 100 / maximum), writable=os.access(path / "brightness", os.W_OK)))
            except (OSError, ValueError):
                continue
        if not controls and sys.platform == "linux" and shutil.which("ddcutil"):
            if not self.ddc_discovered:
                output = await self.runner("ddcutil", "detect", "--brief", timeout=15)
                self.ddc_displays = re.findall(r"^Display\s+(\d+)", output, re.M)
                self.ddc_discovered = True
            for number in self.ddc_displays:
                try:
                    output = await self.runner("ddcutil", "--display", number, "getvcp", "10", "--terse", timeout=8)
                    match = re.search(r"VCP\s+10\s+C\s+(\d+)\s+(\d+)", output)
                    if match and int(match[2]) > 0:
                        controls.append(dict(id="ddc-"+number, name="HDMI display "+number, kind="ddc",
                            brightness=round(int(match[1])*100/int(match[2])), maximum=int(match[2]), writable=True))
                except (OSError, RuntimeError, asyncio.TimeoutError):
                    continue
        self.state.update(backlights=controls, **self.preferences)
        self.state["reason"] = "" if controls else "No controllable backlight found. HDMI brightness requires DDC/CI support; idle dimming is still available."

    async def action(self, message):
        values = message.get("display")
        if not isinstance(values, dict) or not values or set(values) - {"id", "brightness", "idleDimSeconds"}:
            raise ValueError("Invalid display settings")
        preferences = dict(self.preferences)
        if "idleDimSeconds" in values:
            seconds = values["idleDimSeconds"]
            if type(seconds) is not int or seconds not in (0, 60, 120, 300, 600):
                raise ValueError("Select a supported idle dim timeout")
            preferences["idleDimSeconds"] = seconds
        if "brightness" in values:
            brightness = values["brightness"]
            if type(brightness) is not int or not 5 <= brightness <= 100:
                raise ValueError("Brightness must be between 5 and 100 percent")
            target = next((item for item in self.state["backlights"] if item["id"] == values.get("id")), None)
            if not target or not target["writable"]:
                raise ValueError("This display has no writable brightness control")
            if target["kind"] == "backlight":
                path = self.root / target["id"]
                maximum = int((path / "max_brightness").read_text())
                (path / "brightness").write_text(str(max(1, round(brightness * maximum / 100))))
            else:
                await self.runner("ddcutil", "--display", target["id"].removeprefix("ddc-"),
                    "setvcp", "10", str(max(1, round(brightness * target["maximum"] / 100))), timeout=10)
            preferences["brightnessId"] = target["id"]
            preferences["brightness"] = brightness
        save_json(self.path, preferences)
        self.preferences = preferences
        await self.refresh()

    async def restore(self):
        await self.refresh()
        if "brightnessId" in self.preferences and any(c["id"] == self.preferences["brightnessId"] and c["writable"] for c in self.state["backlights"]):
            await self.action(dict(display=dict(id=self.preferences["brightnessId"], brightness=self.preferences["brightness"])))


class HostSettings:
    actions = {"settings_refresh", "serial_refresh", "network_scan", "network_connect", "network_disconnect", "network_radio", "display_save", "notifications_save"} | StorageSettings.actions | SoftwareUpdates.actions | FirmwareUpdates.actions | Sessions.actions | PowerSettings.actions

    def __init__(self, data, controller=None):
        self.network = NetworkSettings()
        self.serial = SerialPorts()
        self.display = DisplaySettings(data / "display.json")
        self.notifications = NotificationSettings(data / "notifications.json")
        self.storage = StorageSettings(data, controller, run_command)
        self.updates = SoftwareUpdates(run_command, controller)
        self.firmware = FirmwareUpdates(data, controller)
        self.busy = False
        self.error = ""
        self.notice = ""
        self.task = None
        self.sessions = None
        self.power = PowerSettings(controller,run_command,self.shutdown_blocked)

    def shutdown_blocked(self):
        if self.updates.state["busy"] or self.firmware.state["active"]:
            return "Finish the software or firmware update before shutting down"
        if self.storage.state["busy"]:
            return "Wait for the USB or storage operation before shutting down"
        return ""

    def snapshot(self):
        return dict(power=self.power.state,sessions=self.sessions.snapshot() if self.sessions else dict(available=False,error="Session logging is not initialized"),network=self.network.state, display=self.display.state,
                    notifications=self.notifications.state,
                    serial=self.serial.state,
                    storage=self.storage.state,
                    updates=self.updates.state,
                    firmware=self.firmware.state,
                    busy=self.busy, error=self.error, notice=self.notice)

    async def refresh(self):
        if not self.firmware.state["active"]:
            self.firmware.refresh_setup()
        for component in (self.network, self.display):
            try:
                await component.refresh()
            except (OSError, RuntimeError, ValueError, asyncio.TimeoutError) as exc:
                component.state["reason"] = str(exc) or "Settings request timed out"
                if component is self.network:
                    component.state["available"] = False
        if not self.storage.state["busy"]:
            # Reserve storage while refreshing its current locations.
            self.storage.state["busy"] = True
            try:
                await self.storage.refresh()
            except (OSError, RuntimeError, ValueError, asyncio.TimeoutError) as exc:
                self.storage.state["reason"] = str(exc) or "Storage refresh timed out"
            finally:
                self.storage.state["busy"] = False

    async def run(self):
        self.busy = True
        try:
            await self.display.restore()
        except (OSError, RuntimeError, ValueError, asyncio.TimeoutError) as exc:
            self.error = str(exc) or "Display settings could not be restored"
        finally:
            self.busy = False
        while True:
            if not self.busy:
                self.busy = True
                try:
                    await self.refresh()
                finally:
                    self.busy = False
            await asyncio.sleep(15)

    def dispatch(self, message):
        if self.power.state["busy"] and message.get("action") not in ("sessions_query", "session_event"):
            raise ValueError("Shutdown is in progress")
        if message.get("action") in PowerSettings.actions:
            return self.power.dispatch(message)
        if message.get("action") in Sessions.actions:
            if not self.sessions:
                raise ValueError("Session logging is unavailable")
            return self.sessions.dispatch(message)
        if message.get("action") == "storage_screenshot":
            # Capturing the console does not touch firmware, serial or recipes.
            return self.storage.dispatch(message)
        if message.get("action") == "notifications_save":
            self.notifications.save(message.get("notifications"))
            return dict(accepted=True)
        if message.get("action") in self.firmware.actions:
            if message.get("action") == "firmware_prepare" and (self.storage.state["busy"] or self.updates.state["busy"]):
                raise ValueError("Wait for the storage operation or software update to finish")
            return self.firmware.dispatch(message)
        # Network access is needed to recover an interrupted dependency download.
        # These actions do not access the reserved module serial port or staging.
        network_actions = {"network_scan", "network_connect", "network_disconnect", "network_radio"}
        if self.firmware.state["active"] and message.get("action") not in network_actions:
            raise ValueError("Finish the module firmware update first")
        if message.get("action") in self.updates.actions:
            if self.storage.state["busy"] and message.get("action") != "software_update_check":
                raise ValueError("Wait for the storage operation before updating")
            return self.updates.dispatch(message)
        if self.updates.state["busy"]:
            raise ValueError("Wait for the software update to finish")
        if message.get("action") == "serial_refresh":
            return self.serial.dispatch()
        if message.get("action") in self.storage.actions:
            return self.storage.dispatch(message)
        if self.busy:
            raise ValueError("A settings request is already in progress")
        self.busy, self.error, self.notice = True, "", ""
        async def work():
            try:
                action = message["action"]
                if action == "settings_refresh":
                    await self.refresh()
                elif action == "display_save":
                    await self.display.action(message)
                else:
                    await self.network.action(action, message)
                self.notice = "Settings refreshed" if action == "settings_refresh" else "Display settings saved" if action == "display_save" else "Wi-Fi updated"
            except (OSError, RuntimeError, ValueError, asyncio.TimeoutError) as exc:
                # nmcli errors have no password arguments to echo.
                self.error = str(exc)[:1000] or "Settings request timed out"
                await self.refresh()
            finally:
                self.busy = False
        self.task = asyncio.create_task(work())
        return dict(accepted=True)

    async def close(self):
        await self.power.close()
        await self.firmware.close()
        await self.updates.close()
        await self.serial.close()
        await self.storage.close()
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        if self.sessions:
            await self.sessions.close()
