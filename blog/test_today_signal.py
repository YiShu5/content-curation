"""今日必读延伸视频推荐的离线测试。

运行：blog/.venv/bin/python blog/test_today_signal.py
"""

import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))

import today_signal as ts
import user_preferences as prefs
from tool_probe import probe_command

# 本文件的 freshness 用例以洛杉矶墙钟构造时间戳；时区在 today_signal 里是
# 调用时从环境变量读取的，这里钉死默认值，避免开发者 config/.env 的
# BLOG_TIMEZONE 渗入测试（需要其他时区的用例自带 set/restore）
os.environ["BLOG_TIMEZONE"] = "America/Los_Angeles"


def _candidate(video_id, *, duration=1800, title="候选", channel="Example"):
    return {
        "id": video_id,
        "title": title,
        "duration": duration,
        "channel": channel,
        "description": "解释热点背后的机制、案例和产品决策。",
        "upload_date": "20260701",
        "view_count": 1000,
        "url": f"https://www.youtube.com/watch?v={video_id}",
    }


def test_probe():
    assert probe_command(sys.executable, ["--version"]).ok
    assert probe_command("__definitely_missing_noisefilter__").status == "missing"
    print("✓ Agent-Reach 工具探活")


def test_suggest_video_selects_complement():
    old_search, old_chat = ts._yt_search, ts._chat_json
    try:
        ts._yt_search = lambda query: [
            _candidate("too-short", duration=300),
            _candidate("already-used"),
            _candidate("best-video", title="真正补足热点的视频"),
        ]
        ts._chat_json = lambda prompt, temperature=0.1: {
            "pick": {
                "index": 1,
                "match_score": 88,
                "complement_reason": "热点只给出结果，这段视频进一步解释背后的机制与实际案例",
            }
        }
        signal = {
            "title": "一条热点",
            "summary": "热点总结。",
            "why": "产品价值。",
            "missing_angle": "背后的机制与案例",
            "video_queries": ["AI product mechanism examples"],
        }
        picked = ts.suggest_video(signal, {"already-used"})
        assert picked["id"] == "best-video", picked
        assert picked["match_score"] == 88
        assert picked["published"] == "2026-07-01"
        assert picked["complement_reason"].endswith("。")
        print("✓ 过滤短视频/已入库内容并选择互补视频")
    finally:
        ts._yt_search, ts._chat_json = old_search, old_chat


def test_suggest_video_rejects_weak_match():
    old_search, old_chat = ts._yt_search, ts._chat_json
    try:
        ts._yt_search = lambda query: [_candidate("weak-video")]
        ts._chat_json = lambda prompt, temperature=0.1: {
            "pick": {
                "index": 1,
                "match_score": 74,
                "complement_reason": "只有关键词相关",
            }
        }
        signal = {"title": "热点", "video_queries": ["query"]}
        assert ts.suggest_video(signal, set()) is None
        print("✓ 低于 75 分不展示")
    finally:
        ts._yt_search, ts._chat_json = old_search, old_chat


def test_normalize_editor_pick_breaking_action():
    raw = {
        "index": 1,
        "summary": "Fable 5 发布并开放测试",
        "why": "这会改变未来几个月 C 端 Agent 的交互门槛",
        "action": "本周应该测试",
        "missing_angle": "真实使用场景",
        "video_queries": ["Fable 5 agent product demo", "AI agent consumer UX"],
    }
    picked = ts._normalize_editor_pick(
        raw,
        [{"title": "Fable 5 发布", "url": "https://example.com/fable", "source": "Official"}],
        breaking=True,
        actions=["本周应该测试", "值得持续关注", "暂时知道即可"],
    )
    assert picked["is_breaking"] is True
    assert picked["action"] == "本周应该测试"
    assert picked["summary"].endswith("。")
    assert picked["why"].endswith("。")
    assert picked["verification_label"] == "已核对原文"
    print("✓ 大新闻归一化包含行动判断与原文核验标记")


def test_priority_model_research_detected_and_ranked():
    priority = {
        "title": "语言模型中的全局工作空间",
        "source": "Anthropic：Research（发表成果 · 网页）",
        "url": "https://www.anthropic.com/research/global-workspace",
        "summary": "Anthropic在Claude中发现一组名为J-space的内部神经模式，可用于监测隐藏目标和虚假数据。",
        "score": 1,
    }
    generic = {
        "title": "普通高分行业新闻",
        "source": "Example",
        "url": "https://example.com/news",
        "summary": "一条普通趋势。",
        "score": 999,
        "category": "tip",
    }
    broad_interpretability = {
        "title": "用可解释性理解标注者安全策略",
        "source": "Apple Machine Learning Research（RSS）",
        "url": "https://machinelearning.apple.com/research/annotator-safety-policy-interpretability",
        "summary": "标注分歧可源于操作失败、政策模糊或价值多元。",
        "score": 100,
    }
    assert ts._priority_signal_kind(priority)["slot"] == "industry_trend"
    assert ts._priority_signal_kind(broad_interpretability) is None
    assert ts._pool_candidates([generic, priority])[0]["title"] == priority["title"]
    print("✓ 官方模型机制研究会被识别，泛可解释性论文不会误命中")


