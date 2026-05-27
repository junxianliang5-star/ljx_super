# 小红书牛仔裤爆款抓取与 HTML 趋势报告复用提示词

下面这段可直接复制给 Codex/执行代理使用。把 `<A1_COOKIE>` 和 `<WEB_SESSION_COOKIE>` 替换为当前有效的小红书 cookie。

---

## 任务提示词

请基于当前工作目录执行一次“小红书牛仔裤爆款抓取与 HTML 趋势报告”任务。

### 运行参数

使用以下参数控制本次抓取任务。未明确传参时，必须使用默认值，保持旧流程行为不变。

```text
KEYWORD=牛仔裤
SORT=popular
TIME=any
TOP_N=50
COMMENT_LIMIT=50
REQUEST_INTERVAL_SECONDS=12
```

参数说明：

| 参数 | 默认值 | 说明 |
|---|---:|---|
| `KEYWORD` | `牛仔裤` | 搜索关键词 |
| `SORT` | `popular` | 搜索排序方式 |
| `TIME` | `any` | 发布时间筛选 |
| `TOP_N` | `50` | 最终保留的笔记数量 |
| `COMMENT_LIMIT` | `50` | 每篇最多保留的一级评论数 |
| `REQUEST_INTERVAL_SECONDS` | `12` | 任意两次 `redbook` 请求之间的最小间隔秒数 |

`SORT` 可选值：

```text
general  综合
popular  热度
latest   最新
like     点赞最多
collect  收藏最多
comment  评论最多
```

`TIME` 可选值：

```text
any        不限
day        一天内
week       一周内
half-year  半年内
```

### 目标

- 使用 `redbook` CLI 搜索参数 `KEYWORD` 指定的关键词。
- 使用 `SORT` 指定排序方式，使用 `TIME` 指定发布时间筛选，拉取 `TOP_N` 篇爆款笔记。
- 对每篇笔记抓取一级评论，必须分页抓取到前 `COMMENT_LIMIT` 条；不能只抓 `comments` 默认第一页。
- 请求频率必须保守控制：每次 `redbook` 请求间隔不少于 `REQUEST_INTERVAL_SECONDS` 秒。
- 最终生成一份可直接打开的精美 HTML 报告，并同时保留 JSON 与 Excel 数据底稿。
- 所有输出文件名必须带具体时间戳，例如 `2026-05-19_154618`。

### Cookie

使用手动 cookie，不从 Chrome 读取：

```powershell
$env:REDBOOK_COOKIE_STRING='a1=<A1_COOKIE>;web_session=<WEB_SESSION_COOKIE>'
```

注意：

- cookie 字符串中 `;` 后不要留空格。
- 不要把真实 cookie 写进脚本、报告、Excel 或 JSON 文件。

### 关键执行约束

不要直接从 Python 里调用 `redbook` 或 `redbook.CMD`。

Windows 下 `redbook.CMD` 会把 URL 中的 `&xsec_source=...` 当成命令分隔符，导致 URL 被截断、cookie 参数丢失、评论抓取失败。

必须直接调用 Node CLI 文件：

```text
node C:\Users\Administrator\AppData\Roaming\npm\node_modules\@lucasygu\redbook\dist\cli.js
```

在 Python 中应使用参数数组调用，不要拼接 shell 字符串：

```python
cmd = [
    "node",
    r"C:\Users\Administrator\AppData\Roaming\npm\node_modules\@lucasygu\redbook\dist\cli.js",
    "search",
    keyword,
    "--sort",
    sort,
    "--time",
    time_filter,
    "--page",
    str(page),
    "--json",
    "--cookie-string",
    cookie,
]
```

抓取评论时不要只执行默认第一页：

```python
cmd = [
    "node",
    r"C:\Users\Administrator\AppData\Roaming\npm\node_modules\@lucasygu\redbook\dist\cli.js",
    "comments",
    url,
    "--json",
    "--cookie-string",
    cookie,
]
```

上面命令只会返回默认第一页，通常只有约 10 条一级评论。它只能用于预检接口是否可用，不能作为正式评论底稿。

