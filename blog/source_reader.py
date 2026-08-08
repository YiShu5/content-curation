"""原文读取与缓存：Trafilatura 主路径，Jina Reader 兜底。

Jina Reader 路由改编自 Agent-Reach 的 ``channels/web.py``：
https://github.com/Panniantong/Agent-Reach/blob/e825f6740d24c6c315c3b0dc41907e6c87ff39a5/agent_reach/channels/web.py

Agent-Reach 的 MIT 许可说明见项目根目录 THIRD_PARTY_NOTICES.md。
Trafilatura 为 Apache-2.0 依赖：https://github.com/adbar/trafilatura
"""

import hashlib
import ipaddress
import json
import socket
import threading
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from urllib3 import Timeout
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool


DATA_DIR = Path(__file__).parent / "data" / "source_cache"
CACHE_TTL = 7 * 86400
MIN_TEXT_CHARS = 240
MAX_TEXT_CHARS = 6000
MAX_VERIFICATION_TEXT_CHARS = 100_000
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
MAX_TRAFILATURA_INPUT_BYTES = 64 * 1024
SOURCE_READ_DEADLINE_SECONDS = 30
MAX_BACKGROUND_DEADLINE_WORKERS = 6
_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
)
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_MAX_REDIRECTS = 5
_DEADLINE_WORKER_SLOTS = threading.BoundedSemaphore(
    MAX_BACKGROUND_DEADLINE_WORKERS
)


class UnsafeTargetError(ValueError):
    """原文目标不是可安全访问的公网 HTTP(S) 地址。"""


class SourceReadDeadlineError(TimeoutError):
    """整条原文读取链超过总墙钟时限。"""


class LocalExtractionLimitError(ValueError):
    """本地正文提取输入超过安全上限。"""


class _BufferedResponse:
    """urllib3 流式响应的有界内存快照。"""

    def __init__(self, status_code, headers, body):
        self.status_code = int(status_code)
        self.headers = dict(headers or {})
        self.content = bytes(body)
        self.text = self.content.decode("utf-8", errors="replace")

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def close(self):
        return None


def _is_public_ip(ip):
    if (
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or getattr(ip, "is_site_local", False)
    ):
        return False
    embedded = [
        getattr(ip, "ipv4_mapped", None),
        getattr(ip, "sixtofour", None),
    ]
    teredo = getattr(ip, "teredo", None)
    if teredo:
        embedded.extend(teredo)
    return all(
        nested is None or (
            nested.is_global and not nested.is_multicast and not nested.is_reserved
        )
        for nested in embedded
    )


def _remaining_seconds(deadline):
    remaining = float(deadline) - time.monotonic()
    if remaining <= 0:
        raise SourceReadDeadlineError("source read deadline exceeded")
    return remaining


def _call_with_deadline(callback, *, deadline):
    """给无原生 timeout 的同步 DNS/抽取调用加上外层墙钟边界。

    超时 worker 为 daemon，不再阻塞当前日报。本地抽取另有 64 KiB
    输入上限，限制少数退出较慢的 worker 占用。
    """
    outcome = []
    completed = threading.Event()
    if not _DEADLINE_WORKER_SLOTS.acquire(
            timeout=_remaining_seconds(deadline)):
        raise SourceReadDeadlineError("source read deadline exceeded")

    def run():
        try:
            outcome.append((True, callback()))
        except Exception as exc:
            outcome.append((False, exc))
        finally:
            _DEADLINE_WORKER_SLOTS.release()
            completed.set()

    worker = threading.Thread(target=run, daemon=True)
    try:
        worker.start()
    except Exception:
        _DEADLINE_WORKER_SLOTS.release()
        raise
    if not completed.wait(_remaining_seconds(deadline)):
        raise SourceReadDeadlineError("source read deadline exceeded")
    _remaining_seconds(deadline)
    succeeded, value = outcome[0]
    if not succeeded:
        raise value
    return value


