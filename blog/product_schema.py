"""Shared product schema for topics and public score verdicts."""

import json
from pathlib import Path


ROOT = Path(__file__).parent.parent
SCHEMA_PATH = ROOT / "config" / "product_schema.json"


def _load_schema():
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


_SCHEMA = _load_schema()
TOPICS = list(_SCHEMA["topics"])
UNKNOWN_TOPIC = str(_SCHEMA.get("unknown_topic") or "其他")
SCORE_DIMENSIONS = list(_SCHEMA["score_dimensions"])
SCORE_VERDICTS = tuple(
    str(row.get("label") or "").strip()
    for row in _SCHEMA.get("verdict_thresholds", [])
    if isinstance(row, dict) and str(row.get("label") or "").strip()
)
AI_RATING_DISCLAIMER = "AI 初评仅用于阅读优先级，不代表事实核验或人工审定。"


def normalize_topic(value):
    topic = str(value or "").strip()
    return topic if topic in TOPICS else UNKNOWN_TOPIC


def normalize_score_verdict(value):
    """Return only verdict labels declared by the shared product schema."""
    verdict = str(value or "").strip()
    return verdict if verdict in SCORE_VERDICTS else ""
