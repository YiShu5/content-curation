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


def test_unicode_percent_encoded_and_ipv6_network_paths_invalidate_answer():
    for authored_url in (
        "//例子.测试/private",
        "//%31%32%37%2e0%2e0%2e1/private",
        "//[::1]/private",
        "//localhost:5055/private",
    ):
        assert _generated_bundle(f"去看 {authored_url}。[1]") == {
            "answer": "", "citation_ids": [], "citations": {},
        }


def test_network_path_syntax_rejects_unusual_authorities_and_slash_runs():
    for authored_url in (
        "//2130706433/private",
        "//127.1/private",
        "//0177.0.0.1/private",
        "///evil.example/private",
        "url=//evil.example/path",
        "见//evil.example/path",
        "word,//evil.example/path",
    ):
        assert _generated_bundle(f"去看 {authored_url}。[1]") == {
            "answer": "", "citation_ids": [], "citations": {},
        }


def test_floor_division_exception_rejects_url_suffixes():
    for authored_url in (
        "10//2130706433:80/private",
        "10//2?next=evil.example",
        "10//2#fragment",
        "10//2\\private",
        "10//2=evil.example/private",
        "10//2+127.0.0.1/private",
        "10//2-127.example/private",
        "10//2+127.example/private",
    ):
        assert _generated_bundle(f"去看 {authored_url}。[1]") == {
            "answer": "", "citation_ids": [], "citations": {},
        }


def test_floor_division_keeps_normal_arithmetic_and_decimals():
    for answer in (
        "10//2-1。[1]",
        "10//2+1.5。[1]",
        "10//2=5.0。[1]",
    ):
        bundle = _generated_bundle(answer)
        assert bundle["answer"] == answer
        assert bundle["citation_ids"] == ["1"]


def test_floor_punctuation_run_requires_a_real_boundary():
    for answer in (
        "10//2=5!!evil.example/private。[1]",
        "10//2=5.,evil.example/private。[1]",
        "10//2=5)]evil.example/private。[1]",
    ):
        assert _generated_bundle(answer) == {
            "answer": "", "citation_ids": [], "citations": {},
        }


def test_floor_chinese_punctuation_can_start_chinese_prose():
    for answer in (
        "10//2=5，因此结果成立。[1]",
        "10//2=5。结果成立。[1]",
        "10//2=5!! 结果成立。[1]",
    ):
        bundle = _generated_bundle(answer)
        assert bundle["answer"] == answer
        assert bundle["citation_ids"] == ["1"]


def test_floor_chinese_punctuation_cannot_hide_idna_authority():
    for answer in (
        "10//2130706433。例子.测试/private。[1]",
        "10//2130706433。例子。测试/private。[1]",
        "10//2130706433。例子．测试/private。[1]",
        "10//2130706433。例子｡测试/private。[1]",
    ):
        assert today_signal.validated_answer_text(answer, ["1"]) == ""

    normal_prose = "10//2=5。结果成立。[1]"
    assert today_signal.validated_answer_text(
        normal_prose,
        ["1"],
    ) == normal_prose


def test_encoded_and_incomplete_model_html_invalidates_answer():
    for authored_html in (
        "&lt;img src=x&gt;",
        "&#60;script&#62;bad&#60;/script&#62;",
        "&#x3c;img src=x&#x3e;",
        "&amp;lt;img src=x&amp;gt;",
        "<img src=x",
    ):
        assert _generated_bundle(f"{authored_html} 判断。[1]") == {
            "answer": "", "citation_ids": [], "citations": {},
        }


def test_unknown_svg_mathml_and_deeply_encoded_html_invalidate_answer():
    deeply_encoded = "<svg onload=bad>"
    for _ in range(8):
        deeply_encoded = html_lib.escape(deeply_encoded)
    for authored_html in (
        "<svg onload=bad>",
        "<math><mi>x</mi></math>",
        "<a>",
        "<unknown data-x=1>",
        "<svg onload=bad",
        "text<svg onload=bad",
        "text<a hidden",
        "text<a 隐藏",
        "text<a @click=bad",
        "&lt;svg onload=bad&gt;",
        deeply_encoded,
    ):
        assert _generated_bundle(f"{authored_html} 判断。[1]") == {
            "answer": "", "citation_ids": [], "citations": {},
        }


def test_embedded_complete_html_tags_invalidate_answer():
    for authored_html in (
        "text<script>x",
        "text<img>x",
        "text<a>x",
        "text</a>x",
        "text<a/>x",
        "text<custom-element>x",
    ):
        assert _generated_bundle(f"{authored_html} [1]") == {
            "answer": "", "citation_ids": [], "citations": {},
        }


def test_multiline_complete_html_tags_invalidate_answer():
    for authored_html in ("text<script\nx>y", "text<a\nx>y"):
        assert _generated_bundle(f"{authored_html} [1]") == {
            "answer": "", "citation_ids": [], "citations": {},
        }


def test_standard_single_character_tags_never_use_multiline_comparison_exception():
    for tag_name in ("a", "b", "i", "p", "q", "s", "u"):
        assert _generated_bundle(f"x<{tag_name}\nb>c [1]") == {
            "answer": "", "citation_ids": [], "citations": {},
        }


