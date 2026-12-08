# Storage tab

**Storage** in the main navigation provides a local file browser beside a USB browser. The
local directory is `$RCOM_DATA`, normally `/var/lib/rcom`, with these folders:

| Category | Default directory |
| --- | --- |
| Recipes | `/var/lib/rcom/recipes` (the existing recipe store) |
| Videos | `/var/lib/rcom/videos` |
| Images | `/var/lib/rcom/images` |
| Diagnostics | `/var/lib/rcom/diagnostics` |

The tab shows the actual root path and available local space. Folders are created
on startup; existing recipe files remain in place. Use `RCOM_DATA`/`--data` to
choose a different root when launching the control service. Simulation retains
its existing `simulation-recipes` directory and uses `simulation-files` for its
other categories, keeping those files separate from real instrument files.

Basler snapshots appear in Images and recipe recordings in Videos. See
[Camera setup](camera.md) for capture and recording configuration.

## One-time Pi setup

After updating the application's local source/package on the Pi:

```sh
sudo apt install udisks2 polkitd util-linux
sudo install -m 0644 /opt/rcom/deploy/49-rcom-storage.rules /etc/polkit-1/rules.d/
sudo install -d /etc/systemd/system/rcom-control.service.d
sudo install -m 0644 /opt/rcom/deploy/rcom-storage.conf /etc/systemd/system/rcom-control.service.d/storage.conf
sudo systemctl daemon-reload
sudo systemctl restart rcom-control.service
```

Do this with the instrument stopped. A code-only update does not install polkit
rules or systemd overrides. The rule authorizes the `rcom` account to mount and
unmount USB filesystems through UDisks; it checks the USB connection bus, including
USB disks that report themselves as non-removable. It grants no formatting,
partitioning or general command-execution permission. The systemd override makes
external mount locations writable within the service's existing filesystem
sandbox. New installations using the latest base service already have this path
access, but the override is harmless if installed too.

USB volumes are normally mounted by UDisks under `/media/rcom` or `/run/media/rcom`.
Existing USB mounts under `/mnt/<volume>` are also supported. The drive must use
a filesystem supported by the Pi OS. For an existing Linux filesystem, its file
ownership/permissions must allow `rcom` access; mounting does not change owners.
Read-only volumes support copying files into local storage, but do not support
moving files off the volume or writing to it.

Volumes with multiple mount paths (including bind mounts) use the first path
under a supported external mount directory. After Mount, the service waits briefly
for discovery and reads the folder before reporting success. If the mount is
invisible to the service or its files are inaccessible, the USB browser displays
the error instead of continuing to ask you to mount the drive. Check the service
configuration above for visibility errors and filesystem permissions for access
errors; local browsing remains available.

The application excludes internal storage and an entire USB disk if it contains
a mounted system root/boot filesystem. It does not offer formatting, arbitrary
mount commands, encrypted-volume unlock or recursive folder transfers.

## Using Storage

1. Select **Recipes**, **Videos**, **Images** or **Diagnostics** for the local side.
2. Insert a USB drive, select its volume from the dropdown and tap **Mount**.
   Refresh discovers newly inserted drives; automatic discovery also runs.
3. Tap a folder to enter it; use **Up** to return. **+ Folder** creates a destination
   folder using the touch keyboard. Recipes stay directly in their category root.
4. Tap files to select/deselect them. **Copy to USB / Move to USB** exports the
   selected local files into the displayed USB folder. **Copy to local / Move to
   local** imports the selected USB files into the displayed local category/folder.
5. Select one supported image or video and tap **Preview** in that pane to view
   it. Preview is also available on read-only USB volumes.
6. Wait for completion, then tap **Unmount** before unplugging. If the drive has
   several mounted partitions, unmount each volume before removing the drive.

**Save diagnostics** writes a timestamped JSON snapshot containing the current
instrument configuration, drive status, recipe/run state and recent activity,
then opens the local Diagnostics folder. The file can be exported to USB like
any other file. This is a control-service snapshot, not a full system journal.

## Image and video previews

The floating camera button near the bottom-right of the interface saves the
current screen as a timestamped `screenshot-*.png` under **Storage → Images**.
It captures the displayed page and open dialogs at the display's pixel size,
briefly hiding its own button. It stays clear of Stop and bottom-row actions.
Select the PNG in Images and use **Copy to USB** to export it. Screenshots use
the existing console cache and storage service, so they require no new service
permissions. The button is disabled while storage is busy or the control service
is disconnected. Simulation screenshots use the simulated Images folder.

