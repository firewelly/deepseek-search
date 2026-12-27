# DeepSeek Search Skill

DeepSeek 官方搜索引擎（Search / Fetch API）的 Agent 技能：给关键词返回带相关性重排分与权威度的网页结果，支持以文搜图、以图搜图，也能把任意 URL 抓成 Markdown 正文。国内直连、无需代理，技能内不保存任何密钥。

## 功能

- **网页搜索**（`text`）：标题 / URL / 短摘要 / 长摘要 / `rerank_score` / `authority` / 发布时间；支持 `site:`、`lang:`、`after:`、`before:`、引号等语法与多 query 合并去重
- **以文搜图**（`text_to_image`）与 **以图搜图**（`image_to_image`，支持 URL / 本地文件 / 区域裁剪 `image.region`）
- **网页抓取**（`fetch`）：正文转 Markdown，可选 `--clean` 去转义
- 纯 Python 3 标准库兜底（无 `requests` 时自动用 `urllib`），任何有 python3 的机器可直接运行

> Search API 2026-12-25 新增图片搜索；`query` 上限 10000 字符。

## 安装

```bash
skillhub install deepseek-search --namespace user_e72899b6
```

或手工把本目录放入 `~/.agents/skills/deepseek-search/`。

## 配置

技能不内置任何 Key，按以下顺序解析：

1. `--api-key sk-...` 命令行参数
2. 环境变量 `DEEPSEEK_API_KEY`
3. 配置文件 `~/.config/deepseek/api_key`（Windows `%APPDATA%\deepseek\api_key`）

Key 申请：<https://platform.deepseek.com/api_keys>。Search 与 Fetch 按成功请求次数计费（1,000 次 / 5 元）。

## 使用

```bash
python3 scripts/dp_search.py search "DeepSeek V4.1 Flash" --brief --count 10
python3 scripts/dp_search.py search "多智能体框架 评测" --site github.com --lang zh --format markdown
python3 scripts/dp_search.py search --type text_to_image "白色陶瓷马克杯" --count 5 --brief
python3 scripts/dp_search.py search --type image_to_image --image-url "https://example.com/a.jpg" "同款" --count 5
python3 scripts/dp_search.py fetch "https://api-docs.deepseek.com/zh-cn/guides/search/" --clean
```

完整参数与字段说明见 [SKILL.md](./SKILL.md) 与 [references/api-reference.md](./references/api-reference.md)。

## 许可

MIT
