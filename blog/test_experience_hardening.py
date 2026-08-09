"""Responsive, semantic navigation, and response-header regressions.

Run: blog/.venv/bin/python blog/test_experience_hardening.py
"""

import re
import sys
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))

import app as app_module
import embeddings
from app import app
from daily_issues import DailyIssueStore
from flask import render_template


ARTICLE = {
    "id": "mobile-detail",
    "title": "非常长且没有自然换行点的标题" * 10,
    "cover_url": "/cover-local/mobile-detail",
    "topic": "AI 前沿",
    "creator": "VeryLongPublisherNameWithoutNaturalBreaks" * 5,
    "pub_date": "2026-08-09",
    "duration": 20,
    "link": "https://example.com/original",
    "platform": "YouTube",
    "score_total": None,
    "score_verdict": "",
    "guest_info": [],
    "guests": "",
    "key_quotes": [],
    "summary_md": "正文",
    "summary": "正文",
    "why_watch": "",
    "key_insights": "",
}


def _client():
    app.config["TESTING"] = True
    return app.test_client()


def _nav(html):
    match = re.search(r'<nav class="site-nav"[^>]*>(.*?)</nav>', html, re.DOTALL)
    assert match, "primary navigation should render"
    return match.group(1)


def _target_blank_anchors(html):
    return re.findall(r"<a\b[^>]*\btarget=[\"']_blank[\"'][^>]*>", html, re.DOTALL)


def _unsafe_target_blank_anchors(html):
    unsafe = []
    for anchor in _target_blank_anchors(html):
        rel = re.search(r"\brel=[\"']([^\"']*)[\"']", anchor)
        tokens = set(rel.group(1).split()) if rel else set()
        if not {"noopener", "noreferrer"}.issubset(tokens):
            unsafe.append(anchor)
    return unsafe


def _topic(title="测试主题"):
    return {
        "topic_id": "topic-test",
        "rank": 1,
        "category": "AI 前沿",
        "title": title,
        "what_happened": "测试变化。",
        "discussion_focus": ["产品影响"],
        "why_ranked": "测试影响。",
        "sources": [{
            "source_id": "source-test",
            "title": "测试来源",
            "url": "https://example.com/source",
            "canonical_url": "https://example.com/source",
            "publisher": "测试媒体",
            "publisher_key": "test",
            "published_at": "2026-08-09T08:00:00+08:00",
            "is_primary": True,
            "verification_status": "readable",
        }],
    }


def test_detail_uses_one_main_landmark_and_safe_external_links():
    with patch.object(app_module, "load_archive_records", return_value=[ARTICLE]), patch.object(
        embeddings, "related", return_value=[]
    ):
        response = _client().get("/article/mobile-detail")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert html.count("<main") == 1
    assert '<article class="d-main">' in html
    assert '</article>' in html
    assert (
        'href="https://example.com/original" target="_blank" '
        'rel="noopener noreferrer" class="d-hero-link"'
    ) in html
    assert (
        'href="https://example.com/original" target="_blank" '
        'rel="noopener noreferrer">\u67e5\u770b\u539f\u59cb\u5185\u5bb9'
    ) in html
    assert f'alt="{ARTICLE["title"]}"' in html


def test_mobile_detail_css_resets_desktop_bleed_and_wraps_long_text():
    css = (Path(__file__).parent / "static" / "css" / "style.css").read_text(encoding="utf-8")
    start = css.index("@media (max-width: 600px)")
    end = css.index("/* \u2500\u2500 \u9876\u90e8\u8bed\u4e49\u641c\u7d22\u6846", start)
    mobile = css[start:end]

    hero_rule = re.search(r"\.d-hero\s*\{([^}]*)\}", mobile, re.DOTALL)
    assert hero_rule
    assert re.search(r"\bwidth\s*:\s*100%\s*;", hero_rule.group(1))
    assert re.search(r"\bmargin-left\s*:\s*0\s*;", hero_rule.group(1))
    assert re.search(
        r"\.d-hero-title[^}]*overflow-wrap\s*:\s*anywhere",
        mobile,
        re.DOTALL,
    )
    assert re.search(
        r"\.d-hero-info[^}]*min-width\s*:\s*0",
        mobile,
        re.DOTALL,
    )
    assert re.search(
        r"\.d-hero-info\s+span\s*,\s*\.d-hero-link[^}]*"
        r"overflow-wrap\s*:\s*anywhere",
        mobile,
        re.DOTALL,
    )


