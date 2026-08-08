"""source_reader 公网边界的离线安全测试。

运行：blog/.venv/bin/python blog/test_source_reader.py
"""

import socket
import sys
import json
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))

import source_reader as reader


PUBLIC_IP = "93.184.216.34"
JINA_PUBLIC_IP = "104.18.1.10"


def test_high_token_density_normalization_is_bounded_under_concurrency():
    raw = "ab " * (reader.MAX_RESPONSE_BYTES // 3)
    with ThreadPoolExecutor(max_workers=6) as executor:
        results = list(executor.map(
            lambda _index: reader._normalize_text_bounded(raw), range(6),
        ))
    assert all(
        len(text) <= reader.MAX_VERIFICATION_TEXT_CHARS and complete is False
        for text, complete in results
    )


class FakeSocket:
    def __init__(self):
        self.timeouts = []

    def settimeout(self, value):
        self.timeouts.append(value)


class FakeRawResponse:
    def __init__(
        self,
        *,
        status=200,
        body=b"",
        headers=None,
        max_chunk_size=None,
        on_read=None,
    ):
        self.status = status
        self.headers = dict(headers or {})
        self._body = body.encode("utf-8") if isinstance(body, str) else body
        self._offset = 0
        self._max_chunk_size = max_chunk_size
        self._on_read = on_read
        self.read_calls = []
        self.released = False
        self.socket = FakeSocket()
        self._connection = SimpleNamespace(sock=self.socket)

    def read(self, amt=None, decode_content=True):
        self.read_calls.append((amt, decode_content))
        if self._on_read:
            self._on_read()
        if amt is None:
            amt = len(self._body) - self._offset
        if self._max_chunk_size is not None:
            amt = min(amt, self._max_chunk_size)
        chunk = self._body[self._offset:self._offset + amt]
        self._offset += len(chunk)
        return chunk

    def release_conn(self):
        self.released = True


class FakePool:
    def __init__(self, scheme, host, port, pool_kwargs, responses, calls):
        self.scheme = scheme
        self.host = host
        self.port = port
        self.pool_kwargs = pool_kwargs
        self.responses = responses
        self.calls = calls
        self.closed = False

    def request(self, method, target, **kwargs):
        if not self.responses:
            raise AssertionError(f"unexpected network request: {method} {target}")
        self.calls.append({
            "scheme": self.scheme,
            "ip": self.host,
            "port": self.port,
            "pool_kwargs": self.pool_kwargs,
            "method": method,
            "target": target,
            "request_kwargs": kwargs,
        })
        return self.responses.pop(0)

    def close(self):
        self.closed = True


def _dns(mapping, calls):
    def resolve(host, port, *args, **kwargs):
        calls.append((host, port))
        address = mapping.get(host)
        if address is None:
            raise AssertionError(f"unexpected DNS lookup: {host}")
        addresses = address if isinstance(address, list) else [address]
        result = []
        for ip in addresses:
            family = socket.AF_INET6 if ":" in ip else socket.AF_INET
            sockaddr = (ip, port, 0, 0) if family == socket.AF_INET6 else (ip, port)
            result.append((family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", sockaddr))
        return result

    return resolve


@contextmanager
def _mock_network(dns_mapping, responses):
    dns_calls = []
    request_calls = []
    queued = list(responses)

    def make_pool(scheme):
        def factory(host, port=None, **kwargs):
            return FakePool(scheme, host, port, kwargs, queued, request_calls)
        return factory

    with patch.object(socket, "getaddrinfo", side_effect=_dns(dns_mapping, dns_calls)), \
            patch.object(reader.requests, "get", side_effect=AssertionError(
                "requests must not re-resolve a validated hostname"
            )), \
            patch.object(reader, "HTTPConnectionPool", side_effect=make_pool("http")), \
            patch.object(reader, "HTTPSConnectionPool", side_effect=make_pool("https")):
        yield request_calls, dns_calls
    assert not queued, f"unused fake responses: {len(queued)}"


def _fake_trafilatura(extracted, extract_calls=None):
    def extract(_downloaded, **_kwargs):
        if extract_calls is not None:
            extract_calls.append(True)
        return extracted

    return SimpleNamespace(
        fetch_url=lambda _url: (_ for _ in ()).throw(
            AssertionError("trafilatura.fetch_url must not perform an unchecked request")
        ),
        extract=extract,
    )


def test_literal_loopback_private_and_link_local_are_rejected_before_cache():
    urls = [
        "http://127.0.0.1/admin",
        "http://10.1.2.3/private",
        "http://172.16.4.5/private",
        "http://192.168.8.9/private",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/admin",
    ]
    mapping = {url.split("/")[2].strip("[]"): url.split("/")[2].strip("[]") for url in urls}
    dns_calls = []
    with patch.object(reader, "_read_cache", side_effect=AssertionError("cache read before validation")), \
            patch.object(socket, "getaddrinfo", side_effect=_dns(mapping, dns_calls)), \
            patch.object(reader.requests, "get", side_effect=AssertionError("unsafe request")), \
            patch.object(reader, "HTTPConnectionPool", side_effect=AssertionError("unsafe request")), \
            patch.object(reader, "HTTPSConnectionPool", side_effect=AssertionError("unsafe request")):
        for url in urls:
            result = reader.read_original(url)
            assert result["readable"] is False, (url, result)
            assert result["method"] == "invalid", (url, result)


def test_localhost_and_public_name_resolving_to_private_are_rejected():
    for url, host in (
        ("http://localhost/admin", "localhost"),
        ("https://public-looking.test/data", "public-looking.test"),
    ):
        dns_calls = []
        with patch.object(socket, "getaddrinfo", side_effect=_dns({host: "10.0.0.8"}, dns_calls)), \
                patch.object(reader, "_read_cache", side_effect=AssertionError("cache read before validation")), \
                patch.object(reader.requests, "get", side_effect=AssertionError("unsafe request")), \
                patch.object(reader, "HTTPConnectionPool", side_effect=AssertionError("unsafe request")), \
                patch.object(reader, "HTTPSConnectionPool", side_effect=AssertionError("unsafe request")):
            result = reader.read_original(url)
            assert result["readable"] is False, result
            assert result["method"] == "invalid", result


def test_malformed_idna_hostname_degrades_without_escaping():
    malformed_url = f"https://bad{chr(0xD800)}.test/article"
    with patch.object(reader, "_read_cache", side_effect=AssertionError("invalid URL cached")), \
            patch.object(socket, "getaddrinfo", side_effect=UnicodeEncodeError(
                "idna", "x", 0, 1, "invalid hostname"
            )), \
            patch.object(reader, "HTTPSConnectionPool", side_effect=AssertionError(
                "invalid URL connected"
            )):
        result = reader.read_original(malformed_url)

    assert result == {"text": "", "method": "invalid", "readable": False}


def test_any_private_dns_answer_rejects_the_whole_target():
    dns_calls = []
    with patch.object(socket, "getaddrinfo", side_effect=_dns({
            "mixed.test": [PUBLIC_IP, "10.0.0.8"],
        }, dns_calls)), \
            patch.object(reader.requests, "get", side_effect=AssertionError("unsafe request")), \
            patch.object(reader, "HTTPConnectionPool", side_effect=AssertionError("unsafe request")), \
            patch.object(reader, "HTTPSConnectionPool", side_effect=AssertionError("unsafe request")):
        try:
            reader._fetch_public_url("https://mixed.test/article")
        except reader.UnsafeTargetError:
            pass
        else:
            raise AssertionError("a mixed public/private DNS answer must be rejected")


def test_ipv6_translation_addresses_cannot_tunnel_to_private_ipv4():
    translated = [
        "64:ff9b::7f00:1",       # NAT64 -> 127.0.0.1
        "64:ff9b::a9fe:a9fe",   # NAT64 -> 169.254.169.254
        "::ffff:0:127.0.0.1",   # IPv4-translatable loopback
    ]
    for address in translated:
        dns_calls = []
        with patch.object(socket, "getaddrinfo", side_effect=_dns({
                "translated.test": address,
            }, dns_calls)), \
                patch.object(reader, "HTTPSConnectionPool", side_effect=AssertionError(
                    "translated private destination must not be connected"
                )):
            try:
                reader._fetch_public_url("https://translated.test/private")
            except reader.UnsafeTargetError:
                pass
            else:
                raise AssertionError(f"unsafe translated address accepted: {address}")


def test_ipv6_site_local_target_is_rejected_without_connecting():
    dns_calls = []
    with patch.object(socket, "getaddrinfo", side_effect=_dns({
            "site-local.test": "fec0::1",
        }, dns_calls)), \
            patch.object(reader, "HTTPSConnectionPool", side_effect=AssertionError(
                "site-local destination must not be connected"
            )):
        try:
            reader._fetch_public_url("https://site-local.test/private")
        except reader.UnsafeTargetError:
            pass
        else:
            raise AssertionError("IPv6 site-local target must be rejected")


def test_https_connects_to_validated_ip_with_original_sni_certificate_and_host():
    with _mock_network(
        {"public.test": PUBLIC_IP},
        [FakeRawResponse(body="public article")],
    ) as (calls, dns_calls):
        response, final_url = reader._fetch_public_url(
            "https://public.test:8443/a/path?q=1"
        )

    assert response.text == "public article"
    assert final_url == "https://public.test:8443/a/path?q=1"
    assert dns_calls == [("public.test", 8443)]
    assert len(calls) == 1
    call = calls[0]
    assert call["ip"] == PUBLIC_IP
    assert call["port"] == 8443
    assert call["pool_kwargs"]["server_hostname"] == "public.test"
    assert call["pool_kwargs"]["assert_hostname"] == "public.test"
    assert call["request_kwargs"]["headers"]["Host"] == "public.test:8443"
    assert call["target"] == "/a/path?q=1"
    assert call["request_kwargs"]["redirect"] is False
    assert call["request_kwargs"]["preload_content"] is False


def test_http_connects_to_validated_ip_and_preserves_original_host():
    with _mock_network(
        {"public.test": PUBLIC_IP},
        [FakeRawResponse(body="public article")],
    ) as (calls, _dns_calls):
        reader._fetch_public_url("http://public.test/article")

    call = calls[0]
    assert call["scheme"] == "http"
    assert call["ip"] == PUBLIC_IP
    assert call["request_kwargs"]["headers"]["Host"] == "public.test"


def test_redirect_to_private_target_is_rejected_before_second_request():
    with _mock_network(
        {
            "public.test": PUBLIC_IP,
            "169.254.169.254": "169.254.169.254",
        },
        [FakeRawResponse(
            status=302,
            headers={"Location": "http://169.254.169.254/latest/meta-data"},
        )],
    ) as (calls, _dns_calls):
        try:
            reader._fetch_public_url("https://public.test/start")
        except reader.UnsafeTargetError:
            pass
        else:
            raise AssertionError("private redirect should be rejected")

    assert len(calls) == 1
    assert calls[0]["ip"] == PUBLIC_IP


def test_mixed_case_location_header_cannot_bypass_redirect_validation():
    with _mock_network(
        {
            "public.test": PUBLIC_IP,
            "10.0.0.9": "10.0.0.9",
        },
        [FakeRawResponse(
            status=302,
            headers={"lOcAtIoN": "http://10.0.0.9/private"},
        )],
    ):
        try:
            reader._fetch_public_url("https://public.test/start")
        except reader.UnsafeTargetError:
            pass
        else:
            raise AssertionError("HTTP header names must be handled case-insensitively")


def test_public_redirect_chain_is_pinned_and_checked_hop_by_hop():
    with _mock_network(
        {"public.test": PUBLIC_IP, "cdn.test": "104.18.2.10"},
        [
            FakeRawResponse(status=302, headers={"Location": "https://cdn.test/article"}),
            FakeRawResponse(body="public article"),
        ],
    ) as (calls, dns_calls):
        response, final_url = reader._fetch_public_url("https://public.test/start")

    assert response.text == "public article"
    assert final_url == "https://cdn.test/article"
    assert dns_calls == [("public.test", 443), ("cdn.test", 443)]
    assert [call["ip"] for call in calls] == [PUBLIC_IP, "104.18.2.10"]
    assert [call["request_kwargs"]["headers"]["Host"] for call in calls] == [
        "public.test", "cdn.test",
    ]


def test_success_and_cache_preserve_cross_origin_final_url():
    article = "cross-origin article " * 30
    source_url = "https://trusted.test/start"
    final_url = "https://attacker.test/final"
    with TemporaryDirectory() as tmp, \
            patch.object(reader, "DATA_DIR", Path(tmp)), \
            patch.dict(sys.modules, {"trafilatura": _fake_trafilatura(article)}), \
            _mock_network(
                {"trusted.test": PUBLIC_IP, "attacker.test": "104.18.2.10"},
                [
                    FakeRawResponse(status=302, headers={"Location": final_url}),
                    FakeRawResponse(body="<html>article</html>"),
                ],
            ):
        result = reader.read_original(source_url)
        cached = json.loads(reader._cache_path(source_url).read_text(encoding="utf-8"))

    assert result["final_url"] == final_url
    assert cached["final_url"] == final_url


def test_success_preserves_same_origin_redirect_final_url():
    article = "same-origin article " * 30
    source_url = "https://trusted.test/start"
    final_url = "https://trusted.test/final"
    with TemporaryDirectory() as tmp, \
            patch.object(reader, "DATA_DIR", Path(tmp)), \
            patch.dict(sys.modules, {"trafilatura": _fake_trafilatura(article)}), \
            _mock_network(
                {"trusted.test": PUBLIC_IP},
                [
                    FakeRawResponse(status=302, headers={"Location": "/final"}),
                    FakeRawResponse(body="<html>article</html>"),
                ],
            ):
        result = reader.read_original(source_url)

    assert result["final_url"] == final_url


def test_content_length_over_limit_is_rejected_without_reading_body():
    oversized = FakeRawResponse(headers={"Content-Length": str(5 * 1024 * 1024 + 1)})
    with _mock_network(
        {"public.test": PUBLIC_IP},
        [oversized],
    ):
        try:
            reader._fetch_public_url("https://public.test/huge")
        except reader.UnsafeTargetError:
            pass
        else:
            raise AssertionError("oversized Content-Length must be rejected")
    assert oversized.read_calls == []
    assert oversized.released is True


def test_streamed_body_over_limit_is_rejected_after_hard_cap():
    limit = reader.MAX_RESPONSE_BYTES
    oversized = FakeRawResponse(body=b"x" * (limit + 1))
    with _mock_network(
        {"public.test": PUBLIC_IP},
        [oversized],
    ):
        try:
            reader._fetch_public_url("https://public.test/chunked")
        except reader.UnsafeTargetError:
            pass
        else:
            raise AssertionError("oversized streamed body must be rejected")
    assert sum(amt for amt, _decode in oversized.read_calls) <= limit + 1
    assert oversized.released is True


def test_slow_drip_body_cannot_exceed_whole_fetch_deadline():
    class Clock:
        now = 100.0

        def monotonic(self):
            return self.now

        def advance(self):
            self.now += 0.4

    clock = Clock()
    dripping = FakeRawResponse(
        body=b"abcd",
        max_chunk_size=1,
        on_read=clock.advance,
    )
    with patch.object(reader.time, "monotonic", side_effect=clock.monotonic), \
            _mock_network({"public.test": PUBLIC_IP}, [dripping]):
        try:
            reader._fetch_public_url("https://public.test/slow", timeout=1.0)
        except TimeoutError:
            pass
        else:
            raise AssertionError("slow-drip response exceeded the whole-fetch deadline")

    assert len(dripping.read_calls) == 3
    assert len(dripping.socket.timeouts) == 3
    assert dripping.socket.timeouts[0] > dripping.socket.timeouts[-1] > 0


def test_dns_lookup_cannot_block_past_wall_clock_deadline():
    def slow_dns(*_args, **_kwargs):
        time.sleep(0.2)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUBLIC_IP, 443))]

    started = time.monotonic()
    with patch.object(socket, "getaddrinfo", side_effect=slow_dns):
        try:
            reader._resolve_public_target(
                "https://public.test/article",
                deadline=time.monotonic() + 0.03,
            )
        except reader.SourceReadDeadlineError:
            pass
        else:
            raise AssertionError("DNS lookup escaped the whole-read deadline")
    assert time.monotonic() - started < 0.12


