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

Run the entire update from one deployment-computer shell. The first command
acquires a persistent deployment mutex before any control-plane, backup, rsync,
dependency, or runtime-config mutation. It executes the versioned helper over
stdin so the first rollout does not depend on an already-installed copy. The
random token stays in a non-exported local variable and is supplied to
`assert`/`release` only over stdin; keep tracing disabled and do not print it.

After acquire, stage and install the small control plane. Its helpers and
systemd drop-in live outside `/srv/noisefilter`, so a code rollback cannot remove
the guards. The drop-in also resets legacy `ConditionPathExists` and
`StateDirectory` settings from a restored service unit before applying the
stable `ExecCondition`; do not remove those empty assignments. The installer,
not systemd, owns creation and permissions for the persistent state directory:

```bash
set -eu
set +x
SSH_KEY="$HOME/.ssh/codex_yishucc_ed25519"
SSH=(ssh -i "$SSH_KEY" -o IdentitiesOnly=yes)
DEPLOY_HOST="ubuntu@81.70.235.230"
DEPLOY_LOCK_SOURCE="deploy/noisefilter-deploy-lock.sh"
test -x "$DEPLOY_LOCK_SOURCE"
DEPLOY_TOKEN="$("${SSH[@]}" "$DEPLOY_HOST" \
  'sudo /bin/bash -s -- acquire' < "$DEPLOY_LOCK_SOURCE")"
case "$DEPLOY_TOKEN" in
  ''|*[!0-9a-f]*) printf 'Invalid deployment mutex token.\n' >&2; exit 1 ;;
esac
[ "${#DEPLOY_TOKEN}" -eq 64 ] || exit 1

assert_deploy_lock() {
  printf '%s\n' "$DEPLOY_TOKEN" \
    | "${SSH[@]}" "$DEPLOY_HOST" \
        sudo /usr/local/sbin/noisefilter-deploy-lock assert
}
release_deploy_lock() {
  printf '%s\n' "$DEPLOY_TOKEN" \
    | "${SSH[@]}" "$DEPLOY_HOST" \
        sudo /usr/local/sbin/noisefilter-deploy-lock release
}

CONTROL_STAGE="$("${SSH[@]}" "$DEPLOY_HOST" mktemp -d /tmp/noisefilter-control-plane.XXXXXX)"
rsync -az \
  -e "ssh -i $SSH_KEY -o IdentitiesOnly=yes" \
  deploy/install-control-plane.sh \
  deploy/noisefilter-start-guard.sh \
  deploy/noisefilter-run-guard.sh \
  deploy/noisefilter-deploy-lock.sh \
  deploy/noisefilter-maintenance.conf \
  "$DEPLOY_HOST:$CONTROL_STAGE/"
"${SSH[@]}" "$DEPLOY_HOST" \
  "sudo '$CONTROL_STAGE/install-control-plane.sh' '$CONTROL_STAGE'"
assert_deploy_lock
"${SSH[@]}" "$DEPLOY_HOST" "rm -rf '$CONTROL_STAGE'"
```

The `ubuntu` crontab must call `/usr/local/sbin/noisefilter-run`, not a release
copy of `./run.sh`; migrate the three content jobs using `docs/OPERATIONS.md`
before continuing. Keep the deployment-computer shell above open, assert its
token, and run the quiesce/backup phase through SSH:

```bash
assert_deploy_lock
"${SSH[@]}" "$DEPLOY_HOST" 'bash -se' <<'REMOTE'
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
REMOTE
```

With Web, cron, and Nginx still stopped and the maintenance flag still present, run the
code sync from the deployment computer. These exclusions preserve all runtime
state while the committed `config/topic-overrides.json` and
`config/topic-identities.json` are synchronized. Both registries are audited
code configuration: edit and commit them in the deployment source repository,
never only on the server, because this `rsync --delete` intentionally replaces
the server copies:

```bash
assert_deploy_lock
rsync -az --delete \
  --exclude '.git' --exclude '.venv/' --exclude 'blog/.venv/' \
  --exclude 'archive/' --exclude 'blog/data/' --exclude 'config/.env' \
  --exclude 'logs/' --exclude 'backups/' \
  -e 'ssh -i ~/.ssh/codex_yishucc_ed25519 -o IdentitiesOnly=yes' \
  ./ ubuntu@81.70.235.230:/srv/noisefilter/
```

Then activate the versioned systemd and Nginx files before starting writers:

