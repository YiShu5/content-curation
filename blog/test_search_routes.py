"""Regression tests for server-controlled search answers and citations."""

import html as html_lib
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


def _generated_bundle(answer):
    with patch.object(today_signal, "fetch_aihot", return_value=[]), patch.object(
        today_signal, "_chat_json", return_value={"answer": answer}
    ):
        return today_signal.answer_query_bundle("这次发布值得关注吗？", [RECORD])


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


def test_model_authored_html_invalidates_answer():
    assert _generated_bundle("<script>bad()</script> 判断。[1]") == {
        "answer": "", "citation_ids": [], "citations": {},
    }


def test_model_authored_non_http_and_opaque_urls_invalidate_answer():
    for authored_url in (
        "ftp://attacker.example/file",
        "javascript:alert(document.domain)",
        "data:text/html,bad",
    ):
        assert _generated_bundle(f"去看 {authored_url}。[1]") == {
            "answer": "", "citation_ids": [], "citations": {},
        }


def test_generic_ascii_schemes_and_encoded_variants_fail_closed():
    hostile_answers = (
        "ssh:2130706433 [1]",
        "custom:payload [1]",
        "SSH:PAYLOAD [1]",
        "-custom:payload [1]",
        "_custom:payload [1]",
        "s%73h:2130706433 [1]",
        "custom%3Apayload [1]",
        "ssh&#58;2130706433 [1]",
        "custom&#x3a;payload [1]",
        "custom%253Apayload [1]",
        ("a" * 33) + ":opaque [1]",
        ("A" * 64) + ":opaque [1]",
    )
    for answer in hostile_answers:
        assert today_signal.validated_answer_text(answer, ["1"]) == ""

    for answer in ("Seedance 2.5 已发布。[1]", "GPT-5.6 值得关注。[1]"):
        assert today_signal.validated_answer_text(answer, ["1"]) == answer


def test_model_authored_bare_domain_invalidates_answer():
    assert _generated_bundle("去看 attacker.example/path。[1]") == {
        "answer": "", "citation_ids": [], "citations": {},
    }


def test_model_authored_site_path_invalidates_answer():
    assert _generated_bundle("去看 /article/fake。[1]") == {
        "answer": "", "citation_ids": [], "citations": {},
    }


def test_model_authored_protocol_relative_and_local_urls_invalidate_answer():
    for authored_url in (
        "//127.0.0.1/private",
        "//localhost/private",
        "127.0.0.1/private",
        "localhost/private",
    ):
        assert _generated_bundle(f"去看 {authored_url}。[1]") == {
            "answer": "", "citation_ids": [], "citations": {},
        }


def test_decoded_angle_and_slash_delimiters_fail_closed():
    hostile_answers = (
        "x<y [1]",
        "x>y [1]",
        "10//2=5。[1]",
        "A/B 测试。[1]",
        "path\\name 测试。[1]",
        "x&lt;y [1]",
        "x%3Cy [1]",
        "x%253Ey [1]",
        "path%2Fprivate [1]",
        "path%255Cprivate [1]",
        "%26lt%3Bscript%26gt%3B [1]",
    )
    for answer in hostile_answers:
        assert today_signal.validated_answer_text(answer, ["1"]) == ""


def test_html_and_excessive_decoding_still_fail_closed():
    deeply_encoded = "<svg onload=bad>"
    for _ in range(8):
        deeply_encoded = html_lib.escape(deeply_encoded)
    for answer in (
        "<script>bad()</script> [1]",
        "&lt;img src=x&gt; [1]",
        "&#60;svg&#62; [1]",
        deeply_encoded + " [1]",
    ):
        assert today_signal.validated_answer_text(answer, ["1"]) == ""


def test_bare_ascii_and_idna_domains_fail_closed_without_slashes():
    for answer in (
        "网址：evil.example [1]",
        "请看（evil.example）[1]",
        "重点，evil.example。[1]",
        "【evil.example】[1]",
        "evil.example:8443 [1]",
        "evil.example:99999 [1]",
        "-evil.example [1]",
        "evil.example- [1]",
        "valid-internal-hyphen.example [1]",
        "例子.测试 [1]",
        "evil．example [1]",
        "evil｡example [1]",
        "2130706433:80 [1]",
        "127.1:80 [1]",
        "0177.0.0.1:80 [1]",
        "0x7f000001:80 [1]",
        "[::1]:80 [1]",
        "24:00 [1]",
        "23:60 [1]",
        "12:30.evil.example [1]",
        "12:30.evil [1]",
        "12:30:45 [1]",
        "今天12:30.evil [1]",
    ):
        assert today_signal.validated_answer_text(answer, ["1"]) == ""


def test_scoped_ipv6_hosts_fail_closed_raw_and_percent_encoded():
    for answer in (
        "地址 [::1%eth0]:80 [1]",
        "地址 [::1%25eth0]:80 [1]",
        "地址 [fe80::1%25en0] [1]",
    ):
        assert today_signal.validated_answer_text(answer, ["1"]) == ""


