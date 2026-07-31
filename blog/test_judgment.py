"""Executable tests for the public information-judgment presentation model."""

from copy import deepcopy

import judgment


def _source(source_id, publisher, status="readable", **extra):
    row = {
        "source_id": source_id,
        "title": f"{publisher} 原文",
        "url": f"https://{publisher.lower()}.example/{source_id}",
        "canonical_url": f"https://{publisher.lower()}.example/{source_id}",
        "publisher": publisher,
        "publisher_key": publisher.lower(),
        "published_at": "2026-07-31T08:00:00+08:00",
        "is_primary": False,
        "verification_status": status,
    }
    row.update(extra)
    return row


def _issue(issue_date="2026-07-31", topic_id="topic-one", sources=None):
    return {
        "issue_date": issue_date,
        "issue_number": 14,
        "revision": 2,
        "published_at": f"{issue_date}T08:35:00+08:00",
        "revised_at": f"{issue_date}T09:20:00+08:00",
        "topics": [{
            "topic_id": topic_id,
            "rank": 1,
            "category": "模型发布",
            "title": "模型能力边界发生变化",
            "what_happened": "官方发布了新的能力说明。",
            "discussion_focus": ["能力是否兑现", "成本是否下降"],
            "why_ranked": "它会改变近期模型选择。",
            "missing_angle": "真实生产负载仍缺样本",
            "sources": sources or [_source("one", "Official")],
        }],
        "attention": [],
    }


def test_old_issue_fields_map_to_judgment_language_without_mutation():
    issue = _issue()
    before = deepcopy(issue)
    view = judgment.prepare_issue(issue, [issue])
    topic = view["topics"][0]

    assert topic["topic_title"] == topic["title"]
    assert topic["update_date"] == "2026-07-31"
    assert topic["new_information"] == "官方发布了新的能力说明。"
    assert topic["importance_reason"] == "它会改变近期模型选择。"
    assert topic["uncertainties"] == "真实生产负载仍缺样本"
    assert topic["affected_roles"] == []
    assert issue == before


def test_missing_topic_status_is_not_inferred_from_historical_sources():
    one = _issue(sources=[_source("one", "Official")])
    topic = judgment.prepare_issue(one, [one])["topics"][0]
    assert topic["verification_label"] == "未核验"
    assert topic["verified_source_count"] == 1

    multi = _issue(sources=[
        _source("one", "Official"),
        _source("two", "Media"),
        _source("three", "Media"),
    ])
    topic = judgment.prepare_issue(multi, [multi])["topics"][0]
    assert topic["verification_label"] == "未核验"
    assert topic["verified_source_count"] == 2

    unchecked = _issue(sources=[_source("one", "Community", "unchecked")])
    assert judgment.prepare_issue(unchecked, [unchecked])["topics"][0]["verification_label"] == "未核验"


def test_internal_enum_codes_map_to_chinese_labels_without_mutating_snapshot():
    issue = _issue(sources=[_source(
        "one", "Official", is_primary=True, author="研究团队",
        source_type="official", intake_at="2026-07-31T08:10:00+08:00",
        reviewed_at="2026-07-31T08:20:00+08:00",
    )])
    issue["topics"][0]["verification_status"] = "disputed"
    issue["topics"][0]["affected_roles"] = [
        "ai_product", "unknown_role", "engineering", "ai_product"
    ]
    before = deepcopy(issue)
    topic = judgment.prepare_issue(issue, [issue])["topics"][0]

    assert topic["verification_label"] == "有争议"
    assert topic["affected_roles"] == ["AI 产品", "其他角色", "技术"]
    assert topic["sources"][0]["source_type_label"] == "官方信息"
    assert topic["sources"][0]["author"] == "研究团队"
    assert issue == before


def test_unknown_enum_codes_use_conservative_labels_and_never_crash():
    issue = _issue(sources=[_source(
        "two", "Unknown", source_type="future_source_type"
    )])
    issue["topics"][0]["verification_status"] = "future_status"
    issue["topics"][0]["affected_roles"] = ["future_role"]
    topic = judgment.prepare_issue(issue, [issue])["topics"][0]

    assert topic["verification_label"] == "未核验"
    assert topic["affected_roles"] == ["其他角色"]
    assert topic["sources"][0]["source_type_label"] == "来源类型未知"


def test_malformed_source_metadata_is_hidden_in_the_view_model():
    issue = _issue(sources=[_source(
        "one",
        "Official",
        author={"name": "Alice"},
        source_type={"code": "official"},
        intake_at=1780000000,
        reviewed_at=["today"],
    )])

    source = judgment.prepare_issue(issue, [issue])["topics"][0]["sources"][0]

    assert source["author"] == ""
    assert source["intake_at"] == ""
    assert source["reviewed_at"] == ""
    assert source["source_type_label"] == ""


