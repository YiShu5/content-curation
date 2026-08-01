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
import time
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


def test_atomic_job_save_never_exposes_partial_json_to_readers():
    old_jobs_path = jobs.JOBS_PATH
    replace_ready = threading.Event()
    allow_replace = threading.Event()
    stop_readers = threading.Event()
    invalid_reads = []
    writer_errors = []
    try:
        with tempfile.TemporaryDirectory() as td:
            jobs.JOBS_PATH = Path(td) / "jobs.json"
            old_snapshot = {
                "yt:abcdefghijk": {
                    "job_id": "yt:abcdefghijk",
                    "status": "running",
                    "payload": "old" * 1000,
                }
            }
            new_snapshot = {
                "yt:abcdefghijk": {
                    "job_id": "yt:abcdefghijk",
                    "status": "done",
                    "payload": "new" * 1000,
                }
            }
            jobs.JOBS_PATH.write_text(
                json.dumps(old_snapshot, ensure_ascii=False), encoding="utf-8"
            )
            real_replace = os.replace

            def paused_replace(source, destination):
                assert Path(source).parent == jobs.JOBS_PATH.parent
                assert Path(destination) == jobs.JOBS_PATH
                replace_ready.set()
                assert allow_replace.wait(timeout=3)
                return real_replace(source, destination)

            def writer():
                try:
                    jobs.save_jobs(new_snapshot)
                except Exception as exc:
                    writer_errors.append(exc)

            def reader():
                while not stop_readers.is_set():
                    loaded = jobs.load_jobs()
                    job = jobs.get_job("yt:abcdefghijk")
                    if loaded != old_snapshot or job != old_snapshot["yt:abcdefghijk"]:
                        invalid_reads.append((loaded, job))
                        stop_readers.set()

            with patch("ingest_jobs.os.replace", side_effect=paused_replace):
                writer_thread = threading.Thread(target=writer)
                writer_thread.start()
                assert replace_ready.wait(timeout=1), "save_jobs did not use os.replace"
                readers = [threading.Thread(target=reader) for _ in range(3)]
                for thread in readers:
                    thread.start()
                time.sleep(0.15)
                stop_readers.set()
                for thread in readers:
                    thread.join(timeout=2)
                assert invalid_reads == [], invalid_reads[:1]
                allow_replace.set()
                writer_thread.join(timeout=3)

            assert not writer_thread.is_alive()
            assert writer_errors == []
            assert jobs.load_jobs() == new_snapshot
    finally:
        allow_replace.set()
        stop_readers.set()
        jobs.JOBS_PATH = old_jobs_path
    print("✓ readers only observe complete job-state snapshots")


def test_atomic_job_save_cleans_temporary_file_when_replace_fails():
    old_jobs_path = jobs.JOBS_PATH
    replacement_source = []
    try:
        with tempfile.TemporaryDirectory() as td:
            jobs.JOBS_PATH = Path(td) / "jobs.json"
            original = {"yt:abcdefghijk": {"status": "running"}}
            jobs.JOBS_PATH.write_text(json.dumps(original), encoding="utf-8")

            def fail_replace(source, destination):
                replacement_source.append(Path(source))
                assert Path(source).parent == jobs.JOBS_PATH.parent
                assert Path(destination) == jobs.JOBS_PATH
                raise OSError("replace failed")

            with patch("ingest_jobs.os.replace", side_effect=fail_replace):
                try:
                    jobs.save_jobs({"yt:abcdefghijk": {"status": "done"}})
                    raise AssertionError("replace failure was swallowed")
                except OSError as exc:
                    assert "replace failed" in str(exc)

            assert len(replacement_source) == 1
            assert not replacement_source[0].exists()
            assert jobs.load_jobs() == original
    finally:
        jobs.JOBS_PATH = old_jobs_path
    print("✓ failed atomic save removes its temporary file")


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
            fetch_lock_fds = []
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
                    fetch_lock_fds.append(inherited_writer_fd)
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
            assert len(fetch_lock_fds) == 1
            assert type(fetch_lock_fds[0]) is int
            assert fetch_lock_fds[0] >= 0
            assert len(refresh_lock_fds) == 1
            assert type(refresh_lock_fds[0]) is int
            assert refresh_lock_fds[0] >= 0
            assert jobs.get_job(job["job_id"])["status"] == "done"
    finally:
        ingest_worker._run = old_run
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ worker holds one production writer lock across fetch and refresh")