def test_normal_prose_version_markdown_and_citations_remain_allowed():
    answers = (
        "Seedance 2.5 已发布。[1]",
        "今天发布新模型。结果值得关注。[1]",
        "例子。测试只是两个中文词。[1]",
        "今天 12:30 发布。[1]",
        "今天 12:30。发布。[1]",
        "会议时间 08:35。[1]",
        "今天从 00:00 开始。[1]",
        "今天到 23:59 结束。[1]",
        "**结论**\n- 能力明显提升\n- 值得关注 [1]",
        "版本从 2.5 升级到 3.0。[1]",
    )
    for answer in answers:
        assert today_signal.validated_answer_text(answer, ["1"]) == answer


def test_markdown_links_remain_fail_closed_without_literal_slashes():
    for answer in (
        "参考 [任意链接](opaque-reference) [1]",
        "参考 [](opaque-reference) [1]",
        "参考 [a [b]](opaque-reference) [1]",
        "参考 [任意链接][ref]\n\n[ref]: opaque-reference [1]",
        "参考 [任意链接][]\n\n[任意链接]: opaque-reference [1]",
    ):
        assert today_signal.validated_answer_text(answer, ["1"]) == ""


def test_long_dotted_nonmatch_is_linear_bounded_and_overlong_answer_fails_closed():
    dotted_nonmatch = ("a." * 100) + "1"
    bracket_nonmatch = ("[" * 11_990) + "[1]"
    bounded = _generated_bundle(f"{dotted_nonmatch} 是版本标识。[1]")
    overlong = _generated_bundle(("正常判断。" + "a" * 20000) + "[1]")

    assert bounded["answer"] == f"{dotted_nonmatch} 是版本标识。[1]"
    assert bounded["citation_ids"] == ["1"]
    assert today_signal.validated_answer_text(
        bracket_nonmatch,
        ["1"],
    ) == bracket_nonmatch
    assert overlong == {"answer": "", "citation_ids": [], "citations": {}}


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
    assert (
        '<a class="answer-citation" href="https://official.example/news" '
        'target="_blank" rel="noopener noreferrer">[1]</a>'
    ) in html


def test_internal_answer_marker_links_to_server_owned_same_site_path():
    bundle = _valid_bundle("优先看原始材料。[1]")
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.91)]
    ), patch.object(
        today_signal, "answer_query_bundle", return_value=bundle, create=True
    ):
        html = _client().get("/search?q=Agent怎么落地？").get_data(as_text=True)

    marker = '<a class="answer-citation" href="/article/deep-one">[1]</a>'
    assert marker in html
    assert marker.replace(">[1]", ' target="_blank">[1]') not in html


def test_search_route_rejects_model_html_instead_of_rendering_escaped_answer():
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
    assert "&lt;script&gt;bad()&lt;/script&gt;" not in html
    assert "<strong>有依据的判断</strong>" not in html
    assert "AI 综合暂不可用，已显示普通搜索结果" in html


def test_search_route_rejects_entity_encoded_model_html_and_falls_back():
    hostile_answer = "&lt;img src=x&gt; 有依据的判断。[1]"
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.91)]
    ), patch.object(
        today_signal, "answer_query_bundle",
        return_value=_valid_bundle(hostile_answer), create=True,
    ):
        html = _client().get("/search?q=Agent怎么落地？").get_data(as_text=True)

    assert "AI 基于检索材料整理" not in html
    assert "AI 综合暂不可用，已显示普通搜索结果" in html


def test_search_route_rejects_bare_model_domain_and_keeps_plain_results():
    hostile_answer = "-evil.example [1]"
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.91)]
    ), patch.object(
        today_signal, "answer_query_bundle",
        return_value=_valid_bundle(hostile_answer), create=True,
    ):
        html = _client().get("/search?q=Agent怎么落地？").get_data(as_text=True)

    assert "-evil.example" not in html
    assert 'href="https://evil.example"' not in html
    assert "AI 综合暂不可用，已显示普通搜索结果" in html
    assert RECORD["title"] in html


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


def test_safe_url_enforces_externality_direction():
    assert app_module._safe_url(
        "https://official.example/news", external_only=True
    ) == "https://official.example/news"
    assert app_module._safe_url(
        "/article/deep-one", external_only=False
    ) == "/article/deep-one"

    for unsafe_external in (
        "/article/deep-one",
        "//attacker.example/path",
        "javascript:alert(1)",
        "data:text/html,bad",
        "ftp://attacker.example/file",
    ):
        assert app_module._safe_url(unsafe_external, external_only=True) == ""

    for unsafe_internal in (
        "https://attacker.example/path",
        "//attacker.example/path",
        "/\\attacker.example/path",
        "/article/../admin",
        "/article/%2e%2e/admin",
        "/article/%252e%252e/admin",
        "/article/safe%2fid",
        "/article/safe%252fid",
        "/article/safe%5cid",
        "/article/safe%255cid",
        "/article/safe%0aid",
        "/article/safe%250aid",
        "javascript:alert(1)",
        "data:text/html,bad",
    ):
        assert app_module._safe_url(unsafe_internal, external_only=False) == ""


def test_malicious_record_id_cannot_create_internal_citation_path():
    for record_id in ("../admin", "safe/../../admin", "%2e%2e/admin"):
        record = dict(RECORD, id=record_id)
        with patch.object(today_signal, "fetch_aihot", return_value=[]), patch.object(
            today_signal, "_chat_json", return_value={"answer": "判断。[1]"}
        ):
            bundle = today_signal.answer_query_bundle("这次发布值得关注吗？", [record])

        assert bundle == {"answer": "", "citation_ids": [], "citations": {}}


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
