"""Shared product schema tests.

Run: blog/.venv/bin/python blog/test_product_schema.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import product_schema as schema


def test_topics_include_ai_frontier_and_unknown_falls_back():
    assert schema.TOPICS == [
        "AI 前沿", "AI 编程", "AI 产品", "AI 创业",
        "AI 商业", "投资", "个人效率", "其他",
    ]
    assert schema.normalize_topic("AI 前沿") == "AI 前沿"
    assert schema.normalize_topic(" 不存在的话题 ") == "其他"
    assert schema.normalize_topic("") == "其他"
    print("✓ topics schema")


def test_score_dimensions_are_current_three_axis():
    projected = [
        {key: row[key] for key in ("key", "label", "max")}
        for row in schema.SCORE_DIMENSIONS
    ]
    assert projected == [
        {"key": "insight", "label": "洞察原创", "max": 50},
        {"key": "source", "label": "信源质量", "max": 25},
        {"key": "storytelling", "label": "故事可读", "max": 25},
    ]
    assert all(len(row.get("rubric") or []) >= 4 for row in schema.SCORE_DIMENSIONS)
    print("✓ score dimensions schema")


def test_score_verdict_labels_and_order_come_from_product_schema():
    assert schema.SCORE_VERDICTS == (
        "必读", "强烈推荐", "推荐", "一般", "可跳过",
    )
    assert schema.normalize_score_verdict("强烈推荐") == "强烈推荐"
    assert schema.normalize_score_verdict(" 推荐 ") == "推荐"
    assert schema.normalize_score_verdict("超级推荐") == ""
    assert schema.normalize_score_verdict(None) == ""
    print("✓ score verdict schema")


if __name__ == "__main__":
    test_topics_include_ai_frontier_and_unknown_falls_back()
    test_score_dimensions_are_current_three_axis()
    test_score_verdict_labels_and_order_come_from_product_schema()
    print("\n全部通过 ✅")
