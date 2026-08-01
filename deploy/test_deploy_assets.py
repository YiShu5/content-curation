import fcntl
import os
import re
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"


def section(text, heading, next_heading=None):
    start = text.index(heading)
    end = text.index(next_heading, start) if next_heading else len(text)
    return text[start:end]


def executable_copy(source, destination, replacements):
    text = source.read_text(encoding="utf-8")
    for old, new in replacements.items():
        if old not in text:
            raise AssertionError(f"missing replacement anchor: {old}")
        text = text.replace(old, new)
    destination.write_text(text, encoding="utf-8")
    destination.chmod(0o755)


def flock_test_environment(root):
    bin_dir = root / "bin"
    bin_dir.mkdir()
    helper = bin_dir / "flock"
    helper.write_text(
        "#!/usr/bin/env python3\n"
        "import fcntl, os, sys\n"
        "operation = fcntl.LOCK_UN if '-u' in sys.argv else fcntl.LOCK_EX\n"
        "operation |= fcntl.LOCK_NB if '-n' in sys.argv else 0\n"
        "try:\n"
        "    ready = os.environ.get('FLOCK_TEST_READY_FILE')\n"
        "    if ready and '-u' not in sys.argv:\n"
        "        open(ready, 'w').close()\n"
        "    fcntl.flock(int(sys.argv[-1]), operation)\n"
        "except BlockingIOError:\n"
        "    raise SystemExit(1)\n",
        encoding="utf-8",
    )
    helper.chmod(0o755)
    environment = os.environ.copy()
    environment["PATH"] = f"{bin_dir}:{environment.get('PATH', '')}"
    return environment


