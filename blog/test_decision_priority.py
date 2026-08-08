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


if __name__ == "__main__":
    test_formal_seedance_api_launch_is_p0_and_outranks_model_research()
    test_conservative_english_model_release_vocabulary_accepts_true_positives()
    test_p0_rejects_lookalike_non_releases()
    test_cluster_prompt_contains_editorial_decision_evidence()
    test_cluster_score_display_rejects_non_numeric_internal_values()
    test_score_normalization_orders_candidates_and_keeps_buzz_safe()
    print("✓ decision-priority 全部通过")
