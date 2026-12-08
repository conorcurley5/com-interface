# Basler USB camera

The independent `rcom-camera` process owns the camera. Neither the Qt console nor
the motion service imports the vendor SDK. A single camera is selected on first
connection; multiple cameras require selection in Settings. Selection is retained
by serial number. Unplugged cameras are retried without substituting another serial.

## One-time Pi installation

These commands target the existing **64-bit Raspberry Pi OS** installation with
`/opt/rcom/.venv-os` and OS-supplied Qt. Connect the camera to USB 3 with a suitable
cable and verify the exact model's power requirements. Sync the updated `qt/`
source to staging, then update the application before enabling the camera service:

```sh
sudo rcom-update
sudo apt install ffmpeg
sudo /opt/rcom/.venv-os/bin/python -m pip install '/opt/rcom[camera]'
sudo install -m 0644 /opt/rcom/deploy/90-rcom-basler-usb.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo install -m 0644 /opt/rcom/deploy/rcom-camera.service /etc/systemd/system/
sudo install -d /etc/systemd/system/rcom-console.service.d
sudo install -m 0644 /opt/rcom/deploy/rcom-camera-console.conf \
  /etc/systemd/system/rcom-console.service.d/camera.conf
sudo systemctl daemon-reload
sudo systemctl enable --now rcom-camera.service
sudo systemctl restart rcom-console.service
```

Unplug/replug the camera after installing the USB rule. The process runs as `rcom`,
with USB access granted to that group. Its runtime directory and socket are
independent of motion control. It continues acquiring across console restarts.
The camera extra does not install pip Qt over the working distribution Qt build.

