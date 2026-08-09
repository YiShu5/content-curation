"""Adversarial tests for the cross-issue publication novelty gate.

Run: python3 blog/test_publication_novelty.py
"""

from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import judgment
from daily_issues import (
    DailyIssueStore,
    DailyIssueValidationError,
    _canonicalize_novelty_url,
)


def source(source_id, url, *, canonical_url=None, status="readable"):
    return {
        "source_id": source_id,
        "title": f"Evidence {source_id}",
        "url": url,
        "canonical_url": canonical_url or url,
        "publisher": "Official",
        "publisher_key": "official",
        "published_at": "2026-08-08T08:00:00+08:00",
        "is_primary": True,
        "verification_status": status,
    }


def topic(
    topic_id,
    evidence_url,
    *,
    canonical_url=None,
    source_id=None,
    title="同一个热门事件",
):
    return {
        "topic_id": topic_id,
        "rank": 1,
        "category": "AI 前沿",
        "title": title,
        "what_happened": "事件有了新进展。",
        "discussion_focus": ["事件影响"],
        "why_ranked": "它可能影响下一步判断。",
        "sources": [source(
            source_id or f"source-{topic_id}",
            evidence_url,
            canonical_url=canonical_url,
        )],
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
        assert "跨期重复" in str(exc) or "重复事件" in str(exc) or "同一事件" in str(exc)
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
            "https://official.example/release?utm_source=feed&gclid=abc",
            source_id="evidence-release",
        ))
        assert_rejected(lambda: publish(store, "2026-08-09", topic(
            "topic-same",
            "https://www.official.example/release?utm_campaign=launch&fbclid=xyz",
            source_id="evidence-release-copy",
        )))


def test_same_raw_url_cannot_be_hidden_by_forged_canonical_url_and_id():
    with TemporaryDirectory() as tmp:
        store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
        publish(store, "2026-08-08", topic(
            "topic-same",
            "https://official.example/release",
            source_id="evidence-real",
        ))
        assert_rejected(lambda: publish(store, "2026-08-09", topic(
            "topic-same",
            "https://official.example/release",
            canonical_url="https://forged.example/not-the-release",
            source_id="evidence-forged",
        )))


def test_invalid_raw_url_cannot_fall_back_to_forged_canonical_or_write():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        store = DailyIssueStore(root, "Asia/Shanghai")
        publish(store, "2026-08-08", topic(
            "topic-same",
            "https://official.example/releases/current",
            source_id="evidence-real",
        ))
        previous_path = root / "2026-08-08.json"
        previous_bytes = previous_path.read_bytes()
        candidate = topic(
            "topic-same",
            "https://official.example/releases/archive%2f..%2fcurrent",
            canonical_url="https://official.example/claimed-new",
            source_id="evidence-forged",
        )
        before = deepcopy(candidate)

        assert_rejected(lambda: publish(store, "2026-08-09", candidate))

        assert candidate == before
        assert previous_path.read_bytes() == previous_bytes
        assert store.get("2026-08-09") is None


def test_business_ref_query_values_remain_distinct_new_evidence():
    with TemporaryDirectory() as tmp:
        store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
        publish(store, "2026-08-08", topic(
            "topic-seedance",
            "https://seedance.example/release?ref=seedance-model",
            source_id="seedance-model",
        ))
        result = publish(store, "2026-08-09", topic(
            "topic-seedance",
            "https://seedance.example/release?ref=seedance-api",
            source_id="seedance-api",
        ))

        assert result["issue_date"] == "2026-08-09"


def test_rfc3986_dot_segments_cannot_hide_reused_lead_url():
    variants = (
        "https://official.example/releases/archive/../current",
        "https://official.example/releases/./current",
        "https://official.example/releases/archive/../../releases/current",
    )
    for index, candidate_url in enumerate(variants):
        with TemporaryDirectory() as tmp:
            store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
            publish(store, "2026-08-08", topic(
                "topic-same",
                "https://official.example/releases/current",
                source_id="evidence-current",
            ))
            assert_rejected(lambda: publish(store, "2026-08-09", topic(
                "topic-same",
                candidate_url,
                source_id=f"evidence-dot-{index}",
            )))


