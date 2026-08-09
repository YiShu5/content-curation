"""Regression tests for server-controlled search answers and citations."""

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))

import app as app_module
from app import app
import embeddings
import today_signal


RECORD = {
    "id": "deep-one",
    "title": "Agent 产品设计复盘",
    "cover_url": "",
    "platform": "YouTube",
    "creator": "测试作者",
    "pub_date": "2026-07-20",
    "duration": 32,
    "guests": "",
    "summary": "这是一段可复用的 Agent 产品设计经验。",
    "topic": "AI 产品",
    "score_total": 82,
    "score_verdict": "强烈推荐",
    "scores": {},
    "key_quotes": [],
    "core_ideas": [],
    "key_insights": "",
    "why_watch": "",
    "link": "https://example.com/original",
}


def _client():
    app.config["TESTING"] = True
    return app.test_client()


def _valid_bundle(answer="**有依据的判断** [1]"):
    return {
        "answer": answer,
        "citation_ids": ["1"],
        "citations": {"1": {
            "title": RECORD["title"],
            "url": "/article/deep-one",
            "source": "深度精选",
            "published_at": "2026-07-20",
            "is_external": False,
        }},
    }


def test_answer_bundle_maps_only_valid_server_retrieval_ids():
    news = [{
        "title": "资讯一", "summary": "摘要", "url": "https://news.example/1",
        "source": "News", "score": 90,
    }]
    with patch.object(today_signal, "fetch_aihot", return_value=news), patch.object(
        today_signal, "_chat_json", return_value={"answer": "结论。[1] [2] [999]"}
    ):
        bundle = today_signal.answer_query_bundle("发生了什么？", [RECORD])

    assert bundle["citation_ids"] == ["1", "2"]
    assert list(bundle["citations"]) == ["1", "2"]
    assert bundle["citations"]["1"]["url"] == "/article/deep-one"
    assert bundle["citations"]["2"]["url"] == "https://news.example/1"
    assert "[999]" not in bundle["answer"]


def test_model_generated_arbitrary_url_invalidates_answer():
    hostile = "https://attacker.example/invented"
    with patch.object(today_signal, "fetch_aihot", return_value=[]), patch.object(
        today_signal, "_chat_json", return_value={"answer": f"去看 {hostile}。[1]"}
    ):
        bundle = today_signal.answer_query_bundle("Agent怎么落地？", [RECORD])

    assert bundle == {"answer": "", "citation_ids": [], "citations": {}}


def test_result_page_keeps_search_input_and_renders_safe_external_citation_attributes():
    bundle = {
        "answer": "值得关注。[1]",
        "citation_ids": ["1"],
        "citations": {"1": {
            "title": "官方更新", "url": "https://official.example/news",
            "source": "Official", "published_at": "2026-07-31", "is_external": True,
        }},
    }
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.91)]
    ), patch.object(
        today_signal, "answer_query_bundle", return_value=bundle, create=True
    ), patch.object(today_signal, "answer_query", return_value=bundle["answer"]):
        html = _client().get("/search?q=Agent怎么落地？").get_data(as_text=True)

    assert '<form' in html and 'type="search"' in html and 'name="q"' in html
    assert 'value="Agent怎么落地？"' in html
    assert 'href="https://official.example/news"' in html
    assert 'target="_blank" rel="noopener noreferrer"' in html


def test_answer_markdown_escapes_raw_html_and_keeps_emphasis():
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.91)]
    ):
        hostile_answer = "<script>bad()</script> **有依据的判断** [1]"
        with patch.object(
            today_signal, "answer_query_bundle",
            return_value=_valid_bundle(hostile_answer), create=True,
        ), patch.object(today_signal, "answer_query", return_value=hostile_answer):
            html = _client().get("/search?q=Agent怎么落地？").get_data(as_text=True)

    assert "<script>bad()" not in html
    assert "&lt;script&gt;bad()&lt;/script&gt;" in html
    assert "<strong>有依据的判断</strong>" in html


def test_invalid_server_citation_url_falls_back_to_plain_results():
    bundle = _valid_bundle("不应单独显示。[1]")
    bundle["citations"]["1"]["url"] = "javascript:alert(document.domain)"
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.91)]
    ), patch.object(
        today_signal, "answer_query_bundle", return_value=bundle, create=True
    ), patch.object(today_signal, "answer_query", return_value=""):
        html = _client().get("/search?q=Agent怎么落地？").get_data(as_text=True)

    assert "javascript:" not in html
    assert "AI 综合暂不可用，已显示普通搜索结果" in html
    assert RECORD["title"] in html


def test_llm_failure_falls_back_to_plain_results_without_leaking_error():
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.77)]
    ), patch.object(
        today_signal, "answer_query_bundle", side_effect=RuntimeError("offline secret"),
        create=True,
    ), patch.object(
        today_signal, "answer_query", side_effect=RuntimeError("offline secret")
    ):
        response = _client().get("/search?q=Agent怎么落地？")
        html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert RECORD["title"] in html
    assert "AI 综合暂不可用，已显示普通搜索结果" in html
    assert "offline secret" not in html


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"OK: {len(tests)} search route tests passed")
