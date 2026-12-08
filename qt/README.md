# RCOM Qt instrument console

A Qt Quick / PySide6 touchscreen application and a separate headless Python
instrument service. The existing Next.js application remains reference material.
This directory is the new application; Node.js and a browser are not required.

## Run on a development computer

Python 3.9+ (3.11+ recommended). From this repository:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install './qt[gui]'
.venv/bin/rcom-control --simulate
```

In a second terminal:

```sh
.venv/bin/rcom-console
```

Use **Recover → Enable drive → Home**. Simulation is prominently identified and
uses its own recipe directory. Create recipes with Speed, Position, Wait and Stop
steps. New recipe and Edit open a full-screen editor. Add Step and Options
are dropdowns beside the recipe name. Options → Imaging adds an unnumbered
camera panel above the steps. All entry works with the on-screen keyboards.
The UI is designed for landscape 1280×800 and also supports 1024×600. Control
targets are generally 46–82 px high. The console can restart or close without
terminating an executing recipe. Reopen it to reattach to the live service.

For real hardware:

```sh
.venv/bin/rcom-control --config qt/deploy/config.example.json
```

First copy and edit the configuration: use the ESP32's stable `/dev/serial/by-id/`
path, verified drive limits and a verified homing method. `homing_method: null`
intentionally blocks real homing until commissioned. Run the serial service as a
user with serial-port permission. Only the service owns the port. Closing the
previous browser connection may be necessary.

The service binds a local Unix socket (0600, same OS account). Default socket is
`$XDG_RUNTIME_DIR/rcom-UID.sock` or `/tmp/rcom-UID.sock`. `--socket` / `RCOM_SOCKET`
override it. Recipes default to `~/.local/share/rcom/recipes` and are validated and
atomically saved with fsync (up to 100 recipes, 100 steps each).
`--data` / `RCOM_DATA` overrides the data directory.
Boot sessions persist 1 Hz telemetry, interactions and service/kernel logs for up
to 14 days within a combined 2 GiB budget. Settings → Sessions provides Current,
History and Health, module/severity/search filters, and verified USB ZIP export.
See [Sessions](docs/sessions.md). Do not expose the local control socket over a network.

## Raspberry Pi OS Lite, 64-bit

The supplied systemd units are installation templates for a dedicated instrument.
The intended display path is Qt EGLFS/KMS directly on the console, with no desktop
or browser. Actual availability depends on the Pi graphics stack and the Qt build:
[Qt embedded Linux platform documentation](https://doc.qt.io/qtforpython-6/overviews/qtdoc-embedded-linux.html).

1. Use Raspberry Pi OS Lite 64-bit and the full KMS graphics driver. Connect and
   verify the 10-inch display and touch controller in landscape orientation.
2. Install OS prerequisites (package names may vary with OS release):

   ```sh
   sudo apt update
   sudo apt install rsync python3-venv python3-pip libegl1 libgles2 libopengl0 libgl1 \
     libdrm2 libgbm1 libinput10 libxkbcommon0 libfontconfig1 libdbus-1-3 fonts-dejavu-core
   sudo apt install python3-serial python3-pyside6.qtgui python3-pyside6.qtnetwork \
     python3-pyside6.qtqml python3-pyside6.qtquick python3-pyside6.qtquickcontrols2 \
     libqt6opengl6 qml6-module-qtquick qml6-module-qtquick-controls \
     qml6-module-qtquick-layouts qml6-module-qtquick-window \
     qml6-module-qtquick-templates qml6-module-qtqml-workerscript
   sudo useradd --system --create-home --home-dir /var/lib/rcom --user-group \
     --groups dialout,video,render,input rcom
   sudo install -d -o root -g root /opt/rcom /etc/rcom
   ```

3. Copy this `qt/` application's contents (not the Next.js frontend) to `/opt/rcom`.
   Create the environment and install the application. These commands are run on
   the Pi; do not copy a macOS virtual environment:

   ```sh
   sudo python3 -m venv --system-site-packages /opt/rcom/.venv
   sudo /opt/rcom/.venv/bin/python -m pip install --no-deps /opt/rcom
   sudo install -m 0644 /opt/rcom/deploy/config.example.json /etc/rcom/config.json
   ls -l /dev/serial/by-id/
   sudoedit /etc/rcom/config.json
   ```

   These package names target Raspberry Pi OS based on Debian Trixie. Use the
   distribution's matching PySide6 and Qt libraries for EGLFS. Do not install the
   `[gui]` pip extra into this environment: it can shadow system Qt with a separate
   wheel. The target's pip Qt 6.10.0 installation contained the EGLFS plugin but
   omitted `libQt6EglFsKmsGbmSupport.so.6`, preventing the KMS backend from loading.
   Having `libqeglfs.so` alone is insufficient. Do not mix Qt plugins or support
   libraries from different builds. For an existing pip-based installation, use
   a new environment such as `/opt/rcom/.venv-os` and override the console unit's
   `ExecStart`; keep the old environment available until target validation passes.

4. Install and validate the units:

   ```sh
   sudo install -m 0644 /opt/rcom/deploy/rcom-control.service /etc/systemd/system/
   sudo install -m 0644 /opt/rcom/deploy/rcom-console.service /etc/systemd/system/
   sudo systemd-analyze verify /etc/systemd/system/rcom-control.service \
     /etc/systemd/system/rcom-console.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now rcom-control.service
   sudo journalctl -u rcom-control.service -f
   ```

5. Stop other users of the display and tty1, verify an EGLFS launch on the target,
   then enable the console:

   Check physical port names before selecting an EGLFS screen. On Pi 4/5, the
   board's **HDMI0** maps to Linux `HDMI-A-1` / Qt `HDMI1`; the board's **HDMI1**
   maps to Linux `HDMI-A-2` / Qt `HDMI2`. If a forced boot video mode makes an unused
   connector appear connected, Qt may select the wrong primary screen.
   `deploy/kms-board-hdmi1.example.json` pins the board HDMI1 port to 1280×800 and
   disables the other HDMI output. Its `/dev/dri/card1` path matches the observed
   target; verify the card number on each device. Copy the configuration to
   `/etc/rcom/kms.json` and set `QT_QPA_EGLFS_KMS_CONFIG=/etc/rcom/kms.json` in the
   launch environment or a console-service drop-in. This selects an output; it
   does not grant DRM master permissions.

   For the migration from the pip environment to `.venv-os`, install
   `deploy/rcom-console-os.conf` as
   `/etc/systemd/system/rcom-console.service.d/runtime.conf` after confirming
   `/etc/rcom/kms.json`. It selects the working runtime and output while retaining
   the service's `User=rcom`. Stop a manually launched root console before
   starting the service, so there is only one process trying to own the display.
   Remove the temporary `diagnostics.conf` created during troubleshooting to
   restore the base unit's `Restart=always` behaviour.

   ```sh
   sudo systemctl disable --now getty@tty1.service
   sudo systemctl enable --now rcom-console.service
   sudo journalctl -u rcom-console.service -f
   ```

   Units run as `rcom`, not root. `rcom-control` has a writable state directory,
   serial permissions and a private local socket. The display unit has DRM/input
   group permissions and a tty1 login session. A crash restarts the affected
   service. Restarting the display does not stop the independent control service.
   Restarting control interrupts the recipe and never automatically resumes it.

If the installed Qt build supports Wayland but not EGLFS, install a minimal
compositor such as Cage and override the console unit to start
`/usr/bin/cage -- /opt/rcom/.venv/bin/rcom-console --fullscreen`, set
`QT_QPA_PLATFORM=wayland` and provide an owned 0700 `XDG_RUNTIME_DIR`. Validate that
session on the actual Pi before enabling it. Do not fall back silently to an
unaccelerated or untested display stack.

## Updating the deployed application

Code is installed into the virtual environments, so copying source files alone
does not update the running package. Sync the contents of this `qt/` directory to
`~/rcom/` on the Pi (`~/rcom/pyproject.toml` should exist). Do not copy a development
computer's virtual environment.

Install the updater once, on the Pi:

```sh
sudo install -d /opt/rcom/deploy /usr/local/bin
sudo install -m 0755 ~/rcom/deploy/rcom-update /opt/rcom/deploy/rcom-update
sudo ln -sf /opt/rcom/deploy/rcom-update /usr/local/bin/rcom-update
```

After each new source sync, with the instrument idle and other control clients
closed, run:

```sh
sudo rcom-update
```

The default source is the **sudo caller's** `~/rcom/`, even when sudo changes HOME
to `/root`. An explicit source path or a repository root containing `qt/` also
works: `sudo rcom-update /path/to/staging`. A direct root login must supply a path
if staging belongs to a different user. Only use trusted staging code: building
and installing a Python package executes code as root.

The updater locks against concurrent updates, validates the existing configuration
against the staged code, snapshots the source and builds one wheel **before**
stopping services. Building may need internet access for setuptools/build tools.
It checks reported motion, operation and recipe state before and after the build,
then stops the console and checks again before stopping control. These are checks
of reported state, not a physical standstill interlock. A disconnected instrument,
missing velocity telemetry or unverified CAN connection does not block an update.
Reported motion, an active operation or an active recipe still blocks it. The
control service must return a valid snapshot when running; stopped services do
not require a telemetry connection. A leftover control socket must be investigated
first.

The same wheel is force-installed into `.venv` and, when present, `.venv-os` with
`--no-deps --no-index`. The installed OS Qt packages are preserved. Both services
start only after installation and import checks succeed. The updater checks that
they remain active for five seconds and that the control socket returns a
snapshot. This checks process startup, not hardware readiness or display output.
The control service requires normal recovery after restarting and never resumes
a recipe automatically.

Any failure before shutdown leaves services untouched. A failure or interruption
after shutdown begins requests that both services stop and exits with an error;
there is no automatic rollback of a partial install. Fix the error, check
`sudo journalctl -u rcom-control -u rcom-console -n 100 --no-pager` and rerun the
updater. A successful rerun starts both services, including if they were stopped
before the update. Keep a known working source copy for recovery.

`/etc/rcom/config.json`, `/etc/rcom/kms.json`, installed systemd units/drop-ins and
`/var/lib/rcom/recipes` remain in place. Source and deployment templates in
`/opt/rcom` are refreshed; obsolete files are deleted only inside `/opt/rcom/rcom`.
The updater command is a symlink to its deployment template, so subsequent source
updates refresh it too. Service changes still require deliberate installation and
`daemon-reload`; configuration or recipe schema changes need an explicit migration.

### Updating from the touchscreen

For guided USB updates to the ESP32 RCOM module, see
[Module firmware updates](docs/firmware-updates.md).

**Settings → Instrument → Software update → Update from GitHub** downloads the
latest commit on the configured branch, then runs the same `rcom-update`
installation flow. This updates the Qt application, not the ESP32 firmware or OS.
The independent `rcom-update.service` continues while the control, camera and
console services restart. Status and the last successfully installed GitHub
commit survive restarts. Stop the instrument and close other control clients
before starting; Stop remains available while the source downloads and builds.

Opening the Software update page checks the configured branch (`main` by default)
with a lightweight `git ls-remote` request. **Check for updates** repeats the check.
The page shows the latest checked commit beside the last successfully installed
GitHub commit, reporting **Up to date**, **Update available**, or **Installed
version unknown** when no GitHub installation has been recorded. Network failures
show a separate check error and the last successful check time. Checks can run
while the instrument is moving; installation still requires standstill. Local
service-status polling does not repeatedly contact GitHub. Opening the page again
performs a fresh check.

First commit and push the complete `qt/` directory to the repository. The
example uses `https://github.com/conorcurley5/com-interface.git`, branch `main`.
You can select a different trusted repository/branch in `/etc/rcom/update.json`.
The source can have `pyproject.toml` at its root or inside `qt/`. Uncommitted and
unpushed development changes cannot be downloaded by the instrument.

