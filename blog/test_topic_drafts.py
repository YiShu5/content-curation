"""Event topic draft tests.

Run: blog/.venv/bin/python blog/test_topic_drafts.py
"""

import json
import tempfile
from pathlib import Path

import topic_drafts

from topic_drafts import (
    build_clusters,
    build_daily_draft,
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


def test_external_canonical_topic_id_cannot_override_local_identity():
    forced = "topic-forced-identity"
    hostile = build_clusters(
        [item(
            "Release", "https://official.test/release", "Official",
            canonical_topic_id=forced,
        )],
        [{"member_indices": [1]}],
    )
    ordinary = build_clusters(
        [item(
            "Release", "https://official.test/release", "Official",
        )],
        [{"member_indices": [1]}],
    )

    assert hostile[0]["topic_id"] == ordinary[0]["topic_id"]
    assert hostile[0]["topic_id"].startswith("topic-")
    assert hostile[0]["topic_id"] != forced


def test_manual_identity_config_reuses_canonical_topic_across_new_source_urls():
    canonical_topic_id = "topic-openai-model-release"
    previous_path = getattr(topic_drafts, "TOPIC_IDENTITIES_PATH", None)
    with tempfile.TemporaryDirectory() as tmp:
        identity_path = Path(tmp) / "topic-identities.json"
        identity_path.write_text(json.dumps({
            "version": 1,
            "topics": [{
                "topic_id": canonical_topic_id,
                "source_urls": [
                    "https://official.test/releases/model-v1",
                    "https://official.test/news/model-v1-general-availability",
                ],
            }],
        }), encoding="utf-8")
        topic_drafts.TOPIC_IDENTITIES_PATH = identity_path
        try:
            announcement = build_clusters(
                [item(
                    "Model V1 announced",
                    "https://official.test/releases/model-v1",
                    "Official",
                    is_primary=True,
                )],
                [{"member_indices": [1]}],
            )[0]
            general_availability = build_clusters(
                [item(
                    "Model V1 generally available",
                    "https://official.test/news/model-v1-general-availability",
                    "Official",
                    is_primary=True,
                )],
                [{"member_indices": [1]}],
            )[0]
        finally:
            if previous_path is None:
                delattr(topic_drafts, "TOPIC_IDENTITIES_PATH")
            else:
                topic_drafts.TOPIC_IDENTITIES_PATH = previous_path

    assert announcement["topic_id"] == canonical_topic_id
    assert general_availability["topic_id"] == canonical_topic_id


def test_conflicting_identity_is_ignored_and_similar_unconfirmed_titles_stay_separate():
    with tempfile.TemporaryDirectory() as tmp:
        identity_path = Path(tmp) / "topic-identities.json"
        identity_path.write_text(json.dumps({
            "version": 1,
            "topics": [
                {
                    "topic_id": "topic-first-confirmation",
                    "source_urls": [
                        "https://official.test/release?utm_source=first",
                    ],
                },
                {
                    "topic_id": "topic-conflicting-confirmation",
                    "source_urls": ["https://official.test/release"],
                },
            ],
        }), encoding="utf-8")
        identities = topic_drafts.load_topic_identities(identity_path)

    assert "https://official.test/release" not in identities

    first = build_clusters(
        [item("Same model update", "https://one.test/report", "One")],
        [{"member_indices": [1]}],
        topic_identities=identities,
    )[0]
    second = build_clusters(
        [item("Same model update", "https://two.test/report", "Two")],
        [{"member_indices": [1]}],
        topic_identities=identities,
    )[0]
    assert first["topic_id"] != second["topic_id"]


def test_unconfirmed_primary_does_not_inherit_secondary_source_identity():
    confirmed_topic_id = "topic-confirmed-release"
    primary_url = "https://official.test/new-primary"
    secondary_url = "https://media.test/known-coverage"
    cluster = build_clusters(
        [
            item(
                "New primary report",
                primary_url,
                "Official",
                score=100,
                is_primary=True,
            ),
            item("Known coverage", secondary_url, "Media", score=90),
        ],
        [{"member_indices": [1, 2]}],
        topic_identities={secondary_url: confirmed_topic_id},
    )[0]

    assert cluster["topic_id"] != confirmed_topic_id


def test_identity_config_accepts_only_valid_exact_url_assignments():
    with tempfile.TemporaryDirectory() as tmp:
        identity_path = Path(tmp) / "topic-identities.json"
        identity_path.write_text(json.dumps({
            "version": 1,
            "topics": [
                {
                    "topic_id": "topic-confirmed-release",
                    "source_urls": [
                        "https://www.official.test/release/?utm_source=editor",
                        "javascript:alert(1)",
                    ],
                },
                {
                    "topic_id": "not-a-topic-id",
                    "source_urls": ["https://invalid.test/release"],
                },
                {
                    "topic_id": "topic-invalid-shape",
                    "source_urls": "https://invalid.test/not-a-list",
                },
            ],
        }), encoding="utf-8")

        identities = topic_drafts.load_topic_identities(identity_path)

    assert identities == {
        "https://official.test/release": "topic-confirmed-release",
    }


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


def test_editor_topic_keeps_only_supported_affected_roles_and_status():
    clusters = build_clusters(
        [item("Only", "https://only.test/news", "Only")],
        [{"member_indices": [1]}],
    )
    raw = editor_topic(1, "Only")
    raw["affected_roles"] = ["ai_product", "engineering", "无效角色", "ai_product"]
    raw["verification_status"] = "watching"
    draft = build_daily_draft(
        clusters,
        {"topics": [raw]},
        draft_date="2026-07-11",
        generated_at="2026-07-11 09:00",
        window_hours=48,
    )
    selected = draft["topics"][0]
    assert selected["affected_roles"] == ["ai_product", "engineering"]
    assert selected["verification_status"] == "watching"

    raw["affected_roles"] = ["无效角色"]
    raw["verification_status"] = "模型自信"
    selected = build_daily_draft(
        clusters, {"topics": [raw]}, draft_date="2026-07-11",
        generated_at="2026-07-11 09:00", window_hours=48,
    )["topics"][0]
    assert "affected_roles" not in selected
    assert "verification_status" not in selected


def test_new_sources_store_internal_source_type_codes_only():
    official = normalize_source_item(item(
        "Official", "https://official.test/release", "Official",
        source_type="official",
    ))
    primary = normalize_source_item(item(
        "Primary", "https://primary.test/release", "Primary",
        is_primary=True,
    ))
    legacy_label = normalize_source_item(item(
        "Legacy", "https://legacy.test/release", "Legacy",
        source_type="官方信息",
    ))

    assert official["source_type"] == "official"
    assert primary["source_type"] == "primary"
    assert "source_type" not in legacy_label


def test_malformed_provenance_metadata_is_omitted_not_stringified():
    source = normalize_source_item(item(
        "Malformed metadata",
        "https://official.test/malformed",
        "Official",
        author={"name": "Alice"},
        publishedAt={"date": "2026-07-31"},
        fetched_at=1780000000.25,
        reviewed_at=["today"],
        source_type=["official"],
    ))

    assert source["published_at"] == ""
    assert "author" not in source
    assert "intake_at" not in source
    assert "reviewed_at" not in source
    assert "source_type" not in source
    assert "{'name': 'Alice'}" not in str(source)


if __name__ == "__main__":
    test_same_publisher_does_not_inflate_source_count()
    test_tracking_variants_are_globally_deduped_before_clustering()
    test_same_publisher_representative_is_stable_when_input_reverses()
    test_cluster_indices_are_validated_and_omitted_items_survive()
    test_llm_source_count_is_ignored_and_rank_is_contiguous()
    test_topic_id_is_stable_when_cluster_input_order_changes()
    test_external_canonical_topic_id_cannot_override_local_identity()
    test_manual_identity_config_reuses_canonical_topic_across_new_source_urls()
    test_conflicting_identity_is_ignored_and_similar_unconfirmed_titles_stay_separate()
    test_unconfirmed_primary_does_not_inherit_secondary_source_identity()
    test_identity_config_accepts_only_valid_exact_url_assignments()
    test_duplicate_model_cluster_selection_is_ignored_and_reranked()
    test_candidate_defaults_and_topic_aliases_come_from_trusted_cluster()
    test_attention_split_is_disjoint_and_uses_supported_statuses()
    test_main_line_is_cleaned_truncated_and_defaults_empty()
    test_explicit_zero_limits_select_nothing()
    test_editor_topic_keeps_only_supported_affected_roles_and_status()
    test_new_sources_store_internal_source_type_codes_only()
    test_malformed_provenance_metadata_is_omitted_not_stringified()
    print("\n全部通过 ✅")
