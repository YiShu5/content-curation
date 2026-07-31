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
    assert "还没有发布第一期" in html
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
    assert "暂无内容" in html
    assert '<meta name="description" content="降噪每天合并重复 AI 信息' in html
    assert '<meta name="robots" content="index,follow">' in html
    assert '<meta property="og:title" content="降噪｜AI 信息判断">' in html
    assert '<meta property="og:description" content="降噪每天合并重复 AI 信息' in html
    print("✓ library page renders grid")


def test_public_shell_has_skip_link_main_target_and_labeled_library_search():
    with patch.object(app_module, "load_archive_records", return_value=[]):
        html = app.test_client().get("/library").get_data(as_text=True)

    assert '<a class="skip-link" href="#main-content">跳到主要内容</a>' in html
    assert '<main class="container" id="main-content"' in html
    assert '<h1 id="deepLibraryTitle">深度内容库</h1>' in html
    assert '<label class="sr-only" for="pocketInput">搜索深度内容</label>' in html


def test_archive_loader_omits_malformed_visible_metadata_without_rewriting_file():
    import json

    original_app_file = app_module.__file__
    original_cache = dict(app_module._archive_cache)
    try:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive_dir = root / "archive" / "20260731-malformed"
            archive_dir.mkdir(parents=True)
            metadata_path = archive_dir / "metadata.json"
            payload = {
                "rewrite_complete": True,
                "id": {"bad": "id"},
                "chinese_title": {"text": "伪标题"},
                "title": ["伪标题"],
                "platform": {"code": "youtube"},
                "uploader": {"name": "伪作者"},
                "upload_date": {"date": "20260731"},
                "duration": {"seconds": 60},
                "guests": [{"name": "伪嘉宾"}, "真实嘉宾", 7],
                "url": {"href": "https://example.com"},
                "deep_summary": {"text": "伪摘要"},
                "topic": ["AI 前沿"],
                "score_total": {"value": 99},
                "scores": [],
                "key_quotes": {},
                "core_ideas": "not-a-list",
                "guest_info": {},
            }
            metadata_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            before = metadata_path.read_bytes()
            app_module.__file__ = str(root / "blog" / "app.py")
            app_module._archive_cache.update(records=[], expiry=0)

            records = app_module.load_archive_records()

            assert len(records) == 1
            record = records[0]
            assert record["id"] == archive_dir.name
            assert record["title"] == ""
            assert record["creator"] == ""
            assert record["pub_date"] == ""
            assert record["duration"] == 0
            assert record["guests"] == "真实嘉宾"
            assert record["summary"] == ""
            assert record["topic"] == ""
            assert record["score_total"] is None
            assert record["scores"] == {}
            assert record["key_quotes"] == []
            assert metadata_path.read_bytes() == before
    finally:
        app_module.__file__ = original_app_file
        app_module._archive_cache.clear()
        app_module._archive_cache.update(original_cache)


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
    assert 'target="_blank" rel="noopener noreferrer"' in html
    assert html.count("<main") == 1
    print("✓ detail related prefers cover_url")


def test_detail_rejects_stored_html_and_non_http_source_links():
    article = {
        **{
            "id": "hostile",
            "title": "异常内容",
            "cover_url": "",
            "topic": "AI 前沿",
            "creator": "测试作者",
            "pub_date": "2026-07-31",
            "duration": 1,
            "platform": "Web",
            "score_total": None,
            "guest_info": [],
            "guests": "",
            "key_quotes": [],
            "summary": "",
            "why_watch": "",
            "key_insights": "",
        },
        "link": "javascript:alert(document.domain)",
        "summary_md": '<img src=x onerror="window.__detailProbe=1"> **安全正文**',
    }
    with patch.object(app_module, "load_archive_records", return_value=[article]), patch(
        "embeddings.related", return_value=[]
    ):
        response = app.test_client().get("/article/hostile")
        html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "<img src=x" not in html
    assert 'href="javascript:' not in html
    assert "<strong>安全正文</strong>" in html


