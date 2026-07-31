"""Public daily-edition route tests.

Run: blog/.venv/bin/python blog/test_daily_routes.py
"""

import json
import sys
from contextlib import contextmanager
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


LA = ZoneInfo("America/Los_Angeles")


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


def publish_fixture(store, issue_date, title):
    return store.publish(
        issue_date,
        [topic(title)],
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
    assert response.status_code == 200
    assert "最新主题" in html
    assert "旧主题" not in html
    assert "AI HOT" not in html
    assert "加入首页判断" not in html
    assert "先不加" not in html


def test_home_explains_product_and_uses_real_issue_metrics():
    with issue_client() as (client, store, _):
        publish_fixture(store, "2026-07-11", "最新主题")
        response = client.get("/")
        html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "每天 5 分钟，看清 AI 真正发生的变化" in html
    assert "合并重复、核验来源" in html
    assert "少看新闻，多留判断" in html
    assert "重要内容持续沉淀，之后一句话找回。" in html
    assert "每天最多 3 条，不为数量凑数。" in html
    assert 'href="#today-changes"' in html and "查看今日判断" in html
    assert 'href="/daily"' in html and "浏览往期变化" in html
    assert "今日最终保留 1 条判断" in html
    assert "引用了 1 条来源" in html
    assert "涉及 1 个话题" in html
    assert "原始来源" not in html
    assert "最后更新 09:00" in html
    assert "每日判断" in html and "深度精选" in html and "问降噪" in html
    assert 'aria-current="page">每日判断' in html
    assert "扫描" not in html
    assert "重要内容一键沉淀" not in html
    assert all(label not in html for label in (
        "保存到我的知识库", "我的沉淀", "订阅成功", "关注话题提醒"
    ))
    assert "往期简报" not in html and "深度内容库" not in html


def test_home_and_dated_pages_have_one_h1_and_labeled_pocket_search():
    with issue_client() as (client, store, _):
        publish_fixture(store, "2026-07-11", "标题层级测试")
        home = client.get("/").get_data(as_text=True)
        dated = client.get("/daily/2026-07-11").get_data(as_text=True)

    assert home.count("<h1") == 1
    assert dated.count("<h1") == 1
    assert '<h2 id="dailyTitle">今天，1 个值得占用注意力的变化</h2>' in home
    assert '<h1 id="dailyTitle">这一天，1 个值得回看的变化</h1>' in dated
    assert '<label class="sr-only" for="pocketInput">搜索深度内容</label>' in home


def test_dated_issue_is_stable_and_uses_historical_wording():
    with issue_client() as (client, store, _):
        publish_fixture(store, "2026-07-10", "固定主题")
        response = client.get("/daily/2026-07-10")
        html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "这一天，1 个值得回看的变化" in html
    assert '<link rel="canonical" href="https://noise.example/daily/2026-07-10">' in html
    assert "<title>降噪｜2026-07-10 每日判断</title>" in html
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
    # 2026-07 起首页只做简报，深度库移至 /library——未发布时入口链接仍在
    with issue_client() as (client, _store, _):
        html = client.get("/").get_data(as_text=True)
    assert "还没有发布第一期" in html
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
    assert "最新一期 · 2026.07.11" in second
    assert "这一天，1 个值得回看的变化" in second
    assert "查看最新判断" in second and "最新一期 2026.07.11" in second
    assert "查看今日判断" not in second
    assert "稳定主题" in first and "稳定主题" in second
    assert "不应该上首页的新主题" not in second


def test_home_falls_back_to_archived_revision_when_current_json_is_corrupt():
    with issue_client() as (client, store, _):
        publish_and_revise_fixture(store, "2026-07-11", "修订前", "修订后")
        corrupt_current_issue(store, "2026-07-11")
        html = client.get("/").get_data(as_text=True)
        dated_html = client.get("/daily/2026-07-11").get_data(as_text=True)
    assert "修订前" in html
    assert "修订后" not in html
    for page in (html, dated_html):
        assert 'class="daily-fallback-notice" role="status"' in page
        assert "当前修订读取失败，正在展示最近可用的存档版本" in page


def test_unrecoverable_dated_issue_is_friendly_503_not_404():
    with issue_client() as (client, store, _):
        publish_fixture(store, "2026-07-11", "已损坏")
        corrupt_current_issue(store, "2026-07-11")
        response = client.get("/daily/2026-07-11")
        html = response.get_data(as_text=True)
    assert response.status_code == 503
    assert "这期简报暂时无法读取" in html
    assert "DailyIssueCorrupt" not in html
    assert '<meta name="robots" content="noindex,nofollow">' in html


def test_main_line_and_editor_note_render_on_home_and_dated_pages():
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
    assert "今日主线" in home and "都在围绕算力展开" in home
    assert "不是热搜榜" not in home  # 主线替换固定副标题，不叠加
    assert "主编手记" in home and "一段人工手记。" in home
    assert "当日主线" in dated and "都在围绕算力展开" in dated


def test_only_corrupt_first_issue_is_not_misreported_as_never_published():
    with issue_client() as (client, store, _):
        publish_fixture(store, "2026-07-11", "唯一一期")
        corrupt_current_issue(store, "2026-07-11")
        html = client.get("/").get_data(as_text=True)
    assert "最新一期暂时无法读取" in html
    assert "最新一期读取失败" in html
    assert "今日简报准备中" not in html
    assert "还没有发布第一期" not in html
    assert "/library" in html  # 简报读不出时深度库入口仍可达


def test_topic_timeline_is_exact_newest_first_and_unknown_is_404():
    with issue_client(now="2026-07-12T09:00:00-07:00") as (client, store, _):
        publish_fixture(store, "2026-07-09", "第一次变化")
        publish_fixture(store, "2026-07-11", "第二次变化")
        # 标题相同但 topic_id 不同，不应误并入时间线。
        store.publish(
            "2026-07-10",
            [topic("第二次变化", topic_id="topic-other")],
            [],
            now=datetime.fromisoformat("2026-07-10T09:00:00-07:00"),
        )
        response = client.get("/topic/topic-1")
        html = response.get_data(as_text=True)
        unknown = client.get("/topic/missing")
    assert response.status_code == 200
    assert html.index("2026.07.11") < html.index("2026.07.09")
    assert "2 次记录" in html
    assert "第一次变化" in html and "第二次变化" in html
    assert "2026.07.10" not in html
    assert 'aria-current="page">每日判断' in html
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
        # 标题完全一样也不自动合并；没有人工配置就保持独立。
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
        unknown = client.get("/topic/topic-never-seen")

    assert response.status_code == 200
    assert html.index("2026.07.31") < html.index("2026.07.25")
    assert "同一事件的新进展" in html and "同一事件的早期报道" in html
    assert "2026.07.30" not in html
    assert unknown.status_code == 404


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"✓ {test.__name__}")
    print("\n全部通过 ✅")