def test_local_extractor_cannot_block_past_wall_clock_deadline():
    def slow_extract(*_args, **_kwargs):
        time.sleep(0.2)
        return "late result"

    started = time.monotonic()
    with patch.dict(sys.modules, {
            "trafilatura": SimpleNamespace(extract=slow_extract),
            }), _mock_network(
                {"public.test": PUBLIC_IP},
                [FakeRawResponse(body="<html>small article</html>")],
            ):
        try:
            reader._read_trafilatura(
                "https://public.test/article",
                deadline=time.monotonic() + 0.03,
            )
        except reader.SourceReadDeadlineError:
            pass
        else:
            raise AssertionError("local extractor escaped the whole-read deadline")
    assert time.monotonic() - started < 0.12


def test_local_extractor_input_budget_is_conservative():
    assert reader.MAX_TRAFILATURA_INPUT_BYTES <= 64 * 1024


def test_timed_out_deadline_workers_cannot_accumulate_without_bound():
    release = reader.threading.Event()
    started = []
    lock = reader.threading.Lock()

    def blocked_callback():
        with lock:
            started.append(1)
        release.wait(0.2)

    try:
        for _index in range(20):
            try:
                reader._call_with_deadline(
                    blocked_callback,
                    deadline=time.monotonic() + 0.002,
                )
            except reader.SourceReadDeadlineError:
                pass
        assert len(started) <= reader.MAX_BACKGROUND_DEADLINE_WORKERS
    finally:
        release.set()


