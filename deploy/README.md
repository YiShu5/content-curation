# NoiseFilter production deployment

Production runs on the existing Tencent Cloud Ubuntu server:

- public domain: `https://yishucc.top`
- server: `81.70.235.230`
- app root: `/srv/noisefilter`
- Gunicorn: `127.0.0.1:5055`
- service: `noisefilter.service`
- proxy: Nginx on ports 80 and 443

`archive/`, `blog/data/`, and `/etc/noisefilter.env` contain runtime state or
secrets. Code synchronization must always exclude them. Never commit them.

## First install

Run on the server:

```bash
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y curl nginx procps python3-venv python3-pip rsync util-linux certbot python3-certbot-nginx
sudo install -d -o ubuntu -g ubuntu -m 0755 /srv/noisefilter
install -d -m 0755 /srv/noisefilter/archive /srv/noisefilter/blog/data
sudo install -d -o root -g ubuntu -m 0750 /var/lib/noisefilter
sudo test -e /var/lib/noisefilter/write.lock || \
  sudo install -m 0660 -o ubuntu -g ubuntu /dev/null /var/lib/noisefilter/write.lock
sudo chown ubuntu:ubuntu /var/lib/noisefilter/write.lock
sudo chmod 0660 /var/lib/noisefilter/write.lock
```

Run from the repository on the deployment computer:

```bash
rsync -az --delete \
  --exclude '.git' --exclude '.venv/' --exclude 'blog/.venv/' \
  --exclude 'archive/' --exclude 'blog/data/' --exclude 'config/.env' \
  --exclude 'logs/' --exclude 'backups/' \
  -e 'ssh -i ~/.ssh/codex_yishucc_ed25519 -o IdentitiesOnly=yes' \
  ./ ubuntu@81.70.235.230:/srv/noisefilter/
```

Upload the ignored live data separately. These commands do not delete remote
runtime files:

```bash
rsync -az \
  -e 'ssh -i ~/.ssh/codex_yishucc_ed25519 -o IdentitiesOnly=yes' \
  '/Users/yishu/YiShu Claude/content-curation/archive/' \
  ubuntu@81.70.235.230:/srv/noisefilter/archive/

rsync -az \
  -e 'ssh -i ~/.ssh/codex_yishucc_ed25519 -o IdentitiesOnly=yes' \
  '/Users/yishu/YiShu Claude/content-curation/blog/data/' \
  ubuntu@81.70.235.230:/srv/noisefilter/blog/data/
```

Create the virtual environment on the server:

```bash
sudo /srv/noisefilter/deploy/install-control-plane.sh /srv/noisefilter/deploy
python3 -m venv /srv/noisefilter/blog/.venv
/srv/noisefilter/blog/.venv/bin/python -m pip install --upgrade pip
/srv/noisefilter/blog/.venv/bin/pip install -r /srv/noisefilter/blog/requirements.txt
```

Generate production secrets on the server without printing them:

```bash
sudo python3 - <<'PY'
import os
import secrets
from pathlib import Path

path = Path("/etc/noisefilter.env")
temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
content = (
    f"SECRET_KEY={secrets.token_hex(32)}\n"
    f"BLOG_ADMIN_PASSWORD={secrets.token_urlsafe(18)}\n"
    "BLOG_TIMEZONE=Asia/Shanghai\n"
    "PUBLIC_BASE_URL=https://yishucc.top\n"
    "DAILY_ISSUES_DIR=/srv/noisefilter/blog/data/daily_issues\n"
    "SIGNAL_CACHE_PATH=/srv/noisefilter/blog/data/today_signal.json\n"
    "DAILY_EDITOR_LOG=/srv/noisefilter/blog/data/daily_editor_events.jsonl\n"
    "SESSION_COOKIE_SECURE=true\n"
)
flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
descriptor = os.open(temporary, flags, 0o600)
try:
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        descriptor = -1
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    os.chown(temporary, 0, 0)
    os.replace(temporary, path)
except BaseException:
    if descriptor >= 0:
        os.close(descriptor)
    temporary.unlink(missing_ok=True)
    raise
PY
```

Install and start the service and proxy:

```bash
sudo install -d -o www-data -g www-data -m 0755 /var/www/certbot
sudo install -m 0644 /srv/noisefilter/deploy/noisefilter.service /etc/systemd/system/noisefilter.service
sudo install -m 0644 /srv/noisefilter/deploy/noisefilter.bootstrap.nginx.conf /etc/nginx/sites-available/noisefilter
sudo ln -sfn /etc/nginx/sites-available/noisefilter /etc/nginx/sites-enabled/noisefilter
if [ -L /etc/nginx/sites-enabled/default ]; then sudo unlink /etc/nginx/sites-enabled/default; fi
sudo systemctl daemon-reload
sudo nginx -t
sudo systemctl enable --now noisefilter
sudo systemctl enable --now nginx
```

Before changing DNS, validate the prepared server from the deployment computer.
Use the raw IP for this stage: the existing EdgeOne domain binding can intercept
requests carrying `Host: yishucc.top` even when curl is given `--resolve`.

```bash
curl --noproxy '*' --max-time 45 -fsS http://81.70.235.230/ -o /tmp/noisefilter-vps-home.html
grep -q '<title>降噪' /tmp/noisefilter-vps-home.html
curl --noproxy '*' --max-time 45 -fsS http://81.70.235.230/daily/2026-07-13 -o /tmp/noisefilter-vps-daily.html
curl --noproxy '*' --max-time 45 -fsSI http://81.70.235.230/static/css/style.css
```

## DNS and TLS

After direct-IP checks pass, point the apex `@` A record to `81.70.235.230`.
Point `www` to the same address or make it a CNAME to `yishucc.top`. Then run:

```bash
sudo certbot certonly --webroot -w /var/www/certbot \
  -d yishucc.top -d www.yishucc.top \
  --agree-tos --register-unsafely-without-email --non-interactive
sudo install -d -m 0755 /etc/letsencrypt/renewal-hooks/deploy
sudo install -m 0755 /srv/noisefilter/deploy/noisefilter-certbot-deploy-hook.sh \
  /etc/letsencrypt/renewal-hooks/deploy/noisefilter-reload-nginx
sudo install -m 0755 /srv/noisefilter/deploy/apply-runtime-config.sh \
  /usr/local/sbin/noisefilter-apply-runtime-config
sudo /usr/local/sbin/noisefilter-apply-runtime-config /srv/noisefilter
sudo certbot renew --dry-run
```

## Routine code update

Do not publish, revise an issue, or run a manual `run.sh` command during this
window. First stop public routing, then put the server in maintenance. This
ordering is deliberate: a legacy rollback target may not understand the marker,
so an interrupted release must fail offline rather than leave old write routes
public. Keep Web and cron running while the global writer lock waits for
existing work to finish; the marker rejects new guarded HTTP and cron writes.
After the lock and process checks confirm quiescence, stop Web and cron and
create a paired pre-release backup.
Keep the printed `PREVIOUS_RELEASE` value with the release record:

Before creating the maintenance marker, stage and install the small control
plane from the deployment computer. Its systemd drop-in and cron wrapper live
outside `/srv/noisefilter`, so a code rollback cannot remove the guard. The
drop-in also resets legacy `ConditionPathExists` and `StateDirectory` settings
from a restored service unit before applying the stable `ExecCondition`; do not
remove those empty assignments. The installer, not systemd, owns creation and
permissions for the persistent state directory:

```bash
SSH_KEY="$HOME/.ssh/codex_yishucc_ed25519"
SSH=(ssh -i "$SSH_KEY" -o IdentitiesOnly=yes)
CONTROL_STAGE="$("${SSH[@]}" ubuntu@81.70.235.230 mktemp -d /tmp/noisefilter-control-plane.XXXXXX)"
rsync -az \
  -e "ssh -i $SSH_KEY -o IdentitiesOnly=yes" \
  deploy/install-control-plane.sh \
  deploy/noisefilter-start-guard.sh \
  deploy/noisefilter-run-guard.sh \
  deploy/noisefilter-maintenance.conf \
  "ubuntu@81.70.235.230:$CONTROL_STAGE/"
"${SSH[@]}" ubuntu@81.70.235.230 \
  "sudo '$CONTROL_STAGE/install-control-plane.sh' '$CONTROL_STAGE'"
"${SSH[@]}" ubuntu@81.70.235.230 "rm -rf '$CONTROL_STAGE'"
```

