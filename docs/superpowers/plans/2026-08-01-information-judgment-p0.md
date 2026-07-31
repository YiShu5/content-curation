# 信息判断产品 P0 实施计划

> 分支：`codex/information-judgment-p0`  
> 基线：`origin/master@940f1ce`  
> 策略：保留 Flask/Jinja 与 JSON 真相源，测试先行，旧数据零迁移。

## Task 1：建立判断展示模型与兼容契约

**文件**

- 新建 `blog/judgment.py`
- 新建 `blog/test_judgment.py`
- 修改 `blog/daily_issues.py`
- 修改 `blog/topic_drafts.py`
- 修改 `blog/today_signal.py`
- 修改 `blog/test_daily_issues.py`
- 修改 `blog/test_topic_drafts.py`

**步骤**

1. 先写失败测试，覆盖旧字段语义映射、保守核验状态、来源类型、真实计数与同 `topic_id` 时间线。
2. 实现纯函数展示层，不修改输入快照。
3. 为主题加入可选 `affected_roles`、`verification_status`，为来源加入可选作者/类型/收录/复核字段；空字段继续省略，保持逐字节 round-trip 契约。
4. 更新新草稿提示词和归一化，仅接受允许的角色与核验状态；不为历史数据猜测。
5. 运行 `test_judgment.py`、`test_daily_issues.py`、`test_topic_drafts.py`、`test_today_signal.py`。

## Task 2：首页、导航与每日判断层级

**文件**

- 修改 `blog/app.py`
- 修改 `blog/templates/base.html`
- 修改 `blog/templates/index.html`
- 修改 `blog/templates/_daily_brief.html`
- 修改 `blog/templates/_daily_topic_card.html`
- 修改 `blog/templates/daily_archive.html`
- 修改 `blog/static/css/daily.css`
- 修改 `blog/static/css/theme-tokens.css`
- 修改 `blog/test_daily_templates.py`
- 修改 `blog/test_daily_routes.py`

**步骤**

1. 先写模板/路由失败测试：产品 Hero、动态 CTA、导航命名与 active 状态、五段式判断文案、真实指标。
2. 在 `_issue_view` 注入判断展示模型，不改已发布快照。
3. 首页添加短 Hero；简报区改成「变化 / 影响 / 争议 / 未知 / 依据」，保留 1+2 卡片和不凑数逻辑。
4. 导航改为「每日 3 条 / 深度精选 / 问降噪」，增加 `aria-current`；移动端不再隐藏中间入口。
5. 样式只在现有令牌层和 `daily.css` 增量调整，修复主卡巨大空白。
6. 运行 daily 模板与路由测试。

## Task 3：话题时间线

**文件**

- 修改 `blog/app.py`
- 新建 `blog/templates/topic_timeline.html`
- 修改 `blog/templates/_daily_topic_card.html`
- 修改 `blog/static/css/daily.css`
- 新建/修改 `blog/test_daily_routes.py`

**步骤**

1. 写失败测试：存在话题返回 200、未知话题 404、按日期倒序、只关联完全相同 `topic_id`。
2. 增加 `/topic/<topic_id>` 路由和时间线模板。
3. 每张判断卡添加「查看话题时间线」，即使只有一次记录也诚实呈现。
4. 运行判断与 daily 路由测试。

## Task 4：问降噪与可追溯引用

**文件**

- 修改 `blog/today_signal.py`
- 修改 `blog/app.py`
- 修改 `blog/templates/search.html`
- 修改 `blog/static/css/style.css`
- 新建 `blog/test_search_routes.py`

**步骤**

1. 写失败测试：空搜索页价值文案与示例、普通检索结果、问答引用映射、问答失败降级。
2. 保留 `answer_query()` 兼容入口，新增结构化回答返回值，包含库内与资讯引用的编号、标题、URL、来源和日期。
3. 搜索页显示「一句话找回你需要的内容」、可点击示例、结果数与真实引用清单。
4. 不把检索结果伪装成回答；AI 回答存在时明确标注事实来源。
5. 运行搜索与 today_signal 测试。

## Task 5：基础体验、SEO 与既有测试维护

**文件**

- 修改 `blog/app.py`
- 修改 `blog/templates/base.html`
- 新建 `blog/templates/404.html`
- 修改 `blog/templates/detail.html`
- 修改 `blog/static/css/theme-tokens.css`
- 修改 `blog/test_app_routes.py`
- 修改 `blog/test_product_schema.py`

**步骤**

1. 写失败测试：自定义 404、默认 meta description、外链安全属性。
2. 增加轻量 404、默认 SEO/OG、清晰焦点态和安全外链。
3. 修正基线中已过期的 `SCORE_DIMENSIONS` 精确相等断言：和 Node 测试一致，只投影 `key/label/max`，同时保留 rubric 断言。
4. 运行所有 `blog/test_*.py` 与 `scripts/test-*.mjs`。

## Task 6：视觉验收与交付

1. 启动本地 Flask 5055，注入测试期刊数据但不提交生成物。
2. 桌面与 390px 移动端各验收一次：首页、每日归档、话题时间线、搜索、详情、404。
3. 检查控制台错误、横向溢出、图片 alt、`target=_blank` 安全属性、布局偏移和键盘焦点。
4. 对改动目标运行 Impeccable detector；只修复与本次相关的问题，再确认一次。
5. `git diff --check`、全量测试、新分支状态检查，整理提交和上线说明。