def test_primary_navigation_marks_only_the_current_product_section():
    original = {
        key: app.config.get(key)
        for key in ("DAILY_ISSUES_DIR", "BLOG_TIMEZONE", "TESTING")
    }
    with TemporaryDirectory() as tmp:
        try:
            app.config.update(
                DAILY_ISSUES_DIR=str(Path(tmp) / "daily-issues"),
                BLOG_TIMEZONE="Asia/Shanghai",
                TESTING=True,
            )
            store = DailyIssueStore(
                Path(app.config["DAILY_ISSUES_DIR"]), app.config["BLOG_TIMEZONE"]
            )
            store.publish(
                "2026-08-09",
                [_topic()],
                [],
                now=datetime(2026, 8, 9, 9, tzinfo=ZoneInfo("Asia/Shanghai")),
            )
            with patch.object(app_module, "load_archive_records", return_value=[]):
                client = _client()
                pages = {
                    "home": client.get("/").get_data(as_text=True),
                    "archive": client.get("/daily").get_data(as_text=True),
                    "issue": client.get("/daily/2026-08-09").get_data(as_text=True),
                    "topic": client.get("/topic/topic-test").get_data(as_text=True),
                    "library": client.get("/library").get_data(as_text=True),
                    "search": client.get("/search").get_data(as_text=True),
                }
                with patch.object(app_module, "load_archive_records", return_value=[ARTICLE]), patch.object(
                    embeddings, "related", return_value=[]
                ):
                    pages["detail"] = client.get("/article/mobile-detail").get_data(as_text=True)
        finally:
            app.config.update(original)

    assert 'aria-current="page"' not in _nav(pages["home"])
    assert 'href="/daily" aria-current="page"' in _nav(pages["archive"])
    assert 'href="/daily" aria-current="page"' in _nav(pages["issue"])
    assert 'href="/daily" aria-current="page"' in _nav(pages["topic"])
    assert 'href="/library" aria-current="page"' in _nav(pages["library"])
    assert 'href="/library" aria-current="page"' in _nav(pages["detail"])
    assert 'href="/search" aria-current="page"' in _nav(pages["search"])
    for page in ("archive", "issue", "topic", "library", "detail", "search"):
        assert _nav(pages[page]).count('aria-current="page"') == 1
    assert not _unsafe_target_blank_anchors(pages["issue"])


def test_security_headers_cover_existing_assets_and_hsts_is_https_only():
    client = _client()
    secure = client.get(
        "/search",
        base_url="https://noise.example",
        environ_overrides={"REMOTE_ADDR": "203.0.113.10"},
    )
    plain = client.get("/search", base_url="http://noise.example")
    proxied = client.get(
        "/search",
        base_url="http://noise.example",
        headers={"X-Forwarded-Proto": "https, http"},
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
    )
    proxied_ipv6 = client.get(
        "/search",
        base_url="http://noise.example",
        headers={"X-Forwarded-Proto": "https"},
        environ_overrides={"REMOTE_ADDR": "::1"},
    )
    untrusted_spoof = client.get(
        "/search",
        base_url="http://noise.example",
        headers={"X-Forwarded-Proto": "https"},
        environ_overrides={"REMOTE_ADDR": "203.0.113.10"},
    )
    wrong_first_proto = client.get(
        "/search",
        base_url="http://noise.example",
        headers={"X-Forwarded-Proto": "http, https"},
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
    )

    assert secure.headers.get("X-Content-Type-Options") == "nosniff"
    assert secure.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert secure.headers.get("X-Frame-Options") == "DENY"
    assert secure.headers.get("Strict-Transport-Security") == "max-age=31536000; includeSubDomains"
    assert proxied.headers.get("Strict-Transport-Security") == "max-age=31536000; includeSubDomains"
    assert proxied_ipv6.headers.get("Strict-Transport-Security") == "max-age=31536000; includeSubDomains"
    assert "Strict-Transport-Security" not in plain.headers
    assert "Strict-Transport-Security" not in untrusted_spoof.headers
    assert "Strict-Transport-Security" not in wrong_first_proto.headers

    csp = secure.headers.get("Content-Security-Policy", "")
    expected_directives = (
        "default-src 'self'",
        "img-src 'self' data: https:",
        "media-src 'self' https:",
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
        "font-src 'self' data: https://fonts.gstatic.com",
        "script-src 'self' 'unsafe-inline'",
        "connect-src 'self' https://fonts.googleapis.com https://fonts.gstatic.com",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    )
    for directive in expected_directives:
        assert directive in csp


