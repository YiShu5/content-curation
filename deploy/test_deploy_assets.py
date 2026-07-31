import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"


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
        self.assertIn("rg -q '<title>\u964d\u566a", readme)
        self.assertIn("curl --noproxy '*' --max-time 45 -fsS http://81.70.235.230/", readme)

    def test_production_timezone_matches_operations_contract(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        self.assertIn("BLOG_TIMEZONE=Asia/Shanghai", readme)
        self.assertNotIn("BLOG_TIMEZONE=America/Los_Angeles", readme)

    def test_secret_generation_does_not_pass_secrets_via_sudo_environment(self):
        readme = (DEPLOY / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("sudo env SECRET_KEY=", readme)
        self.assertIn("/etc/noisefilter.env", readme)
        self.assertIn("chmod(0o600)", readme)

    def test_search_has_a_dedicated_rate_limit(self):
        nginx = (DEPLOY / "noisefilter.nginx.conf").read_text(encoding="utf-8")
        self.assertIn("zone=noisefilter_search", nginx)
        self.assertIn("location = /search", nginx)
        self.assertIn("limit_req zone=noisefilter_search", nginx)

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


if __name__ == "__main__":
    unittest.main()
