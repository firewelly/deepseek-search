# DeepSeek Search / Fetch API 参考

> 来源：使用指南 https://api-docs.deepseek.com/zh-cn/guides/search/ ；抓取指南 https://api-docs.deepseek.com/zh-cn/guides/fetch/ ；
> 接口参考 https://api-docs.deepseek.com/zh-cn/api/search/ 、https://api-docs.deepseek.com/zh-cn/api/fetch/ ；
> 更新日志 https://api-docs.deepseek.com/updates/
> 本文件为速查快照，以官方文档为准。**2026-12-27 逐字段核对通过（指南 + 接口参考 + 更新日志交叉比对）。**

## 近期变化（官方更新日志）

- **2026-12-25**：Search API 支持**图片搜索**——`text_to_image`（以文搜图）与 `image_to_image`（以图搜图），结果同时含图片与文字；与文本搜索同价。
- **2026-11-13**：开放「全套应用 API」，Search / Fetch 与 OCR / ASR / TTS 作为独立 API 提供；模型侧新增 `deepseek_web_search` / `deepseek_read_url` 服务端工具（模型经服务端工具执行的搜索**不计搜索费**，只计 Token）。
- **2026-10-17**：Search / Fetch 自研搜索 API 对外开放。
- 接口口径变化（2026-12 文档）：`query` 上限由 128 放宽至 **10000** 个 Unicode 字符；`ori_question` 同为 **10000**；响应顶层新增 `type` 回显；`date` 统一为东八区 `+08:00`；错误码新增 503（图片预处理繁忙）；图片搜索请求体上限 48 MiB。

## 认证

```
Authorization: Bearer <DeepSeek API Key>
Content-Type: application/json
```

Base URL：`https://api.deepseek.com`（国内可直连）

> **密钥不进技能文件**：`dp_search.py` 只从 `--api-key` / `DEEPSEEK_API_KEY` / `~/.config/deepseek/api_key`
> （Windows `%APPDATA%\deepseek\api_key`）读取；技能目录内不含任何 `sk-` 字面量，历史 `__pycache__` 已清除。

## Search

`POST /v1/tools/search` —— 文本搜索与图片搜索共用同一端点，由 `type` 区分。

### 请求字段

| 字段 | 类型 | 必填 | 默认 | 说明 |
|------|------|------|------|------|
| `type` | string | | `text` | `text` 文本搜索 / `text_to_image` 以文搜图 / `image_to_image` 以图搜图 |
| `query` | string | `text`/`text_to_image` 必填；`image_to_image` 可选 | — | **1~10000 个 Unicode 字符**，不能全为空白；`text` 支持搜索语法；`image_to_image` 作为辅助检索文本 |
| `image` | object | `image_to_image` 必填；其它类型**不接受**（传了返回 400） | — | 查询图片，`url` 与 `base64` **必须且只能传一个** |
| `image.url` | string | 二选一 | — | ≤8192 字符；含 host 的 http/https URL；不得带用户名或密码 |
| `image.base64` | string | 二选一 | — | 纯 Base64（标准字母表），**不接受 `data:` 前缀**；解码后 ≤32 MiB |
| `image.region` | object | | 整图 | 相对坐标 `[0,1]`：`x_min`/`y_min` 默认 0，`x_max`/`y_max` 默认 1；要求 `x_max>x_min`、`y_max>y_min`；设置后只搜索裁剪区域 |
| `count` | int | | 10 | 1~50 |
| `ori_question` | string | | — | 触发搜索的原始问题，1~10000 字符；传 `null` 视为未提供 |
| `localization` | string | | `""` | 用于优先返回本地化结果的 IP 地址 |
| `need_content` | bool | | false | 文本搜索返回 `content` 字符串；图片搜索返回图文分段数组；为 false 时文本为 `""`、图片为 `[]` |

未知字段会被忽略。

### 搜索语法（`query` 原样传给搜索服务，可组合）

| 操作符 | 示例 | 说明 |
|--------|------|------|
| `site:` | `site:github.com` | 限定站点；多站点用空格 + `OR`：`site:a OR site:b` |
| `-site:` | `-site:example.com` | 排除站点；多个用空格分隔 |
| `-` | `-广告` | 排除关键词；多个用空格分隔 |
| `"..."` | `"精确短语"` | 精确匹配 |
| `-"..."` | `-"release notes"` | 排除短语 |
| `lang:` | `lang:zh,en` | 语言过滤 |
| `after:` | `after:2025` 或 `after:2025-01-01` | 起始日期 |
| `before:` | `before:2026` 或 `before:2026-06-01` | 截止日期 |

### 请求示例

**文本搜索**

```bash
curl https://api.deepseek.com/v1/tools/search \
  -H "Authorization: Bearer $DEEPSEEK_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"query": "DeepSeek V4 模型 发布", "count": 5, "need_content": true}'
```

**以文搜图（text_to_image）**

```json
{"type": "text_to_image", "query": "DeepSeek V4 发布海报", "count": 5}
```

**以图搜图（image_to_image）**

```json
{
  "type": "image_to_image",
  "image": {
    "url": "https://api-docs.deepseek.com/img/chatbot_response_blocks_cn.webp",
    "region": {"x_min": 0.15, "y_min": 0.10, "x_max": 0.85, "y_max": 0.90}
  },
  "query": "同风格海报",
  "count": 5
}
```

本地图片用 `image.base64` 代替 `image.url`（不带 `data:` 前缀）。

### 图片输入限制

