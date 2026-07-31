"""Read-only presentation helpers for the public information-judgment product.

The published JSON snapshots stay the source of truth.  This module adds a
compatible view vocabulary without mutating or migrating historical files.
"""

from copy import deepcopy
import json
from pathlib import Path
import re

_SOURCE_VERIFICATION_LABELS = {
    "readable": "已核验",
    "unchecked": "未核验",
    "unavailable": "来源暂不可访问",
}

_AFFECTED_ROLE_LABELS = {
    "ai_product": "AI 产品",
    "founder": "创业",
    "engineering": "技术",
    "content": "内容",
    "policy": "政策",
    "security": "安全",
    # Published snapshots from the short-lived label protocol remain readable.
    "AI 产品": "AI 产品",
    "创业": "创业",
    "技术": "技术",
    "内容": "内容",
    "政策": "政策",
    "安全": "安全",
}
_TOPIC_VERIFICATION_LABELS = {
    "verified": "已核验",
    "multi_source": "多方报道",
    "disputed": "有争议",
    "watching": "待观察",
    "unverified": "未核验",
    "已核验": "已核验",
    "多方报道": "多方报道",
    "有争议": "有争议",
    "待观察": "待观察",
    "未核验": "未核验",
}
_SOURCE_TYPE_LABELS = {
    "primary": "一手来源",
    "official": "官方信息",
    "authoritative_media": "权威媒体",
    "industry_media": "行业媒体",
    "community": "社区讨论",
    "一手来源": "一手来源",
    "官方信息": "官方信息",
    "权威媒体": "权威媒体",
    "行业媒体": "行业媒体",
    "社区讨论": "社区讨论",
}

_TOPIC_ID_PATTERN = re.compile(r"^topic-[A-Za-z0-9._:-]{1,90}$")
_OVERRIDE_KEY_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}:(?:record:)?[A-Za-z0-9._:-]{1,128}$"
)


def _text_value(value):
    return value.strip() if isinstance(value, str) else ""


def historical_topic_key(issue_date, topic):
    """Build a stable display-layer key without relying on list position."""
    issue_date = str(issue_date or "").strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", issue_date):
        return ""
    row = topic if isinstance(topic, dict) else {}
    topic_id = str(row.get("topic_id") or "").strip()
    if topic_id:
        return f"{issue_date}:{topic_id}"
    record_id = str(row.get("record_id") or "").strip()
    if record_id:
        return f"{issue_date}:record:{record_id}"
    return ""


