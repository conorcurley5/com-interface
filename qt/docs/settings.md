# Settings

Settings uses a section sidebar next to the main navigation, with expandable
sections and child categories. The selected category's controls appear on the right.

| Section | Categories |
| --- | --- |
| Instrument | Connection, Notifications, Software update, Module firmware |
| Drive | Velocity, Position, Homing |
| Network | Wi-Fi, Connection status |
| Display | Brightness, Idle dimming, Screen |
| Sessions | Current, History, Health |
| Camera | Connection, Frontend, Basic, Profiles, Advanced |

Motion values use the commissioned Festo factor-group units throughout Control,
Recipes, Drive settings and recorded-video telemetry: velocity in **RPM**, position
in **10⁻³ rev** (1000 position units = one revolution), and acceleration/deceleration
in **RPM/s**. The labels describe the existing values; no numeric conversion is
applied by the frontend.

Main navigation uses sliders, route, hard-drive and settings icons; the
notifications control uses a bell. Section icons are computer (Instrument), engine
(Drive), Wi-Fi (Network), monitor (Display), heart (Sessions) and camera (Camera).

**Shut down** is fixed at the bottom of the Settings sidebar. After confirmation,
the service cancels any active recipe and verifies the motor has stopped before
requesting normal Pi power-off. Shutdown is blocked during software/firmware
updates and USB/storage work. If the controller is offline, the confirmation
explicitly asks the operator to confirm physical standstill; powering off the Pi
does not remove power from the drive. A stop-verification or permission failure
is shown as an error and does not request power-off.

Power-off uses systemd-logind's fixed `PowerOff(false)` method. The included
`49-rcom-power.rules` permits only ordinary power-off for the `rcom` service account,
including when an SSH session is also logged in. Inhibitors are not bypassed.
The updater installs this rule. For manual installations:

```sh
sudo install -m 0644 /opt/rcom/deploy/49-rcom-power.rules /etc/polkit-1/rules.d/
```

Shutdown is unavailable on development hosts without Linux/systemd. Test fixtures
mock power-off; actual Pi shutdown requires hardware commissioning.

New notifications briefly appear as toasts, then remain in notification history.
Toasts dismiss automatically after **3 seconds** by default. A countdown bar shows
the remaining display time. Toasts can also be dismissed or opened in the notification center. Bursts are queued;
existing event history is not replayed as toasts when the console starts. Repeated
snapshots of the same connection/controller error do not generate repeat alerts.

**Instrument → Notifications** controls all popups, information/warning/error
popups individually, auto-dismiss duration (1–60 seconds), the countdown bar and
pausing the timer while hovered. Hover pause is off by default. The page includes
a test popup and Reset defaults. Changes save automatically to
`/var/lib/rcom/notifications.json` and apply immediately. Filtering popups keeps
their messages in notification history; enabling a type does not replay old popups.

Connection and Drive edits share one draft across both sections and are only
applied by **Save instrument** or **Save drive**. Section/category selection is retained while visiting other
main pages. The Control page shows **Reset fault & enable** when a drive fault is
active; confirmation is required because the firmware also enables the drive.
Drive health retains fault memory/reset controls; Event log displays
the service history. Screen shows display/interface dimensions.

**Storage** is its own main navigation tab, alongside Control, Recipes and Settings.
See [Storage setup](storage.md) for USB mounting permissions.

## Standstill detection

**Drive → Velocity** includes **Standstill tolerance**, displayed in RPM, and
**Standstill settling time (ms)**, defaulting to ±5 RPM and 1000 ms. This accepts
stationary velocity noise such as −3…+3 RPM.
Choose values appropriate to the instrument; a speed inside this band is treated
as reported standstill, not proof of physical zero speed.

Fresh speed samples must remain continuously in the band for the settling time.
An excursion, explicit motion flag, telemetry gap over two seconds, link loss,
or a change to these settings resets the measurement. Raw displayed/logged speed
is retained. Active operations, stopping and recipes still block updates.
Missing/disconnected telemetry retains the existing update path and is not
reported as measured standstill.

The same backend result is used by controlled-stop verification, configuration
saves and application/module updates. The software update page shows a settling
message until that result is ready. Save changes with **Save drive**;
existing configuration files automatically receive these defaults.

