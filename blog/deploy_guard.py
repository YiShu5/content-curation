"""Fail-closed coordination for production filesystem writers.

Local development does not depend on server paths.  On the deployed tree,
durable HTTP mutations share the same persistent flock as cron and release
operations, and re-check maintenance only after the lock is held.
"""

import fcntl
import os
import stat
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path

from flask import jsonify


APP_ROOT = Path(__file__).resolve().parent.parent
PRODUCTION_ROOT = Path("/srv/noisefilter")
STATE_DIR = Path("/var/lib/noisefilter")
_CURRENT_WRITER_FD = ContextVar("noisefilter_writer_fd", default=False)


class WriterUnavailable(RuntimeError):
    """The persistent production writer guard is unavailable or in maintenance."""


def current_writer_fd():
    """Return the request's held production descriptor, or False locally."""
    return _CURRENT_WRITER_FD.get()


@contextmanager
def production_writer_lock(*, app_root=None, state_dir=None, blocking=False):
    """Hold the production writer lock or fail without mutating state.

    The path is opened without O_CREAT so a missing deployment control plane
    cannot be silently recreated by the application.  The marker and inode are
    checked again after flock acquisition to close wait/replace races.  In
    production the context value is the held descriptor so a child process can
    inherit the exact same flock without releasing the outer transaction.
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

    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode) or maintenance.exists():
            raise WriterUnavailable("deployment maintenance is active")
        operation = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
        try:
            fcntl.flock(descriptor, operation)
        except (BlockingIOError, OSError) as exc:
            raise WriterUnavailable("another writer is active") from exc
        try:
            current = lock_path.stat()
        except OSError as exc:
            raise WriterUnavailable("production writer lock changed") from exc
        if (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino):
            raise WriterUnavailable("production writer lock changed")
        if maintenance.exists():
            raise WriterUnavailable("deployment maintenance is active")
        yield descriptor
    finally:
        # Closing (instead of explicit LOCK_UN) is required for request→worker
        # handoff: the child inherits the same open-file-description, so the
        # flock remains held after the request closes its own descriptor.
        os.close(descriptor)


def _inherited_writer_fd(*, app_root, state_dir):
    """Validate the exact stable-lock descriptor inherited by a worker."""
    raw_fd = os.environ.get("NOISEFILTER_LOCK_FD", "")
    if os.environ.get("NOISEFILTER_LOCK_HELD") != "1" or not raw_fd.isdigit():
        return None
    descriptor = int(raw_fd)
    lock_path = Path(state_dir) / "write.lock"
    try:
        opened = os.fstat(descriptor)
        current = lock_path.stat()
    except OSError as exc:
        raise WriterUnavailable("inherited production writer lock is unavailable") from exc
    if not stat.S_ISREG(opened.st_mode):
        raise WriterUnavailable("inherited production writer lock is invalid")
    if (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino):
        raise WriterUnavailable("inherited production writer lock changed")
    probe_flags = os.O_RDWR | getattr(os, "O_CLOEXEC", 0)
    probe_flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        probe = os.open(lock_path, probe_flags)
    except OSError as exc:
        raise WriterUnavailable("inherited production writer lock is unavailable") from exc
    try:
        try:
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            pass
        except OSError as exc:
            raise WriterUnavailable("inherited production writer lock is unavailable") from exc
        else:
            fcntl.flock(probe, fcntl.LOCK_UN)
            raise WriterUnavailable("inherited production writer lock was not held")
    finally:
        os.close(probe)
    try:
        # The probe proved the stable inode was already locked; this call proves
        # the inherited descriptor is the lock owner rather than a competitor.
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, OSError) as exc:
        raise WriterUnavailable("inherited production writer lock is not held") from exc
    return descriptor


@contextmanager
def worker_writer_lock(*, app_root=None, state_dir=None):
    """Reuse a request handoff lock, or acquire one for a direct CLI worker.

    A maintenance marker drains existing inherited workers; it only rejects a
    new acquisition.  The inherited worker owns the final unlock.
    """
    root = Path(app_root) if app_root is not None else APP_ROOT
    if root != PRODUCTION_ROOT:
        yield False
        return
    state = Path(state_dir) if state_dir is not None else STATE_DIR
    inherited = _inherited_writer_fd(app_root=root, state_dir=state)
    if inherited is None:
        with production_writer_lock(
            app_root=root, state_dir=state, blocking=True
        ) as descriptor:
            yield descriptor
        return
    try:
        yield inherited
    finally:
        try:
            fcntl.flock(inherited, fcntl.LOCK_UN)
        finally:
            try:
                os.close(inherited)
            finally:
                if os.environ.get("NOISEFILTER_LOCK_FD") == str(inherited):
                    os.environ.pop("NOISEFILTER_LOCK_FD", None)
                    os.environ.pop("NOISEFILTER_LOCK_HELD", None)


def durable_writer_required(view):
    """Return 503 before a durable HTTP mutation when the guard is unavailable."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        try:
            with production_writer_lock() as writer_fd:
                token = _CURRENT_WRITER_FD.set(writer_fd)
                try:
                    return view(*args, **kwargs)
                finally:
                    _CURRENT_WRITER_FD.reset(token)
        except WriterUnavailable:
            return jsonify({
                "status": "maintenance",
                "code": "maintenance",
                "message": "系统维护中，请稍后重试",
            }), 503

    return wrapped
