"""Event topic draft tests.

Run: blog/.venv/bin/python blog/test_topic_drafts.py
"""

import json

from topic_drafts import (
    build_clusters,
    build_daily_draft,
    canonicalize_url,
    dedupe_input_items_by_canonical_url,
    dedupe_source_items,
    normalize_source_item,
    split_attention_candidates,
    topic_source_keys,
)


def item(title, url, source, score=80, **extra):
    return {
        "id": extra.pop("id", title),
        "title": title,
        "url": url,
        "source": source,
        "score": score,
        "summary": extra.pop("summary", f"{title} 的摘要。"),
        **extra,
    }


def editor_topic(cluster_index, title):
    return {
        "cluster_index": cluster_index,
        "category": "模型发布",
        "title": title,
        "what_happened": f"{title} 发生了。",
        "discussion_focus": [],
        "why_ranked": f"{title} 值得知道。",
    }


def test_same_publisher_does_not_inflate_source_count():
    rows = [
        normalize_source_item(item("A", "https://example.com/a?utm_source=x", "Example")),
        normalize_source_item(item("B", "https://example.com/b", "Example")),
        normalize_source_item(item("C", "https://official.ai/release", "Official")),
    ]
    unique = dedupe_source_items(rows)
    assert [row["publisher_key"] for row in unique] == ["example.com", "official.ai"]


def test_tracking_variants_are_globally_deduped_before_clustering():
    rows = dedupe_input_items_by_canonical_url([
        item("A", "https://example.com/a?utm_source=x", "Example", score=80),
        item("A better", "https://example.com/a", "Example", score=90),
        item("B", "https://example.com/b", "Example", score=70),
    ])
    assert [row["title"] for row in rows] == ["A better", "B"]


def test_hostname_root_and_unicode_dot_variants_share_one_identity():
    variants = (
        "https://openai.com/release",
        "https://openai.com./release",
        "https://openai。com/release",
        "https://openai．com/release",
        "https://openai｡com/release",
    )
    canonical = {canonicalize_url(value) for value in variants}
    assert canonical == {"https://openai.com/release"}, canonical

    publisher_keys = {
        normalize_source_item(item("Release", value, "OpenAI"))["publisher_key"]
        for value in variants
    }
    assert publisher_keys == {"openai.com"}, publisher_keys


def test_malformed_authority_is_skipped_instead_of_aborting_daily_input():
    malformed = ("http://[::1", "http://exa／mple.com/x", "https://host.test:bad/x")
    for value in malformed:
        assert canonicalize_url(value) == "", value
    rows = dedupe_input_items_by_canonical_url([
        item("Bad", malformed[0], "Bad"),
        item("Good", "https://example.com/good", "Good"),
    ])
    assert [row["title"] for row in rows] == ["Good"]


def test_dot_segments_cannot_spoof_a_shared_platform_account():
    assert canonicalize_url(
        "https://x.com/openai/../evil/status/1"
    ) == "https://x.com/evil/status/1"
    assert canonicalize_url(
        "https://x.com/openai/%2e%2e/evil/status/1"
    ) == "https://x.com/evil/status/1"
    assert canonicalize_url(
        "https://x.com/openai/%2f..%2fevil/status/1"
    ) == ""


def test_same_publisher_representative_is_stable_when_input_reverses():
    primary = normalize_source_item(item(
        "Official", "https://example.com/official", "Example",
        score=70, is_primary=True,
    ))
    recap = normalize_source_item(item(
        "Recap", "https://example.com/recap", "Example", score=99,
    ))
    assert dedupe_source_items([primary, recap])[0]["source_id"] == primary["source_id"]
    assert dedupe_source_items([recap, primary])[0]["source_id"] == primary["source_id"]


def test_cluster_indices_are_validated_and_omitted_items_survive():
    rows = [
        item("Release", "https://official.ai/release", "Official"),
        item("Analysis", "https://media.test/analysis", "Media"),
        item("Other", "https://other.test/news", "Other"),
    ]
    clusters = build_clusters(rows, [
        {"member_indices": [1, 2, 2, 99]},
        {"member_indices": [2]},
    ])
    assert [len(c["sources"]) for c in clusters] == [2, 1]
    assert clusters[1]["sources"][0]["title"] == "Other"


