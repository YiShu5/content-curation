"""Local ingest job state for adding YouTube videos to the deep library."""

import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import deploy_guard


ROOT = Path(__file__).parent.parent
DATA_DIR = Path(__file__).parent / "data"
JOBS_PATH = DATA_DIR / "ingest_jobs.json"
ARCHIVE_ROOT = ROOT / "archive"
YOUTUBE_RE = re.compile(r'^https://(www\.)?(youtube\.com/watch\?v=|youtu\.be/)([A-Za-z0-9_-]{11})')
VALID_STATUSES = {"queued", "running", "done", "exists", "failed"}


def now_str():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def content_key(url):
    match = re.search(r'(?:youtu\.be/|[?&]v=)([A-Za-z0-9_-]{11})', str(url or ""))
    return "yt:" + match.group(1) if match else ""


def video_id_from_key(job_id):
    return job_id[3:] if str(job_id or "").startswith("yt:") else ""


def load_jobs():
    if not JOBS_PATH.exists():
        return {}
    try:
        return json.loads(JOBS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


@contextmanager
def job_state_lock():
    """Serialize the jobs file's complete read-modify-write transaction."""
    jobs_dir = JOBS_PATH.parent
    jobs_dir.mkdir(parents=True, exist_ok=True)
    lock_path = jobs_dir / f".{JOBS_PATH.name}.lock"
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(lock_path, flags, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def _try_acquire_launch_lock(job_id):
    """Own one ingest attempt until its worker process (and inherited fd) exits.

    Returning ``None`` means another live launcher/worker still owns the job.
    The lock is independent from the JSON transaction lock so a process killed
    after persisting ``queued`` cannot leave an unrecoverable tombstone.
    """
    lock_dir = JOBS_PATH.parent / ".ingest-launch-locks"
    lock_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    digest = hashlib.sha256(str(job_id).encode("utf-8")).hexdigest()
    lock_path = lock_dir / f"{digest}.lock"
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(lock_path, flags, 0o600)
    try:
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_nlink != 1
            or metadata.st_uid != os.geteuid()
        ):
            raise PermissionError("unsafe ingest launch lock")
        os.fchmod(descriptor, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(descriptor)
            return None
        return descriptor
    except Exception:
        os.close(descriptor)
        raise


def save_jobs(jobs):
    JOBS_PATH.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        prefix=f".{JOBS_PATH.name}.",
        suffix=".tmp",
        dir=JOBS_PATH.parent,
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            descriptor = None
            handle.write(json.dumps(jobs, ensure_ascii=False, indent=2))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, JOBS_PATH)
    finally:
        if descriptor is not None:
            os.close(descriptor)
        temp_path.unlink(missing_ok=True)


def get_job(job_id):
    return load_jobs().get(str(job_id or ""))


def _update_job_unlocked(jobs, job_id, **patch):
    job = dict(jobs.get(job_id) or {"job_id": job_id, "created_at": now_str()})
    job.update(patch)
    job["updated_at"] = now_str()
    jobs[job_id] = job
    return job


def update_job(job_id, **patch):
    with job_state_lock():
        jobs = load_jobs()
        job = _update_job_unlocked(jobs, job_id, **patch)
        save_jobs(jobs)
    return job


def archive_record_id(archive_dir):
    """从归档目录的 metadata.json 读记录 id（/article/<id> 的主键）。
    metadata 缺失/损坏时返回空串，由调用方决定兜底。"""
    try:
        meta = json.loads((Path(archive_dir) / "metadata.json").read_text(encoding="utf-8"))
        return str(meta.get("id") or "")
    except Exception:
        return ""


def find_existing_archive(url):
    key = content_key(url)
    if not key or not ARCHIVE_ROOT.exists():
        return ""
    video_id = video_id_from_key(key)
    for mp in ARCHIVE_ROOT.glob("*/metadata.json"):
        try:
            meta = json.loads(mp.read_text(encoding="utf-8"))
        except Exception:
            continue
        matches_archive = meta.get("id") == video_id or content_key(meta.get("url") or "") == key
        if matches_archive and meta.get("rewrite_complete") is True:
            return str(mp.parent)
    return ""


def launch_worker(job_id, *, launch_fd=None):
    options = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    inherited_fds = []
    environment = None
    writer_fd = deploy_guard.current_writer_fd()
    if type(writer_fd) is int:
        environment = os.environ.copy()
        environment["NOISEFILTER_LOCK_HELD"] = "1"
        environment["NOISEFILTER_LOCK_FD"] = str(writer_fd)
        inherited_fds.append(writer_fd)
    if type(launch_fd) is int:
        environment = environment or os.environ.copy()
        environment["NOISEFILTER_INGEST_LOCK_FD"] = str(launch_fd)
        inherited_fds.append(launch_fd)
    if environment is not None:
        options["env"] = environment
    if inherited_fds:
        options["pass_fds"] = tuple(dict.fromkeys(inherited_fds))
    subprocess.Popen(
        [str(Path(__file__).parent / ".venv" / "bin" / "python"), str(Path(__file__).parent / "ingest_worker.py"), job_id],
        **options,
    )


def start_job(url, title="", launch=True):
    if not YOUTUBE_RE.match(str(url or "")):
        return {"status": "bad_url", "message": "只支持 YouTube 视频链接"}
    job_id = content_key(url)
    existing_archive = find_existing_archive(url)
    if existing_archive:
        return update_job(
            job_id,
            url=url,
            title=title,
            status="exists",
            message="已在深度库",
            archive_dir=existing_archive,
            record_id=archive_record_id(existing_archive) or video_id_from_key(job_id),
            return_code=0,
        )
    with job_state_lock():
        all_jobs = load_jobs()
        current = all_jobs.get(job_id)
        if current and current.get("status") in {"queued", "running"} and not launch:
            return current
        launch_fd = _try_acquire_launch_lock(job_id) if launch else None
        if launch and launch_fd is None:
            if current:
                return current
            return {
                "job_id": job_id,
                "url": url,
                "title": title,
                "status": "queued",
                "message": "已提交",
            }
        job = _update_job_unlocked(
            all_jobs,
            job_id,
            url=url,
            title=title,
            status="queued",
            message="已提交",
            archive_dir="",
            record_id="",  # 清掉历史 done 残留，防止失败态透传旧链接
            return_code=None,
        )
        save_jobs(all_jobs)
        if launch:
            try:
                launch_worker(job_id, launch_fd=launch_fd)
            except Exception as exc:
                _update_job_unlocked(
                    all_jobs,
                    job_id,
                    status="failed",
                    message=(
                        f"启动入库任务失败：{type(exc).__name__}: {exc}"
                    )[:500],
                    return_code=-1,
                )
                save_jobs(all_jobs)
                raise
            finally:
                os.close(launch_fd)
        return job
