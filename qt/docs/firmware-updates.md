# RCOM module firmware updates

Open **Settings → Instrument → Module firmware**. This updates the ESP32-S3
module connected to the Raspberry Pi, separately from the Qt application update.

1. Stop the instrument. Select **Download & build firmware** and confirm physical
   standstill. RCOM locks instrument commands while the update flow is active.
   A connected module receives a controlled Stop before building and again before
   the serial connection is released. A failed Stop blocks preparation.
2. The Pi downloads the configured GitHub branch into
   `/var/lib/rcom/firmware/staging`, then builds it using PlatformIO CLI. The first
   build downloads large toolchains and libraries; preparation allows up to two
   hours for slow connections and compilation. Completed packages are reused
   on retries and later updates; an unfinished download may need to restart. Build
   failure leaves the normal serial connection available and releases the lock.
3. When prompted, **press and hold RST + BOOT together, release RST first while
   keeping BOOT held, then release BOOT**. RCOM has now closed its serial handle
   and suspended reconnection, so it cannot compete with the uploader.
4. Select **Refresh devices**, choose the RCOM module explicitly, and select
   **Flash selected module**. Confirm the displayed USB device. Only Espressif
   USB devices are offered; the selected device's USB identity is checked again
   before launching PlatformIO. A changed/disconnected device must be selected
   again. No port is automatically selected, and the bootloader port is never
   saved over the normal instrument serial setting.
5. After upload succeeds, **press and release RST only**, leaving BOOT released,
   and select **RST pressed — reconnect**. RCOM resumes the configured runtime
   port and checks for normal telemetry for up to 30 seconds. Recover the
   instrument connection before motion; no recipe, enable or homing is replayed.

Software Stop is unavailable once the serial connection is released and while
the module is in bootloader mode. Physical emergency stopping remains independent.
Keep power and USB connected throughout flashing. The wizard cannot be closed
during a flash. **Cancel download/build** stops preparation, waits for its
subprocesses to exit and releases instrument control; completed toolchain packages
are kept for a later attempt. Wi-Fi controls remain available during the update
so a disconnected hotspot can be reconnected from the touchscreen. Cancelling
preparation never starts a flash. A failed flash leaves the port reserved so the same
staged build can be retried after repeating the button sequence. Closing the flow
resumes normal serial reconnection and requires operator recovery.

An application/OS interruption never retries a flash automatically. A session
that had released serial restores that reservation when the control service
starts; the operator can refresh and retry or close the flow. A changed firmware
configuration requires closing the session and downloading again. Flash success
means PlatformIO reported upload success; a subsequent serial reconnect verifies
communication, not the firmware's version or full hardware functionality. If
the runtime port changes, use **Instrument → Connection** after the flow finishes.
No flash rollback or automatic downgrade is provided.

## One-time Pi setup

Deploy this Qt version using the normal staging `rcom-update` first. With the
instrument stopped, install a separate PlatformIO environment:

```sh
sudo apt install git python3-venv
sudo python3 -m venv /opt/rcom/.venv-pio
sudo /opt/rcom/.venv-pio/bin/python -m pip install 'platformio>=6.1,<7'
sudo install -o root -g root -m 0644 /opt/rcom/deploy/firmware.example.json /etc/rcom/firmware.json
sudoedit /etc/rcom/firmware.json
sudo systemctl restart rcom-control.service
```

The example selects `https://github.com/conorcurley5/rcom-device.git`, branch
`main`, PlatformIO environment `esp32-s3-devkitc-1`, project directory `.`.
Commit and push firmware changes to that repository before downloading updates.
For a nested PlatformIO project, set `project` to its relative repository path.
The JSON must be root-owned and not group/world writable. Repositories must be
trusted: PlatformIO projects can execute build/upload scripts. Git and PlatformIO
run as the existing unprivileged `rcom` account, using its `dialout` membership;
this feature needs no new sudo or polkit authorization.

For a private repository, configure a read-only GitHub credential for **rcom**
(home `/var/lib/rcom`). Root's and the SSH user's Git credentials are separate.
Do not embed tokens in URLs or the JSON file. Interactive prompts are disabled.
The PlatformIO CLI is `/opt/rcom/.venv-pio/bin/pio`; its cache/toolchains live at
`/var/lib/rcom/firmware/platformio`, inside the existing service's writable data
directory. The running service's sandbox is retained. The target must expose
Espressif native USB (VID `303a`); UART bridge adapters are not offered by this
workflow. USB enumeration cannot by itself prove a device is in bootloader mode;
the operator must perform the button sequence and identify the correct module.

The commands use fixed argument arrays, an explicit environment and upload port:

```sh
/opt/rcom/.venv-pio/bin/pio run --project-dir /var/lib/rcom/firmware/staging --environment esp32-s3-devkitc-1 --jobs 2
/opt/rcom/.venv-pio/bin/pio run --project-dir /var/lib/rcom/firmware/staging --environment esp32-s3-devkitc-1 --jobs 2 --target nobuild --target upload --upload-port /dev/ttyACM0
```

The selected port may differ from this example. Source is not refetched between
build and upload. Source download, dependency installation/build and upload have
limits of 3 minutes, 2 hours and 5 minutes, respectively. Timeout errors identify
the command and its time limit. Timeouts/shutdown terminate the entire compiler/uploader process
group before releasing ownership. The UI shows bounded command output; session
state and the last uploaded Git commit are saved in
`/var/lib/rcom/firmware/status.json`.

See the official [PlatformIO run options](https://docs.platformio.org/en/latest/core/userguide/cmd_run.html),
[PlatformIO cache configuration](https://docs.platformio.org/en/stable/projectconf/sections/platformio/options/directory/core_dir.html)
and [ESP32-S3 boot selection](https://docs.espressif.com/projects/esptool/en/latest/esp32s3/advanced-topics/boot-mode-selection.html).
Real Pi USB permissions, the ARM toolchain download, the physical button sequence
and actual flashing still require validation on the instrument.
