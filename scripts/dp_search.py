#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""DeepSeek Search / Fetch CLI（dp搜索）

独立 REST 接口，与聊天模型无关：
  Search: POST https://api.deepseek.com/v1/tools/search
  Fetch:  POST https://api.deepseek.com/v1/tools/fetch

计费：每 1,000 次成功请求 5 元，按次计费、与返回内容量无关；仅 HTTP 200 且有实际结果才计费。
限速：Search QPS 100 / Fetch QPS 25（按账号独立）；目标域名另有独立限速，超限 429。

Key 优先级：--api-key > 环境变量 DEEPSEEK_API_KEY > 配置文件 ~/.config/deepseek/api_key
（Windows 另有 %APPDATA%\deepseek\api_key）。本技能内**不保存任何密钥**。
api.deepseek.com 国内可直连；如需代理，设 HTTPS_PROXY 环境变量即可（两种传输方式都识别）。

用法：
  dp_search.py search "查询词" ["查询词2" …] [--type text] [--count 10] [--min-score 1.5]
                             [--min-authority 2] [--sort relevance|authority|date]
                             [--max-results 20] [--site github.com] [--lang zh,en]
                             [--after 2026-01-01] [--before 2026-06-01]
                             [--need-content] [--ori-question 原始问题] [--localization IP]
                             [--format text|markdown|json] [--save PATH] [--max-chars N]
  dp_search.py search --type text_to_image "图片描述" [--count 10]
  dp_search.py search --type image_to_image --image-url URL [--image-region x0,y0,x1,y1]
                             ["辅助 query"] [--count 10]
  dp_search.py fetch URL [URL2 …] [--clean] [--save PATH] [--format text|markdown|json]
                             [--max-chars N]