def test_llm_source_count_is_ignored_and_rank_is_contiguous():
    rows = [
        item("Release", "https://official.ai/release", "Official"),
        item("Analysis", "https://media.test/analysis", "Media"),
        item("Second", "https://second.test/news", "Second"),
    ]
    clusters = build_clusters(rows, [
        {"member_indices": [1, 2]},
        {"member_indices": [3]},
    ])
    draft = build_daily_draft(
        clusters,
        {"topics": [
            {
                "cluster_index": 1,
                "source_count": 99,
                "category": "模型发布",
                "title": "一次重大模型发布",
                "what_happened": "官方发布了新模型。",
                "discussion_focus": ["真实体验", "价格"],
                "why_ranked": "影响近期模型选择。",
            },
            {
                "cluster_index": 2,
                "category": "产品变化",
                "title": "第二个主题",
                "what_happened": "产品能力发生变化。",
                "discussion_focus": [],
                "why_ranked": "影响开发工作。",
            },
        ]},
        draft_date="2026-07-11",
        generated_at="2026-07-11 09:00",
        window_hours=48,
    )
    assert [topic["rank"] for topic in draft["topics"]] == [1, 2]
    assert draft["topics"][0]["independent_source_count"] == 2
    assert draft["topics"][1]["independent_source_count"] == 1


def test_topic_id_is_stable_when_cluster_input_order_changes():
    official = item("Official", "https://official.ai/release", "Official", score=100, is_primary=True)
    media = item("Media", "https://media.test/story", "Media", score=80)
    first = build_clusters([official, media], [{"member_indices": [1, 2]}])[0]
    second = build_clusters([media, official], [{"member_indices": [1, 2]}])[0]
    assert first["topic_id"] == second["topic_id"]


def test_duplicate_model_cluster_selection_is_ignored_and_reranked():
    rows = [
        item("One", "https://one.test/release", "One"),
        item("Two", "https://two.test/release", "Two"),
    ]
    clusters = build_clusters(rows, [{"member_indices": [1]}, {"member_indices": [2]}])
    payload = {"topics": [
        editor_topic(cluster_index=1, title="One"),
        editor_topic(cluster_index=1, title="Duplicate"),
        editor_topic(cluster_index=2, title="Two"),
    ]}
    draft = build_daily_draft(
        clusters, payload, draft_date="2026-07-11",
        generated_at="2026-07-11 09:00", window_hours=48,
    )
    assert [topic["title"] for topic in draft["topics"]] == ["One", "Two"]
    assert [topic["rank"] for topic in draft["topics"]] == [1, 2]


def test_required_topics_are_normalized_then_ordered_and_bool_index_is_rejected():
    rows = [
        item("First", "https://first.test/release", "First"),
        item("Required B", "https://required-b.test/release", "Required B"),
        item("Required A", "https://required-a.test/release", "Required A"),
    ]
    clusters = build_clusters(rows, [
        {"member_indices": [1]}, {"member_indices": [2]}, {"member_indices": [3]},
    ])
    payload = {"topics": [
        editor_topic(1, "Editor first"),
        {**editor_topic(True, "Boolean is not cluster one")},
        editor_topic(3, "Required A"),
        editor_topic(2, "Required B"),
        editor_topic(3, "Duplicate required A"),
        {"cluster_index": 99},
        {},
    ]}
    draft = build_daily_draft(
        clusters, payload, draft_date="2026-08-08",
        generated_at="2026-08-08 08:35", window_hours=48,
        required_cluster_indices=[2, 3],
    )
    assert [topic["title"] for topic in draft["topics"]] == [
        "Required B", "Required A", "Editor first",
    ]
    assert draft["required_priority_topic_ids"] == [
        clusters[1]["topic_id"], clusters[2]["topic_id"],
    ]
    assert "priority_omissions" not in draft


