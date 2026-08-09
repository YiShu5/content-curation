"""Adversarial tests for the cross-issue publication novelty gate.

Run: python3 blog/test_publication_novelty.py
"""

from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import judgment
from daily_issues import DailyIssueStore, DailyIssueValidationError


def source(source_id, url, *, status="readable"):
    return {
        "source_id": source_id,
        "title": f"Evidence {source_id}",
        "url": url,
        "canonical_url": url,
        "publisher": "Official",
        "publisher_key": "official",
        "published_at": "2026-08-08T08:00:00+08:00",
        "is_primary": True,
        "verification_status": status,
    }


def topic(topic_id, evidence_url, *, source_id=None, title="同一个热门事件"):
    return {
        "topic_id": topic_id,
        "rank": 1,
        "category": "AI 前沿",
        "title": title,
        "what_happened": "事件有了新进展。",
        "discussion_focus": ["事件影响"],
        "why_ranked": "它可能影响下一步判断。",
        "sources": [source(source_id or f"source-{topic_id}", evidence_url)],
    }


def publish(store, issue_date, row):
    return store.publish(
        issue_date,
        [row],
        [],
        now=datetime.fromisoformat(f"{issue_date}T08:35:00+08:00"),
    )


def assert_rejected(operation):
    try:
        operation()
    except DailyIssueValidationError as exc:
        assert "跨期重复" in str(exc) or "重复事件" in str(exc)
    else:
        raise AssertionError("expected repeated canonical event to be rejected")


def test_same_canonical_topic_and_same_lead_url_is_rejected_without_mutation():
    with TemporaryDirectory() as tmp:
        store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
        first = topic("topic-same", "https://official.example/release")
        candidate = topic("topic-same", "https://official.example/release")
        before = deepcopy(candidate)
        publish(store, "2026-08-08", first)
        previous_path = Path(tmp) / "2026-08-08.json"
        previous_bytes = previous_path.read_bytes()

        assert_rejected(lambda: publish(store, "2026-08-09", candidate))

        assert candidate == before
        assert previous_path.read_bytes() == previous_bytes
        assert store.get("2026-08-09") is None


def test_tracking_query_variants_are_the_same_lead_evidence():
    with TemporaryDirectory() as tmp:
        store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
        publish(store, "2026-08-08", topic(
            "topic-same",
            "https://official.example/release?utm_source=feed&ref=home",
            source_id="evidence-release",
        ))
        assert_rejected(lambda: publish(store, "2026-08-09", topic(
            "topic-same",
            "https://www.official.example/release?utm_campaign=launch",
            source_id="evidence-release-copy",
        )))


def test_stable_evidence_id_reuse_is_rejected_even_if_url_changes():
    with TemporaryDirectory() as tmp:
        store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
        publish(store, "2026-08-08", topic(
            "topic-same", "https://official.example/old", source_id="stable-release",
        ))
        assert_rejected(lambda: publish(store, "2026-08-09", topic(
            "topic-same", "https://official.example/new", source_id="stable-release",
        )))


def test_same_canonical_topic_with_new_readable_lead_evidence_is_allowed():
    with TemporaryDirectory() as tmp:
        store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
        publish(store, "2026-08-08", topic(
            "topic-seedance", "https://seedance.example/model-release",
            source_id="model-release",
        ))
        result = publish(store, "2026-08-09", topic(
            "topic-seedance", "https://seedance.example/api-launch",
            source_id="api-launch",
        ))

        assert result["issue_date"] == "2026-08-09"


def test_different_canonical_topics_do_not_trigger_or_fuzzy_merge():
    with TemporaryDirectory() as tmp:
        store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
        same_title = "非常相似的标题"
        publish(store, "2026-08-08", topic(
            "topic-one", "https://same.example/evidence", title=same_title,
        ))
        result = publish(store, "2026-08-09", topic(
            "topic-two", "https://same.example/evidence", title=same_title,
        ))

        assert result["topics"][0]["topic_id"] == "topic-two"


def test_only_the_immediately_previous_issue_is_compared():
    with TemporaryDirectory() as tmp:
        store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
        publish(store, "2026-08-07", topic(
            "topic-returning", "https://example.com/original",
        ))
        publish(store, "2026-08-08", topic(
            "topic-intervening", "https://example.com/intervening",
        ))
        result = publish(store, "2026-08-09", topic(
            "topic-returning", "https://example.com/original",
        ))

        assert result["issue_date"] == "2026-08-09"


def test_confirmed_august_topic_ids_share_canonical_identity_and_block_reuse():
    override_path = Path(__file__).parent.parent / "config" / "topic-overrides.json"
    overrides = judgment.load_topic_overrides(override_path)
    with TemporaryDirectory() as tmp:
        store = DailyIssueStore(
            Path(tmp), "Asia/Shanghai", topic_overrides=overrides,
        )
        first = topic(
            "topic-dc208a113271",
            "https://simonwillison.net/2026/Aug/7/openai-timeline",
            source_id="hf-incident",
        )
        second = topic(
            "topic-0e629a938b0d",
            "https://simonwillison.net/2026/Aug/7/openai-timeline?utm_source=daily",
            source_id="hf-incident-copy",
        )
        before = deepcopy([first, second])
        publish(store, "2026-08-08", first)

        assert_rejected(lambda: publish(store, "2026-08-09", second))

        assert [first, second] == before


if __name__ == "__main__":
    tests = [
        value for name, value in sorted(globals().items())
        if name.startswith("test_")
    ]
    for test in tests:
        test()
    print(f"OK: {len(tests)} publication novelty tests passed")
