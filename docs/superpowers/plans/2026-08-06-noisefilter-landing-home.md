# NoiseFilter Landing Homepage Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the current content-first `/` page with a continuous NoiseFilter product landing page whose video Hero scrolls directly into the latest real AI brief, followed by attention items, the deep library, and the brand story.

**Architecture:** Keep Flask/Jinja as the only frontend rendering path. Add focused Hero and brand-story partials plus page-scoped CSS and progressive-enhancement JavaScript; continue consuming the existing `issue`, `issue.attention`, `records`, filter, admin, and tracking contracts without adding an API or a React production frontend.

**Tech Stack:** Python 3 / Flask / Jinja, HTML5 video, CSS custom properties and media queries, small dependency-free browser JavaScript, existing script-style Python tests.

## Global Constraints

- The page type is a product Landing Page / scrollytelling page, not an HTML PPT.
- The section order is Hero → latest AI brief → attention → deep library → brand story → footer actions.
- The primary Hero button copy is exactly `进入 AI 简报` and its destination is exactly `#daily-brief` on the same page.
- The Hero headline is exactly `每天 3 分钟，知道 AI 世界发生了什么`.
- Use the existing NoiseFilter MP4 URL and render a deep-navy static fallback when it cannot play.
- Render the latest published brief from the existing `issue` value and the library from the existing `records` value; do not add a client-side fetch, iframe, or duplicate data store.
- Preserve publishing, revision, archive, filter, search, tracking, sharing, empty, and corrupt-issue behavior.
- Use natural vertical scrolling without `scroll-snap` and remove all slide/deck navigation from the production page.
- Do not add runtime dependencies.
- Desktop and mobile layouts must have no overlap or horizontal overflow and must respect `prefers-reduced-motion`.

---

## File Structure

- Create `blog/templates/_landing_hero.html`: one full-viewport video Hero and the `#daily-brief` CTA.
- Create `blog/templates/_brand_story.html`: pain point, belief, workflow, and final archive/search actions.
- Modify `blog/templates/index.html`: compose the new partials, load page-scoped assets, and preserve all existing homepage behavior.
- Modify `blog/templates/_daily_brief.html`: expose the stable `id="daily-brief"` scroll target.
- Create `blog/static/css/landing.css`: all Landing-only Hero, editorial transition, brand-story, header state, responsive, and reduced-motion styles.
- Create `blog/static/js/landing.js`: header mode, video fallback state, and reveal-on-scroll progressive enhancement.
- Create `blog/test_landing_home.py`: route-level markup, data-preservation, asset, and fallback-contract tests.

---

### Task 1: Establish the Landing-page server-rendered contract

**Files:**
- Create: `blog/test_landing_home.py`
- Create: `blog/templates/_landing_hero.html`
- Modify: `blog/templates/index.html:1-18`
- Modify: `blog/templates/_daily_brief.html:1`

**Interfaces:**
- Consumes: existing Flask `/` route values `issue`, `records`, `is_admin`, `is_home`, and `is_current_day`.
- Produces: `.landing-page`, `.landing-hero`, `#daily-brief`, `href="#daily-brief"`, and page asset links that Tasks 2–3 style and activate.

- [ ] **Step 1: Write the failing Landing contract tests**

Create `blog/test_landing_home.py`:

```python
"""NoiseFilter Landing homepage contract tests.

Run: blog/.venv/bin/python blog/test_landing_home.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from test_daily_routes import issue_client, publish_fixture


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


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"✓ {test.__name__}")
    print(f"OK: {len(tests)} Landing homepage tests passed")
```

- [ ] **Step 2: Run the tests and verify RED**

Run:

```bash
blog/.venv/bin/python blog/test_landing_home.py
```

Expected: FAIL because the current homepage has no `.landing-page`, `.landing-hero`, `#daily-brief`, or Landing asset links.

- [ ] **Step 3: Add the video Hero partial**

Create `blog/templates/_landing_hero.html`:

```html
<section class="landing-hero" aria-labelledby="landingHeroTitle" data-landing-hero>
  <video class="landing-hero-media" autoplay loop muted playsinline preload="metadata" aria-hidden="true" data-landing-video>
    <source src="https://d8j0ntlcm91z4.cloudfront.net/user_38xzZboKViGWJOttwIXH07lWA1P/hf_20260314_131748_f2ca2a28-fed7-44c8-b9a9-bd9acdd5ec31.mp4" type="video/mp4">
  </video>
  <div class="landing-hero-shade" aria-hidden="true"></div>
  <div class="landing-hero-content">
    <p class="landing-kicker">NOISEFILTER · 降噪</p>
    <h1 id="landingHeroTitle">每天 <em>3 分钟</em>，知道 <em>AI 世界</em>发生了什么</h1>
    <p class="landing-hero-copy">从每天涌来的 AI 信息中，留下真正值得理解、记住和继续使用的变化。</p>
    <a class="landing-primary-cta" href="#daily-brief">进入 AI 简报 <span aria-hidden="true">↓</span></a>
  </div>
  <p class="landing-scroll-cue" aria-hidden="true">CURATED DAILY · SCROLL</p>
</section>
```

- [ ] **Step 4: Compose the Hero, assets, and stable brief anchor**

In `blog/templates/index.html`, replace the body class, asset blocks, scripts block, and empty Hero block with:

```jinja2
{% block body_class %}daily-page landing-page{% endblock %}
{% block header_actions %}{% if is_admin %}{% include "_admin_daily_dialog.html" %}{% endif %}{% endblock %}
{% block extra_styles %}
<link rel="stylesheet" href="{{ url_for('static', filename='css/landing.css') }}">
{% if is_admin %}<link rel="stylesheet" href="{{ url_for('static', filename='css/admin-daily.css') }}">{% endif %}
{% endblock %}
{% block scripts %}
<script src="{{ url_for('static', filename='js/landing.js') }}" defer></script>
{% if is_admin %}<script type="module" src="{{ url_for('static', filename='js/admin-daily.mjs') }}"></script>{% endif %}
{% endblock %}

{% block hero %}{% include "_landing_hero.html" %}{% endblock %}
```

In `blog/templates/_daily_brief.html`, replace the opening tag with:

```html
<section id="daily-brief" class="daily-brief" aria-labelledby="dailyTitle">
```

- [ ] **Step 5: Run the focused and existing route tests**

Run:

```bash
blog/.venv/bin/python blog/test_landing_home.py
blog/.venv/bin/python blog/test_daily_templates.py
blog/.venv/bin/python blog/test_daily_routes.py
```

Expected: all tests PASS. The HTML may reference Landing assets that are created in Tasks 2–3, but the server-rendered content contract is complete.

- [ ] **Step 6: Commit the server-rendered contract**

```bash
git add blog/test_landing_home.py blog/templates/_landing_hero.html blog/templates/index.html blog/templates/_daily_brief.html
git commit -m "feat: add NoiseFilter landing hero contract"
```

---

### Task 2: Add the editorial paper layout and brand story

**Files:**
- Modify: `blog/test_landing_home.py`
- Create: `blog/templates/_brand_story.html`
- Create: `blog/static/css/landing.css`
- Modify: `blog/templates/index.html:65-70`

**Interfaces:**
- Consumes: Task 1 classes `.landing-page`, `.landing-hero`, `.landing-primary-cta`, and `#daily-brief`; existing `.daily-*`, `.home-layout`, `.deep-library-*`, and `.site-footer` markup.
- Produces: `#why-noisefilter`, `.brand-story`, `.brand-story-panel`, `.brand-workflow`, `.landing-final-actions`, and all responsive visual rules consumed by Task 3.

- [ ] **Step 1: Extend the failing test with the approved story and final actions**

Add to `blog/test_landing_home.py`:

```python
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
```

- [ ] **Step 2: Run the focused test and verify RED**

Run:

```bash
blog/.venv/bin/python blog/test_landing_home.py
```

Expected: FAIL because `#why-noisefilter` and the final actions do not exist.

- [ ] **Step 3: Create the brand-story partial**

Create `blog/templates/_brand_story.html`:

```html
<section class="brand-story" id="why-noisefilter" aria-labelledby="brandStoryTitle">
  <div class="brand-story-intro">
    <p class="landing-section-label">WHY NOISEFILTER</p>
    <h2 id="brandStoryTitle">信息越来越多，<br>认知却没有同步增长</h2>
    <p>热点在刷新，模型在发布，观点在互相复制。真正稀缺的不是下一条消息，而是判断什么值得进入长期记忆。</p>
  </div>

  <blockquote class="brand-story-belief">
    <span>OUR BELIEF</span>
    <p>降噪，不是让用户看到更少的信息，而是让有限的注意力，沉淀成为真正持续可以复用的认知。</p>
  </blockquote>

  <div class="brand-story-panel" aria-labelledby="brandWorkflowTitle">
    <header>
      <p class="landing-section-label">THE LOOP</p>
      <h2 id="brandWorkflowTitle">把一次阅读，变成可以继续生长的认知资产</h2>
    </header>
    <ol class="brand-workflow">
      <li><span>01</span><strong>发现与筛选</strong><p>持续采集 AI 内容，先去重，再判断信源与讨论价值。</p></li>
      <li><span>02</span><strong>今日简报</strong><p>用 3 分钟讲清今天真正值得知道的变化。</p></li>
      <li><span>03</span><strong>深度内容库</strong><p>归档高价值长内容，让判断可检索、可复用。</p></li>
      <li><span>04</span><strong>飞书运营与反馈</strong><p>自动分发、编辑修订与反馈回流，让内容持续迭代。</p></li>
    </ol>
  </div>

  <div class="landing-final-actions">
    <p>每天 3 分钟，留下真正值得记住的 AI 变化。</p>
    <div>
      <a class="landing-primary-cta landing-primary-cta-dark" href="{{ url_for('daily_archive') }}">查看往期简报</a>
      <a class="landing-text-link" href="{{ url_for('search') }}">搜索深度内容 <span aria-hidden="true">↗</span></a>
    </div>
  </div>
</section>
```

- [ ] **Step 4: Insert the story after the deep library**

In `blog/templates/index.html`, add this immediately after the closing `.home-layout` element and before the floating pocket search:

```jinja2
{% include "_brand_story.html" %}
```

- [ ] **Step 5: Create the complete page-scoped visual system**

Create `blog/static/css/landing.css`:

```css
body.landing-page {
  --landing-ink: #112a33;
  --landing-navy: #052633;
  --landing-paper: #f5f0e6;
  --landing-paper-deep: #e8e1d5;
  --landing-clay: #9b4b30;
  --landing-line: rgba(32, 47, 51, .16);
  overflow-x: clip;
  background: var(--landing-paper);
}

body.landing-page .site-header {
  position: fixed;
  inset: 0 0 auto;
  z-index: 100;
  color: #fffaf0;
  background: transparent;
  border-bottom-color: transparent;
  transition: color .28s ease, background-color .28s ease, border-color .28s ease, box-shadow .28s ease;
}

body.landing-page .site-header .logo-text,
body.landing-page .site-header .logo-en,
body.landing-page .site-header .site-nav a { color: inherit; }
body.landing-page .site-header .logo-mark { filter: drop-shadow(0 4px 16px rgba(0,0,0,.18)); }

body.landing-page .site-header.landing-header-paper {
  color: var(--landing-ink);
  background: rgba(245, 240, 230, .9);
  border-bottom-color: var(--landing-line);
  box-shadow: 0 8px 28px rgba(25, 35, 37, .06);
  backdrop-filter: blur(18px) saturate(1.08);
  -webkit-backdrop-filter: blur(18px) saturate(1.08);
}

.landing-hero {
  position: relative;
  display: grid;
  min-height: 100svh;
  isolation: isolate;
  overflow: hidden;
  color: #fffaf0;
  background: var(--landing-navy);
}

.landing-hero-media,
.landing-hero-shade {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
}

.landing-hero-media { z-index: -3; object-fit: cover; opacity: 0; transition: opacity .8s ease; }
.landing-hero.media-ready .landing-hero-media { opacity: 1; }
.landing-hero.media-failed .landing-hero-media { display: none; }
.landing-hero-shade {
  z-index: -2;
  background: linear-gradient(180deg, rgba(1,17,24,.26), rgba(1,17,24,.48) 58%, rgba(1,17,24,.82));
}

.landing-hero-content {
  align-self: center;
  width: min(1180px, calc(100% - 48px));
  margin: 0 auto;
  padding: 150px 0 120px;
}

.landing-kicker,
.landing-section-label {
  margin: 0 0 18px;
  font-size: 11px;
  font-weight: 850;
  letter-spacing: .16em;
}

.landing-hero h1 {
  max-width: 980px;
  margin: 0;
  font: 700 clamp(54px, 8vw, 112px)/.95 var(--font-serif);
  letter-spacing: -.065em;
  text-wrap: balance;
}

.landing-hero h1 em { color: rgba(255,250,240,.62); font-style: normal; }
.landing-hero-copy { max-width: 640px; margin: 30px 0; color: rgba(255,250,240,.78); font-size: 17px; line-height: 1.75; }

.landing-primary-cta {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  min-height: 48px;
  padding: 0 22px;
  border: 1px solid rgba(255,255,255,.36);
  border-radius: 999px;
  color: #fff;
  background: rgba(255,255,255,.12);
  font-size: 13px;
  font-weight: 800;
  backdrop-filter: blur(16px);
  transition: transform .2s ease, background-color .2s ease;
}

.landing-primary-cta:hover { transform: translateY(-2px); background: rgba(255,255,255,.2); }
.landing-primary-cta:focus-visible,
.landing-text-link:focus-visible { outline: 3px solid #63bde7; outline-offset: 4px; }
.landing-scroll-cue { position: absolute; right: 28px; bottom: 28px; margin: 0; font-size: 9px; letter-spacing: .18em; opacity: .62; }

body.landing-page > main.container {
  position: relative;
  z-index: 2;
  max-width: none;
  margin-top: -28px;
  padding: 1px 0 0;
  border-radius: 30px 30px 0 0;
  background: var(--landing-paper);
}

body.landing-page .daily-brief {
  scroll-margin-top: 86px;
  margin-bottom: 38px;
  padding-top: 44px;
}

body.landing-page .daily-masthead { padding-top: 58px; }
body.landing-page .daily-edition { color: var(--landing-clay); }
body.landing-page .home-layout { max-width: 1180px; margin: 0 auto; padding: 10px 24px 90px; }
body.landing-page .deep-library-heading { border-top: 1px solid var(--landing-line); padding-top: 54px; }

.brand-story {
  color: #edf5f4;
  background: var(--landing-navy);
  padding: clamp(80px, 10vw, 150px) max(24px, calc((100vw - 1180px) / 2));
}

.brand-story-intro { display: grid; grid-template-columns: .7fr 1.3fr; gap: 48px; align-items: end; }
.brand-story-intro .landing-section-label { grid-column: 1 / -1; color: #83a9b2; }
.brand-story-intro h2 { margin: 0; font: 700 clamp(42px, 5.6vw, 78px)/1.02 var(--font-serif); letter-spacing: -.055em; }
.brand-story-intro > p:last-child { max-width: 540px; margin: 0 0 8px; color: #afc6ca; font-size: 16px; line-height: 1.8; }

.brand-story-belief { margin: clamp(90px, 12vw, 170px) 0; padding: 0; border: 0; }
.brand-story-belief span { color: #83a9b2; font-size: 11px; font-weight: 850; letter-spacing: .16em; }
.brand-story-belief p { max-width: 1000px; margin: 18px 0 0; font: 650 clamp(34px, 5vw, 68px)/1.15 var(--font-serif); letter-spacing: -.045em; }

.brand-story-panel { border-top: 1px solid rgba(255,255,255,.18); padding-top: 42px; }
.brand-story-panel > header { display: grid; grid-template-columns: .6fr 1.4fr; gap: 32px; }
.brand-story-panel h2 { max-width: 760px; margin: 0; font: 650 clamp(30px, 4vw, 52px)/1.08 var(--font-serif); }
.brand-workflow { display: grid; grid-template-columns: repeat(4, 1fr); gap: 1px; margin: 58px 0 0; padding: 0; list-style: none; background: rgba(255,255,255,.13); }
.brand-workflow li { min-height: 240px; padding: 24px; background: var(--landing-navy); }
.brand-workflow span { color: #83a9b2; font-size: 11px; }
.brand-workflow strong { display: block; margin: 62px 0 10px; font: 650 21px/1.2 var(--font-serif); }
.brand-workflow p { margin: 0; color: #a8c0c5; font-size: 13px; line-height: 1.7; }

.landing-final-actions { display: flex; align-items: end; justify-content: space-between; gap: 32px; margin-top: 110px; padding-top: 38px; border-top: 1px solid rgba(255,255,255,.18); }
.landing-final-actions > p { max-width: 620px; margin: 0; font: 650 clamp(28px, 4vw, 48px)/1.08 var(--font-serif); }
.landing-final-actions > div { display: flex; align-items: center; gap: 22px; flex: 0 0 auto; }
.landing-primary-cta-dark { color: var(--landing-navy); background: #f5f0e6; border-color: #f5f0e6; backdrop-filter: none; }
.landing-primary-cta-dark:hover { background: #fffaf0; }
.landing-text-link { color: #d9e7e8; font-size: 13px; font-weight: 800; text-decoration: underline; text-underline-offset: 5px; }
body.landing-page .site-footer { margin-top: 0; color: #9fb5ba; background: #031a23; border-top-color: rgba(255,255,255,.1); }

@media (max-width: 840px) {
  body.landing-page .site-nav { display: none; }
  .landing-hero-content { width: min(100% - 36px, 680px); padding-top: 130px; }
  .landing-hero h1 { font-size: clamp(48px, 12vw, 74px); }
  .brand-story-intro,
  .brand-story-panel > header { grid-template-columns: 1fr; }
  .brand-workflow { grid-template-columns: repeat(2, 1fr); }
  .landing-final-actions { align-items: start; flex-direction: column; }
}

@media (max-width: 560px) {
  body.landing-page .header-inner { padding-inline: 16px; }
  .landing-hero-content { width: calc(100% - 32px); padding-bottom: 100px; }
  .landing-hero h1 { font-size: clamp(44px, 14vw, 62px); }
  .landing-hero-copy { font-size: 15px; }
  .landing-scroll-cue { display: none; }
  body.landing-page > main.container { margin-top: -18px; border-radius: 20px 20px 0 0; }
  body.landing-page .daily-brief { padding-top: 18px; }
  body.landing-page .home-layout { padding-inline: 18px; }
  .brand-story { padding-inline: 20px; }
  .brand-workflow { grid-template-columns: 1fr; }
  .brand-workflow li { min-height: 180px; }
  .brand-workflow strong { margin-top: 36px; }
  .landing-final-actions > div { align-items: flex-start; flex-direction: column; }
}

@media (prefers-reduced-motion: reduce) {
  html { scroll-behavior: auto; }
  body.landing-page *, body.landing-page *::before, body.landing-page *::after {
    scroll-behavior: auto !important;
    animation-duration: .01ms !important;
    transition-duration: .01ms !important;
  }
}
```

