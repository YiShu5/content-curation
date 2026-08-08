"""NoiseFilter quiet cognition homepage contract tests.

Run: blog/.venv/bin/python blog/test_landing_home.py
"""

import sys
import re
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_daily_routes import issue_client, publish_fixture, source, topic


LANDING_JS = Path(__file__).parent / "static" / "js" / "landing.js"
LANDING_CSS = Path(__file__).parent / "static" / "css" / "landing.css"


def render_home(*, published=True):
    with issue_client() as (client, store, _root):
        if published:
            publish_fixture(store, "2026-07-11", "真实简报主题")
        response = client.get("/")
        return response, response.get_data(as_text=True)


def render_three_topic_home():
    with issue_client() as (client, store, _root):
        topics = [
            topic("今日必读", topic_id="topic-1", rank=1),
            topic("继续看二", topic_id="topic-2", rank=2),
            topic("继续看三", topic_id="topic-3", rank=3),
        ]
        topics[0]["missing_angle"] = "接下来要观察的风险边界。"
        store.publish(
            "2026-07-11",
            topics,
            [],
            now=datetime.fromisoformat("2026-07-11T09:00:00-07:00"),
        )
        response = client.get("/")
        return response, response.get_data(as_text=True)


def test_home_renders_one_quiet_cognition_target_and_clipping_action():
    response, html = render_home()
    text = re.sub(r"<[^>]+>", "", html)
    assert response.status_code == 200
    assert 'class="daily-page landing-page"' in html
    assert "降噪，不是让你看得更少" in text
    assert "而是让重要的信息，留下来" in text
    assert "每天只留下一个值得长期记住的判断" in text
    assert "今日认知" in text
    assert "今天带走这一句" in text
    assert 'id="cognitionClippingButton"' in html
    assert ">生成我的认知剪报<" in html
    assert "保存到相册，再发给需要的人" in text
    assert html.count('id="cognitionClippingButton"') == 1


def test_home_uses_top_topic_judgment_as_takeaway_and_observation():
    _response, html = render_three_topic_home()
    assert "今日必读可能影响下一步判断。" in html
    assert "接下来要观察的风险边界。" in html
    assert 'id="cognitionSharePayload"' in html
    assert "今天带走这一句" in html
    assert "接下来继续观察" in html


def test_home_keeps_secondary_topics_compact_and_after_primary_judgment():
    _response, html = render_three_topic_home()
    assert "如果你还想继续看" in html
    assert "继续看二" in html
    assert "继续看三" in html
    assert html.index("今天带走这一句") < html.index("如果你还想继续看")
    assert 'class="landing-secondary-row"' in html


def test_home_keeps_empty_state_and_library_entry_available():
    _response, published = render_home(published=True)
    _response, empty = render_home(published=False)
    assert "真实简报主题" in published
    assert "今天的判断还在编辑中" in empty
    assert 'id="cognitionClippingButton"' not in empty
    assert 'id="cognitionShareDialog"' not in empty
    assert 'href="/library"' in published
    assert 'href="/library"' in empty


def test_home_closes_with_less_but_reusable_value_and_quiet_loop():
    _response, html = render_home()
    text = re.sub(r"<[^>]+>", "", html)
    assert "少即是多，但更重要的是" in text
    assert "让少数真正重要的内容" in text
    assert "持续为你创造价值" in text
    assert "01 发现与筛选" in html
    assert "02 今日判断" in html
    assert "03 深度内容库" in html
    assert "04 反馈回流" in html


def test_home_loads_landing_assets_only_through_template_contract():
    _response, html = render_home()
    assert 'css/landing.css' in html
    assert 'js/landing.js' in html


def test_landing_script_supports_dialog_download_copy_share_and_fallbacks():
    source_text = LANDING_JS.read_text(encoding="utf-8")
    for token in (
        "showModal", "navigator.canShare", "navigator.share", "navigator.clipboard",
        "clip_open", "clip_download", "clip_copy", "clip_share",
        "文案已复制", "prefers-reduced-motion",
    ):
        assert token in source_text
    assert "preview.complete && preview.naturalWidth === 0" in source_text
    assert "cognitionCopyFallback" in source_text
    assert "copyFallback.select()" in source_text


def test_native_share_preparation_failure_keeps_valid_preview_visible():
    source_text = LANDING_JS.read_text(encoding="utf-8")
    expected_catch = """.catch(function () {
        shareFile = null;
        if (nativeShareButton) nativeShareButton.hidden = true;
        return null;
      });"""
    assert expected_catch in source_text


def test_home_has_one_cognition_share_dialog_with_complete_actions():
    _response, html = render_home()
    assert html.count('id="cognitionShareDialog"') == 1
    assert 'id="cognitionCardPreview"' in html
    assert 'id="cognitionDownloadButton"' in html
    assert 'id="cognitionCopyButton"' in html
    assert 'id="cognitionNativeShareButton"' in html
    assert 'id="cognitionShareError"' in html
    assert 'id="cognitionCopyFallback"' in html
    assert "我今天带走的判断" in html
    assert "图片暂时无法生成，但你仍可以复制文字分享" in html
    assert "https://noise.example/daily/2026-07-11/cognition-card.png" in html
    assert "https://noise.example/daily/2026-07-11" in html


def test_landing_css_removes_old_video_and_feature_grid_language():
    source_text = LANDING_CSS.read_text(encoding="utf-8")
    assert ".landing-cognition" in source_text
    assert ".landing-takeaway" in source_text
    assert ".landing-closing" in source_text
    assert ".landing-hero-media" not in source_text
    assert ".brand-workflow" not in source_text
    assert "linear-gradient" not in source_text


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"✓ {test.__name__}")
    print(f"OK: {len(tests)} Landing homepage tests passed")
