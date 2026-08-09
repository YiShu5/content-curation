# NoiseFilter Audit Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Bring the already accepted judgment and library-trust behavior onto current `master`, close the confirmed Feishu/content-selection/security regressions, and restore a green, reproducible release gate without changing production data.

**Architecture:** Port only the product-layer pieces already validated on `codex/information-judgment-p0` and the explicit topic registry from `codex/stable-canonical-topic-id`; do not merge either divergent branch wholesale. Keep immutable daily/archive snapshots untouched. Add deterministic publication-time checks at existing boundaries, then repair presentation and operational gates in small commits.

**Tech Stack:** Flask/Jinja, Python 3.14, plain CSS/JavaScript, Node.js 24, JSON configuration, shell deployment helpers.

## Global Constraints

- Start from `master` commit `ce718c83c3616c50bc252cd1237da540235d8a3a` in `codex/fix-audit-findings`.
- Do not modify `archive/`, `blog/data/`, `config/.env`, production snapshots, cron, nginx, systemd, or the running server during implementation.
- Preserve current decision-critical model-release selection and all tests added through `ce718c8`.
- Historical topic association is manual and ID-based only; never use fuzzy title matching or model guesses.
- AI answer titles, URLs, publishers, and dates must come only from server retrieval results; generated HTML and arbitrary model URLs must never reach the page.
- Search similarity remains a separate `N% 相似` signal; public content ratings use coarse `AI 初评` labels only.
- New archive IDs without a curated library scope fail closed and must be visible to validation, not silently assigned.
- Each behavior change follows RED → GREEN and ends with targeted tests before the next task.

---

### Task 1: Safe judgment search and verified topic timelines

**Files:**
- Create: `blog/judgment.py`
- Create: `blog/templates/topic_timeline.html`
- Create: `config/topic-overrides.json`
- Modify: `blog/app.py`
- Modify: `blog/today_signal.py`
- Modify: `blog/templates/index.html`
- Modify: `blog/templates/daily_detail.html`
- Modify: `blog/templates/search.html`
- Modify: `blog/static/css/daily.css`
- Test: `blog/test_judgment.py`
- Test: `blog/test_search_routes.py`
- Test: `blog/test_daily_routes.py`

**Interfaces:**
- Produces `judgment.build_topic_timeline(issues, topic_id, overrides)` and `/topic/<topic_id>`.
- Produces `today_signal.answer_query_bundle(query, results)` returning `answer`, `citation_ids`, and server-owned `citations`.
- Produces Jinja `answer_markdown` that strips raw HTML and only linkifies server-resolved citation markers.

- [ ] **Step 1: Add failing timeline and citation tests.** Cover known/unknown topics, descending dates, manual override only, invalid citation IDs, generated arbitrary URLs, raw HTML, LLM failure fallback, safe external-link attributes, and a search input on the result page.
- [ ] **Step 2: Run `blog/test_judgment.py`, `blog/test_search_routes.py`, and the affected route tests.** Expected failures are missing timeline route, missing citation bundle, and unsafe current rendering.
- [ ] **Step 3: Port the minimum accepted implementation from commits `f6f1018`, `63116dc`, `b7cb117`, `837aaa4`, and their later P0 corrective commits.** Resolve against current `app.py` and `today_signal.py`; do not replace current release-selection code.
- [ ] **Step 4: Ensure the rendering contract is server-controlled.** The model may emit `[1]`; the server maps `1` to a retrieved row. Unknown numbers and any URL or HTML emitted by the model are discarded. If no valid citations survive, show ordinary search results and an explicit degraded-state message.
- [ ] **Step 5: Run targeted tests until green, then run current decision-priority tests to prove no regression.**
- [ ] **Step 6: Commit with `feat(judgment): restore safe answers and topic timelines`.**

### Task 2: Curated library scopes and conservative trust metadata

