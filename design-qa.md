# Product Design QA — 个人认知剪报与分享路径

- Source visual truth: `/Users/yishu/.codex/generated_images/019fe036-5e14-7691-b2f2-cc36f725befd/exec-6d683af6-94f0-4654-a446-6354a74e321c.png`
- Implementation URL: `http://localhost:5055/`
- Rendered clipping: `/tmp/noisefilter-cognition-live-v5.png`
- Desktop homepage screenshot: `/tmp/noisefilter-cognition-home-v5.png`
- Desktop dialog screenshot: `/tmp/noisefilter-cognition-dialog-v5.png`
- Mobile homepage screenshot: `/tmp/noisefilter-cognition-home-mobile-top-v4.png`
- Mobile dialog screenshot: `/tmp/noisefilter-cognition-dialog-mobile-v5.png`
- Full side-by-side comparison: `/tmp/noisefilter-cognition-comparison-v3.png`
- State: published `2026-08-08` issue, public visitor, clipping dialog open.

## Normalization

- Source pixels: 1086 × 1448 (3:4).
- Implementation pixels: 1242 × 1656 (3:4).
- The source was scaled to 1242 × 1656 with Lanczos resampling and placed beside the implementation without cropping.
- The clipping is server-rendered at its final export size, so CSS viewport density is not involved in the image-to-image comparison.
- Browser checks used 1280 × 720 and 390 × 844 CSS viewports. Both reported no horizontal overflow.

## Full-view comparison

The implementation preserves the selected newspaper concept's hierarchy: masthead and date, one first-person judgment, source attribution, a three-step reasoning chain, watercolor lock-to-sprout illustration, cognition archive, and a quiet provenance footer. The implementation uses live issue content rather than copying the mock text. It also omits decorative torn-paper edges and crop marks so the image reads as a clean, saveable social card instead of a photographed prop.

The original-size side-by-side file keeps both 1242 × 1656 panels readable at 100%, including typography, illustration edges, archive labels, and footer rules. A separate focused crop was not required because none of those fidelity surfaces becomes ambiguous at that scale.

## Required fidelity surfaces

- Fonts and typography: Songti/Noto Serif-style display text and sans-serif metadata preserve the editorial contrast. The judgment now matches the mock's headline scale and three-line rhythm; the reasoning headings and body were enlarged after the first pass. Long judgment strings select a smaller tested size to avoid clipping.
- Spacing and layout rhythm: masthead, lead, body, archive, and footer follow the source's vertical order. Flex layout anchors the archive and footer without leaving an accidental empty lower half. The share dialog keeps save and copy actions visible at desktop and mobile sizes.
- Colors and tokens: paper `#f7f3ed`, ink, informational blue, and terracotta map to the existing site tokens. No gradients, glass effects, or new competing accent colors were introduced.
- Image quality and asset fidelity: the lock, branching path, and sprout are a real generated raster asset. Its background was post-processed to RGBA so it merges with the paper without a visible rectangular edge; no CSS art, placeholder, inline SVG, or glyph substitute is used.
- Copy and content: fixed UI copy uses the approved first-person framing: “这是你今天带走的判断”, “保存剪报”, and “保存到相册后，可以直接发布到朋友圈或小红书.” Judgment, source, reasoning, date, and archive labels come from the published issue with escaped, deterministic fallbacks.
- Icons and controls: the selected card does not require UI icons. Close, save, copy, and optional native-share controls use semantic button/link elements with visible focus states and mobile-sized targets.
- Responsiveness and accessibility: 390 × 844 keeps the homepage and modal free of horizontal overflow. The modal is a native labelled dialog, returns focus on close, provides descriptive alt text, supports reduced motion, and preserves copy fallback when file sharing is unavailable.

## Interaction evidence

- Opened “生成我的认知剪报” from the homepage and verified the labelled modal.
- Preview loaded at 1242 × 1656; the image-error status remained hidden.
- Save link points to the dated public PNG route.
- Copy action changed to “文案已复制”.
- Native file share remains progressive: it appeared in the supported local browser; save and copy remain available when capability preparation fails.
- The exported-image URL includes its content digest, so a published revision produces a new URL for browser and social-crawler caches.
- Browser console warnings/errors checked after desktop and mobile interaction: none.

## Comparison history

### Iteration 1

- [P1] Illustration background read as a pale rectangular image pasted onto the paper.
- [P2] The judgment and reasoning typography were smaller than the selected mock and weakened the newspaper hierarchy.
- [P2] Archive/footer distribution left too much accidental lower-page whitespace.
- Fixes: post-processed the illustration to RGBA transparency; increased judgment and reasoning type scales; changed the card body/archive to a flex rhythm that anchors the final sections.
- Post-fix evidence: `/tmp/noisefilter-cognition-comparison-v3.png` and `/tmp/noisefilter-cognition-live-v5.png`.

### Iteration 2

- [P2] In local cross-origin preview, failure to prepare the optional native-share file incorrectly displayed the image-error message even though the image had loaded successfully.
- Fix: decoupled native-share capability failure from preview failure. Only the image element's real error state now hides the preview; save/copy remain intact.
- Post-fix evidence: `/tmp/noisefilter-cognition-dialog-v5.png` and `/tmp/noisefilter-cognition-dialog-mobile-v5.png` show the loaded card with no false error message.

### Iteration 3

- [P2] Review found that a stable image URL could let browser/social caches retain a pre-revision card, simultaneous first requests could race while writing one PNG, and the copy-error message did not expose selectable text.
- Fixes: versioned the image URL with the content digest; added in-process and cross-process generation locking plus temporary-file validation and atomic publish; mapped unexpected renderer exceptions to the same safe 503 fallback; added a real readonly copy fallback; added a post-listener check for an image that failed before JavaScript initialized.
- Post-fix evidence: versioned URL `cognition-card.png?v=8a49594919cd0362`; concurrent/invalid-cache route tests; desktop and mobile browser screenshots above; 21/21 blog test files passed.

## Findings

No actionable P0, P1, or P2 findings remain.

## Follow-up polish

- [P3] The live issue currently yields one cognition archive label instead of the mock's three. This is an intentional no-padding rule: labels only appear when supported by published content.
- [P3] The clean rectangular export omits the mock's torn deckle edge and registration marks. This keeps saved images cleaner across WeChat Moments and Xiaohongshu while retaining the newspaper character through typography, rules, palette, and composition.

## Implementation checklist

- [x] Exact selected visual resolved and used as source truth.
- [x] Final card compared side by side at equal dimensions.
- [x] Desktop and 390 × 844 layouts inspected.
- [x] Open, save, copy, progressive native share, and error fallback checked.
- [x] Console checked with no warnings or errors.
- [x] All P0/P1/P2 findings fixed and visually re-compared.

final result: passed
