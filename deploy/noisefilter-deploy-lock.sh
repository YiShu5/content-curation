#!/usr/bin/env bash
set -euo pipefail

ROOT_UID=0
ROOT_GID=0
STATE_DIR="/var/lib/noisefilter"
LOCK_DIR="$STATE_DIR/deploy.lock"
OWNER_FILE="$LOCK_DIR/owner"

unavailable() {
  printf 'NoiseFilter deployment mutex is unavailable or owned by another release.\n' >&2
  exit 75
}

usage() {
  printf 'usage: noisefilter-deploy-lock acquire|assert|release\n' >&2
  exit 64
}

require_root() {
  if [ "${EUID}" -ne "$ROOT_UID" ]; then
    printf 'noisefilter-deploy-lock must run as root\n' >&2
    exit 75
  fi
}

stat_field() {
  local field="$1"
  local path="$2"
  local gnu_format bsd_format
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
  local path="$1"
  local expected="$2"
  local mode
  mode="$(stat_field mode "$path")"
  case "$mode" in
    *[!0-7]*|'') unavailable ;;
  esac
  while [ "${mode#0}" != "$mode" ]; do
    mode="${mode#0}"
  done
  [ "$mode" = "$expected" ] || unavailable
}

require_root_metadata() {
  local path="$1"
  [ "$(stat_field uid "$path")" = "$ROOT_UID" ] || unavailable
  [ "$(stat_field gid "$path")" = "$ROOT_GID" ] || unavailable
}

require_owned_directory() {
  local mode mode_value
  [ -d "$STATE_DIR" ] && [ ! -L "$STATE_DIR" ] || unavailable
  [ "$(stat_field uid "$STATE_DIR")" = "$ROOT_UID" ] || unavailable
  mode="$(stat_field mode "$STATE_DIR")"
  case "$mode" in
    *[!0-7]*|'') unavailable ;;
  esac
  mode_value=$((8#$mode))
  [ $((mode_value & 0022)) -eq 0 ] || unavailable
}

require_live_lock() {
  require_owned_directory
  [ -d "$LOCK_DIR" ] && [ ! -L "$LOCK_DIR" ] || unavailable
  require_root_metadata "$LOCK_DIR"
  require_mode "$LOCK_DIR" 700
  [ -f "$OWNER_FILE" ] && [ ! -L "$OWNER_FILE" ] || unavailable
  require_root_metadata "$OWNER_FILE"
  require_mode "$OWNER_FILE" 600
  [ "$(stat_field links "$OWNER_FILE")" = 1 ] || unavailable
}

read_candidate() {
  candidate=""
  IFS= read -r candidate || unavailable
  case "$candidate" in
    *[!0-9a-f]*|'') unavailable ;;
  esac
  [ "${#candidate}" -eq 64 ] || unavailable
  _unexpected_input=""
  if IFS= read -r _unexpected_input || [ -n "$_unexpected_input" ]; then
    unavailable
  fi
}

[ "$#" -eq 1 ] || usage
action="$1"
case "$action" in
  acquire|assert|release) ;;
  *) usage ;;
esac
require_root

case "$action" in
  acquire)
    require_owned_directory
    umask 077
    mkdir -m 0700 "$LOCK_DIR" 2>/dev/null || unavailable
    # From this point on every failure intentionally leaves deploy.lock behind.
    # That makes shell death, SIGKILL, or a partial owner write fail closed.
    token="$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')"
    case "$token" in
      *[!0-9a-f]*|'') unavailable ;;
    esac
    [ "${#token}" -eq 64 ] || unavailable
    owner_tmp="$LOCK_DIR/.owner.$$"
    printf '%s\n' "$token" > "$owner_tmp"
    chmod 0600 "$owner_tmp"
    mv "$owner_tmp" "$OWNER_FILE"
    require_live_lock
    printf '%s\n' "$token"
    ;;
  assert)
    require_live_lock
    read_candidate
    stored="$(cat "$OWNER_FILE")"
    [ "$candidate" = "$stored" ] || unavailable
    ;;
  release)
    require_live_lock
    read_candidate
    stored="$(cat "$OWNER_FILE")"
    [ "$candidate" = "$stored" ] || unavailable
    # Removing owner before rmdir is deliberate: interruption leaves an
    # ownerless directory that still blocks future acquire until manual audit.
    rm "$OWNER_FILE"
    rmdir "$LOCK_DIR"
    ;;
esac
