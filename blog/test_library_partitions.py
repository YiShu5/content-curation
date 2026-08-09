"""Server-rendered library display partition tests.

Run: blog/.venv/bin/python blog/test_library_partitions.py
"""

import json
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))

import app as app_module
from app import app
import embeddings


def _css_rule(selector):
    """Return one selector body so the style contract stays locally scoped."""
    stylesheet = (Path(__file__).parent / "static" / "css" / "style.css").read_text(encoding="utf-8")
    match = re.search(rf"{re.escape(selector)}\s*\{{(?P<body>[^}}]*)\}}", stylesheet)
    assert match, f"missing CSS selector: {selector}"
    return match.group("body")


def _record(record_id, title, *, topic="AI 前沿", verdict="推荐"):
    return {
        "id": record_id,
        "title": title,
        "cover_url": "",
        "platform": "YouTube",
        "creator": "测试发布者",
        "pub_date": "2026-07-20",
        "duration": 32,
        "guests": "",
        "summary": "测试摘要",
        "topic": topic,
        "score_total": 70,
        "score_verdict": verdict,
        "scores": {},
        "key_quotes": [],
        "core_ideas": [],
        "key_insights": "",
        "why_watch": "",
        "link": "https://example.com/original",
    }


def _scope_file(root, records):
    path = Path(root) / "library-scopes.json"
    path.write_text(json.dumps({"version": 1, "records": records}), encoding="utf-8")
    return path


def _library(records, scope_path, suffix=""):
    original_path = app.config.get("LIBRARY_SCOPES_PATH")
    app.config["LIBRARY_SCOPES_PATH"] = str(scope_path)
    try:
        with patch.object(app_module, "load_archive_records", return_value=records):
            return app.test_client().get(f"/library{suffix}")
    finally:
        app.config["LIBRARY_SCOPES_PATH"] = original_path


def test_library_defaults_to_ai_core_and_preserves_loaded_order():
    records = [
        _record("cross", "跨界内容", verdict="必读"),
        _record("ai-second", "AI 内容（后）", topic="AI 产品"),
        _record("unmapped", "未映射内容"),
        _record("ai-first", "AI 内容（先）"),
    ]
    with TemporaryDirectory() as tmp:
        scopes = _scope_file(tmp, [
            {"id": "ai-first", "scope": "ai_core"},
            {"id": "ai-second", "scope": "ai_core"},
            {"id": "cross", "scope": "cross_domain"},
        ])
        html = _library(records, scopes).get_data(as_text=True)

    assert 'aria-current="page">AI 主内容 <span>2</span>' in html
    assert 'href="/library?scope=cross_domain">跨界深读 <span>1</span>' in html
    assert "AI 内容（后）" in html and "AI 内容（先）" in html
    assert html.index("AI 内容（后）") < html.index("AI 内容（先）")
    assert "跨界内容" not in html
    assert "未映射内容" not in html
    assert "全部 <span>2</span>" in html
    assert "AI 前沿 <span>1</span>" in html
    assert "AI 产品 <span>1</span>" in html
    assert 'data-filter-verdict="必读"' not in html
    print("✓ default AI partition is ordered, counted, and fail-closed")


def test_library_can_explicitly_enter_cross_domain_without_ai_records():
    records = [
        _record("ai", "AI 主内容卡"),
        _record("cross-second", "跨界内容（后）", topic="AI 商业"),
        _record("cross-first", "跨界内容（先）", topic="投资"),
    ]
    with TemporaryDirectory() as tmp:
        scopes = _scope_file(tmp, [
            {"id": "ai", "scope": "ai_core"},
            {"id": "cross-first", "scope": "cross_domain"},
            {"id": "cross-second", "scope": "cross_domain"},
        ])
        html = _library(records, scopes, "?scope=cross_domain").get_data(as_text=True)

    assert 'href="/library?scope=ai_core">AI 主内容 <span>1</span>' in html
    assert 'aria-current="page">跨界深读 <span>2</span>' in html
    assert "AI 主内容卡" not in html
    assert html.index("跨界内容（后）") < html.index("跨界内容（先）")
    assert "全部 <span>2</span>" in html
    assert "AI 商业 <span>1</span>" in html and "投资 <span>1</span>" in html
    print("✓ cross-domain partition is explicit and isolated")


