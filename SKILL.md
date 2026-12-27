---
name: deepseek-search
slug: deepseek-search
displayName: DeepSeek Search
version: 1.0.0
summary: DeepSeek 官方 Search/Fetch API 技能：网页搜索（带 rerank/authority 评分与长摘要）、以文搜图、以图搜图与网页正文转 Markdown。
description: DeepSeek 官方搜索引擎（Search/Fetch API），为 agent 与 harness 提供联网检索能力。触发词「deepseek搜索」「ds搜索」「ds-search」「ds search」「dp搜索」「ds搜图」。给关键词返回带 rerank 相关性评分与 authority 权威度的网页结果（可直接喂模型），支持文本搜索、以文搜图（text_to_image）与以图搜图（image_to_image，支持图 URL/本地图/区域裁剪），也能把任意 URL 抓成 Markdown 正文。国内直连免代理，技能内不含任何密钥（Key 走环境变量 DEEPSEEK_API_KEY 或 ~/.config/deepseek/api_key），按次计费约 5 元/1000 次成功请求——同一问题不要循环重复调用。
when_to_use: 用户或上层 harness 说「deepseek搜索」「ds搜索」「ds-search」「ds search」「dp搜索」「dp fetch」「ds搜图」「用 deepseek 搜一下」时；agent 需要联网检索、需要结构化搜索结果（JSON）、需要正文抓取、需要以文搜图或以图搜图时；以及任何需要带评分与发布时间的中文网页检索场景。
license: MIT
homepage: https://github.com/firewelly/deepseek-search
tags: [deepseek, search, web-search, fetch, image-search]
metadata:
  endpoint: https://api.deepseek.com
  docs: https://api-docs.deepseek.com/zh-cn/guides/search/
  verified: 2026-12-27
---

# DeepSeek 搜索 / 抓取（ds-search）

> 触发词：`deepseek搜索` · `ds搜索` · `ds-search` · `ds search` · `dp搜索` · `ds搜图`（旧别名）

## 概述

DeepSeek 自研搜索引擎对外提供的两个**独立 REST 接口**（与聊天模型无关、单独按次计费）：

| 接口 | 端点 | 作用 |
|------|------|------|
| Search | `POST https://api.deepseek.com/v1/tools/search` | 文本搜索 / 以文搜图 / 以图搜图；结果带相关性重排评分与权威度评分 |
| Fetch | `POST https://api.deepseek.com/v1/tools/fetch` | 抓取网页，正文转 Markdown |

**2026-12-25 起 Search 支持图片搜索**（`type` 字段区分）：

| `type` | 用途 | 返回 |
|--------|------|------|
| `text`（默认） | 文本搜索 | 网页结果（标题/链接/摘要/评分） |
| `text_to_image` | 以文搜图 | 图片 + 文字结果 |
| `image_to_image` | 以图搜图（可带辅助 query、可裁剪区域） | 图片 + 文字结果 |

**给关键词出一页结果**（标题 / 链接 / 站点 / 日期 / 摘要，默认 10 条按相关性排序）：

```bash
scripts/dp_search.py search "北京 周末 去哪儿玩" --brief
```

## Agent / Harness 集成

本技能就是供 agent 直接 shell 调用的检索后端，**无状态、无服务、无守护进程**。

**入口**（技能目录随 OneDrive 同步到各设备，路径按平台取其一）：

| 平台 | 路径 |
|------|------|
| macOS / Linux | `~/.agents/skills/deepseek-search/scripts/dp_search.py` |
| Windows | `%USERPROFILE%\.agents\skills\deepseek-search\scripts\dp_search.py` |

**机器可读契约**（推荐 harness 用这条）：

```bash
python3 ~/.agents/skills/deepseek-search/scripts/dp_search.py \
  search "关键词" --count 10 --brief --format json
```

```json
{"type": "text", "queries": ["关键词"], "count": 2, "dropped_by_filter": 0,
 "results": [{"title": "…", "url": "…", "snippet": "…", "summary": "…",
              "date": "2026-10-16T16:00:00+08:00", "authority": 4,
              "rerank_score": 2.66, "site_name": "…", "_queries": ["关键词"]}]}
```

- 图片搜索（`text_to_image` / `image_to_image`）的 `results[]` 额外含 `image` 对象，`need_content=true` 时 `content` 是图文分段数组（见下文）。
- 退出码：`0` 正常（**空结果也为 0**，看 `count`/`results` 是否为空）；`1` 参数错误或全部请求失败。
- 错误只走 stderr，stdout 永远是纯结果（JSON 模式可安全 `json.loads`）。
- 依赖：`requests` 可选——缺失时自动退回 Python 标准库 `urllib`（已实测），因此**任何有 python3 的机器都能直接用**，无需 pip。

