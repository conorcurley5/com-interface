# Validation — 27 November 2026

## Settings shutdown button (2026-12-08)

- All 251 unit tests pass. Power tests mock the logind call and verify stop-before-
  poweroff ordering, stop/permission failures, duplicate requests, waiting for an
  existing stop, blocked updates/storage work, and explicit offline physical-stop
  confirmation. A failed shutdown restores recovery requirements.
- The updater fixture verifies installation of the limited power-off polkit rule.
- QML smoke interactions and renders pass at 1280×800 and 1024×600: the power button
  stays pinned below the scrollable Settings tree, confirmation is required,
  online/offline requests carry the correct acknowledgement, and the button is
  disabled while shutdown is pending. The compact render was inspected.
- No real host power-off was requested. Actual Pi power-off and polkit access
  remain to be verified on the instrument.

## Boot sessions and USB export (2026-12-08)

- All 243 unit tests pass. Focused session/export tests also pass with database
  ResourceWarnings treated as errors after the final retention and manifest edits.
- Boot identity survives control/console restarts. Tests cover new boots marking
  unfinished sessions interrupted, clean-shutdown finalization, journal cursor
  deduplication, 1 Hz telemetry, redacted requests and subsequent messages,
  module/level/search filters, event and history pagination, expiry and archive cap.
- Journal reader fixtures verify untailed backfill, unit/coredump/kernel matches,
  original boot identity and Python service severity. Deployment fixtures verify
  persistent journal policy, read permissions and shutdown-hook installation;
  actual systemd services were not changed during tests.
- USB fixtures create and verify real ZIP archives containing the session summary
  and complete retained event stream regardless of viewer filters. Tests cover
  changed UUIDs, read-only/unmounted drives and removal during writing, including
  partial-file cleanup. Logging and export workers remain outside the motion loop.
- QML smoke interactions/render checks pass at 1280×800 and 1024×600: Sessions
  Current/History/Health, module/severity filters, selected boot and USB export
  target, fixed history pane width and stable USB selection after refresh.
- Physical Pi journal access, shutdown/power-loss recovery and removable-media
  permissions still need commissioning. See [Sessions](sessions.md).

## Video telemetry, joined panels and run ETA (2026-12-08)

- All 223 unit tests pass. Live MP4 tests verify the primary-blue strip is
  encoded in the video, telemetry changes between steps, and the per-frame JSONL
  sidecar has one entry for every encoded frame. Strip tests check white text,
  left/bottom placement, the rounded top-right corner and stale actuals.
- The camera IPC tests cover initial metadata and ongoing telemetry updates,
  ownership/token checks, rejected invalid samples and exact finalized video URLs.
  Updater tests verify Pillow is prepared before service shutdown and a failed
  dependency download leaves services running.
- ETA tests cover known remaining holds/waits, observed motion overhead, position
  progress, initial uncertainty and terminal states. Stop/cancellation tests still
  verify the motor is stopped before camera cleanup.
- QML smoke interactions and renders pass at 1280×800 and 1024×600. Control,
  recipe run, Wi-Fi and Storage share single panels with vertical dividers and
  retain their previous padding. The rounded completion modal and adjacent ETA
  were inspected in the renders.
- A delayed image provider holds a video frame load for 300 ms. Pixel checks
  confirm the old frame remains visible until its replacement arrives, rather
  than exposing the black background. This applies to Storage and recipe playback.
- Annotation is performed live in the encoder thread, with no post-rendering
  stage. Hardware throughput and instrument telemetry on the Pi remain unverified.

## Recipe run screen and completion playback (2026-12-08)

- The run snapshot carries a unique run ID, a copy of its steps, completed-step
  count, phase, timed-hold progress and the finalized recording result. Progress
  remains below 100% until final stop and video cleanup complete, and freezes
  while cancellation cleanup runs.
- The camera worker and camera IPC return the exact recording URL after encoder
  finalization. An in-memory service/client test verifies the returned URL refers
  to the file saved by that session.
- All 216 unit tests pass. Focused progress, recording completion and cancellation
  tests also pass after the final progress-freezing change.
- QML interaction/render checks pass at 1280×800 and 1024×600: automatic run
  navigation, equal-width panels, active/upcoming steps, actual motion values,
  progress, camera preview subscription, returning to a live run, Stop, cancelled
  runs, completion modal, real FFmpeg play/pause and closing the decoder. Repeated
  snapshots and a subsequent run without imaging do not reopen an old video.
- Renders of the run screen and completion modal were inspected. Physical
  camera/motor operation on the Pi remains unverified.

## Recipe transitions and Wi-Fi grouping (2026-12-08)

- A five-step velocity sequence (500 → 1500 → 2000 → 1200 → 1800) with
  changing ramps uses one full mode configuration, with no Stop or full
  reconfiguration between targets. Six steps with omitted optional telemetry
  also retain the acknowledged setup. The simulator models the real firmware's
  target reset on full configuration to catch this regression.
