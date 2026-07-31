"""Cross-route acceptance checks for the public judgment product."""

import sys
import re
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent))

import app as app_module
from app import app
import embeddings
from test_daily_routes import issue_client, publish_fixture
from test_search_routes import RECORD
import today_signal


def test_mobile_detail_hero_matches_the_twelve_pixel_container_gutter():
    css = (Path(__file__).parent / "static" / "css" / "style.css").read_text(
        encoding="utf-8"
    )
    assert re.search(
        r"@media\s*\(max-width:\s*720px\)[\s\S]*?"
        r"\.detail-page\s+\.d-hero\s*\{[^}]*"
        r"width:\s*calc\(100%\s*\+\s*24px\)[^}]*"
        r"margin-left:\s*-12px",
        css,
    )


def test_daily_journey_exposes_real_states_and_real_status_codes():
    with issue_client() as (client, store, _):
        publish_fixture(store, "2026-07-11", "可追溯主题")
        home = client.get("/")
        archive = client.get("/daily")
        timeline = client.get("/topic/topic-1")
        unknown_topic = client.get("/topic/topic-never-seen")
        missing = client.get("/missing-page")

    assert home.status_code == 200 and "查看今日判断" in home.get_data(as_text=True)
    assert "今日最终保留 1 条判断" in home.get_data(as_text=True)
    assert archive.status_code == 200 and "往期变化" in archive.get_data(as_text=True)
    assert timeline.status_code == 200 and "目前只有一次记录" in timeline.get_data(as_text=True)
    assert unknown_topic.status_code == 404
    assert missing.status_code == 404


def test_search_answer_failure_is_announced_as_plain_search_results():
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.77)]
    ), patch.object(today_signal, "answer_query_bundle", side_effect=RuntimeError("offline")):
        response = app.test_client().get("/search?q=Agent怎么落地？")
        html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "AI 基于检索材料整理" not in html
    assert "Agent 产品设计复盘" in html
    assert '<span class="search-fallback" role="status">' in html
    assert "AI 综合暂不可用，已显示普通搜索结果" in html


def test_valid_answer_and_detail_keep_server_links_traceable_and_safe():
    bundle = {
        "answer": "生产落地值得优先看。[1]",
        "citation_ids": ["1"],
        "citations": {"1": {
            "title": "官方更新",
            "url": "https://official.example/update",
            "source": "Official",
            "published_at": "2026-07-31",
            "is_external": True,
        }},
    }
    with patch.object(app_module, "load_archive_records", return_value=[RECORD]), patch.object(
        embeddings, "search", return_value=[(RECORD, 0.91)]
    ), patch.object(today_signal, "answer_query_bundle", return_value=bundle), patch.object(
        embeddings, "related", return_value=[]
    ):
        client = app.test_client()
        answer = client.get("/search?q=Agent怎么落地？")
        detail = client.get("/article/deep-one")

    answer_html = answer.get_data(as_text=True)
    detail_html = detail.get_data(as_text=True)
    assert answer.status_code == 200 and "AI 基于检索材料整理" in answer_html
    assert 'href="https://official.example/update" target="_blank" rel="noopener noreferrer"' in answer_html
    assert detail.status_code == 200 and "Agent 产品设计复盘" in detail_html
    assert 'target="_blank" rel="noopener noreferrer"' in detail_html


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"OK: {len(tests)} acceptance tests passed")