The `ubuntu` crontab must call `/usr/local/sbin/noisefilter-run`, not a release
copy of `./run.sh`; migrate the three content jobs using `docs/OPERATIONS.md`
before continuing. Then run on the server:

```bash
set -eu
for required_command in crontab curl flock grep pgrep rsync tar; do
  if ! command -v "$required_command" >/dev/null 2>&1; then
    printf 'Missing required command: %s\n' "$required_command" >&2
    exit 1
  fi
done
if crontab -l 2>/dev/null \
  | grep -Ev '^[[:space:]]*#' \
  | grep -Eq '(^|[[:space:]])([^[:space:]]*/)?run\.sh[[:space:]]'; then
  printf 'Migrate cron writers to /usr/local/sbin/noisefilter-run first.\n' >&2
  exit 1
fi
sudo test -x /usr/local/sbin/noisefilter-start-guard
sudo test -x /usr/local/sbin/noisefilter-run
sudo install -d -o root -g ubuntu -m 0750 /var/lib/noisefilter
sudo test -e /var/lib/noisefilter/write.lock || \
  sudo install -m 0660 -o ubuntu -g ubuntu /dev/null /var/lib/noisefilter/write.lock
sudo chown ubuntu:ubuntu /var/lib/noisefilter/write.lock
sudo chmod 0660 /var/lib/noisefilter/write.lock
sudo systemctl stop nginx
sudo install -m 0640 -o root -g ubuntu /dev/null /var/lib/noisefilter/maintenance
exec 9>>/var/lib/noisefilter/write.lock
flock -x 9
if pgrep -u ubuntu -f '[r]un\.sh( |$)' >/dev/null; then
  printf 'A writer is still running; wait for it to finish, then retry.\n' >&2
  exit 1
fi
if pgrep -u ubuntu -f '[i]ngest_worker\.py( |$)' >/dev/null; then
  printf 'An ingest worker is still running; wait for it to finish, then retry.\n' >&2
  exit 1
fi
sudo systemctl stop cron
sudo systemctl stop noisefilter
PREVIOUS_RELEASE="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_DIR="/var/backups/noisefilter/$PREVIOUS_RELEASE"
sudo install -d -m 0700 "$BACKUP_DIR"
sudo install -m 0644 /etc/systemd/system/noisefilter.service "$BACKUP_DIR/noisefilter.service"
sudo install -m 0644 /etc/nginx/sites-available/noisefilter "$BACKUP_DIR/noisefilter.nginx.conf"
sudo tar -C /srv/noisefilter \
  --exclude='./.git' --exclude='./.venv' --exclude='./blog/.venv' \
  --exclude='./archive' --exclude='./blog/data' --exclude='./config/.env' \
  --exclude='./logs' --exclude='./backups' \
  -czf "$BACKUP_DIR/code.tar.gz" .
sudo tar -C /srv/noisefilter/blog/data \
  -czf "$BACKUP_DIR/daily_issues.tar.gz" daily_issues
printf 'PREVIOUS_RELEASE=%s\n' "$PREVIOUS_RELEASE"
sudo test -s "$BACKUP_DIR/code.tar.gz"
sudo test -s "$BACKUP_DIR/daily_issues.tar.gz"
sudo tar -tzf "$BACKUP_DIR/code.tar.gz" >/dev/null
sudo tar -tzf "$BACKUP_DIR/daily_issues.tar.gz" >/dev/null
flock -u 9
exec 9>&-
```

With Web, cron, and Nginx still stopped and the maintenance flag still present, run the
code sync from the deployment computer. These exclusions preserve all runtime
state while the committed `config/topic-overrides.json` is synchronized:

```bash
rsync -az --delete \
  --exclude '.git' --exclude '.venv/' --exclude 'blog/.venv/' \
  --exclude 'archive/' --exclude 'blog/data/' --exclude 'config/.env' \
  --exclude 'logs/' --exclude 'backups/' \
  -e 'ssh -i ~/.ssh/codex_yishucc_ed25519 -o IdentitiesOnly=yes' \
  ./ ubuntu@81.70.235.230:/srv/noisefilter/
```