def test_required_omissions_are_computed_from_normalized_final_topics():
    rows = [
        item("Required", "https://required.test/release", "Required"),
        item("Other", "https://other.test/release", "Other"),
    ]
    clusters = build_clusters(rows, [
        {"member_indices": [1]}, {"member_indices": [2]},
    ])
    malformed = {"topics": [
        {**editor_topic(True, "Boolean")},
        editor_topic(2, "Other"),
        editor_topic(2, "Duplicate"),
        {},
    ]}
    draft = build_daily_draft(
        clusters, malformed, draft_date="2026-08-08",
        generated_at="2026-08-08 08:35", window_hours=48,
        required_cluster_indices=[1],
    )
    assert [topic["topic_id"] for topic in draft["topics"]] == [clusters[1]["topic_id"]]
    assert draft["priority_omissions"] == [clusters[0]["topic_id"]]

    empty = build_daily_draft(
        clusters, {"topics": []}, draft_date="2026-08-08",
        generated_at="2026-08-08 08:35", window_hours=48,
        max_topics=0, required_cluster_indices=[1],
    )
    assert empty["topics"] == []
    assert empty["priority_omissions"] == [clusters[0]["topic_id"]]


def test_editor_cluster_index_requires_a_real_json_integer():
    clusters = build_clusters(
        [item("Only", "https://only.test/release", "Only")],
        [{"member_indices": [1]}],
    )
    for invalid in (True, 1.5, float("nan"), {"index": 1}, "1", None):
        draft = build_daily_draft(
            clusters,
            {"topics": [{**editor_topic(1, "Only"), "cluster_index": invalid}]},
            draft_date="2026-08-08", generated_at="2026-08-08 08:35",
            window_hours=48, required_cluster_indices=[1],
        )
        assert draft["topics"] == [], invalid
        assert draft["priority_omissions"] == [clusters[0]["topic_id"]]


def test_required_topic_in_fourth_valid_editor_row_is_still_selected_first():
    rows = [
        item(f"Topic {index}", f"https://topic{index}.test/release", f"Topic {index}")
        for index in range(1, 5)
    ]
    clusters = build_clusters(rows, [
        {"member_indices": [index]} for index in range(1, 5)
    ])
    draft = build_daily_draft(
        clusters,
        {"topics": [editor_topic(index, f"Topic {index}") for index in range(1, 5)]},
        draft_date="2026-08-08", generated_at="2026-08-08 08:35",
        window_hours=48, required_cluster_indices=[4],
    )
    assert [topic["title"] for topic in draft["topics"]] == [
        "Topic 4", "Topic 1", "Topic 2",
    ]
    assert "priority_omissions" not in draft


def test_candidate_defaults_and_topic_aliases_come_from_trusted_cluster():
    rows = [
        item(
            "Official release",
            "https://official.ai/release",
            "Official",
            summary="First sentence. Extra context.",
            is_primary=True,
        ),
        item("Candidate", "https://candidate.test/news", "Candidate", summary="Candidate fact"),
    ]
    clusters = build_clusters(rows, [{"member_indices": [1]}, {"member_indices": [2]}])
    draft = build_daily_draft(
        clusters,
        {"topics": [{
            **editor_topic(1, "Edited title"),
            "discussion_focus": [" one ", "", "two", "three", "four"],
            "missing_angle": "Real usage",
            "video_queries": [" query one ", "", "query two", "query three"],
        }]},
        draft_date="2026-07-11",
        generated_at="2026-07-11 09:00",
        window_hours=48,
    )
    selected = draft["topics"][0]
    assert selected["discussion_focus"] == ["one", "two", "three", "four"]
    assert selected["item_id"] == selected["topic_id"]
    assert selected["url"] == "https://official.ai/release"
    assert selected["source"] == "Official"
    assert selected["summary"] == selected["what_happened"]
    assert selected["why"] == selected["why_ranked"]
    assert selected["video_queries"] == ["query one", "query two"]

    candidate = draft["candidates"][0]
    assert candidate["rank"] == 0
    assert candidate["title"] == "Candidate"
    assert candidate["what_happened"] == "Candidate fact。"
    assert candidate["discussion_focus"] == []
    assert candidate["why_ranked"] == "等待编辑确认"