- Four position steps retain their configuration while still waiting for each
  target. Profile-write failures and confirmed mode loss stop/fault the run
  without advancing or silently reconfiguring. Manual moves restore default
  ramps through direct register updates.
- Network scan tests cover duplicate SSIDs, strongest BSSID selection, a weaker
  connected AP, equal-strength ties, escaped SSIDs and distinct letter case.
  The QML smoke test replaces the selected SSID's BSSID and verifies Connect
  uses the new strongest AP while retaining the password.
- All 215 unit tests pass, including 36 backend and 21 settings tests. QML
  interactions and renders pass at 1280×800 and 1024×600. Physical drive
  transitions and live Wi-Fi scanning still require a Pi check.

## Telemetry timeout diagnostics (2026-12-07)

- Added a single detailed log entry before telemetry timeout closes the link:
  session/status/last-byte ages, bytes and JSON frames received since the last
  status, invalid/oversized frames, status polls and the maximum serial-pump gap.
  This distinguishes serial silence, unreadable output, other JSON replies and
  delayed control-loop scheduling without changing the three-second deadline.
- All 12 parser/transport tests pass, including simulated silence, malformed
  output, non-status JSON and a delayed serial pump. The full 124-test unit suite
  also passes. No physical instrument test has been run for this change.
- Supplied Pi logs show the dropout at 17:24:24, about 93 seconds after the last
  speed completion, while moving. No kernel USB events were supplied for that
  interval. One malformed frame at 17:20:06 predates the dropout by minutes and
  does not establish a cause. Firmware USB transmit blocking remains a candidate,
  not a confirmed diagnosis.

## Serial reconnect correction (2026-12-07)

- Reproduced a serial worker crash after a request timeout or incomplete write:
  the request closed the link while the worker was asleep, and its next read
  attempted to use the cleared serial handle.
- The worker now leaves that session and reconnects with the existing backoff.
  Regression coverage checks both failures, a successful request after reconnect,
  and that the failed motion command is sent only once. All five transport tests
  pass locally using a serial fixture. The full 123-test unit suite also passes.
- The reported dropout after roughly 60 seconds still needs instrument logs to
  identify the initial trigger; no connection lifetime limit was found in the
  Qt transport. This correction has not been tested on the physical instrument.

## Storage mount correction (2026-11-30)

- Fixed discovery discarding every mount path when a USB filesystem had multiple
  mounts. It now selects a path under a supported external mount directory.
- Mount success requires discovery and a readable USB listing, with a brief retry
  for delayed visibility. Invisible mounts and access errors appear in the USB
  browser. A different drive cannot satisfy the mount completion check.
- All 116 existing/expanded unit tests passed; the final additional drive-removal
  regression also passes in the 26-test storage suite. Python compilation and
  tracked whitespace checks pass.
- Added QML assertions for the unmount/mount listing transition and explicit USB
  errors. These rendering checks were not run: PySide6 is unavailable locally and
  installing it failed because the package host could not be resolved. Physical
  USB mounting and service namespace visibility still require a Pi check.

## Passed locally

- Navigation icons/toasts update: removed the sidebar R; implemented vector
  sliders, route, hard drive and bell icons plus computer/Wi-Fi/monitor/heart
  settings icons. Control errors now enter notification history and toast on
  arrival. QML smoke verifies expiry/history retention, burst queuing, dismissal,
  opening the center, controller error/event delivery and repeated-snapshot
  deduplication. Inspected both screen sizes with no QML runtime warnings.

- Settings navigation update: secondary accordion sidebar with Instrument,
  Network, Display and Activity categories; Storage moved to main navigation.
  QML smoke exercises every child category at 1024×600, checks that instrument
  edits survive category switches until saved, and verifies Storage actions on
  its independent main page. Inspected 1280×800/1024×600 renders with no QML
  warnings; the primary sidebar leaves notifications accessible with four tabs.

- Console layout update: removed the global header/footer, renamed Manual to
  Control, added sidebar notifications/connection state and scoped all stop
  buttons to Control. Expanded QML smoke checks cover notification history/read
  state, offline indicators, Control Stop with dialogs/dimming, and absence of
  stop buttons on Recipes/Settings. Inspected both supported screen sizes with
  no QML warnings. Fixed idle-timer restarts while dimming is disabled; the smoke
  test verifies that Never remains disabled after touch.

- Storage update: all 73 backend/settings/storage/updater tests pass. The 19 new
  storage tests cover USB discovery/system disk exclusion, copy/move in both
  directions, collision refusal, cancellation/partial cleanup, full media,
  failed writes/unplug, changing sources, recipe import validation, traversal/link
  rejection, read-only media, diagnostics and same-client Stop concurrency.
- Actual Storage QML controls exercised for categories, folder navigation/new
  folders, copy/move confirmation, USB mount/unmount and diagnostics. Inspected
  1280×800 and 1024×600 renders; no QML warnings.

- Settings update: all 54 backend/settings/updater tests pass on Python 3.9.
  The 19 settings tests cover configuration application/persistence and rejected
  saves, recipe compatibility, Wi-Fi scan parsing, private credential handling,
  authentication failure cleanup, display brightness/dimming persistence and
  host job isolation from Stop. OS network/brightness commands use fixtures.