def test_trafilatura_uses_the_guarded_fetcher_for_public_urls():
    article = "这是已核验的公开原文。" * 40
    with TemporaryDirectory() as tmp, \
            patch.object(reader, "DATA_DIR", Path(tmp)), \
            patch.dict(sys.modules, {"trafilatura": _fake_trafilatura(article)}), \
            _mock_network(
                {"public.test": PUBLIC_IP},
                [FakeRawResponse(body="<html><body>article</body></html>")],
            ) as (calls, _dns_calls):
        result = reader.read_original("https://public.test/article")

    assert result["readable"] is True, result
    assert result["method"] == "trafilatura", result
    assert len(calls) == 1
    assert calls[0]["ip"] == PUBLIC_IP


def test_large_html_skips_local_extract_and_falls_back_to_jina():
    extract_calls = []
    article = "public reader result " * 30
    large_html = b"x" * (512 * 1024)
    with TemporaryDirectory() as tmp, \
            patch.object(reader, "DATA_DIR", Path(tmp)), \
            patch.dict(sys.modules, {
                "trafilatura": _fake_trafilatura("must not be used", extract_calls),
            }), \
            _mock_network(
                {"public.test": PUBLIC_IP, "r.jina.ai": JINA_PUBLIC_IP},
                [
                    FakeRawResponse(body=large_html),
                    FakeRawResponse(body=large_html),
                    FakeRawResponse(body=article),
                ],
            ):
        result = reader.read_original("https://public.test/large")

    assert extract_calls == []
    assert result["method"] == "jina", result
    assert result["readable"] is True, result


