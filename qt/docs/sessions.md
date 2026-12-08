# Instrument sessions

Settings → Sessions replaces Activity:

- **Current** shows this instrument boot, with a live view refreshed every two seconds.
- **History** lists earlier boots, including clean shutdowns and interrupted sessions.
- **Health** retains the drive status, fault-memory readout and fault-reset controls.

A session is identified by the Linux boot ID. Restarting the control service,
console or camera does not create a new session. The shutdown hook marks a normal
instrument shutdown as completed. If power is lost, the next boot marks the
unfinished previous session as interrupted. A session can survive multiple recipes.
Older boots recovered solely from the journal are labelled imported when no
shutdown marker is available.
On development Macs, boot time provides the equivalent identity.

## Capture and retention

Instrument telemetry is sampled at **1 Hz**, independently of the console. It
includes connection/readiness, drive status, actual motion values, telemetry age
and recipe/run/step identity. Commands, results, recipe definitions/effective
settings, step transitions, UI interactions, warnings and errors are recorded as
they occur. Drive commands and replies are logged, excluding routine status/SDO
read polling; camera image pixels are not log data.

The system journal reader follows these services and their systemd/coredump
messages: `rcom-control`, `rcom-camera`, `rcom-console`, and `rcom-update`. Kernel
messages, NetworkManager, UDisks2 and udev service messages are also included.
Entries retain their original timestamps, module,
severity and boot identity. A saved journal cursor and unique cursor constraint
allow reconnect/backfill without duplicate journal entries. Messages that occur
while the control service is stopped are imported from the persistent journal
when it returns. Systemd's own rate limiting and journal vacuuming can limit what
is available; capture status and errors are visible in Sessions.

The **2 GiB combined budget** is split into **1.5 GiB for the session archive** and
**512 MiB for the system journal**. Both use **14-day retention**. Oldest retained
entries are removed automatically under space pressure, including old entries in
a very long running session. The archive starts pruning before its hard SQLite
page limit, leaving room for small rollback transactions. Journald manages its
own allocation at journal-file granularity; limits are operational budgets, not
an exact instantaneous sum of every temporary filesystem block.

The archive is `/var/lib/rcom/sessions/sessions.sqlite3`. Simulation uses a separate
`simulation-sessions` directory. Videos, images and USB exports are separate from
this log budget. SQLite commits use synchronous durability and
small transactions. Disk writes, searches, retention and exports run outside the
motion event loop. The memory queue is bounded; write errors and dropped-entry
counts are shown rather than allowing unlimited memory growth. A full drive or
failed logger does not replay motion or block the Stop command.

Passwords, tokens and credential fields are redacted during collection. Password
keyboard contents are not interaction logs. Normal service logs remain available
through `journalctl` according to the host's journal access permissions.

## Viewing

Choose module **control**, **camera**, **console**, **update**, **kernel**, **network**,
**storage**, **system**,
or all modules. Severity and message search can be combined with the module
filter. Entries are paged in batches of 200; Latest returns to live updates,
Older browses earlier entries. Historical boots are paged in groups of 100.
Tap a log entry to view its full retained message and structured details.

## Export to USB

Mount a writable USB drive using **Storage**, then return to Current or History,
select the intended session and USB volume, and press **Export to USB**.
The export is written to the root of that drive as a uniquely named ZIP:

- `session.json`: session summary, export cutoff, retained entry count, units and coverage.
- `events.jsonl`: structured events, including telemetry and service/kernel logs.
- `README.txt`: field and scope notes.

Exports include **all retained modules and severity levels**, regardless of viewer
filters. An active session is exported up to a fixed committed event ID; logging
continues afterward. The archive is compressed while streaming, without creating
a second local archive. Reads use short batches so a slow USB drive does not hold
an archive read lock for the entire transfer.

The destination is checked for mount identity, UUID, read-only state and separate
local/USB locations. Existing files are never overwritten. The completed ZIP is
read back to verify CRCs and flushed to disk before success is reported. Progress
and Cancel are available. Cancellation, removal or a write/verification error
removes an incomplete export when the destination remains accessible. If retention
changes the exported range during a long export, the export fails explicitly and
can be retried. Unmount through Storage before removing the drive.

## Installation

The updater installs the journal policy, control-service journal access and
shutdown hook automatically. For a fresh/manual installation, after installing
the application and creating the `rcom` service account:

```sh
sudo install -d /etc/systemd/journald.conf.d /etc/systemd/system/rcom-control.service.d
sudo install -m 0644 /opt/rcom/deploy/rcom-journald.conf /etc/systemd/journald.conf.d/rcom.conf
sudo install -m 0644 /opt/rcom/deploy/rcom-sessions.conf /etc/systemd/system/rcom-control.service.d/sessions.conf
sudo install -m 0644 /opt/rcom/deploy/rcom-session-close.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl restart systemd-journald
sudo journalctl --flush
sudo systemctl enable --now rcom-session-close.service
sudo systemctl restart rcom-control
```

References: [journalctl](https://www.freedesktop.org/software/systemd/man/latest/journalctl.html)
and [journald.conf](https://www.freedesktop.org/software/systemd/man/latest/journald.conf.html).
Physical systemd/kernel capture, power-loss recovery and USB export should be
commissioned on the instrument; development tests use journal and USB fixtures.