def test_priority_model_research_overrides_generic_industry_trend():
    candidates = [
        {
            "title": "普通就业趋势",
            "url": "https://example.com/jobs",
            "source": "Example",
            "summary": "初级开发者就业变化。",
            "_original": {"text": "原文"},
        },
        {
            "title": "语言模型中的全局工作空间",
            "source": "Anthropic：Research（发表成果 · 网页）",
            "url": "https://www.anthropic.com/research/global-workspace",
            "summary": "Anthropic在Claude中发现一组名为J-space的内部神经模式，类似神经科学的全局工作空间。",
            "_original": {"text": "原文"},
        },
    ]
    signals = [ts._normalize_editor_pick(
        {"index": 1, "summary": "就业趋势。", "why": "影响人才结构。"},
        candidates,
        slot="industry_trend",
        slot_label="1–3 个月行业趋势",
    )]
    ensured = ts._ensure_priority_research_signal(
        signals,
        candidates,
        used_indices={1},
        slots=[{"key": "industry_trend", "label": "1–3 个月行业趋势"}],
    )
    assert len(ensured) == 1
    assert ensured[0]["title"] == "语言模型中的全局工作空间"
    assert ensured[0]["priority_label"] == "模型内部机制与可解释性"
    print("✓ 官方模型机制研究会替换普通行业趋势")