When deploying this change for the first time, an older installed updater may
still reject ±3 rpm. After syncing the updated `qt/` source to `~/rcom/`, install
the new updater before running it:

```sh
sudo install -m 0755 ~/rcom/deploy/rcom-update /opt/rcom/deploy/rcom-update
sudo rcom-update
```

The new updater can observe the settling period itself when the old daemon does
not yet publish a standstill result. Subsequent application updates use the
daemon's result and saved instrument settings.

## One-time Pi setup

Copy/reinstall the updated application as usual. NetworkManager controls require
an authorization rule for the service's `rcom` account. Backlight access requires
a udev rule. These files are deployment assets and are **not** installed by a
code-only `rcom-update`. On the Pi, after updating `/opt/rcom`:

```sh
sudo apt install network-manager polkitd
sudo install -m 0644 /opt/rcom/deploy/49-rcom-network.rules /etc/polkit-1/rules.d/
sudo install -m 0644 /opt/rcom/deploy/90-rcom-backlight.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=backlight --action=add
```

Polkit reloads its rule directory automatically. The network rule allows the
`rcom` account to scan, enable/disable Wi-Fi, activate/deactivate connections and
save connection profiles. The backlight rule permits that account's group to
write the registered backlight's brightness attribute. Neither process needs to
run as root. The existing control service's `StateDirectory=rcom` already grants
access to persisted instrument/display settings under `/var/lib/rcom`.

### Optional HDMI brightness

Brightness uses `/sys/class/backlight` when a kernel backlight is available.
For an HDMI monitor without that interface, install `ddcutil` and enable DDC/CI
in the monitor's own menu, if it supports it:

```sh
sudo apt install ddcutil i2c-tools
sudo modprobe i2c-dev
printf 'i2c-dev\n' | sudo tee /etc/modules-load.d/rcom-i2c.conf
sudo groupadd --system --force i2c
sudo usermod -aG i2c rcom
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=i2c-dev --action=add
```

Restart the control service while the instrument is stopped to pick up new
supplementary groups:

```sh
sudo systemctl restart rcom-control.service
```

Use `sudo -u rcom ddcutil detect --brief` to check access and monitor support.
If the monitor exposes neither a Linux backlight nor DDC/CI brightness (VCP 0x10),
physical brightness is unavailable and the tab explains this. Software idle
dimming remains available. Screen dimensions are informational; EGLFS output
selection and video mode remain in `/etc/rcom/kms.json` and require relaunching
the console when changed.

## Instrument settings

Serial port selection uses the control service's detected ports, with device
descriptions and paths. The list refreshes every five seconds and via **Refresh**;
enumeration does not open ports or interrupt the existing connection. On Linux,
selection prefers a stable `/dev/serial/by-id` path when available. A configured
port that is unplugged remains visible as unavailable; another port is never
selected or saved automatically. Apply a new selection with **Save instrument**.
This uses the existing pyserial dependency and requires no additional polkit rule.

The editor covers all 16 `Config` fields:

| Group | Fields |
| --- | --- |
| Connection | Serial port, baud rate |
| Motion | Maximum speed, acceleration, deceleration, quick stop deceleration |
| Position | Minimum/maximum position, positioning speed, position timeout |
| Homing | Method, offset, switch search speed, zero search speed, acceleration, timeout |

Edits remain a draft until **Save instrument → Apply settings**. Validation uses
the same constraints as the control service, including relationships between
fields. A limit change that would invalidate a saved recipe is rejected with the
recipe name; edit/delete that recipe before reducing its limits. Motion values
are drive units, not calibrated RPM or physical distance. Clear the homing method
to leave homing uncommissioned; zero is a valid entered value and is not treated
as an empty field.

Saving is refused during instrument operations or measured motion. For a live
controller the service checks current status and reads actual velocity directly
before saving. A disconnected instrument can still have its settings corrected.
A successful save updates the service's active configuration, invalidates cached
motion setup and requires **Recover** before another move. A serial port/baud
change reconnects the serial transport. No service restart is required.

`/etc/rcom/config.json` supplies installation defaults. Saved UI settings live in
`$RCOM_DATA/instrument.json` (normally `/var/lib/rcom/instrument.json`) and override
those defaults on startup. Files are atomically replaced. Simulation has a separate
`simulation-instrument.json`; changing simulation configuration does not change
the real instrument's configuration. Recipe files and installation defaults are
preserved. Remove the override file while the service is stopped to return to the
installation defaults.