- Expanded Qt smoke test passes on PySide6 6.9.2: Instrument editing and save,
  Network scan/connect/disconnect and password space preservation, Display
  brightness/idle dimming, and Stop above the dim overlay. Inspected all new
  settings tabs at 1280×800 and 1024×600; no QML warnings. The actual offline GUI
  bridge also renders successfully.

- 19 updater regression tests on Python 3.9: sudo caller staging resolution,
  reported motion/recipe refusal, updates with disconnected or missing telemetry,
  checks after packaging and console stop,
  identical wheel installation into both environments, single-environment installs,
  build/install/startup failures, and control socket/startup checks. Source copying
  was exercised with real rsync in temporary directories, including environment
  and local configuration preservation and obsolete module removal. Systemd and
  pip operations in updater tests use fixtures; no Pi installation was modified.
- 16 backend tests on Python 3.13; the backend suite also ran on the host's Python
  3.9 before the final additions. No Qt or serial dependency is required for these
  tests.
- Serial pump exercised with a transport fixture: DTR assertion, status polling,
  request/response ID correlation, unplug/reconnect and no motion replay.
- Fragmented JSON framing, malformed/oversized frame resynchronisation, command
  timeout, partial writes and priority-stop bypass of the ordinary request lock.
- Recipe persistence roundtrip, corruption reporting, validation, motion limits,
  sequential execution, target-arrival waiting, final standstill, cancellation,
  fault gating and recovery after disconnect.
- Actual Qt Quick UI loaded and rendered using local PySide6 6.9.2, offscreen with
  the software renderer. Touch-like pointer interactions exercised navigation,
  numerical entry, both directions, busy-state gating, Stop, recipe creation,
  naming and saving, dialog stop access, and offline locking.
- Inspected Manual, Recipes, recipe editor, System and keypad/keyboard renders;
  checked landscape layouts at 1280×800 and 1024×600. No QML runtime warnings in
  the smoke test.
- Real GUI bridge launched in the disconnected state and rendered successfully.
- Built the Python wheel, including QML pages and reusable components.
- Python compilation and whitespace checks.

## Not verified in this environment

- Real USB mount/hotplug and writes inside the Pi service namespace, filesystem
  ownership and deployed UDisks polkit authorization. See [Storage setup](storage.md).

- Real NetworkManager authentication, deployed polkit/backlight permissions and
  physical sysfs/DDC monitor brightness. See [Settings setup](settings.md) for
  the one-time Pi installation and hardware availability limits.

- End-to-end `rcom-update` execution on the Pi, including wheel build dependencies,
  actual systemd shutdown/startup and real package installs into its two environments.

Target follow-up: the user confirmed that the interface displays on the Pi with
the OS Qt runtime and an explicit KMS configuration selecting Qt `HDMI2`, which
corresponds to the board's socket labelled `HDMI1`. That successful test ran as
root. The user subsequently confirmed that the normal `rcom` systemd service also
displays correctly with the OS runtime/output override. Unattended reboot startup
and induced crash recovery have not yet been reported as verified.

- Two-process Unix-socket integration: the execution sandbox rejects local socket
  listeners. The controller and QML were tested directly instead.
- Real serial hardware: pyserial could not be downloaded here because outbound
  DNS/network access is restricted. The production dependency is declared in the
  package; serial behaviour was tested through the transport fixture.
- Raspberry Pi EGLFS/KMS rendering, touchscreen input and calibration, systemd
  startup, service restart and tty/DRM permissions. The supplied units are target
  installation templates, not configurations already deployed to a Pi.
- Drive commissioning: actual unit scaling, mechanical limits, homing, loaded stop
  times, CAN failures and physical emergency-stop behaviour.

Before commercial release, complete those target checks and address the firmware's
missing host-loss watchdog. See [the protocol review](protocol-review.md).

## Camera fullscreen correction (2026-11-27)

- Reproduced the old fullscreen sizing failure in Qt: the reparented preview kept
  its panel dimensions despite the fullscreen background opening.
- Replaced layout reparenting with a dedicated fullscreen CameraView loaded into
  a window-sized container. The image anchors to the complete view; controls are
  overlaid and aspect crop removes letterboxing. Only the visible view loads frames.
- Changed preview activation to follow the selected page, avoiding a transient
  stream stop while the panel's parent becomes visible again on fullscreen exit.
- Full QML smoke suite passes with PySide6 6.9.2, offscreen/software rendering.
- Targeted `qt/tests/qml_smoke.py --camera-only` checks pass at 1280×800 and
  1024×600, using a 4:3 test image: full image bounds and painted coverage, colored
  corner pixels without a black border, fullscreen exit, uninterrupted preview,
  accessible Stop motion, and unclipped Instrument/Camera button labels.
- A deliberately delayed replacement image keeps the previous frame visible and
  then displays the replacement, covering the asynchronous-loading black flash.
- These checks exercise Qt rendering and UI behaviour, not physical USB capture.