**Files:**
- Create: `blog/library_scopes.py`
- Create: `config/library-scopes.json`
- Create: `scripts/validate_library_scopes.py`
- Modify: `blog/app.py`
- Modify: `blog/config.py`
- Modify: `blog/product_schema.py`
- Modify: `blog/templates/_card.html`
- Modify: `blog/templates/library.html`
- Modify: `blog/templates/detail.html`
- Modify: `blog/templates/search.html`
- Modify: `blog/static/css/style.css`
- Test: `blog/test_library_partitions.py`
- Test: `blog/test_library_scopes.py`
- Test: `blog/test_rating_visibility.py`
- Test: `blog/test_trust_metadata.py`
- Test: `blog/test_product_schema.py`

**Interfaces:**
- Produces a fail-closed `load_scope_config()` mapping stable archive IDs to `ai_core` or `cross_domain`.
- Produces public `score_verdict` labels and conservative source/processing metadata without rewriting metadata files.

- [ ] **Step 1: Port only the five P0 test modules first and run them.** Expected failures are missing scope loader, exact public scores, missing trust metadata, and the current `SCORE_DIMENSIONS` exact-dict baseline assertion.
- [ ] **Step 2: Port the validated 45-record mapping and loader from `bd3e772`; verify 45 unique IDs, 32 `ai_core`, 13 `cross_domain`, zero invalid scopes.**
- [ ] **Step 3: Integrate scope filtering into current `/library` without replacing unrelated current routes.** Default is `ai_core`; `scope=cross_domain` is explicit; an invalid scope is conservative and deterministic.
- [ ] **Step 4: Replace public exact scores/dimensions with `AI 初评 · <等级>` while leaving search similarity untouched.** Unknown/missing levels degrade to no label; no historical metadata is mutated.
- [ ] **Step 5: Add the existing disclosure for explicit source and processing fields only.** Missing human-review metadata must read `未记录人工复核`; inferred platform/date claims remain forbidden.
- [ ] **Step 6: Run the five new suites plus app/search/detail route suites and the validator; commit with `feat(library): restore curated scopes and trust metadata`.**

### Task 3: Cross-issue novelty and canonical topic identities

**Files:**
- Create: `config/topic-identities.json`
- Modify: `blog/topic_drafts.py`
- Modify: `blog/daily_editor.py`
- Modify: `blog/auto_publish.py`
- Modify: `blog/test_topic_drafts.py`
- Modify: `blog/test_daily_editor.py`
- Modify: `blog/test_auto_publish.py`
- Modify: `docs/OPERATIONS.md`

**Interfaces:**
- Produces `load_topic_identities()` and exact canonical-URL → canonical-topic-ID lookup.
- Produces `validate_cross_issue_novelty(selected, previous_issue)` which blocks same-topic reuse of previously published evidence unless the new item has explicit, readable new evidence and no reused lead evidence.

- [ ] **Step 1: Add failing tests for manual canonical identity mapping, no fuzzy matching, unknown URLs remaining independent, immutable input, and the observed consecutive-day reused-evidence case.**
- [ ] **Step 2: Run the three targeted suites and verify failures are caused by missing identity/novelty behavior.**
- [ ] **Step 3: Port the explicit identity registry loader from `ab53b95`, preserving empty default configuration and strict topic-ID validation.**
- [ ] **Step 4: At publication time, load only the immediately previous issue and compare stable topic/evidence IDs.** Exact reused evidence for the same topic is rejected; a genuinely new readable source with no reused lead evidence may create a new timeline node. No text similarity or model call is allowed.
- [ ] **Step 5: Run targeted suites and all decision-critical tests; commit with `fix(daily): prevent repeated evidence across issues`.**

### Task 4: Restore Feishu hot-watch delivery contract

**Files:**
- Modify: `blog/hot_watch.py`
- Modify: `blog/test_hot_watch.py`

**Interfaces:**
- `format_message()` always includes the stable robot keyword `降噪` in its header while preserving current ranking, batching, and deduplication.

- [ ] **Step 1: Add a failing test asserting both single-item and batch notifications contain `降噪` before any dynamic title or URL.**
- [ ] **Step 2: Run `blog/test_hot_watch.py`; confirm the new assertion fails on `盘中热度新高`.**
- [ ] **Step 3: Change only the message header to `🔥 降噪盘中热度新高 ...`.**
- [ ] **Step 4: Run hot-watch tests and a `--dry-run` format check; do not send a real Feishu message.**
- [ ] **Step 5: Commit with `fix(feishu): keep hot-watch inside robot keyword gate`.**