def test_fetch_keeps_the_writer_lock_if_its_worker_is_sigkilled():
    """The real fetch descendant must own the same OFD until it exits."""
    worker = None
    fetch_pid = None
    writer_fd = None
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        state = root / "state"
        state.mkdir()
        lock_path = state / "write.lock"
        lock_path.touch()
        jobs_path = root / "jobs.json"
        archive_root = root / "archive"
        archive_root.mkdir()
        fetch_pid_path = root / "fetch.pid"

        python_path = root / ".venv" / "bin" / "python"
        python_path.parent.mkdir(parents=True)
        python_path.symlink_to(sys.executable)
        scripts_dir = root / "scripts"
        scripts_dir.mkdir()
        (scripts_dir / "fetch.py").write_text(
            """import os
import time
from pathlib import Path

Path(os.environ["FETCH_PID_PATH"]).write_text(str(os.getpid()), encoding="utf-8")
time.sleep(1.5)
""",
            encoding="utf-8",
        )
        jobs_path.write_text(
            json.dumps({
                "yt:abcdefghijk": {
                    "job_id": "yt:abcdefghijk",
                    "url": "https://www.youtube.com/watch?v=abcdefghijk",
                    "status": "queued",
                }
            }),
            encoding="utf-8",
        )

        worker_code = "\n".join([
            "import sys",
            "from pathlib import Path",
            f"sys.path.insert(0, {str(Path(__file__).parent)!r})",
            "import deploy_guard",
            "import ingest_jobs as jobs",
            "import ingest_worker",
            "deploy_guard.APP_ROOT = deploy_guard.PRODUCTION_ROOT",
            f"deploy_guard.STATE_DIR = Path({str(state)!r})",
            f"jobs.JOBS_PATH = Path({str(jobs_path)!r})",
            f"jobs.ARCHIVE_ROOT = Path({str(archive_root)!r})",
            f"ingest_worker.ROOT = Path({str(root)!r})",
            "ingest_worker.main('yt:abcdefghijk')",
        ])
        environment = os.environ.copy()
        environment["FETCH_PID_PATH"] = str(fetch_pid_path)
        writer_fd = os.open(lock_path, os.O_RDWR)
        fcntl.flock(writer_fd, fcntl.LOCK_EX)
        environment["NOISEFILTER_LOCK_HELD"] = "1"
        environment["NOISEFILTER_LOCK_FD"] = str(writer_fd)

        try:
            worker = subprocess.Popen(
                [sys.executable, "-c", worker_code],
                env=environment,
                pass_fds=(writer_fd,),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
            )
            # Only close our duplicate: worker/fetch must keep the shared OFD.
            os.close(writer_fd)
            writer_fd = None

            deadline = time.monotonic() + 4
            while not fetch_pid_path.exists() and time.monotonic() < deadline:
                if worker.poll() is not None:
                    raise AssertionError(
                        f"worker exited before fetch started: {worker.stderr.read()}"
                    )
                time.sleep(0.02)
            assert fetch_pid_path.exists(), "fetch descendant did not start"
            fetch_pid = int(fetch_pid_path.read_text(encoding="utf-8"))

            worker.kill()
            worker.wait(timeout=3)
            os.kill(fetch_pid, 0)

            try:
                with deploy_guard.production_writer_lock(
                    app_root=deploy_guard.PRODUCTION_ROOT,
                    state_dir=state,
                ):
                    raise AssertionError(
                        "worker SIGKILL released the lock while fetch was alive"
                    )
            except deploy_guard.WriterUnavailable:
                pass

            deadline = time.monotonic() + 4
            while True:
                try:
                    with deploy_guard.production_writer_lock(
                        app_root=deploy_guard.PRODUCTION_ROOT,
                        state_dir=state,
                    ):
                        fetch_pid = None
                        break
                except deploy_guard.WriterUnavailable:
                    if time.monotonic() >= deadline:
                        raise AssertionError("fetch exit did not release writer lock")
                    time.sleep(0.05)
        finally:
            if writer_fd is not None:
                os.close(writer_fd)
            if worker is not None and worker.poll() is None:
                worker.kill()
                worker.wait(timeout=3)
            if worker is not None and worker.stderr is not None:
                worker.stderr.close()
            if fetch_pid is not None:
                try:
                    os.kill(fetch_pid, 9)
                except ProcessLookupError:
                    pass
    print("✓ fetch descendant retains writer lock across worker SIGKILL")