**凭据（技能内不含任何 Key）**：按下面顺序取用，都没有则以退出码 1 报错并给出设置指引。

```bash
export DEEPSEEK_API_KEY=sk-xxxxxxxx                                  # ① 环境变量（推荐给 harness）
echo 'sk-xxxxxxxx' > ~/.config/deepseek/api_key && chmod 600 ~/.config/deepseek/api_key   # ② 配置文件
python3 …/dp_search.py search "关键词" --api-key sk-xxxxxxxx          # ③ 单次传入（会留在 shell history，慎用）
```

Windows 的配置文件位置是 `%APPDATA%\deepseek\api_key`。Key 申领：`https://platform.deepseek.com/api_keys`。
上层若要给 agent 注入能力，只需在它的环境里设 `DEEPSEEK_API_KEY`，技能文件本身无需改动。

**调用纪律**（控费与稳定性）：

1. 一个信息需求 = **1 次** search 调用；不要为同义改写反复搜（每次 ¥0.005 且触发限速）。
2. 需要多角度时用**一次多 query 合并**（`search "A" "B"`，脚本去重后统一排序），而不是开循环；图片搜索不支持多 query 合并。
3. 摘要不够再 `fetch` 指定 URL 取全文，别用 `--need-content` 一次拉全部正文。
4. 拿到空结果先放宽过滤（去掉 `site:`/`lang:`/时间窗），不要盲目重试。
5. 402（余额不足）/ 401（Key 失效）/ 400（内容审核 `Content Exists Risk`）不要重试，直接向上层报错。
6. 上层若需降级：`tavily`（英文/全球，需代理）→ `baidu-search`（免费中文）。

## 快速开始

```bash
S=scripts/dp_search.py

# 基础检索（默认 10 条：标题 + URL + 长摘要）
$S search "DeepSeek V4.1 Flash"

# 短摘要结果页（100~200 字/条，最省 token，适合直接展示给人）
$S search "北京 周末 去哪儿玩" --brief --count 10
$S search "北京 周末 去哪儿玩" --brief --json --save /tmp/serp.json   # 结果落盘给脚本用

# 只看优质结果（rerank_score ≥ 1.5），按发布时间倒序，输出可引用 Markdown
$S search "DeepSeek V4.1 Flash" --min-score 1.5 --sort date --format markdown

# 语法糖代替手写搜索语法 + 权威站点过滤
$S search "多智能体框架 评测" --site github.com --lang zh --after 2026-01-01 --min-authority 2

# 多 query 合并去重（每个 query 各计费一次，结果按 URL 去重、按分数排序）
$S search "DeepSeek Search API" "DeepSeek 网页搜索 抓取 API" --count 8 --max-results 10

# 以文搜图
$S search --type text_to_image "白色陶瓷马克杯 简约" --count 5 --brief

# 以图搜图（URL 或本地文件均可；--image-region 只搜裁剪区域）
$S search --type image_to_image --image-url "https://example.com/photo.jpg" "同款杯子" --count 5
$S search --type image_to_image --image-file ./photo.jpg --image-region 0.1,0.2,0.9,0.8 --brief

# 抓取正文（--clean 去掉 \# \| \: 等反斜杠转义；多个 URL 可批量抓）
$S fetch "https://api-docs.deepseek.com/zh-cn/guides/search/" --clean
$S fetch URL1 URL2 --clean --save /tmp/pages/     # 多 URL → 目录，逐页 NN-slug.md

# 结果落盘 / 原始 JSON（供脚本管道）
$S search "query" --save /tmp/hits.json
$S search "query" --json
$S fetch "https://..." --json
```

**推荐工作流**：`search`（默认不带正文）拿标题与 summary 筛选 → 对选中 URL 逐条 `fetch` 取全文 → 用 `--format markdown` 的编号结果写引用。比一次性 `--need-content` 拉全部正文更精准、响应更小。

## Search 参数