"""

import argparse
import base64
import binascii
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

try:
    import requests
except ImportError:  # 无 requests 时退回标准库，保证任意 harness 环境都能跑
    requests = None

DEFAULT_API_KEY = None  # 技能内不保存密钥，见 get_api_key()
KEY_ENV = "DEEPSEEK_API_KEY"
SEARCH_URL = "https://api.deepseek.com/v1/tools/search"
FETCH_URL = "https://api.deepseek.com/v1/tools/fetch"
TIMEOUT = 60
RETRIES = 2
RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}
QUERY_MAX = 10000
ORI_QUESTION_MAX = 10000
URL_MAX = 8192
IMAGE_BYTES_MAX = 32 * 1024 * 1024  # 单张查询图片 ≤32 MiB（解码后）
IMAGE_FORMATS = {b"\xff\xd8\xff": "JPEG", b"\x89PNG\r\n\x1a\n": "PNG",
                 b"GIF87a": "GIF", b"GIF89a": "GIF"}
COST_PER_CALL = 0.005  # 元/次（¥5 / 1000 次），仅用于提示，非计费依据

ERROR_HINTS = {
    400: "请求不合法（query 须 1-10000 字符；url 须 ≤8192 字符、http(s) 且不含用户名密码；"
         "图片须为 JPEG/PNG/GIF/WebP 且 ≤32 MiB；内容未通过审核时消息为 Content Exists Risk）",
    401: "API Key 缺失或无效（--api-key / 环境变量 DEEPSEEK_API_KEY / ~/.config/deepseek/api_key）",
    402: "DeepSeek 账户余额不足，请先充值",
    403: "请求被安全策略拒绝",
    404: "Fetch：URL 不可用/被站点拦截/内容类型不支持/无可提取正文（Search 空结果不会报 404）",
    408: "请求超时，可重试",
    410: "图片临时链接已过期（有效期 7 天），重新搜索获取新链接",
    413: "请求体过大（图片搜索请求体上限 48 MiB）",
    429: "触发限速（Search QPS 100 / Fetch QPS 25，或目标域名限速），稍候重试",
    500: "服务端内部错误，可重试",
    503: "图片预处理服务繁忙，稍后重试",
    504: "下游请求超时，可重试",
}

# 官方 Fetch 返回的 Markdown 常带反斜杠转义（\#、\|、\: …），--clean 时按此集合还原
ESCAPE_RE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|>:~/])")


class ApiError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class NetworkError(Exception):
    pass


def key_file_candidates():
    """按平台列出可能的密钥文件位置（只读，不创建）。"""
    paths = []
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    paths.append(os.path.join(base, "deepseek", "api_key"))
    appdata = os.environ.get("APPDATA")
    if appdata:
        paths.append(os.path.join(appdata, "deepseek", "api_key"))
    return paths


def read_key_file(path):
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#"):
                    return line
    except OSError:
        return None
    return None


def get_api_key(args):
    if getattr(args, "api_key", None):
        return args.api_key.strip()
    env = (os.environ.get(KEY_ENV) or "").strip()
    if env:
        return env
    for path in key_file_candidates():
        key = read_key_file(path)
        if key:
            return key
    sys.exit(
        "[dp_search] 未找到 DeepSeek API Key（技能内不保存密钥）。三选一：\n"
        f"  export {KEY_ENV}=sk-xxxxxxxx\n"
        "  echo 'sk-xxxxxxxx' > ~/.config/deepseek/api_key && chmod 600 ~/.config/deepseek/api_key\n"
        "  调用时加 --api-key sk-xxxxxxxx\n"
        "Key 申请：https://platform.deepseek.com/api_keys"
    )


def _post(url, payload, api_key):
    """返回 (status_code, body_text)。requests 优先；缺失时用标准库，同样读 HTTPS_PROXY。"""
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    if requests is not None:
        resp = requests.post(url, headers=headers, json=payload, timeout=TIMEOUT)
        return resp.status_code, resp.text
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")
    except urllib.error.URLError as exc:
        raise NetworkError(str(exc.reason))
    except OSError as exc:
        raise NetworkError(str(exc))


def api_post(url, payload, api_key):
    last_error = None
    for attempt in range(RETRIES + 1):
        if attempt:
            time.sleep(2 ** (attempt - 1))
        try:
            status, text = _post(url, payload, api_key)
        except NetworkError as exc:
            last_error = f"网络错误：{exc}"
            continue
        except Exception as exc:  # requests 的各类连接/超时异常
            last_error = f"网络错误：{exc}"
            continue
        if status == 200:
            try:
                return json.loads(text)
            except ValueError:
                raise ApiError("响应不是合法 JSON（可能被代理/网关改写）")
        hint = ERROR_HINTS.get(status, "未知错误")
        try:
            detail = json.loads(text).get("error", {}).get("message", "")
        except ValueError:
            detail = text[:200]
        last_error = f"HTTP {status}（{hint}）{detail}".strip()
        if status not in RETRYABLE_STATUS:
            break
    raise ApiError(f"调用失败：{last_error}")


# ---------------------------------------------------------------- 结果处理

def normalize_url(url):
    """去掉 fragment（接口常返回 xxx#1 这类锚点）便于同页去重。"""
    if not url:
        return ""
    parts = urlsplit(url)
    path = parts.path or "/"
    return f"{parts.scheme}://{parts.netloc}{path}" + (f"?{parts.query}" if parts.query else "")


def result_key(item):
    """去重键：文本结果按规范化 URL；图片结果再并入图片地址，避免同页不同图被误删。"""
    key = normalize_url(item.get("url", ""))
    img = item.get("image")
    if isinstance(img, dict):
        extra = img.get("originurl") or img.get("url") or img.get("thumbnail_url") or ""
        if extra:
            key = f"{key}|{extra}"
    return key


def dedupe(results):
    """按结果键去重，保留 rerank_score 更高的一条，并记录命中的 query。"""
    merged = {}
    for item in results:
        key = result_key(item)
        if not key:
            continue
        prev = merged.get(key)
        if prev is None:
            merged[key] = item
            continue
        prev["_queries"] = sorted(set(prev.get("_queries", [])) | set(item.get("_queries", [])))
        if (item.get("rerank_score") or 0) > (prev.get("rerank_score") or 0):
            item["_queries"] = prev["_queries"]
            merged[key] = item
    return list(merged.values())