This implementation pins **pypylon 4.2.0**, using its GenApi API; changing the pin
requires compatibility checks. The wheel includes the pylon runtime. The full
pylon Viewer is optional. See [Basler pypylon](https://github.com/basler/pypylon),
[Linux installation](https://docs.baslerweb.com/software-installation-%28linux%29)
and [USB troubleshooting](https://docs.baslerweb.com/knowledge/usb-30-error-failed-to-submit-transfer-status%3D0xe2100001-on-linux).
USB memory tuning is model/load dependent and is not changed automatically.

The supplied camera unit explicitly uses `.venv-os`. An installation using only
`.venv` must install the camera extra there and override the unit's ExecStart.
The updater checks dependencies in the selected console environment. Subsequent
`rcom-update` runs stop/restart an installed camera unit and check its process.
The application wheel continues using `--no-deps`. With an installed camera
service, the updater prepares Pillow for video annotation before stopping any
services; a dependency download failure leaves them running. Other dependency/unit
changes require deliberate installation. An absent camera does not block updates. Process health does not
prove successful USB acquisition.

## Live view and settings

Control opens directly on the camera preview, with manual motion controls taking
30% of the panel width. The upper-right enlarge icon expands the preview across
the control area, hiding the manual panel and speed telemetry while keeping
Stop motion in the header. Tap the reduce icon there to restore the panels.
The adjacent camera icon takes a full-resolution snapshot. Acquisition controls
are available in Settings → Camera. Both preview sizes fit the whole image and
preserve its aspect ratio. The current frame stays visible while the next frame
loads asynchronously. Enlarging keeps the same camera stream active. Acquisition continues when
other pages are open; RGB conversion stops while preview is hidden after the
initial image. The preview defaults to at most 640 × 400 RGB and targets up to 10 FPS.
Settings → Camera → Frontend lets you enter custom maximum preview width and
height (1–4096 pixels each). The image fits within those bounds, keeps the sensor's
aspect ratio and is never upscaled. For example, 1280 × 1280 produces a 1280 × 1280
preview from a square sensor of at least that size. Values apply to the next image
without stopping acquisition and persist across service restarts, separately for
real and simulated cameras. Larger previews increase processing and memory use.
Sensor resolution, trigger timing and full-resolution snapshots are unaffected.
The GUI requests one image at a time, after receiving the previous image, so
frames cannot accumulate behind a slow display. Actual performance depends on
the Pi, camera and USB link. Sensor acquisition settings remain independent.
Acquisition FPS measures frames retrieved by the app, not nominal sensor FPS.

Snapshot saves the latest retained **full-resolution TIFF** using pylon, retaining
its original pixel format/bit depth where supported by its TIFF writer. Files
appear in Storage → Images. JSON sidecars contain serial/model, image size,
camera timestamp/block ID, host capture time and frame age. Snapshot saves the
retained image rather than triggering a new exposure. The preview labels stale
images while waiting for triggers. Reconnect clears the previous camera's image.

Settings → Camera offers Connection, Frontend, Basic, Profiles and Advanced.
Connection retains device selection, reconnect and acquisition controls. Frontend
contains the application's preview dimensions, separate from the sensor ROI.

Basic has a fixed set of controls: Exposure time, Trigger Mode, Width, Height,
Offset X/Y, Reverse X/Y, Gain, Light source and Balance white (white-balance auto
mode). Only these named nodes are read for current values, permissions, limits
and choices; there is no feature-tree discovery. Legacy exposure/gain node names
are supported. Unsupported controls stay visible as unavailable. Refresh values
reads only this set. Writes validate the individual node directly, including after
stopping acquisition when requested.

Advanced starts without discovering parameters. Press **Request parameters** to
load the exposed camera, transport, stream-grabber and acquisition maps. Its
sidebar groups parameters by the final category in their tag: for example,
`Camera/Sequencer Control` appears under **Sequencer Control**. Select a class to
view its parameter list, or search within that class. Requested parameters remain
cached while navigating; edits in other views invalidate that cache, and
reconnecting always requires a fresh request. When editing in Advanced, values
and dependent permissions are read back. Opening Connection, Frontend, Profiles
or Advanced does not enumerate the tree. The full tree is never polled during
live acquisition, and hidden settings are not sent in heartbeat messages.
Feature-read errors are reported without disconnecting the camera. Acquisition
lifecycle and device reset commands use dedicated controls.

Changes apply immediately and are read back; they are not automatically saved to
a startup profile. Stop acquisition before changing locked features, or enable
**Stop and restart acquisition when applying changes**. That option asks before
interrupting capture. Backend validation runs again after stopping acquisition.

## Profiles

Profiles are isolated by camera serial and simulation mode below
`/var/lib/rcom/camera/`. Save settings, select the profile, then choose Use at
startup to restore it after reconnection. Clear startup profile disables restore.
Failed loads leave acquisition stopped and readable settings visible. A bad startup
profile leaves the camera connected so you can correct it. Persistence covers the
camera's streamable node-map features; transport/stream tuning and commands are
not replayed automatically. Check compatibility after camera firmware changes.

Export writes a JSON package to Storage → Diagnostics → camera-profiles. Copy
that file to USB using Storage. To import, copy an exported file back there,
press Refresh, select it under Profiles and press Import selected file. Import
stores the profile; Load applies it. Serial/model/simulation identity must match.

## Triggering

The UI exposes the camera's trigger selectors, sources, edges, delays, lines and
software-trigger command. Waiting for image / trigger is a normal state. Start
acquisition before executing a software trigger with the corresponding mode/source.

Precise spindle/strobe timing belongs to the ESP32 and camera electrical I/O.
This implementation does not add ESP32 trigger/strobe firmware or automatically
coordinate lighting. Verify model-specific I/O levels, shutter behaviour and
trigger rates before wiring those signals. Lossless image-sequence capture remains a separate feature.

## Recipe video recording

Successful recipe completion opens the finalized video in the console's run
screen. The camera's `finish_recording` result includes the exact saved file URL;
the motion service attaches it to that run's unique ID only after finalization.
The console does not infer a filename from the latest Storage listing. Playback
uses the same asynchronous FFmpeg preview as Storage, with play/pause, replay and
seek controls. The file remains available in Storage → Videos after dismissal.

Recipes → New recipe / Edit opens a full-screen editor. Options → Imaging adds
an unnumbered panel above the motion steps. Its only overrides are Trigger mode
(default **On**) and Exposure time (default **100 µs**). Sensor Width/Height/ROI,
pixel format, gain, trigger source/selector and all other camera settings remain
as configured. If an auto function locks exposure, disable it in camera settings
before using a recipe exposure override; the recipe does not silently change it.

Install FFmpeg once on the Pi with `sudo apt install ffmpeg`. Missing FFmpeg,
unsupported or invalid overrides, a missing camera, or a simulation mismatch
prevent recipe motion. The control service owns a private camera connection for
the recording, so a console restart has no effect on recording. `RCOM_CAMERA_SOCKET`
selects that endpoint; existing installations also discover the installed
`/run/rcom-camera/camera.sock`. Development defaults use the same local-account
socket as `rcom-camera`.

Video uses the **full acquired image**, independent of preview dimensions, at a
target **10 fps**. Camera conversion uses the latest image at each display tick;
this is not lossless recording of a 90 fps sensor stream. An independent encoder
thread holds at most one latest RGB frame, so slow encoding cannot accumulate a
frame queue. MP4/H.264 uses wall-clock timestamps; encoder throughput can lower
the effective frame rate. Odd sensor dimensions are padded by one pixel to suit
H.264. No acquired image is cropped to the preview size.

Recording starts before the first motion step and finishes after the final
verified stop. With Trigger On, the existing trigger source must receive signals.
Video is black until the first new image, then holds the most recent image between
triggers. A JSON sidecar records the recipe, camera identity, overrides, original
values, dimensions, duration, frame counts and completion/cancellation outcome.
Each encoded frame also burns in a bottom-left strip in primary blue (`#5458FB`)
with white text in the application font (DejaVu Sans on the Pi, Helvetica Neue on
macOS). Only the top-right corner is rounded. The strip shows step/total, mode,
target, actual velocity and actual position. Mode and target follow the recipe;
actuals use the latest instrument telemetry, sent over the recipe's owned camera
connection at up to 10 Hz. Missing or older-than-one-second actuals show `—`.
Wait/Stop targets are zero. Annotation happens on the encoder thread at every
video frame, including repeated trigger images; no second rendering pass or
post-processing wait is needed. It requires Pillow from the camera extra and the
application's system font. This does not change the live camera preview.
A matching `.telemetry.jsonl` sidecar saves each frame's index, elapsed time,
sample timestamp, fields and displayed text. The recording summary names this
sidecar and font. Both video and telemetry remain hidden until finalization.
Files appear under Storage → Videos (`/var/lib/rcom/videos`); simulation uses
`simulation-files/videos` and never writes to the real instrument's media folders.

Camera parameter writes, profiles, reconnect and acquisition controls are locked
while recording. Stop reaches the motor before waiting for encoder finalization.
A camera/encoder failure faults the recipe and requests a controlled stop. Normal
cancellation still finalizes a playable partial video. The camera service restores
previous trigger/exposure values and acquisition state after recording. A small
atomic restoration journal also allows restoration after a camera/service restart;
recordings are never automatically resumed. Unfinished encoder files remain hidden
until finalization succeeds.

## Development and validation

Simulation needs neither Qt nor pylon for acquisition. It is visibly labelled,
uses separate settings/profiles and writes to simulation-images, never real Images:

```sh
PYTHONPATH=qt python3 -m rcom.camera_daemon --simulate
```

Launch the console alongside the usual simulated motion service. Defaults use
same-account sockets. Override with RCOM_CAMERA_SOCKET or --camera-socket on the
console and --socket on the camera daemon. The binary frame socket adds .frames.
Sockets have mode 0600 and are not exposed over the network. The frame channel
accepts a `next` line and returns one JSON header followed by exactly `length`
RGB bytes. An `unchanged: true` header carries no new pixels. At most one request
is outstanding in the GUI. Control heartbeats carry only small status fields;
feature data is subscribed to separately only while Basic or Advanced is visible.

```sh
PYTHONPATH=qt python3 -m unittest discover -s qt/tests -p 'test_*.py'
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software \
  PYTHONPATH=qt python3 qt/tests/qml_smoke.py
```

On the Pi check discovery as rcom, continuous images, exposure, ROI increments,
pixel formats, software/hardware triggers, no-trigger waiting, unplug/replug,
profile restore, original-pixel TIFF snapshots, console restart while acquiring
and simultaneous motion/touchscreen use. Benchmark CPU, memory, USB errors and
FPS at intended settings. Check logs with:

```sh
sudo journalctl -u rcom-camera -u rcom-console -n 100 --no-pager
```