def test_verification_text_preserves_late_contradiction_beyond_display_cutoff():
    prefix = "前肯定。"
    contradiction = "后否定。"
    full_text = prefix + ("中" * (8056 - len(prefix))) + contradiction
    full_text += "尾" * (8081 - len(full_text))
    assert len(full_text) == 8081

    with TemporaryDirectory() as tmp, \
            patch.object(reader, "DATA_DIR", Path(tmp)), \
            patch.dict(sys.modules, {"trafilatura": _fake_trafilatura(full_text)}), \
            _mock_network(
                {"public.test": PUBLIC_IP},
                [FakeRawResponse(body="<html>small input</html>")],
            ):
        result = reader.read_original("https://public.test/contradiction")

    assert len(result["text"]) == reader.MAX_TEXT_CHARS
    assert contradiction not in result["text"]
    assert len(result["verification_text"]) == 8081
    assert contradiction in result["verification_text"]
    assert result["verification_complete"] is True


def test_verification_text_hard_cap_is_explicitly_incomplete():
    full_text = "x" * (reader.MAX_VERIFICATION_TEXT_CHARS + 1)
    with TemporaryDirectory() as tmp, \
            patch.object(reader, "DATA_DIR", Path(tmp)), \
            patch.dict(sys.modules, {"trafilatura": _fake_trafilatura(full_text)}), \
            _mock_network(
                {"public.test": PUBLIC_IP},
                [FakeRawResponse(body="<html>small input</html>")],
            ):
        result = reader.read_original("https://public.test/very-long")

    assert len(result["verification_text"]) == reader.MAX_VERIFICATION_TEXT_CHARS
    assert result["verification_complete"] is False


