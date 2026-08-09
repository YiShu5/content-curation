# Product Design QA — 降噪报纸式首页

- Source visual truth: `/Users/yishu/.codex/generated_images/019fe036-5e14-7691-b2f2-cc36f725befd/exec-581ba2d3-e9e6-44c7-bedc-e838212beb81.png`
- Implementation URL: `http://127.0.0.1:5055/`
- Final desktop implementation: `/tmp/noisefilter-newspaper-home-977-final.png`
- Final side-by-side comparison: `/tmp/noisefilter-home-design-qa-comparison-final.png`
- Focused desktop top: `/tmp/noisefilter-newspaper-home-977-final-top.png`
- Mobile top: `/tmp/noisefilter-newspaper-home-mobile-top.png`
- Mobile clipping dialog: `/tmp/noisefilter-newspaper-home-mobile-dialog.png`
- State: public visitor with a disposable published `2026-08-08` issue containing TOP 1/2/3 and three prior judgments. No real `blog/data` was changed.

## Normalization

- Source pixels: 977 × 1610.
- Implementation pixels: 977 × 1796.
- Desktop CSS viewport: 977 × 900 at `devicePixelRatio: 1`.
- No density or width normalization was needed: source and implementation were compared at the same 977-pixel width and placed side by side without cropping.
- The implementation is 186 pixels taller because it renders longer live judgment copy, a truthful empty-count state, and the existing site footer.
- Responsive check: 390 × 844 CSS viewport at device density 1.

## Full-view comparison evidence

The final combined image keeps both 977-pixel-wide pages readable in one visual input. The implementation preserves the source hierarchy and section order: masthead, two-column Hero, one dominant lead judgment, TOP 2/3, cognition archive with three prior judgments, and four watercolor theme libraries.

The paper, ink, informational blue, and terracotta palette match the selected direction. The final Hero headline and observatory illustration now occupy comparable visual weight to the source. The archive card is denser than the mock only where the live judgment is longer; it is clamped to three lines so that dynamic content cannot push the theme library excessively far down the page.

Focused desktop and mobile evidence was captured for interaction and responsive checks. A separate source crop was not required because the exact-width full comparison keeps the Hero, archive, and theme imagery legible at native resolution.

## Required fidelity surfaces

- Fonts and typography: serif display text and sans-serif metadata preserve the newspaper contrast. The lead headline is 48.85px at the 977px reference width, with matching two-line wrapping and weight. Small metadata remains readable without competing with the lead.
- Spacing and layout rhythm: the Hero is 610px high, the same visual band as the source. TOP 2/3 remain compact. The archive was reduced from 461px to 380px after clamping long copy and tightening padding. Four libraries stay in one row at the reference width.
- Colors and tokens: the implementation uses the existing paper, ink, blue, and terracotta project tokens. No gradients, glass effects, or competing accent colors were introduced.
- Image quality and asset fidelity: the observatory, lock, maze, people, sprout, and paper texture are real local raster assets with consistent blue-gray watercolor direction. No CSS art, custom SVG, emoji, or placeholder images are used.
- Copy and content: fixed product copy follows the approved design. Daily issue text, prior judgments, source labels, and library counts are real data. Empty counts use `持续收录`; no counts or personal history are fabricated.
- Icons and controls: the source's decorative clock/document/bookmark details remain optional P3 polish. Core actions use semantic links/buttons with visible focus states.
- Responsiveness and accessibility: 977px and 390px views have no horizontal overflow. The modal is labelled, returns focus to its trigger, keeps 44px mobile action heights, provides descriptive image alt text, and respects reduced motion.

## Interaction evidence

- `进入今日必读` navigated to `/daily/2026-08-08#topic-astra`.
- `生成我的认知剪报` opened the labelled native dialog on desktop and mobile.
- The cognition PNG loaded successfully in the dialog.
- `保存剪报` changed to `已开始保存`; closing the dialog restored `保存剪报` and returned focus to `#cognitionClippingButton`.
- `复制分享文案` changed to `文案已复制` without exposing the fallback textarea.
- Progressive native share appeared when supported; save and copy remain independent fallbacks.
- Browser console warnings/errors checked after desktop and mobile interaction: none.

## Comparison history

### Iteration 1

- [P1] Theme images inherited their HTML `height="506"` instead of respecting the four-column card width, stretching the theme section and making the page 2275px tall.
- Fix: added an explicit responsive image height and retained the intended editorial crop.
- Post-fix evidence: theme images became approximately 196 × 108 at the 977px viewport; page height dropped to 1877px.

### Iteration 2

- [P2] The reference-width Hero headline was visibly smaller than the source and the observatory sat too far outside the right edge.
- [P2] The cognition archive was 461px high because long live copy used four lines plus loose margins.
- [P2] A `模型发布` category repeated the fixed `#模型发布` tag.
- Fixes: increased the desktop headline scale, enlarged and repositioned the observatory, clamped the archive judgment to three lines, tightened archive spacing, and omitted the duplicate fixed tag.
- Post-fix evidence: `/tmp/noisefilter-home-design-qa-comparison-final.png`; final page height 1796px, archive height 380px, and no duplicate tag.

## Findings

No actionable P0, P1, or P2 findings remain.

## Follow-up polish

- [P3] The source uses a decorative paperclip and dotted connector around the cognition card. They were not part of the approved generated-asset list, so the implementation keeps a cleaner paper card rather than faking them with CSS art.
- [P3] Source metadata includes small clock/document/bookmark icons. The implementation keeps equivalent text labels until a matching icon set is selected.
- [P3] The exact issue copy and truthful library counts make the live page slightly taller and less symmetrical than the static mock.

## Implementation checklist

- [x] Selected source visual resolved and opened.
- [x] Browser-rendered desktop implementation captured at the source width.
- [x] Source and implementation compared in one combined image.
- [x] Desktop and 390 × 844 responsive layouts checked.
- [x] Primary navigation, clipping open/close, save, copy, and progressive native share checked.
- [x] Console checked with no warnings or errors.
- [x] All P0/P1/P2 findings fixed and visually re-compared.

final result: passed