def test_encoded_dot_segments_cannot_hide_reused_lead_url():
    variants = (
        "https://official.example/releases/%2e/current",
        "https://official.example/releases/archive/%2e%2e/current",
        "https://official.example/releases/archive/%2E./current",
        "https://official.example/releases/archive/%252e%252e/current",
    )
    for index, candidate_url in enumerate(variants):
        with TemporaryDirectory() as tmp:
            store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
            publish(store, "2026-08-08", topic(
                "topic-same",
                "https://official.example/releases/current",
                source_id="evidence-current",
            ))
            assert_rejected(lambda: publish(store, "2026-08-09", topic(
                "topic-same",
                candidate_url,
                source_id=f"evidence-encoded-dot-{index}",
            )))


def test_hidden_path_separators_and_controls_are_not_new_evidence():
    variants = (
        "https://official.example/releases/archive%2f..%2fcurrent",
        "https://official.example/releases/archive%252f..%252fcurrent",
        "https://official.example/releases/archive%5c..%5ccurrent",
        "https://official.example/releases/archive%255c..%255ccurrent",
        "https://official.example/releases/archive%0acurrent",
        "https://official.example/releases/archive%250acurrent",
        "https://official.example/releases/archive\\..\\current",
        "https://official.example/releases/archive\x01current",
    )
    for index, candidate_url in enumerate(variants):
        with TemporaryDirectory() as tmp:
            store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
            publish(store, "2026-08-08", topic(
                "topic-same",
                "https://official.example/releases/current",
                source_id="evidence-current",
            ))
            assert_rejected(lambda: publish(store, "2026-08-09", topic(
                "topic-same",
                candidate_url,
                source_id=f"evidence-hidden-{index}",
            )))


def test_novelty_url_normalizer_rejects_every_hidden_separator_and_control():
    unsafe = (
        "https://official.example/a%2fb",
        "https://official.example/a%252fb",
        "https://official.example/a\\b",
        "https://official.example/a%5cb",
        "https://official.example/a%255cb",
        "https://official.example/a\tb",
        "https://official.example/a%09b",
        "https://official.example/a%2509b",
        "https://official.example/current\n",
    )
    assert all(_canonicalize_novelty_url(value) == "" for value in unsafe)
    assert _canonicalize_novelty_url("https://official.example/a/%3Fb").endswith(
        "/a/%3Fb"
    )


def test_encoded_literal_percent_is_valid_in_path_and_can_be_new_evidence():
    normalized = _canonicalize_novelty_url(
        "https://official.example/discount-100%25"
    )
    assert normalized == "https://official.example/discount-100%25"

    with TemporaryDirectory() as tmp:
        store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
        publish(store, "2026-08-08", topic(
            "topic-same",
            "https://official.example/discount-90%25",
            source_id="discount-90",
        ))
        result = publish(store, "2026-08-09", topic(
            "topic-same",
            "https://official.example/discount-100%25",
            source_id="discount-100",
        ))

        assert result["issue_date"] == "2026-08-09"


def test_ascii_unreserved_percent_encoding_is_the_same_evidence_identity():
    variants = (
        (
            "https://official.example/releases/current",
            "https://official.example/releases/%63urrent",
        ),
        (
            "https://official.example/releases/~current",
            "https://official.example/releases/%7ecurrent",
        ),
        (
            "https://official.example/releases/A-current",
            "https://official.example/releases/%41%2Dcurrent",
        ),
    )
    for index, (previous_url, candidate_url) in enumerate(variants):
        with TemporaryDirectory() as tmp:
            store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
            publish(store, "2026-08-08", topic(
                "topic-same", previous_url, source_id=f"previous-{index}",
            ))
            assert_rejected(lambda: publish(store, "2026-08-09", topic(
                "topic-same", candidate_url, source_id=f"candidate-{index}",
            )))