Then activate the versioned systemd and Nginx files before starting writers:

```bash
set -eu
/srv/noisefilter/blog/.venv/bin/pip install -r /srv/noisefilter/blog/requirements.txt
sudo /srv/noisefilter/deploy/install-control-plane.sh /srv/noisefilter/deploy
sudo install -d -m 0755 /etc/letsencrypt/renewal-hooks/deploy
sudo install -m 0755 /srv/noisefilter/deploy/noisefilter-certbot-deploy-hook.sh \
  /etc/letsencrypt/renewal-hooks/deploy/noisefilter-reload-nginx
sudo install -m 0755 /srv/noisefilter/deploy/apply-runtime-config.sh /usr/local/sbin/noisefilter-apply-runtime-config
sudo /usr/local/sbin/noisefilter-apply-runtime-config /srv/noisefilter
activation_failed() {
  status="${1:-1}"
  trap - EXIT HUP INT TERM
  printf 'release health check failed; Web remains stopped and maintenance stays active.\n' >&2
  sudo install -m 0640 -o root -g ubuntu /dev/null /var/lib/noisefilter/maintenance
  sudo systemctl stop nginx || true
  sudo systemctl stop cron || true
  sudo systemctl stop noisefilter || true
  flock -u 8 || true
  exec 8>&-
  sudo rm -f /run/noisefilter/activation.lock
  flock -u 9 || true
  exec 9>&-
  exit "$status"
}
exec 9>>/var/lib/noisefilter/write.lock
flock -x 9
sudo test -e /var/lib/noisefilter/maintenance
trap 'activation_failed $?' EXIT
trap 'activation_failed 130' HUP INT TERM
sudo install -d -o root -g root -m 0755 /run/noisefilter
sudo install -m 0644 -o root -g root /dev/null /run/noisefilter/activation.lock
exec 8</run/noisefilter/activation.lock
flock -x 8
sudo systemctl start noisefilter || activation_failed
sudo systemctl is-active noisefilter || activation_failed
if ! curl --noproxy '*' --retry 4 --retry-connrefused --retry-delay 1 --connect-timeout 2 --max-time 8 -fsS http://127.0.0.1:5055/ -o /tmp/noisefilter-release-home.html \
  || ! grep -q '<title>降噪' /tmp/noisefilter-release-home.html; then
  activation_failed
fi
sudo systemctl start cron || activation_failed
sudo systemctl is-active cron noisefilter || activation_failed
sudo rm -f /var/lib/noisefilter/maintenance
trap - EXIT HUP INT TERM
if ! sudo systemctl start nginx \
  || ! sudo systemctl is-active cron nginx noisefilter; then
  printf 'Activation committed but Nginx is unavailable; run sudo systemctl start nginx, then re-check all services.\n' >&2
  exit 1
fi
flock -u 8
exec 8>&-
sudo rm -f /run/noisefilter/activation.lock
flock -u 9
exec 9>&-
```

The persistent marker remains present throughout Web health checks and until
Web and cron are confirmed active. Removing it is the activation commit point.
After that commit the failure trap is disarmed, then public Nginx starts and is
checked while both activation locks are still held. The locks are released only
after routing is healthy. This preserves the security boundary for legacy
rollback targets that do not implement the application guard. A SIGKILL in the
short post-commit window can leave public routing offline, never writable under
maintenance; recover with `sudo systemctl start nginx` and the checks below.
Before the commit, the guarded unit starts only while the activation shell holds
a root-created lock under `/run`; a stale file is not enough. Any pre-commit
failure restores maintenance and stops Nginx, cron, and Web before releasing
either lock.

## Checks and logs

```bash
sudo systemctl is-active noisefilter nginx
sudo systemctl is-enabled noisefilter nginx
sudo journalctl -u noisefilter -n 100 --no-pager
sudo nginx -t
curl --noproxy '*' --retry 4 --retry-connrefused --retry-delay 1 --connect-timeout 2 --max-time 8 -fsS http://127.0.0.1:5055/ -o /tmp/noisefilter-app.html
```

