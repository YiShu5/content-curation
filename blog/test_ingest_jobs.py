"""Ingest job state tests.

Run: blog/.venv/bin/python blog/test_ingest_jobs.py
"""

import fcntl
import json
import os
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))

import ingest_jobs as jobs
import ingest_worker
import deploy_guard


def test_content_key_youtube():
    assert jobs.content_key("https://www.youtube.com/watch?v=abcdefghijk") == "yt:abcdefghijk"
    assert jobs.content_key("https://youtu.be/abcdefghijk") == "yt:abcdefghijk"
    print("✓ youtube content key")


def test_job_lifecycle_without_launch():
    old_path = jobs.JOBS_PATH
    try:
        with tempfile.TemporaryDirectory() as td:
            jobs.JOBS_PATH = Path(td) / "jobs.json"
            job = jobs.start_job("https://www.youtube.com/watch?v=abcdefghijk", "视频", launch=False)
            assert job["status"] == "queued"
            assert job["job_id"] == "yt:abcdefghijk"
            running = jobs.update_job(job["job_id"], status="running", message="正在抓取和改写")
            assert running["status"] == "running"
            done = jobs.update_job(job["job_id"], status="done", message="已加入深度库", return_code=0)
            assert done["status"] == "done"
            assert jobs.get_job(job["job_id"])["message"] == "已加入深度库"
    finally:
        jobs.JOBS_PATH = old_path
    print("✓ job lifecycle")


def test_start_job_queues_when_matching_archive_is_incomplete():
    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jobs.JOBS_PATH = root / "jobs.json"
            jobs.ARCHIVE_ROOT = root / "archive"
            partial = jobs.ARCHIVE_ROOT / "partial"
            partial.mkdir(parents=True)
            (partial / "metadata.json").write_text(
                json.dumps(
                    {
                        "id": "abcdefghijk",
                        "url": "https://www.youtube.com/watch?v=abcdefghijk",
                        "rewrite_complete": False,
                    }
                ),
                encoding="utf-8",
            )

            job = jobs.start_job("https://www.youtube.com/watch?v=abcdefghijk", "视频", launch=False)

            assert job["status"] == "queued", job
            assert job["archive_dir"] == ""
    finally:
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ start job ignores incomplete matching archive")


def test_worker_fails_when_fetch_succeeds_without_usable_archive():
    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    old_run = ingest_worker._run
    commands = []
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jobs.JOBS_PATH = root / "jobs.json"
            jobs.ARCHIVE_ROOT = root / "empty-archive"
            jobs.ARCHIVE_ROOT.mkdir()
            job = jobs.start_job("https://www.youtube.com/watch?v=abcdefghijk", "视频", launch=False)

            def fake_run(cmd):
                commands.append(cmd)
                return SimpleNamespace(returncode=0, stdout="ok", stderr="")

            ingest_worker._run = fake_run
            ingest_worker.main(job["job_id"])

            stored = jobs.get_job(job["job_id"])
            assert stored["status"] == "failed", stored
            assert "未找到可用归档" in stored["message"]
            assert len(commands) == 1, commands
    finally:
        ingest_worker._run = old_run
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ worker does not mark done when fetch creates no usable archive")


def test_worker_fails_when_fetch_leaves_matching_archive_incomplete():
    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    old_run = ingest_worker._run
    commands = []
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jobs.JOBS_PATH = root / "jobs.json"
            jobs.ARCHIVE_ROOT = root / "archive"
            partial = jobs.ARCHIVE_ROOT / "partial"
            partial.mkdir(parents=True)
            (partial / "metadata.json").write_text(
                json.dumps(
                    {
                        "id": "abcdefghijk",
                        "url": "https://www.youtube.com/watch?v=abcdefghijk",
                        "rewrite_complete": False,
                    }
                ),
                encoding="utf-8",
            )
            job = jobs.update_job(
                "yt:abcdefghijk",
                url="https://www.youtube.com/watch?v=abcdefghijk",
                title="视频",
                status="queued",
                message="已提交",
                archive_dir="",
                return_code=None,
            )

            def fake_run(cmd):
                commands.append(cmd)
                return SimpleNamespace(returncode=0, stdout="ok", stderr="")

            ingest_worker._run = fake_run
            ingest_worker.main(job["job_id"])

            stored = jobs.get_job(job["job_id"])
            assert stored["status"] == "failed", stored
            assert "未找到可用归档" in stored["message"]
            assert stored["archive_dir"] == ""
            assert len(commands) == 1, commands
    finally:
        ingest_worker._run = old_run
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ worker rejects incomplete matching archive")