def test_reserved_escapes_only_normalize_hex_case_and_remain_reserved():
    upper = _canonicalize_novelty_url(
        "https://official.example/releases/%3Fmode"
    )
    lower = _canonicalize_novelty_url(
        "https://official.example/releases/%3fmode"
    )
    literal_query = _canonicalize_novelty_url(
        "https://official.example/releases/?mode"
    )

    assert upper == lower
    assert upper.endswith("/releases/%3Fmode")
    assert upper != literal_query


def test_malformed_percent_escapes_fail_closed():
    for path in ("%", "%2", "%GGcurrent", "%3Gcurrent"):
        assert _canonicalize_novelty_url(
            f"https://official.example/releases/{path}"
        ) == ""


def test_malformed_or_unsafe_queries_fail_closed_for_keys_and_values():
    unsafe_queries = (
        "ref=%",
        "ref=%2",
        "ref=%GG",
        "%=value",
        "%2=value",
        "%GG=value",
        "%0Akey=value",
        "key=%00",
        "key=%7F",
        "key=%FF",
        "%FFkey=value",
        "key=%C3%28",
    )
    for query in unsafe_queries:
        assert _canonicalize_novelty_url(
            f"https://official.example/releases/current?{query}"
        ) == ""


def test_nested_query_escapes_detect_controls_invalid_utf8_and_fake_escapes():
    unsafe_queries = (
        "key=%250A",
        "%250Akey=value",
        "key=%25FF",
        "%25FFkey=value",
        "key=%25GG",
        "%25GG=value",
        "key=%25250A",
    )
    deeply_nested_control = "%0A"
    for _ in range(12):
        deeply_nested_control = deeply_nested_control.replace("%", "%25")
    unsafe_queries += (f"key={deeply_nested_control}",)

    for query in unsafe_queries:
        assert _canonicalize_novelty_url(
            f"https://official.example/releases/current?{query}"
        ) == ""


def test_x_prefixed_nested_malformed_query_escapes_fail_closed():
    unsafe_queries = (
        "ref=x%25GG",
        "ref=x%252",
        "ref=x%3G",
        "ref=x%2525GG",
        "ref=x%25GGx",
        "ref=x%253Gx",
        "ref=x%2525GGx",
        "ref=x%25253Gx",
        "ref=%25off",
        "ref=%25AI",
        "ref=%25go",
        "x%25GG=value",
        "x%252=value",
        "x%25GGx=value",
    )

    for query in unsafe_queries:
        assert _canonicalize_novelty_url(
            f"https://official.example/releases/current?{query}"
        ) == ""


def test_query_literal_percent_remains_valid_after_one_decode():
    lone = _canonicalize_novelty_url(
        "https://official.example/releases/current?ref=%25"
    )
    percentage = _canonicalize_novelty_url(
        "https://official.example/releases/current?ref=100%25"
    )
    prose = _canonicalize_novelty_url(
        "https://official.example/releases/current?ref=%25%20off"
    )
    trailing_word = _canonicalize_novelty_url(
        "https://official.example/releases/current?ref=complete%25"
    )
    punctuation = _canonicalize_novelty_url(
        "https://official.example/releases/current?ref=%25-off"
    )

    assert lone.endswith("?ref=%25")
    assert percentage.endswith("?ref=100%25")
    assert prose.endswith("?ref=%25%20off")
    assert trailing_word.endswith("?ref=complete%25")
    assert punctuation.endswith("?ref=%25-off")


def test_raw_query_identity_preserves_reserved_spelling_and_pair_structure():
    pairs = (
        ("ref=/docs", "ref=%2Fdocs"),
        ("ref=?preview", "ref=%3Fpreview"),
        ("ref=hello+world", "ref=hello%20world"),
    )
    base = "https://official.example/releases/current?"

    for raw_query, encoded_query in pairs:
        raw = _canonicalize_novelty_url(base + raw_query)
        encoded = _canonicalize_novelty_url(base + encoded_query)
        assert raw
        assert encoded
        assert raw != encoded

    structured = _canonicalize_novelty_url(
        base + "ref=a&ref=b&empty=&flag&&"
    )
    assert structured.endswith("?ref=a&ref=b&empty=&flag&&")


