"""Flask route smoke tests.

Run: blog/.venv/bin/python blog/test_app_routes.py
"""

import sys
from datetime import datetime
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))

import app as app_module
from app import app
import today_signal


def test_homepage_renders():
    client = app.test_client()
    resp = client.get("/")
    assert resp.status_code == 200
    assert "降噪" in resp.get_data(as_text=True)
    print("✓ homepage renders")


def test_homepage_is_brief_only_and_links_library():
    original_dir = app.config["DAILY_ISSUES_DIR"]
    try:
        with TemporaryDirectory() as tmp:
            app.config["DAILY_ISSUES_DIR"] = str(Path(tmp) / "daily-issues")
            with patch.object(app_module, "load_archive_records", return_value=[]), patch.object(
                app_module,
                "_local_now",
                return_value=datetime(2026, 7, 11, 9, tzinfo=ZoneInfo("America/Los_Angeles")),
            ):
                client = app.test_client()
                resp = client.get("/")
                html = resp.get_data(as_text=True)
    finally:
        app.config["DAILY_ISSUES_DIR"] = original_dir

    assert resp.status_code == 200
    assert "今天的判断还在编辑中" in html
    # 首页只做简报：深度库不再内嵌，只留一个入口链接
    assert 'id="deep-library"' not in html
    assert '/library' in html
    assert "今日 AI 判断" not in html
    print("✓ homepage is brief-only with library link")


def test_library_page_renders_grid():
    with patch.object(app_module, "load_archive_records", return_value=[]):
        client = app.test_client()
        resp = client.get("/library")
        html = resp.get_data(as_text=True)
    assert resp.status_code == 200
    assert 'id="deep-library"' in html
    assert "暂无已完成整理的内容" in html
    print("✓ library page renders grid")


def test_detail_related_prefers_cover_url():
    from flask import render_template
    article = {
        "id": "a",
        "title": "主文章",
        "cover_url": "",
        "topic": "AI 前沿",
        "creator": "作者",
        "pub_date": "2026-07-07",
        "duration": 60,
        "link": "https://example.com",
        "platform": "YouTube",
        "score_total": None,
        "guest_info": [],
        "guests": "",
        "key_quotes": [],
        "summary_md": "正文",
        "summary": "正文",
        "why_watch": "",
        "key_insights": "",
    }
    related = [{
        "id": "b",
        "title": "相关文章",
        "cover_url": "/cover-local/archive-dir",
        "platform": "YouTube",
        "topic": "AI 前沿",
        "score": 88,
    }]
    with app.test_request_context("/article/a"):
        html = render_template("detail.html", article=article, related=related)
    assert 'src="/cover-local/archive-dir"' in html
    print("✓ detail related prefers cover_url")


