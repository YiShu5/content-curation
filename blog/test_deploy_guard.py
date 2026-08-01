"""Production writer guard tests.

Run: blog/.venv/bin/python blog/test_deploy_guard.py
"""

import fcntl
import os
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))

import deploy_guard
from app import app


def production_lock(state_dir, *, blocking=False):
    return deploy_guard.production_writer_lock(
        app_root=Path("/srv/noisefilter"),
        state_dir=state_dir,
        blocking=blocking,
    )


def test_local_development_is_not_coupled_to_server_state():
    with tempfile.TemporaryDirectory() as tmp:
        with deploy_guard.production_writer_lock(
            app_root=Path(tmp), state_dir=Path(tmp) / "missing"
        ) as held:
            assert held is False


def test_production_rejects_missing_lock_and_maintenance():
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp)
        try:
            with production_lock(state):
                raise AssertionError("missing lock was accepted")
        except deploy_guard.WriterUnavailable:
            pass

        (state / "write.lock").touch()
        (state / "maintenance").touch()
        try:
            with production_lock(state):
                raise AssertionError("maintenance was accepted")
        except deploy_guard.WriterUnavailable:
            pass


def test_production_rechecks_marker_after_waiting_for_lock():
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp)
        lock_path = state / "write.lock"
        lock_path.touch()
        result = []

        def wait_for_lock():
            try:
                with production_lock(state, blocking=True):
                    result.append("ran")
            except deploy_guard.WriterUnavailable:
                result.append("rejected")

        with lock_path.open("a+") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            thread = threading.Thread(target=wait_for_lock)
            thread.start()
            time.sleep(0.15)
            assert thread.is_alive()
            (state / "maintenance").touch()
            fcntl.flock(held.fileno(), fcntl.LOCK_UN)
        thread.join(timeout=3)
        assert result == ["rejected"]


def test_production_rejects_busy_or_replaced_lock_inode():
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp)
        lock_path = state / "write.lock"
        lock_path.touch()
        with lock_path.open("a+") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            try:
                with production_lock(state):
                    raise AssertionError("busy lock was accepted")
            except deploy_guard.WriterUnavailable:
                pass

        result = []

        def wait_on_old_inode():
            try:
                with production_lock(state, blocking=True):
                    result.append("ran")
            except deploy_guard.WriterUnavailable:
                result.append("rejected")

        with lock_path.open("a+") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            thread = threading.Thread(target=wait_on_old_inode)
            thread.start()
            time.sleep(0.15)
            lock_path.unlink()
            lock_path.touch()
            fcntl.flock(held.fileno(), fcntl.LOCK_UN)
        thread.join(timeout=3)
        assert result == ["rejected"]


def test_worker_reuses_a_valid_inherited_lock_while_maintenance_drains():
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp)
        lock_path = state / "write.lock"
        lock_path.touch()
        with production_lock(state, blocking=True) as parent_fd:
            child_fd = os.dup(parent_fd)
            (state / "maintenance").touch()
            try:
                with patch.dict(
                    os.environ,
                    {
                        "NOISEFILTER_LOCK_HELD": "1",
                        "NOISEFILTER_LOCK_FD": str(child_fd),
                    },
                    clear=False,
                ):
                    with deploy_guard.worker_writer_lock(
                        app_root=Path("/srv/noisefilter"), state_dir=state
                    ) as inherited_fd:
                        assert inherited_fd == child_fd
                    try:
                        os.fstat(child_fd)
                        raise AssertionError("worker leaked its inherited descriptor")
                    except OSError:
                        pass
                    assert "NOISEFILTER_LOCK_HELD" not in os.environ
                    assert "NOISEFILTER_LOCK_FD" not in os.environ
            finally:
                try:
                    os.close(child_fd)
                except OSError:
                    pass


def test_worker_rejects_an_inherited_fd_for_the_wrong_inode():
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp)
        (state / "write.lock").touch()
        wrong_path = state / "wrong.lock"
        wrong_path.touch()
        with wrong_path.open("a+") as wrong:
            fcntl.flock(wrong.fileno(), fcntl.LOCK_EX)
            with patch.dict(
                os.environ,
                {
                    "NOISEFILTER_LOCK_HELD": "1",
                    "NOISEFILTER_LOCK_FD": str(wrong.fileno()),
                },
                clear=False,
            ):
                try:
                    with deploy_guard.worker_writer_lock(
                        app_root=Path("/srv/noisefilter"), state_dir=state
                    ):
                        raise AssertionError("wrong inherited inode was accepted")
                except deploy_guard.WriterUnavailable:
                    pass


def test_worker_rejects_an_unlocked_fd_for_the_stable_inode():
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp)
        lock_path = state / "write.lock"
        lock_path.touch()
        with lock_path.open("a+") as unlocked:
            with patch.dict(
                os.environ,
                {
                    "NOISEFILTER_LOCK_HELD": "1",
                    "NOISEFILTER_LOCK_FD": str(unlocked.fileno()),
                },
                clear=False,
            ):
                try:
                    with deploy_guard.worker_writer_lock(
                        app_root=Path("/srv/noisefilter"), state_dir=state
                    ):
                        raise AssertionError("unlocked inherited fd was accepted")
                except deploy_guard.WriterUnavailable:
                    pass


def test_admin_durable_writes_degrade_before_mutating():
    app.config.update(
        TESTING=True,
        SECRET_KEY="test-secret",
        BLOG_ADMIN_PASSWORD="test-password",
    )
    client = app.test_client()
    with client.session_transaction() as session:
        session["daily_admin"] = True
        session["admin_csrf"] = "known-token"
    headers = {"X-CSRF-Token": "known-token"}

    @contextmanager
    def unavailable_writer():
        raise deploy_guard.WriterUnavailable("maintenance")
        yield

    with patch("deploy_guard.production_writer_lock", unavailable_writer), \
         patch("ingest_jobs.start_job") as start_job, \
         patch("today_signal.read_signal_cache") as read_cache:
        ingest = client.post(
            "/ingest",
            headers=headers,
            json={"url": "https://youtube.com/watch?v=abcdefghijk"},
        )
        attention = client.post(
            "/signal/attention",
            headers=headers,
            json={"action": "dismiss", "item_id": "x"},
        )
        publish = client.post(
            "/admin/daily/2026-07-11/publish", headers=headers, json={}
        )

    for response in (ingest, attention, publish):
        assert response.status_code == 503
        assert response.get_json()["code"] == "maintenance"
    start_job.assert_not_called()
    read_cache.assert_not_called()


if __name__ == "__main__":
    tests = [
        value
        for name, value in sorted(globals().copy().items())
        if name.startswith("test_") and callable(value)
    ]
    for test in tests:
        test()
    print("\n\u5168\u90e8\u901a\u8fc7 \u2705")