def test_tracking_key_normalization_does_not_change_remaining_query_identity():
    raw = _canonicalize_novelty_url(
        "https://official.example/releases/current?"
        "utm_source=feed&ref=/docs&ref=/api"
    )
    encoded_key = _canonicalize_novelty_url(
        "https://official.example/releases/current?"
        "utm%5Fsource=other&ref=/docs&ref=/api"
    )

    assert raw == encoded_key
    assert raw.endswith("?ref=/docs&ref=/api")


def test_legal_query_semantics_and_reserved_escapes_are_preserved():
    normalized = _canonicalize_novelty_url(
        "https://official.example/releases/current?"
        "ref=model%3fpreview&source=docs%2fapi&from=home&utm_source=feed"
    )
    reserved_key = _canonicalize_novelty_url(
        "https://official.example/releases/current?"
        "ref%3fkind=value%2fpart"
    )

    assert normalized.endswith(
        "?ref=model%3Fpreview&source=docs%2Fapi&from=home"
    )
    assert reserved_key.endswith("?ref%3Fkind=value%2Fpart")


def test_unsafe_query_cannot_be_forged_as_new_evidence_or_write():
    unsafe_queries = (
        "ref=%",
        "ref=%2",
        "ref=%GG",
        "%=value",
        "%2=value",
        "%GG=value",
        "%0Akey=value",
        "key=%00",
        "key=%7F",
        "key=%FF",
        "%FFkey=value",
    )
    for index, query in enumerate(unsafe_queries):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = DailyIssueStore(root, "Asia/Shanghai")
            publish(store, "2026-08-08", topic(
                "topic-same",
                "https://official.example/releases/current",
                source_id="evidence-real",
            ))
            previous_path = root / "2026-08-08.json"
            previous_bytes = previous_path.read_bytes()
            candidate = topic(
                "topic-same",
                f"https://official.example/releases/current?{query}",
                canonical_url=f"https://official.example/claimed-new-{index}",
                source_id=f"evidence-forged-{index}",
            )
            before = deepcopy(candidate)

            assert_rejected(lambda: publish(store, "2026-08-09", candidate))

            assert candidate == before
            assert previous_path.read_bytes() == previous_bytes
            assert store.get("2026-08-09") is None


def test_nested_unsafe_query_cannot_publish_or_write():
    unsafe_queries = (
        "key=%250A",
        "key=%25FF",
        "key=%25GG",
        "%250Akey=value",
    )
    for index, query in enumerate(unsafe_queries):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = DailyIssueStore(root, "Asia/Shanghai")
            publish(store, "2026-08-08", topic(
                "topic-same",
                "https://official.example/releases/current",
                source_id="evidence-real",
            ))
            previous_path = root / "2026-08-08.json"
            previous_bytes = previous_path.read_bytes()
            candidate = topic(
                "topic-same",
                f"https://official.example/releases/current?{query}",
                canonical_url=f"https://official.example/claimed-nested-{index}",
                source_id=f"evidence-nested-{index}",
            )
            before = deepcopy(candidate)

            assert_rejected(lambda: publish(store, "2026-08-09", candidate))

            assert candidate == before
            assert previous_path.read_bytes() == previous_bytes
            assert store.get("2026-08-09") is None


def test_x_prefixed_nested_malformed_query_cannot_publish_or_write():
    unsafe_queries = (
        "ref=x%25GG",
        "ref=x%252",
        "ref=x%2525GG",
        "ref=x%25GGx",
        "ref=x%253Gx",
        "ref=x%2525GGx",
        "ref=x%25253Gx",
        "ref=%25off",
        "ref=%25AI",
        "ref=%25go",
        "x%25GG=value",
        "x%25GGx=value",
    )
    for index, query in enumerate(unsafe_queries):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = DailyIssueStore(root, "Asia/Shanghai")
            publish(store, "2026-08-08", topic(
                "topic-same",
                "https://official.example/releases/current",
                source_id="evidence-real",
            ))
            previous_path = root / "2026-08-08.json"
            previous_bytes = previous_path.read_bytes()
            candidate = topic(
                "topic-same",
                f"https://official.example/releases/current?{query}",
                canonical_url=f"https://official.example/claimed-x-{index}",
                source_id=f"evidence-x-{index}",
            )
            before = deepcopy(candidate)

            assert_rejected(lambda: publish(store, "2026-08-09", candidate))

            assert candidate == before
            assert previous_path.read_bytes() == previous_bytes
            assert store.get("2026-08-09") is None