def test_ingest_route_hands_its_locked_fd_to_the_worker_without_a_gap():
    """The child duplicate must keep the OFD flock after the request returns."""
    from app import app

    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    child_fd = None
    child_launch_fd = None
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
                nonlocal child_fd, child_launch_fd
                inherited = kwargs["pass_fds"]
                assert len(inherited) == 2
                writer_fd = int(kwargs["env"]["NOISEFILTER_LOCK_FD"])
                launch_fd = int(kwargs["env"]["NOISEFILTER_INGEST_LOCK_FD"])
                assert set(inherited) == {writer_fd, launch_fd}
                assert kwargs["env"]["NOISEFILTER_LOCK_HELD"] == "1"
                assert kwargs["env"]["NOISEFILTER_LOCK_FD"] == str(writer_fd)
                assert os.fstat(writer_fd)
                assert os.fstat(launch_fd)
                child_fd = os.dup(writer_fd)
                child_launch_fd = os.dup(launch_fd)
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
            os.close(child_launch_fd)
            child_launch_fd = None
            with deploy_guard.production_writer_lock(
                app_root=deploy_guard.PRODUCTION_ROOT,
                state_dir=state,
            ):
                pass
    finally:
        if child_fd is not None:
            os.close(child_fd)
        if child_launch_fd is not None:
            os.close(child_launch_fd)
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


def test_failed_worker_launch_marks_failed_and_can_be_retried():
    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jobs.JOBS_PATH = root / "jobs.json"
            jobs.ARCHIVE_ROOT = root / "archive"
            jobs.ARCHIVE_ROOT.mkdir()
            launched = SimpleNamespace(pid=12345)

            with patch(
                "ingest_jobs.subprocess.Popen",
                side_effect=[OSError("cannot launch worker"), launched],
            ) as popen:
                try:
                    jobs.start_job(
                        "https://www.youtube.com/watch?v=abcdefghijk",
                        "视频",
                    )
                    raise AssertionError("Popen failure was swallowed")
                except OSError as exc:
                    assert "cannot launch worker" in str(exc)

                failed = jobs.get_job("yt:abcdefghijk")
                assert failed["status"] == "failed", failed
                assert failed["return_code"] == -1, failed
                assert "cannot launch worker" in failed["message"], failed

                retried = jobs.start_job(
                    "https://www.youtube.com/watch?v=abcdefghijk",
                    "视频",
                )

            assert retried["status"] == "queued", retried
            assert popen.call_count == 2
    finally:
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ failed launch is durable and the same job can be retried")


def test_crash_after_queue_before_worker_launch_can_be_retried():
    """A dead launcher must not leave a durable queued tombstone."""
    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    launcher = None
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jobs_path = root / "jobs.json"
            archive_root = root / "archive"
            archive_root.mkdir()
            ready_path = root / "queued.ready"
            script = "\n".join(
                [
                    "import sys, time",
                    "from pathlib import Path",
                    f"sys.path.insert(0, {str(Path(__file__).parent)!r})",
                    "import ingest_jobs as jobs",
                    f"jobs.JOBS_PATH = Path({str(jobs_path)!r})",
                    f"jobs.ARCHIVE_ROOT = Path({str(archive_root)!r})",
                    "def pause_before_popen(job_id, **kwargs):",
                    f"    Path({str(ready_path)!r}).write_text('queued', encoding='utf-8')",
                    "    time.sleep(60)",
                    "jobs.launch_worker = pause_before_popen",
                    "jobs.start_job('https://www.youtube.com/watch?v=abcdefghijk', '视频')",
                ]
            )
            launcher = subprocess.Popen(
                [sys.executable, "-c", script],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
            )
            deadline = time.monotonic() + 5
            while not ready_path.exists() and time.monotonic() < deadline:
                if launcher.poll() is not None:
                    break
                time.sleep(0.02)
            assert ready_path.exists(), (
                launcher.stderr.read() if launcher.poll() is not None else
                "launcher did not reach the pre-Popen window"
            )

            launcher.kill()
            launcher.wait(timeout=3)
            if launcher.stderr is not None:
                launcher.stderr.close()
            launcher = None

            jobs.JOBS_PATH = jobs_path
            jobs.ARCHIVE_ROOT = archive_root
            with patch.object(jobs, "launch_worker") as launch_worker:
                retried = jobs.start_job(
                    "https://www.youtube.com/watch?v=abcdefghijk",
                    "视频",
                )

            assert retried["status"] == "queued", retried
            assert launch_worker.call_count == 1
    finally:
        if launcher is not None:
            launcher.kill()
            launcher.wait(timeout=3)
            if launcher.stderr is not None:
                launcher.stderr.close()
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ a crashed pre-Popen launcher can be retried")


