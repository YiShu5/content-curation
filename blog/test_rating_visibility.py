"""Public rating credibility tests for library, search, and detail pages.

Run: blog/.venv/bin/python blog/test_rating_visibility.py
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


DISCLAIMER = "AI 初评仅用于阅读优先级，不代表事实核验或人工审定。"


def _record(record_id="rated-item", *, verdict="强烈推荐", score_total=88, scores=None):
    return {
        "id": record_id,
        "title": "一篇值得阅读的深度内容",
        "cover_url": "",
        "platform": "YouTube",
        "creator": "测试上传者",
        "pub_date": "2026-07-20",
        "duration": 32,
        "guests": "",
        "summary": "这是不包含评分数字的摘要。",
        "summary_md": "这是不包含评分数字的正文。",
        "topic": "AI 产品",
        "score_total": score_total,
        "score_verdict": verdict,
        "scores": scores if scores is not None else {
            "insight": {"score": 41, "reason": "洞察较深"},
            "source": {"score": 22, "reason": "信源清晰"},
            "storytelling": {"score": 25, "reason": "表达流畅"},
        },
        "key_quotes": [],
        "core_ideas": [],
        "key_insights": "",
        "why_watch": "提供可复用的产品判断方法。",
        "guest_info": [],
        "link": "https://example.com/original",
    }


def _scope_file(root, record_ids):
    path = Path(root) / "library-scopes.json"
    path.write_text(json.dumps({
        "version": 1,
        "records": [{"id": record_id, "scope": "ai_core"} for record_id in record_ids],
    }), encoding="utf-8")
    return path


def _library(records):
    with TemporaryDirectory() as tmp:
        scopes = _scope_file(tmp, [record["id"] for record in records])
        original_path = app.config.get("LIBRARY_SCOPES_PATH")
        app.config["LIBRARY_SCOPES_PATH"] = str(scopes)
        try:
            with patch.object(app_module, "load_archive_records", return_value=records):
                response = app.test_client().get("/library")
        finally:
            app.config["LIBRARY_SCOPES_PATH"] = original_path
    return response


def _search(record, similarity=0.73):
    with patch.object(app_module, "load_archive_records", return_value=[record]), patch.object(
        embeddings, "search", return_value=[(record, similarity)]
    ):
        return app.test_client().get("/search?q=AI%20产品")


def _detail(record, related=None):
    with patch.object(app_module, "load_archive_records", return_value=[record]), patch.object(
        embeddings, "related", return_value=related or []
    ):
        return app.test_client().get(f"/article/{record['id']}")


def _assert_no_precise_content_score(html, *, allowed_similarity_pct=None):
    if allowed_similarity_pct is None:
        assert "88" not in html
    else:
        similarity_text = f"{allowed_similarity_pct}% 相似"
        assert similarity_text in html
        html_without_similarity = html.replace(similarity_text, "", 1)
        assert str(allowed_similarity_pct) not in html_without_similarity
    assert "88/100" not in html
    assert "88 分" not in html
    assert "88分" not in html
    assert "总分" not in html
    assert "洞察 41" not in html
    assert "信源 22" not in html
    assert "故事 25" not in html
    assert "可读 25" not in html
    assert "card-score-bars" not in html
    assert "--pct:" not in html
    sensitive_attributes = re.findall(
        r"\b(?:title|aria-label|data-[\w-]+|style)=\"[^\"]*\"", html
    )
    assert all("88" not in attribute for attribute in sensitive_attributes), sensitive_attributes
    assert all("41" not in attribute for attribute in sensitive_attributes), sensitive_attributes
    assert all("22" not in attribute for attribute in sensitive_attributes), sensitive_attributes
    assert all("25" not in attribute for attribute in sensitive_attributes), sensitive_attributes


def test_library_uses_ai_verdict_without_precise_scores():
    response = _library([_record()])
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "AI 初评 · 强烈推荐" in html
    assert DISCLAIMER in html
    assert 'aria-label="AI 初评筛选"' in html
    assert '<span class="filter-label">AI 初评</span>' in html
    assert "质量评级筛选" not in html
    _assert_no_precise_content_score(html)


def test_detail_uses_declared_verdict_instead_of_deriving_from_total():
    response = _detail(_record())
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "AI 初评 · 强烈推荐" in html
    assert DISCLAIMER in html
    _assert_no_precise_content_score(html)


def test_search_keeps_similarity_distinct_from_ai_verdict():
    response = _search(_record(), similarity=0.88)
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "AI 初评 · 强烈推荐" in html
    assert DISCLAIMER in html
    assert "88% 相似" in html
    assert 'title="搜索语义相似度"' in html
    assert "AI 初评 · 88" not in html
    _assert_no_precise_content_score(html, allowed_similarity_pct=88)


def test_related_similarity_remains_visible_without_using_generic_score_field():
    article = _record()
    related = _record("related-item", verdict="推荐", score_total=70, scores={})
    response = _detail(article, related=[(related, 0.64)])
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "64% 相似" in html
    assert "AI 初评 · 64" not in html


def test_unknown_verdict_is_hidden_and_not_inferred_from_high_score():
    record = _record(verdict="超级推荐", score_total=99)
    library_html = _library([record]).get_data(as_text=True)
    detail_html = _detail(record).get_data(as_text=True)
    search_html = _search(record).get_data(as_text=True)

    for html in (library_html, detail_html, search_html):
        assert "超级推荐" not in html
        assert "AI 初评 ·" not in html
        assert "99" not in html
    assert DISCLAIMER in detail_html
    assert DISCLAIMER not in search_html


def test_detail_without_verdict_keeps_disclaimer_without_inventing_rating():
    record = _record(verdict="", score_total=88)
    html = _detail(record).get_data(as_text=True)

    assert DISCLAIMER in html
    assert "AI 初评 ·" not in html
    assert "88" not in html
    assert "0分" not in html


def test_missing_scores_never_render_zero_but_valid_verdict_remains():
    record = _record(score_total=None, scores={})
    html = _detail(record).get_data(as_text=True)

    assert "AI 初评 · 强烈推荐" in html
    assert "0 分" not in html
    assert "0分" not in html
    assert "/100" not in html
    assert "/50" not in html
    assert "/25" not in html


def test_search_without_legal_verdict_has_no_rating_disclaimer_but_keeps_similarity():
    record = _record(verdict="")
    html = _search(record, similarity=0.61).get_data(as_text=True)

    assert "AI 初评 ·" not in html
    assert DISCLAIMER not in html
    assert "61% 相似" in html
    assert "AI 初评 · 61" not in html


if __name__ == "__main__":
    tests = [
        value for name, value in sorted(globals().copy().items())
        if name.startswith("test_") and callable(value)
    ]
    for test in tests:
        test()
    print("\n全部通过 ✅")