def test_issue_metrics_use_deduplicated_real_snapshot_values():
    issue = _issue(sources=[_source("one", "Official")])
    second_topic = deepcopy(issue["topics"][0])
    second_topic["topic_id"] = "topic-two"
    second_topic["rank"] = 2
    second_topic["sources"][0]["source_id"] = "another-id-for-the-same-url"
    issue["topics"].append(second_topic)
    view = judgment.prepare_issue(issue, [issue])
    assert view["judgment_metrics"] == {
        "final_judgment_count": 2,
        "original_source_count": 1,
        "associated_topic_count": 2,
        "updated_at": "2026-07-31T09:20:00+08:00",
        "updated_time": "09:20",
    }


def test_topic_source_count_deduplicates_same_canonical_evidence_without_mutation():
    original = _source("one", "Official")
    duplicate = deepcopy(original)
    duplicate["source_id"] = "duplicate-row-for-same-url"
    issue = _issue(sources=[original, duplicate])
    before = deepcopy(issue)

    topic = judgment.prepare_issue(issue, [issue])["topics"][0]

    assert topic["source_count"] == 1
    assert len(topic["sources"]) == 1
    assert topic["verified_source_count"] == 1
    assert issue == before


def test_issue_metrics_omit_source_and_update_values_when_fields_are_missing():
    issue = _issue()
    issue["topics"][0]["sources"] = []
    issue.pop("published_at")
    issue.pop("revised_at")

    metrics = judgment.prepare_issue(issue, [issue])["judgment_metrics"]

    assert metrics == {
        "final_judgment_count": 1,
        "associated_topic_count": 1,
    }
    assert "original_source_count" not in metrics
    assert "updated_at" not in metrics


def test_timeline_links_only_exact_topic_id_and_is_newest_first():
    newest = _issue("2026-07-31", "topic-one")
    older = _issue("2026-07-29", "topic-one")
    unrelated = _issue("2026-07-30", "topic-two")
    unrelated["topics"][0]["title"] = newest["topics"][0]["title"]

    rows = judgment.build_topic_timeline([older, unrelated, newest], "topic-one")
    assert [row["issue_date"] for row in rows] == ["2026-07-31", "2026-07-29"]
    assert all(row["topic_id"] == "topic-one" for row in rows)
    assert judgment.build_topic_timeline([newest], "missing") == []


def test_confirmed_historical_overrides_merge_without_mutating_issues():
    newest = _issue("2026-07-31", "topic-new-report")
    older = _issue("2026-07-25", "topic-old-report")
    similar = _issue("2026-07-30", "topic-unconfirmed")
    similar["topics"][0]["title"] = newest["topics"][0]["title"]
    issues = [older, similar, newest]
    before = deepcopy(issues)
    overrides = {
        "2026-07-25:topic-old-report": "topic-confirmed-event",
        "2026-07-31:topic-new-report": "topic-confirmed-event",
    }

    rows = judgment.build_topic_timeline(
        issues, "topic-confirmed-event", overrides=overrides
    )

    assert [row["issue_date"] for row in rows] == ["2026-07-31", "2026-07-25"]
    assert all(row["topic_id"] == "topic-confirmed-event" for row in rows)
    assert "2026-07-30" not in {row["issue_date"] for row in rows}
    assert issues == before


def test_override_keys_use_date_and_stable_record_identifier_not_list_index():
    topic = _issue()["topics"][0]
    assert judgment.historical_topic_key("2026-07-31", topic) == \
        "2026-07-31:topic-one"
    assert judgment.historical_topic_key(
        "2026-07-31", {"record_id": "immutable-record"}
    ) == "2026-07-31:record:immutable-record"
    assert judgment.historical_topic_key("2026-07-31", {}) == ""


def test_same_date_override_collision_is_ignored_conservatively():
    issue = _issue("2026-07-31", "topic-one")
    second = deepcopy(issue["topics"][0])
    second["topic_id"] = "topic-two"
    second["rank"] = 2
    issue["topics"].append(second)
    before = deepcopy(issue)
    overrides = {
        "2026-07-31:topic-one": "topic-colliding-event",
        "2026-07-31:topic-two": "topic-colliding-event",
    }

    view = judgment.prepare_issue(issue, [issue], overrides=overrides)

    assert [topic["topic_id"] for topic in view["topics"]] == ["topic-one", "topic-two"]
    assert view["judgment_metrics"]["associated_topic_count"] == 2
    assert judgment.build_topic_timeline(
        [issue], "topic-colliding-event", overrides=overrides
    ) == []
    assert issue == before


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"OK: {len(tests)} judgment tests passed")