def test_attention_split_is_disjoint_and_uses_supported_statuses():
    rows = [
        item("High", "https://high.test/news", "High", score=95),
        item("Medium", "https://medium.test/news", "Medium", score=75),
        item("Low", "https://low.test/news", "Low", score=40),
    ]
    clusters = build_clusters(rows, [])
    draft = build_daily_draft(
        clusters,
        {"topics": []},
        draft_date="2026-07-11",
        generated_at="2026-07-11 09:00",
        window_hours=48,
    )
    attention, remaining = split_attention_candidates(draft["candidates"], limit=2)
    assert [topic["title"] for topic in attention] == ["High", "Medium"]
    assert [topic["attention_status"] for topic in attention] == ["rising", "watch"]
    assert {topic["topic_id"] for topic in attention}.isdisjoint(
        {topic["topic_id"] for topic in remaining}
    )
    assert all(topic["buzz_level"] in {1, 2, 3} for topic in attention)
    assert topic_source_keys(attention[0]) == {
        attention[0]["sources"][0]["source_id"],
        attention[0]["sources"][0]["canonical_url"],
    }


def test_main_line_is_cleaned_truncated_and_defaults_empty():
    from daily_issues import DAILY_TEXT_LIMITS

    clusters = build_clusters(
        [item("Only", "https://only.test/news", "Only")],
        [{"member_indices": [1]}],
    )
    kwargs = dict(draft_date="2026-07-11", generated_at="2026-07-11 09:00", window_hours=48)
    draft = build_daily_draft(
        clusters,
        {"topics": [editor_topic(1, "Only")], "main_line": "  今天的\n主线  "},
        **kwargs,
    )
    assert draft["main_line"] == "今天的 主线"  # 压缩空白并去首尾
    long = build_daily_draft(clusters, {"topics": [], "main_line": "长" * 99}, **kwargs)
    assert len(long["main_line"]) == DAILY_TEXT_LIMITS["main_line_max"]
    assert build_daily_draft(clusters, {"topics": []}, **kwargs)["main_line"] == ""
    assert build_daily_draft(clusters, None, **kwargs)["main_line"] == ""
    # LLM 形状漂移（非字符串）按空丢弃，不产出 repr 垃圾串
    for drifted in (42, ["句一", "句二"], {"text": "句"}):
        draft = build_daily_draft(clusters, {"topics": [], "main_line": drifted}, **kwargs)
        assert draft["main_line"] == "", drifted


def test_model_title_is_truncated_before_it_reaches_the_publish_gate():
    from daily_issues import DAILY_TEXT_LIMITS
    from daily_editor import apply_selection

    clusters = build_clusters(
        [item("Source", "https://source.test/news", "Source")],
        [{"member_indices": [1]}],
    )
    long_title = "超长模型标题" * 20
    draft = build_daily_draft(
        clusters,
        {"topics": [{
            "cluster_index": 1,
            "category": "模型发布",
            "title": long_title,
            "what_happened": "官方发布了新模型。",
            "discussion_focus": [],
            "why_ranked": "它会影响近期产品判断。",
        }]},
        draft_date="2026-08-07",
        generated_at="2026-08-07 08:35",
        window_hours=48,
    )

    assert len(draft["topics"][0]["title"]) == DAILY_TEXT_LIMITS["title_max"]
    assert draft["topics"][0]["title"] == long_title[:DAILY_TEXT_LIMITS["title_max"]]
    selected = apply_selection(
        draft,
        [{"topic_id": draft["topics"][0]["topic_id"]}],
    )
    assert selected[0]["title"] == draft["topics"][0]["title"]