def test_detail_sanitizes_archive_markdown_and_source_links():
    article = {
        "id": "xss-record",
        "title": "安全详情页",
        "cover_url": "",
        "topic": "AI 前沿",
        "creator": "测试作者",
        "pub_date": "2026-08-09",
        "duration": 20,
        "link": "javascript:alert(document.domain)",
        "platform": "YouTube",
        "score_total": None,
        "score_verdict": "",
        "guest_info": [],
        "guests": "",
        "key_quotes": ["<img src=x onerror=alert(1)> 金句"],
        "core_ideas": ["<script>window.__core_pwned=1</script>"],
        "summary_md": (
            "## 安全标题\n\n"
            "<script>window.__pwned=1</script>\n\n"
            "**粗体结论**\n\n"
            "- 列表项\n\n"
            "> 引用内容\n\n"
            "[click](javascript:alert(1))\n\n"
            "[external](https://attacker.example/path)\n\n"
            "![image](javascript:alert(2))\n\n"
            "<a href=\"javascript:alert(3)\" onclick=\"alert(4)\">raw link</a>"
        ),
        "summary": "<script>window.__fallback_pwned=1</script>",
        "why_watch": "<img src=x onerror=alert(5)>",
        "key_insights": "<svg onload=alert(6)>",
    }
    with patch.object(
        app_module, "load_archive_records", return_value=[article]
    ), patch("embeddings.related", return_value=[]):
        response = app.test_client().get("/article/xss-record")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "<script>window.__pwned=1</script>" not in html
    assert "<script>window.__core_pwned=1</script>" not in html
    assert 'href="javascript:' not in html
    assert 'src="javascript:' not in html
    assert 'href="https://attacker.example/path"' not in html
    assert "javascript:alert(document.domain)" not in html
    assert "d-hero-link" not in html
    assert "查看原始内容" not in html
    assert "&lt;script&gt;window.__pwned=1&lt;/script&gt;" in html
    assert "&lt;img src=x onerror=alert(5)&gt;" in html
    assert "&lt;img src=x onerror=alert(1)&gt; 金句" in html
    assert "click" in html and "external" in html and "raw link" in html
    assert "<h2>安全标题</h2>" in html
    assert "<strong>粗体结论</strong>" in html
    assert "<ul>" in html and "<li>列表项</li>" in html
    assert "<blockquote>" in html and "<p>引用内容</p>" in html

    fallback = dict(
        article,
        id="xss-fallback",
        summary_md="",
        summary="<script>window.__fallback_pwned=1</script>",
    )
    with patch.object(
        app_module, "load_archive_records", return_value=[fallback]
    ), patch("embeddings.related", return_value=[]):
        fallback_html = app.test_client().get(
            "/article/xss-fallback"
        ).get_data(as_text=True)
    assert "<script>window.__fallback_pwned=1</script>" not in fallback_html
    assert "&lt;script&gt;window.__fallback_pwned=1&lt;/script&gt;" in fallback_html


def test_detail_source_link_allows_only_external_http_urls():
    article = {
        "id": "source-link",
        "title": "原文链接边界",
        "cover_url": "",
        "topic": "AI 前沿",
        "creator": "测试作者",
        "pub_date": "2026-08-09",
        "duration": 20,
        "platform": "YouTube",
        "score_total": None,
        "score_verdict": "",
        "guest_info": [],
        "guests": "",
        "key_quotes": [],
        "core_ideas": [],
        "summary_md": "正文",
        "summary": "正文",
        "why_watch": "",
        "key_insights": "",
    }
    for unsafe_link in (
        "javascript:alert(document.domain)",
        "//attacker.example/path",
    ):
        unsafe_article = dict(article, link=unsafe_link)
        with patch.object(
            app_module, "load_archive_records", return_value=[unsafe_article]
        ), patch("embeddings.related", return_value=[]):
            unsafe_html = app.test_client().get(
                "/article/source-link"
            ).get_data(as_text=True)
        assert unsafe_link not in unsafe_html
        assert "d-hero-link" not in unsafe_html
        assert "查看原始内容" not in unsafe_html

    safe_url = "https://example.com/original"
    safe_article = dict(article, link=safe_url)
    with patch.object(
        app_module, "load_archive_records", return_value=[safe_article]
    ), patch("embeddings.related", return_value=[]):
        safe_html = app.test_client().get(
            "/article/source-link"
        ).get_data(as_text=True)

    assert safe_html.count(f'href="{safe_url}"') == 2
    assert (
        f'href="{safe_url}" target="_blank" rel="noopener noreferrer" '
        'class="d-hero-link"'
    ) in safe_html
    assert (
        f'href="{safe_url}" target="_blank" rel="noopener noreferrer">'
        '查看原始内容'
    ) in safe_html


def test_ingest_status_passes_through_record_id():
    """API 契约：/ingest/status 原样透传 job dict（含 record_id），app.py 零改动的前提。"""
    import json as _json
    import ingest_jobs as jobs
    old_path = jobs.JOBS_PATH
    try:
        with TemporaryDirectory() as tmp:
            jobs.JOBS_PATH = Path(tmp) / "jobs.json"
            jobs.JOBS_PATH.write_text(_json.dumps({
                "yt:abcdefghijk": {
                    "job_id": "yt:abcdefghijk",
                    "status": "done",
                    "record_id": "abcdefghijk",
                    "message": "已加入深度库",
                }
            }), encoding="utf-8")
            app.config.update(
                SECRET_KEY="test-secret",
                BLOG_ADMIN_PASSWORD="test-password",
            )
            client = app.test_client()
            with client.session_transaction() as session:
                session["daily_admin"] = True
                session["admin_csrf"] = "test-csrf"
            resp = client.get("/ingest/status?job_id=yt:abcdefghijk")
            assert resp.status_code == 200
            assert resp.get_json()["record_id"] == "abcdefghijk"
    finally:
        jobs.JOBS_PATH = old_path
    print("✓ ingest status passes through record_id")


