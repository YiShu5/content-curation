"""Public daily-edition route tests.

Run: blog/.venv/bin/python blog/test_daily_routes.py
"""

import base64
import json
import sys
import time
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))

import app as app_module
from app import app
from daily_issues import DailyIssueStore
import today_signal
import xhs_card


LA = ZoneInfo("America/Los_Angeles")
PNG_STUB = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Wl2nkwAAAAASUVORK5CYII="
)


def source(source_id="source-1", status="readable"):
    return {
        "source_id": source_id,
        "title": f"来源 {source_id}",
        "url": f"https://example.com/{source_id}",
        "canonical_url": f"https://example.com/{source_id}",
        "publisher": "测试媒体",
        "publisher_key": "test-publisher",
        "published_at": "2026-07-11T08:00:00-07:00",
        "is_primary": True,
        "verification_status": status,
    }


def topic(title, topic_id="topic-1", rank=1):
    return {
        "topic_id": topic_id,
        "rank": rank,
        "category": "AI 前沿",
        "title": title,
        "what_happened": f"{title}的事件摘要。",
        "discussion_focus": ["产品影响", "行业反应"],
        "why_ranked": f"{title}可能影响下一步判断。",
        "sources": [source()],
    }


def attention(title="正在升温的讨论"):
    row = topic(title, topic_id="attention-1", rank=1)
    row["attention_status"] = "rising"
    return row


def publish_fixture(store, issue_date, title, *, topic_id=None):
    return store.publish(
        issue_date,
        [topic(title, topic_id=topic_id or f"topic-{issue_date}")],
        [attention()],
        now=datetime.fromisoformat(f"{issue_date}T09:00:00-07:00"),
    )


def publish_and_revise_fixture(store, issue_date, before, after):
    first = publish_fixture(store, issue_date, before)
    return store.revise(
        issue_date,
        [topic(after)],
        [attention()],
        expected_revision=first["revision"],
        now=datetime.fromisoformat(f"{issue_date}T10:00:00-07:00"),
    )


def corrupt_current_issue(store, issue_date):
    store._issue_path(issue_date).write_text("{broken", encoding="utf-8")


@contextmanager
def issue_client(now="2026-07-11T09:00:00-07:00"):
    old_config = {
        key: app.config.get(key)
        for key in (
            "DAILY_ISSUES_DIR", "PUBLIC_BASE_URL", "BLOG_TIMEZONE",
            "TOPIC_OVERRIDES_PATH", "TESTING",
            "COGNITION_CARD_DIR",
        )
    }
    original_signal_cache = today_signal.SIGNAL_CACHE
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        try:
            app.config.update(
                DAILY_ISSUES_DIR=str(root / "daily-issues"),
                PUBLIC_BASE_URL="https://noise.example",
                BLOG_TIMEZONE="America/Los_Angeles",
                TOPIC_OVERRIDES_PATH=str(root / "topic-overrides.json"),
                TESTING=True,
                COGNITION_CARD_DIR=str(root / "cognition-cards"),
            )
            today_signal.SIGNAL_CACHE = root / "today-signal.json"
            store = DailyIssueStore(Path(app.config["DAILY_ISSUES_DIR"]), app.config["BLOG_TIMEZONE"])
            archive_fixture = [{
                "id": "library-1",
                "title": "深度内容样本",
                "topic": "AI 前沿",
                "score_verdict": "必读",
                "cover_url": "",
                "platform": "YouTube",
                "creator": "作者",
                "pub_date": "2026-07-10",
                "duration": 20,
                "guests": "",
                "summary": "摘要",
                "link": "https://example.com/library",
                "score_total": 90,
                "scores": {},
                "key_quotes": [],
                "core_ideas": [],
                "key_insights": "",
                "why_watch": "",
            }]
            fixed_now = datetime.fromisoformat(now).astimezone(LA)
            with patch.object(app_module, "load_archive_records", return_value=archive_fixture), patch.object(
                app_module, "_local_now", return_value=fixed_now, create=True
            ):
                yield app.test_client(), store, root
        finally:
            today_signal.SIGNAL_CACHE = original_signal_cache
            app.config.update(old_config)