def test_worker_done_sets_record_id():
    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    old_run = ingest_worker._run
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jobs.JOBS_PATH = root / "jobs.json"
            jobs.ARCHIVE_ROOT = root / "archive"
            jobs.ARCHIVE_ROOT.mkdir()
            job = jobs.start_job("https://www.youtube.com/watch?v=abcdefghijk", "视频", launch=False)

            def fake_run(cmd):
                # fetch 成功时落一份完整归档，refresh 直接成功
                if any("fetch.py" in str(c) for c in cmd):
                    d = jobs.ARCHIVE_ROOT / "20260710-video-12345678"
                    d.mkdir(parents=True, exist_ok=True)
                    (d / "metadata.json").write_text(
                        json.dumps({
                            "id": "abcdefghijk",
                            "url": "https://www.youtube.com/watch?v=abcdefghijk",
                            "rewrite_complete": True,
                        }),
                        encoding="utf-8",
                    )
                return SimpleNamespace(returncode=0, stdout="ok", stderr="")

            ingest_worker._run = fake_run
            ingest_worker.main(job["job_id"])

            stored = jobs.get_job(job["job_id"])
            assert stored["status"] == "done", stored
            assert stored["record_id"] == "abcdefghijk", stored
    finally:
        ingest_worker._run = old_run
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ worker done carries record_id")


def test_exists_branch_returns_record_id():
    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jobs.JOBS_PATH = root / "jobs.json"
            jobs.ARCHIVE_ROOT = root / "archive"
            complete = jobs.ARCHIVE_ROOT / "complete"
            complete.mkdir(parents=True)
            (complete / "metadata.json").write_text(
                json.dumps({
                    "id": "abcdefghijk",
                    "url": "https://www.youtube.com/watch?v=abcdefghijk",
                    "rewrite_complete": True,
                }),
                encoding="utf-8",
            )
            job = jobs.start_job("https://www.youtube.com/watch?v=abcdefghijk", "视频", launch=False)
            assert job["status"] == "exists", job
            assert job["record_id"] == "abcdefghijk", job
    finally:
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ exists branch carries record_id")


def test_worker_exception_marks_failed():
    """worker 异常必须置 failed——否则 job 永卡 running 并挡住所有重试。"""
    import subprocess as sp
    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    old_run = ingest_worker._run
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jobs.JOBS_PATH = root / "jobs.json"
            jobs.ARCHIVE_ROOT = root / "archive"
            jobs.ARCHIVE_ROOT.mkdir()

            for exc, marker in [
                (FileNotFoundError("no such interpreter"), "FileNotFoundError"),
                (sp.TimeoutExpired(cmd="fetch", timeout=1800), "TimeoutExpired"),
            ]:
                job = jobs.update_job(
                    "yt:abcdefghijk",
                    url="https://www.youtube.com/watch?v=abcdefghijk",
                    title="视频", status="queued", message="已提交",
                    archive_dir="", return_code=None,
                )

                def fake_run(cmd, _exc=exc):
                    raise _exc

                ingest_worker._run = fake_run
                ingest_worker.main(job["job_id"])
                stored = jobs.get_job(job["job_id"])
                assert stored["status"] == "failed", stored
                assert marker in stored["message"], stored
    finally:
        ingest_worker._run = old_run
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ worker exception marks job failed instead of zombie running")