def _resolve_public_target(url, *, deadline=None):
    """校验 URL 和其当前全部 DNS 结果，返回本轮可锁定的公网 IP。"""
    target = str(url or "").strip()
    if any(char in target for char in "\r\n\t"):
        raise UnsafeTargetError("URL contains control characters")

    try:
        parsed = urlsplit(target)
        port = parsed.port
    except ValueError as exc:
        raise UnsafeTargetError("invalid URL") from exc

    if parsed.scheme.lower() not in {"http", "https"}:
        raise UnsafeTargetError("unsupported URL scheme")
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        raise UnsafeTargetError("invalid URL authority")

    port = port or (443 if parsed.scheme.lower() == "https" else 80)
    if deadline is not None:
        _remaining_seconds(deadline)
    try:
        lookup = lambda: socket.getaddrinfo(
            parsed.hostname, port, type=socket.SOCK_STREAM,
        )
        addresses = (
            _call_with_deadline(lookup, deadline=deadline)
            if deadline is not None else lookup()
        )
    except SourceReadDeadlineError:
        raise
    except (OSError, UnicodeError) as exc:
        raise UnsafeTargetError("target DNS lookup failed") from exc
    if deadline is not None:
        _remaining_seconds(deadline)
    if not addresses:
        raise UnsafeTargetError("target has no DNS address")

    public_ips = []
    for address in addresses:
        raw_ip = str(address[4][0]).split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(raw_ip)
        except ValueError as exc:
            raise UnsafeTargetError("target DNS returned an invalid address") from exc
        if not _is_public_ip(ip):
            raise UnsafeTargetError("target resolves outside the public internet")
        if raw_ip not in public_ips:
            public_ips.append(raw_ip)
    return target, parsed, public_ips


def _validate_public_target(url, *, deadline=None):
    """校验 URL 和其当前全部 DNS 结果都是公网地址。"""
    target, _parsed, _public_ips = _resolve_public_target(url, deadline=deadline)
    return target


def _request_target(parsed):
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    return path


def _open_pinned_response(parsed, public_ip, *, headers, timeout):
    """连接已校验 IP；HTTPS 的 SNI 和证书主机名仍使用原 hostname。"""
    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    request_headers = {
        key: value for key, value in dict(headers or {}).items()
        if str(key).lower() != "host"
    }
    request_headers["Host"] = parsed.netloc
    pool_options = {
        "port": port,
        "timeout": Timeout(connect=timeout, read=timeout),
        "maxsize": 1,
        "block": True,
    }
    if parsed.scheme.lower() == "https":
        pool = HTTPSConnectionPool(
            public_ip,
            assert_hostname=parsed.hostname,
            server_hostname=parsed.hostname,
            cert_reqs="CERT_REQUIRED",
            **pool_options,
        )
    else:
        pool = HTTPConnectionPool(public_ip, **pool_options)
    try:
        response = pool.request(
            "GET",
            _request_target(parsed),
            headers=request_headers,
            redirect=False,
            retries=False,
            preload_content=False,
        )
    except Exception:
        pool.close()
        raise
    return response, pool


def _header_value(headers, name):
    wanted = name.lower()
    for key, value in (headers or {}).items():
        if str(key).lower() == wanted:
            return value
    return None


def _set_response_read_timeout(response, timeout):
    for attr in ("_connection", "connection"):
        connection = getattr(response, attr, None)
        sock = getattr(connection, "sock", None)
        setter = getattr(sock, "settimeout", None)
        if callable(setter):
            setter(timeout)
            return