正式抓取评论必须满足以下任一方式：

方式 A：直接调用底层分页接口，推荐用于控频和断点续跑。

```python
# 伪代码：每页返回约 10 条一级评论；循环 cursor，直到达到 COMMENT_LIMIT 或 has_more=false。
comments = []
cursor = ""
while len(comments) < COMMENT_LIMIT:
    res = client.getComments(note_id, cursor, xsec_token)
    comments.extend(res.get("comments", []))
    if not res.get("has_more"):
        break
    cursor = res.get("cursor", "")
    sleep(REQUEST_INTERVAL_SECONDS)
comments = comments[:COMMENT_LIMIT]
```

方式 B：使用 CLI 的 `--all` 参数后本地截取前 `COMMENT_LIMIT` 条。

```python
cmd = [
    "node",
    r"C:\Users\Administrator\AppData\Roaming\npm\node_modules\@lucasygu\redbook\dist\cli.js",
    "comments",
    url,
    "--all",
    "--json",
    "--cookie-string",
    cookie,
]
comments = returned_comments[:COMMENT_LIMIT]
```

注意：`comments --all` 会连续翻页，CLI 内部没有页间 sleep。若强调防封控，优先使用方式 A，在每个评论分页请求之间显式 sleep，并且每篇达到 `COMMENT_LIMIT` 后立即停止，不要继续抓全量评论。

### 端到端预检

正式长任务前，必须先跑 1 条完整验证：

1. `whoami` 成功，能返回当前账号。
2. `search "<KEYWORD>" --sort <SORT> --time <TIME> --page 1 --json` 能返回笔记。
3. `read <url> --json` 能返回标题、正文、话题标签。
4. `comments <url> --json` 能返回非空一级评论列表。
5. 对同一条预检笔记，如果搜索页或详情页显示评论数明显大于 10，必须验证分页评论能超过默认第一页，例如使用 `comments <url> --all --json` 或底层 `getComments` cursor 循环，确认可获取到第 2 页评论。

只有以上项目都成功，才开始抓取 `TOP_N` 篇。

### 抓取流程

1. 搜索：
   - 执行 `search "<KEYWORD>" --sort <SORT> --time <TIME> --page <n> --json`。
   - 过滤 `model_type == "note"`。
   - 去重 `note_id`。
   - 保留前 `TOP_N` 篇。

2. 详情：
   - 对每篇执行 `read <url> --json`。
   - 保存标题、正文、话题标签、作者、发布时间、笔记类型、图片数量、互动数据。

3. 评论：
   - 不能只执行 `comments <url> --json`，因为默认只抓第一页，通常只有约 10 条。
   - 对每篇必须通过 `cursor` 分页抓取一级评论，直到达到 `COMMENT_LIMIT` 条或 `has_more=false`。
   - 每一页评论请求之间也必须 sleep `REQUEST_INTERVAL_SECONDS` 秒；每篇达到 `COMMENT_LIMIT` 后立即停止。
   - 如果使用 `comments <url> --all --json`，必须明确知道 CLI 会连续翻页、无法页间控频；仅在低风险、小样本或已确认安全时使用。
   - 本地截取前 `COMMENT_LIMIT` 条一级评论。
   - 只统计一级评论，不把二级回复纳入评论标签统计。

4. 控频：
   - 任意两次 `redbook` 请求之间 sleep `REQUEST_INTERVAL_SECONDS` 秒。

5. 中间落盘：
   - 每完成一篇笔记详情和评论，更新 checkpoint。
   - 中断后优先从 checkpoint 恢复，避免重复抓取。

### 输出文件

每次任务必须先创建独立输出目录，不要把中间文件散落在工作区根目录。

输出目录命名规则：

```text
redbook_<keyword>_<sort>_<time>_YYYY-MM-DD_HHMMSS_top<N>_c<COMMENT_LIMIT>/
```

示例：

```text
redbook_牛仔裤_comment_week_2026-05-26_172659_top80_c50/
```

其中：

- `comment` 表示评论排序。
- `week` 表示近一周。
- `top80` 表示保留 80 篇笔记。
- `c50` 表示每篇最多保留 50 条一级评论。