def test_record_id_fallback_to_job_id():
    """metadata 无 id 字段（按 url 匹配到归档）时，record_id 兜底为 job_id 去前缀。"""
    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jobs.JOBS_PATH = root / "jobs.json"
            jobs.ARCHIVE_ROOT = root / "archive"
            noid = jobs.ARCHIVE_ROOT / "noid"
            noid.mkdir(parents=True)
            (noid / "metadata.json").write_text(
                json.dumps({
                    "url": "https://www.youtube.com/watch?v=abcdefghijk",
                    "rewrite_complete": True,
                }),
                encoding="utf-8",
            )
            job = jobs.start_job("https://www.youtube.com/watch?v=abcdefghijk", "视频", launch=False)
            assert job["status"] == "exists", job
            assert job["record_id"] == "abcdefghijk", job
    finally:
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ record_id falls back to video id from job_id")


def test_requeue_clears_stale_record_id():
    """归档消失后重新排队，不得残留旧 done 的 record_id（防失败态透传坏链接）。"""
    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jobs.JOBS_PATH = root / "jobs.json"
            jobs.ARCHIVE_ROOT = root / "archive"
            jobs.ARCHIVE_ROOT.mkdir()
            jobs.update_job(
                "yt:abcdefghijk",
                url="https://www.youtube.com/watch?v=abcdefghijk",
                status="done", record_id="abcdefghijk", archive_dir="/gone",
            )
            job = jobs.start_job("https://www.youtube.com/watch?v=abcdefghijk", "视频", launch=False)
            assert job["status"] == "queued", job
            assert job["record_id"] == "", job
    finally:
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ requeue clears stale record_id")


def test_archive_record_id_handles_missing_and_corrupt_metadata():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        assert jobs.archive_record_id(root / "nonexistent") == ""
        bad = root / "bad"
        bad.mkdir()
        (bad / "metadata.json").write_text("{not valid json", encoding="utf-8")
        assert jobs.archive_record_id(bad) == ""
        good = root / "good"
        good.mkdir()
        (good / "metadata.json").write_text(json.dumps({"id": "xyz"}), encoding="utf-8")
        assert jobs.archive_record_id(good) == "xyz"
    print("✓ archive_record_id degrades to empty string")


def test_concurrent_job_updates_do_not_lose_another_job():
    """A job update must serialize the complete read-modify-write transaction."""
    old_jobs_path = jobs.JOBS_PATH
    original_load_jobs = jobs.load_jobs
    first_loaded = threading.Event()
    release_first = threading.Event()
    second_entered_load = threading.Event()
    try:
        with tempfile.TemporaryDirectory() as td:
            jobs.JOBS_PATH = Path(td) / "jobs.json"

            def paused_load_jobs():
                snapshot = original_load_jobs()
                if threading.current_thread().name == "first-job-update":
                    first_loaded.set()
                    assert release_first.wait(timeout=3)
                elif threading.current_thread().name == "second-job-update":
                    second_entered_load.set()
                return snapshot

            jobs.load_jobs = paused_load_jobs
            first = threading.Thread(
                target=jobs.update_job,
                name="first-job-update",
                args=("yt:aaaaaaaaaaa",),
                kwargs={"status": "running"},
            )
            second = threading.Thread(
                target=jobs.update_job,
                name="second-job-update",
                args=("yt:bbbbbbbbbbb",),
                kwargs={"status": "running"},
            )
            first.start()
            assert first_loaded.wait(timeout=3)
            second.start()

            overlapped_read_modify_write = second_entered_load.wait(timeout=0.25)
            release_first.set()
            first.join(timeout=3)
            second.join(timeout=3)

            assert not first.is_alive()
            assert not second.is_alive()
            assert not overlapped_read_modify_write
            assert set(original_load_jobs()) == {
                "yt:aaaaaaaaaaa",
                "yt:bbbbbbbbbbb",
            }
    finally:
        release_first.set()
        jobs.load_jobs = original_load_jobs
        jobs.JOBS_PATH = old_jobs_path
    print("✓ concurrent job updates preserve both records")