def test_standard_single_character_tags_with_boolean_attributes_fail_closed():
    hostile_answers = [
        f"x<{tag_name.upper()} AND b>c [1]"
        for tag_name in ("a", "b", "i", "p", "q", "s", "u")
    ]
    hostile_answers.extend(("x<a AnD b>c [1]", "x<a or q>c [1]"))
    for answer in hostile_answers:
        assert today_signal.validated_answer_text(answer, ["1"]) == ""

    normal_comparison = "x<y AND b>c [1]"
    assert today_signal.validated_answer_text(
        normal_comparison,
        ["1"],
    ) == normal_comparison


def test_incomplete_comparison_clauses_invalidate_answer():
    for authored_html in (
        "text<a and @click=bad",
        "text<a and",
        "text<a 隐藏",
    ):
        assert _generated_bundle(f"{authored_html} [1]") == {
            "answer": "", "citation_ids": [], "citations": {},
        }


def test_normal_version_number_and_valid_marker_remain_allowed():
    bundle = _generated_bundle("Seedance 2.5 已发布。[1]")
    math_bundle = _generated_bundle("2 < 3，且 5 > 4。[1]")
    integer_division_bundle = _generated_bundle("10//2=5。[1]")
    spaced_division_bundle = _generated_bundle("10 // 2 = 5。[1]")
    compact_variable_bundle = _generated_bundle("x<y，p<a。[1]")
    compact_x_bundle = _generated_bundle("x<y [1]")
    compact_p_bundle = _generated_bundle("p<a [1]")
    chained_comparison_bundle = _generated_bundle("x<y，z>0。[1]")
    chinese_connector_bundle = _generated_bundle("x<y 且 z>0。[1]")
    english_connector_bundle = _generated_bundle("x<y and z>0。[1]")
    tight_left_spaced_division_bundle = _generated_bundle("10 //2 = 5。[1]")
    tight_right_spaced_division_bundle = _generated_bundle("10// 2 = 5。[1]")
    unary_comparison_bundle = _generated_bundle("x<-1。[1]")
    quoted_comparison_bundle = _generated_bundle('\"x<y\" [1]')
    backtick_comparison_bundle = _generated_bundle("`x<y` [1]")
    multiline_comparison_bundle = _generated_bundle("x<y\nz>0。[1]")

    assert bundle["answer"] == "Seedance 2.5 已发布。[1]"
    assert bundle["citation_ids"] == ["1"]
    assert math_bundle["answer"] == "2 < 3，且 5 > 4。[1]"
    assert integer_division_bundle["answer"] == "10//2=5。[1]"
    assert spaced_division_bundle["answer"] == "10 // 2 = 5。[1]"
    assert compact_variable_bundle["answer"] == "x<y，p<a。[1]"
    assert compact_x_bundle["answer"] == "x<y [1]"
    assert compact_p_bundle["answer"] == "p<a [1]"
    assert chained_comparison_bundle["answer"] == "x<y，z>0。[1]"
    assert chinese_connector_bundle["answer"] == "x<y 且 z>0。[1]"
    assert english_connector_bundle["answer"] == "x<y and z>0。[1]"
    assert tight_left_spaced_division_bundle["answer"] == "10 //2 = 5。[1]"
    assert tight_right_spaced_division_bundle["answer"] == "10// 2 = 5。[1]"
    assert unary_comparison_bundle["answer"] == "x<-1。[1]"
    assert quoted_comparison_bundle["answer"] == '\"x<y\" [1]'
    assert backtick_comparison_bundle["answer"] == "`x<y` [1]"
    assert multiline_comparison_bundle["answer"] == "x<y\nz>0。[1]"


def test_complete_comparison_clauses_with_unary_and_wrappers_remain_allowed():
    answers = (
        "x<-1。[1]",
        '\"x<y\" [1]',
        "“x<y” [1]",
        "`x<y` [1]",
        "x<y and z>0。[1]",
        "x<y\nz>0。[1]",
    )
    for answer in answers:
        bundle = _generated_bundle(answer)
        assert bundle["answer"] == answer
        assert bundle["citation_ids"] == ["1"]


def test_chained_comparisons_and_structural_wrappers_remain_allowed():
    answers = (
        "x<y<z。[1]",
        "1<=2<3。[1]",
        "(x<y) [1]",
        "[x<y] [1]",
        "x<y<z and 1<=2<3。[1]",
    )
    for answer in answers:
        bundle = _generated_bundle(answer)
        assert bundle["answer"] == answer
        assert bundle["citation_ids"] == ["1"]


def test_long_dotted_nonmatch_is_linear_bounded_and_overlong_answer_fails_closed():
    dotted_nonmatch = ("a." * 100) + "1"
    bounded = _generated_bundle(f"{dotted_nonmatch} 是版本标识。[1]")
    overlong = _generated_bundle(("正常判断。" + "a" * 20000) + "[1]")

    assert bounded["answer"] == f"{dotted_nonmatch} 是版本标识。[1]"
    assert bounded["citation_ids"] == ["1"]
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
