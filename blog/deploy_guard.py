"""Fail-closed coordination for production filesystem writers.

Local development does not depend on server paths.  On the deployed tree,
durable HTTP mutations share the same persistent flock as cron and release
operations, and re-check maintenance only after the lock is held.
"""

import fcntl
import os
import stat
from contextlib import contextmanager
from functools import wraps
from pathlib import Path

from flask import jsonify


APP_ROOT = Path(__file__).resolve().parent.parent
PRODUCTION_ROOT = Path("/srv/noisefilter")
STATE_DIR = Path("/var/lib/noisefilter")


class WriterUnavailable(RuntimeError):
    """The persistent production writer guard is unavailable or in maintenance."""


@contextmanager
def production_writer_lock(*, app_root=None, state_dir=None, blocking=False):
    """Hold the production writer lock or fail without mutating state.

    The path is opened without O_CREAT so a missing deployment control plane
    cannot be silently recreated by the application.  The marker and inode are
    checked again after flock acquisition to close wait/replace races.
    """

    root = Path(app_root) if app_root is not None else APP_ROOT
    if root != PRODUCTION_ROOT:
        yield False
        return

    state = Path(state_dir) if state_dir is not None else STATE_DIR
    lock_path = state / "write.lock"
    maintenance = state / "maintenance"
    flags = os.O_RDWR | getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(lock_path, flags)
    except OSError as exc:
        raise WriterUnavailable("production writer lock is unavailable") from exc

    locked = False
    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or maintenance.exists():
            raise WriterUnavailable("deployment maintenance is active")
        operation = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
        try:
            fcntl.flock(descriptor, operation)
        except (BlockingIOError, OSError) as exc:
            raise WriterUnavailable("another writer is active") from exc
        locked = True
        try:
            current = lock_path.stat()
        except OSError as exc:
            raise WriterUnavailable("production writer lock changed") from exc
        if (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino):
            raise WriterUnavailable("production writer lock changed")
        if maintenance.exists():
            raise WriterUnavailable("deployment maintenance is active")
        yield True
    finally:
        if locked:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def durable_writer_required(view):
    """Return 503 before a durable HTTP mutation when the guard is unavailable."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        try:
            with production_writer_lock():
                return view(*args, **kwargs)
        except WriterUnavailable:
            return jsonify({
                "status": "maintenance",
                "code": "maintenance",
                "message": "系统维护中，请稍后重试",
            }), 503

    return wrapped