def test_worker_holds_production_writer_lock_for_entire_pipeline():
    """Fetch and refresh must run under the same production writer flock."""
    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    old_run = ingest_worker._run
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = root / "state"
            state.mkdir()
            (state / "write.lock").touch()
            jobs.JOBS_PATH = root / "jobs.json"
            jobs.ARCHIVE_ROOT = root / "archive"
            jobs.ARCHIVE_ROOT.mkdir()
            job = jobs.start_job(
                "https://www.youtube.com/watch?v=abcdefghijk",
                "视频",
                launch=False,
            )
            lock_observations = []
            refresh_lock_fds = []

            def fake_run(cmd, *, inherited_writer_fd=None):
                try:
                    with deploy_guard.production_writer_lock(
                        app_root=deploy_guard.PRODUCTION_ROOT,
                        state_dir=state,
                    ):
                        lock_observations.append("free")
                except deploy_guard.WriterUnavailable:
                    lock_observations.append("held")

                if any("fetch.py" in str(part) for part in cmd):
                    archive = jobs.ARCHIVE_ROOT / "complete"
                    archive.mkdir()
                    (archive / "metadata.json").write_text(
                        json.dumps({
                            "id": "abcdefghijk",
                            "url": "https://www.youtube.com/watch?v=abcdefghijk",
                            "rewrite_complete": True,
                        }),
                        encoding="utf-8",
                    )
                if any(str(part).endswith("run.sh") for part in cmd):
                    refresh_lock_fds.append(inherited_writer_fd)
                return SimpleNamespace(returncode=0, stdout="ok", stderr="")

            ingest_worker._run = fake_run
            with patch.object(
                deploy_guard, "APP_ROOT", deploy_guard.PRODUCTION_ROOT
            ), patch.object(deploy_guard, "STATE_DIR", state):
                ingest_worker.main(job["job_id"])

            assert lock_observations == ["held", "held"], lock_observations
            assert len(refresh_lock_fds) == 1
            assert type(refresh_lock_fds[0]) is int
            assert refresh_lock_fds[0] >= 0
            assert jobs.get_job(job["job_id"])["status"] == "done"
    finally:
        ingest_worker._run = old_run
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ worker holds one production writer lock across fetch and refresh")


def test_ingest_route_hands_its_locked_fd_to_the_worker_without_a_gap():
    """The child duplicate must keep the OFD flock after the request returns."""
    from app import app

    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    child_fd = None
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = root / "state"
            state.mkdir()
            (state / "write.lock").touch()
            jobs.JOBS_PATH = root / "jobs.json"
            jobs.ARCHIVE_ROOT = root / "archive"
            jobs.ARCHIVE_ROOT.mkdir()
            app.config.update(
                TESTING=True,
                SECRET_KEY="test-secret",
                BLOG_ADMIN_PASSWORD="test-password",
            )
            client = app.test_client()
            with client.session_transaction() as session:
                session["daily_admin"] = True
                session["admin_csrf"] = "known-token"

            def capture_worker_handoff(cmd, **kwargs):
                nonlocal child_fd
                inherited = kwargs["pass_fds"]
                assert len(inherited) == 1
                writer_fd = inherited[0]
                assert kwargs["env"]["NOISEFILTER_LOCK_HELD"] == "1"
                assert kwargs["env"]["NOISEFILTER_LOCK_FD"] == str(writer_fd)
                assert os.fstat(writer_fd)
                child_fd = os.dup(writer_fd)
                return SimpleNamespace(pid=12345)

            with patch.object(
                deploy_guard, "APP_ROOT", deploy_guard.PRODUCTION_ROOT
            ), patch.object(deploy_guard, "STATE_DIR", state), patch(
                "ingest_jobs.subprocess.Popen", side_effect=capture_worker_handoff
            ):
                response = client.post(
                    "/ingest",
                    headers={"X-CSRF-Token": "known-token"},
                    json={
                        "url": "https://www.youtube.com/watch?v=abcdefghijk",
                        "title": "视频",
                    },
                )

            assert response.status_code == 200, response.get_data(as_text=True)
            assert child_fd is not None
            try:
                with deploy_guard.production_writer_lock(
                    app_root=deploy_guard.PRODUCTION_ROOT,
                    state_dir=state,
                ):
                    raise AssertionError("request return released the child flock")
            except deploy_guard.WriterUnavailable:
                pass

            os.close(child_fd)
            child_fd = None
            with deploy_guard.production_writer_lock(
                app_root=deploy_guard.PRODUCTION_ROOT,
                state_dir=state,
            ):
                pass
    finally:
        if child_fd is not None:
            os.close(child_fd)
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ /ingest hands the request flock to its worker without a gap")