| 项 | 限制 |
|----|------|
| 支持格式 | JPEG、PNG、GIF（取首帧）、WebP |
| 单张大小 | ≤32 MiB（`image.url` 指向的图或 `image.base64` 解码后） |
| 图片尺寸 | 单边 10~8192 像素 |
| `image.url` 长度 | ≤8192 字符 |
| 请求体大小 | ≤48 MiB |

### 响应

顶层：`{"type": "text"|"text_to_image"|"image_to_image", "results": [...]}`；`type` 回显请求类型；正常结束但无匹配时 `results` 为空数组。

`results[]` 每项字段：

```json
{
  "rerank_score": 2.4,
  "title": "…",
  "url": "https://…",
  "snippet": "100~200 字符短摘要",
  "summary": "600~800 字符长摘要，适合直接喂模型",
  "content": "正文（文本搜索：字符串，need_content=false 或缺失时为空串）",
  "site_name": "…",
  "site_icon": "https://…",
  "date": "2026-06-01T08:00:00+08:00",
  "authority": 3,
  "image": {
    "originurl": "https://…（原图地址，可能不存在，不保证可访问）",
    "image_alt": "图片替代文本（缺失为空串）",
    "url": "https://…（临时链接，不可用时为 null）",
    "thumbnail_url": "https://…（缩略图临时链接，不可用时为 null）"
  }
}
```

- `rerank_score`：0~3，综合考虑相关性/权威性/时效性，**≥1.5 为优质**
- `authority`：-1~4，其中 -1 表示未知（≥3 为极权威）
- `date`：**东八区 RFC 3339（`+08:00`）**，未知为 `null`
- `image`：**仅图片搜索返回**；`url`/`thumbnail_url` 为临时链接
- **图片搜索**的 `content` 是图文分段数组（`need_content=true` 时），每项：
  ```json
  {"type": "text", "text": "…"}  // 或
  {"type": "image", "img_url": "…", "img_alt": "…"}
  ```
- `url`：**实测常带 `#1` 之类锚点**（`...#files#1`），同页多次命中时需按去锚点后的 URL 归一化去重；图片搜索时 `url` 是图片所在来源页链接，不同图同页时脚本按 `url + image 地址` 去重。

### 图片外链

- `image.url`（原图临时链接）与 `image.thumbnail_url`（缩略图临时链接）由 DeepSeek 图片服务提供，
  **可直接用于 `<img>`，访问不需要 API Key，也不计费**。
- **有效期 7 天**：过期返回 HTTP **410**，无效或被修改的链接返回 **404**；重新搜索即可获得新链接。
- 链接格式不是接口约定，**当作不透明字符串原样使用**，不要解析或修改。
- 访问链接原样返回图片字节、不转码；`Content-Type` 为识别的图片格式，无法识别时为 `application/octet-stream`。

## Fetch

`POST /v1/tools/fetch`（2026-12-27 核对：无变化）

### 请求

```bash
curl https://api.deepseek.com/v1/tools/fetch \
  -H "Authorization: Bearer $DEEPSEEK_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com/article"}'
```

| 字段 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `url` | string | ✅ | 1~8192 字符，须含 host 的 http/https，不得带用户名密码 |

### 响应

```json
{"title": "Example article", "content": "# Example article\n\nArticle content."}
```

- `title`：页面标题，缺失时为空字符串
- `content`：抓取后的 Markdown 正文

## 计费

- Search（**文本与图片搜索同价**）/ Fetch 均为**每 1,000 次成功请求 5 元**，按次计费、与返回内容量/条数无关
- 仅 HTTP 200 且 `results` 非空才计费；请求失败、无结果、超时，以及图片搜索在发起搜索前失败（图片无法获取/无效）均不计费
- `count` 不影响单次价格；文本与图片搜索共用同一 QPS 额度
- **模型经服务端工具执行的搜索不计搜索费**（只计 Token）：联网工具、Responses API 的 `web_search`、Claude Code 的 Web Search、DeepSeek Harness 里「网页搜索提供方 = DeepSeek 服务端搜索/自动（默认）」
- **客户端直接调用 Search API 按上表计费**：本技能（原始 REST）、DeepSeek Harness 选「DeepSeek Search API」时、Codex Alpha Search

## 限速

| 接口 | QPS（按账号） | 另有 |
|------|--------------|------|
| Search（文本 + 图片搜索共用） | 100 | 目标域名另有独立限速 |
| Fetch | 25 | 同上 |

超限返回 429。QPS 按账号粒度计算、与使用哪个 API Key 无关，并与模型并发限制相互独立。

## 错误码（OpenAI 兼容格式，`param` 恒为 null）

| 码 | 含义 | 处置 |
|----|------|------|
| 400 | 请求头/体不合法；图片搜索中查询图片无法获取/无效/格式不支持；**内容审核未通过时 message 为 `Content Exists Risk`** | 修正参数，勿重试 |
| 401 | Key 缺失或无效 | 换 Key |
| 402 | 余额不足 | 充值 |
| 403 | 安全策略拒绝（历史口径） | 勿重试 |
| 404 | 图片临时链接无效/被修改（Fetch：URL 不可用/被拦截/内容类型不支持/无正文） | 换 URL / 重新搜索 |
| 408 | 读取请求体超时 | 等待后重试 |
| 410 | 图片临时链接过期（7 天） | 重新搜索获取新链接 |
| 413 | 请求体过大（图片搜索上限 48 MiB） | 勿重试 |
| 429 | 超过 QPS 限速（Search 100 / Fetch 25） | 等待后重试 |
| 500 | 服务器内部错误 | 可重试 |
| 503 | **图片预处理服务繁忙** | 稍后重试 |
| 504 | 下游请求超时 | 可重试 |

遇到 408 / 429 / 5xx 应等待后重试；402 先充值；其它 4xx 不改请求勿重试。