所有正式产物、checkpoint、日志、错误文件、临时验证文件都必须放在该输出目录内。除非用户明确要求，不要在工作区根目录生成 `test_*.json`、`sample_*.json`、`*_stdout.log`、`*_stderr.log` 等散落文件。

目录内文件结构必须尽量固定：

```text
redbook_<keyword>_<sort>_<time>_YYYY-MM-DD_HHMMSS_top<N>_c<COMMENT_LIMIT>/
  00_config.json
  01_search_raw.json
  02_notes_detail_raw.json
  03_comments_paginated_raw.json
  04_normalized.json
  05_analysis.xlsx
  06_report.html
  checkpoint.json
  run.log
  errors.json
```

如确实需要多次重试或补跑，不要覆盖旧成功目录。应在同一任务目录内写入补跑日志，或新建带新时间戳的输出目录，并在 `00_config.json` 中记录来源目录。

最终对外交付以下文件：

```text
03_comments_paginated_raw.json
04_normalized.json
05_analysis.xlsx
06_report.html
```

Excel 至少包含以下 sheet：

```text
notes
comments
topic_stats
pain_stats
comment_tags
keyword_opportunities
```

### 分析口径

互动权重：

```text
engagement = liked + collected + comments + shared
```

内容质量指标：

```text
收藏率 = collected / engagement
评论率 = comments / engagement
分享率 = shared / engagement
```

蓝海关键词判断：

- 出现次数不高，但平均互动或收藏率高。
- 优先从面料、版型、搭配、身材、价格、场景词中提取。
- 输出时必须说明样本数、平均互动、收藏率和机会理由。

评论标签维度：

```text
购买意向
品牌提及
价格敏感度
身材痛点
尺码阻力
面料工艺
搭配场景
情绪正向
情绪负向
```

### HTML 报告要求

最终报告是单文件静态 HTML，内嵌 CSS，可双击打开。

生成 HTML 报告时，必须参考以下固定结构框架：

```text
C:\Users\Administrator\Documents\xhs\小红书分析报告框架.md
```

注意：该框架只用于 `06_report.html` 的结构、视觉、章节、字段口径、分析深度和校验标准；不要用它覆盖本提示词中已经规定的采集流程、评论分页流程、Excel/JSON 底稿、独立任务目录、checkpoint、日志和错误文件规则。

HTML 报告输入必须来自当前任务目录内已经生成的底稿数据：

```text
03_comments_paginated_raw.json
04_normalized.json
05_analysis.xlsx
```

可补充读取：

```text
01_search_raw.json
02_notes_detail_raw.json
checkpoint.json
```

HTML 输出文件固定为当前任务目录内：

```text
06_report.html
```

不要因为参考框架中写了“只输出一个 HTML 到当前目录根部”而改变本流程的任务目录规则。本流程仍然要求所有产物都留在独立任务目录中。

视觉风格：

- 参考“小红书商业数据报告 / 市场情报报告”风格。
- 浅灰背景、白色卡片、深蓝 + 酒红渐变 Hero 区、红色强调色。
- 使用 KPI 卡片、排行榜表格、进度条单元格、标签热力块、评论卡片、机会矩阵视觉卡片、风险提示框。
- 必须内嵌 CSS，不依赖外部 CDN，不引用远程 JS、CSS、图片、字体或图表库。
- 可以使用内嵌 SVG、CSS `conic-gradient`、CSS grid 和纯 CSS 进度条增强图文表现。

HTML 基本结构必须包含：

```html
<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>小红书趋势分析报告</title>
  <style>
    /* 内嵌固定 CSS */
  </style>
</head>
<body>
  <header class="hero">...</header>
  <nav class="toc">...</nav>
  <main class="wrap">
    <section id="summary">...</section>
    <section id="scope">...</section>
    <section id="interaction">...</section>
    <section id="keywords">...</section>
    <section id="pain-points">...</section>
    <section id="top-posts">...</section>
    <section id="comments">...</section>
    <section id="audience">...</section>
    <section id="opportunity">...</section>
    <section id="templates">...</section>
    <section id="plan">...</section>
    <section id="risk">...</section>
    <section id="appendix">...</section>
  </main>
</body>
</html>
```

