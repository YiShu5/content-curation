#!/bin/sh
set -eu

ROOT_UID=0
ROOT_GID=0
STATE_DIR="/var/lib/noisefilter"
WRITE_LOCK="$STATE_DIR/write.lock"
MAINTENANCE_FLAG="$STATE_DIR/maintenance"
RUNTIME_DIR="/run/noisefilter"
ACTIVATION_LOCK="$RUNTIME_DIR/activation.lock"

unavailable() {
  printf 'NoiseFilter activation authorization is unavailable; refusing Web start.\n' >&2
  exit 1
}

stat_field() {
  field="$1"
  path="$2"
  case "$field" in
    uid) gnu_format='%u'; bsd_format='%u' ;;
    gid) gnu_format='%g'; bsd_format='%g' ;;
    mode) gnu_format='%a'; bsd_format='%Lp' ;;
    links) gnu_format='%h'; bsd_format='%l' ;;
    *) unavailable ;;
  esac
  if stat -c "$gnu_format" -- "$path" 2>/dev/null; then
    return 0
  fi
  stat -f "$bsd_format" "$path" 2>/dev/null || unavailable
}

require_mode() {
  path="$1"
  expected="$2"
  mode="$(stat_field mode "$path")"
  case "$mode" in
    *[!0-7]*|'') unavailable ;;
  esac
  while [ "${mode#0}" != "$mode" ]; do
    mode="${mode#0}"
  done
  [ "$mode" = "$expected" ] || unavailable
}

require_safe_runtime() {
  [ -d "$RUNTIME_DIR" ] && [ ! -L "$RUNTIME_DIR" ] || unavailable
  [ "$(stat_field uid "$RUNTIME_DIR")" = "$ROOT_UID" ] || unavailable
  [ "$(stat_field gid "$RUNTIME_DIR")" = "$ROOT_GID" ] || unavailable
  runtime_mode="$(stat_field mode "$RUNTIME_DIR")"
  case "$runtime_mode" in
    *[!0-7]*|'') unavailable ;;
  esac
  runtime_mode_value=$((0$runtime_mode))
  [ $((runtime_mode_value & 0022)) -eq 0 ] || unavailable
}

require_activation_lock() {
  require_safe_runtime
  [ -f "$ACTIVATION_LOCK" ] && [ ! -L "$ACTIVATION_LOCK" ] || unavailable
  [ "$(stat_field uid "$ACTIVATION_LOCK")" = "$ROOT_UID" ] || unavailable
  [ "$(stat_field gid "$ACTIVATION_LOCK")" = "$ROOT_GID" ] || unavailable
  require_mode "$ACTIVATION_LOCK" 600
  [ "$(stat_field links "$ACTIVATION_LOCK")" = 1 ] || unavailable
}

[ "$(id -u)" = "$ROOT_UID" ] || unavailable
[ "$(id -g)" = "$ROOT_GID" ] || unavailable

if [ ! -d "$STATE_DIR" ] || [ ! -f "$WRITE_LOCK" ]; then
  printf 'NoiseFilter control plane is unavailable; refusing Web start.\n' >&2
  exit 1
fi
if [ ! -e "$MAINTENANCE_FLAG" ]; then
  exit 0
fi
if command -v flock >/dev/null 2>&1 && [ -e "$ACTIVATION_LOCK" ]; then
  require_activation_lock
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
