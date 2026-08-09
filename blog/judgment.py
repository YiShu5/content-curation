"""Read-only presentation helpers for verified topic timelines."""

from copy import deepcopy
import json
from pathlib import Path
import re


_TOPIC_ID_PATTERN = re.compile(r"^topic-[A-Za-z0-9._:-]{1,90}$")
_OVERRIDE_KEY_PATTERN = re.compile(
    r"^\d{4}-\d{2}-\d{2}:(?:record:)?[A-Za-z0-9._:-]{1,128}$"
)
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


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def historical_topic_key(issue_date, topic):
    """Build a stable manual-override key without relying on list position."""
    issue_date = _text(issue_date)
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", issue_date):
        return ""
    row = topic if isinstance(topic, dict) else {}
    topic_id = _text(row.get("topic_id"))
    if topic_id:
        return f"{issue_date}:{topic_id}"
    record_id = _text(row.get("record_id"))
    return f"{issue_date}:record:{record_id}" if record_id else ""


def load_topic_overrides(path):
    """Load only explicitly configured, structurally safe associations."""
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
    raw_topic_id = _text(row.get("topic_id"))
    key = historical_topic_key(issue_date, row)
    mapped = (overrides or {}).get(key) if key else ""
    return mapped if _TOPIC_ID_PATTERN.fullmatch(str(mapped or "")) else raw_topic_id


def without_same_date_override_collisions(issues, overrides=None):
    """Ignore manual mappings that collapse two cards in one issue."""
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
        grouped = {}
        for topic in issue.get("topics") or []:
            if not isinstance(topic, dict):
                continue
            raw_topic_id = _text(topic.get("topic_id"))
            key = historical_topic_key(issue.get("issue_date"), topic)
            if not key:
                continue
            mapped = safe.get(key, "")
            grouped.setdefault(mapped or raw_topic_id or key, []).append(
                (key, bool(mapped))
            )
        for rows in grouped.values():
            if len(rows) > 1:
                conflicts.update(key for key, is_mapped in rows if is_mapped)
    return {key: value for key, value in safe.items() if key not in conflicts}


def _deduplicated_sources(sources):
    """Keep one display row per stable identity, preferring verified evidence."""
    result = []
    positions = {}
    status_rank = {"readable": 2, "unchecked": 1, "unavailable": 0}
    for source in sources or []:
        row = deepcopy(source) if isinstance(source, dict) else {}
        identity = _text(row.get("canonical_url")) or _text(row.get("source_id"))
        if not identity or identity not in positions:
            if identity:
                positions[identity] = len(result)
            result.append(row)
            continue
        position = positions[identity]
        if status_rank.get(_text(row.get("verification_status")), -1) > status_rank.get(
            _text(result[position].get("verification_status")), -1
        ):
            result[position] = row
    return result


def _topic_view(topic, issue_date, overrides=None):
    row = deepcopy(topic) if isinstance(topic, dict) else {}
    sources = _deduplicated_sources(row.get("sources"))
    readable_publishers = {
        _text(source.get("publisher_key"))
        for source in sources
        if source.get("verification_status") == "readable"
        and _text(source.get("publisher_key"))
    }
    raw_topic_id = _text(row.get("topic_id"))
    row.update({
        "historical_topic_id": raw_topic_id,
        "topic_id": canonical_topic_id(issue_date, row, overrides),
        "timeline_count": 0,
        "sources": sources,
        "verified_source_count": len(readable_publishers),
        "verification_label": _TOPIC_VERIFICATION_LABELS.get(
            _text(row.get("verification_status")), "未核验"
        ),
    })
    return row


def build_topic_timeline(issues, topic_id, overrides=None):
    """Return newest-first updates for an exact or manually mapped topic ID."""
    issues = list(issues or [])
    overrides = without_same_date_override_collisions(issues, overrides)
    wanted = _text(topic_id)
    if not wanted:
        return []
    result = []
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        issue_date = _text(issue.get("issue_date"))
        for topic in issue.get("topics") or []:
            if not isinstance(topic, dict):
                continue
            if canonical_topic_id(issue_date, topic, overrides) != wanted:
                continue
            view = _topic_view(topic, issue_date, overrides)
            result.append({
                "topic_id": wanted,
                "issue_date": issue_date,
                "issue_number": issue.get("issue_number"),
                "revision": issue.get("revision"),
                "title": str(view.get("title") or ""),
                "new_information": str(view.get("what_happened") or ""),
                "importance_reason": str(view.get("why_ranked") or ""),
                "uncertainties": str(view.get("missing_angle") or ""),
                "verification_label": view["verification_label"],
                "verified_source_count": view["verified_source_count"],
                "sources": view["sources"],
            })
    return sorted(result, key=lambda row: row["issue_date"], reverse=True)


def prepare_issue(issue, issues=None, overrides=None):
    """Add canonical topic IDs and timeline counts without mutating snapshots."""
    if not isinstance(issue, dict):
        return None
    row = deepcopy(issue)
    history = list(issues or [issue])
    overrides = without_same_date_override_collisions(history, overrides)
    issue_date = _text(row.get("issue_date"))
    row["topics"] = [
        _topic_view(topic, issue_date, overrides) for topic in row.get("topics") or []
    ]
    for topic in row["topics"]:
        topic["timeline_count"] = len(build_topic_timeline(
            history, topic.get("topic_id"), overrides=overrides
        ))
    return row
