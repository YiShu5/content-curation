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
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y nginx python3-venv python3-pip rsync certbot python3-certbot-nginx
sudo install -d -o ubuntu -g ubuntu -m 0755 /srv/noisefilter
install -d -m 0755 /srv/noisefilter/archive /srv/noisefilter/blog/data
```

Run from the repository on the deployment computer:

```bash
rsync -az --delete \
  --exclude '.git' --exclude '.venv/' --exclude 'blog/.venv/' \
  --exclude 'archive/' --exclude 'blog/data/' --exclude 'config/.env' \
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
path.write_text(
    f"SECRET_KEY={secrets.token_hex(32)}\n"
    f"BLOG_ADMIN_PASSWORD={secrets.token_urlsafe(18)}\n"
    "BLOG_TIMEZONE=Asia/Shanghai\n"
    "PUBLIC_BASE_URL=https://yishucc.top\n"
    "DAILY_ISSUES_DIR=/srv/noisefilter/blog/data/daily_issues\n"
    "SIGNAL_CACHE_PATH=/srv/noisefilter/blog/data/today_signal.json\n"
    "DAILY_EDITOR_LOG=/srv/noisefilter/blog/data/daily_editor_events.jsonl\n"
    "SESSION_COOKIE_SECURE=true\n",
    encoding="utf-8",
)
os.chown(path, 0, 0)
path.chmod(0o600)
PY
```

Install and start the service and proxy:

```bash
sudo install -m 0644 /srv/noisefilter/deploy/noisefilter.service /etc/systemd/system/noisefilter.service
sudo install -m 0644 /srv/noisefilter/deploy/noisefilter.nginx.conf /etc/nginx/sites-available/noisefilter
sudo ln -sfn /etc/nginx/sites-available/noisefilter /etc/nginx/sites-enabled/noisefilter
if [ -L /etc/nginx/sites-enabled/default ]; then sudo unlink /etc/nginx/sites-enabled/default; fi
sudo systemctl daemon-reload
sudo systemctl enable --now noisefilter
sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl reload nginx
```

Before changing DNS, validate the prepared server from the deployment computer.
Use the raw IP for this stage: the existing EdgeOne domain binding can intercept
requests carrying `Host: yishucc.top` even when curl is given `--resolve`.

```bash
curl --noproxy '*' --max-time 45 -fsS http://81.70.235.230/ -o /tmp/noisefilter-vps-home.html
rg -q '<title>降噪' /tmp/noisefilter-vps-home.html
curl --noproxy '*' --max-time 45 -fsS http://81.70.235.230/daily/2026-07-13 -o /tmp/noisefilter-vps-daily.html
curl --noproxy '*' --max-time 45 -fsSI http://81.70.235.230/static/css/style.css
```

## DNS and TLS

After direct-IP checks pass, point the apex `@` A record to `81.70.235.230`.
Point `www` to the same address or make it a CNAME to `yishucc.top`. Then run:

```bash
sudo certbot --nginx -d yishucc.top -d www.yishucc.top --redirect --agree-tos --register-unsafely-without-email --non-interactive
sudo certbot renew --dry-run
```

## Routine code update

Create a paired pre-release backup on the server **before** running `rsync`.
Keep the printed `PREVIOUS_RELEASE` value with the release record:

```bash
set -eu
PREVIOUS_RELEASE="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_DIR="/var/backups/noisefilter/$PREVIOUS_RELEASE"
sudo install -d -m 0700 "$BACKUP_DIR"
sudo tar -C /srv/noisefilter \
  --exclude='./.git' --exclude='./.venv' --exclude='./blog/.venv' \
  --exclude='./archive' --exclude='./blog/data' --exclude='./config/.env' \
  -czf "$BACKUP_DIR/code.tar.gz" .
sudo tar -C /srv/noisefilter/blog/data \
  -czf "$BACKUP_DIR/daily_issues.tar.gz" daily_issues
printf 'PREVIOUS_RELEASE=%s\n' "$PREVIOUS_RELEASE"
sudo test -s "$BACKUP_DIR/code.tar.gz"
sudo test -s "$BACKUP_DIR/daily_issues.tar.gz"
```

Run the same code `rsync` command from the deployment computer. Its exclusions
preserve `archive/`, all of `blog/data/`, and `config/.env`; the committed
`config/topic-overrides.json` is synchronized normally. Then on the server:

```bash
set -eu
/srv/noisefilter/blog/.venv/bin/pip install -r /srv/noisefilter/blog/requirements.txt
sudo systemctl restart noisefilter
sudo systemctl is-active noisefilter
curl -fsS http://127.0.0.1:5055/ -o /tmp/noisefilter-release-home.html
rg -q '<title>\u964d\u566a' /tmp/noisefilter-release-home.html
```

## Checks and logs

```bash
sudo systemctl is-active noisefilter nginx
sudo systemctl is-enabled noisefilter nginx
sudo journalctl -u noisefilter -n 100 --no-pager
sudo nginx -t
curl -fsS http://127.0.0.1:5055/ -o /tmp/noisefilter-app.html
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
sudo test -s "$ROLLBACK_DIR/code.tar.gz"
sudo test -s "$ROLLBACK_DIR/daily_issues.tar.gz"
sudo install -d -m 0700 "$SAFETY_DIR"
sudo tar -C /srv/noisefilter \
  --exclude='./.git' --exclude='./.venv' --exclude='./blog/.venv' \
  --exclude='./archive' --exclude='./blog/data' --exclude='./config/.env' \
  -czf "$SAFETY_DIR/code.tar.gz" .
sudo tar -C /srv/noisefilter/blog/data \
  -czf "$SAFETY_DIR/daily_issues.tar.gz" daily_issues

CODE_STAGE="$(mktemp -d)"
ISSUES_STAGE="$(mktemp -d)"
sudo tar -xzf "$ROLLBACK_DIR/code.tar.gz" -C "$CODE_STAGE"
sudo tar -xzf "$ROLLBACK_DIR/daily_issues.tar.gz" -C "$ISSUES_STAGE"
sudo systemctl stop noisefilter
sudo rsync -a --delete \
  --exclude '.git' --exclude '.venv/' --exclude 'blog/.venv/' \
  --exclude 'archive/' --exclude 'blog/data/' --exclude 'config/.env' \
  "$CODE_STAGE/" /srv/noisefilter/
sudo rm -rf /srv/noisefilter/blog/data/daily_issues
sudo install -d -o ubuntu -g ubuntu -m 0755 /srv/noisefilter/blog/data/daily_issues
sudo rsync -a "$ISSUES_STAGE/daily_issues/" /srv/noisefilter/blog/data/daily_issues/
sudo chown -R ubuntu:ubuntu /srv/noisefilter/blog/data/daily_issues
/srv/noisefilter/blog/.venv/bin/pip install -r /srv/noisefilter/blog/requirements.txt
sudo systemctl restart noisefilter
sudo systemctl is-active noisefilter
curl -fsS http://127.0.0.1:5055/ -o /tmp/noisefilter-rollback-home.html
rg -q '<title>\u964d\u566a' /tmp/noisefilter-rollback-home.html
sudo rm -rf "$CODE_STAGE" "$ISSUES_STAGE"
```

This procedure never replaces `/srv/noisefilter/archive`, unrelated files under
`/srv/noisefilter/blog/data`, or `/etc/noisefilter.env`. If only public routing
must be reverted, restore the recorded DNS records instead; that does not replace
the application state and is not a code rollback.
