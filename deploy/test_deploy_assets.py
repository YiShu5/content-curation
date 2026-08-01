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
            "ExecCondition=/usr/local/sbin/noisefilter-start-guard", drop_in
        )
        self.assertIn(
            "/etc/systemd/system/noisefilter.service.d/10-maintenance.conf",
            installer,
        )
        self.assertIn(
            "/usr/local/sbin/noisefilter-start-guard", installer
        )
        self.assertIn("/usr/local/sbin/noisefilter-run", installer)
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
            r"ExecCondition=/usr/local/sbin/noisefilter-start-guard$",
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
                    'ACTIVATION_LOCK="/run/noisefilter/activation.lock"':
                        f'ACTIVATION_LOCK="{runtime / "activation.lock"}"',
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
            self.assertNotEqual(start_guard_status(), 0)
            with activation_lock.open("a+") as held:
                fcntl.flock(held.fileno(), fcntl.LOCK_EX)
                self.assertEqual(start_guard_status(), 0)
                fcntl.flock(held.fileno(), fcntl.LOCK_UN)
            self.assertNotEqual(start_guard_status(), 0)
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
        self.assertIn("sudo systemctl restart noisefilter", readme)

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
                "sudo install -m 0644 -o root -g root /dev/null "
                "/run/noisefilter/activation.lock"
            )
            activation_lock = block.rindex(
                "exec 8</run/noisefilter/activation.lock"
            )
            remove_maintenance = block.rindex(
                "sudo rm -f /var/lib/noisefilter/maintenance"
            )
            start_web = max(
                block.rfind("sudo systemctl start noisefilter"),
                block.rfind("sudo systemctl restart noisefilter"),
            )
            health_check = block.rindex("grep -q '<title>\u964d\u566a'")
            start_cron = block.rindex("sudo systemctl start cron")
            active_private_services = block.rindex(
                "sudo systemctl is-active cron noisefilter"
            )
            start_nginx = block.rindex("if ! sudo systemctl start nginx")
            active_services = block.rindex(
                "sudo systemctl is-active cron nginx noisefilter"
            )
            unlock = block.rindex("flock -u 9")
            disarm_failure_trap = block.rindex("trap - EXIT HUP INT TERM")
            self.assertLess(final_lock, activation_bypass)
            self.assertLess(activation_bypass, activation_lock)
            self.assertLess(activation_bypass, start_web)
            self.assertLess(start_web, health_check)
            self.assertLess(health_check, start_cron)
            self.assertLess(start_cron, active_private_services)
            self.assertLess(active_private_services, remove_maintenance)
            self.assertLess(remove_maintenance, disarm_failure_trap)
            self.assertLess(disarm_failure_trap, start_nginx)
            self.assertLess(start_nginx, active_services)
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
            unlock_activation = failure.index("flock -u 8")
            remove_activation = failure.index(
                "sudo rm -f /run/noisefilter/activation.lock"
            )
            unlock_writer = failure.index("flock -u 9")
            self.assertLess(stop_nginx, unlock_activation)
            self.assertLess(stop_cron, unlock_activation)
            self.assertLess(stop_web, unlock_activation)
            self.assertLess(unlock_activation, remove_activation)
            self.assertLess(remove_activation, unlock_writer)
            self.assertIn("flock -u 8", failure)
            self.assertIn("sudo rm -f /run/noisefilter/activation.lock", failure)
            self.assertIn("sudo systemctl stop cron", failure)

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
        self.assertEqual(len(health_lines), 3)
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
