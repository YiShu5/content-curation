# 历史 topic_id 审计（2026-08-01）

审计对象为线上 `/daily` 可见的 14 期已发布简报（2026-07-13 至
2026-07-31），共 42 条最终入选判断。审计只读取渲染后的稳定日期、卡片
`topic_id`、标题、事件摘要和公开依据链接；本地没有生产 JSON，因此没有对
服务器快照做任何写入。

## 结果

- 42 条入选判断均有 `topic_id`，可见记录中缺失数为 0。
- 8 个 `topic_id` 已经跨日期稳定复用：
  `topic-2b31e5040cd9`、`topic-c7dd00fb22f1`、
  `topic-5baddcdfddd2`、`topic-4f87af667aa6`、
  `topic-72097f626dd8`、`topic-90851a797dd0`、
  `topic-45da52ae09b4`、`topic-c4dec08c6d95`。
- “OpenAI 智能体入侵 Hugging Face”这一明确事件曾因采用不同报道链接而产生
  5 个不同 `topic_id`。其中 2026-07-25 与 2026-07-26 使用同一 IT 之家原文，
  2026-07-26 与 2026-07-27 使用同一 The Decoder 原文；其余记录的事件摘要均
  明确指向同一次 OpenAI 安全测试、沙盒突破和 Hugging Face 入侵事件。
- 该事件的 6 条记录已在 `config/topic-overrides.json` 人工确认到同一
  canonical topic。除此之外没有仅凭相似标题建立关联。

## 约束

- 稳定键采用 `<issue_date>:<topic_id>`，不依赖列表下标。
- override 只作用于展示与时间线聚合，不回写已发布 JSON。
- 新内容先查 `config/topic-identities.json` 中人工确认的“精确规范化主来源 URL →
  canonical topic”归属；只有当前主来源本身命中且配置无冲突时才复用 canonical ID。
  未命中时才使用规范化主来源 URL 的确定性哈希并保持独立。外部数据携带的
  `canonical_topic_id` 始终忽略，不让模型或远程资讯源指定事件身份。
- 后续若发现新的跨 ID 重复事件，必须人工核对事件事实与依据后再增加映射。
  无法确认时保持独立。