报告必须严格包含以下 13 个章节，顺序不得改变，一级标题文案不得改写：

| 序号 | section id | 一级标题 |
|---|---|---|
| 一 | `summary` | 结论总览 |
| 二 | `scope` | 数据口径与样本差异 |
| 三 | `interaction` | 内容形态与互动结构 |
| 四 | `keywords` | 蓝海关键词与趋势维度 |
| 五 | `pain-points` | 痛点热力与选品策略 |
| 六 | `top-posts` | 爆文与高价值内容拆解 |
| 七 | `comments` | 评论区转化洞察 |
| 八 | `audience` | 人群、地域与发布线索 |
| 九 | `opportunity` | 机会优先级矩阵 |
| 十 | `templates` | 可复用标题公式与内容模板 |
| 十一 | `plan` | 30 天执行计划 |
| 十二 | `risk` | 运营风险与检查清单 |
| 附录 | `appendix` | 原始趋势结论与监控建议 |

尽量使用并保持以下固定 class 命名体系，不要每次重新设计一套 class：

```text
wrap
hero
pillbar
toc
kpi-grid
kpi
callouts
grid-2
grid-3
table-wrap
bar-cell
post-grid
post
tag
warning
formula
comment-card
section-note
risk-card
visual-row
visual-card
chart-card
donut-card
donut
legend
heatmap
heat-block
opp-grid
opp-card
mini
```

必须优先使用以下内嵌可视化组件，图表必须基于 `04_normalized.json`、`05_analysis.xlsx` 或运行时内存统计结果生成，不得凭空绘制：

| 组件 | 推荐 class | 放置章节 | 数据来源 |
|---|---|---|---|
| 互动构成环形图 | `visual-card donut-card donut legend` | 结论总览；内容形态与互动结构 | 点赞、收藏、评论、分享汇总 |
| 内容类型平均互动柱状图 | `visual-card chart-card` | 结论总览；内容形态与互动结构 | `content_type_stats` 或 notes 聚合 |
| 蓝海潜力 Top8/Top10 柱状图 | `visual-card chart-card` | 蓝海关键词与趋势维度 | `keyword_opportunities` / `topic_stats` |
| 痛点热力块 | `visual-card heatmap heat-block` | 痛点热力与选品策略 | `pain_stats` |
| 评论地域 Top10/Top12 柱状图 | `visual-card chart-card` | 人群、地域与发布线索 | comments 的 `ip_location` |
| 机会优先级视觉卡片 | `opp-grid opp-card` | 机会优先级矩阵 | `keyword_opportunities` + 评论痛点 |

图表实现规则：

- 图表必须保留对应明细表格，图表用于快速理解，表格用于精确复核。
- 图表数值必须与表格一致；百分比保留 1 位小数，互动数使用千分位。
- 如果图表数据为空，显示“暂无可视化数据”，不得绘制假图。
- 图表标签不得出现由空值转义导致的异常文本，例如 `390未提供`。

报告生成时必须在内存中整理稳定字段口径，不要随意从原始数据拼接 HTML。建议至少整理以下数据块，但不要额外落盘为新的 `analysis.json`：

```text
report_meta
overview
summary_insights
scope_notes
content_type_stats
interaction_breakdown
dynamic_dimensions
blue_ocean_keywords
pain_points
selection_strategies
top_posts
comment_analysis
audience
opportunity_matrix
keyword_opportunities
title_formulas
content_templates
comment_guides
thirty_day_plan
risk_checklist
appendix
```

各章节内容要求：

1. 结论总览：
   - 包含 KPI 卡片、互动构成图、内容类型平均互动图和 3-6 条核心结论。
   - 每条结论必须遵循“结论 + 数据支撑 + 业务意义”，不能泛泛而谈。

2. 数据口径与样本差异：
   - 说明搜索关键词、排序方式、时间筛选、笔记数量、评论数量、一级评论口径、采集时间、是否包含二级评论。
   - 明确说明评论数为接口可见一级评论，不等同于页面展示总评论数。

