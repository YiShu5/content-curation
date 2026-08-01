import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"


def section(text, heading, next_heading=None):
    start = text.index(heading)
    end = text.index(next_heading, start) if next_heading else len(text)
    return text[start:end]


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

    def test_maintenance_state_survives_reboot_and_production_fails_closed(self):
        unit = (DEPLOY / "noisefilter.service").read_text(encoding="utf-8")
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        run_sh = (ROOT / "run.sh").read_text(encoding="utf-8")

        self.assertIn("StateDirectory=noisefilter", unit)
        self.assertIn("StateDirectoryMode=0750", unit)
        self.assertIn(
            "ConditionPathExists=!/var/lib/noisefilter/maintenance", unit
        )
        self.assertIn(
            "install -d -o ubuntu -g ubuntu -m 0750 /var/lib/noisefilter",
            readme,
        )
        self.assertNotIn("/var/lock/noisefilter", readme)
        self.assertIn('DEPLOY_STATE_DIR="/var/lib/noisefilter"', run_sh)
        self.assertIn('if [ "$SCRIPT_DIR" = "/srv/noisefilter" ]; then', run_sh)
        self.assertIn("production writer lock is unavailable", run_sh)
        self.assertIn("exit 75", run_sh)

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
            existence_check = block.index(
                "sudo test -e /var/lib/noisefilter/write.lock ||"
            )
            create_lock = block.index(
                "sudo install -m 0660 -o ubuntu -g ubuntu /dev/null "
                "/var/lib/noisefilter/write.lock"
            )
            self.assertLess(existence_check, create_lock)
            self.assertIn("pgrep -u ubuntu -f '[r]un\\.sh( |$)'", block)
            stop_web = block.index("sudo systemctl stop noisefilter")
            stop_cron = block.index("sudo systemctl stop cron")
            process_check = block.index("pgrep")
            first_backup = block.index("-czf")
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

    def test_activation_is_locked_and_restores_maintenance_on_failure(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        routine = section(readme, "## Routine code update", "## Checks and logs")
        rollback = section(readme, "## Rollback")

        for block in (routine, rollback):
            final_lock = block.rindex("exec 9>>/var/lib/noisefilter/write.lock")
            remove_maintenance = block.rindex(
                "sudo rm -f /var/lib/noisefilter/maintenance"
            )
            start_web = max(
                block.rfind("sudo systemctl start noisefilter"),
                block.rfind("sudo systemctl restart noisefilter"),
            )
            health_check = block.rindex("grep -q '<title>\u964d\u566a'")
            unlock = block.rindex("flock -u 9")
            self.assertLess(final_lock, remove_maintenance)
            self.assertLess(remove_maintenance, start_web)
            self.assertLess(start_web, health_check)
            self.assertLess(health_check, unlock)
            failure = section(block, "activation_failed()", "exec 9>>")
            self.assertIn(
                "sudo install -m 0640 -o ubuntu -g ubuntu /dev/null "
                "/var/lib/noisefilter/maintenance",
                failure,
            )
            self.assertLess(
                failure.index("sudo install -m 0640"),
                failure.index("sudo systemctl stop noisefilter"),
            )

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