def test_source_title_is_truncated_before_attention_reaches_publish_gate():
    from datetime import datetime
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from daily_editor import apply_selection
    from daily_issues import DAILY_TEXT_LIMITS, DailyIssueStore

    # 2026-08-07 production incident: this 62-character provider headline was
    # promoted to attention unchanged and blocked the entire issue at 60.
    long_title = (
        "NVIDIA 发布 Alpamayo 2 Super：面向 Robotaxi 与自动驾驶的 "
        "34B 开源视觉-语言-动作模型"
    )
    assert len(long_title) == DAILY_TEXT_LIMITS["title_max"] + 2
    rows = [
        item("Selected", "https://selected.test/news", "Selected"),
        item(
            long_title,
            "https://attention.test/news",
            "Attention",
            summary="简短摘要。",
        ),
    ]
    clusters = build_clusters(rows, [
        {"member_indices": [1]},
        {"member_indices": [2]},
    ])
    for cluster in clusters:
        for source in cluster["sources"]:
            source["verification_status"] = "readable"
    draft = build_daily_draft(
        clusters,
        {"topics": [editor_topic(1, "Selected")]},
        draft_date="2026-08-07",
        generated_at="2026-08-07 08:35",
        window_hours=48,
    )
    attention, remaining = split_attention_candidates(draft["candidates"], limit=1)
    draft["attention"] = attention
    draft["candidates"] = remaining
    selected = apply_selection(
        draft,
        [{"topic_id": draft["topics"][0]["topic_id"]}],
    )

    assert len(attention[0]["title"]) == DAILY_TEXT_LIMITS["title_max"]
    with TemporaryDirectory() as tmp:
        issue = DailyIssueStore(Path(tmp), "Asia/Shanghai").publish(
            "2026-08-07",
            selected,
            attention,
            now=datetime.fromisoformat("2026-08-07T08:35:00+08:00"),
        )
    assert issue["attention"][0]["title"] == long_title[:DAILY_TEXT_LIMITS["title_max"]]


def test_explicit_zero_limits_select_nothing():
    clusters = build_clusters(
        [item("Only", "https://only.test/news", "Only")],
        [{"member_indices": [1]}],
    )
    draft = build_daily_draft(
        clusters,
        {"topics": [editor_topic(1, "Only")]},
        draft_date="2026-07-11",
        generated_at="2026-07-11 09:00",
        window_hours=48,
        max_topics=0,
    )
    assert draft["topics"] == []
    assert [topic["title"] for topic in draft["candidates"]] == ["Only"]
    attention, remaining = split_attention_candidates(draft["candidates"], limit=0)
    assert attention == []
    assert [topic["title"] for topic in remaining] == ["Only"]


def test_private_source_item_map_does_not_leak_into_daily_draft():
    rows = [
        item(
            "Seedance 2.5 API 正式上线", "https://official.test/seedance", "Official",
            summary="Seedance 2.5 视频生成模型 API 正式开放。",
            private_reader_note="must remain private",
        ),
    ]
    cluster = build_clusters(rows, [{"member_indices": [1]}])[0]
    assert cluster["_source_items"]
    draft = build_daily_draft(
        [cluster], {"topics": [editor_topic(1, "Seedance 发布")]},
        draft_date="2026-08-08", generated_at="2026-08-08 08:35", window_hours=48,
    )
    serialized = json.dumps(draft, ensure_ascii=False)
    assert "_source_items" not in serialized
    assert "must remain private" not in serialized


if __name__ == "__main__":
    test_same_publisher_does_not_inflate_source_count()
    test_tracking_variants_are_globally_deduped_before_clustering()
    test_hostname_root_and_unicode_dot_variants_share_one_identity()
    test_malformed_authority_is_skipped_instead_of_aborting_daily_input()
    test_dot_segments_cannot_spoof_a_shared_platform_account()
    test_same_publisher_representative_is_stable_when_input_reverses()
    test_cluster_indices_are_validated_and_omitted_items_survive()
    test_llm_source_count_is_ignored_and_rank_is_contiguous()
    test_topic_id_is_stable_when_cluster_input_order_changes()
    test_duplicate_model_cluster_selection_is_ignored_and_reranked()
    test_required_topics_are_normalized_then_ordered_and_bool_index_is_rejected()
    test_required_omissions_are_computed_from_normalized_final_topics()
    test_editor_cluster_index_requires_a_real_json_integer()
    test_required_topic_in_fourth_valid_editor_row_is_still_selected_first()
    test_candidate_defaults_and_topic_aliases_come_from_trusted_cluster()
    test_attention_split_is_disjoint_and_uses_supported_statuses()
    test_main_line_is_cleaned_truncated_and_defaults_empty()
    test_model_title_is_truncated_before_it_reaches_the_publish_gate()
    test_source_title_is_truncated_before_attention_reaches_publish_gate()
    test_explicit_zero_limits_select_nothing()
    test_private_source_item_map_does_not_leak_into_daily_draft()
    print("\n全部通过 ✅")