def test_detail_quote_anchor():
    from flask import render_template
    quotes = [
        "“带首尾引号的金句会被归一化。”",
        {"text": "第二条金句，内容不同。", "speaker": "某嘉宾"},
        "第三条金句，hash 必须彼此不同。",
    ]
    article = {
        "id": "a",
        "title": "主文章",
        "cover_url": "",
        "topic": "AI 前沿",
        "creator": "作者",
        "pub_date": "2026-07-07",
        "duration": 60,
        "link": "https://example.com",
        "platform": "YouTube",
        "score_total": None,
        "guest_info": [],
        "guests": "",
        "key_quotes": quotes,
        "summary_md": "正文",
        "summary": "正文",
        "why_watch": "",
        "key_insights": "",
    }
    with app.test_request_context("/article/a"):
        html = render_template("detail.html", article=article, related=[])

    anchors = [app_module._quote_anchor(q) for q in quotes]
    for a in anchors:
        assert a.startswith("q-") and len(a) == 10
        assert f'id="{a}"' in html
    assert len(set(anchors)) == 3          # 不同金句 hash 必不同
    assert 'id="key-quotes"' in html       # 降级滚动的目标锚点
    assert "/^#q-/" in html                # 降级 JS 已注入
    # dict 形态金句展示正文而非 Python repr
    assert "第二条金句，内容不同。" in html
    assert "{&#39;text&#39;" not in html and "{'text'" not in html
    # 归一化幂等：带引号与去引号文本 hash 一致；dict 形态与字符串一致
    assert app_module._quote_anchor("“带首尾引号的金句会被归一化。”") == \
        app_module._quote_anchor("带首尾引号的金句会被归一化。")
    assert app_module._quote_anchor({"text": "第二条金句，内容不同。"}) == \
        app_module._quote_anchor("第二条金句，内容不同。")
    assert app_module._quote_anchor("") == ""
    print("✓ detail quote anchors stable across quoting and dict forms")


def test_missing_attention_promote_does_not_write_positive_log():
    original_cache = today_signal.SIGNAL_CACHE
    original_app_file = app_module.__file__
    try:
        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            today_signal.SIGNAL_CACHE = tmp_path / "today_signal.json"
            today_signal.SIGNAL_CACHE.write_text(
                '{"generated_at":"2026-07-07 08:31","signals":[],"attention":[]}',
                encoding="utf-8",
            )
            app_module.__file__ = str(tmp_path / "app.py")

            client = app.test_client()
            app.config.update(SECRET_KEY="test-secret", BLOG_ADMIN_PASSWORD="test-password")
            with client.session_transaction() as session:
                session["daily_admin"] = True
                session["admin_csrf"] = "test-csrf"
            resp = client.post(
                "/signal/attention",
                headers={"X-CSRF-Token": "test-csrf"},
                json={
                    "action": "promote",
                    "item_id": "missing",
                    "label": "不存在的热议",
                    "href": "https://example.com/missing",
                    "source": "AI HOT",
                },
            )
            log_path = tmp_path / "data" / "clicks.log"
            log_exists = log_path.exists()
    finally:
        app_module.__file__ = original_app_file
        today_signal.SIGNAL_CACHE = original_cache

    assert resp.status_code == 200
    assert resp.get_json()["status"] == "not_found"
    assert not log_exists
    print("✓ missing promote does not create positive behavior log")


if __name__ == "__main__":
    test_homepage_renders()
    test_homepage_is_brief_only_and_links_library()
    test_library_page_renders_grid()
    test_detail_related_prefers_cover_url()
    test_detail_sanitizes_archive_markdown_and_source_links()
    test_detail_source_link_allows_only_external_http_urls()
    test_ingest_status_passes_through_record_id()
    test_detail_quote_anchor()
    test_missing_attention_promote_does_not_write_positive_log()
    print("\n全部通过 ✅")