3. 内容形态与互动结构：
   - 按笔记类型统计篇数、平均互动、中位互动、收藏率、评论率、分享率。
   - 如缺少稳定类型字段，必须说明“当前数据源未提供稳定笔记类型”，不得编造。

4. 蓝海关键词与趋势维度：
   - 输出综合蓝海词 Top10。
   - 按服饰类动态维度拆解，至少覆盖版型、面料、身材、场景、风格、价格、品牌中有数据支撑的维度。
   - 蓝海关键词必须说明频次、平均互动、收藏占比、评论占比、竞争度、蓝海潜力和机会理由。

5. 痛点热力与选品策略：
   - 基于标题、正文、标签和一级评论提取痛点。
   - 输出提及数、提及率、互动权重、代表表达和选品策略。
   - 评论为空时不得输出评论痛点结论。

6. 爆文与高价值内容拆解：
   - 输出高互动 Top12、高收藏 Top10、高评论 Top10。
   - 每篇展示标题、作者、类型、点赞、收藏、评论、分享、总互动、收藏率、评论率、核心标签和爆点。
   - 不得凭空描述封面画面；无法识别封面时只基于标题、正文、标签和笔记类型分析。

7. 评论区转化洞察：
   - 必须基于 `03_comments_paginated_raw.json` 或由其生成的 comments sheet。
   - 输出评论标签 Top20、高赞评论样本、用户需求、品牌认知、转化阻力、产品优化建议和内容优化建议。
   - 禁止把二级评论混入一级评论统计，除非任务明确要求。

8. 人群、地域与发布线索：
   - 输出评论地域 Top12、作者集中度、图片数量分布、发布时间提示分布。
   - 缺失字段必须说明缺失，不能编造地域、作者或发布时间。

9. 机会优先级矩阵：
   - 输出机会方向、定位、数据依据、流量潜力、转化潜力、执行关键。
   - 机会优先级必须结合关键词、互动、收藏率、评论痛点和转化阻力。

10. 可复用标题公式与内容模板：
   - 输出标题公式、适用人群、对应痛点、示例标题和内容结构。
   - 模板必须围绕当前数据中的真实高频词和痛点动态生成。

11. 30 天执行计划：
   - 按 4 周输出内容任务、目标、关键指标。
   - 计划必须能落地到小红书选题、评论承接、素材拍摄和复盘。

12. 运营风险与检查清单：
   - 覆盖数据风险、采集风险、内容风险、商品风险、评论承接风险。
   - 必须包含“出现验证码/限流立即暂停采集”的预警。

13. 原始趋势结论与监控建议：
   - 输出原始趋势结论、关键词监控池、每日 SOP、内容流水线、看板指标和预警规则。
   - 所有趋势结论必须带数据支撑，不能编造增长或变化。

固定计算口径：

```text
engagement = liked + collected + comments + shared
collect_rate = collected / engagement
comment_rate = comments / engagement
share_rate = shared / engagement
```

如果 `engagement = 0`，对应比例记为 0。

固定排序规则：

- 高互动笔记：`engagement` 降序；并列时按 `liked` 降序，再按 `note_id` 字典序。
- 高收藏笔记：`collect_rate` 降序；并列时按 `collected`、`engagement` 降序。
- 高评论笔记：`comment_rate` 降序；并列时按 `comments`、`engagement` 降序。
- 蓝海关键词：`blue_ocean_score` 降序；并列时按 `avg_engagement`、`sample_count` 降序，再按关键词字典序。
- 痛点标签：`count` 降序；并列时按 `engagement_weight` 降序，再按标签字典序。
- 评论标签：`count` 降序；并列时按代表评论点赞数降序，再按标签字典序。

蓝海潜力分建议：

```text
blue_ocean_score =
  avg_engagement_normalized * 0.4
  + collect_rate_normalized * 0.3
  + comment_rate_normalized * 0.1
  + low_competition_score * 0.2
```

竞争度建议：