- [ ] **Step 6: Run the focused and template tests**

Run:

```bash
blog/.venv/bin/python blog/test_landing_home.py
blog/.venv/bin/python blog/test_daily_templates.py
```

Expected: PASS, including the assertion that the deep library appears before the brand story.

- [ ] **Step 7: Commit the editorial Landing layout**

```bash
git add blog/test_landing_home.py blog/templates/_brand_story.html blog/templates/index.html blog/static/css/landing.css
git commit -m "feat: add NoiseFilter editorial landing flow"
```

---

### Task 3: Add progressive header, media fallback, and reveal behavior

**Files:**
- Modify: `blog/test_landing_home.py`
- Create: `blog/static/js/landing.js`

**Interfaces:**
- Consumes: `[data-landing-hero]`, `[data-landing-video]`, `.site-header`, and the Task 2 section/card selectors.
- Produces: `.landing-header-paper`, `.media-ready`, `.media-failed`, `.landing-reveal-target`, and `.is-visible` state classes; no network or storage side effects.

- [ ] **Step 1: Add a failing static progressive-enhancement contract test**

Add imports and a test to `blog/test_landing_home.py`:

```python
LANDING_JS = Path(__file__).parent / "static" / "js" / "landing.js"


def test_landing_script_defines_header_media_and_reveal_states():
    source = LANDING_JS.read_text(encoding="utf-8")
    assert "IntersectionObserver" in source
    assert "landing-header-paper" in source
    assert "media-ready" in source
    assert "media-failed" in source
    assert "prefers-reduced-motion" in source
    assert "landing-reveal-target" in source
```