After deploying this version once with the existing staging update, install the
extra files on the Pi:

```sh
sudo apt install git polkitd
sudo install -o root -g root -m 0644 /opt/rcom/deploy/update.example.json /etc/rcom/update.json
sudoedit /etc/rcom/update.json
sudo install -o root -g root -m 0644 /opt/rcom/deploy/rcom-update.service /etc/systemd/system/
sudo install -o root -g root -m 0644 /opt/rcom/deploy/49-rcom-update.rules /etc/polkit-1/rules.d/
sudo systemctl daemon-reload
```

Do not enable the update service at boot. The console account can only start
this fixed service; it cannot change the root-owned update configuration, select
arbitrary source paths, or run arbitrary privileged commands. Keep the existing
`NoNewPrivileges` and filesystem restrictions on the control/console services.
Only configure source you trust: package builds and installation execute as root.
The policy uses systemd's [unit authorization](https://www.freedesktop.org/software/systemd/man/org.freedesktop.systemd1.html).

Public repositories need no credentials. For a private repository, configure a
read-only GitHub credential for **root** using Git's credential mechanism on the
Pi; credentials for your SSH login account are not automatically available to
this service. The read-only update check runs as `rcom`, so checking a
private repository also requires a read-only credential available to that account. Use an HTTPS GitHub URL without an embedded token. Authentication
is noninteractive: missing credentials fail the update rather than prompting
on the touchscreen. Never commit credentials or put them in the JSON file.