def test_generate_signals_builds_trustworthy_disjoint_event_draft():
    news = [
        {
            "id": "duplicate",
            "title": "Duplicate tracking variant",
            "url": "https://official.ai/release",
            "source": "Official",
            "summary": "同一发布的重复条目。",
            "score": 110,
        },
        {
            "id": "official",
            "title": "Official release",
            "url": "https://official.ai/release?utm_source=feed",
            "source": "Official",
            "summary": "官方发布了新模型。",
            "score": 100,
            "is_primary": True,
        },
        {
            "id": "analysis",
            "title": "Independent analysis",
            "url": "https://media.test/analysis",
            "source": "Media",
            "summary": "媒体分析了新模型。",
            "score": 90,
        },
        {
            "id": "second",
            "title": "Second event",
            "url": "https://second.test/news",
            "source": "Second",
            "summary": "第二件事发生了。",
            "score": 85,
        },
        {
            "id": "third",
            "title": "Third event",
            "url": "https://third.test/news",
            "source": "Third",
            "summary": "第三件事发生了。",
            "score": 75,
        },
        {
            "id": "fourth",
            "title": "Fourth event",
            "url": "https://fourth.test/news",
            "source": "Fourth",
            "summary": "第四件事发生了。",
            "score": 65,
        },
        {
            "id": "fifth",
            "title": "Fifth event",
            "url": "https://fifth.test/news",
            "source": "Fifth",
            "summary": "第五件事发生了。",
            "score": 55,
        },
    ]
    profile = {
        "editorial_rules": {"window_hours": 48},
        "daily_brief": {"max_topics": 3},
    }
    prompts = []
    read_urls = []
    match_used_sets = []
    suggested_titles = []

    def fake_chat(prompt, temperature=0.2):
        prompts.append(prompt)
        if prompt.startswith("你是极度克制的 AI 资讯编辑"):
            return {"clusters": [
                {"member_indices": [1, 2]},
                {"member_indices": [1]},
                {"member_indices": [3]},
                {"member_indices": [4]},
                {"member_indices": [5]},
                {"member_indices": [6]},
            ]}
        return {"topics": [
            {
                "cluster_index": 1,
                "source_count": 99,
                "category": "模型发布",
                "title": "新模型正式发布",
                "what_happened": "官方发布了新模型。",
                "discussion_focus": ["真实体验", "价格"],
                "why_ranked": "它会影响近期模型选择。",
                "missing_angle": "真实使用边界",
                "video_queries": ["new model real world evaluation"],
            },
            {
                "cluster_index": 2,
                "category": "产品变化",
                "title": "第二个事件",
                "what_happened": "第二件事发生了。",
                "discussion_focus": [],
                "why_ranked": "它会影响开发工作。",
                "missing_angle": "实践方法",
                "video_queries": ["second event practice"],
            },
        ]}

    def fake_read(url):
        read_urls.append(url)
        return {"readable": True, "method": "test", "text": f"{url} original"}

    def fake_match(signal, library, used_record_ids):
        assert library == "library"
        match_used_sets.append(id(used_record_ids))
        if not used_record_ids:
            used_record_ids.add("library-one")
            return [{"record_id": "library-one", "title": "库内补充"}]
        assert used_record_ids == {"library-one"}
        return []

    def fake_suggest(signal, used_ids):
        suggested_titles.append(signal["title"])
        return {"id": "video-one", "match_score": 88, "title": "互补视频"}

    patched = {
        "fetch_aihot": ts.fetch_aihot,
        "load_profile": ts.load_profile,
        "_chat_json": ts._chat_json,
        "read_original": ts.read_original,
        "_prepare_library": ts._prepare_library,
        "_match_library": ts._match_library,
        "_existing_video_ids": ts._existing_video_ids,
        "suggest_video": ts.suggest_video,
        "behavior_summary": ts.behavior_summary,
        "_write_signal_cache": ts._write_signal_cache,
    }
    old_time = ts.time.time
    old_timezone = os.environ.get("BLOG_TIMEZONE")
    configured_tz = ZoneInfo("Asia/Shanghai")
    fixed_now = datetime(
        2026, 7, 11, 0, 30, tzinfo=configured_tz
    ).timestamp()
    try:
        os.environ["BLOG_TIMEZONE"] = configured_tz.key
        ts.fetch_aihot = lambda hours=48: news
        ts.load_profile = lambda: profile
        ts._chat_json = fake_chat
        ts.read_original = fake_read
        ts._prepare_library = lambda records: "library"
        ts._match_library = fake_match
        ts._existing_video_ids = lambda: set()
        ts.suggest_video = fake_suggest
        ts.behavior_summary = lambda current_profile: {}
        ts._write_signal_cache = lambda payload: payload
        ts.time.time = lambda: fixed_now
        cache = ts.generate_signals([{"id": "library-one"}])
    finally:
        for name, value in patched.items():
            setattr(ts, name, value)
        ts.time.time = old_time
        if old_timezone is None:
            os.environ.pop("BLOG_TIMEZONE", None)
        else:
            os.environ["BLOG_TIMEZONE"] = old_timezone

    draft = cache["daily_draft"]
    assert draft["draft_date"] == "2026-07-11"
    assert draft["generated_at"] == "2026-07-11 00:30"
    assert len(draft["topics"]) <= 3
    assert [topic["rank"] for topic in draft["topics"]] == list(
        range(1, len(draft["topics"]) + 1)
    )
    assert draft["topics"][0]["independent_source_count"] == len(
        draft["topics"][0]["sources"]
    ) == 2
    assert all(
        any(source["verification_status"] == "readable" for source in topic["sources"])
        for topic in draft["topics"]
    )
    assert {
        source["verification_status"]
        for source in draft["topics"][0]["sources"]
    } == {"readable", "unchecked"}
    top_source_ids = {
        source["source_id"]
        for topic in draft["topics"]
        for source in topic["sources"]
    }
    other_source_ids = {
        source["source_id"]
        for group in ("candidates", "attention")
        for topic in draft[group]
        for source in topic["sources"]
    }
    top_urls = {
        source["canonical_url"]
        for topic in draft["topics"]
        for source in topic["sources"]
    }
    other_urls = {
        source["canonical_url"]
        for group in ("candidates", "attention")
        for topic in draft[group]
        for source in topic["sources"]
    }
    assert top_source_ids.isdisjoint(other_source_ids)
    assert top_urls.isdisjoint(other_urls)
    assert cache["signals"] == draft["topics"]
    assert cache["attention"] == draft["attention"]
    assert "Duplicate tracking variant" not in prompts[0]
    assert prompts[0].count("Official release") == 1
    assert "https://media.test/analysis" not in read_urls
    assert len(read_urls) == 5
    assert len(set(match_used_sets)) == 1
    assert draft["topics"][0]["links"]
    assert suggested_titles == ["第二个事件"]
    assert draft["topics"][1]["suggest"]["match_score"] == 88
    assert len(draft["attention"]) == 2
    assert len(draft["candidates"]) == 1
    print("✓ 全局去重、事件聚类、可读证据与旧版补充链路保持可信")