def _bounded_response_body(response, *, deadline):
    content_length = _header_value(response.headers, "Content-Length")
    if content_length is not None:
        try:
            declared_size = int(str(content_length).strip())
        except ValueError as exc:
            raise UnsafeTargetError("invalid Content-Length") from exc
        if declared_size < 0 or declared_size > MAX_RESPONSE_BYTES:
            raise UnsafeTargetError("response body is too large")

    body = bytearray()
    while len(body) <= MAX_RESPONSE_BYTES:
        time_left = _remaining_seconds(deadline)
        _set_response_read_timeout(response, time_left)
        remaining = MAX_RESPONSE_BYTES + 1 - len(body)
        chunk = response.read(
            amt=min(64 * 1024, remaining),
            decode_content=True,
        )
        _remaining_seconds(deadline)
        if not chunk:
            break
        body.extend(chunk)
        if len(body) > MAX_RESPONSE_BYTES:
            raise UnsafeTargetError("response body is too large")
    return bytes(body)


def _fetch_public_hop(url, *, headers=None, deadline):
    target, parsed, public_ips = _resolve_public_target(url, deadline=deadline)
    response = pool = None
    try:
        response, pool = _open_pinned_response(
            parsed,
            public_ips[0],
            headers=headers,
            timeout=_remaining_seconds(deadline),
        )
        _remaining_seconds(deadline)
        status = int(response.status)
        response_headers = dict(response.headers or {})
        location = _header_value(response_headers, "Location")
        body = (
            b""
            if status in _REDIRECT_STATUSES and location
            else _bounded_response_body(response, deadline=deadline)
        )
        return _BufferedResponse(status, response_headers, body), target
    finally:
        if response is not None:
            release = getattr(response, "release_conn", None)
            if callable(release):
                release()
        if pool is not None:
            pool.close()


def _fetch_public_url(url, *, headers=None, timeout=30, deadline=None):
    """只请求公网 URL，锁定已验证 IP 并逐跳校验重定向。"""
    deadline = (
        time.monotonic() + float(timeout)
        if deadline is None
        else float(deadline)
    )
    current_url = str(url or "").strip()
    for redirect_count in range(_MAX_REDIRECTS + 1):
        response, current_url = _fetch_public_hop(
            current_url,
            headers=headers,
            deadline=deadline,
        )
        location = _header_value(response.headers, "Location")
        if response.status_code not in _REDIRECT_STATUSES or not location:
            return response, current_url
        if redirect_count >= _MAX_REDIRECTS:
            raise UnsafeTargetError("too many redirects")
        current_url = urljoin(current_url, location)
    raise UnsafeTargetError("too many redirects")


def _cache_path(url):
    key = hashlib.sha1(url.encode("utf-8")).hexdigest()
    return DATA_DIR / f"{key}.json"


def _read_cache(url):
    path = _cache_path(url)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if time.time() - float(data.get("fetched_at") or 0) <= CACHE_TTL:
            # 旧版曾把短暂失败写入七天缓存；升级后必须将这类
            # 历史负缓存视为 miss，否则新的重试逻辑七天内仍不生效。
            if data.get("readable") is not True:
                return None
            result = dict(data)
            verification_text = result.get("verification_text")
            if not isinstance(verification_text, str):
                verification_text = str(result.get("text") or "")
                result["verification_complete"] = False
            if len(verification_text) > MAX_VERIFICATION_TEXT_CHARS:
                verification_text = verification_text[:MAX_VERIFICATION_TEXT_CHARS]
                result["verification_complete"] = False
            if not isinstance(result.get("verification_complete"), bool):
                result["verification_complete"] = False
            result["verification_text"] = verification_text
            if not isinstance(result.get("final_url"), str):
                result["final_url"] = None
            return result
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    return None


def _write_cache(url, result):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "url": url,
        "fetched_at": time.time(),
        **result,
    }
    _cache_path(url).write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload


def _read_trafilatura(url, *, deadline):
    import trafilatura

    response, _final_url = _fetch_public_url(
        url,
        headers={"User-Agent": _UA},
        deadline=deadline,
    )
    response.raise_for_status()
    downloaded = response.content or response.text
    if not downloaded:
        return {"text": "", "final_url": _final_url}
    if len(downloaded) > MAX_TRAFILATURA_INPUT_BYTES:
        raise LocalExtractionLimitError("local extraction input is too large")
    text = _call_with_deadline(
        lambda: trafilatura.extract(
            downloaded,
            output_format="txt",
            include_comments=False,
            include_tables=False,
            favor_precision=True,
        ) or "",
        deadline=deadline,
    )
    _remaining_seconds(deadline)
    return {"text": text, "final_url": _final_url}