```bash
assert_deploy_lock
"${SSH[@]}" "$DEPLOY_HOST" 'bash -se' <<'REMOTE'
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
sudo install -m 0600 -o root -g root /dev/null /run/noisefilter/activation.lock
sudo flock -x /run/noisefilter/activation.lock systemctl start noisefilter || activation_failed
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
  || ! sudo systemctl is-active cron nginx noisefilter \
  || ! curl --noproxy '*' --retry 4 --retry-connrefused --retry-delay 1 \
      --connect-timeout 2 --max-time 12 \
      --resolve yishucc.top:443:127.0.0.1 \
      -fsS https://yishucc.top/ -o /tmp/noisefilter-release-public.html \
  || ! grep -q '<title>降噪' /tmp/noisefilter-release-public.html; then
  printf 'Activation committed, but public Nginx/TLS or service health failed; the deployment mutex is retained for audit.\n' >&2
  exit 1
fi
sudo rm -f /run/noisefilter/activation.lock
flock -u 9
exec 9>&-
REMOTE

assert_deploy_lock
"${SSH[@]}" "$DEPLOY_HOST" \
  'rm -f /tmp/noisefilter-release-home.html /tmp/noisefilter-release-public.html'
assert_deploy_lock
release_deploy_lock
unset DEPLOY_TOKEN
```

The persistent marker remains present throughout Web health checks and until
Web and cron are confirmed active. Removing it is the activation commit point.
The service start itself runs under a root-owned, mode `0600` activation flock;
the systemd `ExecCondition=+...` guard runs as root and authenticates that file's
owner, mode, link count, and protected runtime directory before accepting the
flock. After the commit the failure trap is disarmed, then public Nginx starts
and is checked while the writer lock and persistent deployment mutex remain
held. Those locks are released only after routing is healthy. This preserves
the security boundary for legacy
rollback targets that do not implement the application guard. A SIGKILL in the
short post-commit window can leave public routing offline, never writable under
maintenance. The local TLS probe uses `--resolve` so it traverses Nginx with the
real hostname and certificate without depending on public DNS. If that probe or
any prior stage fails, do not release the persistent deployment mutex; audit and
recover it using the procedure below.
Before the commit, the guarded unit starts only while root `flock` holds the
authenticated file under `/run`; a stale file is not enough. Any pre-commit
failure restores maintenance and stops Nginx, cron, and Web before releasing
the writer lock.

## Checks and logs

```bash
sudo systemctl is-active noisefilter nginx
sudo systemctl is-enabled noisefilter nginx
sudo journalctl -u noisefilter -n 100 --no-pager
sudo nginx -t
curl --noproxy '*' --retry 4 --retry-connrefused --retry-delay 1 --connect-timeout 2 --max-time 8 -fsS http://127.0.0.1:5055/ -o /tmp/noisefilter-app.html
```

### Deployment mutex audit and recovery

The deployment mutex is intentionally persistent. Any failed command, lost SSH
connection, or SIGKILL retains it; there is no automatic exit trap that releases
an uncertain deployment. A kill during helper `acquire` or `release` can leave an
ownerless `deploy.lock`, which also fails closed. The normal `owner` is a
root:root `0600` regular file containing a plaintext recovery token. It is safe
only because the directory is root-controlled: never print the token, copy it to
a release record, pass it in an argument or environment variable, or enable
shell tracing while handling it.
The installed helper may be replaced by a later release while this mutex is
held, so future helper versions must preserve the stdin protocol and
64-character hexadecimal owner format until the active release has unlocked.

If the original deployment shell still has `DEPLOY_TOKEN`, keep it open. Use
`assert_deploy_lock`, finish the failed forward repair or paired rollback, repeat
the service and public TLS checks, delete only the release's temporary files,
then call `release_deploy_lock`. A failure before those postconditions must keep
the mutex.

If the local token was lost, isolate the server before inspecting the lock.
The process audit covers rsync, pip, install-control-plane,
noisefilter-apply-runtime-config, and rollback commands:

```bash
sudo systemctl stop nginx
sudo install -m 0640 -o root -g ubuntu /dev/null /var/lib/noisefilter/maintenance
sudo systemctl stop cron noisefilter
if sudo pgrep -af '([r]sync|[p]ip|[i]nstall-control-plane|[n]oisefilter-apply-runtime-config|[r]ollback)'; then
  printf 'A release process is still present; keep the deployment mutex.\n' >&2
  exit 75
fi
sudo stat -c '%U:%G %a %F links=%h %n' \
  /var/lib/noisefilter \
  /var/lib/noisefilter/deploy.lock \
  /var/lib/noisefilter/deploy.lock/owner
sudo find /var/lib/noisefilter/deploy.lock -maxdepth 1 -mindepth 1 \
  -printf '%U:%G %m %y links=%n %p\n'
```

Do not clear the mutex merely because a process identifier is absent or much
time has passed. If `owner` is exactly the root:root `0600`, single-link regular
file described above, recover its token without displaying it, then let the
installed helper validate it:

```bash
SSH_KEY="$HOME/.ssh/codex_yishucc_ed25519"
SSH=(ssh -i "$SSH_KEY" -o IdentitiesOnly=yes)
DEPLOY_HOST="ubuntu@81.70.235.230"
set +x
DEPLOY_TOKEN="$("${SSH[@]}" "$DEPLOY_HOST" \
  sudo cat /var/lib/noisefilter/deploy.lock/owner)"
case "$DEPLOY_TOKEN" in
  ''|*[!0-9a-f]*) printf 'Invalid recovery token.\n' >&2; exit 75 ;;
esac
[ "${#DEPLOY_TOKEN}" -eq 64 ] || exit 75
printf '%s\n' "$DEPLOY_TOKEN" \
  | "${SSH[@]}" "$DEPLOY_HOST" \
      sudo /usr/local/sbin/noisefilter-deploy-lock assert
# Complete and verify the forward repair or paired rollback here. Do not
# release until cron, Web, Nginx, and the public TLS probe all pass and staging
# cleanup is complete.
printf '%s\n' "$DEPLOY_TOKEN" \
  | "${SSH[@]}" "$DEPLOY_HOST" \
      sudo /usr/local/sbin/noisefilter-deploy-lock release
unset DEPLOY_TOKEN
```

If the directory is ownerless or contains an incomplete `.owner.*` file, keep
all three services isolated, save the `stat`/`find` audit output, and verify no
release process exists. Remove each inspected regular file with `sudo unlink`
using its exact path, then remove the empty directory with
`sudo rmdir /var/lib/noisefilter/deploy.lock`. Never recursively delete the lock
directory. Immediately start a new mutex-protected forward repair or rollback;
do not expose Nginx while maintenance is present.

## Rollback

Daily issue snapshots and the code that reads them form one compatibility unit.
**Never perform a code-only rollback** after a newer release has published an
issue. In particular, checking out `940f1ce` alone is unsafe once P0 snapshots
exist. Restore the matching `code.tar.gz` and `daily_issues.tar.gz` from the
same `PREVIOUS_RELEASE`, or deploy a forward compatibility fix.

Acquire the same persistent deployment mutex from the deployment computer
before inspecting or changing the live release. Keep this shell open until the
rollback, public TLS health check, staging cleanup, and release all complete:

```bash
set -eu
set +x
SSH_KEY="$HOME/.ssh/codex_yishucc_ed25519"
SSH=(ssh -i "$SSH_KEY" -o IdentitiesOnly=yes)
DEPLOY_HOST="ubuntu@81.70.235.230"
DEPLOY_LOCK_SOURCE="deploy/noisefilter-deploy-lock.sh"
test -x "$DEPLOY_LOCK_SOURCE"
DEPLOY_TOKEN="$("${SSH[@]}" "$DEPLOY_HOST" \
  'sudo /bin/bash -s -- acquire' < "$DEPLOY_LOCK_SOURCE")"
case "$DEPLOY_TOKEN" in
  ''|*[!0-9a-f]*) printf 'Invalid deployment mutex token.\n' >&2; exit 1 ;;
esac
[ "${#DEPLOY_TOKEN}" -eq 64 ] || exit 1

assert_deploy_lock() {
  printf '%s\n' "$DEPLOY_TOKEN" \
    | "${SSH[@]}" "$DEPLOY_HOST" \
        sudo /usr/local/sbin/noisefilter-deploy-lock assert
}
release_deploy_lock() {
  printf '%s\n' "$DEPLOY_TOKEN" \
    | "${SSH[@]}" "$DEPLOY_HOST" \
        sudo /usr/local/sbin/noisefilter-deploy-lock release
}
assert_deploy_lock
```

Before restoring, preserve the current state so no post-release issues are
lost. Replace the sample release ID with the value recorded during deployment,
then run the server-side transaction from the same deployment-computer shell:

```bash
assert_deploy_lock
"${SSH[@]}" "$DEPLOY_HOST" 'bash -se' <<'REMOTE'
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
sudo install -m 0600 -o root -g root /dev/null /run/noisefilter/activation.lock
sudo flock -x /run/noisefilter/activation.lock systemctl restart noisefilter || activation_failed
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
  || ! sudo systemctl is-active cron nginx noisefilter \
  || ! curl --noproxy '*' --retry 4 --retry-connrefused --retry-delay 1 \
      --connect-timeout 2 --max-time 12 \
      --resolve yishucc.top:443:127.0.0.1 \
      -fsS https://yishucc.top/ -o /tmp/noisefilter-rollback-public.html \
  || ! grep -q '<title>降噪' /tmp/noisefilter-rollback-public.html; then
  printf 'Rollback committed, but public Nginx/TLS or service health failed; the deployment mutex is retained for audit.\n' >&2
  exit 1
fi
sudo rm -f /run/noisefilter/activation.lock
flock -u 9
exec 9>&-
sudo rm -rf "$CODE_STAGE" "$ISSUES_STAGE" "$RUNTIME_STAGE"
rm -f /tmp/noisefilter-rollback-home.html /tmp/noisefilter-rollback-public.html
REMOTE

assert_deploy_lock
release_deploy_lock
unset DEPLOY_TOKEN
```

This procedure never replaces `/srv/noisefilter/archive`, unrelated files under
`/srv/noisefilter/blog/data`, or `/etc/noisefilter.env`. If only public routing
must be reverted, restore the recorded DNS records instead; that does not replace
the application state and is not a code rollback.
