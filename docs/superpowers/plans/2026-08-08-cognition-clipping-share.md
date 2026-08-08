# Cognition Clipping Share Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate a faithful 3:4 “个人认知剪报” from the lead daily topic and let homepage visitors preview, save, copy, or natively share it.

**Architecture:** Extend the existing `xhs_card.py` HTML-to-PNG pipeline with a deterministic cognition-card renderer and content-hashed cache. Expose one read-only Flask image route, use it as the issue social image, and add an accessible `<dialog>` to the existing homepage.

**Tech Stack:** Flask/Jinja, vanilla JavaScript, CSS, Python standard library, existing headless Chrome screenshot pipeline, existing script-style tests.

## Global Constraints

- Match the selected third visual: warm paper, ink, terracotta emphasis, editorial blue, serif headline, real lock/path/sprout raster illustration.
- Render 1242 × 1656 PNG using the existing 3:4 project convention.
- Do not modify `config/product_schema.json` or rewrite published issue snapshots.
- Omit empty derived labels; never invent labels to fill the layout.
- Keep the existing CSS load order and do not add a new `:root` to `style.css`.
- Cache generated PNGs under ignored `blog/data/`; content revisions must change the key.
- The public route reads published snapshots only and accepts no arbitrary HTML, path, or external URL.
- Keep one primary homepage action.
- Do not auto-publish to WeChat/Xiaohongshu or add accounts/template choice.
- Use `blog/.venv`, port 5055, and the Codex in-app browser for verification.

## File Map

- Create `blog/static/img/cognition-lock-path-sprout.png`: generated raster illustration.
- Modify `blog/xhs_card.py`: payload, labels, digest, HTML, and PNG renderer.
- Modify `blog/app.py`: public image route, cache, ETag, and template URLs.
- Create `blog/templates/_cognition_share_dialog.html`: preview/share dialog.
- Modify `blog/templates/_landing_hero.html`, `blog/templates/index.html`, `blog/static/css/landing.css`, and `blog/static/js/landing.js`: entry and interaction.
- Modify `blog/test_xhs_card.py`, `blog/test_daily_routes.py`, and `blog/test_landing_home.py`: regression contracts.
- Update `design-qa.md`: selected-source comparison and pass result.

---

### Task 1: Cognition Card Renderer

**Files:**
- Create: `blog/static/img/cognition-lock-path-sprout.png`
- Modify: `blog/xhs_card.py`
- Test: `blog/test_xhs_card.py`

**Interfaces:**
- Consumes: published issue dictionaries.
- Produces: `cognitive_asset_labels(topic) -> list[str]`, `_cognition_payload(issue) -> dict`, `cognition_card_digest(issue) -> str`, `_cognition_html(issue, illustration_url) -> str`, `render_cognition_card(issue, out_png, illustration_url) -> tuple[bool, str]`.

- [ ] **Step 1: Generate and inspect the illustration**

Generate a blue-gray watercolor/engraving lock whose shadow becomes a branching path toward a sprout. Save it to the exact asset path. It contains no text, logo, QR code, device frame, or unrelated decoration.

- [ ] **Step 2: Write failing tests**

Add exact contracts for escaping, fallback values, deterministic labels, changing digest, and the existing screenshot call:

```python
def test_cognition_labels_are_deterministic_and_never_padded():
    labels = xhs_card.cognitive_asset_labels({
        "category": "AI 前沿",
        "title": "智能体自主攻击触发模型发布治理",
        "what_happened": "安全评估与社会信任成为发布条件。",
        "why_ranked": "治理先于发布。",
    })
    assert labels == ["AI 安全治理", "智能体自主性", "技术与社会信任"]
    assert xhs_card.cognitive_asset_labels({"category": "模型发布"}) == ["模型发布"]
    assert xhs_card.cognitive_asset_labels({}) == []


def test_cognition_digest_changes_with_published_content():
    before = issue_fixture()
    after = issue_fixture()
    after["topics"][0]["why_ranked"] = "修订后的判断。"
    assert xhs_card.cognition_card_digest(before) != xhs_card.cognition_card_digest(after)


def test_render_cognition_card_uses_existing_png_pipeline():
    calls = []
    def fake_render(html_str, out_png, size):
        calls.append((html_str, Path(out_png), size))
        Path(out_png).write_bytes(b"PNG")
        return True, ""
    original = text_card._render_html_to_png
    text_card._render_html_to_png = fake_render
    try:
        with TemporaryDirectory() as tmp:
            output = Path(tmp) / "card.png"
            ok, error = xhs_card.render_cognition_card(
                issue_fixture(), output, "file:///safe/illustration.png"
            )
    finally:
        text_card._render_html_to_png = original
    assert ok is True and error == ""
    assert calls[0][1] == output
    assert calls[0][2] == (xhs_card.XHS_W, xhs_card.XHS_H)
```

