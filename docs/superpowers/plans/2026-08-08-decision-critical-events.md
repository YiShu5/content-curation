# Decision-Critical Events Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Guarantee that verified, decision-critical model and capability releases cannot be silently omitted from the daily Top 3.

**Architecture:** Add a conservative deterministic P0 classifier and event-level source fallback before editorial selection. Pass internal discovery evidence to the editor, retry one omitted mandatory selection, then fail closed at auto-publish if the omission remains; keep published snapshots unchanged.

**Tech Stack:** Python 3, existing standalone test scripts, Flask-side daily draft pipeline, JSON cache.

## Global Constraints

- Do not modify archive, published daily issue JSON, environment variables, cron, embedding, search ranking, or AI HOT scoring.
- Treat AI HOT score as an internal discovery signal only.
- Keep the public maximum at three topics and preserve strict source/readability gates.
- Add no dependency and do not use fuzzy title matching or model-guessed historical identity.
- Every production behavior starts with an observed failing adversarial test.

---

### Task 1: P0 classification and editorial evidence

**Files:**
- Modify: `blog/today_signal.py`
- Create: `blog/test_decision_priority.py`

**Interfaces:**
- Produces: `_decision_priority_kind(item) -> dict | None` and `_priority_rank(item) -> int`.
- Produces: `_cluster_lines(clusters)` text containing internal discussion score, independent source count, and priority reason.

- [ ] Write adversarial tests for Seedance API launch and the negative cases: rumor, leak, benchmark, delayed launch, third-party integration, minor update, and beta.
- [ ] Run `blog/.venv/bin/python blog/test_decision_priority.py`; expect failures because the classifier and prompt evidence do not exist.
- [ ] Implement the conservative classifier and rank P0 above the existing model-research lane.
- [ ] Extend `_cluster_lines` with internal score/source/priority context without exposing it to templates.
- [ ] Re-run the adversarial suite and `blog/test_today_signal.py`; expect all checks to pass.

### Task 2: Event-level source fallback

**Files:**
- Modify: `blog/today_signal.py`
- Modify: `blog/test_decision_priority.py`

**Interfaces:**
- Produces: `_read_cluster_primaries(clusters, limit)` that tries at most three distinct event sources and promotes the first readable source into `primary_item`.

- [ ] Add a failing test where the highest-score source is unreadable but the second source is readable, plus an all-sources-unreadable negative case.
- [ ] Run the adversarial suite; expect the fallback assertion to fail because only the primary URL is currently read.
- [ ] Implement ordered fallback while preserving event summary/category and marking only the successful normalized source `readable`.
- [ ] Re-run the adversarial suite and `blog/test_today_signal.py`; expect all checks to pass.

### Task 3: Mandatory P0 selection and fail-closed auto-publish

**Files:**
- Modify: `blog/today_signal.py`
- Modify: `blog/auto_publish.py`
- Modify: `blog/test_decision_priority.py`
- Modify: `blog/test_auto_publish.py`

**Interfaces:**
- Produces: `daily_draft["priority_omissions"]` only when a verified mandatory cluster remains missing after one repair attempt.
- Consumes: mandatory readable cluster indices, capped at three and ordered by priority tuple.

- [ ] Add failing tests for one, two, three, and four P0 events; the first three must be mandatory and the fourth must remain available without expanding Top 3.
- [ ] Add a failing test where the first editor response omits Seedance and the repair response includes it.
- [ ] Add a failing test where both responses omit Seedance and `auto_publish` returns code 1 without writing an issue.
- [ ] Run the two focused suites; expect failures from the missing repair/guard behavior.
- [ ] Add required cluster context to the initial editor prompt, one repair call, and omission metadata.
- [ ] Reject unresolved omissions in `auto_publish` before calling `store.publish`.
- [ ] Re-run focused and existing daily draft/editor/issue tests; expect all checks to pass.

### Task 4: Honest terminal review and full adversarial verification

**Files:**
- Modify: `blog/issue_review.py`
- Modify: `blog/test_issue_review.py`
- Modify: `blog/test_decision_priority.py`

**Interfaces:**
- Produces: review prompt sections for both selected topics and attention topics.

- [ ] Add a failing test proving an attention title appears in the terminal review prompt.
- [ ] Run `blog/test_issue_review.py`; expect failure because attention is currently omitted.
- [ ] Add attention to the prompt without changing post-publish advisory semantics.
- [ ] Run `blog/test_issue_review.py`, `blog/test_decision_priority.py`, `blog/test_today_signal.py`, `blog/test_topic_drafts.py`, `blog/test_auto_publish.py`, `blog/test_daily_editor.py`, and `blog/test_daily_issues.py`.
- [ ] Run every `blog/test_*.py`, all existing `scripts/test-*.mjs`, Python compile checks, and `git diff --check`; mark unrelated baseline failures explicitly instead of weakening assertions.

### Task 5: Commit, integrate, and publish Git history

**Files:**
- Stage only the spec, plan, production files, and tests named above.

**Interfaces:**
- Produces: an atomic feature commit on `codex/decision-critical-events`, then a fast-forward or normal merge into local `master`.

- [ ] Review `git diff --name-status`, `git diff --check`, and staged content for secrets/generated data.
- [ ] Commit with `feat(daily): guarantee decision-critical releases`.
- [ ] Merge the feature branch into local `master` without force operations.
- [ ] Re-run the focused adversarial and daily-publish suites on merged `master`.
- [ ] Fetch and push local `master` to `origin/master` with a normal non-force push.
- [ ] Verify `origin/master` resolves to the new commit and report the exact hash.