## Network behaviour

The Network section works with NetworkManager (`nmcli`) on Linux; an unavailable
adapter/service/permission is reported in the UI. It refreshes automatically
without forcing repeated scans. Scan explicitly requests a new scan. Each SSID
appears once, using its strongest access point's signal, security and BSSID.
Equal signals prefer the connected access point. The connected badge remains
visible when the adapter is connected to a weaker access point for that SSID.
Selection follows the SSID across rescans, so Connect uses its currently strongest
access point. Hidden SSIDs are not listed.

Open networks and WPA2/WPA3 Personal networks can be joined. Leave the password
empty to use an existing NetworkManager connection profile. Enterprise/802.1X
and WEP networks require a preconfigured administrator profile. Password entry
supports case, spaces and punctuation; leading/trailing spaces are preserved.
Passwords are masked, cleared from the UI after use and omitted from status,
activity logs and process arguments. New protected connections pass credentials
to `nmcli connection up` through a private temporary password file, which is
removed on success/failure. Failed new profiles are removed; successful profiles
are retained by NetworkManager for reconnection. Old profiles are not deleted.

**Disconnect** disconnects the adapter, preventing immediate autoconnection;
select a network and Connect to reconnect. Turning Wi-Fi off affects Wi-Fi
adapters globally. Ethernet is unchanged. Connecting/disconnecting may interrupt
remote SSH sessions on that adapter.

Host settings run as independent asynchronous jobs. A scan, authentication
attempt or monitor request does not occupy the motion dispatcher or block Stop.
Wi-Fi shows progress and errors while the job runs.

References: [NetworkManager nmcli](https://networkmanager.dev/docs/api/latest/nmcli.html),
[Linux backlight interface](https://docs.kernel.org/gpu/backlight.html).

## Display behaviour

Brightness is adjustable from 5–100%, scaled to the hardware's advertised range.
The selected brightness and idle dim timeout are saved in
`$RCOM_DATA/display.json` and restored when the control service starts. Hardware
support and permissions are checked; a missing monitor does not prevent startup.

Idle dimming can be disabled or set to 1, 2, 5 or 10 minutes. It dims the interface
without turning off the monitor or affecting motion. Touch wakes it. The display
stays awake during instrument operations, recipe execution, reported nonzero
speed and open input dialogs. On **Control**, **Stop motion** remains above the
dimming overlay. Other pages wake on touch and do not show a stop button.

## Verification

```sh
PYTHONPATH=qt python3 -m unittest discover -s qt/tests -p 'test_*.py' -v
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software \
  PYTHONPATH=qt python3 qt/tests/qml_smoke.py
```

Settings tests cover persistence/reload, active-limit application, invalid edits,
recipe compatibility, save refusal while moving, storage failure, cancellation,
escaped SSIDs, password-file cleanup, failed network authentication, saved
connections, brightness scaling/restoration, DDC control and a slow Wi-Fi request
concurrent with Stop. Platform calls use fixtures; real radio authentication,
polkit/udev permissions and monitor brightness still need validation on the Pi.

See [Camera setup](camera.md) for the optional Basler USB service and configuration.

## Software update comparison

Instrument → Software update automatically checks the configured GitHub branch
when opened. Check for updates fetches its current commit ID without downloading
source. The comparison uses the commit recorded by the last successful GitHub
installation, with explicit states for Up to date, Update available, an unknown
installed revision, or a failed check. The latest checked commit and check time
are shown. Failed checks do not claim that the instrument is current.

Checks are read-only and can run during motion or file transfers. Installation
retains its existing standstill checks. Periodic local update-service status
refreshes reuse the comparison and do not poll GitHub.

## Sessions

Current and historical boot sessions include 1 Hz telemetry, application events and
service/kernel logs. Filter by module and severity, search messages, inspect details
and export the full retained session as a verified ZIP directly to a mounted USB
drive. Health retains the existing drive diagnostics. A combined 2 GiB budget is
split between a 1.5 GiB session archive and a 512 MiB persistent journal, with
14-day retention. See [Sessions](sessions.md) for capture, export and installation.