def test_daily_brief_zero_max_topics_pauses_editor_selection():
    news = [{
        "id": "only",
        "title": "Only event",
        "url": "https://only.test/news",
        "source": "Only",
        "summary": "唯一事件发生了。",
        "score": 90,
    }]
    profile = {
        "editorial_rules": {"window_hours": 48},
        "daily_brief": {"max_topics": 0},
    }
    chat_stages = []

    def fake_chat(prompt, temperature=0.2):
        if prompt.startswith("你是极度克制的 AI 资讯编辑"):
            chat_stages.append("cluster")
            return {"clusters": [{"member_indices": [1]}]}
        chat_stages.append("editor")
        return {"topics": [{
            "cluster_index": 1,
            "category": "产品变化",
            "title": "唯一事件",
            "what_happened": "唯一事件发生了。",
            "discussion_focus": [],
            "why_ranked": "它会影响近期产品判断。",
            "missing_angle": "实际影响",
            "video_queries": ["only event product impact"],
        }]}

    old_chat = ts._chat_json
    old_read = ts.read_original
    try:
        ts._chat_json = fake_chat
        ts.read_original = lambda url: {
            "readable": True,
            "method": "test",
            "text": f"{url} original",
        }
        daily_draft = ts._build_daily_draft(news, profile)
    finally:
        ts._chat_json = old_chat
        ts.read_original = old_read

    assert chat_stages == ["cluster", "editor"]
    assert daily_draft["topics"] == []
    print("✓ max_topics=0 暂停编辑选题")


def test_attention_candidate_surfaces_buzzy_unselected_item():
    item = {
        "title": "语言模型中的全局工作空间",
        "source": "Anthropic：Research（发表成果 · 网页）",
        "url": "https://www.anthropic.com/research/global-workspace",
        "summary": "Anthropic在Claude中发现名为J-space的内部神经模式。",
        "score": 90,
    }
    attention = ts._build_attention_candidates([item], selected_items=[])
    assert len(attention) == 1
    assert attention[0]["title"] == item["title"]
    assert attention[0]["buzz_label"] == "模型内部机制与可解释性"
    assert ts._build_attention_candidates([item], selected_items=[item]) == []
    print("✓ 高优先级热议内容未入选时会浮现给用户确认")


def test_promote_attention_item_adds_manual_signal_without_file_write():
    old_write = ts._write_signal_cache
    try:
        ts._write_signal_cache = lambda payload: payload
        cache = {
            "signals": [],
            "attention": [{
                "item_id": "hot1",
                "title": "一条热议内容",
                "url": "https://example.com/hot",
                "source": "AI HOT",
                "summary": "很多人在讨论。",
                "why": "需要用户确认是否值得看。",
                "suggested_slot": "industry_trend",
            }],
        }
        updated, changed = ts.promote_attention_item(cache, "hot1")
    finally:
        ts._write_signal_cache = old_write
    assert changed is True
    assert updated["attention"] == []
    assert updated["signals"][0]["slot_label"] == "热议补充"
    assert updated["signals"][0]["manual_promoted"] is True
    print("✓ 用户确认后热议候选可加入首页判断")


def test_evidence_status_for_signal_shapes():
    assert ts.evidence_status({"links": [{"title": "库内"}]}) == "linked"
    assert ts.evidence_status({"suggest": {"title": "外部视频"}}) == "suggested"
    assert ts.evidence_status({"links": [], "suggest": None}) == "pending"
    print("✓ evidence status follows links/suggest/pending")


def test_promoted_attention_without_links_has_pending_evidence():
    old_write = ts._write_signal_cache
    try:
        ts._write_signal_cache = lambda payload: payload
        cache = {
            "signals": [],
            "attention": [{
                "item_id": "hot-pending",
                "title": "一条热议内容",
                "url": "https://example.com/hot",
                "source": "AI HOT",
                "summary": "很多人在讨论。",
                "why": "需要用户确认是否值得看。",
                "suggested_slot": "industry_trend",
            }],
        }
        updated, changed = ts.promote_attention_item(cache, "hot-pending")
    finally:
        ts._write_signal_cache = old_write
    assert changed is True
    assert updated["signals"][0]["manual_promoted"] is True
    assert updated["signals"][0]["evidence_status"] == "pending"
    print("✓ 手动加入但暂无证据时显示 pending")


def test_behavior_summary_positive_events_only():
    old_path = prefs.CLICK_LOG
    profile = {
        "learning": {
            "enabled": True,
            "days": 90,
            "event_weights": {
                "open_news": 0.5,
                "open_local": 1.5,
                "deep_library": 3.0,
            },
        }
    }
    with tempfile.TemporaryDirectory() as td:
        prefs.CLICK_LOG = Path(td) / "clicks.log"
        prefs.CLICK_LOG.write_text(
            "\n".join([
                '{"ts":"2026-07-07 08:31:00","kind":"open_news","slot":"consumer_growth","source":"aihot"}',
                '{"ts":"2026-07-07 08:32:00","kind":"deep_library","slot":"consumer_growth","source":"youtube"}',
                '{"ts":"2026-07-07 08:33:00","kind":"ignored","slot":"industry_trend","source":"aihot"}',
            ]),
            encoding="utf-8",
        )
        summary = prefs.behavior_summary(profile)
    prefs.CLICK_LOG = old_path
    assert summary["events_considered"] == 2
    assert summary["slot_weights"]["consumer_growth"] == 3.5
    assert "industry_trend" not in summary["slot_weights"]
    print("✓ 行为学习只累计正向动作，不把无操作当负反馈")


