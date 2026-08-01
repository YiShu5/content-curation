#!/usr/bin/env bash
set -euo pipefail

if [ "${EUID}" -ne 0 ]; then
  printf 'install-control-plane.sh must run as root\n' >&2
  exit 1
fi

SOURCE_DIR="${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
for asset in noisefilter-start-guard.sh noisefilter-run-guard.sh noisefilter-deploy-lock.sh noisefilter-maintenance.conf; do
  test -s "$SOURCE_DIR/$asset"
done

install -d -o root -g ubuntu -m 0750 /var/lib/noisefilter
if [ -e /var/lib/noisefilter/write.lock ]; then
  [ -f /var/lib/noisefilter/write.lock ] && \
    [ ! -L /var/lib/noisefilter/write.lock ] || {
      printf 'write.lock must be a regular non-symlink file\n' >&2
      exit 1
    }
else
  install -m 0660 -o ubuntu -g ubuntu /dev/null /var/lib/noisefilter/write.lock
fi
chown ubuntu:ubuntu /var/lib/noisefilter/write.lock
chmod 0660 /var/lib/noisefilter/write.lock

install -m 0755 "$SOURCE_DIR/noisefilter-start-guard.sh" \
  /usr/local/sbin/noisefilter-start-guard
install -m 0755 "$SOURCE_DIR/noisefilter-run-guard.sh" \
  /usr/local/sbin/noisefilter-run
install -m 0755 "$SOURCE_DIR/noisefilter-deploy-lock.sh" \
  /usr/local/sbin/noisefilter-deploy-lock
install -d -o root -g root -m 0755 \
  /etc/systemd/system/noisefilter.service.d
install -m 0644 "$SOURCE_DIR/noisefilter-maintenance.conf" \
  /etc/systemd/system/noisefilter.service.d/10-maintenance.conf
systemctl daemon-reload