Preview opens a full-screen viewer with the filename, source and dimensions.
Images fit inside the screen with their aspect ratio intact; **+ / −** zoom,
dragging pans, and **Fit** restores the whole image. Common PNG/JPEG/BMP/GIF
formats use Qt's asynchronous image reader. TIFF (including Basler snapshots)
and WebP fall back to FFmpeg when the relevant Qt image plugin is absent.

Videos start with a paused first frame. **Play / Pause**, the timeline and
**Replay** control silent playback. MP4/M4V, MOV, AVI, MKV, WebM and MPEG are
recognised; codec support depends on FFmpeg. The display decoder samples video
at 15 fps and fits it within 1280 × 800 to limit preview CPU/memory usage.
Original media files are unaffected. A malformed or unavailable file displays
an error in the viewer, with Close still available.

Install the existing recording dependency once if needed:

```sh
sudo apt install ffmpeg
```

This does not require Qt Multimedia or another Python package. Preview decoding
runs in a separate process owned by the console. Closing the viewer, changing
storage location/page or removing its source from the file list stops decoding
and releases the file. The viewer closes when its USB volume disappears. Copy,
move and multiselection retain their existing behaviour; Preview is enabled only
for a single supported regular file. Hidden/in-progress files and symbolic links
are excluded from the file lists.

## Transfer behaviour

- Transfers run independently of motion commands. Switch to **Control** to use
  Stop during a copy, hash verification, mount request or file listing.
- Up to 100 selected regular files can be transferred per operation. Folders can
  be browsed/created; select the files inside them to transfer their contents.
  Each browser shows up to 500 entries per folder.
- Existing destination files are never overwritten. Every filename collision is
  checked before a batch begins; resolve collisions outside the app or select a
  different destination folder.
- Copies are flushed and checked with SHA-256. A move removes its source only
  after destination verification and a directory flush. A changing source,
  disappearing USB mount, full destination or failed verification keeps the
  source. Close active recordings before moving their files.
- **Cancel transfer** stops at the next copy/verification chunk. Partial current
  files are removed. Completed files remain at their destination. For a multi-file
  move, earlier completed files may already have moved; the error/progress state
  reports the number completed. Cancellation is also applied during service
  shutdown; the background worker is awaited before releasing recipe locks.
- Paths are limited to the instrument category directories and the selected USB
  mount. Traversal, symbolic links and special device files cannot be transferred.
  A changed USB UUID/location invalidates a stale transfer request.
- Imports into Recipes must be JSON recipes, at most 64 KiB each, and pass the
  current instrument's recipe/limit validation. They are saved using canonical
  UUID filenames and the app's atomic recipe writer. Existing UUIDs and batches
  exceeding the 100-recipe limit are rejected. Recipe names/IDs are not silently
  replaced. The Recipes page refreshes after import or export-by-move.
- During a recipe file transfer, recipe edits/deletes, recipe starts and instrument
  limit changes are blocked. Ordinary motion/Stop and other settings remain
  independent. Transfers refuse to start while a recipe/instrument operation is
  already executing.

On a development computer without Linux/UDisks, local browsing and diagnostics
still work; USB mounting is explicitly marked unavailable.

Implementation references: [UDisks CLI](https://storaged.org/udisks/docs/udisksctl.1.html),
[UDisks authorization](https://storaged.org/udisks/docs/udisks-polkit-actions.html),
[lsblk](https://man7.org/linux/man-pages/man8/lsblk.8.html).

## Validation

Storage tests use temporary files and mocked block-device/mount commands. They
exercise both transfer directions, copy/move, batch collisions, cancellation,
insufficient space, write failure/unplug, source changes, recipe import/limits,
path/link rejection, read-only media, diagnostics and Stop concurrency. Qt smoke
tests exercise the actual tab at 1280×800 and 1024×600. Real UDisks permissions,
USB filesystem ownership and physical hotplug must still be checked on the Pi.
Decoder tests additionally exercise actual TIFF conversion and MP4 playback,
pause, seeking, replay, corrupt input and resource release. UI checks open local
and USB previews, zoom images, seek video and close the viewer on USB removal.
