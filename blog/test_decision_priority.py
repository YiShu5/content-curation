"""日报 P0 决策优先级的离线对抗性测试。

运行：blog/.venv/bin/python blog/test_decision_priority.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import today_signal as ts


def _seedance_launch(**overrides):
    item = {
        "title": "Seedance 2.5 API 正式上线",
        "summary": "字节跳动正式发布 Seedance 2.5 视频生成模型，API 现已向开发者开放。",
        "source": "Seedance 官方",
        "url": "https://seedance.bytedance.com/api/seedance-2-5",
        "score": 96,
    }
    item.update(overrides)
    return item


def test_formal_seedance_api_launch_is_p0_and_outranks_model_research():
    launch = _seedance_launch()
    research = {
        "title": "语言模型中的全局工作空间",
        "summary": "Anthropic 研究揭示模型内部表征。",
        "source": "Anthropic Research",
        "url": "https://www.anthropic.com/research/global-workspace",
        "score": 999,
    }

    priority = ts._decision_priority_kind(launch)
    assert priority and priority["kind"] == "major_model_release", priority
    assert priority["reason"], priority
    assert ts._priority_rank(launch) > ts._priority_rank(research)
    assert ts._pool_candidates([research, launch])[0]["title"] == launch["title"]
    print("✓ Seedance API 正式上线是高于模型研究的 P0")


def test_conservative_english_model_release_vocabulary_accepts_true_positives():
    releases = [
        {
            "title": "Claude Opus 5 is now generally available",
            "summary": "Anthropic makes Claude Opus 5 available to customers.",
            "source": "Anthropic",
            "url": "https://www.anthropic.com/news/claude-opus-5",
        },
        {
            "title": "Sora 3 ships today",
            "summary": "OpenAI's video generation model ships to users today.",
            "source": "OpenAI",
            "url": "https://openai.com/index/sora-3/",
        },
    ]

    for release in releases:
        assert ts._decision_priority_kind(release), release["title"]
    print("✓ 英文正式模型发布会命中 P0")


def test_p0_rejects_lookalike_non_releases():
    cases = {
        "rumor": _seedance_launch(title="传闻：Seedance 2.5 API 即将上线"),
        "leak": _seedance_launch(title="泄漏：Seedance 2.5 API 已流出"),
        "benchmark": _seedance_launch(title="Seedance 2.5 跑分登顶", summary="最新 benchmark 显示分数领先。"),
        "delayed launch": _seedance_launch(title="Seedance 2.5 API 延期发布"),
        "third-party integration": _seedance_launch(
            title="Runway 支持 Seedance 2.5 的更多角色参考",
            summary="Runway 正式上线对 Seedance 2.5 视频生成 API 的支持。",
            source="Runway",
        ),
        "minor update": _seedance_launch(title="Seedance 2.5 API 小更新"),
        "beta": _seedance_launch(title="Seedance 2.5 API beta 开放测试"),
        "api alone": {
            "title": "Stripe API 正式上线",
            "summary": "Stripe announces general availability for its payments API.",
            "source": "Stripe",
            "url": "https://stripe.com/news/api-launch",
        },
        "english third-party support": {
            "title": "Runway makes support for Seedance model API generally available",
            "summary": "Runway makes its support for the Seedance model API available.",
            "source": "Runway",
            "url": "https://runwayml.com/news/seedance-support",
        },
        "negated launch": _seedance_launch(
            title="Seedance 2.5 model 正式发布 — correction: it did NOT launch",
            summary="The earlier launch claim was incorrect.",
        ),
        "chinese negated launch": _seedance_launch(
            title="Seedance 2.5 模型并未正式发布",
        ),
        "chinese not formal release": _seedance_launch(
            title="Seedance 2.5 模型不是正式发布",
        ),
        "chinese not yet released": _seedance_launch(
            title="Seedance 2.5 模型尚未发布",
        ),
        "chinese not yet formally released": _seedance_launch(
            title="Seedance 2.5 模型尚未正式发布",
        ),
        "chinese not formally released": _seedance_launch(
            title="Seedance 2.5 模型未正式发布",
        ),
    }

    for name, item in cases.items():
        assert ts._decision_priority_kind(item) is None, name
    print("✓ 传闻、泄漏、跑分、延期、接入、小更新、beta、非 AI API、支持与中英文否定发布均不误判 P0")


def test_cluster_prompt_contains_editorial_decision_evidence():
    primary = _seedance_launch()
    lines = ts._cluster_lines([{
        "primary_item": primary,
        "sources": [
            {"publisher": "Seedance 官方", "canonical_url": primary["url"]},
            {"publisher": "独立媒体", "canonical_url": "https://example.com/seedance"},
        ],
    }])

    assert "内部讨论度：96" in lines
    assert "独立来源数：2" in lines
    assert "决策优先级：P0" in lines
    assert "优先原因：" in lines
    print("✓ 主编输入含讨论度、独立来源数与 P0 原因")


def test_cluster_score_display_rejects_non_numeric_internal_values():
    for value in (float("nan"), True, {"score": 96}):
        lines = ts._cluster_lines([{
            "primary_item": _seedance_launch(score=value),
            "sources": [],
        }])
        assert "内部讨论度：0" in lines, (value, lines)
    print("✓ NaN、布尔与对象 score 不会崩溃或伪装成讨论度")


def test_score_normalization_orders_candidates_and_keeps_buzz_safe():
    pool = ts._pool_candidates([
        {"title": "数字分", "score": 90},
        {"title": "数字字符串分", "score": "80"},
        {"title": "布尔分", "score": True},
        {"title": "对象分", "score": {"score": 999}},
        {"title": "NaN 分", "score": float("nan")},
    ])
    assert [item["title"] for item in pool] == [
        "数字分", "数字字符串分", "布尔分", "对象分", "NaN 分",
    ]

    for value in (True, {"score": 99}, float("nan")):
        item = {
            "title": "热议项", "summary": "viral", "source": "Hacker News",
            "url": "https://example.com/buzz", "score": value,
        }
        buzz = ts._buzz_signal_kind(item)
        assert buzz and buzz["level"] == 2, (value, buzz)
        assert ts._make_attention_item(item, buzz)["score"] == 0
    print("✓ 排序与热议链路将异常 score 降为零且不崩溃")


def _release_item(url, source, *, title="Seedance 2.5 API 正式上线", summary="Seedance 2.5 视频生成模型 API 现已正式向开发者开放。", **extra):
    item = {
        "title": title,
        "summary": summary,
        "source": source,
        "url": url,
        "category": "模型发布",
        "score": 90,
    }
    item.update(extra)
    return item


def _fallback_cluster(*alternates):
    primary = _release_item(
        "https://seedance.example.com/api", "Seedance 官方", is_primary=True,
    )
    rows = [primary, *alternates]
    cluster = ts.topic_drafts.build_clusters(
        rows, [{"member_indices": list(range(1, len(rows) + 1))}]
    )[0]
    return primary, cluster


def test_source_fallback_promotes_only_same_exact_release_and_preserves_event():
    alternate = _release_item(
        "https://media.example.com/seedance-api", "Independent Media",
        title="SEEDANCE-v2.5 API is generally available",
        summary="The Seedance 2.5 video generation model API is generally available.",
    )
    primary, cluster = _fallback_cluster(alternate)
    original_topic_id = cluster["topic_id"]
    original_semantics = {
        key: cluster["primary_item"][key] for key in ("title", "summary", "category")
    }
    calls = []
    old_read = ts.read_original
    try:
        def fake_read(url):
            calls.append(url)
            if url == primary["url"]:
                return {"readable": False, "text": "official reader failed"}
            return {"readable": True, "text": "Independent confirmation of the API launch."}

        ts.read_original = fake_read
        readable = ts._read_cluster_primaries([cluster])
    finally:
        ts.read_original = old_read

    assert calls == [primary["url"], alternate["url"]]
    assert len(readable) == 1
    promoted = readable[0]
    assert promoted["topic_id"] == original_topic_id
    assert {key: promoted["primary_item"][key] for key in original_semantics} == original_semantics
    assert promoted["primary_item"]["url"] == alternate["url"]
    assert promoted["primary_item"]["source"] == alternate["source"]
    statuses = {source["canonical_url"]: source["verification_status"] for source in promoted["sources"]}
    assert statuses == {
        ts.topic_drafts.canonicalize_url(primary["url"]): "unchecked",
        ts.topic_drafts.canonicalize_url(alternate["url"]): "readable",
    }
    print("✓ 同一 Seedance API 正式发布可由可读独立来源核验且保留事件语义")


def test_source_fallback_rejects_nonidentical_or_ambiguous_alternates():
    cases = {
        "integration": _release_item(
            "https://runway.example.com/support", "Runway",
            title="Runway makes support for Seedance 2.5 API generally available",
            summary="Runway now supports the Seedance 2.5 model API.",
        ),
        "different version": _release_item(
            "https://media.example.com/seedance-26", "Media Version",
            title="Seedance 2.6 API is generally available",
            summary="Seedance 2.6 video generation model API is generally available.",
        ),
        "different model": _release_item(
            "https://media.example.com/kling-api", "Media Model",
            title="Kling 2.1 API is generally available",
            summary="Kling 2.1 video generation model API is generally available.",
        ),
        "different surface": _release_item(
            "https://media.example.com/seedance-weights", "Media Weights",
            title="Seedance 2.5 open weights 正式发布",
            summary="Seedance 2.5 video generation model open weights are now available.",
        ),
        "rumor": _release_item(
            "https://media.example.com/seedance-rumor", "Media Rumor",
            title="Rumor: Seedance 2.5 API is generally available",
            summary="A rumor claims the Seedance 2.5 video generation model API launched.",
        ),
        "preview": _release_item(
            "https://media.example.com/seedance-preview", "Media Preview",
            title="Seedance 2.5 API preview is generally available",
        ),
        "beta": _release_item(
            "https://media.example.com/seedance-beta", "Media Beta",
            title="Seedance 2.5 API beta is generally available",
        ),
        "delay": _release_item(
            "https://media.example.com/seedance-delay", "Media Delay",
            title="Seedance 2.5 API launch is delayed",
        ),
        "ambiguous": _release_item(
            "https://media.example.com/two-models", "Media Ambiguous",
            title="Seedance 2.5 API and Kling 2.1 API are generally available",
            summary="Two video generation model API releases are discussed together.",
        ),
        "source-url-only": _release_item(
            "https://media.example.com/seedance-2-5-model-api", "Seedance 2.5 model API",
            title="A product update is generally available",
            summary="The product update is available to customers.",
        ),
    }
    for name, alternate in cases.items():
        primary, cluster = _fallback_cluster(alternate)
        calls = []
        old_read = ts.read_original
        try:
            def fake_read(url):
                calls.append(url)
                if url != primary["url"]:
                    raise AssertionError(f"unexpected fallback read: {url}")
                return {"readable": False, "text": "primary unreadable"}

            ts.read_original = fake_read
            assert ts._read_cluster_primaries([cluster]) == [], name
        finally:
            ts.read_original = old_read
        assert calls == [primary["url"]], (name, calls)
    print("✓ 接入、不同版本/发布面、传闻和双模型报道不能替代事件核验")


def test_source_fallback_requires_exact_readability_and_caps_attempts():
    alternate = _release_item("https://media.example.com/same", "Media Same")
    primary, cluster = _fallback_cluster(alternate)
    calls = []
    old_read = ts.read_original
    try:
        replies = {
            primary["url"]: {"readable": "false", "text": "not a boolean"},
            alternate["url"]: {"readable": True, "text": "   "},
        }
        ts.read_original = lambda url: calls.append(url) or replies[url]
        assert ts._read_cluster_primaries([cluster]) == []
    finally:
        ts.read_original = old_read
    assert calls == [primary["url"], alternate["url"]]

    alternates = [
        _release_item(f"https://media{i}.example.com/same", f"Media {i}")
        for i in range(1, 5)
    ]
    primary, cluster = _fallback_cluster(*alternates)
    calls = []
    old_read = ts.read_original
    try:
        ts.read_original = lambda url: calls.append(url) or {"readable": False, "text": "failed"}
        assert ts._read_cluster_primaries([cluster]) == []
    finally:
        ts.read_original = old_read
    assert calls == [primary["url"], alternates[0]["url"], alternates[1]["url"]]
    print("✓ 可读必须严格为 True 且有正文，fallback 最多尝试三个 URL")


if __name__ == "__main__":
    test_formal_seedance_api_launch_is_p0_and_outranks_model_research()
    test_conservative_english_model_release_vocabulary_accepts_true_positives()
    test_p0_rejects_lookalike_non_releases()
    test_cluster_prompt_contains_editorial_decision_evidence()
    test_cluster_score_display_rejects_non_numeric_internal_values()
    test_score_normalization_orders_candidates_and_keeps_buzz_safe()
    test_source_fallback_promotes_only_same_exact_release_and_preserves_event()
    test_source_fallback_rejects_nonidentical_or_ambiguous_alternates()
    test_source_fallback_requires_exact_readability_and_caps_attempts()
    print("✓ decision-priority 全部通过")