def test_failed_worker_launch_releases_the_request_writer_lock():
    from app import app

    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = root / "state"
            state.mkdir()
            (state / "write.lock").touch()
            jobs.JOBS_PATH = root / "jobs.json"
            jobs.ARCHIVE_ROOT = root / "archive"
            jobs.ARCHIVE_ROOT.mkdir()
            app.config.update(
                TESTING=True,
                SECRET_KEY="test-secret",
                BLOG_ADMIN_PASSWORD="test-password",
            )
            client = app.test_client()
            with client.session_transaction() as session:
                session["daily_admin"] = True
                session["admin_csrf"] = "known-token"

            with patch.object(
                deploy_guard, "APP_ROOT", deploy_guard.PRODUCTION_ROOT
            ), patch.object(deploy_guard, "STATE_DIR", state), patch(
                "ingest_jobs.subprocess.Popen",
                side_effect=OSError("cannot launch worker"),
            ):
                try:
                    client.post(
                        "/ingest",
                        headers={"X-CSRF-Token": "known-token"},
                        json={
                            "url": "https://www.youtube.com/watch?v=abcdefghijk",
                            "title": "视频",
                        },
                    )
                    raise AssertionError("Popen failure was swallowed")
                except OSError as exc:
                    assert "cannot launch worker" in str(exc)

            with deploy_guard.production_writer_lock(
                app_root=deploy_guard.PRODUCTION_ROOT,
                state_dir=state,
            ):
                pass
    finally:
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ failed worker launch releases the request writer lock")


def test_worker_refuses_maintenance_before_mutating_job_state():
    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    old_run = ingest_worker._run
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state = root / "state"
            state.mkdir()
            (state / "write.lock").touch()
            (state / "maintenance").touch()
            jobs.JOBS_PATH = root / "jobs.json"
            jobs.ARCHIVE_ROOT = root / "archive"
            jobs.ARCHIVE_ROOT.mkdir()
            job = jobs.start_job(
                "https://www.youtube.com/watch?v=abcdefghijk",
                "视频",
                launch=False,
            )
            before = jobs.JOBS_PATH.read_bytes()
            commands = []

            def fake_run(cmd, *, inherited_writer_fd=None):
                commands.append(cmd)
                return SimpleNamespace(returncode=0, stdout="ok", stderr="")

            ingest_worker._run = fake_run
            with patch.object(
                deploy_guard, "APP_ROOT", deploy_guard.PRODUCTION_ROOT
            ), patch.object(deploy_guard, "STATE_DIR", state):
                try:
                    ingest_worker.main(job["job_id"])
                except deploy_guard.WriterUnavailable:
                    pass

            assert commands == []
            assert jobs.JOBS_PATH.read_bytes() == before
    finally:
        ingest_worker._run = old_run
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ maintenance rejects worker before any job or archive mutation")