def test_home_uses_latest_published_issue_not_signal_cache():
    with issue_client() as (client, store, _):
        publish_fixture(store, "2026-07-10", "旧主题")
        publish_fixture(store, "2026-07-11", "最新主题")
        response = client.get("/")
        html = response.get_data(as_text=True)
        current_issue_html, archive_and_libraries_html = html.split('id="cognition-archive"', 1)
        archive_html, _ = archive_and_libraries_html.split('id="topic-libraries"', 1)
    assert response.status_code == 200
    assert "最新主题" in html
    assert "旧主题" not in current_issue_html
    assert "旧主题" in archive_html
    assert "AI HOT" not in html
    assert "加入首页判断" not in html
    assert "先不加" not in html


def test_dated_issue_is_stable_and_uses_historical_wording():
    with issue_client() as (client, store, _):
        publish_fixture(store, "2026-07-10", "固定主题")
        response = client.get("/daily/2026-07-10")
        html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "这一天，哪些讨论值得知道？" in html
    assert '<link rel="canonical" href="https://noise.example/daily/2026-07-10">' in html
    assert "<title>降噪｜2026-07-10 值得知道的讨论</title>" in html
    assert '<meta name="description" content="固定主题可能影响下一步判断。">' in html
    assert '<meta property="og:url" content="https://noise.example/daily/2026-07-10">' in html
    assert 'content="https://noise.example/"' not in html


def test_archive_is_descending_and_unknown_date_is_404():
    with issue_client() as (client, store, _):
        publish_fixture(store, "2026-07-10", "十号")
        publish_fixture(store, "2026-07-11", "十一号")
        html = client.get("/daily").get_data(as_text=True)
        invalid = client.get("/daily/2026-02-30")
        absent = client.get("/daily/2026-07-09")
    assert html.index("2026-07-11") < html.index("2026-07-10")
    assert invalid.status_code == 404
    assert absent.status_code == 404


def test_no_published_issue_keeps_library_entry_available():
    # 未发布时降级为安静的编辑中状态，深度库入口仍在。
    with issue_client() as (client, _store, _):
        html = client.get("/").get_data(as_text=True)
    assert "今天的判断还在编辑中" in html
    assert 'id="deep-library"' not in html
    assert "/library" in html


def test_old_latest_is_labeled_and_published_snapshot_does_not_drift():
    with issue_client(now="2026-07-12T09:00:00-07:00") as (client, store, root):
        publish_fixture(store, "2026-07-11", "稳定主题")
        first = client.get("/").get_data(as_text=True)
        today_signal.SIGNAL_CACHE.write_text(
            json.dumps({"signals": [{"title": "不应该上首页的新主题"}]}),
            encoding="utf-8",
        )
        second = client.get("/").get_data(as_text=True)
    assert "2026.07.11" in second
    assert "今日认知" in second
    assert "稳定主题" in first and "稳定主题" in second
    assert "不应该上首页的新主题" not in second


def test_home_falls_back_to_archived_revision_when_current_json_is_corrupt():
    with issue_client() as (client, store, _):
        publish_and_revise_fixture(store, "2026-07-11", "修订前", "修订后")
        corrupt_current_issue(store, "2026-07-11")
        html = client.get("/").get_data(as_text=True)
    assert "修订前" in html
    assert "修订后" not in html


def test_unrecoverable_dated_issue_is_friendly_503_not_404():
    with issue_client() as (client, store, _):
        publish_fixture(store, "2026-07-11", "已损坏")
        corrupt_current_issue(store, "2026-07-11")
        response = client.get("/daily/2026-07-11")
        html = response.get_data(as_text=True)
    assert response.status_code == 503
    assert "这期简报暂时无法读取" in html
    assert "DailyIssueCorrupt" not in html