### Task 5: Responsive, accessibility, and security headers

**Files:**
- Modify: `blog/templates/base.html`
- Modify: `blog/templates/detail.html`
- Modify: `blog/templates/search.html`
- Modify: `blog/static/css/style.css`
- Modify: `blog/app.py`
- Test: `blog/test_app_routes.py`
- Test: `blog/test_acceptance.py`

**Interfaces:**
- One main landmark per page, current navigation via `aria-current="page"`, all external blank-target links with `noopener noreferrer`, and no 390px overflow.
- Public responses add HSTS on HTTPS plus CSP, `X-Content-Type-Options`, `Referrer-Policy`, and frame protection without breaking local HTTP tests.

- [ ] **Step 1: Add failing HTML/response tests for the duplicate `<main>`, unsafe hero link, absent current-nav state, missing security headers, and a deterministic mobile CSS rule that does not exceed the parent width.**
- [ ] **Step 2: Run targeted tests and confirm each fails for the audited reason.**
- [ ] **Step 3: Change detail's inner `<main>` to a labeled content container, add safe link attributes, derive active nav state from `request.endpoint`, keep the search form on result pages, and replace mobile hero overhang with container-relative margins/width.**
- [ ] **Step 4: Add conservative response headers in the existing `after_request` hook; avoid inline-script breakage by matching the current asset model rather than inventing a strict nonce system in this task.**
- [ ] **Step 5: Run target tests and local 390px browser smoke; commit with `fix(experience): close responsive and accessibility gaps`.**

### Task 6: Reproducible gates and dependency advisories

**Files:**
- Create: `scripts/test-all.sh`
- Modify: `package.json`
- Modify: `package-lock.json`
- Modify: `blog/test_product_schema.py`
- Modify: `docs/OPERATIONS.md`

**Interfaces:**
- `scripts/test-all.sh` executes every `blog/test_*.py`, both Node checks, `compileall`, and `git diff --check`, failing on the first nonzero command.
- Production operations document requires root `.venv/bin/yt-dlp` before enabling YouTube enrichment.

- [ ] **Step 1: Add a failing shell self-check showing `unittest discover` is not the project gate and the new runner is absent; update the schema test to compare protocol keys while separately asserting rubrics.**
- [ ] **Step 2: Add the explicit runner using the repository's two existing Python environments and no new runtime package.**
- [ ] **Step 3: Update `js-yaml` to a non-vulnerable release and refresh the existing OpenAI dependency tree so `form-data` is at least `4.0.6`; do not add packages.**
- [ ] **Step 4: Run `npm audit --omit=dev`, the new full gate, and verify zero high/critical advisories.**
- [ ] **Step 5: Document the existing `yt-dlp` prerequisite and a read-only health command; do not install on or alter production in this task.**
- [ ] **Step 6: Commit with `test(gate): make project verification reproducible`.**

### Task 7: Whole-branch acceptance

**Files:**
- No planned production-file changes; fixes found by review must return to the owning task.

- [ ] **Step 1: Run `scripts/test-all.sh`, `npm audit --omit=dev`, `scripts/validate_library_scopes.py`, and `git diff --check` from a clean worktree.**
- [ ] **Step 2: Start local Flask on `127.0.0.1:5055` against read-only fixture data and smoke `/`, `/daily`, `/library`, `/library?scope=cross_domain`, `/search`, a question search, `/topic/<known-id>`, a real article, and a 404.**
- [ ] **Step 3: Inspect desktop and 390px states for overflow, console errors, ratings, citations, trust disclosure, landmarks, focus, and external links.**
- [ ] **Step 4: Run an independent whole-branch code review against merge base `ce718c8`; repair Important/Critical findings with their owning tests.**
- [ ] **Step 5: Report the branch, commits, tests, remaining production-only actions, and a deployment/rollback proposal. Do not push, merge, deploy, install server packages, or send Feishu messages without a later explicit instruction.**
