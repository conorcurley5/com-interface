"""Instrument files and USB volumes, independent of the motion dispatcher."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import stat
import sys
import threading
import time
from pathlib import Path
from uuid import uuid4

from .config import Config, save_json
from .recipes import RecipeStore, validate_recipe
from .screenshots import import_screenshot, screenshot_cache

CATEGORIES = ("recipes", "videos", "images", "diagnostics")
MAX_ENTRIES = 500
CHUNK = 1024 * 1024
USB_MOUNT_ROOTS = (Path("/media"), Path("/run/media"), Path("/mnt"))
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".gif", ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".m4v", ".mov", ".avi", ".mkv", ".webm", ".mpg", ".mpeg"}


def media_kind(path):
    extension = Path(path).suffix.lower()
    return "image" if extension in IMAGE_EXTENSIONS else "video" if extension in VIDEO_EXTENSIONS else ""


def component(value):
    if (not isinstance(value, str) or not value or value in (".", "..") or value.startswith(".")
            or len(value) > 240 or any(c in value for c in "/\\") or any(ord(c) < 32 for c in value)):
        raise ValueError("Use a file or folder name without slashes or control characters")
    return value


def directory(root: Path, relative):
    if not isinstance(relative, str) or relative.startswith("/"):
        raise ValueError("Invalid folder path")
    path = root
    if path.is_symlink():
        raise ValueError("Symbolic links are not supported")
    for name in relative.split("/") if relative else []:
        path = path / component(name)
        if path.is_symlink():
            raise ValueError("Symbolic links are not supported")
    if not path.is_dir():
        raise ValueError("Folder is no longer available")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("Folder is outside the selected storage location")
    return path


def file_info(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def entries(path):
    result = []
    with os.scandir(path) as files:
        for entry in files:
            if entry.name.startswith(".") or entry.is_symlink():
                continue
            try:
                info = entry.stat(follow_symlinks=False)
                if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)):
                    continue
                item = dict(name=entry.name, directory=stat.S_ISDIR(info.st_mode),
                    size=info.st_size if stat.S_ISREG(info.st_mode) else 0, modified=int(info.st_mtime))
                kind = media_kind(entry.name) if stat.S_ISREG(info.st_mode) else ""
                if kind:
                    item.update(previewKind=kind, previewUrl=Path(entry.path).absolute().as_uri())
                result.append(item)
            except FileNotFoundError:
                continue
    result.sort(key=lambda e: (not e["directory"], e["name"].casefold()))
    return result[:MAX_ENTRIES], len(result) > MAX_ENTRIES


def usb_volumes(data):
    """Only filesystem-bearing USB devices; exclude an entire system disk tree."""
    result = []
    def flattened(node):
        return [node] + [child for n in node.get("children", []) for child in flattened(n)]
    for disk in data.get("blockdevices", []):
        nodes = flattened(disk)
        if any(m and (m in ("/", "/usr", "/var", "[SWAP]") or m.startswith("/boot"))
               for node in nodes for m in node.get("mountpoints", []) or []):
            continue
        def walk(node, usb=False):
            usb = usb or node.get("tran") == "usb"
            if usb and node.get("fstype") and node.get("type") in ("disk", "part") and node["fstype"] not in ("swap", "crypto_LUKS", "LVM2_member"):
                mounts = [p for p in node.get("mountpoints", []) or [] if p]
                # A filesystem may also have bind mounts. Keep a supported mount
                # instead of treating every multi-mounted volume as unbrowsable.
                mount = next((p for p in mounts if ".." not in Path(p).parts and any(
                    Path(p).is_relative_to(base) and Path(p) != base for base in USB_MOUNT_ROOTS)), "")
                result.append(dict(device=node["path"], uuid=node.get("uuid") or "", label=node.get("label") or node["name"],
                    size=int(node.get("size") or 0), filesystem=node["fstype"], mounted=bool(mounts),
                    mount=mount, readonly=bool(node.get("ro")),
                    reason="" if not mounts or mount else "Mount this volume under /media, /run/media or /mnt to browse it."))
            for child in node.get("children", []):
                walk(child, usb)
        walk(disk)
    return result


class StorageSettings:
    actions = {"storage_refresh", "storage_browse", "storage_mount", "storage_unmount", "storage_mkdir",
               "storage_transfer", "storage_cancel", "storage_diagnostics", "storage_screenshot"}

    def __init__(self, data, controller=None, runner=None):
        self.data = Path(data).resolve()
        self.controller, self.runner = controller, runner
        self.screenshot_inbox = screenshot_cache()
        self.store = controller.store if controller else RecipeStore(self.data / "recipes", Config())
        # Existing recipes stay in their established directory; simulation stays isolated.
        media = self.data / "simulation-files" if self.store.directory.name == "simulation-recipes" else self.data
        self.roots = {name: self.store.directory if name == "recipes" else media / name for name in CATEGORIES}
        for root in self.roots.values():
            root.mkdir(parents=True, exist_ok=True)
        self.category, self.local_relative, self.usb_relative, self.device = "recipes", "", "", ""
        self.state = dict(root=str(self.data), screenshotInbox=str(self.screenshot_inbox), lastScreenshot="", categories=[dict(id=name, path=str(path)) for name, path in self.roots.items()],
            available=False, reason="Checking USB devices…", volumes=[], category=self.category, device="",
            busy=False, error="", notice="", progress=dict(done=0,total=0,files=0,count=0,name="",phase=""),
            local=dict(path=str(self.roots["recipes"]), relative="", entries=[], truncated=False),
            usb=dict(path="", relative="", entries=[], truncated=False), capacity=dict(total=0,free=0))
        self.task = None
        self.cancel = threading.Event()

    async def discover(self):
        if sys.platform != "linux" or not shutil.which("lsblk") or not shutil.which("udisksctl"):
            self.state.update(available=False, reason="USB mounting requires UDisks2 on the Pi.", volumes=[])
            return
        output = await self.runner("lsblk", "--json", "--bytes", "--output",
            "NAME,PATH,TYPE,TRAN,FSTYPE,LABEL,UUID,SIZE,MOUNTPOINTS,RO", timeout=10)
        volumes = usb_volumes(json.loads(output))
        self.state.update(available=True, reason="" if volumes else "Insert a USB drive to transfer files.", volumes=volumes)

    def volume(self, device=None, mounted=False):
        item = next((v for v in self.state["volumes"] if v["device"] == (device or self.device)), None)
        if item is None:
            raise ValueError("Select an available USB volume")
        if mounted and not item["mount"]:
            raise ValueError(item["reason"] or "Mount the selected USB volume first")
        if mounted and not Path(item["mount"]).is_mount():
            raise ValueError("The USB volume is no longer mounted")
        return item

    def locations(self):
        local = directory(self.roots[self.category], self.local_relative)
        volume = self.volume(mounted=True)
        usb = directory(Path(volume["mount"]), self.usb_relative)
        if local.resolve().is_relative_to(usb.resolve()) or usb.resolve().is_relative_to(self.data):
            raise ValueError("Local and USB storage must be separate locations")
        return local, usb, volume

    def list_files(self):
        local = directory(self.roots[self.category], self.local_relative)
        files, truncated = entries(local)
        usage = shutil.disk_usage(local)
        self.state.update(category=self.category, device=self.device,
            local=dict(path=str(local), relative=self.local_relative, entries=files, truncated=truncated),
            capacity=dict(total=usage.total, free=usage.free))
        self.state["usb"] = dict(path="", relative="", entries=[], truncated=False, error="")
        item = next((v for v in self.state["volumes"] if v["device"] == self.device), None)
        if item and item["mounted"]:
            try:
                if not item["mount"]:
                    raise ValueError(item["reason"])
                if not Path(item["mount"]).is_mount():
                    raise ValueError("USB mount is not visible to the control service. Check the storage service configuration.")
                try:
                    path = directory(Path(item["mount"]), self.usb_relative)
                except ValueError:
                    self.usb_relative = ""
                    path = directory(Path(item["mount"]), "")
                files, truncated = entries(path)
                usage = shutil.disk_usage(path)
                self.state["usb"] = dict(path=str(path), relative=self.usb_relative, entries=files,
                    truncated=truncated, free=usage.free, total=usage.total, writable=not item["readonly"] and os.access(path, os.W_OK), error="")
            except PermissionError:
                self.state["usb"]["error"] = "The control service cannot read this USB volume. Check its file and folder permissions for the rcom account."
            except (ValueError, OSError) as exc:
                self.state["usb"]["error"] = str(exc)

    async def refresh(self):
        await self.discover()
        if self.device not in [v["device"] for v in self.state["volumes"]]:
            self.device = self.state["volumes"][0]["device"] if self.state["volumes"] else ""
            self.usb_relative = ""
        await asyncio.to_thread(self.list_files)

    def progress(self, **values):
        self.state["progress"] = dict(self.state["progress"], **values)

    def check_cancel(self):
        if self.cancel.is_set():
            raise InterruptedError("Transfer cancelled; completed files are kept")

    def copy_file(self, source, destination, move, report):
        self.check_cancel()
        source_fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        created, committed = False, False
        destination_identity = None
        try:
            with os.fdopen(source_fd, "rb") as reader:
                original = os.fstat(reader.fileno())
                if not stat.S_ISREG(original.st_mode):
                    raise ValueError("Only regular files can be transferred")
                target_fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                created = True
                destination_identity = file_info(os.fstat(target_fd))[:2]
                digest = hashlib.sha256()
                with os.fdopen(target_fd, "wb") as writer:
                    while True:
                        self.check_cancel()
                        chunk = reader.read(CHUNK)
                        if not chunk:
                            break
                        writer.write(chunk)
                        digest.update(chunk)
                        report(len(chunk))
                    writer.flush()
                    os.fsync(writer.fileno())
                if file_info(original) != file_info(os.fstat(reader.fileno())):
                    raise ValueError(f"{source.name} changed during transfer; source was kept")
                verify = hashlib.sha256()
                with destination.open("rb") as saved:
                    while True:
                        self.check_cancel()
                        chunk = saved.read(CHUNK)
                        if not chunk:
                            break
                        verify.update(chunk)
                if verify.digest() != digest.digest():
                    raise OSError("Transfer verification failed; source was kept")
                self.locations()
                if file_info(destination.lstat())[:2] != destination_identity:
                    raise ValueError("Destination changed during verification; source was kept")
                parent_fd = os.open(destination.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                try:
                    os.fsync(parent_fd)
                finally:
                    os.close(parent_fd)
                self.check_cancel()
                if file_info(original) != file_info(source.lstat()):
                    raise ValueError("Source changed during transfer; source was kept")
                # Complete files remain available if removing the source fails.
                committed = True
                if move:
                    source.unlink()
        finally:
            if created and not committed:
                try:
                    if file_info(destination.lstat())[:2] == destination_identity:
                        destination.unlink()
                except FileNotFoundError:
                    pass

    def transfer(self, message, loop):
        expected = dict(category=self.category, local=self.local_relative, usb=self.usb_relative,
                        device=self.device, uuid=self.volume()["uuid"])
        if message.get("context") != expected:
            raise ValueError("Storage location changed; select the files again")
        direction, mode = message.get("direction"), message.get("mode")
        if direction not in ("export", "import") or mode not in ("copy", "move"):
            raise ValueError("Select a copy or move direction")
        names = message.get("names")
        if not isinstance(names, list) or not 1 <= len(names) <= 100 or len(set(map(str,names))) != len(names):
            raise ValueError("Select between 1 and 100 files")
        names = [component(name) for name in names]
        local, usb, volume = self.locations()
        source, destination = (local, usb) if direction == "export" else (usb, local)
        if (direction == "export" or mode == "move") and volume["readonly"]:
            raise ValueError("This USB volume is read-only")
        import_recipes = direction == "import" and self.category == "recipes"
        jobs, seen = [], set()
        # Preflight all collisions and recipes before any files are written.
        for name in names:
            path = source / name
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("Select regular files; folders and links cannot be transferred")
            recipe = None
            destination_name = name
            if import_recipes:
                if path.suffix.lower() != ".json" or info.st_size > 65536:
                    raise ValueError("Recipe imports must be JSON files smaller than 64 KiB")
                with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "r") as handle:
                    if file_info(os.fstat(handle.fileno())) != file_info(info):
                        raise ValueError("Recipe source changed before import")
                    contents = handle.read(65537)
                    if len(contents) > 65536 or file_info(os.fstat(handle.fileno())) != file_info(info):
                        raise ValueError("Recipe source changed or exceeds 64 KiB")
                recipe = validate_recipe(json.loads(contents), self.store.config)
                destination_name = recipe["id"]+".json"
            target = destination / destination_name
            if target.exists() or target.is_symlink() or destination_name in seen:
                raise ValueError(f"{destination_name} already exists at the destination; nothing was overwritten")
            seen.add(destination_name)
            jobs.append((path, target, recipe, info))
        if import_recipes and len(list(local.glob("*.json"))) + len(jobs) > 100:
            raise ValueError("The 100-recipe limit would be exceeded")
        total = sum(job[3].st_size for job in jobs)
        if shutil.disk_usage(destination).free < total + 1024*1024:
            raise OSError("Insufficient free space at the destination")
        done, completed = 0, 0
        def report(count):
            nonlocal done
            done += count
            loop.call_soon_threadsafe(lambda value=done: self.progress(done=value))
        loop.call_soon_threadsafe(lambda: self.progress(done=0,total=total,count=len(jobs),files=0,phase="Transferring"))
        try:
            for path, target, recipe, original in jobs:
                self.check_cancel()
                # Recheck both directories and the mount before each file.
                self.locations()
                if file_info(path.lstat()) != file_info(original):
                    raise ValueError(f"{path.name} changed before transfer")
                loop.call_soon_threadsafe(lambda name=path.name: self.progress(name=name))
                if recipe is not None:
                    # Persist the validated schema with the application's atomic recipe writer.
                    self.store.save(recipe)
                    if mode == "move":
                        self.locations()
                        if file_info(path.lstat()) != file_info(original):
                            raise ValueError("Recipe source changed; the imported copy was kept")
                        self.check_cancel()
                        path.unlink()
                    report(original.st_size)
                else:
                    self.copy_file(path, target, mode == "move", report)
                completed += 1
                loop.call_soon_threadsafe(lambda value=completed: self.progress(files=value))
        except Exception as exc:
            raise RuntimeError(f"{completed}/{len(jobs)} files completed. {exc}") from exc
        return f"{'Moved' if mode == 'move' else 'Copied'} {completed} file{'s' if completed != 1 else ''}"

    async def worker(self, function, *args):
        task = asyncio.create_task(asyncio.to_thread(function, *args))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            self.cancel.set()
            await asyncio.gather(task, return_exceptions=True)
            raise

    async def action(self, message):
        action = message["action"]
        if action == "storage_screenshot":
            name = await self.worker(import_screenshot, self.screenshot_inbox, self.roots["images"], message.get("name"))
            self.state["lastScreenshot"] = name
            return "Screenshot saved in Images: "+name
        if action == "storage_diagnostics":
            values = self.controller.snapshot() if self.controller else dict(message="No instrument controller attached")
            values["capturedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            path = self.roots["diagnostics"] / ("diagnostics-"+time.strftime("%Y%m%d-%H%M%S")+"-"+str(uuid4())[:8]+".json")
            await self.worker(save_json, path, values)
            self.category, self.local_relative = "diagnostics", ""
            return "Diagnostic snapshot saved"
        await self.discover()
        if action == "storage_browse":
            side = message.get("side")
            relative = message.get("path", "")
            if side == "local":
                category = message.get("category", self.category)
                if category not in CATEGORIES or (category == "recipes" and relative):
                    raise ValueError("Select an instrument storage folder")
                directory(self.roots[category], relative)
                self.category, self.local_relative = category, relative
            elif side == "usb":
                device = message.get("device", self.device)
                volume = self.volume(device)
                if volume["mount"]:
                    directory(Path(volume["mount"]), relative)
                elif relative:
                    raise ValueError("Mount the USB volume first")
                self.device, self.usb_relative = device, relative
            else:
                raise ValueError("Select local or USB storage")
        elif action in ("storage_mount", "storage_unmount"):
            volume = self.volume(message.get("device"))
            await self.runner("udisksctl", "mount" if action == "storage_mount" else "unmount",
                "--block-device", volume["device"], "--no-user-interaction", timeout=40)
            self.device, self.usb_relative = volume["device"], ""
            if action == "storage_mount":
                # UDisks can finish before its mount is visible in the service's
                # filesystem namespace. Confirm discovery and listing before success.
                for attempt in range(5):
                    await self.refresh()
                    if self.device == volume["device"] and self.state["usb"]["path"]:
                        break
                    if attempt < 4:
                        await asyncio.sleep(0.2)
                else:
                    raise ValueError(self.state["usb"].get("error") or
                        "The mount command completed, but the USB volume is not visible to the control service. Check the storage service configuration.")
        elif action == "storage_mkdir":
            side = message.get("side")
            if side == "local":
                if self.category == "recipes":
                    raise ValueError("Recipes are stored directly in the Recipes folder")
                target = directory(self.roots[self.category], self.local_relative)
            elif side == "usb":
                _, target, volume = self.locations()
                if volume["readonly"]:
                    raise ValueError("This USB volume is read-only")
            else:
                raise ValueError("Select local or USB storage")
            (target / component(message.get("name"))).mkdir()
        elif action == "storage_transfer":
            return await self.worker(self.transfer, message, asyncio.get_running_loop())
        return "Storage refreshed" if action == "storage_refresh" else "USB mounted" if action == "storage_mount" else "USB unmounted; this volume can be removed" if action == "storage_unmount" else "Folder created" if action == "storage_mkdir" else ""

    def dispatch(self, message):
        if message["action"] == "storage_cancel":
            self.cancel.set()
            return dict(accepted=True)
        if self.state["busy"]:
            raise ValueError("Wait for the current storage operation")
        recipe_job = message["action"] == "storage_transfer" and self.category == "recipes"
        if recipe_job and self.controller:
            if self.controller.busy or self.controller.status.get("busy"):
                raise ValueError("Wait for the instrument operation before transferring recipes")
            self.controller.recipe_storage_busy = True
        self.cancel.clear()
        self.state.update(busy=True,error="",notice="",progress=dict(done=0,total=0,files=0,count=0,name="",phase=""))
        async def work():
            try:
                self.state["notice"] = await self.action(message)
            except (ValueError, TypeError, KeyError, OSError, RuntimeError, asyncio.TimeoutError) as exc:
                self.state["error"] = str(exc)[:1000] or "Storage request timed out"
            finally:
                if recipe_job and self.controller:
                    self.controller.recipes = self.controller.store.list()
                    self.controller.recipe_storage_busy = False
                try:
                    await self.refresh()
                except (ValueError, OSError, RuntimeError, asyncio.TimeoutError) as exc:
                    self.state["error"] = self.state["error"] or str(exc)
                self.state["busy"] = False
        self.task = asyncio.create_task(work())
        return dict(accepted=True)

    async def close(self):
        self.cancel.set()
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