def apply_filters(results, args):
    kept, dropped = [], 0
    for item in results:
        score = item.get("rerank_score")
        authority = item.get("authority")
        if args.min_score > 0 and (score is None or score < args.min_score):
            dropped += 1
            continue
        if args.min_authority is not None:
            # -1 表示权威度未知；一旦设了门槛，未知一律视为不达标
            if authority is None or authority < args.min_authority:
                dropped += 1
                continue
        kept.append(item)
    return kept, dropped


def sort_results(results, mode):
    if mode == "authority":
        return sorted(results, key=lambda i: (-(i.get("authority") if i.get("authority") is not None else -2),
                                              -(i.get("rerank_score") or 0)))
    if mode == "date":
        return sorted(results, key=lambda i: (i.get("date") or ""), reverse=True)
    return sorted(results, key=lambda i: (-(i.get("rerank_score") or 0),
                                          -(i.get("authority") if i.get("authority") is not None else -2)))


def build_query(base, args):
    parts = [base.strip()]
    if args.site:
        parts.append(f"site:{args.site}")
    if args.lang:
        parts.append(f"lang:{args.lang}")
    if args.after:
        parts.append(f"after:{args.after}")
    if args.before:
        parts.append(f"before:{args.before}")
    return " ".join(p for p in parts if p)


def quote(text, max_chars):
    text = (text or "").strip()
    if max_chars > 0 and len(text) > max_chars:
        text = text[:max_chars].rstrip() + f" …(共{len(text)}字符，--max-chars 0 看全文)"
    return text


# ---------------------------------------------------------------- 渲染

def show(text, max_chars, prefix="    "):
    """按行缩进输出，超长截断；max_chars<=0 不截断。"""
    text = quote(text, max_chars)
    if not text:
        return
    for line in text.splitlines():
        if line.strip():
            print(prefix + line)


def meta_line(item):
    meta = []
    score = item.get("rerank_score")
    if score is not None:
        meta.append(f"rerank {score:.2f}")
    authority = item.get("authority")
    if authority is not None and authority >= 0:
        meta.append(f"authority {authority}")
    if item.get("site_name"):
        meta.append(item["site_name"])
    date = (item.get("date") or "")[:10]
    if date:
        meta.append(date)
    if len(item.get("_queries", [])) > 1:
        meta.append("命中 " + " / ".join(item["_queries"]))
    return " | ".join(meta)


def image_line(item):
    """图片搜索结果的 image 对象（临时链接 7 天有效，见官方「图片外链」）。"""
    img = item.get("image")
    if not isinstance(img, dict):
        return ""
    parts = []
    if img.get("image_alt"):
        parts.append(f"alt: {img['image_alt']}")
    if img.get("originurl"):
        parts.append(f"origin: {img['originurl']}")
    if img.get("url"):
        parts.append(f"temp: {img['url']}")
    if img.get("thumbnail_url"):
        parts.append(f"thumb: {img['thumbnail_url']}")
    return " | ".join(parts)


def content_text(item):
    """文本搜索的 content 是字符串；图片搜索的 content 是图文分段数组。"""
    content = item.get("content")
    if isinstance(content, list):
        lines = []
        for seg in content:
            if not isinstance(seg, dict):
                continue
            if seg.get("type") == "text":
                if seg.get("text"):
                    lines.append(seg["text"])
            elif seg.get("type") == "image":
                alt = seg.get("img_alt") or ""
                url = seg.get("img_url") or ""
                lines.append(f"[图片] {url} {alt}".strip())
        return "\n".join(lines)
    return content or ""


def render_text(results, args):
    for i, item in enumerate(results, 1):
        print(f"[{i}] {item.get('title') or '(无标题)'}")
        print("    " + meta_line(item))
        print(f"    {item.get('url') or ''}")
        img_desc = image_line(item)
        if img_desc:
            print(f"    [图片] {img_desc}")
        show(result_body(item, args), args.max_chars)
        text_content = content_text(item)
        if text_content:
            show(text_content, args.max_chars, prefix="    [正文] ")
        print()