def test_safe_markdown_drops_unsafe_link_without_orphan_html():
    rendered = str(app_module._render_markdown(
        "[危险](javascript:alert(document.domain)) [安全](https://example.com/read)"
    ))

    assert "javascript:" not in rendered
    assert '<a href="https://example.com/read">安全</a>' in rendered
    assert rendered.count("<a ") == rendered.count("</a>")


def test_detail_ignores_malformed_source_url_instead_of_returning_500():
    article = {
        "id": "malformed-link",
        "title": "链接异常的内容",
        "cover_url": "",
        "topic": "AI 前沿",
        "creator": "测试作者",
        "pub_date": "2026-07-31",
        "duration": 1,
        "link": "http://[",
        "platform": "Web",
        "score_total": None,
        "guest_info": [],
        "guests": "",
        "key_quotes": [],
        "summary_md": "**正文仍然可读**",
        "summary": "",
        "why_watch": "",
        "key_insights": "",
    }
    with patch.object(app_module, "load_archive_records", return_value=[article]), patch(
        "embeddings.related", return_value=[]
    ):
        response = app.test_client().get("/article/malformed-link")
        html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "http://[" not in html
    assert "<strong>正文仍然可读</strong>" in html


def test_custom_404_keeps_product_navigation_and_next_steps():
    client = app.test_client()
    response = client.get("/this-page-does-not-exist")
    html = response.get_data(as_text=True)
    assert response.status_code == 404
    assert "这条信息没有留下来" in html
    assert "返回今日判断" in html and "去问降噪" in html
    assert "每日判断" in html and "深度精选" in html and "问降噪" in html
    assert '<meta name="robots" content="noindex,nofollow">' in html


def test_every_blank_target_has_noopener_and_noreferrer():
    import re

    templates = Path(__file__).parent / "templates"
    for path in templates.glob("*.html"):
        source = path.read_text(encoding="utf-8")
        for tag in re.findall(r'<a\b[^>]*target="_blank"[^>]*>', source, re.DOTALL):
            rel = re.search(r'rel="([^"]+)"', tag)
            assert rel is not None, f"missing rel: {path.name}: {tag}"
            tokens = set(rel.group(1).split())
            assert {"noopener", "noreferrer"} <= tokens, \
                f"unsafe rel: {path.name}: {tag}"


def test_every_template_image_has_nonempty_alt_text():
    import re

    templates = Path(__file__).parent / "templates"
    for path in templates.glob("*.html"):
        source = path.read_text(encoding="utf-8")
        for tag in re.findall(r"<img\b[^>]*>", source, re.DOTALL):
            alt = re.search(r'alt="([^"]+)"', tag)
            assert alt is not None and alt.group(1).strip(), \
                f"missing alt: {path.name}: {tag}"


def test_global_keyboard_focus_ring_is_visible():
    css = (Path(__file__).parent / "static" / "css" / "theme-tokens.css").read_text(
        encoding="utf-8"
    )
    assert "a:focus-visible" in css
    assert "button:focus-visible" in css
    assert "input:focus-visible" in css
    assert "outline:" in css and "outline-offset:" in css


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
    test_archive_loader_omits_malformed_visible_metadata_without_rewriting_file()
    test_detail_related_prefers_cover_url()
    test_detail_rejects_stored_html_and_non_http_source_links()
    test_safe_markdown_drops_unsafe_link_without_orphan_html()
    test_detail_ignores_malformed_source_url_instead_of_returning_500()
    test_custom_404_keeps_product_navigation_and_next_steps()
    test_every_blank_target_has_noopener_and_noreferrer()
    test_every_template_image_has_nonempty_alt_text()
    test_global_keyboard_focus_ring_is_visible()
    test_ingest_status_passes_through_record_id()
    test_detail_quote_anchor()
    test_missing_attention_promote_does_not_write_positive_log()
    print("\n全部通过 ✅")