def test_concurrent_starts_for_the_same_url_launch_only_one_worker():
    old_jobs_path = jobs.JOBS_PATH
    old_archive_root = jobs.ARCHIVE_ROOT
    original_get_job = jobs.get_job
    simultaneous_check = threading.Barrier(2)
    results = []
    errors = []
    held_launch_fds = []
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            jobs.JOBS_PATH = root / "jobs.json"
            jobs.ARCHIVE_ROOT = root / "archive"
            jobs.ARCHIVE_ROOT.mkdir()

            def race_get_job(job_id):
                simultaneous_check.wait(timeout=3)
                return original_get_job(job_id)

            def start():
                try:
                    results.append(jobs.start_job(
                        "https://www.youtube.com/watch?v=abcdefghijk",
                        "视频",
                    ))
                except Exception as exc:
                    errors.append(exc)

            def hold_launch_lock(job_id, *, launch_fd=None):
                assert launch_fd is not None
                held_launch_fds.append(os.dup(launch_fd))

            with patch.object(jobs, "get_job", side_effect=race_get_job), patch.object(
                jobs, "launch_worker", side_effect=hold_launch_lock
            ) as launch_worker:
                threads = [threading.Thread(target=start) for _ in range(2)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=4)

            assert all(not thread.is_alive() for thread in threads)
            assert errors == []
            assert len(results) == 2
            assert all(result["status"] == "queued" for result in results)
            assert launch_worker.call_count == 1
    finally:
        for descriptor in held_launch_fds:
            os.close(descriptor)
        jobs.get_job = original_get_job
        jobs.ARCHIVE_ROOT = old_archive_root
        jobs.JOBS_PATH = old_jobs_path
    print("✓ concurrent starts launch exactly one worker")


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
    process = SimpleNamespace(
        pid=12345,
        returncode=0,
        communicate=lambda timeout=None: ("ok", ""),
    )
    with patch("ingest_worker.subprocess.Popen", return_value=process) as popen:
        result = ingest_worker._run(
            ["bash", str(ingest_worker.ROOT / "run.sh"), "refresh"],
            inherited_writer_fd=17,
        )

    assert result.returncode == 0
    assert result.stdout == "ok"
    kwargs = popen.call_args.kwargs
    assert kwargs["pass_fds"] == (17,)
    assert kwargs["env"]["NOISEFILTER_LOCK_HELD"] == "1"
    assert kwargs["env"]["NOISEFILTER_LOCK_FD"] == "17"
    assert kwargs["start_new_session"] is True
    print("✓ refresh subprocess inherits the worker's existing writer lock")


def test_worker_timeout_terminates_the_entire_subprocess_group():
    grandchild_pid = None
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        pid_path = root / "grandchild.pid"
        escaped_path = root / "grandchild-escaped"
        grandchild_code = (
            "import os, time; "
            f"open({str(pid_path)!r}, 'w').write(str(os.getpid())); "
            "time.sleep(0.7); "
            f"open({str(escaped_path)!r}, 'w').write('escaped'); "
            "time.sleep(10)"
        )
        parent_code = (
            "import subprocess, sys, time; "
            f"subprocess.Popen([sys.executable, '-c', {grandchild_code!r}], "
            "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); "
            "time.sleep(10)"
        )
        try:
            try:
                ingest_worker._run(
                    [sys.executable, "-c", parent_code], timeout=0.2
                )
                raise AssertionError("timed out process returned normally")
            except subprocess.TimeoutExpired:
                pass

            deadline = time.monotonic() + 1
            while not pid_path.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            if pid_path.exists():
                grandchild_pid = int(pid_path.read_text(encoding="utf-8"))
            time.sleep(0.8)
            assert not escaped_path.exists(), "grandchild survived the worker timeout"
        finally:
            if grandchild_pid is not None:
                try:
                    os.kill(grandchild_pid, 9)
                except ProcessLookupError:
                    pass
    print("✓ worker timeout kills the complete subprocess group")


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