def test_suggestion_card_renders_explicit_confirmation_without_scores():
    from flask import render_template
    from app import app

    signal = {
        "title": "热点标题",
        "url": "https://example.com/news",
        "source": "测试信源",
        "summary": "一句完整总结。",
        "why": "产品人需要关注。",
        "links": [],
        "suggest": {
            "title": "互补视频",
            "url": "https://www.youtube.com/watch?v=abcdefghijk",
            "channel": "Example",
            "dur_min": 28,
            "published": "2026-07-01",
            "match_score": 88,
            "complement_reason": "热点给出结果；视频补充机制与真实案例。",
            "from_whitelist": True,
        },
        "slot": "consumer_growth",
        "slot_label": "C 端 AI 产品与增长",
        "item_id": "abc123",
    }
    with app.test_request_context("/"):
        html = render_template(
            "_signals.html",
            breaking=None,
            signals=[signal],
            signal_meta={"window_hours": 48, "generated_at": "2026-07-07 08:30"},
        )
    assert "库里缺这一块" in html
    assert "88% 互补" not in html
    assert "先看视频" in html
    assert "加入深度库" in html
    assert "确认入库" not in html
    assert "window.confirm" in html
    assert 'data-track-kind="watch_video"' in html
    print("✓ 推荐卡片隐藏内部评分，展示补足理由并二次确认")


def test_cached_library_link_enriches_and_renders_quote():
    from flask import render_template
    from app import app

    cache = {
        "signals": [{
            "title": "语言模型中的全局工作空间",
            "url": "https://example.com/news",
            "source": "测试信源",
            "summary": "一句完整总结。",
            "why": "产品人需要关注。",
            "links": [{
                "record_id": "local1",
                "title": "可解释性：理解AI模型如何思考",
                "platform": "YouTube",
                "deeplink": "https://www.youtube.com/watch?v=fGKNUvivvnc&t=30s",
                "ts": "0:30",
            }],
            "slot": "industry_trend",
            "slot_label": "1–3 个月行业趋势",
            "item_id": "abc123",
        }]
    }
    records = [{
        "id": "local1",
        "guests": "Jack、Emmanuel、Josh",
        "key_quotes": [
            "我们有时能抓住模型在写下它声称的思考过程的同时，看到它大脑里真正的思考过程——两者不一样。"
        ],
    }]
    enriched = ts.enrich_cached_link_quotes(cache, records)
    link = enriched["signals"][0]["links"][0]
    assert link["quote"].startswith("我们有时能抓住模型")
    assert link["quote_speaker"] == "Jack"

    with app.test_request_context("/"):
        html = render_template(
            "_signals.html",
            breaking=None,
            signals=enriched["signals"],
            attention=[],
            signal_meta={"window_hours": 48},
        )
    assert "你库里的相关金句" in html
    assert "Jack 说" in html
    assert "signal-quote-link" in html
    # 主链是站内详情页 + 金句锚点（与详情页同一 filter 计算，文本一致即命中）
    import app as app_module
    anchor = app_module._quote_anchor(link["quote"])
    assert f'href="/article/local1#{anchor}" class="signal-link' in html
    assert 'data-track-kind="open_local"' in html
    # 外部时间戳链降级为次要动作，ts 只出现在外链上
    assert "从 0:30 看" not in html
    assert "原片 0:30 ↗" in html
    assert 'data-track-kind="open_origin"' in html
    assert 'class="signal-link-origin" href="https://www.youtube.com/watch?v=fGKNUvivvnc&amp;t=30s"' in html
    print("✓ 库内补充展示为相关金句（站内主链 + 外链降级）")


def test_cached_link_without_record_id_falls_back_to_deeplink():
    """旧缓存兼容：link 只有 deeplink 没有 record_id → 回退外链渲染且不崩。"""
    from flask import render_template
    from app import app

    signal = {
        "title": "旧结构信号",
        "url": "https://example.com/news",
        "summary": "总结。",
        "why": "理由。",
        "links": [{
            "title": "旧缓存里的库内内容",
            "platform": "YouTube",
            "deeplink": "https://www.youtube.com/watch?v=oldvideo123&t=100s",
            "ts": "1:40",
        }],
        "slot": "industry_trend",
        "slot_label": "1–3 个月行业趋势",
        "item_id": "old1",
    }
    with app.test_request_context("/"):
        html = render_template(
            "_signals.html", breaking=None, signals=[signal],
            attention=[], signal_meta={"window_hours": 48},
        )
    assert 'href="https://www.youtube.com/watch?v=oldvideo123&amp;t=100s"' in html
    assert 'href="/article/' not in html
    assert "从 1:40 看" in html          # 主链即外链时 ts 保留在主链
    assert "signal-link-origin" not in html  # 无站内链就没有次级外链
    print("✓ 旧缓存 link 无 record_id 回退外链")