def test_home_reuses_main_line_as_observation_and_keeps_full_note_on_dated_page():
    with issue_client() as (client, store, _):
        store.publish(
            "2026-07-11",
            [topic("带主线主题")],
            [attention()],
            now=datetime.fromisoformat("2026-07-11T09:00:00-07:00"),
            main_line="都在围绕算力展开",
            editor_note="一段人工手记。",
        )
        home = client.get("/").get_data(as_text=True)
        dated = client.get("/daily/2026-07-11").get_data(as_text=True)
    assert "接下来观察什么" in home and "都在围绕算力展开" in home
    assert "今日主线" not in home  # 首页只留一条判断，不再叠加信息层
    assert "主编手记" not in home and "一段人工手记。" not in home
    assert "当日主线" in dated and "都在围绕算力展开" in dated
    assert "主编手记" in dated and "一段人工手记。" in dated


def test_only_corrupt_first_issue_is_not_misreported_as_never_published():
    with issue_client() as (client, store, _):
        publish_fixture(store, "2026-07-11", "唯一一期")
        corrupt_current_issue(store, "2026-07-11")
        html = client.get("/").get_data(as_text=True)
    assert "最新一期暂时无法读取" in html
    assert "还没有发布第一期" not in html
    assert "/library" in html  # 简报读不出时深度库入口仍可达


def test_cognition_card_route_serves_published_issue_with_etag_and_cache():
    calls = []

    def fake_render(issue, out_png, illustration_url):
        calls.append((issue["issue_date"], illustration_url))
        Path(out_png).parent.mkdir(parents=True, exist_ok=True)
        Path(out_png).write_bytes(PNG_STUB)
        return True, ""

    with issue_client() as (client, store, _):
        publish_fixture(store, "2026-07-11", "可分享主题")
        with patch("xhs_card.render_cognition_card", side_effect=fake_render):
            first = client.get("/daily/2026-07-11/cognition-card.png")
            second = client.get("/daily/2026-07-11/cognition-card.png")
    assert first.status_code == 200
    assert first.mimetype == "image/png"
    assert first.headers.get("ETag")
    assert second.status_code == 200
    assert len(calls) == 1
    assert calls[0][1].startswith("file://")


def test_cognition_card_etag_changes_after_published_revision():
    def fake_render(issue, out_png, illustration_url):
        Path(out_png).parent.mkdir(parents=True, exist_ok=True)
        Path(out_png).write_bytes(PNG_STUB)
        return True, ""

    with issue_client() as (client, store, _):
        first_issue = publish_fixture(store, "2026-07-11", "修订前")
        with patch("xhs_card.render_cognition_card", side_effect=fake_render):
            before = client.get("/daily/2026-07-11/cognition-card.png")
            store.revise(
                "2026-07-11",
                [topic("修订后")],
                [attention()],
                expected_revision=first_issue["revision"],
                now=datetime.fromisoformat("2026-07-11T10:00:00-07:00"),
            )
            after = client.get("/daily/2026-07-11/cognition-card.png")
    assert before.status_code == 200 and after.status_code == 200
    assert before.headers["ETag"] != after.headers["ETag"]


def test_cognition_card_route_returns_safe_404_and_503_states():
    with issue_client() as (client, store, _):
        invalid = client.get("/daily/2026-02-30/cognition-card.png")
        absent = client.get("/daily/2026-07-10/cognition-card.png")
        publish_fixture(store, "2026-07-11", "渲染失败主题")
        with patch("xhs_card.render_cognition_card", return_value=(False, "Chrome 缺失")):
            failed = client.get("/daily/2026-07-11/cognition-card.png")
        with patch(
            "xhs_card.render_cognition_card",
            side_effect=RuntimeError("unexpected renderer failure"),
        ):
            raised = client.get("/daily/2026-07-11/cognition-card.png")
    assert invalid.status_code == 404
    assert absent.status_code == 404
    assert failed.status_code == 503
    assert "Chrome 缺失" not in failed.get_data(as_text=True)
    assert raised.status_code == 503
    assert "unexpected renderer failure" not in raised.get_data(as_text=True)


def test_home_uses_dated_cognition_card_as_social_image():
    with issue_client() as (client, store, _):
        issue = publish_fixture(store, "2026-07-11", "可分享主题")
        html = client.get("/").get_data(as_text=True)
    digest = xhs_card.cognition_card_digest(issue)
    expected = f"https://noise.example/daily/2026-07-11/cognition-card.png?v={digest}"
    assert f'<meta property="og:image" content="{expected}">' in html