The HTML test asserts dynamic text is escaped and that the visible structure includes “我今天带走的判断是 / 发生了什么 / 为什么重要 / 接下来观察什么 / 认知归档”.

- [ ] **Step 3: Verify red state**

Run: `blog/.venv/bin/python blog/test_xhs_card.py`

Expected: FAIL because cognition helpers do not exist.

- [ ] **Step 4: Implement minimal renderer**

Use this deterministic rule shape and digest contract:

```python
COGNITION_LABEL_RULES = (
    ("AI 安全治理", ("安全", "风险", "治理", "攻击", "评估")),
    ("智能体自主性", ("智能体", "agent", "自主", "代理")),
    ("技术与社会信任", ("信任", "透明", "问责", "社会")),
    ("AI 商业化", ("商业化", "收入", "定价", "客户", "市场")),
    ("组织与工作", ("组织", "团队", "工作", "招聘", "岗位")),
    ("个人成长与认知", ("成长", "认知", "学习", "决策")),
)

def cognition_card_digest(issue):
    raw = json.dumps(_cognition_payload(issue), ensure_ascii=False,
                     sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

def render_cognition_card(issue, out_png, illustration_url):
    return text_card._render_html_to_png(
        _cognition_html(issue, illustration_url), out_png, (XHS_W, XHS_H)
    )
```

Use `_soft_clip` at sentence boundaries, `html.escape` for every field, and an `<img>` for the raster illustration. Do not draw the illustration with CSS/SVG.

- [ ] **Step 5: Verify green state and commit**

Run: `blog/.venv/bin/python blog/test_xhs_card.py`

Expected: all XHS tests pass.

```bash
git add blog/xhs_card.py blog/test_xhs_card.py blog/static/img/cognition-lock-path-sprout.png
git commit -m "feat: render personal cognition clipping"
```

---

### Task 2: Public PNG Route and Social Metadata

**Files:**
- Modify: `blog/app.py`
- Modify: `blog/test_daily_routes.py`

**Interfaces:**
- Consumes: Task 1 digest and renderer.
- Produces: `GET /daily/<issue_date>/cognition-card.png`, `cognition_card_url`, dynamic `og_image_url`.

- [ ] **Step 1: Write failing route tests**

Add tests that publish a fixture, patch `xhs_card.render_cognition_card` to write PNG bytes, and assert status 200, `image/png`, and an ETag. Add tests for invalid/absent 404, corrupt/render-failed 503 without internal error text, content-revision ETag changes, and:

```python
def test_home_uses_dated_cognition_card_as_social_image():
    with issue_client() as (client, store, _):
        publish_fixture(store, "2026-07-11", "可分享主题")
        html = client.get("/").get_data(as_text=True)
    assert "https://noise.example/daily/2026-07-11/cognition-card.png" in html
```

- [ ] **Step 2: Verify red state**

Run: `blog/.venv/bin/python blog/test_daily_routes.py`

Expected: new route is 404 and OG still points to the fixed image.

- [ ] **Step 3: Implement route/cache/metadata**

Validate the date, read only the published snapshot, compute its digest, cache to `blog/data/cognition-cards/<date>-<digest>.png`, and serve with an explicit ETag. Resolve the asset with:

```python
illustration = Path(app.static_folder) / "img" / "cognition-lock-path-sprout.png"
illustration_url = illustration.resolve().as_uri()
```

Build the public URL from `PUBLIC_BASE_URL` plus `url_for("cognition_card", issue_date=issue_date)`. Use it for `cognition_card_url` and issue `og_image_url`; preserve the static OG fallback when no issue exists.

- [ ] **Step 4: Verify and commit**

Run:

```bash
blog/.venv/bin/python blog/test_daily_routes.py
blog/.venv/bin/python blog/test_landing_home.py
```

Expected: both suites pass.

```bash
git add blog/app.py blog/test_daily_routes.py
git commit -m "feat: serve dated cognition clipping"
```

