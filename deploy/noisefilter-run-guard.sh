#!/usr/bin/env bash
set -euo pipefail

APP_ROOT="/srv/noisefilter"
STATE_DIR="/var/lib/noisefilter"
WRITE_LOCK="$STATE_DIR/write.lock"
MAINTENANCE_FLAG="$STATE_DIR/maintenance"

unavailable() {
  printf '[maintenance] production writer guard is unavailable; retry later\n' >&2
  exit 75
}

command -v flock >/dev/null 2>&1 || unavailable
[ -d "$STATE_DIR" ] && [ -f "$WRITE_LOCK" ] || unavailable
[ ! -e "$MAINTENANCE_FLAG" ] || unavailable
exec 9>>"$WRITE_LOCK"
flock -x 9
[ ! -e "$MAINTENANCE_FLAG" ] || unavailable
[ -x "$APP_ROOT/run.sh" ] || unavailable
export NOISEFILTER_LOCK_HELD=1
cd "$APP_ROOT"
exec ./run.sh "$@"
