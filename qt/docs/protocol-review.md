# Firmware integration review

Reviewed the local PlatformIO project at
`/Users/conorcurley/Documents/PlatformIO/Projects/RCOM-device` and the reference
Next.js `app/page.tsx`. The implemented `src/CommandManager.cpp` is authoritative;
the firmware's `documentation/serialsocs.md` describes several older behaviours.
The frontend and ESP32 sources have not been modified.

## Transport

UTF-8 JSON objects delimited by LF (CRLF accepted), requested at 115200 baud as in
the reference frontend. The current ESP32 uses native USB CDC, not a UART baud
initialisation in `SerialManager::begin()`. The host asserts DTR because the ESP32
waits for its serial host before starting CAN. Firmware receive capacity is 1024
bytes. Every command has an integer `id`; completion responses echo it and contain
`ok`. The host polls `get_status` at 5 Hz. Status responses are flat objects with
`type: "status"`, not the nested object shown in the old documentation. The host
also accepts nested status for compatibility.

The Pi never implements CANopen directly. The ESP32 owns CiA 402 transitions,
SDO sequencing, PDO configuration/publication, heartbeat supervision and homing.
Only one ordinary request is in flight. A controlled `stop` can bypass that lock,
matching the firmware's priority dispatch path. Requests are never automatically
replayed after timeout or reconnection. Telemetry loss for three seconds closes
the serial session, fails outstanding requests and starts bounded backoff.

## Differences from the reference frontend

| Area | Current firmware | Application behaviour |
| --- | --- | --- |
| Startup | `connect`, `initialise`, `init` rejected as `unsupported_legacy_command` | Poll status, stop on connection, require operator recovery; explicit Enable and Home |
| Stop | `quick_stop` and `disable` rejected; normal `stop` supported before busy rejection | Always-visible **Stop motion**, no emergency-stop claim |
| Speed | `configure_velocity` accepts maximum 0–32768; `set_velocity` hands off to cyclic PDO publication | Conservative configurable limit, integer drive units; no ×100 scaling |
| Homing | `home` requires `configure_homing`; `homed` is retained separately from mode-dependent statusword bits | Require verified installation method; trust `homed`, not bit 12 outside homing mode |
| Position | `move_abs` completes on setpoint acknowledgment, not physical arrival | Follow every move with `wait_target` and an operation deadline |
| Status | No `connected` or heartbeat-age field; `moving` comes from statusword bit 8 | Verify CAN using read-only SDO 0x6041; display measured velocity; avoid trusting `moving` |
| Fault reset | `fault_reset` also enables operation | Explicit **Reset fault & enable** confirmation |
| Fault history | `get_errors` returns cached `faults` integer array | Show as cached history in activity log |
| Network management | Old documentation lists `nmt_*`; current dispatch does not implement these | No unsupported NMT controls exposed |

## Supported operator sequences

- Connection: status poll → controlled stop → operator Recover → verify actual
  zero speed over three direct SDO 0x606C samples and read drive statusword.
- Enable: read 0x6041 → `enable` → status.
- Home: stop and verify zero → `configure_homing` → `home` → status.
- Speed: verify readiness and CAN → `configure_velocity` if mode/configuration
  changed → `set_velocity`.
- Position: verify readiness and CAN → stop and verify zero →
  `configure_position` if needed → `move_abs` → `wait_target` → status.
- Recipe: verify readiness → initial stop → validated steps → final verified stop.
  A speed step reaches the directly read actual velocity within 2% (minimum 1 unit) before its hold,
  then stops. A position step waits for arrival. Wait steps preserve the current
  stationary state. CAN/status are checked during timed holds.
- Cancellation: cancel the Python operation before issuing priority stop, preventing
  later steps from being sent. There is no automatic resume or pause/restart of
  an interrupted step.

## Commissioning constraints

Units are not physically defined by the supplied firmware. The old frontend's
×100 conversion would send a default 150000 maximum that this firmware rejects.
The new software intentionally uses drive units. Set real speed, acceleration and
travel limits with the instrument builder before use. Default limits are examples,
not mechanically validated ratings. Homing is unconfigured on real hardware;
method 35 is used **only in the simulator** unless explicitly commissioned in the
installation configuration. That method can establish a reference at the current
position rather than seeking a physical datum; it is not a universal default.

`get_status` is cached. Standstill and recipe speed arrival are independently
verified with direct read-only SDO reads of 0x606C. An idle and continuous-velocity CAN probe verifies that
the drive responds, but the firmware does not report PDO age, position/velocity
sample age, heartbeat state or a per-boot identifier. SDO health alone cannot prove
that every telemetry value is fresh. During a long configure/home/target operation,
ordinary SDO probes cannot be interleaved because the firmware is busy; its own
heartbeat checks and operation deadlines apply. Validate feedback updates on the
real drive before accepting a run. Recommended future firmware additions are
feedback timestamps, explicit CAN link state and a host-command watchdog.

The firmware has no serial-host-loss motion watchdog. Removing USB or killing the
Pi cannot guarantee a motor stop: a best-effort stop is sent on graceful service
shutdown, on faults while connected, and on every new connection. A disconnected
host cannot stop the drive. Power loss, a frozen Pi, USB removal and drive faults
must be covered by independent physical protection. A commercially released
instrument needs that protection and hardware commissioning; GUI software is not
a safety system.

No firmware change was made as part of this frontend implementation.