---

### Task 3: Homepage Preview and Share Actions

**Files:**
- Create: `blog/templates/_cognition_share_dialog.html`
- Modify: `blog/templates/_landing_hero.html`
- Modify: `blog/templates/index.html`
- Modify: `blog/static/css/landing.css`
- Modify: `blog/static/js/landing.js`
- Modify: `blog/test_landing_home.py`

**Interfaces:**
- Consumes: `cognition_card_url`, `canonical_url`, issue date, lead judgment.
- Produces: one `#cognitionClippingButton`, one `#cognitionShareDialog`, save/copy/native-share actions, and `/track` events.

- [ ] **Step 1: Write failing homepage tests**

Assert one “生成我的认知剪报” CTA, its quiet helper copy, dialog/preview/download/copy/native-share IDs, no CTA in empty/corrupt states, and these JavaScript tokens:

```python
for token in (
    "showModal", "navigator.canShare", "navigator.share", "navigator.clipboard",
    "clip_open", "clip_download", "clip_copy", "clip_share",
    "文案已复制", "图片暂时无法生成",
):
    assert token in source_text
```

- [ ] **Step 2: Verify red state**

Run: `blog/.venv/bin/python blog/test_landing_home.py`

Expected: FAIL because the clipping dialog does not exist.

- [ ] **Step 3: Add markup and styling**

Use a native `<dialog>` with heading, close button, real PNG preview, download link, copy button, and initially hidden native-share button. Render the stable share payload through Jinja `tojson`. Use existing CSS variables, `object-fit: contain`, hairline borders, no gradient, and a 390 × 844 no-overflow layout.

- [ ] **Step 4: Implement interactions**

Open/close the native dialog; track `clip_open`; download `noise-filter-cognition-<date>.png`; copy stable text with the existing secure-context fallback; fetch the PNG and reveal native share only when `navigator.canShare({files: [file]})` succeeds; record only successful actions. Use:

```javascript
function track(kind, label, href) {
  fetch('/track', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ kind, label, href, source: 'landing_cognition_clipping' }),
    keepalive: true
  }).catch(function () {});
}
```

When the image fails, show “图片暂时无法生成，但你仍可以复制文字分享。”.

- [ ] **Step 5: Verify and commit**

Run:

```bash
blog/.venv/bin/python blog/test_landing_home.py
node --check blog/static/js/landing.js
```

Expected: homepage tests pass and Node exits 0.

```bash
git add blog/templates/_cognition_share_dialog.html blog/templates/_landing_hero.html blog/templates/index.html blog/static/css/landing.css blog/static/js/landing.js blog/test_landing_home.py
git commit -m "feat: add cognition clipping share dialog"
```

---

### Task 4: Integrated Verification and Visual QA

**Files:**
- Modify: `design-qa.md`

**Interfaces:**
- Consumes: selected source `/Users/yishu/.codex/generated_images/019fe036-5e14-7691-b2f2-cc36f725befd/exec-6d683af6-94f0-4654-a446-6354a74e321c.png`.
- Produces: verified homepage, verified 1242 × 1656 PNG, and `design-qa.md` with `final result: passed`.

- [ ] **Step 1: Run all focused checks**

```bash
blog/.venv/bin/python blog/test_xhs_card.py
blog/.venv/bin/python blog/test_daily_routes.py
blog/.venv/bin/python blog/test_landing_home.py
node --check blog/static/js/landing.js
git diff --check
```

Expected: all tests pass, Node exits 0, and diff check is clean.

- [ ] **Step 2: Verify locally**

Run Flask from `blog/.venv` on port 5055 with debug disabled. In the Codex in-app browser, verify the homepage and PNG route at desktop and 390 × 844, including dialog open/close, preview, copy, download, no overflow, and no console errors.

- [ ] **Step 3: Run side-by-side design QA**

Capture the 1242 × 1656 output. Put it beside the selected source in one comparison image. Check masthead, headline proportion, source line, three-step reasoning, real illustration, archive row, footer, palette, and whitespace. Fix all P0/P1/P2 differences and repeat.

- [ ] **Step 4: Record QA and commit**

Update `design-qa.md` with source, capture, viewport, resolved issues, P3 follow-ups, and exactly:

```text
final result: passed
```

```bash
git add design-qa.md
git commit -m "test: verify cognition clipping design"
```

Expected: the verified local preview remains running and open for the user.