def test_library_invalid_scope_falls_back_to_ai_core_without_unfiltered_content():
    records = [_record("ai", "AI 卡"), _record("cross", "跨界卡")]
    with TemporaryDirectory() as tmp:
        scopes = _scope_file(tmp, [
            {"id": "ai", "scope": "ai_core"},
            {"id": "cross", "scope": "cross_domain"},
        ])
        html = _library(records, scopes, "?scope=all").get_data(as_text=True)

    assert 'aria-current="page">AI 主内容' in html
    assert "AI 卡" in html
    assert "跨界卡" not in html
    print("✓ invalid display scope falls back conservatively")


def test_library_empty_partition_uses_the_normal_empty_state():
    with TemporaryDirectory() as tmp:
        scopes = _scope_file(tmp, [{"id": "ai", "scope": "ai_core"}])
        html = _library([_record("ai", "AI 卡")], scopes, "?scope=cross_domain").get_data(as_text=True)

    assert '<div class="empty-state">' in html
    print("✓ empty display partition renders the public empty state")


def test_unmapped_record_logs_its_id_and_invalid_config_fails_closed():
    records = [_record("mapped", "已映射"), _record("not-mapped", "未映射")]
    with TemporaryDirectory() as tmp:
        scopes = _scope_file(tmp, [{"id": "mapped", "scope": "ai_core"}])
        with patch.object(app_module.app.logger, "warning") as warning:
            html = _library(records, scopes).get_data(as_text=True)
        assert any("not-mapped" in str(call) for call in warning.call_args_list)
        assert "已映射" in html and "未映射" not in html

        bad_scopes = _scope_file(tmp, [{"id": "mapped", "scope": []}])
        with patch.object(app_module.app.logger, "error") as error:
            broken_response = _library(records, bad_scopes)
        assert error.called

    assert broken_response.status_code == 200
    broken_html = broken_response.get_data(as_text=True)
    assert 'aria-current="page">AI 主内容 <span>0</span>' in broken_html
    assert 'href="/library?scope=cross_domain">跨界深读 <span>0</span>' in broken_html
    assert '<div class="empty-state">' in broken_html
    assert "已映射" not in broken_html and "未映射" not in broken_html
    print("✓ unmapped IDs are logged and invalid config fails closed")


def test_active_library_scope_tab_uses_the_accessible_accent_token():
    rule = _css_rule('.library-scope-tabs a[aria-current="page"]')

    assert "background: var(--accent-hover);" in rule
    assert "border-color: var(--accent-hover);" in rule
    assert "color: #fff;" in rule
    print("✓ active scope tab uses the accessible accent token")


def test_search_keeps_unscoped_full_archive_results():
    record = _record("unmapped", "搜索仍可找到的内容")
    with TemporaryDirectory() as tmp:
        scopes = _scope_file(tmp, [])
        original_path = app.config.get("LIBRARY_SCOPES_PATH")
        app.config["LIBRARY_SCOPES_PATH"] = str(scopes)
        try:
            with patch.object(app_module, "load_archive_records", return_value=[record]), patch.object(
                embeddings, "search", return_value=[(record, 0.8)]
            ):
                html = app.test_client().get("/search?q=测试").get_data(as_text=True)
        finally:
            app.config["LIBRARY_SCOPES_PATH"] = original_path

    assert "搜索仍可找到的内容" in html
    assert "scope" not in record
    print("✓ search keeps full archive records without display scope mutation")


if __name__ == "__main__":
    test_library_defaults_to_ai_core_and_preserves_loaded_order()
    test_library_can_explicitly_enter_cross_domain_without_ai_records()
    test_library_invalid_scope_falls_back_to_ai_core_without_unfiltered_content()
    test_library_empty_partition_uses_the_normal_empty_state()
    test_unmapped_record_logs_its_id_and_invalid_config_fails_closed()
    test_active_library_scope_tab_uses_the_accessible_accent_token()
    test_search_keeps_unscoped_full_archive_results()
    print("\n全部通过 ✅")