def _read_jina(url, *, deadline):
    # Jina 是受信任的外部读取边界，会代替本机二次抓取目标。
    # 本地先逐跳验证原 URL，防止本机跟随公网入口转向私网；
    # 外部服务内部的重定向安全则依赖 Jina 自身的 SSRF 防护。
    original_response, final_url = _fetch_public_url(
        url,
        headers={"User-Agent": _UA},
        deadline=deadline,
    )
    close = getattr(original_response, "close", None)
    if callable(close):
        close()
    response, _jina_url = _fetch_public_url(
        f"https://r.jina.ai/{final_url}",
        headers={"User-Agent": _UA, "Accept": "text/plain"},
        deadline=deadline,
    )
    response.raise_for_status()
    return {"text": response.text, "final_url": final_url}


def _normalize_text_bounded(raw_text, limit=MAX_VERIFICATION_TEXT_CHARS):
    """单遍正规化空白，且最多分配 ``limit`` 个字符。

    ``str.split`` 会对高 token 密度的 5 MiB 响应创建数百 MB
    临时对象；P0 核验本来就不允许超过 100k 的不完整正文
    放行，因此超限后立即截断并返回 ``complete=False``。
    """
    value = raw_text if isinstance(raw_text, str) else str(raw_text or "")
    output = []
    pending_space = False
    complete = True
    for character in value:
        if character.isspace():
            pending_space = bool(output)
            continue
        if pending_space:
            if len(output) >= limit:
                complete = False
                break
            output.append(" ")
            pending_space = False
        if len(output) >= limit:
            complete = False
            break
        output.append(character)
    return "".join(output), complete


def read_original(url):
    """读取原文；text 供展示，verification_text 供核验。

    成功结果同时携带 verification_complete 与逐跳验证后的
    final_url；任何失败都降级为空结果。
    """
    url = str(url or "").strip()
    deadline = time.monotonic() + SOURCE_READ_DEADLINE_SECONDS
    try:
        _validate_public_target(url, deadline=deadline)
    except (UnsafeTargetError, SourceReadDeadlineError):
        return {"text": "", "method": "invalid", "readable": False}
    cached = _read_cache(url)
    if cached is not None:
        return cached

    errors = []
    for method, reader in (("trafilatura", _read_trafilatura), ("jina", _read_jina)):
        try:
            reader_result = reader(url, deadline=deadline) or {}
            raw_text = (
                reader_result.get("text")
                if isinstance(reader_result, dict)
                else reader_result
            ) or ""
            final_url = (
                reader_result.get("final_url")
                if isinstance(reader_result, dict)
                else url
            )
            text, verification_complete = _normalize_text_bounded(raw_text)
            _remaining_seconds(deadline)
            if len(text) >= MIN_TEXT_CHARS:
                return _write_cache(url, {
                    "text": text[:MAX_TEXT_CHARS],
                    "verification_text": text[:MAX_VERIFICATION_TEXT_CHARS],
                    "verification_complete": verification_complete,
                    "final_url": final_url,
                    "method": method,
                    "readable": True,
                })
        except UnsafeTargetError:
            # 一旦任何路径发现私网目标，不允许换另一个读取器绕过。
            return {"text": "", "method": "invalid", "readable": False}
        except Exception as exc:  # 原文核验失败不能拖垮整份日报
            errors.append(f"{method}:{type(exc).__name__}")

    # 网络/抽取失败是短暂状态，不能用七天成功缓存 TTL
    # 固化；否则一次超时会让真实重大发布连续漏报。
    return {
        "text": "",
        "method": "failed",
        "readable": False,
        "errors": errors,
    }
