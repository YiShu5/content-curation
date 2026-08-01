#!/bin/sh
set -eu

STATE_DIR="/var/lib/noisefilter"
WRITE_LOCK="$STATE_DIR/write.lock"
MAINTENANCE_FLAG="$STATE_DIR/maintenance"
ACTIVATION_LOCK="/run/noisefilter/activation.lock"

if [ ! -d "$STATE_DIR" ] || [ ! -f "$WRITE_LOCK" ]; then
  printf 'NoiseFilter control plane is unavailable; refusing Web start.\n' >&2
  exit 1
fi
if [ ! -e "$MAINTENANCE_FLAG" ]; then
  exit 0
fi
if command -v flock >/dev/null 2>&1 && [ -f "$ACTIVATION_LOCK" ]; then
  exec 8<"$ACTIVATION_LOCK"
  if ! flock -n 8; then
    # An activation shell must keep this ephemeral lock held.  A stale file is
    # insufficient, so shell death or reboot stays fail-closed.
    exit 0
  fi
  flock -u 8
  exec 8>&-
fi
if [ ! -e "$MAINTENANCE_FLAG" ]; then
  exit 0
fi
printf 'NoiseFilter maintenance is active; refusing Web start.\n' >&2
exit 1