## Rollback

Daily issue snapshots and the code that reads them form one compatibility unit.
**Never perform a code-only rollback** after a newer release has published an
issue. In particular, checking out `940f1ce` alone is unsafe once P0 snapshots
exist. Restore the matching `code.tar.gz` and `daily_issues.tar.gz` from the
same `PREVIOUS_RELEASE`, or deploy a forward compatibility fix.

Before restoring, preserve the current state so no post-release issues are
lost. Replace the sample release ID with the value recorded during deployment:

```bash
set -eu
ROLLBACK_RELEASE=20260801T000000Z
ROLLBACK_DIR="/var/backups/noisefilter/$ROLLBACK_RELEASE"
SAFETY_DIR="/var/backups/noisefilter/post-rollback-safety-$(date -u +%Y%m%dT%H%M%SZ)"
for required_command in crontab curl flock grep pgrep rsync tar; do
  if ! command -v "$required_command" >/dev/null 2>&1; then
    printf 'Missing required command: %s\n' "$required_command" >&2
    exit 1
  fi
done
if crontab -l 2>/dev/null \
  | grep -Ev '^[[:space:]]*#' \
  | grep -Eq '(^|[[:space:]])([^[:space:]]*/)?run\.sh[[:space:]]'; then
  printf 'Migrate cron writers to /usr/local/sbin/noisefilter-run first.\n' >&2
  exit 1
fi
sudo test -x /usr/local/sbin/noisefilter-start-guard
sudo test -x /usr/local/sbin/noisefilter-run
sudo test -s "$ROLLBACK_DIR/code.tar.gz"
sudo test -s "$ROLLBACK_DIR/daily_issues.tar.gz"
sudo test -s "$ROLLBACK_DIR/noisefilter.service"
sudo test -s "$ROLLBACK_DIR/noisefilter.nginx.conf"
sudo install -d -o root -g ubuntu -m 0750 /var/lib/noisefilter
sudo test -e /var/lib/noisefilter/write.lock || \
  sudo install -m 0660 -o ubuntu -g ubuntu /dev/null /var/lib/noisefilter/write.lock
sudo chown ubuntu:ubuntu /var/lib/noisefilter/write.lock
sudo chmod 0660 /var/lib/noisefilter/write.lock
sudo systemctl stop nginx
sudo install -m 0640 -o root -g ubuntu /dev/null /var/lib/noisefilter/maintenance
activation_failed() {
  status="${1:-1}"
  trap - EXIT HUP INT TERM
  printf 'rollback health check failed; Web remains stopped and maintenance stays active.\n' >&2
  sudo install -m 0640 -o root -g ubuntu /dev/null /var/lib/noisefilter/maintenance
  sudo systemctl stop nginx || true
  sudo systemctl stop cron || true
  sudo systemctl stop noisefilter || true
  flock -u 8 || true
  exec 8>&-
  sudo rm -f /run/noisefilter/activation.lock
  flock -u 9 || true
  exec 9>&-
  exit "$status"
}
exec 9>>/var/lib/noisefilter/write.lock
flock -x 9
if pgrep -u ubuntu -f '[r]un\.sh( |$)' >/dev/null; then
  printf 'A writer is still running; wait for it to finish, then retry.\n' >&2
  exit 1
fi
if pgrep -u ubuntu -f '[i]ngest_worker\.py( |$)' >/dev/null; then
  printf 'An ingest worker is still running; wait for it to finish, then retry.\n' >&2
  exit 1
fi
sudo systemctl stop cron
sudo systemctl stop noisefilter
sudo install -d -m 0700 "$SAFETY_DIR"
sudo install -m 0644 /etc/systemd/system/noisefilter.service "$SAFETY_DIR/noisefilter.service"
sudo install -m 0644 /etc/nginx/sites-available/noisefilter "$SAFETY_DIR/noisefilter.nginx.conf"
sudo install -m 0755 /srv/noisefilter/deploy/apply-runtime-config.sh /usr/local/sbin/noisefilter-apply-runtime-config
sudo tar -C /srv/noisefilter \
  --exclude='./.git' --exclude='./.venv' --exclude='./blog/.venv' \
  --exclude='./archive' --exclude='./blog/data' --exclude='./config/.env' \
  --exclude='./logs' --exclude='./backups' \
  -czf "$SAFETY_DIR/code.tar.gz" .
sudo tar -C /srv/noisefilter/blog/data \
  -czf "$SAFETY_DIR/daily_issues.tar.gz" daily_issues
sudo tar -tzf "$SAFETY_DIR/code.tar.gz" >/dev/null
sudo tar -tzf "$SAFETY_DIR/daily_issues.tar.gz" >/dev/null

CODE_STAGE="$(mktemp -d)"
ISSUES_STAGE="$(mktemp -d)"
RUNTIME_STAGE="$(mktemp -d)"
sudo tar -xzf "$ROLLBACK_DIR/code.tar.gz" -C "$CODE_STAGE"
sudo tar -xzf "$ROLLBACK_DIR/daily_issues.tar.gz" -C "$ISSUES_STAGE"
sudo install -d -m 0755 "$RUNTIME_STAGE/deploy"
sudo install -m 0644 "$ROLLBACK_DIR/noisefilter.service" "$RUNTIME_STAGE/deploy/noisefilter.service"
sudo install -m 0644 "$ROLLBACK_DIR/noisefilter.nginx.conf" "$RUNTIME_STAGE/deploy/noisefilter.nginx.conf"
sudo test -d "$ISSUES_STAGE/daily_issues"
sudo rsync -a --delete \
  --exclude '.git' --exclude '.venv/' --exclude 'blog/.venv/' \
  --exclude 'archive/' --exclude 'blog/data/' --exclude 'config/.env' \
  --exclude 'logs/' --exclude 'backups/' \
  "$CODE_STAGE/" /srv/noisefilter/
sudo rm -rf /srv/noisefilter/blog/data/daily_issues
sudo install -d -o ubuntu -g ubuntu -m 0755 /srv/noisefilter/blog/data/daily_issues
sudo rsync -a "$ISSUES_STAGE/daily_issues/" /srv/noisefilter/blog/data/daily_issues/
sudo chown -R ubuntu:ubuntu /srv/noisefilter/blog/data/daily_issues
/srv/noisefilter/blog/.venv/bin/pip install -r /srv/noisefilter/blog/requirements.txt
sudo /usr/local/sbin/noisefilter-apply-runtime-config "$RUNTIME_STAGE"
sudo test -e /var/lib/noisefilter/maintenance
trap 'activation_failed $?' EXIT
trap 'activation_failed 130' HUP INT TERM
sudo install -d -o root -g root -m 0755 /run/noisefilter
sudo install -m 0644 -o root -g root /dev/null /run/noisefilter/activation.lock
exec 8</run/noisefilter/activation.lock
flock -x 8
sudo systemctl restart noisefilter || activation_failed
sudo systemctl is-active noisefilter || activation_failed
if ! curl --noproxy '*' --retry 4 --retry-connrefused --retry-delay 1 --connect-timeout 2 --max-time 8 -fsS http://127.0.0.1:5055/ -o /tmp/noisefilter-rollback-home.html \
  || ! grep -q '<title>降噪' /tmp/noisefilter-rollback-home.html; then
  activation_failed
fi
sudo systemctl start cron || activation_failed
sudo systemctl is-active cron noisefilter || activation_failed
sudo rm -f /var/lib/noisefilter/maintenance
trap - EXIT HUP INT TERM
if ! sudo systemctl start nginx \
  || ! sudo systemctl is-active cron nginx noisefilter; then
  printf 'Rollback committed but Nginx is unavailable; run sudo systemctl start nginx, then re-check all services.\n' >&2
  exit 1
fi
flock -u 8
exec 8>&-
sudo rm -f /run/noisefilter/activation.lock
flock -u 9
exec 9>&-
sudo rm -rf "$CODE_STAGE" "$ISSUES_STAGE" "$RUNTIME_STAGE"
```

This procedure never replaces `/srv/noisefilter/archive`, unrelated files under
`/srv/noisefilter/blog/data`, or `/etc/noisefilter.env`. If only public routing
must be reverted, restore the recorded DNS records instead; that does not replace
the application state and is not a code rollback.