def test_raw_and_encoded_reserved_query_values_are_distinct_new_evidence():
    variants = (
        ("ref=/docs", "ref=%2Fdocs"),
        ("ref=?preview", "ref=%3Fpreview"),
        ("ref=hello+world", "ref=hello%20world"),
    )
    for index, (previous_query, candidate_query) in enumerate(variants):
        with TemporaryDirectory() as tmp:
            store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
            publish(store, "2026-08-08", topic(
                "topic-same",
                f"https://official.example/releases/current?{previous_query}",
                source_id=f"raw-evidence-{index}",
            ))
            result = publish(store, "2026-08-09", topic(
                "topic-same",
                f"https://official.example/releases/current?{candidate_query}",
                source_id=f"encoded-evidence-{index}",
            ))

            assert result["issue_date"] == "2026-08-09"


def test_literal_percentage_query_can_publish_as_distinct_new_evidence():
    with TemporaryDirectory() as tmp:
        store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
        publish(store, "2026-08-08", topic(
            "topic-same",
            "https://official.example/releases/current?ref=90%25",
            source_id="discount-90",
        ))
        result = publish(store, "2026-08-09", topic(
            "topic-same",
            "https://official.example/releases/current?ref=100%25",
            source_id="discount-100",
        ))

        assert result["issue_date"] == "2026-08-09"


def test_normal_distinct_paths_remain_new_evidence():
    with TemporaryDirectory() as tmp:
        store = DailyIssueStore(Path(tmp), "Asia/Shanghai")
        publish(store, "2026-08-08", topic(
            "topic-same",
            "https://official.example/releases/model",
            source_id="evidence-model",
        ))
        result = publish(store, "2026-08-09", topic(
            "topic-same",
            "https://official.example/releases/api",
            source_id="evidence-api",
        ))

        assert result["issue_date"] == "2026-08-09"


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


def test_revision_cannot_restore_previous_issue_lead_or_write_partial_files():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        store = DailyIssueStore(root, "Asia/Shanghai")
        old_lead = topic(
            "topic-same", "https://official.example/old",
            source_id="evidence-old",
        )
        publish(store, "2026-08-08", old_lead)
        publish(store, "2026-08-09", topic(
            "topic-same", "https://official.example/new",
            source_id="evidence-new",
        ))
        current_path = root / "2026-08-09.json"
        current_bytes = current_path.read_bytes()
        revision_candidate = deepcopy(old_lead)
        before = deepcopy(revision_candidate)

        assert_rejected(lambda: store.revise(
            "2026-08-09",
            [revision_candidate],
            [],
            expected_revision=1,
            now=datetime.fromisoformat("2026-08-09T09:00:00+08:00"),
        ))

        assert revision_candidate == before
        assert current_path.read_bytes() == current_bytes
        assert list((root / "revisions").glob("*.json")) == []


def test_preview_surfaces_revision_novelty_failure_without_writing():
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        store = DailyIssueStore(root, "Asia/Shanghai")
        old_lead = topic(
            "topic-same", "https://official.example/old",
            source_id="evidence-old",
        )
        publish(store, "2026-08-08", old_lead)
        publish(store, "2026-08-09", topic(
            "topic-same", "https://official.example/new",
            source_id="evidence-new",
        ))
        current_path = root / "2026-08-09.json"
        current_bytes = current_path.read_bytes()

        assert_rejected(lambda: store.preview(
            "2026-08-09",
            [deepcopy(old_lead)],
            [],
            now=datetime.fromisoformat("2026-08-09T09:00:00+08:00"),
        ))

        assert current_path.read_bytes() == current_bytes
        assert not (root / "revisions").exists()


if __name__ == "__main__":
    tests = [
        value for name, value in sorted(globals().items())
        if name.startswith("test_")
    ]
    for test in tests:
        test()
    print(f"OK: {len(tests)} publication novelty tests passed")