def render_markdown(results, args):
    for i, item in enumerate(results, 1):
        print(f"**[{i}. {item.get('title') or '(无标题)'}]({item.get('url') or ''})**  ")
        print(meta_line(item) + "  ")
        img = item.get("image") if isinstance(item.get("image"), dict) else None
        if img and (img.get("url") or img.get("thumbnail_url") or img.get("originurl")):
            preview = img.get("url") or img.get("thumbnail_url") or img.get("originurl")
            print(f"![{(img.get('image_alt') or item.get('title') or 'image')}]({preview})  ")
        body = quote(result_body(item, args), args.max_chars)
        if body:
            print("\n".join("> " + line for line in body.splitlines()))
        print()
    if results:
        print("**参考链接**\n")
        for i, item in enumerate(results, 1):
            print(f"{i}. {item.get('url') or ''}")


def result_body(item, args):
    """--brief 只给 100~200 字短摘要（传统结果页观感），否则优先长摘要。"""
    if getattr(args, "brief", False):
        return item.get("snippet") or item.get("summary") or ""
    return item.get("summary") or item.get("snippet") or ""


def result_payload(queries, results, dropped, search_type="text"):
    return {
        "type": search_type,
        "queries": queries,
        "count": len(results),
        "dropped_by_filter": dropped,
        "results": results,
    }


# ---------------------------------------------------------------- 子命令

def validate_query(q, label="query"):
    if not isinstance(q, str) or not 1 <= len(q) <= QUERY_MAX or not q.strip():
        sys.exit(f"[dp_search] {label} 长度须为 1-{QUERY_MAX} 个 Unicode 字符且不能全为空白，"
                 f"当前 {len(q or '')}（{(q or '')[:40]}…）")


def sniff_image_format(data):
    for magic, fmt in IMAGE_FORMATS.items():
        if data.startswith(magic):
            return fmt
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WebP"
    return None


def parse_image_region(text):
    try:
        vals = [float(v.strip()) for v in text.split(",")]
    except ValueError:
        vals = []
    if len(vals) != 4:
        sys.exit("[dp_search] --image-region 格式为 x_min,y_min,x_max,y_max（相对坐标 0～1）")
    x_min, y_min, x_max, y_max = vals
    if not all(0 <= v <= 1 for v in vals) or not (x_max > x_min and y_max > y_min):
        sys.exit("[dp_search] --image-region 须满足 0≤各值≤1 且 x_max>x_min、y_max>y_min")
    return {"x_min": x_min, "y_min": y_min, "x_max": x_max, "y_max": y_max}


def build_image(args):
    """构造 image_to_image 的 image 对象：url 与 base64 必须且只能提供一个。"""
    given = [bool(args.image_url), bool(args.image_file), bool(args.image_base64)]
    if sum(given) != 1:
        sys.exit("[dp_search] image_to_image 须且只能提供 --image-url / --image-file / --image-base64 之一")
    region = parse_image_region(args.image_region) if args.image_region else None

    if args.image_url:
        url = args.image_url.strip()
        if len(url) > URL_MAX:
            sys.exit(f"[dp_search] --image-url 长度 {len(url)} 超过上限 {URL_MAX}")
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            sys.exit("[dp_search] --image-url 须为含 host 的 http:// 或 https:// URL")
        if parts.username is not None or parts.password is not None:
            sys.exit("[dp_search] --image-url 不能携带用户名或密码")
        image = {"url": url}
    else:
        if args.image_file:
            try:
                with open(args.image_file, "rb") as fh:
                    data = fh.read()
            except OSError as exc:
                sys.exit(f"[dp_search] 读取图片失败：{exc}")
            if len(data) > IMAGE_BYTES_MAX:
                sys.exit(f"[dp_search] 图片 {len(data)} 字节超过 32 MiB 上限")
            fmt = sniff_image_format(data)
            if not fmt:
                sys.exit("[dp_search] 图片格式不支持（仅 JPEG/PNG/GIF/WebP）")
            b64 = base64.b64encode(data).decode("ascii")
        else:
            b64 = re.sub(r"\s+", "", args.image_base64)
            if b64.startswith("data:"):
                sys.exit("[dp_search] --image-base64 不接受 data: 前缀，请传纯 Base64")
            try:
                raw = base64.b64decode(b64, validate=True)
            except (binascii.Error, ValueError):
                sys.exit("[dp_search] --image-base64 不是合法的纯 Base64 字符串")
            if not raw:
                sys.exit("[dp_search] --image-base64 为空")
            if len(raw) > IMAGE_BYTES_MAX:
                sys.exit(f"[dp_search] 图片解码后 {len(raw)} 字节超过 32 MiB 上限")
        image = {"base64": b64}
    if region:
        image["region"] = region
    return image


