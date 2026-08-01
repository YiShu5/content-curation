"""Background ingest worker.

Run: blog/.venv/bin/python blog/ingest_worker.py yt:VIDEO_ID
"""

import os
import signal
import subprocess
import sys
from pathlib import Path

import deploy_guard
import ingest_jobs as jobs


ROOT = Path(__file__).parent.parent


def _run(cmd, *, inherited_writer_fd=None, timeout=1800):
    options = {
        "cwd": str(ROOT),
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "start_new_session": True,
    }
    if type(inherited_writer_fd) is int:
        environment = os.environ.copy()
        environment["NOISEFILTER_LOCK_HELD"] = "1"
        environment["NOISEFILTER_LOCK_FD"] = str(inherited_writer_fd)
        options["env"] = environment
        options["pass_fds"] = (inherited_writer_fd,)
    process = subprocess.Popen(cmd, **options)
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        stdout, stderr = process.communicate()
        raise subprocess.TimeoutExpired(
            cmd=cmd,
            timeout=timeout,
            output=stdout,
            stderr=stderr,
        )
    return subprocess.CompletedProcess(
        cmd,
        process.returncode,
        stdout=stdout,
        stderr=stderr,
    )


def main(job_id):
    with deploy_guard.worker_writer_lock() as writer_fd:
        job = jobs.get_job(job_id)
        if not job:
            raise SystemExit(f"missing job: {job_id}")
        url = job.get("url") or ""
        jobs.update_job(job_id, status="running", message="正在抓取和改写")
        try:
            run_pipeline(job_id, url, writer_fd=writer_fd)
        except Exception as e:
            # 未捕获异常（TimeoutExpired/FileNotFoundError 等）会让 job 永卡
            # running，且 start_job 会把后续重试挡回这个僵尸 job——必须置 failed。
            jobs.update_job(job_id, status="failed",
                            message=(f"入库异常：{type(e).__name__}: {e}")[:500],
                            return_code=-1)


def run_pipeline(job_id, url, *, writer_fd=False):
    fetch_cmd = [str(ROOT / ".venv" / "bin" / "python"), str(ROOT / "scripts" / "fetch.py"), "--url", url]
    if type(writer_fd) is int:
        fetch = _run(fetch_cmd, inherited_writer_fd=writer_fd)
    else:
        fetch = _run(fetch_cmd)
    if fetch.returncode != 0:
        detail = ((fetch.stderr or "") + "\n" + (fetch.stdout or "")).strip()[-500:]
        jobs.update_job(job_id, status="failed", message=f"入库失败：{detail}", return_code=fetch.returncode)
        return
    archive = jobs.find_existing_archive(url)
    if not archive:
        detail = ((fetch.stderr or "") + "\n" + (fetch.stdout or "")).strip()[-300:]
        message = "入库失败：抓取完成但未找到可用归档。"
        if detail:
            message = f"{message} {detail}"
        jobs.update_job(job_id, status="failed", message=message, archive_dir="", return_code=fetch.returncode)
        return
    refresh_cmd = ["bash", str(ROOT / "run.sh"), "refresh"]
    if type(writer_fd) is int:
        refresh = _run(refresh_cmd, inherited_writer_fd=writer_fd)
    else:
        refresh = _run(refresh_cmd)
    if refresh.returncode != 0:
        detail = ((refresh.stderr or "") + "\n" + (refresh.stdout or "")).strip()[-500:]
        jobs.update_job(job_id, status="failed", message=f"刷新失败：{detail}", return_code=refresh.returncode)
        return
    archive = jobs.find_existing_archive(url) or archive
    jobs.update_job(job_id, status="done", message="已加入深度库", archive_dir=archive,
                    record_id=jobs.archive_record_id(archive) or jobs.video_id_from_key(job_id),
                    return_code=0)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: ingest_worker.py <job_id>")
    main(sys.argv[1])
