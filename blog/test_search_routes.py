"""Search product route tests."""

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


def test_empty_search_page_explains_value_and_has_clickable_examples():
    html = _client().get("/search").get_data(as_text=True)
    assert "一句话找回你需要的内容" in html
    assert "不只匹配标题" in html
    assert '<form' in html and 'name="q"' in html
    assert "/search?q=" in html
    assert "最近 Agent 产品有哪些值得复用的方法？" in html
    assert 'aria-current="page">问降噪' in html


def test_plain_search_renders_results_without_pretending_to_answer():
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.88)]
    ):
        html = _client().get("/search?q=Agent%20产品").get_data(as_text=True)
    assert "1 条相关内容" in html
    assert "Agent 产品设计复盘" in html
    assert "88%" in html
    assert "AI 基于检索材料整理" not in html


def test_empty_result_state_is_announced_without_pretending_to_answer():
    with patch.object(app_module, "load_archive_records", return_value=[]), patch.object(
        embeddings, "search", return_value=[]
    ):
        html = _client().get("/search?q=不存在的主题").get_data(as_text=True)
    assert 'class="empty-state" role="status"' in html
    assert "暂时没有找到" in html
    assert "AI 基于检索材料整理" not in html


def test_question_answer_maps_every_reference_to_a_real_link():
    bundle = {
        "answer": "这周更值得关注 Agent 的生产落地。[1] [2]",
        "citation_ids": ["1", "2"],
        "citations": {
            "1": {"title": RECORD["title"], "url": "/article/deep-one",
                  "source": "深度精选", "published_at": "2026-07-20", "is_external": False},
            "2": {"title": "官方发布 Agent 更新", "url": "https://official.example/news",
                  "source": "Official", "published_at": "2026-07-31", "is_external": True},
        },
    }
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.91)]
    ), patch.object(today_signal, "answer_query_bundle", return_value=bundle):
        html = _client().get("/search?q=这周Agent发生了什么？").get_data(as_text=True)
    assert "AI 基于检索材料整理" in html
    assert "[1]" in html and "[2]" in html
    assert 'href="/article/deep-one"' in html
    assert 'href="https://official.example/news"' in html
    assert 'target="_blank" rel="noopener noreferrer"' in html
    assert "2026-07-31" in html
    assert "回答中的编号对应下方来源" in html
    assert "事实与判断均以编号回指来源" not in html
    assert "AI 已整理，请按编号核对来源" in html
    assert "已生成带依据的综合回答" not in html
    assert "相关深度精选" in html
    assert "回答引用的深度精选" not in html


def test_answer_bundle_maps_valid_ids_from_server_retrieval_only():
    news = [
        {"title": "资讯一", "summary": "摘要", "url": "https://news.example/1", "source": "News", "score": 90},
        {"title": "资讯二", "summary": "摘要", "url": "https://news.example/2", "source": "News", "score": 80},
    ]
    with patch.object(today_signal, "fetch_aihot", return_value=news), patch.object(
        today_signal, "_chat_json", return_value={"answer": "结论来自材料。[1] [3]"}
    ):
        bundle = today_signal.answer_query_bundle("发生了什么？", [RECORD])
    assert bundle["citation_ids"] == ["1", "3"]
    assert list(bundle["citations"]) == ["1", "3"]
    assert bundle["citations"]["1"]["url"] == "/article/deep-one"
    assert bundle["citations"]["3"]["url"] == "https://news.example/2"
    assert bundle["citations"]["3"]["title"] == "资讯二"


def test_nonexistent_citation_ids_are_ignored_not_rendered():
    with patch.object(today_signal, "fetch_aihot", return_value=[]), patch.object(
        today_signal, "_chat_json", return_value={"answer": "有效判断。[1] 无效引用。[999]"}
    ):
        bundle = today_signal.answer_query_bundle("发生了什么？", [RECORD])

    assert bundle["citation_ids"] == ["1"]
    assert list(bundle["citations"]) == ["1"]
    assert "[999]" not in bundle["answer"]


def test_answer_without_valid_citations_explicitly_falls_back_to_plain_results():
    with patch.object(today_signal, "fetch_aihot", return_value=[]), patch.object(
        today_signal, "_chat_json", return_value={"answer": "只有不存在的引用。[999]"}
    ), patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.86)]
    ):
        response = _client().get("/search?q=发生了什么？")
        html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "AI 基于检索材料整理" not in html
    assert "AI 综合暂不可用，已显示普通搜索结果" in html
    assert "Agent 产品设计复盘" in html


def test_model_generated_url_never_enters_the_page():
    hostile = "https://attacker.example/invented"
    with patch.object(today_signal, "fetch_aihot", return_value=[]), patch.object(
        today_signal, "_chat_json", return_value={"answer": f"去看 {hostile}。[1]"}
    ), patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.86)]
    ):
        html = _client().get("/search?q=Agent怎么落地？").get_data(as_text=True)

    assert hostile not in html
    assert "AI 基于检索材料整理" not in html
    assert "AI 综合暂不可用，已显示普通搜索结果" in html