def test_cached_link_with_record_id_but_no_quote_links_without_fragment():
    """promote 内存态/enrich 未补到 quote：主链为无锚点的 /article/<id>。"""
    from flask import render_template
    from app import app

    signal = {
        "title": "无金句信号",
        "url": "https://example.com/news",
        "summary": "总结。",
        "why": "理由。",
        "links": [{
            "record_id": "rec9",
            "title": "库内内容",
            "platform": "YouTube",
            "deeplink": "https://www.youtube.com/watch?v=rec9video00&t=5s",
            "ts": "0:05",
        }],
        "slot": "consumer_growth",
        "slot_label": "C 端 AI 产品与增长",
        "item_id": "nq1",
    }
    with app.test_request_context("/"):
        html = render_template(
            "_signals.html", breaking=None, signals=[signal],
            attention=[], signal_meta={"window_hours": 48},
        )
    assert 'href="/article/rec9" class="signal-link' in html
    assert "/article/rec9#" not in html
    assert "你库里的金句补充" in html
    assert "signal-link-origin" in html
    print("✓ 有 record_id 无 quote 时主链无锚点")


def test_cached_link_empty_dict_renders_nothing():
    """link 为空 dict：整块（含 label 与外壳）不渲染，不产生空 href 可点元素。"""
    from flask import render_template
    from app import app

    signal = {
        "title": "空链接信号",
        "url": "https://example.com/news",
        "summary": "总结。",
        "why": "理由。",
        "links": [{}],
        "slot": "industry_trend",
        "slot_label": "1–3 个月行业趋势",
        "item_id": "el1",
    }
    with app.test_request_context("/"):
        html = render_template(
            "_signals.html", breaking=None, signals=[signal],
            attention=[], signal_meta={"window_hours": 48},
        )
    assert "signal-deep-local" not in html
    assert "你库里的" not in html
    assert 'href=""' not in html
    print("✓ 空 link 整块不渲染")


def test_attention_card_renders_user_choice():
    from flask import render_template
    from app import app

    attention = [{
        "item_id": "hot1",
        "title": "语言模型中的全局工作空间",
        "url": "https://www.anthropic.com/research/global-workspace",
        "source": "Anthropic Research",
        "summary": "Anthropic发现J-space内部神经模式。",
        "buzz_label": "模型内部机制与可解释性",
        "buzz_reason": "一手研究揭示模型内部机制。",
    }]
    with app.test_request_context("/"):
        html = render_template(
            "_signals.html",
            breaking=None,
            signals=[],
            attention=attention,
            signal_meta={"window_hours": 48},
        )
    assert "热议浮现" in html
    assert "加入首页判断" in html
    assert "先不加" in html
    assert "/signal/attention" in html
    print("✓ 热议浮现卡片展示用户选择")


def test_breaking_card_renders_action():
    from flask import render_template
    from app import app

    breaking = {
        "title": "Fable 5 正式发布",
        "url": "https://example.com/fable",
        "source": "Official",
        "summary": "Fable 5 正式发布并提供新的 Agent 产品形态。",
        "why": "它可能改变未来 1–3 个月的 C 端 Agent 交互设计。",
        "action": "本周应该测试",
        "verification_label": "已核对原文",
        "is_breaking": True,
        "item_id": "breaking1",
        "links": [],
    }
    with app.test_request_context("/"):
        html = render_template(
            "_signals.html",
            breaking=breaking,
            signals=[],
            signal_meta={"window_hours": 48},
        )
    assert "顶级大新闻" in html
    assert "本周应该测试" in html
    assert 'data-track-kind="open_breaking"' in html
    print("✓ 顶级大新闻展示行动判断")


def test_signal_freshness_daily_window():
    profile = {"delivery": {"hour": 8, "minute": 30}}
    payload = {"generated_at": "2026-07-07 08:31", "signals": []}
    tz = ZoneInfo("America/Los_Angeles")
    fresh = ts.signal_freshness(
        payload,
        now_ts=datetime(2026, 7, 7, 9, 0, tzinfo=tz).timestamp(),
        profile=profile,
    )
    assert fresh["status"] == "fresh", fresh
    assert fresh["label"] == "新鲜"
    expired = ts.signal_freshness(
        payload,
        now_ts=datetime(2026, 7, 8, 8, 31, tzinfo=tz).timestamp(),
        profile=profile,
    )
    assert expired["status"] == "expired", expired
    assert expired["is_expired"] is True
    print("✓ 今日判断按每日 8:30 窗口判断 freshness")