def test_cognition_card_regenerates_invalid_cache_atomically():
    calls = []

    def fake_render(issue, out_png, illustration_url):
        calls.append(Path(out_png))
        Path(out_png).write_bytes(PNG_STUB)
        return True, ""

    with issue_client() as (client, store, root):
        issue = publish_fixture(store, "2026-07-11", "修复残缺缓存")
        digest = xhs_card.cognition_card_digest(issue)
        output = root / "cognition-cards" / f"2026-07-11-{digest}.png"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(b"partial")
        with patch("xhs_card.render_cognition_card", side_effect=fake_render):
            response = client.get("/daily/2026-07-11/cognition-card.png")
        assert response.status_code == 200
        assert output.read_bytes() == PNG_STUB
        assert len(calls) == 1
        assert calls[0] != output
        assert not list(output.parent.glob("*.tmp.png"))


def test_cognition_card_concurrent_first_requests_render_once():
    calls = []

    def fake_render(issue, out_png, illustration_url):
        calls.append(Path(out_png))
        time.sleep(0.1)
        Path(out_png).write_bytes(PNG_STUB)
        return True, ""

    with issue_client() as (_client, store, _root):
        publish_fixture(store, "2026-07-11", "并发生成")

        def fetch_card(_index):
            with app.test_client() as thread_client:
                return thread_client.get(
                    "/daily/2026-07-11/cognition-card.png"
                ).status_code

        with patch("xhs_card.render_cognition_card", side_effect=fake_render):
            with ThreadPoolExecutor(max_workers=2) as pool:
                statuses = list(pool.map(fetch_card, range(2)))
    assert statuses == [200, 200]
    assert len(calls) == 1


def test_topic_timeline_is_exact_newest_first_and_unknown_is_404():
    with issue_client(now="2026-07-12T09:00:00-07:00") as (client, store, _):
        publish_fixture(store, "2026-07-09", "第一次变化", topic_id="topic-1")
        store.publish(
            "2026-07-10",
            [topic("第二次变化", topic_id="topic-other")],
            [],
            now=datetime.fromisoformat("2026-07-10T09:00:00-07:00"),
        )
        publish_fixture(store, "2026-07-11", "第二次变化", topic_id="topic-1")

        response = client.get("/topic/topic-1")
        html = response.get_data(as_text=True)
        unknown = client.get("/topic/topic-missing")

    assert response.status_code == 200
    assert html.index("2026.07.11") < html.index("2026.07.09")
    assert "2 次记录" in html
    assert "2026.07.10" not in html
    assert unknown.status_code == 404


def test_topic_timeline_applies_only_explicit_historical_overrides():
    with issue_client(now="2026-08-01T09:00:00-07:00") as (client, store, root):
        store.publish(
            "2026-07-25", [topic("同一事件的早期报道", topic_id="topic-old")], [],
            now=datetime.fromisoformat("2026-07-25T09:00:00-07:00"),
        )
        store.publish(
            "2026-07-31", [topic("同一事件的新进展", topic_id="topic-new")], [],
            now=datetime.fromisoformat("2026-07-31T09:00:00-07:00"),
        )
        store.publish(
            "2026-07-30", [topic("同一事件的新进展", topic_id="topic-similar")], [],
            now=datetime.fromisoformat("2026-07-30T09:00:00-07:00"),
        )
        Path(app.config["TOPIC_OVERRIDES_PATH"]).write_text(json.dumps({
            "version": 1,
            "overrides": {
                "2026-07-25:topic-old": "topic-confirmed-event",
                "2026-07-31:topic-new": "topic-confirmed-event",
            },
        }), encoding="utf-8")

        response = client.get("/topic/topic-confirmed-event")
        html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert html.index("2026.07.31") < html.index("2026.07.25")
    assert "2026.07.30" not in html


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"✓ {test.__name__}")
    print("\n全部通过 ✅")