def cmd_search(args):
    search_type = args.search_type
    queries = list(args.queries or [])
    raw_queries, payloads = [], []

    if search_type == "text":
        if not queries:
            sys.exit("[dp_search] text 搜索至少需要 1 个 query")
        if args.image_url or args.image_file or args.image_base64 or args.image_region:
            sys.exit("[dp_search] --image-* 仅用于 --type image_to_image")
        for base in queries:
            q = build_query(base, args)
            validate_query(q)
            raw_queries.append(q)
            payloads.append({"type": "text", "query": q})
    elif search_type == "text_to_image":
        if len(queries) != 1:
            sys.exit("[dp_search] --type text_to_image 需要且只接受 1 个 query")
        if args.image_url or args.image_file or args.image_base64 or args.image_region:
            sys.exit("[dp_search] text_to_image 不接受 --image-* 参数（传 image 会返回 400）")
        q = queries[0].strip()
        validate_query(q)
        raw_queries.append(q)
        payloads.append({"type": "text_to_image", "query": q})
    else:  # image_to_image
        if len(queries) > 1:
            sys.exit("[dp_search] image_to_image 最多提供 1 个辅助 query")
        image = build_image(args)
        payload = {"type": "image_to_image", "image": image}
        if queries:
            q = queries[0].strip()
            validate_query(q, "辅助 query")
            payload["query"] = q
            raw_queries.append(q)
        payloads.append(payload)

    if not 1 <= args.count <= 50:
        sys.exit("[dp_search] --count 取值范围 1-50")
    if args.min_score < 0 or args.min_score > 3:
        sys.exit("[dp_search] --min-score 取值范围 0-3（0 表示不过滤）")
    if args.min_authority is not None and not -1 <= args.min_authority <= 4:
        sys.exit("[dp_search] --min-authority 取值范围 -1-4")
    if args.ori_question and not 1 <= len(args.ori_question) <= ORI_QUESTION_MAX:
        sys.exit(f"[dp_search] --ori-question 须为 1-{ORI_QUESTION_MAX} 字符，当前 {len(args.ori_question)}")

    collected = []
    for q, payload in zip(raw_queries or [""], payloads):
        payload["count"] = args.count
        payload["need_content"] = args.need_content
        if args.ori_question:
            payload["ori_question"] = args.ori_question
        if args.localization:
            payload["localization"] = args.localization
        try:
            data = api_post(SEARCH_URL, payload, get_api_key(args))
        except ApiError as exc:
            sys.exit(f"[dp_search] {exc}")
        echo_type = data.get("type")
        if echo_type and echo_type != search_type:
            print(f"[dp_search] 注意：请求 type={search_type}，响应 type={echo_type}",
                  file=sys.stderr)
        for item in data.get("results", []) or []:
            item["_queries"] = [q] if q else []
            collected.append(item)

    results = dedupe(collected) if not args.no_dedupe else collected
    results, dropped = apply_filters(results, args)
    results = sort_results(results, args.sort)
    if args.max_results and len(results) > args.max_results:
        results = results[: args.max_results]

    if args.save:
        with open(args.save, "w", encoding="utf-8") as fh:
            json.dump(result_payload(raw_queries, results, dropped, search_type), fh,
                      ensure_ascii=False, indent=2)
        print(f"[dp_search] 已保存 {len(results)} 条 → {args.save}", file=sys.stderr)

    if args.format == "json":
        print(json.dumps(result_payload(raw_queries, results, dropped, search_type),
                         ensure_ascii=False, indent=2))
        return

    if not results:
        if dropped:
            print(f"（全部 {dropped} 条被筛选条件剔除——可放宽 --min-score/--min-authority）")
        else:
            print("（无结果——可放宽关键词、去掉 site:/lang: 等过滤语法，或调整 after:/before: 时间窗）")
        return

    note = [f"共 {len(results)} 条"]
    if search_type != "text":
        note.append(f"type={search_type}")
    if dropped:
        note.append(f"筛除 {dropped} 条")
    calls = len(payloads)
    if calls > 1:
        note.append(f"{calls} 次调用 ≈ ¥{calls * COST_PER_CALL:.3f}")
    print(f"[dp_search] {' · '.join(note)}\n", file=sys.stderr)

    (render_markdown if args.format == "markdown" else render_text)(results, args)