def test_signal_freshness_stays_fresh_until_next_delivery_time():
    profile = {"delivery": {"hour": 8, "minute": 30}}
    payload = {"generated_at": "2026-07-07 08:31", "signals": []}
    tz = ZoneInfo("America/Los_Angeles")

    next_day_early = ts.signal_freshness(
        payload,
        now_ts=datetime(2026, 7, 8, 1, 0, tzinfo=tz).timestamp(),
        profile=profile,
    )
    next_day_before_delivery = ts.signal_freshness(
        payload,
        now_ts=datetime(2026, 7, 8, 8, 29, tzinfo=tz).timestamp(),
        profile=profile,
    )
    at_next_delivery = ts.signal_freshness(
        payload,
        now_ts=datetime(2026, 7, 8, 8, 30, tzinfo=tz).timestamp(),
        profile=profile,
    )

    assert next_day_early["status"] == "fresh", next_day_early
    assert next_day_before_delivery["status"] == "fresh", next_day_before_delivery
    assert at_next_delivery["status"] == "expired", at_next_delivery
    print("✓ 今日判断在次日 8:30 前仍保持 fresh")


def test_freshness_does_not_relabel_yesterday_draft_as_today():
    profile = {"delivery": {"hour": 8, "minute": 30}}
    tz = ZoneInfo("America/Los_Angeles")
    payload = {
        "generated_at": "2026-07-07 08:31",
        "daily_draft": {
            "draft_date": "2026-07-07",
            "topics": [],
            "candidates": [],
            "attention": [],
        },
        "signals": [],
        "attention": [],
    }
    fresh = ts.with_signal_freshness(
        payload,
        now_ts=datetime(2026, 7, 8, 8, 29, tzinfo=tz).timestamp(),
        profile=profile,
    )
    expired = ts.with_signal_freshness(
        payload,
        now_ts=datetime(2026, 7, 8, 8, 30, tzinfo=tz).timestamp(),
        profile=profile,
    )
    assert fresh["freshness"]["status"] == "fresh"
    assert expired["freshness"]["status"] == "expired"
    assert fresh["daily_draft"]["draft_date"] == "2026-07-07"
    assert expired["daily_draft"]["draft_date"] == "2026-07-07"
    assert ts._parse_generated_at(payload["generated_at"]).tzinfo == tz
    print("✓ freshness 不会把昨日草稿冒充为今日草稿")


def test_missing_signal_state():
    state = ts.missing_signal_state({"delivery": {"hour": 8, "minute": 30}})
    assert state["freshness"]["status"] == "missing"
    assert state["signals"] == []
    assert state["attention"] == []
    print("✓ 缺失今日判断缓存有显式状态")


def test_read_signal_cache_marks_non_dict_json_invalid():
    old_cache = ts.SIGNAL_CACHE
    with tempfile.TemporaryDirectory() as td:
        try:
            for name, raw in (
                ("array", "[1]"),
                ("string", '"not a signal cache"'),
                ("number", "42"),
            ):
                path = Path(td) / f"{name}.json"
                path.write_text(raw, encoding="utf-8")
                ts.SIGNAL_CACHE = path
                cache = ts.read_signal_cache()
                assert cache is not None
                assert cache["freshness"]["status"] == "invalid", cache
                assert cache["signals"] == []
                assert cache["attention"] == []
        finally:
            ts.SIGNAL_CACHE = old_cache
    print("✓ 非对象 JSON 今日判断缓存返回显式 invalid 状态")


def test_read_signal_cache_marks_malformed_object_fields_invalid():
    old_cache = ts.SIGNAL_CACHE
    payload = {
        "generated_at": "2026-07-07 08:31",
        "signals": 42,
        "attention": [],
    }
    with tempfile.TemporaryDirectory() as td:
        try:
            path = Path(td) / "malformed-object.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            ts.SIGNAL_CACHE = path
            cache = ts.read_signal_cache()
        finally:
            ts.SIGNAL_CACHE = old_cache

    assert cache is not None
    assert cache["freshness"]["status"] == "invalid", cache
    assert cache["signals"] == []
    assert cache["attention"] == []
    print("✓ 对象 JSON 今日判断缓存字段形状异常时返回显式 invalid 状态")


def test_read_signal_cache_marks_malformed_breaking_field_invalid():
    old_cache = ts.SIGNAL_CACHE
    payload = {
        "generated_at": "2026-07-07 08:31",
        "breaking": 42,
        "signals": [],
        "attention": [],
    }
    with tempfile.TemporaryDirectory() as td:
        try:
            path = Path(td) / "malformed-breaking.json"
            path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            ts.SIGNAL_CACHE = path
            cache = ts.read_signal_cache()
        finally:
            ts.SIGNAL_CACHE = old_cache

    assert cache is not None
    assert cache["freshness"]["status"] == "invalid", cache
    assert cache["breaking"] is None
    assert cache["signals"] == []
    assert cache["attention"] == []
    print("✓ breaking 字段形状异常时返回显式 invalid 状态")