Downloads use a fresh, private temporary directory and have a three-minute
timeout; the complete service has a fifteen-minute limit. A download/build
failure leaves RCOM running. An install failure after shutdown can leave the
display stopped, following the existing updater's recovery behavior; automatic
rollback is not provided. Inspect `sudo journalctl -u rcom-update.service -n 100
--no-pager` and recover with the staging updater if necessary. Status is stored
at `/var/lib/rcom-updates/status.json`; service/policy changes still require
manual installation. A successful update does not resume a recipe.

## Console layout

**Control**, **Recipes**, **Storage** and **Settings** use the full display height beside the
sidebar. Notifications and connection status are at the bottom of the sidebar;
tap either to open messages, active connection issues and recent activity. New
notifications appear as queued five-second toasts and remain in history after
dismissal. Opening notifications archives any pending toasts. Controller and
connection errors are reported there rather than below the Control heading.
**Stop motion** is available on Control and the recipe run screen, including
above input/dim overlays while a recipe is running.
Connection recovery is available on Control and in notifications.

Starting a recipe opens its run screen. Equal-width panels show the active and
upcoming steps on the left, with the live camera preview, actual velocity and
actual position on the right. Progress counts completed steps and advances
within timed velocity holds and waits; it is not an estimate of total run time.
Position/Stop steps count when complete. The last percent is reserved for final
standstill verification and video finalization. An approximate time remaining
appears beside the percentage once motion timing is available; it combines
remaining timed holds/waits with observed motion durations and position progress.
It shows Estimating initially and Finishing during final cleanup.
The paired Control, recipe run, Wi-Fi and Storage panes share one panel with a
vertical divider; their internal padding and Control's 30/70 split are retained.
The active run reappears after a
display restart; reopening Recipes during a run returns to this screen.
Recipes → View run also opens the most recent run. When Imaging is enabled,
successful completion opens that run's finalized video in a modal with
play/pause, replay and seeking. The completion modal has rounded corners, and
video playback retains its previous frame while the next frame loads.
View video reopens it after dismissal. Cancelled
or faulted runs do not automatically open a video, and recording remains optional.