def test_security_headers_preserve_admin_no_store_and_real_404s():
    client = _client()
    admin = client.get("/admin/login", base_url="https://noise.example")
    missing_article = client.get("/article/not-found", base_url="https://noise.example")
    missing_topic = client.get("/topic/not-found", base_url="https://noise.example")

    assert admin.headers.get("Cache-Control") == "no-store"
    assert admin.headers.get("X-Content-Type-Options") == "nosniff"
    assert missing_article.status_code == 404
    assert missing_topic.status_code == 404
    assert missing_article.headers.get("Content-Security-Policy")
    assert missing_topic.headers.get("Content-Security-Policy")


def test_primary_controls_have_a_visible_keyboard_focus_rule():
    css = (Path(__file__).parent / "static" / "css" / "daily.css").read_text(encoding="utf-8")
    assert re.search(
        r"\.site-nav\s+a:focus-visible[^}]*outline\s*:\s*[^;]+;",
        css,
        re.DOTALL,
    )
    assert re.search(
        r"button:focus-visible[^}]*outline\s*:\s*[^;]+;",
        css,
        re.DOTALL,
    )
    style_css = (Path(__file__).parent / "static" / "css" / "style.css").read_text(encoding="utf-8")
    assert re.search(
        r"\.pocket-panel:focus-within\s*\{[^}]*"
        r"(?:outline|box-shadow|border-color)\s*:\s*[^;]+;",
        style_css,
        re.DOTALL,
    )


def test_every_template_target_blank_link_has_noopener_and_noreferrer():
    template_root = Path(__file__).parent / "templates"
    all_anchors = []
    unsafe = []
    for template in sorted(template_root.rglob("*.html")):
        html = template.read_text(encoding="utf-8")
        anchors = _target_blank_anchors(html)
        all_anchors.extend((template.name, anchor) for anchor in anchors)
        unsafe.extend((template.name, anchor) for anchor in _unsafe_target_blank_anchors(html))

    assert len(all_anchors) >= 11
    assert not unsafe, unsafe


def test_rendered_signal_links_keep_safe_new_tab_relationships():
    external_deep = {
        "slot": "first", "is_breaking": False, "item_id": "external-deep",
        "title": "外部深度条目", "url": "https://example.com/news-1", "source": "测试",
        "links": [{
            "record_id": "", "deeplink": "https://example.com/deep", "quote": "一句金句",
            "quote_speaker": "作者", "title": "外部深度内容", "platform": "YouTube", "ts": "01:20",
        }],
    }
    local_deep = {
        "slot": "second", "is_breaking": False, "item_id": "local-deep",
        "title": "库内深度条目", "url": "https://example.com/news-2", "source": "测试",
        "links": [{
            "record_id": "mobile-detail", "deeplink": "https://example.com/original", "quote": "",
            "title": "库内深度内容", "platform": "YouTube", "ts": "",
        }],
    }
    suggested = {
        "slot": "third", "is_breaking": False, "item_id": "suggested",
        "title": "外部视频条目", "url": "https://example.com/news-3", "source": "测试",
        "links": [],
        "suggest": {
            "id": "video-1", "url": "https://example.com/video", "title": "补充视频",
            "channel": "频道", "dur_min": 12, "published": "2026-08-09",
            "from_whitelist": True, "complement_reason": "补齐背景",
        },
    }
    breaking = {
        "slot": "breaking", "is_breaking": True, "item_id": "breaking",
        "title": "大新闻", "url": "https://example.com/breaking", "source": "测试", "links": [],
    }
    attention = [{
        "item_id": "attention", "title": "热议", "url": "https://example.com/attention",
        "source": "测试", "summary": "摘要", "buzz_reason": "讨论升温",
    }]
    with app.test_request_context("/"):
        html = render_template(
            "_signals.html",
            signal_meta={"window_hours": 48},
            signals=[external_deep, local_deep, suggested],
            breaking=breaking,
            attention=attention,
        )

    anchors = _target_blank_anchors(html)
    assert len(anchors) >= 8
    assert not _unsafe_target_blank_anchors(html)


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"\u2713 {test.__name__}")
    print(f"\nOK: {len(tests)} experience-hardening tests passed")