def load_topic_overrides(path):
    """Load only explicitly configured, structurally safe topic associations."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, TypeError, ValueError):
        return {}
    if not isinstance(payload, dict) or payload.get("version") != 1:
        return {}
    raw = payload.get("overrides")
    if not isinstance(raw, dict):
        return {}
    return {
        key: value
        for key, value in raw.items()
        if isinstance(key, str)
        and isinstance(value, str)
        and _OVERRIDE_KEY_PATTERN.fullmatch(key)
        and _TOPIC_ID_PATTERN.fullmatch(value)
    }


def canonical_topic_id(issue_date, topic, overrides=None):
    row = topic if isinstance(topic, dict) else {}
    raw_topic_id = str(row.get("topic_id") or "").strip()
    key = historical_topic_key(issue_date, row)
    mapped = (overrides or {}).get(key) if key else ""
    return mapped if _TOPIC_ID_PATTERN.fullmatch(str(mapped or "")) else raw_topic_id


def without_same_date_override_collisions(issues, overrides=None):
    """Drop only mappings that would collapse two cards in one issue."""
    safe = {
        key: value
        for key, value in (overrides or {}).items()
        if isinstance(key, str)
        and isinstance(value, str)
        and _OVERRIDE_KEY_PATTERN.fullmatch(key)
        and _TOPIC_ID_PATTERN.fullmatch(value)
    }
    conflicts = set()
    for issue in issues or []:
        if not isinstance(issue, dict):
            continue
        issue_date = issue.get("issue_date")
        grouped = {}
        for topic in issue.get("topics") or []:
            if not isinstance(topic, dict):
                continue
            raw_topic_id = _text_value(topic.get("topic_id"))
            if not raw_topic_id:
                continue
            key = historical_topic_key(issue_date, topic)
            mapped = safe.get(key, "")
            grouped.setdefault(mapped or raw_topic_id, []).append((key, bool(mapped)))
        for rows in grouped.values():
            if len(rows) > 1:
                conflicts.update(key for key, is_mapped in rows if is_mapped)
    return {key: value for key, value in safe.items() if key not in conflicts}


def _role_labels(values):
    if not isinstance(values, list):
        return []
    seen = set()
    result = []
    for value in values:
        value = str(value or "").strip()
        if not value:
            continue
        label = _AFFECTED_ROLE_LABELS.get(value, "其他角色")
        if label not in seen:
            result.append(label)
            seen.add(label)
    return result


def _source_view(source):
    row = deepcopy(source) if isinstance(source, dict) else {}
    explicit_type = _text_value(row.get("source_type"))
    if explicit_type:
        source_type = _SOURCE_TYPE_LABELS.get(explicit_type, "来源类型未知")
    elif row.get("is_primary") is True:
        source_type = "一手来源"
    else:
        source_type = ""
    row["source_type_label"] = source_type
    row["verification_label"] = _SOURCE_VERIFICATION_LABELS.get(
        _text_value(row.get("verification_status")), "未核验"
    )
    for field in ("author", "intake_at", "reviewed_at"):
        row[field] = _text_value(row.get(field))
    return row


def _deduplicated_source_views(sources):
    result = []
    positions = {}

    def preference(source):
        status_rank = {"readable": 2, "unchecked": 1, "unavailable": 0}
        return (
            status_rank.get(str(source.get("verification_status") or ""), -1),
            1 if source.get("is_primary") is True else 0,
        )

    for source in sources or []:
        view = _source_view(source)
        identity = str(view.get("canonical_url") or view.get("source_id") or "").strip()
        if not identity or identity not in positions:
            if identity:
                positions[identity] = len(result)
            result.append(view)
            continue
        position = positions[identity]
        if preference(view) > preference(result[position]):
            result[position] = view
    return result


def _topic_verification(topic, sources):
    explicit = str(topic.get("verification_status") or "").strip()
    return _TOPIC_VERIFICATION_LABELS.get(explicit, "未核验")


def _topic_view(topic, issue_date, overrides=None):
    row = deepcopy(topic) if isinstance(topic, dict) else {}
    raw_topic_id = str(row.get("topic_id") or "").strip()
    resolved_topic_id = canonical_topic_id(issue_date, row, overrides)
    sources = _deduplicated_source_views(row.get("sources"))
    readable_publishers = {
        str(source.get("publisher_key") or "").strip()
        for source in sources
        if source.get("verification_status") == "readable"
        and str(source.get("publisher_key") or "").strip()
    }
    row.update({
        "topic_title": str(row.get("title") or ""),
        "update_date": str(issue_date or ""),
        "new_information": str(row.get("what_happened") or ""),
        "importance_reason": str(row.get("why_ranked") or ""),
        "affected_roles": _role_labels(row.get("affected_roles")),
        "uncertainties": str(row.get("missing_angle") or ""),
        "sources": sources,
        "source_count": len(sources),
        "verified_source_count": len(readable_publishers),
        "verification_label": _topic_verification(row, sources),
        "historical_topic_id": raw_topic_id,
        "topic_id": resolved_topic_id,
    })
    return row


def build_topic_timeline(issues, topic_id, *, overrides=None):
    """Return updates for the same persisted or explicitly overridden topic id.

    Titles are editorial text and are not a safe event identifier, so similar
    titles are never auto-merged.
    """
    issues = list(issues or [])
    overrides = without_same_date_override_collisions(issues, overrides)
    wanted = str(topic_id or "").strip()
    if not wanted:
        return []
    result = []
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        for topic in issue.get("topics") or []:
            if (
                not isinstance(topic, dict)
                or canonical_topic_id(issue.get("issue_date"), topic, overrides) != wanted
            ):
                continue
            view = _topic_view(topic, issue.get("issue_date"), overrides)
            result.append({
                "topic_id": wanted,
                "issue_date": str(issue.get("issue_date") or ""),
                "issue_number": issue.get("issue_number"),
                "revision": issue.get("revision"),
                "title": view["topic_title"],
                "new_information": view["new_information"],
                "importance_reason": view["importance_reason"],
                "uncertainties": view["uncertainties"],
                "verification_label": view["verification_label"],
                "verified_source_count": view["verified_source_count"],
                "sources": view["sources"],
            })
    return sorted(result, key=lambda row: row["issue_date"], reverse=True)


def prepare_issue(issue, issues=None, *, overrides=None):
    if not isinstance(issue, dict):
        return None
    row = deepcopy(issue)
    issue_date = str(row.get("issue_date") or "")
    history = list(issues or [issue])
    overrides = without_same_date_override_collisions(history, overrides)
    row["topics"] = [
        _topic_view(topic, issue_date, overrides) for topic in row.get("topics") or []
    ]
    for topic in row["topics"]:
        topic["timeline_count"] = len(build_topic_timeline(
            history, topic.get("topic_id"), overrides=overrides
        ))

    original_source_ids = {
        str(source.get("canonical_url") or source.get("source_id") or "").strip()
        for topic in row["topics"]
        for source in topic.get("sources") or []
        if str(source.get("canonical_url") or source.get("source_id") or "").strip()
    }
    topic_ids = {
        str(topic.get("topic_id") or "").strip()
        for topic in row["topics"]
        if str(topic.get("topic_id") or "").strip()
    }
    updated_at = str(row.get("revised_at") or row.get("published_at") or "").strip()
    metrics = {"final_judgment_count": len(row["topics"])}
    if original_source_ids:
        metrics["original_source_count"] = len(original_source_ids)
    if topic_ids:
        metrics["associated_topic_count"] = len(topic_ids)
    if updated_at:
        metrics["updated_at"] = updated_at
        if len(updated_at) >= 16:
            metrics["updated_time"] = updated_at[11:16]
    row["judgment_metrics"] = metrics
    return row