def test_model_reference_style_javascript_link_never_enters_the_page():
    hostile = "javascript:alert(document.domain)"
    answer = "可信判断。[1]\n\n[点击这里][payload]\n\n[payload]: " + hostile
    with patch.object(today_signal, "fetch_aihot", return_value=[]), patch.object(
        today_signal, "_chat_json", return_value={"answer": answer}
    ), patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.86)]
    ):
        html = _client().get("/search?q=Agent怎么落地？").get_data(as_text=True)

    assert hostile not in html
    assert 'href="javascript:' not in html


def test_model_reference_style_data_image_never_enters_the_page():
    hostile = "data:image/svg+xml;base64,PHN2ZyBvbmxvYWQ9YWxlcnQoMSk+"
    answer = "可信判断。[1]\n\n![伪造图片][payload]\n\n[payload]: " + hostile
    with patch.object(today_signal, "fetch_aihot", return_value=[]), patch.object(
        today_signal, "_chat_json", return_value={"answer": answer}
    ), patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.86)]
    ):
        html = _client().get("/search?q=Agent怎么落地？").get_data(as_text=True)

    assert hostile not in html
    assert 'src="data:' not in html


def test_invalid_server_citation_url_is_not_rendered_as_a_link():
    bundle = {
        "answer": "有依据的判断。[1]",
        "citation_ids": ["1"],
        "citations": {"1": {
            "title": "异常来源", "url": "javascript:alert(document.domain)",
            "source": "异常数据", "published_at": "2026-07-31", "is_external": True,
        }},
    }
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.91)]
    ), patch.object(today_signal, "answer_query_bundle", return_value=bundle):
        html = _client().get("/search?q=Agent怎么落地？").get_data(as_text=True)

    assert "javascript:" not in html
    assert "异常来源" not in html


def test_malformed_server_citation_url_falls_back_to_plain_results():
    bundle = {
        "answer": "不应该单独显示的断言。[1]",
        "citation_ids": ["1"],
        "citations": {"1": {
            "title": "格式异常来源", "url": "http://[",
            "source": "异常数据", "published_at": "2026-07-31", "is_external": True,
        }},
    }
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.91)]
    ), patch.object(today_signal, "answer_query_bundle", return_value=bundle):
        response = _client().get("/search?q=Agent怎么落地？")
        html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "AI 基于检索材料整理" not in html
    assert "AI 综合暂不可用，已显示普通搜索结果" in html
    assert "Agent 产品设计复盘" in html


def test_mixed_valid_and_invalid_citations_do_not_leave_orphan_claims():
    bundle = {
        "answer": "有效依据。[1] 无效依据。[2]",
        "citation_ids": ["1", "2"],
        "citations": {
            "1": {
                "title": RECORD["title"], "url": "/article/deep-one",
                "source": "深度精选", "published_at": "2026-07-20", "is_external": False,
            },
            "2": {
                "title": "格式异常来源", "url": "http://[",
                "source": "异常数据", "published_at": "2026-07-31", "is_external": True,
            },
        },
    }
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.91)]
    ), patch.object(today_signal, "answer_query_bundle", return_value=bundle):
        html = _client().get("/search?q=Agent怎么落地？").get_data(as_text=True)

    assert "AI 基于检索材料整理" not in html
    assert "AI 综合暂不可用，已显示普通搜索结果" in html
    assert "[2]" not in html


def test_answer_markdown_escapes_raw_html():
    bundle = {
        "answer": "<script>bad()</script> **有依据的判断** [1]",
        "citation_ids": ["1"],
        "citations": {"1": {
            "title": RECORD["title"], "url": "/article/deep-one",
            "source": "深度精选", "published_at": "2026-07-20", "is_external": False,
        }},
    }
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.91)]
    ), patch.object(today_signal, "answer_query_bundle", return_value=bundle):
        html = _client().get("/search?q=Agent怎么落地？").get_data(as_text=True)
    assert "<script>bad()" not in html
    assert "&lt;script&gt;bad()&lt;/script&gt;" in html
    assert "<strong>有依据的判断</strong>" in html


def test_answer_failure_falls_back_to_search_results():
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.77)]
    ), patch.object(today_signal, "answer_query_bundle", side_effect=RuntimeError("offline")):
        response = _client().get("/search?q=Agent怎么落地？")
        html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "Agent 产品设计复盘" in html
    assert "AI 基于检索材料整理" not in html
    assert "AI 综合暂不可用，已显示普通搜索结果" in html
    assert "offline" not in html


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"OK: {len(tests)} search route tests passed")
