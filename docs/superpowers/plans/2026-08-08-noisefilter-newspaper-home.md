# NoiseFilter Newspaper Homepage Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild `/` as the approved responsive newspaper homepage while preserving real daily-issue data and cognition-clipping sharing.

**Architecture:** Keep the existing Flask/Jinja route and partial structure. Enrich the homepage view with recent issue judgments and four truthful library-theme counts, compose focused Jinja sections, and scope all visual work to `landing.css`; keep `landing.js` responsible for the existing clipping dialog plus the new save-state affordance.

**Tech Stack:** Python 3, Flask, Jinja, CSS, dependency-free JavaScript, generated local PNG assets.

## Global Constraints

- The selected mock path is the only visual source of truth.
- Section order is Hero → 今日要闻 → 我的认知档案 → 四个长期主题库.
- Use real published issues and archive records; do not fabricate counts or saved history.
- Preserve the cognition clipping download, copy, native share, empty-state, and corrupt-issue behavior.
- Do not add runtime dependencies or modify global theme tokens.
- Mobile layouts must not overflow and must respect `prefers-reduced-motion`.

---

### Task 1: Establish the homepage data and markup contract

**Files:**
- Modify: `blog/test_landing_home.py`
- Modify: `blog/app.py`
- Modify: `blog/templates/index.html`
- Modify: `blog/templates/_landing_hero.html`

**Interfaces:**
- Consumes: `DailyIssueStore.list_issues()` and `load_archive_records()`.
- Produces: `archive_entries`, `library_themes`, `#today-news`, `#cognition-archive`, and `#topic-libraries`.

- [ ] Write route-level tests that assert the exact section order, three Hero questions, four topic libraries, header archive action, and real issue copy.
- [ ] Run `blog/.venv/bin/python blog/test_landing_home.py` and confirm the new assertions fail because the approved structure does not exist.
- [ ] Add pure helpers for recent judgment entries and four theme counts, then pass their results into `index.html`.
- [ ] Rebuild the Hero and page composition with semantic sections and real URLs.
- [ ] Re-run the focused test and confirm it passes.

### Task 2: Add and place the approved visual assets

**Files:**
- Create: `blog/static/img/home-observatory.png`
- Create: `blog/static/img/home-library-security.png`
- Create: `blog/static/img/home-library-agency.png`
- Create: `blog/static/img/home-library-trust.png`
- Create: `blog/static/img/home-library-growth.png`
- Create: `blog/static/img/paper-texture.png`
- Modify: `blog/static/css/landing.css`

**Interfaces:**
- Consumes: the section classes from Task 1.
- Produces: the approved paper surface, editorial grid, watercolor art direction, responsive rules, and interaction states.

- [ ] Copy the inspected ImageGen outputs into stable project asset paths.
- [ ] Replace the old landing layout CSS with the mock's measured desktop grid, typography, lines, spacing, colors, and imagery.
- [ ] Add 900px and 640px responsive layouts and reduced-motion behavior.
- [ ] Run the focused and template test suites.

### Task 3: Preserve interactions and pass visual QA

**Files:**
- Modify: `blog/static/js/landing.js`
- Create: `design-qa.md`

**Interfaces:**
- Consumes: `#cognitionClippingButton` and the existing share-dialog payload.
- Produces: working clipping share flow, browser evidence, and a passing design-QA report.

- [ ] Keep the current clipping dialog behavior and add the lightweight saved-state label without persistence claims.
- [ ] Run all relevant Python and JavaScript tests.
- [ ] Open the local site at `http://127.0.0.1:5055/` in the in-app browser, test the primary links and clipping dialog, inspect console errors, and capture desktop/mobile evidence.
- [ ] Compare the source mock and implementation at equal viewport in one visual input; fix every P0/P1/P2 mismatch.
- [ ] Save `design-qa.md` with comparison history and `final result: passed`.

## Self-review

- The plan covers all approved sections, real-data constraints, five visible illustrations, the paper texture, responsive behavior, and the existing share conversion.
- There are no placeholders or new product surfaces outside the approved homepage.
- The route context names used by the templates are consistent across tasks.