- [ ] **Step 2: Run the test and verify RED**

Run:

```bash
blog/.venv/bin/python blog/test_landing_home.py
```

Expected: FAIL with `FileNotFoundError` because `blog/static/js/landing.js` does not exist.

- [ ] **Step 3: Implement dependency-free progressive enhancement**

Create `blog/static/js/landing.js`:

```javascript
(function () {
  if (!document.body.classList.contains('landing-page')) return;

  document.documentElement.classList.add('js');
  const header = document.querySelector('.site-header');
  const hero = document.querySelector('[data-landing-hero]');
  const video = document.querySelector('[data-landing-video]');
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function syncHeader() {
    if (!header || !hero) return;
    const usePaper = hero.getBoundingClientRect().bottom <= header.offsetHeight + 12;
    header.classList.toggle('landing-header-paper', usePaper);
  }

  if (header && hero && 'IntersectionObserver' in window) {
    const headerObserver = new IntersectionObserver(syncHeader, { threshold: [0, 1] });
    headerObserver.observe(hero);
  } else {
    window.addEventListener('scroll', syncHeader, { passive: true });
  }
  window.addEventListener('resize', syncHeader, { passive: true });
  syncHeader();

  if (hero && video) {
    const markReady = function () {
      hero.classList.add('media-ready');
      hero.classList.remove('media-failed');
    };
    const markFailed = function () {
      hero.classList.add('media-failed');
      hero.classList.remove('media-ready');
    };
    video.addEventListener('loadeddata', markReady, { once: true });
    video.addEventListener('error', markFailed, { once: true });
    if (video.readyState >= 2) markReady();
  }

  const revealSelectors = [
    '.daily-masthead',
    '.daily-topic',
    '.daily-attention',
    '.deep-library-heading',
    '#card-grid .card',
    '.brand-story-intro',
    '.brand-story-belief',
    '.brand-story-panel',
    '.landing-final-actions'
  ];
  const revealTargets = document.querySelectorAll(revealSelectors.join(','));
  revealTargets.forEach(function (element) { element.classList.add('landing-reveal-target'); });

  if (reducedMotion || !('IntersectionObserver' in window)) {
    revealTargets.forEach(function (element) { element.classList.add('is-visible'); });
    return;
  }

  const revealObserver = new IntersectionObserver(function (entries, observer) {
    entries.forEach(function (entry) {
      if (!entry.isIntersecting) return;
      entry.target.classList.add('is-visible');
      observer.unobserve(entry.target);
    });
  }, { rootMargin: '0px 0px -8% 0px', threshold: 0.08 });

  revealTargets.forEach(function (element) { revealObserver.observe(element); });
})();
```

- [ ] **Step 4: Add reveal styles without hiding content when JavaScript is unavailable**

Append to `blog/static/css/landing.css` before the reduced-motion block:

```css
.js body.landing-page .landing-reveal-target {
  opacity: 0;
  transform: translateY(24px);
  transition: opacity .65s cubic-bezier(.22,1,.36,1), transform .65s cubic-bezier(.22,1,.36,1);
}

.js body.landing-page .landing-reveal-target.is-visible {
  opacity: 1;
  transform: none;
}
```

Inside the existing `prefers-reduced-motion` block, add:

```css
  .js body.landing-page .landing-reveal-target { opacity: 1; transform: none; }
```

- [ ] **Step 5: Run the focused tests**

Run:

```bash
blog/.venv/bin/python blog/test_landing_home.py
blog/.venv/bin/python blog/test_app_routes.py
```

Expected: PASS; the homepage still renders with no published issue and the Landing script exposes every agreed state class.

- [ ] **Step 6: Commit the progressive interactions**

```bash
git add blog/test_landing_home.py blog/static/js/landing.js blog/static/css/landing.css
git commit -m "feat: add NoiseFilter landing interactions"
```

---

### Task 4: Run full regression and browser acceptance

**Files:**
- Verify: `blog/templates/index.html`
- Verify: `blog/templates/_landing_hero.html`
- Verify: `blog/templates/_daily_brief.html`
- Verify: `blog/templates/_brand_story.html`
- Verify: `blog/static/css/landing.css`
- Verify: `blog/static/js/landing.js`
- Verify: `blog/test_landing_home.py`

**Interfaces:**
- Consumes: all deliverables from Tasks 1–3 and existing Flask data fixtures.
- Produces: verified desktop/mobile Landing behavior with no regressions; no new code contract.

- [ ] **Step 1: Run the focused and adjacent automated suite**

Run:

```bash
blog/.venv/bin/python blog/test_landing_home.py
blog/.venv/bin/python blog/test_daily_templates.py
blog/.venv/bin/python blog/test_daily_routes.py
blog/.venv/bin/python blog/test_app_routes.py
node blog/test_admin_daily_state.mjs
git diff --check
```

Expected: every command exits 0; Python scripts print their passing summaries, Node prints `admin daily state tests passed`, and `git diff --check` prints nothing.

- [ ] **Step 2: Start the real Flask homepage locally**

Run:

```bash
blog/.venv/bin/python blog/app.py
```

Expected: the server listens on `http://127.0.0.1:5055/` and `/` returns 200.

- [ ] **Step 3: Verify the desktop experience in the in-app browser**

At a 1440×900 viewport, verify:

1. The first view is the full video Hero with readable title and one primary CTA.
2. Clicking `进入 AI 简报` changes the URL to `#daily-brief` and lands the brief title below the fixed header.
3. The header begins transparent/white and becomes paper/dark after leaving the Hero.
4. The latest real brief keeps the 1+2 topic hierarchy.
5. Attention, library filters, semantic search pocket, brand story, archive action, and search action are reachable in that order.
6. Browser console contains no `error` entries and `document.documentElement.scrollWidth === window.innerWidth`.

- [ ] **Step 4: Verify the mobile experience**

At a 390×844 viewport, verify:

1. Hero text, CTA, and brand remain inside the viewport.
2. The CTA lands on the single-column brief.
3. Topic cards, attention items, library cards, workflow steps, and final actions are all single-column with no overlap.
4. The filter sheet, pocket search, and back-to-top control remain operable.
5. `document.documentElement.scrollWidth === window.innerWidth`.

- [ ] **Step 5: Verify fallback and reduced-motion contracts**

Verify from markup and browser state:

1. Before `loadeddata`, the Hero displays `--landing-navy`, so text and CTA never disappear behind an empty media box.
2. When the video emits `error`, `.media-failed` is added and the video is hidden.
3. With reduced motion enabled, reveal targets are immediately visible and the page does not smooth-scroll or animate large translations.

- [ ] **Step 6: Record final verification and commit any acceptance-only corrections**

If browser acceptance required CSS-only corrections, stage only the Landing files and commit them:

```bash
git add blog/static/css/landing.css blog/static/js/landing.js blog/templates/_landing_hero.html blog/templates/_brand_story.html blog/templates/index.html blog/test_landing_home.py
git commit -m "fix: refine NoiseFilter landing acceptance"
```

If no corrections were needed, do not create an empty commit. Finish with:

```bash
git status --short --branch
git log -4 --oneline
```

Expected: only previously existing unrelated untracked files remain; the last three feature commits correspond to Tasks 1–3.
