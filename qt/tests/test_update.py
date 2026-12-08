"""Updater regression tests: no systemd, root access, Qt or hardware required."""
import copy
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile


SCRIPT = Path(__file__).resolve().parents[1] / "deploy/rcom-update"
loader = importlib.machinery.SourceFileLoader("rcom_update", str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
updater = importlib.util.module_from_spec(spec)
loader.exec_module(updater)


def idle():
    return dict(type="snapshot", online=True, canVerified=True, busy=False, stopping=False,
                status=dict(velocityActual=0, busy=False), run=dict(state="idle"),
                standstill=dict(settled=True))


class IdleTests(unittest.TestCase):
    def test_accepts_stopped_instrument_without_requiring_homing(self):
        updater.require_idle(idle())

    def test_tolerates_noise_but_requires_settling_and_respects_configured_threshold(self):
        for speed in (-5, -3, 0, 3, 5):
            updater.require_idle(dict(idle(), status=dict(velocityActual=speed)))
        with self.assertRaises(updater.UpdateError):
            updater.require_idle(dict(idle(), status=dict(velocityActual=3), standstill=dict(settled=False)))
        with self.assertRaises(updater.UpdateError):
            updater.require_idle(dict(idle(), status=dict(velocityActual=3), config=dict(standstill_tolerance=2)))

    def test_older_daemon_is_sampled_across_the_settling_window_before_bootstrap(self):
        legacy = idle()
        del legacy["standstill"]
        legacy["status"]["velocityActual"] = 3
        clock = [0.0]
        def advance(seconds): clock[0] += seconds
        with patch.object(updater, "service_state", return_value="active"), \
                patch.object(updater, "read_snapshot", return_value=legacy) as read, \
                patch.object(updater.time, "monotonic", side_effect=lambda: clock[0]), \
                patch.object(updater.time, "sleep", side_effect=advance):
            updater.check_instrument(Path("/fixture.sock"))
        self.assertGreaterEqual(clock[0], 1)
        self.assertGreater(read.call_count, 1)

    def test_refuses_reported_motion_or_active_operation(self):
        cases = [dict(busy=True), dict(stopping=True), dict(maintenance="firmware"), dict(run=dict(state="running")),
                 dict(status=dict(velocityActual=20)), dict(status=dict(velocityActual=-20)),
                 dict(status=dict(velocityActual=0, busy=True)),
                 dict(status=dict(velocityActual=0, moving=True)), dict(run={})]
        for changes in cases:
            with self.subTest(changes=changes), self.assertRaises(updater.UpdateError):
                updater.require_idle(dict(idle(), **changes))

    def test_accepts_disconnected_or_missing_velocity_telemetry(self):
        cases = [dict(online=False), dict(canVerified=False), dict(status={}),
                 dict(online=False, canVerified=False, status={}),
                 dict(status=dict(velocityActual=None)), dict(status=dict(velocityActual=True)),
                 dict(status=dict(velocityActual=float("nan")))]
        for changes in cases:
            with self.subTest(changes=changes):
                updater.require_idle(dict(idle(), **changes))
        # Missing CAN verification never overrides explicit motion evidence.
        with self.assertRaises(updater.UpdateError):
            updater.require_idle(dict(idle(), canVerified=False, status=dict(velocityActual=20)))

    def test_sudo_uses_callers_home(self):
        with patch.dict(updater.os.environ, SUDO_USER="operator"), \
                patch.object(updater.pwd, "getpwnam", return_value=SimpleNamespace(pw_dir="/home/operator")):
            self.assertEqual(updater.default_source(), Path("/home/operator/rcom"))

    def test_reads_fragmented_snapshot_and_rejects_truncated_response(self):
        with patch.object(updater.socket, "socket") as factory:
            client = factory.return_value.__enter__.return_value
            encoded = json.dumps(idle()).encode() + b"\n"
            client.recv.side_effect = [encoded[:10], encoded[10:]]
            self.assertEqual(updater.read_snapshot(Path("/fixture.sock")), idle())
            client.recv.side_effect = [b'{"type":', b""]
            with self.assertRaises(updater.UpdateError):
                updater.read_snapshot(Path("/fixture.sock"))


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "staging"
        self.destination = self.root / "installed"
        self.source.mkdir()
        (self.source / "rcom").mkdir()
        for name in ("__init__.py", "config.py", "daemon.py", "gui.py"):
            (self.source / "rcom" / name).write_text("# new application\n")
        (self.source / "pyproject.toml").write_text('[project]\nname = "rcom-control"\n')
        for name in (".venv", ".venv-os"):
            binary = self.destination / name / "bin/python"
            binary.parent.mkdir(parents=True)
            binary.write_text("existing environment")
        self.config = self.root / "config.json"
        self.config.write_text('{"max_speed": 123}')
        self.socket = self.root / "control.sock"
        self.states = {service: "active" for service in updater.SERVICES}
        self.camera_installed = False
        self.commands = []
        self.deployed_source = None
        self.snapshots = []
        self.failure = None
        self.service_failure = None

        def run(*args, capture=False):
            args = tuple(str(arg) for arg in args)
            self.commands.append(args)
            if args[0] == "systemctl":
                if args[1] == "show":
                    value = ("not-found" if args[-1] == updater.CAMERA and not self.camera_installed else "loaded") if "--property=LoadState" in args else self.states[args[-1]]
                    return SimpleNamespace(stdout=value + "\n")
                if args[1] in {"stop", "start"}:
                    for service in args[2:]:
                        self.states[service] = "inactive" if args[1] == "stop" else "active"
                    if args[1] == "start" and self.service_failure:
                        self.states[self.service_failure] = "failed"
            elif "wheel" in args:
                wheels = Path(args[args.index("--wheel-dir") + 1])
                with zipfile.ZipFile(wheels / "rcom_control-0.1.0-py3-none-any.whl", "w") as archive:
                    archive.writestr("rcom_control-0.1.0.dist-info/METADATA", "Name: rcom-control\n")
                # Simulate staging changing after packaging. Only prepared files should deploy.
                (self.source / "rcom/daemon.py").write_text("# changed during build\n")
            elif args[0] == "rsync" and "--delete" not in args:
                self.deployed_source = (Path(args[-2]) / "rcom/daemon.py").read_text()
            if self.failure and self.failure(args):
                raise subprocess.CalledProcessError(1, args)
            return SimpleNamespace(stdout="")

        def snapshot(path):
            return copy.deepcopy(self.snapshots.pop(0) if self.snapshots else idle())

        for patcher in (patch.object(updater, "run", side_effect=run),
                        patch.object(updater, "read_snapshot", side_effect=snapshot),
                        patch.object(updater, "wait_healthy", side_effect=self.health)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def health(self, socket_path, services=updater.SERVICES):
        if any(state != "active" for state in self.states.values()):
            raise updater.UpdateError("Startup failed")

    def deploy(self):
        updater.deploy(self.source, self.destination, self.socket, self.config)

    def test_installed_camera_is_stopped_and_restarted_with_application(self):
        self.camera_installed = True
        self.states[updater.CAMERA] = "active"
        self.deploy()
        self.assertIn(("systemctl", "stop", updater.CAMERA), self.commands)
        self.assertIn(("systemctl", "start", *updater.SERVICES, updater.CAMERA), self.commands)
        checks = [args for args in self.commands if args[-1] == "from pypylon import pylon; import numpy"]
        self.assertEqual(len(checks), 1)

    def test_session_journal_policy_permissions_and_shutdown_hook_are_installed(self):
        deploy=self.source/"deploy"
        deploy.mkdir()
        for name in ("rcom-session-close.service","rcom-journald.conf","rcom-sessions.conf"):
            (deploy/name).write_text((SCRIPT.parent/name).read_text())
        self.deploy()
        self.assertIn(("systemctl","enable","--now","rcom-session-close.service"),self.commands)
        self.assertIn(("journalctl","--flush"),self.commands)
        self.assertIn(("systemctl","restart","systemd-journald.service"),self.commands)

    def test_power_rule_is_installed_with_the_application(self):
        deploy=self.source/"deploy"
        deploy.mkdir()
        (deploy/"49-rcom-power.rules").write_text((SCRIPT.parent/"49-rcom-power.rules").read_text())
        self.deploy()
        self.assertTrue(any(args[0]=="install" and args[-1]=="/etc/polkit-1/rules.d/49-rcom-power.rules" for args in self.commands))

    def test_missing_camera_dependency_fails_before_services_stop(self):
        self.camera_installed = True
        self.states[updater.CAMERA] = "active"
        self.failure = lambda args: args[-1] == "from pypylon import pylon; import numpy"
        with self.assertRaises(subprocess.CalledProcessError):
            self.deploy()
        self.assertFalse(self.mutations())
        self.assertEqual(set(self.states.values()), {"active"})

    def test_video_overlay_dependency_is_prepared_before_any_service_stops(self):
        self.camera_installed = True
        self.states[updater.CAMERA] = "active"
        checks = []
        def fail_first_import(args):
            if args[-1] == "from PIL import Image, ImageDraw, ImageFont":
                checks.append(args)
                return len(checks)==1
            return False
        self.failure = fail_first_import
        self.deploy()
        install = next(i for i,args in enumerate(self.commands) if "Pillow>=10,<13" in args)
        stop = next(i for i,args in enumerate(self.commands) if args[:2]==("systemctl","stop"))
        self.assertLess(install,stop)
        self.assertEqual(len(checks),2)

    def test_video_dependency_download_failure_leaves_services_running(self):
        self.camera_installed = True
        self.states[updater.CAMERA] = "active"
        self.failure = lambda args: args[-1] in ("from PIL import Image, ImageDraw, ImageFont", "Pillow>=10,<13")
        with self.assertRaises(subprocess.CalledProcessError):
            self.deploy()
        self.assertFalse(any(args[:2]==("systemctl","stop") for args in self.commands))
        self.assertEqual(set(self.states.values()), {"active"})

    def mutations(self):
        return [args for args in self.commands if args[:2] in {
            ("systemctl", "stop"), ("systemctl", "start")} or args[0] == "rsync" or "install" in args]

    def test_installs_same_wheel_in_both_environments_before_starting(self):
        self.deploy()
        installs = [args for args in self.commands if "install" in args]
        self.assertEqual(len(installs), 2)
        self.assertEqual(installs[0][-1], installs[1][-1])
        for args in installs:
            self.assertIn("--no-deps", args)
            self.assertIn("--no-index", args)
        starts = [args for args in self.commands if args[:2] == ("systemctl", "start")]
        self.assertEqual(starts, [("systemctl", "start", *updater.SERVICES)])
        self.assertLess(self.commands.index(installs[-1]), self.commands.index(starts[0]))
        self.assertEqual(self.config.read_text(), '{"max_speed": 123}')
        self.assertEqual(self.deployed_source, "# new application\n")

    def test_can_update_a_single_environment_installation(self):
        shutil.rmtree(self.destination / ".venv-os")
        self.deploy()
        self.assertEqual(len([args for args in self.commands if "install" in args]), 1)

    def test_build_failure_leaves_services_untouched(self):
        self.failure = lambda args: "wheel" in args
        with self.assertRaises(subprocess.CalledProcessError):
            self.deploy()
        self.assertEqual(self.mutations(), [])
        self.assertEqual(set(self.states.values()), {"active"})

    def test_busy_service_refuses_before_shutdown(self):
        for state in (dict(idle(), busy=True), dict(idle(), run=dict(state="running"))):
            self.snapshots = [state]
            with self.assertRaises(updater.UpdateError):
                self.deploy()
            self.assertEqual(self.mutations(), [])

    def test_disconnected_instrument_can_update_without_manual_service_stop(self):
        self.snapshots = [dict(idle(), online=False, canVerified=False, status={}) for _ in range(3)]
        self.deploy()
        self.assertEqual(len([args for args in self.commands if "install" in args]), 2)
        self.assertEqual(set(self.states.values()), {"active"})

    def test_rechecks_motion_after_build(self):
        self.snapshots = [idle(), dict(idle(), busy=True)]
        with self.assertRaises(updater.UpdateError):
            self.deploy()
        self.assertEqual(self.mutations(), [])

    def test_motion_after_console_stop_aborts_without_replacing_files(self):
        self.snapshots = [idle(), idle(), dict(idle(), busy=True)]
        with self.assertRaises(updater.UpdateError):
            self.deploy()
        self.assertFalse(any(args[0] == "rsync" or "install" in args for args in self.commands))
        self.assertEqual(set(self.states.values()), {"inactive"})

    def test_partial_install_does_not_restart_services(self):
        self.failure = lambda args: "install" in args and ".venv-os" in args[0]
        with self.assertRaises(subprocess.CalledProcessError):
            self.deploy()
        self.assertEqual(set(self.states.values()), {"inactive"})
        self.assertFalse(any(args[:2] == ("systemctl", "start") for args in self.commands))

    def test_failed_start_stops_both_services(self):
        self.service_failure = updater.CONSOLE
        with self.assertRaises(updater.UpdateError):
            self.deploy()
        self.assertEqual(set(self.states.values()), {"inactive"})

    def test_rejects_overlapping_directories_and_incomplete_source(self):
        with self.assertRaises(updater.UpdateError):
            updater.deploy(self.source, self.source / "installed", self.socket, self.config)
        (self.source / "rcom/daemon.py").unlink()
        with self.assertRaises(updater.UpdateError):
            self.deploy()
        self.assertEqual(self.commands, [])

    def test_stopped_services_can_be_updated_but_manual_socket_is_rejected(self):
        self.states = {service: "inactive" for service in updater.SERVICES}
        self.socket.touch()
        with self.assertRaises(updater.UpdateError):
            self.deploy()
        self.assertEqual(self.mutations(), [])
        self.socket.unlink()
        self.deploy()

    @unittest.skipUnless(shutil.which("rsync"), "rsync is not installed")
    def test_real_source_copy_preserves_environments_and_removes_obsolete_modules(self):
        # Use real rsync against a temporary installation, never the host's /opt/rcom.
        (self.destination / "rcom").mkdir()
        (self.destination / "rcom/removed.py").write_text("obsolete")
        (self.destination / "local-note.txt").write_text("keep")
        (self.destination / "config.json").write_text("keep config")
        (self.source / "config.json").write_text("must not replace config")
        (self.source / ".venv").mkdir()
        (self.source / ".venv/macos-file").write_text("must not copy")
        original_run = lambda *args, **kwargs: subprocess.run([str(a) for a in args], check=True)
        with patch.object(updater, "run", side_effect=original_run):
            updater.copy_source(self.source, self.destination)
        self.assertFalse((self.destination / "rcom/removed.py").exists())
        self.assertFalse((self.destination / ".venv/macos-file").exists())
        self.assertEqual((self.destination / ".venv/bin/python").read_text(), "existing environment")
        self.assertEqual((self.destination / "config.json").read_text(), "keep config")
        self.assertTrue((self.destination / "local-note.txt").exists())


class StartupTests(unittest.TestCase):
    def test_health_checks_service_stability_and_control_socket(self):
        with patch.object(updater, "service_state", return_value="active") as state, \
                patch.object(updater.time, "monotonic", side_effect=[0, 0, 5]), \
                patch.object(updater.time, "sleep"), \
                patch.object(updater, "read_snapshot", return_value=idle()) as snapshot:
            updater.wait_healthy(Path("/fixture.sock"))
            self.assertEqual(state.call_count, 4)
            snapshot.assert_called_once_with(Path("/fixture.sock"))

    def test_service_crash_and_missing_socket_fail_health_check(self):
        with patch.object(updater, "service_state", return_value="failed"):
            with self.assertRaises(updater.UpdateError):
                updater.wait_healthy(Path("/fixture.sock"))
        with patch.object(updater, "service_state", return_value="active"), \
                patch.object(updater.time, "monotonic", side_effect=[0, 5]), \
                patch.object(updater, "read_snapshot", side_effect=OSError("missing")):
            with self.assertRaises(OSError):
                updater.wait_healthy(Path("/fixture.sock"))


class GitHubTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.config = self.root / "update.json"
        self.status = self.root / "status.json"
        self.values = dict(repository="https://github.com/example/rcom.git", branch="main")
        self.config.write_text(json.dumps(self.values))

    def test_only_root_owned_configuration_and_credential_free_github_urls(self):
        trusted = SimpleNamespace(st_uid=0, st_mode=0o100644)
        with patch.object(Path, "stat", return_value=trusted), patch.object(updater, "run") as command:
            self.assertEqual(updater.github_config(self.config), self.values)
            command.assert_called_once_with("git", "check-ref-format", "--branch", "main", capture=True)
            for changes in (dict(repository="https://token@github.com/org/repo"),
                            dict(repository="file:///tmp/source"), dict(branch="--upload-pack=bad"),
                            dict(branch="main;command")):
                self.config.write_text(json.dumps(dict(self.values, **changes)))
                with self.assertRaises(updater.UpdateError):
                    updater.github_config(self.config)
        for metadata in (SimpleNamespace(st_uid=999, st_mode=0o100644),
                         SimpleNamespace(st_uid=0, st_mode=0o100664)):
            with patch.object(Path, "stat", return_value=metadata), self.assertRaises(updater.UpdateError):
                updater.github_config(self.config)

    def test_download_build_and_deploy_report_success_and_commit(self):
        updater.write_update_status(dict(installedCommit="old"), self.status)
        observed = []
        def deploy(source, *args, progress):
            self.assertFalse(source.exists())  # clone is mocked; no real checkout or install
            progress("Installing fixture…")
            observed.append(json.loads(self.status.read_text())["message"])
        with patch.object(updater, "github_config", return_value=self.values), \
                patch.object(updater, "check_instrument"), \
                patch.object(updater.shutil, "which", return_value="/usr/bin/git"), \
                patch.object(updater.subprocess, "run") as clone, \
                patch.object(updater, "run", return_value=SimpleNamespace(stdout="abc123\n")), \
                patch.object(updater, "deploy", side_effect=deploy):
            updater.deploy_github(self.config, self.status)
        arguments, options = clone.call_args
        self.assertIn("--depth", arguments[0])
        self.assertIn(self.values["repository"], arguments[0])
        self.assertEqual(options["env"]["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(options["timeout"], 180)
        saved = json.loads(self.status.read_text())
        self.assertEqual(saved["phase"], "completed")
        self.assertEqual(saved["installedCommit"], "abc123")
        self.assertEqual(observed, ["Installing fixture…"])
        self.assertEqual(self.status.stat().st_mode & 0o777, 0o644)
        self.assertFalse(list(self.root.glob(".status-*")))

    def test_failed_download_never_deploys_and_preserves_last_installed_commit(self):
        updater.write_update_status(dict(installedCommit="working"), self.status)
        with patch.object(updater, "github_config", return_value=self.values), \
                patch.object(updater, "check_instrument"), \
                patch.object(updater.shutil, "which", return_value="/usr/bin/git"), \
                patch.object(updater.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 180)), \
                patch.object(updater, "deploy") as deploy:
            with self.assertRaises(subprocess.TimeoutExpired):
                updater.deploy_github(self.config, self.status)
        deploy.assert_not_called()
        saved = json.loads(self.status.read_text())
        self.assertEqual(saved["phase"], "failed")
        self.assertIn("timed out", saved["error"])
        self.assertEqual(saved["installedCommit"], "working")


if __name__ == "__main__":
    unittest.main()