def slugify(url):
    parts = urlsplit(url)
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", f"{parts.netloc}{parts.path}").strip("-")
    return (slug or "page")[:80]


def write_fetch_outputs(saved, save_arg, urls):
    """单 URL + 非目录 → 写单文件；否则建目录逐个写 NN-slug.md。"""
    if len(saved) == 1 and not os.path.isdir(save_arg):
        with open(save_arg, "w", encoding="utf-8") as fh:
            fh.write(saved[0]["markdown"])
        return [save_arg]
    os.makedirs(save_arg, exist_ok=True)
    paths = []
    for i, item in enumerate(saved, 1):
        path = os.path.join(save_arg, f"{i:02d}-{slugify(item['url'])}.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(item["markdown"])
        paths.append(path)
    return paths


def cmd_fetch(args):
    for url in args.urls:
        if not url.lower().startswith(("http://", "https://")):
            sys.exit(f"[dp_search] url 必须以 http:// 或 https:// 开头：{url}")
        if len(url) > URL_MAX:
            sys.exit(f"[dp_search] url 长度 {len(url)} 超过上限 {URL_MAX}")

    saved, errors, rendered = [], [], []
    for url in args.urls:
        try:
            data = api_post(FETCH_URL, {"url": url}, get_api_key(args))
        except ApiError as exc:
            errors.append(f"{url} → {exc}")
            continue
        title = (data.get("title") or "").strip()
        content = (data.get("content") or "").strip()
        if args.clean:
            content = ESCAPE_RE.sub(r"\1", content)
        markdown = (f"# {title}\n\n" if title else "") + content
        saved.append({"url": url, "title": title, "content": content, "markdown": markdown})

    if args.save and saved:
        paths = write_fetch_outputs(saved, args.save, args.urls)
        print(f"[dp_search] 已保存 {len(paths)} 个文件 → {args.save}", file=sys.stderr)

    if args.format == "json":
        print(json.dumps([{k: v for k, v in item.items() if k != "markdown"} for item in saved],
                         ensure_ascii=False, indent=2) if len(saved) != 1 else
              json.dumps({k: v for k, v in saved[0].items() if k != "markdown"},
                         ensure_ascii=False, indent=2))
    else:
        for i, item in enumerate(saved):
            if len(saved) > 1:
                print(f"{'—' * 60}\n## [{i + 1}] {item['url']}\n")
            elif item["title"]:
                print(f"# {item['title']}\n")
            show(item["content"], args.max_chars, prefix="")

    for err in errors:
        print(f"[dp_search] 失败：{err}", file=sys.stderr)
    if errors:
        sys.exit(1)


# ---------------------------------------------------------------- CLI

def add_common(sub_parser):
    sub_parser.add_argument("--api-key", default=None,
                            help="DeepSeek API Key（默认读 DEEPSEEK_API_KEY，再读 ~/.config/deepseek/api_key）")
    sub_parser.add_argument("--format", choices=("text", "markdown", "json"), default="text",
                            help="输出格式，默认 text")
    sub_parser.add_argument("--json", action="store_const", const="json", dest="format",
                            help="等价于 --format json（兼容旧用法）")
    sub_parser.add_argument("--save", default=None, metavar="PATH",
                            help="结果另存：search 写 JSON；fetch 单 URL 写文件、多 URL 写目录")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="dp_search.py",
        description="DeepSeek Search / Fetch API 命令行（dp搜索）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search", help="网页 / 图片搜索（标题/URL/摘要/评分）")
    p_search.add_argument("queries", nargs="*", metavar="query",
                          help="搜索词 1-10000 字符；text 支持 site:/lang:/after: 等语法，可给多个（各自计费）；"
                               "text_to_image 给 1 个；image_to_image 可选 1 个辅助 query")
    p_search.add_argument("--type", dest="search_type",
                          choices=("text", "text_to_image", "image_to_image"), default="text",
                          help="搜索类型：text 文本（默认）/ text_to_image 以文搜图 / image_to_image 以图搜图")
    p_search.add_argument("--image-url", default=None, metavar="URL",
                          help="image_to_image 查询图片地址（http/https，≤8192 字符，不含用户名密码）")
    p_search.add_argument("--image-file", default=None, metavar="PATH",
                          help="image_to_image 查询图片本地文件（JPEG/PNG/GIF/WebP，≤32 MiB），自动转 base64")
    p_search.add_argument("--image-base64", default=None, metavar="B64",
                          help="image_to_image 查询图片纯 Base64（不带 data: 前缀，解码后 ≤32 MiB）")
    p_search.add_argument("--image-region", default=None, metavar="x0,y0,x1,y1",
                          help="image_to_image 只搜索图片指定区域（相对坐标 0～1）")
    p_search.add_argument("--count", type=int, default=10, metavar="N",
                          help="每个 query 返回条数 1-50，默认 10")
    p_search.add_argument("--min-score", type=float, default=0.0, metavar="F",
                          help="只保留 rerank_score ≥ F 的结果（官方口径 ≥1.5 为优质），默认 0 不过滤")
    p_search.add_argument("--min-authority", type=int, default=None, metavar="N",
                          help="只保留 authority ≥ N 的站点；注意 -1 表示权威度未知")
    p_search.add_argument("--sort", choices=("relevance", "authority", "date"), default="relevance",
                          help="排序方式，默认 relevance（rerank_score 降序）")
    p_search.add_argument("--max-results", type=int, default=0, metavar="N",
                          help="合并去重后最多保留 N 条，0 不限制")
    p_search.add_argument("--no-dedupe", action="store_true", help="关闭按 URL 去重")
    p_search.add_argument("--brief", action="store_true",
                          help="只显示 100~200 字短摘要，观感接近传统搜索结果页")
    p_search.add_argument("--site", default=None, metavar="DOMAIN",
                          help="语法糖：追加 site:DOMAIN")
    p_search.add_argument("--lang", default=None, metavar="zh,en",
                          help="语法糖：追加 lang:（多语言逗号分隔）")
    p_search.add_argument("--after", default=None, metavar="DATE",
                          help="语法糖：追加 after:（2026 或 2026-01-01）")
    p_search.add_argument("--before", default=None, metavar="DATE",
                          help="语法糖：追加 before:")
    p_search.add_argument("--need-content", action="store_true",
                          help="返回正文 content（响应大；通常建议改用 fetch 抓选中的 URL）")
    p_search.add_argument("--ori-question", default=None,
                          help="用户原始问题，辅助意图理解")
    p_search.add_argument("--localization", default=None,
                          help="IP 地址，用于结果本地化")
    p_search.add_argument("--max-chars", type=int, default=800, metavar="N",
                          help="摘要/正文显示截断长度，默认 800，0 不截断")
    add_common(p_search)

    p_fetch = sub.add_parser("fetch", help="抓取网页，正文转 Markdown")
    p_fetch.add_argument("urls", nargs="+", metavar="url", help="要抓取的 http(s) 网页地址，可给多个")
    p_fetch.add_argument("--clean", action="store_true",
                         help="去掉正文 Markdown 符号前的反斜杠转义（\\# → #）")
    p_fetch.add_argument("--max-chars", type=int, default=0, metavar="N",
                         help="正文显示截断长度，默认 0 不截断")
    add_common(p_fetch)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    {"search": cmd_search, "fetch": cmd_fetch}[args.command](args)


if __name__ == "__main__":
    main()
