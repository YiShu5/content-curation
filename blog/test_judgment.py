"""Regression tests for conservative topic timelines."""

from copy import deepcopy
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).parent))

import judgment


def _topic(topic_id, title):
    return {
        "topic_id": topic_id,
        "rank": 1,
        "title": title,
        "what_happened": f"{title}的事件摘要。",
        "why_ranked": f"{title}会影响下一步判断。",
        "missing_angle": "仍缺真实样本。",
        "sources": [{
            "source_id": f"source-{topic_id}",
            "canonical_url": f"https://example.com/{topic_id}",
            "publisher_key": "example",
            "verification_status": "readable",
        }],
    }


def _issue(issue_date, topic_id, title):
    return {
        "issue_date": issue_date,
        "issue_number": int(issue_date[-2:]),
        "revision": 1,
        "topics": [_topic(topic_id, title)],
    }


def test_known_timeline_is_newest_first_and_unknown_is_empty():
    older = _issue("2026-07-09", "topic-one", "第一次变化")
    unrelated = _issue("2026-07-10", "topic-other", "第二次变化")
    newest = _issue("2026-07-11", "topic-one", "第二次变化")

    rows = judgment.build_topic_timeline([older, unrelated, newest], "topic-one")

    assert [row["issue_date"] for row in rows] == ["2026-07-11", "2026-07-09"]
    assert all(row["topic_id"] == "topic-one" for row in rows)
    assert judgment.build_topic_timeline([newest], "topic-missing") == []


def test_only_explicit_manual_overrides_join_historical_topics_without_mutation():
    older = _issue("2026-07-25", "topic-old", "同一事件的早期报道")
    similar = _issue("2026-07-30", "topic-similar", "同一事件的新进展")
    newest = _issue("2026-07-31", "topic-new", "同一事件的新进展")
    issues = [older, similar, newest]
    before = deepcopy(issues)
    overrides = {
        "2026-07-25:topic-old": "topic-confirmed-event",
        "2026-07-31:topic-new": "topic-confirmed-event",
    }

    rows = judgment.build_topic_timeline(
        issues, "topic-confirmed-event", overrides=overrides
    )

    assert [row["issue_date"] for row in rows] == ["2026-07-31", "2026-07-25"]
    assert "2026-07-30" not in {row["issue_date"] for row in rows}
    assert issues == before


def test_same_date_override_collision_is_rejected_conservatively():
    issue = _issue("2026-07-31", "topic-one", "变化一")
    issue["topics"].append(_topic("topic-two", "变化二"))
    overrides = {
        "2026-07-31:topic-one": "topic-colliding-event",
        "2026-07-31:topic-two": "topic-colliding-event",
    }

    assert judgment.build_topic_timeline(
        [issue], "topic-colliding-event", overrides=overrides
    ) == []


def test_same_date_record_key_override_collision_is_rejected_without_mutation():
    first = _topic("", "记录一")
    first.pop("topic_id")
    first["record_id"] = "record-one"
    second = _topic("", "记录二")
    second.pop("topic_id")
    second["record_id"] = "record-two"
    issue = {
        "issue_date": "2026-07-31",
        "issue_number": 31,
        "revision": 1,
        "topics": [first, second],
    }
    before = deepcopy(issue)
    overrides = {
        "2026-07-31:record:record-one": "topic-colliding-event",
        "2026-07-31:record:record-two": "topic-colliding-event",
    }

    assert judgment.historical_topic_key("2026-07-31", first) == (
        "2026-07-31:record:record-one"
    )
    assert judgment.build_topic_timeline(
        [issue], "topic-colliding-event", overrides=overrides
    ) == []
    assert issue == before


def test_malformed_override_root_is_ignored():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "overrides.json"
        path.write_text(json.dumps(["not", "an", "object"]), encoding="utf-8")
        assert judgment.load_topic_overrides(path) == {}


def test_confirmed_august_incident_ids_map_only_by_exact_stable_keys():
    path = Path(__file__).parent.parent / "config" / "topic-overrides.json"
    overrides = judgment.load_topic_overrides(path)
    before = deepcopy(overrides)

    assert overrides["2026-08-08:topic-dc208a113271"] == (
        "topic-openai-agent-hugging-face-intrusion"
    )
    assert overrides["2026-08-09:topic-0e629a938b0d"] == (
        "topic-openai-agent-hugging-face-intrusion"
    )
    assert judgment.canonical_topic_id(
        "2026-08-08", _topic("topic-dc208a113271", "已确认事件"), overrides
    ) == "topic-openai-agent-hugging-face-intrusion"
    assert judgment.canonical_topic_id(
        "2026-08-09", _topic("topic-0e629a938b0d", "已确认进展"), overrides
    ) == "topic-openai-agent-hugging-face-intrusion"
    assert judgment.canonical_topic_id(
        "2026-08-09", _topic("topic-dc208a113271", "相似但未确认"), overrides
    ) == "topic-dc208a113271"
    assert overrides == before


def test_timeline_deduplicates_same_canonical_evidence_without_mutation():
    issue = _issue("2026-07-31", "topic-one", "变化")
    duplicate = deepcopy(issue["topics"][0]["sources"][0])
    duplicate["source_id"] = "duplicate-row"
    duplicate["verification_status"] = "unchecked"
    issue["topics"][0]["sources"].append(duplicate)
    before = deepcopy(issue)

    rows = judgment.build_topic_timeline([issue], "topic-one")

    assert len(rows[0]["sources"]) == 1
    assert rows[0]["verified_source_count"] == 1
    assert issue == before


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
    print(f"OK: {len(tests)} judgment tests passed")