## Settings

**Control → Camera** displays the optional Basler USB live feed, an enlarged view
and full-resolution TIFF snapshots. **Settings → Camera** offers connection,
Frontend preview settings, fixed Basic controls, profiles and Advanced parameters
loaded explicitly with Request parameters and grouped by class.
The independent `rcom-camera` process owns acquisition. See [Camera setup](docs/camera.md)
for the one-time SDK/USB/service installation and simulator commands. Existing
installations continue working without the SDK.

The **Settings** page has a secondary sidebar with expandable **Instrument**,
**Drive**, **Network**, **Display**, **Sessions** and **Camera** sections. Child categories open their
controls on the right. Instrument provides Connection, Notifications and software/
module updates; Drive provides Velocity, Position and Homing. Network provides
Wi-Fi and Connection status; Display provides Brightness,
Idle dimming and Screen; Sessions provides Current, History and Health. Instrument
edits remain in one draft while switching categories.

**Storage** has its own main tab, with local recipes/videos/images/diagnostics,
USB volumes, folder creation, verified copy/move transfers and diagnostic export.
Select one image or video in either pane and tap **Preview** for a full-screen
viewer. Images support zoom/pan; videos have silent playback, pause, replay and
seeking. TIFF and video decoding use the same FFmpeg installation as recipe
recording, with no additional Qt Multimedia dependency.
See [Storage setup](docs/storage.md) for the one-time USB permissions.

See [Settings setup](docs/settings.md) for the one-time Pi permission installation,
optional HDMI brightness support, and how settings are stored and applied.

## Architecture

