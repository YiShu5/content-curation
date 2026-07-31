#!/usr/bin/env bash
set -euo pipefail

if [ "${EUID}" -ne 0 ]; then
  printf 'apply-runtime-config.sh must run as root\n' >&2
  exit 1
fi

APP_ROOT="${1:-/srv/noisefilter}"
SOURCE_UNIT="$APP_ROOT/deploy/noisefilter.service"
SOURCE_NGINX="$APP_ROOT/deploy/noisefilter.nginx.conf"
TARGET_UNIT="/etc/systemd/system/noisefilter.service"
TARGET_NGINX="/etc/nginx/sites-available/noisefilter"
BACKUP_DIR="$(mktemp -d)"
HAD_UNIT=0
HAD_NGINX=0
RESTORE_NEEDED=0

cleanup() {
  rm -rf "$BACKUP_DIR"
}
trap cleanup EXIT

if [ -f "$TARGET_UNIT" ]; then
  cp -p "$TARGET_UNIT" "$BACKUP_DIR/noisefilter.service"
  HAD_UNIT=1
fi
if [ -f "$TARGET_NGINX" ]; then
  cp -p "$TARGET_NGINX" "$BACKUP_DIR/noisefilter.nginx.conf"
  HAD_NGINX=1
fi

restore_previous() {
  if [ "$HAD_UNIT" -eq 1 ]; then
    install -m 0644 "$BACKUP_DIR/noisefilter.service" "$TARGET_UNIT"
  else
    rm -f "$TARGET_UNIT"
  fi
  if [ "$HAD_NGINX" -eq 1 ]; then
    install -m 0644 "$BACKUP_DIR/noisefilter.nginx.conf" "$TARGET_NGINX"
    ln -sfn "$TARGET_NGINX" /etc/nginx/sites-enabled/noisefilter
  else
    rm -f "$TARGET_NGINX"
    rm -f /etc/nginx/sites-enabled/noisefilter
  fi
  systemctl daemon-reload
}

rollback_on_error() {
  status=$?
  trap - ERR
  set +e
  if [ "$RESTORE_NEEDED" -eq 1 ]; then
    restore_previous
  fi
  printf 'runtime configuration failed; previous files restored\n' >&2
  exit "$status"
}
trap rollback_on_error ERR

test -s "$SOURCE_UNIT"
test -s "$SOURCE_NGINX"
RESTORE_NEEDED=1
install -m 0644 "$SOURCE_UNIT" "$TARGET_UNIT"
install -m 0644 "$SOURCE_NGINX" "$TARGET_NGINX"
ln -sfn "$TARGET_NGINX" /etc/nginx/sites-enabled/noisefilter
systemctl daemon-reload
nginx -t

if systemctl is-active --quiet nginx; then
  systemctl reload nginx
fi
RESTORE_NEEDED=0