def test_legacy_cache_without_verification_fields_is_conservative_and_unchanged():
    source_url = "https://public.test/legacy"
    with TemporaryDirectory() as tmp, patch.object(reader, "DATA_DIR", Path(tmp)):
        reader.DATA_DIR.mkdir(parents=True, exist_ok=True)
        legacy = {
            "url": source_url,
            "fetched_at": time.time(),
            "text": "legacy truncated text",
            "method": "jina",
            "readable": True,
        }
        path = reader._cache_path(source_url)
        original_bytes = json.dumps(legacy, ensure_ascii=False).encode("utf-8")
        path.write_bytes(original_bytes)
        dns_calls = []
        with patch.object(socket, "getaddrinfo", side_effect=_dns({
                "public.test": PUBLIC_IP,
            }, dns_calls)), \
                patch.object(reader, "HTTPSConnectionPool", side_effect=AssertionError(
                    "fresh cache must not fetch"
                )):
            result = reader.read_original(source_url)

        assert path.read_bytes() == original_bytes

    assert result["verification_text"] == "legacy truncated text"
    assert result["verification_complete"] is False
    assert result["final_url"] is None


def test_transient_reader_failure_is_not_cached_for_seven_days():
    source_url = "https://public.test/transient"
    article = "verified release body " * 30
    with TemporaryDirectory() as tmp, patch.object(reader, "DATA_DIR", Path(tmp)):
        with patch.object(reader, "_validate_public_target", return_value=source_url), \
                patch.object(reader, "_read_trafilatura", side_effect=RuntimeError("temporary")), \
                patch.object(reader, "_read_jina", side_effect=RuntimeError("temporary")):
            first = reader.read_original(source_url)
            assert first["readable"] is False
            assert not reader._cache_path(source_url).exists()

        with patch.object(reader, "_validate_public_target", return_value=source_url), \
                patch.object(reader, "_read_trafilatura", return_value={
                    "text": article,
                    "final_url": source_url,
                }):
            second = reader.read_original(source_url)
            assert second["readable"] is True
    print("✓ 短暂读取失败不会被七天缓存固化成漏报")


