#!/usr/bin/env bash
# Run the repository gate without creating virtual environments in linked worktrees.
set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
MAIN_CHECKOUT="$(git -C "$REPO_ROOT" worktree list --porcelain | sed -n '1s/^worktree //p')"

resolve_python() {
  local configured="$1"
  local environment_name="$2"
  shift 2

  if [[ -n "$configured" ]]; then
    if [[ -x "$configured" ]]; then
      printf '%s\n' "$configured"
      return
    fi
    printf 'Configured Python interpreter is not executable: %s\n' "$configured" >&2
    return 1
  fi

  local candidate
  for candidate in "$@"; do
    if [[ -x "$candidate" ]]; then
      printf '%s\n' "$candidate"
      return
    fi
  done

  printf 'No existing Python interpreter found. Set %s.\n' "$environment_name" >&2
  return 1
}

ROOT_PYTHON="$(resolve_python "${NOISEFILTER_ROOT_PYTHON:-}" NOISEFILTER_ROOT_PYTHON \
  "$REPO_ROOT/.venv/bin/python" "$MAIN_CHECKOUT/.venv/bin/python")"
BLOG_PYTHON="$(resolve_python "${NOISEFILTER_BLOG_PYTHON:-}" NOISEFILTER_BLOG_PYTHON \
  "$REPO_ROOT/blog/.venv/bin/python" "$MAIN_CHECKOUT/blog/.venv/bin/python")"

cd "$REPO_ROOT"

for test_file in blog/test_*.py; do
  if [[ "$test_file" == "blog/test_fetch_dedup.py" ]]; then
    "$ROOT_PYTHON" "$test_file"
  else
    "$BLOG_PYTHON" "$test_file"
  fi
done

node scripts/test-product-schema.mjs
node scripts/test-rewrite-format.mjs
"$ROOT_PYTHON" -m compileall -q scripts
"$BLOG_PYTHON" -m compileall -q blog
git diff --check
