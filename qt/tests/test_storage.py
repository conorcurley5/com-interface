from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from rcom.config import Config
from rcom.controller import Controller
from rcom.daemon import Server
from rcom.recipes import RecipeStore
from rcom.settings import HostSettings
from rcom.storage import CHUNK, StorageSettings, directory, entries, usb_volumes
from rcom.screenshots import PNG_SIGNATURE


def disk(name, tran="usb", mount=None):
    return dict(name=name,path="/dev/"+name,type="disk",tran=tran,fstype=None,
        mountpoints=[],children=[dict(name=name+"1",path="/dev/"+name+"1",type="part",tran=None,
        fstype="exfat",label="USB",uuid="usb-id",size=4000000,ro=False,mountpoints=[mount])])


class DiscoveryTests(unittest.TestCase):
    def test_only_usb_filesystems_and_never_system_disk(self):
        volumes = usb_volumes(dict(blockdevices=[disk("sda"),disk("nvme0n1",tran="nvme"),disk("sdb",mount="/")]))
        self.assertEqual([v["device"] for v in volumes], ["/dev/sda1"])
        self.assertFalse(volumes[0]["mounted"])

    def test_existing_mounts_must_be_in_external_mount_directories(self):
        for mount, expected in (("/media/rcom/USB",True),("/run/media/rcom/USB",True),("/mnt/USB",True),("/etc",False),("/media",False)):
            with self.subTest(mount=mount):
                result = usb_volumes(dict(blockdevices=[disk("sda",mount=mount)]))[0]
                self.assertEqual(bool(result["mount"]), expected)
                self.assertTrue(result["mounted"])

    def test_parent_usb_transport_applies_to_all_partitions(self):
        data = disk("sda")
        data["children"].append(dict(data["children"][0],path="/dev/sda2",name="sda2"))
        self.assertEqual(len(usb_volumes(dict(blockdevices=[data]))),2)

    def test_multiple_mount_paths_keep_a_supported_external_mount(self):
        for mounts in (("/srv/archive", "/media/rcom/USB"),
                       ("/media/rcom/USB", "/mnt/USB"),
                       ("/media/rcom/USB", "/media/rcom/USB")):
            with self.subTest(mounts=mounts):
                data = disk("sda")
                data["children"][0]["mountpoints"] = list(mounts)
                volume = usb_volumes(dict(blockdevices=[data]))[0]
                self.assertTrue(volume["mounted"])
                self.assertEqual(volume["mount"], "/media/rcom/USB")
                self.assertFalse(volume["reason"])

    def test_mount_path_cannot_escape_external_directories(self):
        volume = usb_volumes(dict(blockdevices=[disk("sda",mount="/media/../etc")]))[0]
        self.assertTrue(volume["mounted"])
        self.assertFalse(volume["mount"])


class StorageTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data, self.usb = self.root/"data", self.root/"usb"
        self.usb.mkdir()
        config = Config()
        self.controller = Controller(config,RecipeStore(self.data/"recipes",config))
        self.runner = AsyncMock(return_value="")
        self.storage = StorageSettings(self.data,self.controller,self.runner)
        self.storage.device = "/dev/sda1"
        self.volume = dict(device="/dev/sda1",uuid="test-usb",label="Test USB",size=1000000,
            filesystem="exfat",mounted=True,mount=str(self.usb),readonly=False,reason="")
        async def discover():
            self.storage.state.update(available=True,reason="",volumes=[self.volume])
        self.storage.discover = discover
        self.mount_patch = patch("rcom.storage.Path.is_mount",return_value=True)
        self.mount_patch.start()
        await self.storage.refresh()

    async def asyncTearDown(self):
        await self.storage.close()
        self.mount_patch.stop()
        self.temp.cleanup()

    def message(self, **values):
        return dict(action="storage_transfer",direction="export",mode="copy",names=["sample.dat"],
            context=dict(category=self.storage.category,local=self.storage.local_relative,
                usb=self.storage.usb_relative,device=self.storage.device,uuid=self.volume["uuid"]), **values)

    async def command(self, message):
        self.storage.dispatch(message)
        await self.storage.task
        return self.storage.state["error"]

    async def category(self, name):
        error = await self.command(dict(action="storage_browse",side="local",category=name,path=""))
        self.assertFalse(error,error)

    async def test_categories_preserve_existing_recipe_store(self):
        self.assertEqual(self.storage.roots["recipes"],self.controller.store.directory)
        self.assertTrue(all(self.storage.roots[name].is_dir() for name in ("videos","images","diagnostics")))
        self.assertEqual(self.storage.state["root"],str(self.data.resolve()))

    async def test_console_screenshot_is_listed_in_images_and_exports_to_usb(self):
        self.storage.screenshot_inbox = self.root/"screenshot-cache"
        self.storage.screenshot_inbox.mkdir()
        name = "screenshot-20261208-160000-0123456789ab.png"
        pixels = PNG_SIGNATURE+b"fixture pixels"
        (self.storage.screenshot_inbox/name).write_bytes(pixels)
        await self.category("videos")
        error = await self.command(dict(action="storage_screenshot",name=name))
        self.assertFalse(error, error)
        self.assertEqual(self.storage.category, "videos")
        self.assertEqual(self.storage.state["lastScreenshot"], name)
        await self.category("images")
        item = next(entry for entry in self.storage.state["local"]["entries"] if entry["name"]==name)
        self.assertEqual(item["previewKind"], "image")
        message = self.message()
        message["names"] = [name]
        self.assertFalse(await self.command(message))
        self.assertEqual((self.usb/name).read_bytes(), pixels)

    async def test_preview_urls_include_only_regular_supported_media_and_escape_names(self):
        await self.category("images")
        root = self.storage.roots["images"]
        for name in ("frame #1.TIFF", "recording.mp4", "notes.json", ".partial.mp4"):
            (root/name).write_bytes(b"fixture")
        (root/"folder.jpg").mkdir()
        (root/"link.png").symlink_to(root/"notes.json")
        files = {item["name"]: item for item in entries(root)[0]}
        self.assertEqual(files["frame #1.TIFF"]["previewKind"], "image")
        self.assertEqual(files["frame #1.TIFF"]["previewUrl"], (root/"frame #1.TIFF").as_uri())
        self.assertEqual(files["recording.mp4"]["previewKind"], "video")
        self.assertNotIn("previewUrl", files["notes.json"])
        self.assertNotIn("previewUrl", files["folder.jpg"])
        self.assertNotIn("link.png", files)
        self.assertNotIn(".partial.mp4", files)

    async def test_local_and_read_only_usb_media_are_both_previewable(self):
        await self.category("images")
        (self.storage.roots["images"]/"frame.png").write_bytes(b"fixture")
        (self.usb/"movie.MP4").write_bytes(b"fixture")
        self.volume["readonly"] = True
        await self.storage.refresh()
        local = self.storage.state["local"]["entries"][0]
        usb = self.storage.state["usb"]["entries"][0]
        self.assertEqual(local["previewUrl"], (self.storage.roots["images"]/"frame.png").as_uri())
        self.assertEqual(usb["previewKind"], "video")
        self.assertEqual(usb["previewUrl"], (self.usb/"movie.MP4").as_uri())

    async def test_copy_and_move_both_directions_and_verify_contents(self):
        await self.category("videos")
        content = b"video"*300000
        source = self.storage.roots["videos"]/"sample.dat"
        source.write_bytes(content)
        self.assertFalse(await self.command(self.message()))
        self.assertEqual((self.usb/"sample.dat").read_bytes(),content)
        self.assertTrue(source.exists())
        source.unlink()
        message = self.message()
        message.update(direction="import",mode="move")
        self.assertFalse(await self.command(message))
        self.assertFalse((self.usb/"sample.dat").exists())
        self.assertEqual(source.read_bytes(),content)
        message = self.message()
        message["mode"]="move"
        self.assertFalse(await self.command(message))
        self.assertFalse(source.exists())
        self.assertEqual((self.usb/"sample.dat").read_bytes(),content)

    async def test_collision_preflights_whole_batch_without_overwriting(self):
        await self.category("images")
        source = self.storage.roots["images"]
        (source/"one.png").write_bytes(b"one")
        (source/"two.png").write_bytes(b"two")
        (self.usb/"two.png").write_bytes(b"existing")
        message = self.message()
        message.update(names=["one.png","two.png"],mode="move")
        error = await self.command(message)
        self.assertIn("already exists",error)
        self.assertFalse((self.usb/"one.png").exists())
        self.assertEqual((self.usb/"two.png").read_bytes(),b"existing")
        self.assertTrue((source/"one.png").exists())

    async def test_cancelled_copy_removes_partial_destination_and_keeps_source(self):
        await self.category("videos")
        source = self.storage.roots["videos"]/"sample.dat"
        source.write_bytes(b"v"*(CHUNK*3))
        original = self.storage.copy_file
        def cancel_copy(source,destination,move,report):
            def cancel_after_chunk(count):
                report(count)
                self.storage.cancel.set()
            return original(source,destination,move,cancel_after_chunk)
        self.storage.copy_file = cancel_copy
        message = self.message()
        message["mode"]="move"
        self.assertIn("cancelled",await self.command(message))
        self.assertTrue(source.exists())
        self.assertFalse((self.usb/"sample.dat").exists())

    async def test_disk_full_preflight_keeps_source(self):
        await self.category("images")
        source = self.storage.roots["images"]/"sample.dat"
        source.write_bytes(b"image")
        message = self.message()
        message["mode"]="move"
        with patch("rcom.storage.shutil.disk_usage",return_value=SimpleNamespace(total=100,free=0)):
            self.assertIn("Insufficient free space",await self.command(message))
        self.assertTrue(source.exists())
        self.assertFalse((self.usb/"sample.dat").exists())

    async def test_mid_copy_failure_cleans_destination_and_keeps_source(self):
        await self.category("videos")
        source = self.storage.roots["videos"]/"sample.dat"
        source.write_bytes(b"video")
        message = self.message()
        message["mode"]="move"
        with patch("rcom.storage.os.fsync",side_effect=OSError("USB removed")):
            self.assertIn("USB removed",await self.command(message))
        self.assertTrue(source.exists())
        self.assertFalse((self.usb/"sample.dat").exists())

    async def test_modified_source_is_never_deleted(self):
        await self.category("videos")
        source = self.storage.roots["videos"]/"sample.dat"
        source.write_bytes(b"video")
        original = self.storage.copy_file
        def change_copy(source,destination,move,report):
            def append(count):
                report(count)
                if source.stat().st_size==5:
                    with source.open("ab") as handle: handle.write(b" changed")
            return original(source,destination,move,append)
        self.storage.copy_file = change_copy
        message = self.message()
        message["mode"]="move"
        self.assertIn("changed during transfer",await self.command(message))
        self.assertTrue(source.exists())
        self.assertFalse((self.usb/"sample.dat").exists())

    async def test_recipe_import_validates_normalizes_filename_and_refreshes_controller(self):
        recipe = dict(name="Imported recipe",steps=[dict(kind="speed",value=500,duration=1)])
        (self.usb/"recipe.json").write_text(json.dumps(recipe))
        message = self.message()
        message.update(direction="import",names=["recipe.json"],mode="move")
        self.assertFalse(await self.command(message))
        self.assertFalse((self.usb/"recipe.json").exists())
        self.assertEqual(len(self.controller.recipes),1)
        saved = self.controller.recipes[0]
        self.assertEqual(saved["name"],"Imported recipe")
        self.assertTrue((self.controller.store.directory/(saved["id"]+".json")).exists())
        self.assertFalse(self.controller.recipe_storage_busy)

    async def test_invalid_or_duplicate_recipe_never_overwrites_existing(self):
        saved = self.controller.store.save(dict(name="Existing",steps=[dict(kind="stop")]))
        cases = (dict(name="Too fast",steps=[dict(kind="speed",value=9999,duration=1)]),
                 dict(id=42,name="Bad ID",steps=[dict(kind="stop")]),saved)
        for recipe in cases:
            (self.usb/"recipe.json").write_text(json.dumps(recipe))
            message = self.message()
            message.update(direction="import",names=["recipe.json"],mode="move")
            self.assertTrue(await self.command(message))
            self.assertTrue((self.usb/"recipe.json").exists())
            self.assertEqual(self.controller.store.get(saved["id"])["name"],"Existing")

    async def test_recipe_import_limit_enforced(self):
        (self.usb/"recipe.json").write_text(" "*65537)
        message = self.message()
        message.update(direction="import",names=["recipe.json"])
        self.assertIn("64 KiB",await self.command(message))
        self.assertEqual(self.controller.store.list(),[])

    async def test_recipe_mutations_locked_during_transfer_but_stop_is_not(self):
        self.controller.recipe_storage_busy = True
        for action in ("save_recipe","delete_recipe","run_recipe","save_config"):
            with self.assertRaisesRegex(RuntimeError,"recipe file transfer"):
                await self.controller.dispatch(dict(action=action))
        self.controller.stop = AsyncMock()
        await self.controller.dispatch(dict(action="stop"))
        self.controller.stop.assert_awaited_once()
        self.controller.recipe_storage_busy = False

    async def test_path_traversal_symlinks_and_stale_context_rejected(self):
        await self.category("images")
        (self.root/"private").write_text("secret")
        (self.storage.roots["images"]/"link").symlink_to(self.root/"private")
        for name in ("../private","/etc/passwd","link"):
            message = self.message()
            message["names"]=[name]
            self.assertTrue(await self.command(message))
        (self.storage.roots["images"]/"outside").symlink_to(self.root,target_is_directory=True)
        for relative in ("../", "outside"):
            with self.assertRaises(ValueError):
                directory(self.storage.roots["images"],relative)
        message = self.message()
        message["context"]["category"]="videos"
        self.assertIn("location changed",await self.command(message))
        self.assertFalse((self.usb/"link").exists())

    async def test_readonly_usb_allows_import_copy_but_refuses_move_and_export(self):
        await self.category("images")
        self.volume["readonly"]=True
        (self.usb/"sample.dat").write_bytes(b"image")
        message = self.message()
        message.update(direction="import",mode="move")
        self.assertIn("read-only",await self.command(message))
        message["mode"]="copy"
        self.assertFalse(await self.command(message))
        message["direction"]="export"
        self.assertIn("read-only",await self.command(message))

    async def test_usb_unmount_mount_and_unplug(self):
        self.assertFalse(await self.command(dict(action="storage_unmount",device="/dev/sda1")))
        self.assertEqual(self.runner.await_args.args[:2],("udisksctl","unmount"))
        self.assertFalse(await self.command(dict(action="storage_mount",device="/dev/sda1")))
        self.assertEqual(self.runner.await_args.args[:2],("udisksctl","mount"))
        await self.category("images")
        (self.storage.roots["images"]/"sample.dat").write_text("image")
        with patch("rcom.storage.Path.is_mount",return_value=False):
            self.assertIn("no longer mounted",await self.command(self.message()))
        self.assertFalse((self.usb/"sample.dat").exists())

    async def test_mount_discovers_and_lists_files_with_multiple_mount_paths(self):
        (self.usb/"capture.png").write_bytes(b"image")
        self.storage.discover = StorageSettings.discover.__get__(self.storage)
        data = disk("sda")
        async def run(*args, **kwargs):
            if args[0] == "udisksctl":
                data["children"][0]["mountpoints"] = ["/srv/alias", str(self.usb)]
                return "Mounted /dev/sda1"
            return json.dumps(dict(blockdevices=[data]))
        self.storage.runner = AsyncMock(side_effect=run)
        with patch("rcom.storage.sys.platform", "linux"), \
                patch("rcom.storage.shutil.which", return_value="/usr/bin/tool"), \
                patch("rcom.storage.USB_MOUNT_ROOTS", (self.root,)):
            self.assertFalse(await self.command(dict(action="storage_mount",device="/dev/sda1")))
        self.assertEqual(self.storage.state["usb"]["path"],str(self.usb))
        self.assertEqual([e["name"] for e in self.storage.state["usb"]["entries"]],["capture.png"])
        self.assertEqual(self.storage.state["notice"],"USB mounted")

    async def test_mount_waits_for_discovery_before_reporting_success(self):
        (self.usb/"capture.png").write_bytes(b"image")
        discover = self.storage.discover
        calls = 0
        async def delayed_discover():
            nonlocal calls
            calls += 1
            self.volume.update(mounted=calls>=3,mount=str(self.usb) if calls>=3 else "")
            await discover()
        self.storage.discover = delayed_discover
        with patch("rcom.storage.asyncio.sleep",new_callable=AsyncMock) as pause:
            self.assertFalse(await self.command(dict(action="storage_mount",device="/dev/sda1")))
        pause.assert_awaited_once_with(0.2)
        self.assertEqual(self.storage.state["usb"]["entries"][0]["name"],"capture.png")

    async def test_mount_not_visible_reports_error_without_success_notice(self):
        with patch("rcom.storage.Path.is_mount",return_value=False), \
                patch("rcom.storage.asyncio.sleep",new_callable=AsyncMock):
            error = await self.command(dict(action="storage_mount",device="/dev/sda1"))
        self.assertIn("not visible to the control service",error)
        self.assertFalse(self.storage.state["notice"])
        self.assertFalse(self.storage.state["usb"]["path"])
        self.assertEqual(self.storage.state["usb"]["error"],error)

    async def test_mount_does_not_report_success_for_a_different_usb_volume(self):
        other = dict(self.volume,device="/dev/sdb1")
        discover = self.storage.discover
        mounting = False
        async def run(*args, **kwargs):
            nonlocal mounting
            mounting = True
            return "Mounted /dev/sda1"
        async def unplugged_discover():
            await discover()
            if mounting:
                self.storage.state["volumes"] = [other]
        self.runner.side_effect = run
        self.storage.discover = unplugged_discover
        with patch("rcom.storage.asyncio.sleep",new_callable=AsyncMock):
            error = await self.command(dict(action="storage_mount",device="/dev/sda1"))
        self.assertIn("not visible to the control service",error)
        self.assertFalse(self.storage.state["notice"])

    async def test_usb_read_permission_failure_is_visible_on_refresh(self):
        from rcom.storage import entries
        def read(path):
            if path == self.usb:
                raise PermissionError("Denied")
            return entries(path)
        with patch("rcom.storage.entries",side_effect=read), \
                patch("rcom.storage.asyncio.sleep",new_callable=AsyncMock):
            error = await self.command(dict(action="storage_mount",device="/dev/sda1"))
            self.assertIn("cannot read this USB volume",error)
            self.assertIn("rcom account",self.storage.state["usb"]["error"])
            self.assertTrue(self.storage.state["local"]["path"])
            self.assertFalse(self.storage.state["notice"])
        await self.storage.refresh()
        self.assertFalse(self.storage.state["usb"]["error"])
        self.assertEqual(self.storage.state["usb"]["path"],str(self.usb))

    async def test_browse_nested_folders_create_folder_and_export_diagnostics(self):
        await self.category("images")
        self.assertFalse(await self.command(dict(action="storage_mkdir",side="local",name="Run 1")))
        self.assertFalse(await self.command(dict(action="storage_browse",side="local",path="Run 1")))
        self.assertEqual(self.storage.state["local"]["relative"],"Run 1")
        self.assertFalse(await self.command(dict(action="storage_diagnostics")))
        self.assertEqual(self.storage.category,"diagnostics")
        files = list(self.storage.roots["diagnostics"].glob("*.json"))
        self.assertEqual(len(files),1)
        self.assertIn("capturedAt",json.loads(files[0].read_text()))

    async def test_slow_storage_job_does_not_block_same_client_stop(self):
        settings = HostSettings(self.data,self.controller)
        settings.storage = self.storage
        started, release = asyncio.Event(), asyncio.Event()
        async def slow(message):
            started.set()
            await release.wait()
            return "Done"
        self.storage.action = slow
        self.controller.dispatch = AsyncMock(return_value={})
        server = Server(self.controller,settings)
        reader = asyncio.StreamReader()
        reader.feed_data(b'{"id":1,"action":"storage_transfer"}\n{"id":2,"action":"stop"}\n')
        reader.feed_eof()
        class Writer:
            def write(self,data): pass
            async def drain(self): pass
            def close(self): pass
            async def wait_closed(self): pass
        try:
            await asyncio.wait_for(server.client(reader,Writer()),0.5)
            await asyncio.wait_for(started.wait(),0.5)
            self.controller.dispatch.assert_awaited_once_with(dict(id=2,action="stop"))
        finally:
            release.set()
            await self.storage.task
            await settings.close()


if __name__ == "__main__":
    unittest.main()