| 样本数 | 竞争度 |
|---:|---|
| 1-2 | 低 |
| 3-5 | 中 |
| >5 | 高 |

禁止行为：

- 禁止每次重新设计 HTML 风格。
- 禁止改变固定章节顺序。
- 禁止修改一级标题文案。
- 禁止凭空编造封面画面。
- 禁止凭空编造地域、发布时间、作者信息。
- 禁止把二级评论混入一级评论统计。
- 禁止在评论数为 0 时输出评论洞察结论。
- 禁止把真实 Cookie 写入 HTML、JSON、Excel。
- 禁止用失败批次覆盖成功批次。
- 禁止在校验失败时把文件称为最终报告。
- 禁止在服饰类报告中混入美妆、食品、数码等其他品类的分析维度。
- 禁止在原始趋势结论中编造数据或趋势方向。
- 禁止为了“图文并茂”引用远程封面图、远程 JS、远程 CSS 或外部图表库。
- 禁止绘制与表格数据不一致的图表。

### 最终校验

生成最终报告前必须校验：

```text
notes == TOP_N
comments > 0
每篇 comment_count_fetched <= COMMENT_LIMIT
如果原笔记 comment_count >= COMMENT_LIMIT，则 comment_count_fetched 应尽量等于 COMMENT_LIMIT；除非接口返回 has_more=false 或被权限/风控限制。
若大批量笔记 comment_count_fetched 集中等于 10，说明只抓了默认第一页，校验必须失败，不能生成最终报告。
Excel 可以打开
HTML 文件名为 `06_report.html`
HTML 包含 13 个固定 section：summary、scope、interaction、keywords、pain-points、top-posts、comments、audience、opportunity、templates、plan、risk、appendix
HTML 包含固定章节标题：“蓝海关键词与趋势维度”“评论区转化洞察”“机会优先级矩阵”“30 天执行计划”“运营风险与检查清单”
HTML 包含关键可视化 class：visual-card、donut、heatmap、opp-grid
HTML 不包含真实 Cookie、`a1=`、`web_session=`
HTML 不引用远程 JS、CSS、图片、CDN 或外部图表库
HTML 图表数值必须与对应表格一致
HTML 所有结论必须能在底稿数据中找到支撑
```

如果校验失败：

- 不要把文件称为最终报告。
- 输出错误原因。
- 保留 checkpoint 和错误日志。
- 修复后重新生成带新时间戳的最终产物，或在同一任务目录下生成清晰命名的 `repair_YYYY-MM-DD_HHMMSS.log`。
- 不要用失败批次覆盖成功批次。

### 重要避坑

1. 不要通过 `redbook.CMD` 调用 CLI。
2. 不要把带 `&` 的 URL 拼成 shell 字符串执行。
3. 不要让 CLI 回退到 Chrome cookie 读取。
4. 不要在评论为 0 的情况下生成最终报告。
5. 不要用失败批次覆盖成功批次。
6. 使用 `like`、`collect`、`comment` 排序前，确认当前 `redbook` 已应用 `sort_type` 补丁；否则 CLI 可能不识别这些排序参数。
7. 不要把“本地截取前 50 条”误写成“已经抓到 50 条”。必须先分页抓到足够多的一级评论，再截取。
8. 如果 Excel 中大量笔记的 `comment_count_fetched` 都是 10，而搜索页 `comment_count` 明显大于 10，说明评论分页失败或没有启用分页，必须返工。

---

## 可选增强

如果需要每篇抓多页评论，而不是默认第一页：

- `redbook comments` 当前有 `--all` 参数，但没有 `--comment-pages` 参数。
- `--comment-pages` 只属于 `analyze-viral` 和 `viral-template`。
- 要实现“每篇抓前 50 条评论”，推荐直接调用底层 `client.getComments(noteId, cursor, xsecToken)` 循环分页，并在每一页之间 sleep。
- 也可以使用 `comments --all` 后本地截取前 50 条，但它会连续翻页，不适合强调防封控的长任务。

推荐稳妥默认：

```text
底层 getComments cursor 分页 + 页间 sleep + 达到 COMMENT_LIMIT 即停止
```