def test_legacy_failed_cache_is_ignored_and_retried():
    source_url = "https://public.test/legacy-failed"
    article = "verified release body " * 30
    with TemporaryDirectory() as tmp, patch.object(reader, "DATA_DIR", Path(tmp)):
        reader.DATA_DIR.mkdir(parents=True, exist_ok=True)
        reader._cache_path(source_url).write_text(json.dumps({
            "url": source_url,
            "fetched_at": time.time(),
            "text": "",
            "method": "failed",
            "readable": False,
        }), encoding="utf-8")
        assert reader._read_cache(source_url) is None
        with patch.object(reader, "_validate_public_target", return_value=source_url), \
                patch.object(reader, "_read_trafilatura", return_value={
                    "text": article,
                    "final_url": source_url,
                }):
            result = reader.read_original(source_url)
    assert result["readable"] is True


def test_jina_fallback_cannot_bypass_a_private_redirect():
    with TemporaryDirectory() as tmp, \
            patch.object(reader, "DATA_DIR", Path(tmp)), \
            patch.dict(sys.modules, {"trafilatura": _fake_trafilatura("")}), \
            _mock_network(
                {"public.test": PUBLIC_IP, "10.0.0.9": "10.0.0.9"},
                [
                    FakeRawResponse(body="<html>not extractable</html>"),
                    FakeRawResponse(
                        status=302,
                        headers={"Location": "http://10.0.0.9/private"},
                    ),
                ],
            ) as (calls, _dns_calls):
        result = reader.read_original("https://public.test/article")

    assert result["readable"] is False, result
    assert result["method"] == "invalid", result
    assert len(calls) == 2
    assert all(call["ip"] == PUBLIC_IP for call in calls)