def test_read_signal_cache_marks_malformed_daily_draft_invalid():
    old_cache = ts.SIGNAL_CACHE
    malformed = [
        42,
        {"topics": [], "candidates": []},
        {"topics": 42, "candidates": [], "attention": []},
        {"topics": [], "candidates": 42, "attention": []},
        {"topics": [], "candidates": [], "attention": 42},
    ]
    with tempfile.TemporaryDirectory() as td:
        try:
            for index, draft in enumerate(malformed):
                path = Path(td) / f"malformed-draft-{index}.json"
                path.write_text(json.dumps({
                    "generated_at": "2026-07-07 08:31",
                    "signals": [],
                    "attention": [],
                    "daily_draft": draft,
                }), encoding="utf-8")
                ts.SIGNAL_CACHE = path
                cache = ts.read_signal_cache()
                assert cache["freshness"]["status"] == "invalid", cache
        finally:
            ts.SIGNAL_CACHE = old_cache
    print("✓ daily_draft 必须包含三个完整数组")


def test_atomic_signal_cache_write_rolls_back_and_cleans_temp_file():
    old_cache = ts.SIGNAL_CACHE
    old_replace = ts.os.replace
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "nested" / "today-signal.json"
        path.parent.mkdir(parents=True)
        previous = {
            "generated_at": "2026-07-07 08:31",
            "signals": [],
            "attention": [],
        }
        path.write_text(json.dumps(previous), encoding="utf-8")
        before = path.read_bytes()
        try:
            ts.SIGNAL_CACHE = path

            def fail_replace(source, target):
                raise OSError("simulated replace failure")

            ts.os.replace = fail_replace
            try:
                ts._write_signal_cache({**previous, "generated_at": "2026-07-08 08:31"})
            except OSError as exc:
                assert "simulated" in str(exc)
            else:
                raise AssertionError("replace failure must propagate")
        finally:
            ts.os.replace = old_replace
            ts.SIGNAL_CACHE = old_cache

        assert path.read_bytes() == before
        assert list(path.parent.glob(f".{path.name}.*.tmp")) == []
        assert json.loads(path.read_text(encoding="utf-8")) == previous
    print("✓ 原子写入失败时保留旧缓存并清理临时文件")


def test_editor_prompt_uses_stable_internal_enum_codes():
    prompt = ts._EDITOR_PROMPT
    assert "ai_product/founder/engineering/content/policy/security" in prompt
    assert "disputed/watching/unverified" in prompt
    assert '"affected_roles":["ai_product","engineering"]' in prompt
    assert '"verification_status":"watching"' in prompt


if __name__ == "__main__":
    test_probe()
    test_suggest_video_selects_complement()
    test_suggest_video_rejects_weak_match()
    test_normalize_editor_pick_breaking_action()
    test_priority_model_research_detected_and_ranked()
    test_priority_model_research_overrides_generic_industry_trend()
    test_generate_signals_builds_trustworthy_disjoint_event_draft()
    test_daily_brief_zero_max_topics_pauses_editor_selection()
    test_attention_candidate_surfaces_buzzy_unselected_item()
    test_promote_attention_item_adds_manual_signal_without_file_write()
    test_evidence_status_for_signal_shapes()
    test_promoted_attention_without_links_has_pending_evidence()
    test_behavior_summary_positive_events_only()
    test_suggestion_card_renders_explicit_confirmation_without_scores()
    test_cached_library_link_enriches_and_renders_quote()
    test_cached_link_without_record_id_falls_back_to_deeplink()
    test_cached_link_with_record_id_but_no_quote_links_without_fragment()
    test_cached_link_empty_dict_renders_nothing()
    test_attention_card_renders_user_choice()
    test_breaking_card_renders_action()
    test_signal_freshness_daily_window()
    test_signal_freshness_stays_fresh_until_next_delivery_time()
    test_freshness_does_not_relabel_yesterday_draft_as_today()
    test_missing_signal_state()
    test_read_signal_cache_marks_non_dict_json_invalid()
    test_read_signal_cache_marks_malformed_object_fields_invalid()
    test_read_signal_cache_marks_malformed_breaking_field_invalid()
    test_read_signal_cache_marks_malformed_daily_draft_invalid()
    test_atomic_signal_cache_write_rolls_back_and_cleans_temp_file()
    test_editor_prompt_uses_stable_internal_enum_codes()
    print("\n全部通过 ✅")