| File | Responsibility |
| --- | --- |
| `rcom/protocol.py` | Serial framing, ID correlation, deadlines, reconnect and priority stop |
| `rcom/controller.py` | Readiness checks, motion sequencing, recipe execution and cancellation |
| `rcom/recipes.py` | Validation, bounded values and atomic disk persistence |
| `rcom/daemon.py` | Single-owner service, local socket and state publication |
| `rcom/simulator.py` | Explicit development simulator |
| `rcom/gui.py` | Reconnecting Qt local-socket bridge; no hardware ownership |
| `rcom/settings.py` | Asynchronous Wi-Fi, brightness and persisted display settings |
| `rcom/storage.py` | Local instrument files, USB mounting and verified file transfers |
| `rcom/media_gui.py` | Asynchronous image/video previews and FFmpeg playback |
| `rcom/camera.py` | Camera ownership, vendor adapter, simulator, feature validation and profiles |
| `rcom/camera_daemon.py` | Independent camera service and bounded binary preview stream |
| `rcom/camera_gui.py` | Qt camera bridge and QML image provider |
| `rcom/qml/` | Touchscreen pages, reusable controls and on-screen keyboards |

The local API uses newline-delimited JSON. Clients send
`{"id":1,"action":"speed","value":500}`. Results acknowledge **acceptance**, not
physical completion: `{"type":"result","id":1,"ok":true,"accepted":true}`.
Subsequent snapshots contain `busy`, readiness, status, recipe run state and
activity. Errors remain visible until successful recovery. Supported actions:
`recover`, `enable`, `home`, `speed`, `position`, `stop`, `read_errors`,
`reset_fault`, `save_recipe`, `delete_recipe`, `run_recipe`. The last two recipe
actions use `recipeId`; saving uses a `recipe` object.

Recipe speed and position steps can set positive integer `acceleration` and
`deceleration` values (1–2147483647, in drive units). Position steps also accept
`position_velocity` (1–the configured maximum speed). The recipe editor exposes
these fields for the appropriate step type and seeds new steps from instrument
settings. Older recipes with omitted fields use the current instrument defaults.
Each profile is applied before its move. Manual `speed` and `position` actions
accept the same optional profile fields and use instrument defaults when omitted.
The Control page starts with those defaults and allows separate edits for speed
and position moves. Saving changed motion defaults in Settings resets these edits.
Consecutive velocity steps transition directly between targets for any number of
steps. Changed acceleration/deceleration values are written directly to the drive
without running the full configuration macro (which clears the target velocity).
Consecutive position steps also retain their mode and update profile registers
in place; each move still waits for arrival at its target. Missing optional mode
telemetry does not discard an acknowledged configuration. Confirmed configuration
loss during consecutive steps faults the run instead of reconfiguring and resuming.
A Wait explicitly stops and verifies standstill before its timer starts. Mode
changes, explicit Stop steps and the end of every run still stop the motor. Wait
and Stop have no profile fields. Quick-stop deceleration remains an instrument
setting.

An optional recipe-level `imaging` object has `trigger_mode` (`"On"` by default)
and `exposure_time` (100 µs by default). It records a full-resolution MP4 in
Storage → Videos for the whole run, using the existing camera ROI and other
settings. The previous trigger mode, exposure and acquisition state are restored
after completion, Stop, errors or a control-service disconnect. Imaging requires
`sudo apt install ffmpeg` on the Pi; setup failures prevent recipe motion.
See [Camera recording](docs/camera.md#recipe-video-recording) for cadence and
trigger behaviour.

Settings actions are `save_config` (complete `config` object), `settings_refresh`,
`network_scan`, `network_connect`, `network_disconnect`, `network_radio` and
`display_save`. Host jobs acknowledge acceptance immediately; their status and
errors are published in `hostSettings`, independently of motion readiness.

See [the protocol review](docs/protocol-review.md) for compatibility findings and
the firmware limitations that matter before commissioning.

## Verification

No Qt or serial hardware is needed for the backend tests:

```sh
PYTHONPATH=qt python3 -m unittest discover -s qt/tests -p 'test_*.py' -v
```

With PySide6 installed, render and exercise the actual QML offscreen:

```sh
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software \
  PYTHONPATH=qt python3 qt/tests/qml_smoke.py
```

Before delivery, test physical homing, both directions, real unit scaling and
limits, target arrival, loaded stopping time, drive faults, CAN loss, serial
unplug/replug, Pi reboot, display crash and control-service crash. Confirm the
drive-side host-loss protection. This implementation cannot establish mechanical
or electrical safety without those hardware checks.