def test_public_jina_fallback_validates_original_and_reader_service():
    article = "public reader result " * 30
    with TemporaryDirectory() as tmp, \
            patch.object(reader, "DATA_DIR", Path(tmp)), \
            patch.dict(sys.modules, {"trafilatura": _fake_trafilatura("")}), \
            _mock_network(
                {"public.test": PUBLIC_IP, "r.jina.ai": JINA_PUBLIC_IP},
                [
                    FakeRawResponse(body="<html>not extractable</html>"),
                    FakeRawResponse(body="<html>not extractable</html>"),
                    FakeRawResponse(body=article),
                ],
            ) as (calls, _dns_calls):
        result = reader.read_original("https://public.test/article")

    assert result["readable"] is True, result
    assert result["method"] == "jina", result
    assert [call["ip"] for call in calls] == [
        PUBLIC_IP, PUBLIC_IP, JINA_PUBLIC_IP,
    ]
    assert calls[-1]["request_kwargs"]["headers"]["Host"] == "r.jina.ai"


def test_jina_fallback_still_handles_a_public_origin_that_returns_403():
    article = "public reader result " * 30
    with TemporaryDirectory() as tmp, \
            patch.object(reader, "DATA_DIR", Path(tmp)), \
            patch.dict(sys.modules, {"trafilatura": _fake_trafilatura("")}), \
            _mock_network(
                {"public.test": PUBLIC_IP, "r.jina.ai": JINA_PUBLIC_IP},
                [
                    FakeRawResponse(status=403, body="blocked to direct readers"),
                    FakeRawResponse(status=403, body="blocked to direct readers"),
                    FakeRawResponse(body=article),
                ],
            ):
        result = reader.read_original("https://public.test/article")

    assert result["readable"] is True, result
    assert result["method"] == "jina", result


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"OK: {len(tests)} source reader security tests passed")