| 参数 | 必填 | 说明 |
|------|------|------|
| `query` | text / text_to_image ✅ | 搜索词，**1~10000 个 Unicode 字符**，不能全为空白；`text` 可给多个（多个位置参数，各自计费）；`text_to_image` 给 1 个；`image_to_image` 可选 1 个辅助 query |
| `type` | | `text`（默认）/ `text_to_image` / `image_to_image` |
| `image` | `image_to_image` ✅ | 查询图片，`url` 与 `base64` **必须且只能给一个**（脚本用 `--image-url` / `--image-file` / `--image-base64` 对应）；整个对象**只有 `image_to_image` 接受**，其它类型传了返回 400 |
| `image.region` | | 相对坐标 `[0,1]`：`x_min,y_min` 默认 0，`x_max,y_max` 默认 1，要求 `x_max>x_min`、`y_max>y_min` |
| `count` | | 每个 query 返回条数，1~50，默认 10 |
| `ori_question` | | 触发搜索的用户原始问题，1~10000 个字符（query 是改写后的），辅助意图理解；传 null 视为未提供 |
| `localization` | | IP 地址，用于结果本地化 |
| `need_content` | | 是否返回正文 `content`（文本为字符串、图片搜索为图文分段数组），默认 false |

**图片输入限制**：JPEG / PNG / GIF（取首帧）/ WebP；单张 ≤32 MiB（解码后）；单边 10~8192 像素；`image.url` ≤8192 字符；请求体 ≤48 MiB。

### 本地增强参数（脚本侧处理，不发给接口）

| 参数 | 作用 |
|------|------|
| `--min-score F` | 只保留 `rerank_score ≥ F`；官方口径 ≥1.5 为优质，默认 0 不过滤 |
| `--min-authority N` | 只保留 `authority ≥ N` 的站点；**设了门槛后 -1（未知）视为不达标** |
| `--sort relevance\|authority\|date` | 排序，默认 relevance（分数降序，同分看权威度） |
| `--max-results N` | 合并去重后总条数上限，0 不限 |
| `--no-dedupe` | 关闭去重（文本按去掉 `#1` 锚点后的 URL；图片结果按 `url + 图片地址`） |
| `--brief` | **只显示 100~200 字短摘要**，观感最接近传统搜索引擎结果页；不加则给 600~800 字长摘要（更适合直接喂模型） |
| `--image-url URL` | `image_to_image` 查询图片 URL（http/https，≤8192 字符，不含用户名密码） |
| `--image-file PATH` | `image_to_image` 查询图片本地文件（自动校验格式/大小并转纯 Base64） |
| `--image-base64 B64` | `image_to_image` 查询图片纯 Base64（不带 `data:` 前缀） |
| `--image-region x0,y0,x1,y1` | `image_to_image` 只搜索指定区域（相对坐标 0~1） |
| `--site` / `--lang` / `--after` / `--before` | 语法糖，自动追加 `site:` `lang:` `after:` `before:` 到 query（仅 text 搜索生效） |
| `--format text\|markdown\|json` | 输出格式；`--json` 为旧别名 |
| `--save PATH` | 另存 JSON（含 `type` / `queries` / `dropped_by_filter` / `results`） |
| `--max-chars N` | 摘要/正文截断长度，默认 800，0 不截断 |

## 搜索语法（可组合，仅 `text` 搜索）

```
site:github.com          限定站点        -site:csdn.net          排除站点
"精确短语"               精确匹配        -"排除短语"             排除短语
-关键词                  排除关键词      lang:zh,en              语言过滤
after:2025-01-01        起始时间        before:2026-06-01       截止时间
```

组合示例：`"DeepSeek 模型" site:github.com OR site:huggingface.co lang:zh after:2025`
多站点必须写成 `site:a OR site:b`（空格 + `OR`），不要并列 `site:a site:b`。

## Search 响应字段

顶层：`{"type": "text"|"text_to_image"|"image_to_image", "results": [...]}`（`type` 回显请求类型）。

`results[]`：

| 字段 | 说明 |
|------|------|
| `rerank_score` | 相关性重排分 0~3，**≥1.5 视为优质结果**，可据此排序/筛除 |
| `title` / `url` | 标题与链接（url 常带 `#1` 锚点，脚本去重时归一化；图片搜索时 `url` 是来源页链接） |
| `snippet` | 短摘要（100~200 字符） |
| `summary` | 长摘要（600~800 字符），**适合直接喂给模型** |
| `content` | 正文：文本搜索为字符串；图片搜索为图文分段数组（每项 `{"type":"text","text":…}` 或 `{"type":"image","img_url":…,"img_alt":…}`）；`need_content=false` 时文本为空串、图片为空数组 |
| `site_name` / `site_icon` | 站点名 / 站点图标，缺失为 null |
| `date` | 发布时间，**东八区 RFC 3339（`+08:00`）**，缺失为 null |
| `authority` | 站点权威度 -1~4（-1 = 未知，≥3 高权威） |
| `image` | **仅图片搜索返回**：`originurl`（原图地址，可能缺失/不保证可访问）、`image_alt`、`url`（原图临时链接，可 null）、`thumbnail_url`（缩略图临时链接，可 null） |

