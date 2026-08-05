"""NoiseFilter Landing homepage contract tests.

Run: blog/.venv/bin/python blog/test_landing_home.py
"""

import sys
import re
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_daily_routes import issue_client, publish_fixture


LANDING_JS = Path(__file__).parent / "static" / "js" / "landing.js"
LANDING_CSS = Path(__file__).parent / "static" / "css" / "landing.css"


def render_home(*, published=True):
    with issue_client() as (client, store, _root):
        if published:
            publish_fixture(store, "2026-07-11", "真实简报主题")
        response = client.get("/")
        return response, response.get_data(as_text=True)


def test_home_renders_landing_hero_and_same_page_brief_anchor():
    response, html = render_home()
    assert response.status_code == 200
    assert 'class="daily-page landing-page"' in html
    assert 'class="landing-hero"' in html
    assert "每天 3 分钟，知道 AI 世界发生了什么" in html
    assert 'href="#daily-brief"' in html
    assert ">进入 AI 简报<" in html
    assert '<section id="daily-brief" class="daily-brief"' in html


def test_home_keeps_real_brief_and_empty_state_below_hero():
    _response, published = render_home(published=True)
    _response, empty = render_home(published=False)
    assert "真实简报主题" in published
    assert "还没有发布第一期" in empty
    assert 'id="deep-library"' in published
    assert 'id="deep-library"' in empty


def test_home_loads_landing_assets_only_through_template_contract():
    _response, html = render_home()
    assert 'css/landing.css' in html
    assert 'js/landing.js' in html


def test_home_places_brand_story_after_real_product_content():
    _response, html = render_home()
    assert 'id="why-noisefilter"' in html
    assert "信息越来越多，认知却没有同步增长" in html
    assert "让有限的注意力" in html
    assert "发现与筛选" in html
    assert "今日简报" in html
    assert "深度内容库" in html
    assert "飞书运营与反馈" in html
    assert 'href="/daily"' in html
    assert 'href="/search"' in html
    assert html.index('id="deep-library"') < html.index('id="why-noisefilter"')


def test_landing_script_defines_header_media_and_reveal_states():
    source = LANDING_JS.read_text(encoding="utf-8")
    assert "IntersectionObserver" in source
    assert "landing-header-paper" in source
    assert "media-ready" in source
    assert "media-failed" in source
    assert "prefers-reduced-motion" in source
    assert "landing-reveal-target" in source


def test_landing_script_throttles_header_sync_on_scroll_with_animation_frame():
    source = LANDING_JS.read_text(encoding="utf-8")
    assert "requestAnimationFrame" in source
    assert "window.addEventListener('scroll', scheduleHeaderSync, { passive: true })" in source


def test_landing_mobile_keeps_semantic_search_pocket_available():
    source = LANDING_CSS.read_text(encoding="utf-8")
    assert "body.landing-page .pocket-search { display: flex; }" in source


def test_landing_reduced_motion_avoids_forced_smooth_back_to_top():
    _response, html = render_home()
    assert "window.matchMedia('(prefers-reduced-motion: reduce)').matches" in html
    assert "behavior: reducedMotion ? 'auto' : 'smooth'" in html


def test_landing_video_exposes_keyboard_toggle_and_source_error_hook():
    _response, html = render_home()
    assert 'data-landing-video-source' in html
    assert 'data-landing-video-toggle' in html
    assert 'type="button"' in html
    assert 'aria-pressed="true"' in html
    assert 'data-landing-video-label' in html


def test_landing_video_script_handles_reduced_motion_and_both_error_targets():
    source = LANDING_JS.read_text(encoding="utf-8")
    assert "video.pause()" in source
    assert "media-user-enabled" in source
    assert "source.addEventListener('error', markFailed" in source
    assert "video.addEventListener('error', markFailed" in source
    assert "toggle.addEventListener('click'" in source
    assert "aria-pressed" in source


def test_landing_search_pocket_restore_covers_600px_and_720px_boundary():
    source = LANDING_CSS.read_text(encoding="utf-8")
    match = re.search(
        r"@media \(max-width: (\d+)px\) \{\s*"
        r"body\.landing-page \.pocket-search \{ display: flex; \}",
        source,
    )
    assert match, "Landing needs a scoped pocket-search restore media query"
    restore_limit = int(match.group(1))
    for width in (600, 720):
        assert width <= restore_limit


def test_landing_enables_page_scoped_smooth_scroll_with_reduced_motion_override():
    source = LANDING_CSS.read_text(encoding="utf-8")
    assert "html:has(body.landing-page) { scroll-behavior: smooth; }" in source
    reduced = source[source.index("@media (prefers-reduced-motion: reduce)") :]
    assert "html:has(body.landing-page) { scroll-behavior: auto; }" in reduced


def test_landing_admin_unavailable_message_contrasts_in_both_header_states():
    source = LANDING_CSS.read_text(encoding="utf-8")
    assert "body.landing-page .daily-admin-unavailable { color: #fff0eb; }" in source
    assert (
        "body.landing-page .site-header.landing-header-paper .daily-admin-unavailable "
        "{ color: #8a332e; }"
    ) in source


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"✓ {test.__name__}")
    print(f"OK: {len(tests)} Landing homepage tests passed")