def wait_for_path(path, process, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return True
        if process.poll() is not None:
            return False
        time.sleep(0.01)
    return path.exists()


def terminate_process_group(process):
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        process.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()


class DeploymentAssetTests(unittest.TestCase):
    def test_gunicorn_is_a_bounded_blog_dependency(self):
        requirements = (ROOT / "blog" / "requirements.txt").read_text(encoding="utf-8")
        self.assertIn("gunicorn>=22.0,<24.0", requirements.splitlines())

    def test_systemd_runs_private_gunicorn_as_ubuntu(self):
        unit = (DEPLOY / "noisefilter.service").read_text(encoding="utf-8")
        self.assertIn("User=ubuntu", unit)
        self.assertIn("EnvironmentFile=/etc/noisefilter.env", unit)
        self.assertIn("--bind 127.0.0.1:5055", unit)
        self.assertNotIn("--bind 0.0.0.0", unit)

    def test_activation_guard_is_root_authenticated(self):
        drop_in = (DEPLOY / "noisefilter-maintenance.conf").read_text(
            encoding="utf-8"
        )
        guard = (DEPLOY / "noisefilter-start-guard.sh").read_text(
            encoding="utf-8"
        )
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        routine = section(readme, "## Routine code update", "## Checks and logs")
        rollback = section(readme, "## Rollback")

        self.assertIn(
            "ExecCondition=+/usr/local/sbin/noisefilter-start-guard",
            drop_in,
        )
        self.assertIn("ROOT_UID=0", guard)
        self.assertIn("ROOT_GID=0", guard)
        self.assertIn('mode "$ACTIVATION_LOCK" 600', guard)
        self.assertIn('links "$ACTIVATION_LOCK"', guard)
        for block in (routine, rollback):
            self.assertIn(
                "sudo install -m 0600 -o root -g root /dev/null "
                "/run/noisefilter/activation.lock",
                block,
            )
            self.assertRegex(
                block,
                r"sudo flock -x /run/noisefilter/activation\.lock "
                r"systemctl (?:start|restart) noisefilter",
            )
            self.assertNotIn("exec 8</run/noisefilter/activation.lock", block)

    def test_stable_control_plane_survives_code_rollback(self):
        unit = (DEPLOY / "noisefilter.service").read_text(encoding="utf-8")
        drop_in = (DEPLOY / "noisefilter-maintenance.conf").read_text(
            encoding="utf-8"
        )
        installer = (DEPLOY / "install-control-plane.sh").read_text(
            encoding="utf-8"
        )
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        run_sh = (ROOT / "run.sh").read_text(encoding="utf-8")
        operations = (ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")

        self.assertNotIn("StateDirectory=", unit)
        self.assertNotIn("ConditionPathExists", unit)
        self.assertIn(
            "ExecCondition=+/usr/local/sbin/noisefilter-start-guard", drop_in
        )
        self.assertIn(
            "/etc/systemd/system/noisefilter.service.d/10-maintenance.conf",
            installer,
        )
        self.assertIn(
            "/usr/local/sbin/noisefilter-start-guard", installer
        )
        self.assertIn("/usr/local/sbin/noisefilter-run", installer)
        self.assertIn("/usr/local/sbin/noisefilter-deploy-lock", installer)
        self.assertIn(
            "install -d -o root -g ubuntu -m 0750 /var/lib/noisefilter",
            installer,
        )
        self.assertIn("[ ! -L /var/lib/noisefilter/write.lock ]", installer)
        self.assertNotIn(
            "install -d -o ubuntu -g ubuntu -m 0750 /var/lib/noisefilter",
            readme,
        )
        self.assertNotIn("/var/lock/noisefilter", readme)
        routine = section(readme, "## Routine code update", "## Checks and logs")
        rollback = section(readme, "## Rollback")
        stable_install = routine.index("install-control-plane.sh")
        maintenance = routine.index("/var/lib/noisefilter/maintenance")
        self.assertLess(stable_install, maintenance)
        self.assertNotIn("$ROLLBACK_DIR/install-control-plane.sh", rollback)
        self.assertIn("/usr/local/sbin/noisefilter-run daily-brief", operations)
        self.assertNotRegex(
            operations,
            r"(?m)^[^#\n]*\./run\.sh (?:daily-brief|hot-watch|materials)",
        )
        self.assertIn('DEPLOY_STATE_DIR="/var/lib/noisefilter"', run_sh)
        self.assertIn('if [ "$SCRIPT_DIR" = "/srv/noisefilter" ]; then', run_sh)
        self.assertIn("production writer lock is unavailable", run_sh)
        self.assertIn("exit 75", run_sh)

    def test_deploy_mutex_is_persistent_token_owned_and_process_safe(self):
        """The release mutex survives its acquirer and only its token can release."""
        source = (DEPLOY / "noisefilter-deploy-lock.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn("ROOT_UID=0", source)
        self.assertIn("ROOT_GID=0", source)
        self.assertIn('${EUID}', source)
        self.assertNotIn("export token", source)

        if os.geteuid() != 0:
            rejected = subprocess.run(
                [DEPLOY / "noisefilter-deploy-lock.sh", "acquire"],
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(rejected.returncode, 75, rejected.stderr)
            self.assertIn("must run as root", rejected.stderr)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "state"
            state.mkdir()
            state.chmod(0o750)
            helper = root / "noisefilter-deploy-lock"
            executable_copy(
                DEPLOY / "noisefilter-deploy-lock.sh",
                helper,
                {
                    'STATE_DIR="/var/lib/noisefilter"': f'STATE_DIR="{state}"',
                    "ROOT_UID=0": f"ROOT_UID={os.geteuid()}",
                    "ROOT_GID=0": f"ROOT_GID={os.getegid()}",
                },
            )

            state.chmod(0o770)
            unsafe_state = subprocess.run(
                [helper, "acquire"], text=True, capture_output=True, check=False
            )
            self.assertEqual(unsafe_state.returncode, 75, unsafe_state.stderr)
            self.assertFalse((state / "deploy.lock").exists())
            state.chmod(0o750)

            # These are separate short-lived sessions. mkdir must allow exactly
            # one winner even though no process remains alive to hold an FD.
            contenders = [
                subprocess.Popen(
                    [helper, "acquire"],
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                for _ in range(64)
            ]
            results = [process.communicate(timeout=10) for process in contenders]
            winners = [
                (process, stdout.strip())
                for process, (stdout, _stderr) in zip(contenders, results)
                if process.returncode == 0
            ]
            self.assertEqual(len(winners), 1, [p.returncode for p in contenders])
            token = winners[0][1]
            self.assertRegex(token, r"^[0-9a-f]{64}$")
            self.assertTrue(all(
                process.returncode == 75
                for process in contenders
                if process is not winners[0][0]
            ))

            owner = state / "deploy.lock" / "owner"
            self.assertEqual(owner.read_text(encoding="utf-8").strip(), token)
            self.assertEqual(owner.stat().st_uid, os.geteuid())
            self.assertEqual(owner.stat().st_gid, os.getegid())
            self.assertEqual(owner.stat().st_mode & 0o777, 0o600)
            self.assertEqual(owner.stat().st_nlink, 1)
            self.assertEqual(owner.parent.stat().st_uid, os.geteuid())
            self.assertEqual(owner.parent.stat().st_gid, os.getegid())
            self.assertEqual(owner.parent.stat().st_mode & 0o777, 0o700)

            # The winning acquire process has exited, but the persistent lock
            # must still reject a new SSH/session.
            still_locked = subprocess.run(
                [helper, "acquire"], text=True, capture_output=True, check=False
            )
            self.assertEqual(still_locked.returncode, 75, still_locked.stderr)

            owner_before = (
                owner.stat().st_ino,
                owner.stat().st_mtime_ns,
                owner.read_bytes(),
            )
            wrong = "0" * 64 if token != "0" * 64 else "1" * 64
            unterminated_extra = subprocess.run(
                [helper, "assert"], input=token + "\nextra", text=True,
                capture_output=True, check=False,
            )
            self.assertEqual(
                unterminated_extra.returncode, 75, unterminated_extra.stderr
            )
            invalid_tokens = (wrong, "", "g" * 64, "1" * 65, wrong + "\nextra")
            for action, candidate in (
                (action, candidate)
                for action in ("assert", "release")
                for candidate in invalid_tokens
            ):
                rejected = subprocess.run(
                    [helper, action], input=candidate + "\n", text=True,
                    capture_output=True, check=False,
                )
                self.assertEqual(rejected.returncode, 75, (action, rejected.stderr))
                self.assertTrue(owner.exists())
                self.assertEqual(
                    (
                        owner.stat().st_ino,
                        owner.stat().st_mtime_ns,
                        owner.read_bytes(),
                    ),
                    owner_before,
                )

            for path, unsafe_mode, safe_mode in (
                (state, 0o770, 0o750),
                (owner.parent, 0o750, 0o700),
                (owner, 0o640, 0o600),
            ):
                path.chmod(unsafe_mode)
                rejected = subprocess.run(
                    [helper, "assert"], input=token + "\n", text=True,
                    capture_output=True, check=False,
                )
                self.assertEqual(rejected.returncode, 75, rejected.stderr)
                path.chmod(safe_mode)
                self.assertEqual(owner.read_bytes(), owner_before[2])

            asserted = subprocess.run(
                [helper, "assert"], input=token + "\n", text=True,
                capture_output=True, check=False,
            )
            self.assertEqual(asserted.returncode, 0, asserted.stderr)
            released = subprocess.run(
                [helper, "release"], input=token + "\n", text=True,
                capture_output=True, check=False,
            )
            self.assertEqual(released.returncode, 0, released.stderr)
            self.assertFalse(owner.parent.exists())

            # A caller killed after acquire must not release a persistent lock.
            token_file = root / "killed-caller-token"
            caller = subprocess.Popen(
                [
                    "bash",
                    "-c",
                    'set +x; token="$("$1" acquire)"; '
                    'printf "%s\\n" "$token" > "$2"; sleep 60',
                    "deploy-mutex-test",
                    str(helper),
                    str(token_file),
                ],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
            self.assertTrue(wait_for_path(token_file, caller))
            killed_token = token_file.read_text(encoding="utf-8").strip()
            self.assertRegex(killed_token, r"^[0-9a-f]{64}$")
            process_details = subprocess.run(
                ["ps", "eww", "-p", str(caller.pid)],
                text=True,
                capture_output=True,
                check=False,
            ).stdout
            self.assertNotIn(killed_token, process_details)
            terminate_process_group(caller)
            retained = subprocess.run(
                [helper, "acquire"], text=True, capture_output=True, check=False
            )
            self.assertEqual(retained.returncode, 75, retained.stderr)
            killed_release = subprocess.run(
                [helper, "release"], input=killed_token + "\n", text=True,
                capture_output=True, check=False,
            )
            self.assertEqual(killed_release.returncode, 0, killed_release.stderr)

            reacquired = subprocess.run(
                [helper, "acquire"], text=True, capture_output=True, check=False
            )
            self.assertEqual(reacquired.returncode, 0, reacquired.stderr)
            second_token = reacquired.stdout.strip()
            self.assertRegex(second_token, r"^[0-9a-f]{64}$")
            self.assertNotIn(second_token, {token, killed_token})
            final_release = subprocess.run(
                [helper, "release"], input=second_token + "\n", text=True,
                capture_output=True, check=False,
            )
            self.assertEqual(final_release.returncode, 0, final_release.stderr)

    def test_stable_drop_in_neutralizes_legacy_unit_state_guards(self):
        drop_in = (DEPLOY / "noisefilter-maintenance.conf").read_text(
            encoding="utf-8"
        )

        self.assertRegex(
            drop_in,
            r"(?m)^\[Unit\]\nConditionPathExists=[ \t]*$",
        )
        self.assertRegex(
            drop_in,
            r"(?m)^\[Service\]\nStateDirectory=[ \t]*\n"
            r"ExecCondition=\+/usr/local/sbin/noisefilter-start-guard$",
        )

    def test_stable_start_guard_requires_lock_and_rejects_rebooted_maintenance(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "state"
            runtime = root / "run"
            script = root / "start-guard"
            executable_copy(
                DEPLOY / "noisefilter-start-guard.sh",
                script,
                {
                    'STATE_DIR="/var/lib/noisefilter"': f'STATE_DIR="{state}"',
                    'RUNTIME_DIR="/run/noisefilter"': f'RUNTIME_DIR="{runtime}"',
                    "ROOT_UID=0": f"ROOT_UID={os.geteuid()}",
                    "ROOT_GID=0": f"ROOT_GID={os.getegid()}",
                },
            )
            environment = flock_test_environment(root)

            def start_guard_status():
                return subprocess.run(
                    [script], check=False, env=environment,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                ).returncode

            self.assertNotEqual(start_guard_status(), 0)
            state.mkdir()
            (state / "write.lock").touch()
            self.assertEqual(start_guard_status(), 0)
            (state / "maintenance").touch()
            self.assertNotEqual(start_guard_status(), 0)
            runtime.mkdir()
            activation_lock = runtime / "activation.lock"
            activation_lock.touch()
            activation_lock.chmod(0o600)
            self.assertNotEqual(start_guard_status(), 0)
            with activation_lock.open("a+") as held:
                fcntl.flock(held.fileno(), fcntl.LOCK_EX)
                self.assertEqual(start_guard_status(), 0)
                fcntl.flock(held.fileno(), fcntl.LOCK_UN)
            self.assertNotEqual(start_guard_status(), 0)

            activation_lock.chmod(0o644)
            with activation_lock.open("a+") as held:
                fcntl.flock(held.fileno(), fcntl.LOCK_EX)
                self.assertNotEqual(start_guard_status(), 0)
            activation_lock.chmod(0o600)

            hardlink = runtime / "activation.hardlink"
            os.link(activation_lock, hardlink)
            with activation_lock.open("a+") as held:
                fcntl.flock(held.fileno(), fcntl.LOCK_EX)
                self.assertNotEqual(start_guard_status(), 0)
            hardlink.unlink()

            activation_lock.unlink()
            target = runtime / "activation.target"
            target.touch(mode=0o600)
            activation_lock.symlink_to(target)
            with target.open("a+") as held:
                fcntl.flock(held.fileno(), fcntl.LOCK_EX)
                self.assertNotEqual(start_guard_status(), 0)
            activation_lock.unlink()
            target.rename(activation_lock)

            runtime.chmod(0o777)
            with activation_lock.open("a+") as held:
                fcntl.flock(held.fileno(), fcntl.LOCK_EX)
                self.assertNotEqual(start_guard_status(), 0)
            runtime.chmod(0o755)
            activation_lock.unlink()
            runtime.rmdir()
            self.assertNotEqual(start_guard_status(), 0)

    def test_stable_cron_wrapper_rechecks_maintenance_after_waiting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "state"
            app_root = root / "app"
            output = root / "ran"
            state.mkdir()
            app_root.mkdir()
            lock_path = state / "write.lock"
            lock_path.touch()
            fake_run = app_root / "run.sh"
            fake_run.write_text(
                f"#!/bin/sh\nprintf '%s' \"$*\" > '{output}'\n",
                encoding="utf-8",
            )
            fake_run.chmod(0o755)
            wrapper = root / "noisefilter-run"
            ready = root / "flock-ready"
            executable_copy(
                DEPLOY / "noisefilter-run-guard.sh",
                wrapper,
                {
                    'APP_ROOT="/srv/noisefilter"': f'APP_ROOT="{app_root}"',
                    'STATE_DIR="/var/lib/noisefilter"': f'STATE_DIR="{state}"',
                },
            )
            environment = flock_test_environment(root)

            first = subprocess.run(
                [wrapper, "signals"], check=False, env=environment
            )
            self.assertEqual(first.returncode, 0)
            self.assertEqual(output.read_text(encoding="utf-8"), "signals")
            output.unlink()
            environment["FLOCK_TEST_READY_FILE"] = str(ready)

            waiting = None
            try:
                with lock_path.open("a+") as held:
                    fcntl.flock(held.fileno(), fcntl.LOCK_EX)
                    waiting = subprocess.Popen(
                        [wrapper, "publish-daily"],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        env=environment,
                        start_new_session=True,
                    )
                    self.assertTrue(
                        wait_for_path(ready, waiting),
                        "cron wrapper did not reach the writer lock",
                    )
                    self.assertIsNone(waiting.poll())
                    (state / "maintenance").touch()
                    fcntl.flock(held.fileno(), fcntl.LOCK_UN)
                _, stderr = waiting.communicate(timeout=10)
            finally:
                terminate_process_group(waiting)
            self.assertEqual(waiting.returncode, 75, stderr)
            self.assertFalse(output.exists())

    def test_run_sh_rechecks_maintenance_after_waiting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / "state"
            app_root = root / "app"
            state.mkdir()
            app_root.mkdir()
            lock_path = state / "write.lock"
            lock_path.touch()
            copied_run = app_root / "run.sh"
            ready = root / "flock-ready"
            executable_copy(
                ROOT / "run.sh",
                copied_run,
                {
                    'DEPLOY_STATE_DIR="/var/lib/noisefilter"':
                        f'DEPLOY_STATE_DIR="{state}"',
                    'if [ "$SCRIPT_DIR" = "/srv/noisefilter" ]; then':
                        f'if [ "$SCRIPT_DIR" = "{app_root}" ]; then',
                },
            )
            environment = flock_test_environment(root)
            environment["FLOCK_TEST_READY_FILE"] = str(ready)

            waiting = None
            try:
                with lock_path.open("a+") as held:
                    fcntl.flock(held.fileno(), fcntl.LOCK_EX)
                    waiting = subprocess.Popen(
                        [copied_run, "help"],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        env=environment,
                        start_new_session=True,
                    )
                    self.assertTrue(
                        wait_for_path(ready, waiting),
                        "run.sh did not reach the writer lock",
                    )
                    self.assertIsNone(waiting.poll())
                    (state / "maintenance").touch()
                    fcntl.flock(held.fileno(), fcntl.LOCK_UN)
                stdout, stderr = waiting.communicate(timeout=10)
            finally:
                terminate_process_group(waiting)
            self.assertEqual(waiting.returncode, 75, stderr)
            self.assertNotIn("\u7528\u6cd5", stdout)

    def test_nginx_limits_admin_login_and_proxies_to_gunicorn(self):
        nginx = (DEPLOY / "noisefilter.nginx.conf").read_text(encoding="utf-8")
        self.assertIn("server_name yishucc.top www.yishucc.top;", nginx)
        self.assertIn("proxy_headers_hash_max_size 1024;", nginx)
        self.assertIn("proxy_headers_hash_bucket_size 128;", nginx)
        self.assertIn("limit_req zone=noisefilter_admin_login", nginx)
        self.assertIn("proxy_pass http://127.0.0.1:5055;", nginx)
        self.assertIn("proxy_set_header X-Forwarded-Proto $scheme;", nginx)

    def test_code_sync_excludes_git_pointer_and_runtime_data(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        self.assertIn("--exclude '.git'", readme)
        self.assertIn("--exclude 'archive/'", readme)
        self.assertIn("--exclude 'blog/data/'", readme)
        self.assertIn("grep -q '<title>\u964d\u566a", readme)
        self.assertNotIn("rg -q", readme)
        self.assertIn("curl --noproxy '*' --max-time 45 -fsS http://81.70.235.230/", readme)

    def test_production_timezone_matches_operations_contract(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        self.assertIn("BLOG_TIMEZONE=Asia/Shanghai", readme)
        self.assertNotIn("BLOG_TIMEZONE=America/Los_Angeles", readme)

    def test_secret_generation_does_not_pass_secrets_via_sudo_environment(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("sudo env SECRET_KEY=", readme)
        self.assertIn("/etc/noisefilter.env", readme)
        self.assertNotIn("path.write_text(", readme)
        open_at = readme.index("os.open(")
        write_at = readme.index("os.fdopen(")
        replace_at = readme.index("os.replace(")
        self.assertLess(open_at, write_at)
        self.assertLess(write_at, replace_at)
        self.assertIn("0o600", readme[open_at:write_at])

    def test_search_has_a_dedicated_rate_limit(self):
        nginx = (DEPLOY / "noisefilter.nginx.conf").read_text(encoding="utf-8")
        self.assertIn("zone=noisefilter_search", nginx)
        self.assertIn("location = /search", nginx)
        self.assertIn("limit_req zone=noisefilter_search", nginx)

    def test_versioned_nginx_keeps_tls_and_uses_an_http_bootstrap(self):
        nginx = (DEPLOY / "noisefilter.nginx.conf").read_text(encoding="utf-8")
        bootstrap = (DEPLOY / "noisefilter.bootstrap.nginx.conf").read_text(encoding="utf-8")
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        self.assertIn("listen 443 ssl", nginx)
        self.assertIn("/etc/letsencrypt/live/yishucc.top/fullchain.pem", nginx)
        self.assertIn("/.well-known/acme-challenge/", bootstrap)
        self.assertIn("noisefilter.bootstrap.nginx.conf", readme)
        self.assertIn("certbot certonly --webroot", readme)
        self.assertNotIn("certbot --nginx", readme)
        routine = section(readme, "## Routine code update", "## Checks and logs")
        self.assertIn("noisefilter-certbot-deploy-hook.sh", routine)

    def test_static_cache_is_short_enough_for_rollback(self):
        nginx = (DEPLOY / "noisefilter.nginx.conf").read_text(encoding="utf-8")
        self.assertNotIn("expires 1h", nginx)
        self.assertNotIn("max-age=3600", nginx)

    def test_routine_update_creates_paired_code_and_issue_backups(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        self.assertIn("code.tar.gz", readme)
        self.assertIn("daily_issues.tar.gz", readme)
        self.assertIn("/var/backups/noisefilter", readme)
        self.assertIn("PREVIOUS_RELEASE", readme)

    def test_rollback_restores_code_and_daily_issues_as_a_pair(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        self.assertIn("post-rollback-safety", readme)
        self.assertIn("daily_issues.tar.gz", readme)
        self.assertIn("Never perform a code-only rollback", readme)
        self.assertIn(
            "sudo flock -x /run/noisefilter/activation.lock "
            "systemctl restart noisefilter",
            readme,
        )

    def test_code_sync_and_restore_preserve_all_runtime_directories(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        self.assertGreaterEqual(readme.count("--exclude 'logs/'"), 2)
        self.assertGreaterEqual(readme.count("--exclude 'backups/'"), 2)
        self.assertGreaterEqual(readme.count("--exclude='./logs'"), 2)
        self.assertGreaterEqual(readme.count("--exclude='./backups'"), 2)

    def test_updates_and_rollbacks_apply_versioned_runtime_configs(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        routine = section(readme, "## Routine code update", "## Checks and logs")
        rollback = section(readme, "## Rollback")
        self.assertIn("apply-runtime-config.sh", routine)
        self.assertIn("apply-runtime-config.sh", rollback)
        self.assertIn('$BACKUP_DIR/noisefilter.nginx.conf', routine)
        self.assertIn('$BACKUP_DIR/noisefilter.service', routine)
        self.assertIn('$ROLLBACK_DIR/noisefilter.nginx.conf', rollback)
        self.assertIn("RUNTIME_STAGE", rollback)

        script = (DEPLOY / "apply-runtime-config.sh").read_text(encoding="utf-8")
        self.assertIn("nginx -t", script)
        self.assertIn("systemctl reload nginx", script)
        self.assertIn("restore_previous", script)
        self.assertIn("trap rollback_on_error ERR", script)
        self.assertIn("rm -f /etc/nginx/sites-enabled/noisefilter", script)

    def test_all_writers_are_quiesced_before_backup_or_restore(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        routine = section(readme, "## Routine code update", "## Checks and logs")
        rollback = section(readme, "## Rollback")
        for block in (routine, rollback):
            maintenance = block.index(
                "sudo install -m 0640 -o root -g ubuntu /dev/null "
                "/var/lib/noisefilter/maintenance"
            )
            existence_check = block.index(
                "sudo test -e /var/lib/noisefilter/write.lock ||"
            )
            create_lock = block.index(
                "sudo install -m 0660 -o ubuntu -g ubuntu /dev/null "
                "/var/lib/noisefilter/write.lock"
            )
            self.assertLess(existence_check, create_lock)
            self.assertIn("pgrep -u ubuntu -f '[r]un\\.sh( |$)'", block)
            self.assertIn("pgrep -u ubuntu -f '[i]ngest_worker\\.py( |$)'", block)
            stop_nginx = block.index("sudo systemctl stop nginx")
            open_lock = block.index(
                "exec 9>>/var/lib/noisefilter/write.lock"
            )
            acquire_lock = block.index("flock -x 9")
            process_check = block.index("if pgrep")
            first_backup = block.index("-czf")
            drained_window = block[process_check:first_backup]
            self.assertIn("sudo systemctl stop cron", drained_window)
            self.assertIn("sudo systemctl stop noisefilter", drained_window)
            stop_cron = process_check + drained_window.index(
                "sudo systemctl stop cron"
            )
            stop_web = process_check + drained_window.index(
                "sudo systemctl stop noisefilter"
            )
            # Public routing must close before the maintenance marker is
            # created.  A rolled-back legacy app does not understand the
            # marker, so SIGKILL between those two commands must fail offline.
            self.assertLess(stop_nginx, maintenance)
            self.assertLess(maintenance, open_lock)
            self.assertLess(open_lock, acquire_lock)
            self.assertLess(acquire_lock, process_check)
            self.assertLess(process_check, stop_cron)
            self.assertLess(process_check, stop_web)
            self.assertLess(stop_web, first_backup)
            self.assertLess(stop_cron, first_backup)
            self.assertLess(process_check, first_backup)
            self.assertIn("sudo systemctl start cron", block)
            self.assertGreaterEqual(block.count("sudo systemctl stop noisefilter"), 2)
            self.assertIn("flock -u 9", block)
            self.assertIn("exec 9>&-", block)
            self.assertLess(block.index("flock -u 9"), block.index("sudo systemctl start cron"))
            self.assertLess(
                block.index("health check failed"),
                block.index("sudo rm -f /var/lib/noisefilter/maintenance"),
            )

    def test_activation_commits_before_reopening_public_routing(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        routine = section(readme, "## Routine code update", "## Checks and logs")
        rollback = section(readme, "## Rollback")

        for block in (routine, rollback):
            final_lock = block.rindex("exec 9>>/var/lib/noisefilter/write.lock")
            activation_bypass = block.rindex(
                "sudo install -m 0600 -o root -g root /dev/null "
                "/run/noisefilter/activation.lock"
            )
            activation_lock = block.rindex(
                "sudo flock -x /run/noisefilter/activation.lock systemctl"
            )
            remove_maintenance = block.rindex(
                "sudo rm -f /var/lib/noisefilter/maintenance"
            )
            start_web = max(
                block.rfind("systemctl start noisefilter"),
                block.rfind("systemctl restart noisefilter"),
            )
            start_cron = block.rindex("sudo systemctl start cron")
            private_health_check = block.index(
                "grep -q '<title>\u964d\u566a'", start_web, start_cron
            )
            active_private_services = block.rindex(
                "sudo systemctl is-active cron noisefilter"
            )
            start_nginx = block.rindex("if ! sudo systemctl start nginx")
            active_services = block.rindex(
                "sudo systemctl is-active cron nginx noisefilter"
            )
            public_health_check = block.rindex("grep -q '<title>\u964d\u566a'")
            unlock = block.rindex("flock -u 9")
            disarm_failure_trap = block.rindex("trap - EXIT HUP INT TERM")
            self.assertLess(final_lock, activation_bypass)
            self.assertLess(activation_bypass, activation_lock)
            self.assertLess(activation_bypass, start_web)
            self.assertLess(start_web, private_health_check)
            self.assertLess(private_health_check, start_cron)
            self.assertLess(start_cron, active_private_services)
            self.assertLess(active_private_services, remove_maintenance)
            self.assertLess(remove_maintenance, disarm_failure_trap)
            self.assertLess(disarm_failure_trap, start_nginx)
            self.assertLess(start_nginx, active_services)
            self.assertLess(active_services, public_health_check)
            self.assertLess(public_health_check, unlock)
            self.assertLess(active_services, unlock)
            self.assertIn("trap", block[final_lock:unlock])

    def test_activation_failure_stops_services_before_releasing_locks(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        routine = section(readme, "## Routine code update", "## Checks and logs")
        rollback = section(readme, "## Rollback")

        for block in (routine, rollback):
            failure = section(block, "activation_failed()", "exec 9>>")
            self.assertIn(
                "sudo install -m 0640 -o root -g ubuntu /dev/null "
                "/var/lib/noisefilter/maintenance",
                failure,
            )
            self.assertLess(
                failure.index("sudo install -m 0640"),
                failure.index("sudo systemctl stop noisefilter"),
            )
            stop_nginx = failure.index("sudo systemctl stop nginx")
            stop_cron = failure.index("sudo systemctl stop cron")
            stop_web = failure.index("sudo systemctl stop noisefilter")
            remove_activation = failure.index(
                "sudo rm -f /run/noisefilter/activation.lock"
            )
            unlock_writer = failure.index("flock -u 9")
            self.assertLess(stop_nginx, remove_activation)
            self.assertLess(stop_cron, remove_activation)
            self.assertLess(stop_web, remove_activation)
            self.assertLess(remove_activation, unlock_writer)
            self.assertNotIn("flock -u 8", failure)
            self.assertIn("sudo rm -f /run/noisefilter/activation.lock", failure)
            self.assertIn("sudo systemctl stop cron", failure)

    def test_deploy_mutex_spans_every_release_phase_and_public_tls_health(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        first_install = section(readme, "## First install", "## DNS and TLS")
        routine = section(readme, "## Routine code update", "## Checks and logs")
        rollback = section(readme, "## Rollback")

        acquire = routine.index("DEPLOY_TOKEN=")
        control_stage = routine.index("CONTROL_STAGE=")
        stop_nginx = routine.index("sudo systemctl stop nginx")
        backup = routine.index("BACKUP_DIR=")
        code_sync = routine.rindex("rsync -az --delete")
        pip_install = routine.rindex("pip install -r")
        runtime_config = routine.rindex("noisefilter-apply-runtime-config /srv/noisefilter")
        activation_lock = routine.rindex("exec 9>>/var/lib/noisefilter/write.lock")
        public_tls = routine.rindex("--resolve yishucc.top:443:127.0.0.1")
        cleanup = routine.rindex("noisefilter-release-public.html")
        release = routine.rindex("release_deploy_lock")

        self.assertLess(acquire, control_stage)
        self.assertLess(control_stage, stop_nginx)
        self.assertLess(stop_nginx, backup)
        self.assertLess(backup, code_sync)
        self.assertLess(code_sync, pip_install)
        self.assertLess(pip_install, runtime_config)
        self.assertLess(runtime_config, activation_lock)
        self.assertLess(activation_lock, public_tls)
        self.assertLess(public_tls, cleanup)
        self.assertLess(cleanup, release)
        self.assertGreaterEqual(routine.count("assert_deploy_lock"), 5)
        self.assertIn("noisefilter-deploy-lock.sh", routine[:control_stage])
        self.assertNotIn("assert_deploy_lock", first_install)
        code_sync_block = routine.rfind("```bash", 0, code_sync)
        self.assertIn("assert_deploy_lock", routine[code_sync_block:code_sync])
        self.assertNotIn("export DEPLOY_TOKEN", routine)
        self.assertNotIn(
            'noisefilter-deploy-lock assert "$DEPLOY_TOKEN"', routine
        )
        self.assertIn("printf '%s\\n' \"$DEPLOY_TOKEN\"", routine)

        rollback_acquire = rollback.index("DEPLOY_TOKEN=")
        rollback_stop = rollback.index("sudo systemctl stop nginx")
        rollback_backup = rollback.index('sudo install -d -m 0700 "$SAFETY_DIR"')
        rollback_restore = rollback.index('"$CODE_STAGE/" /srv/noisefilter/')
        rollback_pip = rollback.index("pip install -r")
        rollback_runtime = rollback.index(
            'noisefilter-apply-runtime-config "$RUNTIME_STAGE"'
        )
        rollback_public_tls = rollback.rindex(
            "--resolve yishucc.top:443:127.0.0.1"
        )
        rollback_cleanup = rollback.rindex(
            'sudo rm -rf "$CODE_STAGE" "$ISSUES_STAGE" "$RUNTIME_STAGE"'
        )
        rollback_release = rollback.rindex("release_deploy_lock")

        self.assertLess(rollback_acquire, rollback_stop)
        self.assertLess(rollback_stop, rollback_backup)
        self.assertLess(rollback_backup, rollback_restore)
        self.assertLess(rollback_restore, rollback_pip)
        self.assertLess(rollback_pip, rollback_runtime)
        self.assertLess(rollback_runtime, rollback_public_tls)
        self.assertLess(rollback_public_tls, rollback_cleanup)
        self.assertLess(rollback_cleanup, rollback_release)
        self.assertGreaterEqual(rollback.count("assert_deploy_lock"), 3)
        self.assertNotIn("export DEPLOY_TOKEN", rollback)
        self.assertNotIn(
            'noisefilter-deploy-lock release "$DEPLOY_TOKEN"', rollback
        )
        self.assertNotIn("Nginx is unavailable", routine)
        self.assertNotIn("Nginx is unavailable", rollback)

    def test_deploy_mutex_recovery_is_fail_closed_and_auditable(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        recovery = section(
            readme, "### Deployment mutex audit and recovery", "## Rollback"
        )

        self.assertIn("SIGKILL", recovery)
        self.assertIn("ownerless", recovery)
        self.assertIn("root:root", recovery)
        self.assertIn("0600", recovery)
        self.assertIn("plaintext recovery token", recovery)
        self.assertIn("sudo systemctl stop nginx", recovery)
        self.assertIn("/var/lib/noisefilter/maintenance", recovery)
        self.assertIn("sudo systemctl stop cron noisefilter", recovery)
        self.assertIn('SSH_KEY="$HOME/.ssh/codex_yishucc_ed25519"', recovery)
        self.assertIn("SSH=(ssh -i", recovery)
        self.assertIn('DEPLOY_HOST="ubuntu@81.70.235.230"', recovery)
        for process_name in (
            "rsync",
            "pip",
            "install-control-plane",
            "noisefilter-apply-runtime-config",
            "rollback",
        ):
            self.assertIn(process_name, recovery)
        self.assertIn("noisefilter-deploy-lock assert", recovery)
        self.assertIn("noisefilter-deploy-lock release", recovery)
        self.assertIn("unlink", recovery)
        self.assertIn("rmdir", recovery)
        self.assertNotIn("rm -rf /var/lib/noisefilter/deploy.lock", recovery)
        self.assertNotRegex(recovery, r"(?i)(?:pid|age|ttl).{0,40}(?:stale|delete|remove)")
        self.assertIn("64-character hexadecimal owner format", recovery)

    def test_local_health_checks_are_bounded_and_retry_cold_starts(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        health_lines = [
            line
            for line in readme.splitlines()
            if "curl " in line and "http://127.0.0.1:5055/" in line
        ]
        self.assertEqual(len(health_lines), 3)
        for line in health_lines:
            self.assertIn("--retry 4", line)
            self.assertIn("--retry-connrefused", line)
            self.assertIn("--connect-timeout 2", line)
            self.assertIn("--max-time 8", line)

    def test_required_release_commands_are_provisioned_and_preflighted(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        install_line = next(
            line for line in readme.splitlines() if "apt-get install -y" in line
        )
        self.assertIn("curl", install_line)
        self.assertIn("procps", install_line)
        routine = section(readme, "## Routine code update", "## Checks and logs")
        rollback = section(readme, "## Rollback")
        for block in (routine, rollback):
            preflight = block.index("for required_command in")
            maintenance = block.index("/var/lib/noisefilter/maintenance")
            self.assertLess(preflight, maintenance)
            for command in ("curl", "flock", "grep", "pgrep", "rsync", "tar"):
                self.assertIn(command, block[preflight:maintenance])

    def test_every_health_check_matches_the_real_chinese_title(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        health_lines = [line for line in readme.splitlines() if "grep -q '<title>" in line]
        self.assertEqual(len(health_lines), 5)
        for line in health_lines:
            match = re.search(r"grep -q '([^']+)'", line)
            self.assertIsNotNone(match)
            result = subprocess.run(
                ["grep", "-q", match.group(1)],
                input="<title>降噪｜每日判断</title>\n",
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, line)

    def test_run_sh_uses_the_shared_writer_lock_when_deployed(self):
        run_sh = (ROOT / "run.sh").read_text(encoding="utf-8")
        self.assertIn('DEPLOY_STATE_DIR="/var/lib/noisefilter"', run_sh)
        self.assertIn('DEPLOY_WRITE_LOCK="$DEPLOY_STATE_DIR/write.lock"', run_sh)
        self.assertIn("NOISEFILTER_LOCK_HELD", run_sh)
        self.assertIn("flock -x", run_sh)


if __name__ == "__main__":
    unittest.main()