**图片外链**：`image.url` / `image.thumbnail_url` 可直接用于 `<img>`，访问不需 API Key、不计费；**有效期 7 天**，过期返回 410、无效/被改返回 404，重新搜索即可刷新；链接格式不属于接口约定，当不透明字符串原样使用。

## Fetch

请求体只有 `url`（1~8192 字符，http/https，含 host，不带用户名密码）。响应只有两个字段：

```json
{"title": "页面标题", "content": "# 页面标题\n\nMarkdown 正文…"}
```

- 支持一次传多个 URL（脚本逐个调用）；单个失败不中断其余，最后把错误汇总到 stderr 并以退出码 1 结束。
- `--clean` 还原反斜杠转义（`\#`→`#`、`\|`→`|`、`\:`→`:` 等）；表格类页面转出来的列对齐仍可能散乱，重要表格建议回源站看。
- `--save`：单 URL 且路径不是目录 → 写单文件；多 URL 或路径是目录 → 建目录写 `NN-slug.md`。
- Fetch 结果受目标站点可用性与反爬策略影响；404 = URL 不可用 / 被拦截 / 内容类型不支持 / 无可提取正文。

## 计费与限速（重要）

- **按次计费**：Search（**文本与图片同价**）与 Fetch 均为 **每 1,000 次成功请求 5 元**（约 ¥0.005/次），与返回内容量/条数无关；仅 HTTP 200 且 `results` 非空（Fetch 需返回正文）才计费，失败/超时/图片搜索在发起前失败均不计费。
- **多 query 成倍计费**：脚本在 stderr 打印「N 次调用 ≈ ¥X」，据此自检。
- **模型经服务端工具执行的搜索不计搜索费**（只计 Token）：联网工具、Responses API 的 `web_search`、Claude Code 的 Web Search、DeepSeek Harness 里「网页搜索提供方 = DeepSeek 服务端搜索/自动」。本技能走原始 REST API，属客户端直接调用，**按次计费**。
- **限速**：Search（文本 + 图片搜索共用）QPS 100、Fetch QPS 25（按账号独立）；对目标域名另有限速，超限返回 429。
- 因此**不要**为同一个信息需求反复变换关键词大量重试；无结果的 query 不计费，但也别滥用。

## Key 与网络

- **技能内不保存任何密钥**（历史版本曾内嵌，已于 2026-11-06 移除；`scripts/` 下也无 `__pycache__` 残留）。
- Key 解析顺序：`--api-key` > 环境变量 `DEEPSEEK_API_KEY` > 配置文件 `~/.config/deepseek/api_key`（Windows `%APPDATA%\deepseek\api_key`，取首个非注释行）> 报错退出并给出设置指引。
- `api.deepseek.com` **国内可直连，无需代理**；如需代理，设 `HTTPS_PROXY` 环境变量即可（requests 与 urllib 两条路径都识别）。
- 依赖：**无强制依赖**。有 `requests` 就用它，没有则自动退回标准库 `urllib`（两条路径均实测通过）。脚本对 408/429/5xx 自动重试 2 次，其余 4xx 直接报错不重试。

## 常见错误

| 码 | 含义 | 处置 |
|----|------|------|
| 400 | 请求不合法（query 长度 / url 格式 / 图片格式或获取失败）；图片/输入未过内容审核时 message 为 `Content Exists Risk` | 修参数，勿重试 |
| 401 | API Key 缺失或无效 | 换 Key |
| 402 | **余额不足**，需充值 | 充值 |
| 403 | 被安全策略拒绝（历史口径） | 勿重试 |
| 404 | 图片临时链接无效/被改；Fetch：URL 不可用 / 被拦截 / 不支持的内容类型 / 无正文 | 换 URL / 重新搜索 |
| 408 / 429 | 超时 / 限速 | 等待后重试（脚本已自动重试 2 次） |
| 410 | 图片临时链接过期（7 天） | 重新搜索获取新链接 |
| 413 | 请求体过大（图片搜索上限 48 MiB） | 勿重试 |
| 500 / 504 | 服务端错误 / 下游超时 | 可重试 |
| 503 | 图片预处理服务繁忙 | 稍后重试 |

## 与其他搜索技能的选择

- **tavily**：全球源/英文好，但必须走代理
- **baidu-search**：免费，中文网页结果
- **deepseek-search（本技能）**：中文质量好、带相关性/权威度评分与可直接喂模型的长摘要、国内直连、正文一键转 Markdown、**支持以文搜图/以图搜图**；付费但单价极低（¥0.005/次）