def test_subprocess_receives_the_workers_existing_writer_lock():
    completed = SimpleNamespace(returncode=0, stdout="ok", stderr="")
    with patch("ingest_worker.subprocess.run", return_value=completed) as run:
        result = ingest_worker._run(
            ["bash", str(ingest_worker.ROOT / "run.sh"), "refresh"],
            inherited_writer_fd=17,
        )

    assert result is completed
    kwargs = run.call_args.kwargs
    assert kwargs["pass_fds"] == (17,)
    assert kwargs["env"]["NOISEFILTER_LOCK_HELD"] == "1"
    assert kwargs["env"]["NOISEFILTER_LOCK_FD"] == "17"
    print("✓ refresh subprocess inherits the worker's existing writer lock")


def test_run_sh_accepts_an_inherited_writer_lock_on_a_dynamic_fd():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        state = root / "state"
        state.mkdir()
        lock_path = state / "write.lock"
        lock_path.touch()
        (state / "maintenance").touch()
        copied_run = root / "run.sh"
        source = (ingest_worker.ROOT / "run.sh").read_text(encoding="utf-8")
        assert "NOISEFILTER_LOCK_FD" in source
        assert "os.fstat" in source
        assert 'flock -n "$NOISEFILTER_LOCK_FD"' in source
        source = source.replace(
            'if [ -n "${NOISEFILTER_LOCK_HELD:-}" ]; then',
            'if [ -n "${NOISEFILTER_LOCK_HELD:-}" ]; then\n    exec 9>&-',
        )
        copied_run.write_text(
            source.replace(
                'DEPLOY_STATE_DIR="/var/lib/noisefilter"',
                f'DEPLOY_STATE_DIR="{state}"',
            ),
            encoding="utf-8",
        )
        copied_run.chmod(0o755)
        environment = os.environ.copy()
        bin_dir = root / "bin"
        bin_dir.mkdir()
        fake_flock = bin_dir / "flock"
        fake_flock.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        fake_flock.chmod(0o755)
        environment["PATH"] = f"{bin_dir}:{environment.get('PATH', '')}"

        with lock_path.open("a+") as held:
            fcntl.flock(held.fileno(), fcntl.LOCK_EX)
            inherited_fd = 17
            os.dup2(held.fileno(), inherited_fd, inheritable=True)
            environment["NOISEFILTER_LOCK_HELD"] = "1"
            environment["NOISEFILTER_LOCK_FD"] = str(inherited_fd)
            try:
                result = subprocess.run(
                    [copied_run, "help"],
                    capture_output=True,
                    text=True,
                    env=environment,
                    pass_fds=(inherited_fd,),
                    check=False,
                )
            finally:
                os.close(inherited_fd)

        assert result.returncode == 0, result.stderr
        assert "用法" in result.stdout

        wrong_path = root / "wrong.lock"
        wrong_path.touch()
        with wrong_path.open("a+") as wrong:
            os.dup2(wrong.fileno(), inherited_fd, inheritable=True)
            try:
                wrong_result = subprocess.run(
                    [copied_run, "help"],
                    capture_output=True,
                    text=True,
                    env=environment,
                    pass_fds=(inherited_fd,),
                    check=False,
                )
            finally:
                os.close(inherited_fd)
        assert wrong_result.returncode == 75

        with lock_path.open("a+") as unlocked:
            os.dup2(unlocked.fileno(), inherited_fd, inheritable=True)
            try:
                unlocked_result = subprocess.run(
                    [copied_run, "help"],
                    capture_output=True,
                    text=True,
                    env=environment,
                    pass_fds=(inherited_fd,),
                    check=False,
                )
            finally:
                os.close(inherited_fd)
        assert unlocked_result.returncode == 75

        fresh = subprocess.run(
            [copied_run, "help"],
            capture_output=True,
            text=True,
            env={
                key: value
                for key, value in environment.items()
                if key not in {"NOISEFILTER_LOCK_HELD", "NOISEFILTER_LOCK_FD"}
            },
            check=False,
        )
        assert fresh.returncode == 75
    print("✓ run.sh accepts the inherited writer lock's dynamic fd")


if __name__ == "__main__":
    tests = [
        value for name, value in sorted(globals().copy().items())
        if name.startswith("test_") and callable(value)
    ]
    for test in tests:
        test()
    print("\n全部通过 ✅")
