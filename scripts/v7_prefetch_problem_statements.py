"""V7 Stage 3B Read-Only Problem Statement & Sample Prefetcher.

Prefetches authentic problem statements, constraints, limits, and samples for
batches in `packages/shared-specs/v7/factory_queue_coding.json` so Stage 3B
dual-agent authors reproduce exact problem semantics and samples cleanly.

Supported read-only sources (pure Python stdlib, zero third-party deps):
  - LibreOJ (`loj:*` / `loj.ac`): public JSON API `POST https://api.loj.ac/api/problem/getProblem`
  - AtCoder (`atcoder:*` / `atcoder_joi:*` / `atcoder.jp`): task HTML (`lang-en` -> `lang-ja` -> full)
  - CSES (`cses:*` / `cses.fi`): task HTML (`div.md` + `Example` input/output pairs)
  - USACO (`usaco:*` / `usaco.org`): task HTML (`#probtext-text` + `<pre>` samples)
  - Codeforces (`cf:*` / `codeforces.com`): read-only HTML (`div.problem-statement` + `.sample-tests`)
  - oj.uz (`ojuz:*` / `oj.uz`): read-only HTML (limits, source, inline statement or PDF URL)
  - Legacy OJ (`leg:*`): local metadata enrichment from `legacy_oj_unimported.json`
  - Curated local specs (`elite_mock:*`, `ccf_adapt:*`, empty URL): no HTTP call (`local_spec`)

Strict politeness & safety rules:
  - Read-only HTTP only; NEVER attempts to solve or bypass any CAPTCHA,
    Cloudflare challenge, or anti-bot gate. On HTTP 403/429/503 or challenge
    markers, immediately records `fetched: false` (`blocked_or_challenge`).
  - Per-host rate limiting + configurable concurrency cap (`--workers`).

Usage:
    python scripts/v7_prefetch_problem_statements.py \
        --batch-ids pub_002,pub_003,exam_001,exam_002
"""
from __future__ import annotations

import argparse
import gzip
import html
import io
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parent
_DEFAULT_QUEUE = _REPO_ROOT / "packages" / "shared-specs" / "v7" / "factory_queue_coding.json"
_DEFAULT_LEGACY = _REPO_ROOT / "packages" / "shared-specs" / "v7" / "inventory" / "legacy_oj_unimported.json"
_DEFAULT_OUT_DIR = _REPO_ROOT / "packages" / "shared-specs" / "v7" / "coding_batches" / "_prefetch"

_USER_AGENT = "Mozilla/5.0 (compatible; ZhijingOI-StatementPrefetcher/1.0; read-only)"
_MAX_STATEMENT_CHARS = 18000

# Strict challenge / CAPTCHA interstitial markers (never bypass!).
# Note: avoid matching benign <link rel="preconnect" href="https://challenges.cloudflare.com">
# or login-form turnstile script tags on normal HTTP 200 problem pages.
_CHALLENGE_TITLE_RE = re.compile(
    r"<title>\s*(?:just a moment|attention required|access denied|ddos-guard|please wait|robot check|verify you are human)",
    re.IGNORECASE,
)
_CHALLENGE_INTERSTITIAL_MARKERS = (
    "checking your browser before accessing",
    "cf-browser-verification",
    "id=\"challenge-running\"",
    "id=\"challenge-form\"",
    "id=\"cf-challenge-running\"",
    "verify you are human by completing the action below",
    "enable javascript and cookies to continue",
)

# Per-host polite pacing (minimum seconds between request starts per host)
_HOST_MIN_INTERVAL: dict[str, float] = {
    "api.loj.ac": 0.18,
    "atcoder.jp": 0.25,
    "cses.fi": 0.25,
    "usaco.org": 0.25,
    "oj.uz": 0.25,
    "static.oj.uz": 0.25,
    "codeforces.com": 0.65,
}
_HOST_LOCKS: dict[str, threading.Lock] = {}
_HOST_LAST_TS: dict[str, float] = {}
_HOST_META_LOCK = threading.Lock()


def _pace_host(host: str) -> None:
    interval = _HOST_MIN_INTERVAL.get(host, 0.25)
    with _HOST_META_LOCK:
        lock = _HOST_LOCKS.setdefault(host, threading.Lock())
    with lock:
        now = time.monotonic()
        last = _HOST_LAST_TS.get(host, 0.0)
        wait = interval - (now - last)
        if wait > 0:
            time.sleep(wait)
        _HOST_LAST_TS[host] = time.monotonic()


def _looks_like_challenge(body: str) -> bool:
    head = body[:12000]
    if _CHALLENGE_TITLE_RE.search(head):
        return True
    low = head.lower()
    return any(marker in low for marker in _CHALLENGE_INTERSTITIAL_MARKERS)


def _http_fetch(
    url: str,
    *,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 15.0,
) -> tuple[int, bytes, str | None]:
    """Perform one polite read-only HTTP request. Returns (status_code, body_bytes, error_kind)."""
    host = urllib.parse.urlparse(url).netloc.lower()
    req_headers = {
        "User-Agent": _USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        "Accept-Encoding": "gzip",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    if headers:
        req_headers.update(headers)
    for attempt in range(2):
        _pace_host(host)
        req = urllib.request.Request(url, data=data, headers=req_headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                return int(resp.status), raw, None
        except urllib.error.HTTPError as exc:
            code = int(exc.code)
            if code in (401, 403, 429, 503):
                return code, b"", f"blocked_http_{code}"
            if code == 404:
                return code, b"", "not_found_404"
            return code, b"", f"http_{code}"
        except urllib.error.URLError as exc:
            err_kind = f"url_error:{type(exc.reason).__name__}"
            if attempt == 0 and type(exc.reason).__name__ in ("SSLEOFError", "ConnectionResetError", "TimeoutError"):
                time.sleep(1.0)
                continue
            return 0, b"", err_kind
        except TimeoutError:
            if attempt == 0:
                time.sleep(1.0)
                continue
            return 0, b"", "timeout"
        except Exception as exc:
            return 0, b"", f"exc:{type(exc).__name__}"
    return 0, b"", "retry_exhausted"


# ---------------------------------------------------------------------------
# Lightweight Balanced HTML Block & Markdown Extraction Helpers (Pure Stdlib)
# ---------------------------------------------------------------------------
def _extract_balanced_tag(html_text: str, start_idx: int, tag_name: str) -> str:
    """Extract the complete `<tag_name ...>...</tag_name>` block starting at `start_idx`."""
    if start_idx < 0:
        return ""
    pattern = re.compile(rf"<(/?){re.escape(tag_name)}\b[^>]*>", re.IGNORECASE)
    depth = 0
    for m in pattern.finditer(html_text, pos=start_idx):
        is_close = bool(m.group(1))
        is_self = m.group(0).rstrip().endswith("/>")
        if is_self:
            continue
        if is_close:
            depth -= 1
            if depth <= 0:
                return html_text[start_idx : m.end()]
        else:
            depth += 1
    return html_text[start_idx:]


def _extract_element_by_marker(html_text: str, open_pattern: str, tag_name: str) -> str:
    m = re.search(open_pattern, html_text, re.IGNORECASE)
    if not m:
        return ""
    return _extract_balanced_tag(html_text, m.start(), tag_name)


def _clean_pre_text(inner_html: str) -> str:
    """Clean `<pre>` inner HTML (preserving Codeforces test-example-line newlines)."""
    s = inner_html.replace("\r\n", "\n").replace("\r", "\n")
    # Handle Codeforces multi-line `<div class="test-example-line ...">...</div>`
    if "test-example-line" in s:
        lines = re.findall(
            r'<div\b[^>]*class="[^"]*test-example-line[^"]*"[^>]*>(.*?)</div>',
            s,
            re.DOTALL | re.IGNORECASE,
        )
        if lines:
            cleaned_lines = [html.unescape(re.sub(r"<[^>]+>", "", ln)) for ln in lines]
            return "\n".join(cleaned_lines).strip("\n") + "\n"
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    # Trim leading/trailing empty lines only, preserve internal indentation
    lines = s.split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return ("\n".join(lines) + "\n") if lines else ""


def _html_to_clean_markdown(fragment: str) -> str:
    """Convert OJ problem HTML fragment into compact, readable Markdown/text."""
    if not fragment:
        return ""
    s = fragment.replace("\r\n", "\n").replace("\r", "\n")
    # Drop script/style/button/svg noise
    s = re.sub(r"<(script|style|noscript|svg|button)\b[^>]*>[\s\S]*?</\1>", "", s, flags=re.IGNORECASE)

    # Protect <pre> blocks first
    pre_blocks: list[str] = []

    def _stash_pre(m: re.Match[str]) -> str:
        idx = len(pre_blocks)
        pre_txt = _clean_pre_text(m.group(1)).rstrip("\n")
        pre_blocks.append(f"\n```\n{pre_txt}\n```\n")
        return f"\uE000PRE{idx}\uE001"

    s = re.sub(r"<pre\b[^>]*>([\s\S]*?)</pre>", _stash_pre, s, flags=re.IGNORECASE)

    # Convert common OJ math & inline markup
    s = re.sub(
        r'<span\b[^>]*class="[^"]*math-display[^"]*"[^>]*>([\s\S]*?)</span>',
        lambda m: f"\n$$\n{m.group(1).strip()}\n$$\n",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(
        r'<span\b[^>]*class="[^"]*math-inline[^"]*"[^>]*>([\s\S]*?)</span>',
        lambda m: f"${m.group(1).strip()}$",
        s,
        flags=re.IGNORECASE,
    )
    s = re.sub(r"<var\b[^>]*>([\s\S]*?)</var>", lambda m: f"${m.group(1).strip()}$", s, flags=re.IGNORECASE)
    s = re.sub(r"<code\b[^>]*>([\s\S]*?)</code>", lambda m: f"`{m.group(1).strip()}`", s, flags=re.IGNORECASE)
    s = re.sub(r"<sup\b[^>]*>([\s\S]*?)</sup>", lambda m: f"^{{{m.group(1).strip()}}}", s, flags=re.IGNORECASE)
    s = re.sub(r"<sub\b[^>]*>([\s\S]*?)</sub>", lambda m: f"_{{{m.group(1).strip()}}}", s, flags=re.IGNORECASE)
    s = re.sub(r"<(strong|b)\b[^>]*>([\s\S]*?)</\1>", lambda m: f"**{m.group(2).strip()}**", s, flags=re.IGNORECASE)
    s = re.sub(r"<h[1-6]\b[^>]*>([\s\S]*?)</h[1-6]>", lambda m: f"\n\n## {m.group(1).strip()}\n", s, flags=re.IGNORECASE)
    s = re.sub(r"<li\b[^>]*>([\s\S]*?)</li>", lambda m: f"\n- {m.group(1).strip()}", s, flags=re.IGNORECASE)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"</(?:p|div|section|tr|ul|ol|blockquote|table)>", "\n\n", s, flags=re.IGNORECASE)
    s = re.sub(r"<t[dh]\b[^>]*>", " | ", s, flags=re.IGNORECASE)
    # Strip remaining HTML tags
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)

    # Restore <pre> blocks
    for idx, blk in enumerate(pre_blocks):
        s = s.replace(f"\uE000PRE{idx}\uE001", blk)

    # Normalize Codeforces `$$$$$$` and `$$$` math delimiters into standard `$$` / `$`
    s = s.replace("$$$$$$", "$$").replace("$$$", "$")

    # Collapse excessive whitespace while keeping paragraph breaks
    lines = [ln.rstrip() for ln in s.split("\n")]
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if len(out) > _MAX_STATEMENT_CHARS:
        out = out[:_MAX_STATEMENT_CHARS] + "\n\n...[truncated]"
    return out


# ---------------------------------------------------------------------------
# Source-Specific Read-Only Fetchers
# ---------------------------------------------------------------------------
def _fetch_loj(item: dict[str, Any], *, timeout: float) -> dict[str, Any]:
    uid = str(item.get("source_uid") or "")
    url = str(item.get("url") or "")
    m = re.search(r"loj:(\d+)", uid) or re.search(r"loj\.ac/p/(\d+)", url)
    if not m:
        return {"fetched": False, "fetch_status": "invalid_id", "fetch_source": "loj_api", "error": "cannot parse LOJ displayId"}
    display_id = int(m.group(1))
    api_url = "https://api.loj.ac/api/problem/getProblem"

    def _call(locale: str, id_field: str = "displayId") -> tuple[int, dict[str, Any] | None, str | None]:
        payload = json.dumps(
            {
                id_field: display_id,
                "localizedContentsOfLocale": locale,
                "samples": True,
                "tagsOfLocale": locale,
                "judgeInfo": True,
            }
        ).encode("utf-8")
        status, raw, err = _http_fetch(
            api_url,
            data=payload,
            headers={"Content-Type": "application/json"},
            timeout=timeout,
        )
        if err:
            return status, None, err
        try:
            return status, json.loads(raw.decode("utf-8", errors="replace")), None
        except Exception as exc:
            return status, None, f"json_error:{type(exc).__name__}"

    used_id_field = "displayId"
    _, data, err = _call("zh_CN", used_id_field)
    if not err and isinstance(data, dict) and data.get("error") == "NO_SUCH_PROBLEM":
        # Some LibreOJ items in queue use internal `id` rather than `displayId` (e.g. loj:42709 -> displayId 6881)
        used_id_field = "id"
        _, data, err = _call("zh_CN", used_id_field)
    if err or not isinstance(data, dict):
        return {"fetched": False, "fetch_status": err or "empty_response", "fetch_source": "loj_api", "error": err or "empty"}

    if data.get("error"):
        return {
            "fetched": False,
            "fetch_status": f"api_error:{data.get('error')}",
            "fetch_source": "loj_api",
            "error": str(data.get("error")),
        }

    loc_obj = data.get("localizedContentsOfLocale") or {}
    if not loc_obj.get("contentSections"):
        locales = (data.get("meta") or {}).get("locales") or []
        fallback_loc = next((lc for lc in locales if lc != "zh_CN"), None)
        if fallback_loc:
            _, data2, err2 = _call(fallback_loc, used_id_field)
            if not err2 and isinstance(data2, dict) and data2.get("localizedContentsOfLocale"):
                data = data2
                loc_obj = data.get("localizedContentsOfLocale") or {}

    sections = loc_obj.get("contentSections") or []
    raw_samples_list = data.get("samples") or []
    md_parts: list[str] = []
    for sec in sections:
        if not isinstance(sec, dict):
            continue
        title = str(sec.get("sectionTitle") or "").strip()
        stype = str(sec.get("type") or "Text")
        text = str(sec.get("text") or "").replace("\r\n", "\n").strip()
        if stype == "Sample":
            if text:
                md_parts.append(f"## {title or '样例说明'}\n{text}")
        elif text:
            md_parts.append(f"## {title}\n{text}" if title else text)

    raw_samples = [
        {
            "input": str(s.get("inputData") or "").replace("\r\n", "\n"),
            "output": str(s.get("outputData") or "").replace("\r\n", "\n"),
        }
        for s in raw_samples_list
        if isinstance(s, dict) and (str(s.get("inputData") or "").strip() or str(s.get("outputData") or "").strip())
    ]

    ji = data.get("judgeInfo") or {}
    time_ms = int(ji["timeLimit"]) if isinstance(ji.get("timeLimit"), (int, float)) else None
    mem_mb = int(ji["memoryLimit"]) if isinstance(ji.get("memoryLimit"), (int, float)) else None
    tags = [str(t.get("name")) for t in (data.get("tagsOfLocale") or []) if isinstance(t, dict) and t.get("name")]
    statement = "\n\n".join(md_parts).strip()
    if len(statement) > _MAX_STATEMENT_CHARS:
        statement = statement[:_MAX_STATEMENT_CHARS] + "\n\n...[truncated]"

    return {
        "fetched": bool(statement),
        "fetch_status": "ok" if statement else "empty_statement",
        "fetch_source": "loj_api",
        "locale": str(loc_obj.get("locale") or "zh_CN"),
        "raw_title": str(loc_obj.get("title") or "").strip() or None,
        "raw_statement": statement,
        "raw_samples": raw_samples,
        "time_limit_ms": time_ms,
        "memory_limit_mb": mem_mb,
        "raw_tags": tags,
        "error": None if statement else "no contentSections",
    }


def _fetch_atcoder(item: dict[str, Any], *, timeout: float) -> dict[str, Any]:
    url = str(item.get("url") or "").strip()
    if not url:
        return {"fetched": False, "fetch_status": "no_url", "fetch_source": "atcoder_html", "error": "empty url"}
    _, raw, err = _http_fetch(url, timeout=timeout)
    if err:
        return {"fetched": False, "fetch_status": err, "fetch_source": "atcoder_html", "error": err}
    page = raw.decode("utf-8", errors="replace")
    if _looks_like_challenge(page):
        return {"fetched": False, "fetch_status": "blocked_or_challenge", "fetch_source": "atcoder_html", "error": "challenge page"}

    title_m = re.search(r"<title>(.*?)</title>", page, re.DOTALL | re.IGNORECASE)
    raw_title = html.unescape(title_m.group(1)).strip() if title_m else None

    time_ms: int | None = None
    mem_mb: int | None = None
    lim_m = re.search(
        r"Time\s*Limit\s*:\s*([\d.]+)\s*sec\s*/\s*Memory\s*Limit\s*:\s*(\d+)\s*(?:MiB|MB)",
        page,
        re.IGNORECASE,
    )
    if lim_m:
        time_ms = int(round(float(lim_m.group(1)) * 1000))
        mem_mb = int(lim_m.group(2))

    stmt_div = _extract_element_by_marker(page, r'<div\b[^>]*id="task-statement"[^>]*>', "div")
    if not stmt_div:
        return {"fetched": False, "fetch_status": "parse_miss", "fetch_source": "atcoder_html", "error": "missing #task-statement"}

    locale = "en"
    chosen = _extract_element_by_marker(stmt_div, r'<span\b[^>]*class="[^"]*\blang-en\b[^"]*"[^>]*>', "span")
    if not chosen:
        chosen = _extract_element_by_marker(stmt_div, r'<span\b[^>]*class="[^"]*\blang-ja\b[^"]*"[^>]*>', "span")
        locale = "ja"
    if not chosen:
        chosen = stmt_div
        locale = "ja" if re.search(r"[\u3040-\u30ff]", stmt_div) else "en"

    # Extract paired sample inputs/outputs from <section><h3>Sample Input k</h3><pre>...</pre>
    in_map: dict[str, str] = {}
    out_map: dict[str, str] = {}
    in_order: list[str] = []
    for sec in re.findall(r"<section\b[^>]*>([\s\S]*?)</section>", chosen, re.IGNORECASE):
        hm = re.search(r"<h3\b[^>]*>([\s\S]*?)</h3>", sec, re.IGNORECASE)
        pm = re.search(r"<pre\b[^>]*>([\s\S]*?)</pre>", sec, re.IGNORECASE)
        if not hm or not pm:
            continue
        heading = html.unescape(re.sub(r"<[^>]+>", "", hm.group(1))).strip()
        pre_val = _clean_pre_text(pm.group(1))
        m_in = re.match(r"^(?:Sample\s+Input|入力例)\s*(\d*)$", heading, re.IGNORECASE)
        m_out = re.match(r"^(?:Sample\s+Output|出力例)\s*(\d*)$", heading, re.IGNORECASE)
        if m_in:
            key = m_in.group(1) or str(len(in_order) + 1)
            in_map[key] = pre_val
            if key not in in_order:
                in_order.append(key)
        elif m_out:
            key = m_out.group(1) or str(len(out_map) + 1)
            out_map[key] = pre_val

    raw_samples = [
        {"input": in_map[k], "output": out_map.get(k, "")}
        for k in in_order
        if in_map.get(k) and out_map.get(k)
    ]
    statement = _html_to_clean_markdown(chosen)
    return {
        "fetched": bool(statement),
        "fetch_status": "ok" if statement else "empty_statement",
        "fetch_source": "atcoder_html",
        "locale": locale,
        "raw_title": raw_title,
        "raw_statement": statement,
        "raw_samples": raw_samples,
        "time_limit_ms": time_ms,
        "memory_limit_mb": mem_mb,
        "raw_tags": [],
        "error": None if statement else "empty parsed markdown",
    }


def _fetch_cses(item: dict[str, Any], *, timeout: float) -> dict[str, Any]:
    url = str(item.get("url") or "").strip()
    if not url:
        return {"fetched": False, "fetch_status": "no_url", "fetch_source": "cses_html", "error": "empty url"}
    _, raw, err = _http_fetch(url, timeout=timeout)
    if err:
        return {"fetched": False, "fetch_status": err, "fetch_source": "cses_html", "error": err}
    page = raw.decode("utf-8", errors="replace")
    if _looks_like_challenge(page):
        return {"fetched": False, "fetch_status": "blocked_or_challenge", "fetch_source": "cses_html", "error": "challenge page"}

    title_m = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.DOTALL | re.IGNORECASE)
    raw_title = html.unescape(re.sub(r"<[^>]+>", "", title_m.group(1))).strip() if title_m else None

    time_ms: int | None = None
    mem_mb: int | None = None
    tm = re.search(r"Time\s+limit:\s*</b>\s*([\d.]+)\s*s", page, re.IGNORECASE)
    if tm:
        time_ms = int(round(float(tm.group(1)) * 1000))
    mm = re.search(r"Memory\s+limit:\s*</b>\s*(\d+)\s*MB", page, re.IGNORECASE)
    if mm:
        mem_mb = int(mm.group(1))

    md_div = _extract_element_by_marker(page, r'<div\b[^>]*class="[^"]*\bmd\b[^"]*"[^>]*>', "div")
    if not md_div:
        return {"fetched": False, "fetch_status": "parse_miss", "fetch_source": "cses_html", "error": "missing div.md"}

    raw_samples: list[dict[str, str]] = []
    ex_idx = re.search(r'<h1\b[^>]*id="example"[^>]*>|Example\s*</h1>', md_div, re.IGNORECASE)
    if ex_idx:
        ex_part = md_div[ex_idx.start() :]
        pres = [_clean_pre_text(p) for p in re.findall(r"<pre\b[^>]*>([\s\S]*?)</pre>", ex_part, re.IGNORECASE)]
        for i in range(0, len(pres) - 1, 2):
            if pres[i].strip() or pres[i + 1].strip():
                raw_samples.append({"input": pres[i], "output": pres[i + 1]})

    statement = _html_to_clean_markdown(md_div)
    return {
        "fetched": bool(statement),
        "fetch_status": "ok" if statement else "empty_statement",
        "fetch_source": "cses_html",
        "locale": "en",
        "raw_title": raw_title,
        "raw_statement": statement,
        "raw_samples": raw_samples,
        "time_limit_ms": time_ms,
        "memory_limit_mb": mem_mb,
        "raw_tags": [],
        "error": None if statement else "empty parsed markdown",
    }


def _fetch_usaco(item: dict[str, Any], *, timeout: float) -> dict[str, Any]:
    url = str(item.get("url") or "").strip()
    if not url:
        return {"fetched": False, "fetch_status": "no_url", "fetch_source": "usaco_html", "error": "empty url"}
    _, raw, err = _http_fetch(url, timeout=timeout)
    if err:
        return {"fetched": False, "fetch_status": err, "fetch_source": "usaco_html", "error": err}
    page = raw.decode("utf-8", errors="replace")
    if _looks_like_challenge(page):
        return {"fetched": False, "fetch_status": "blocked_or_challenge", "fetch_source": "usaco_html", "error": "challenge page"}

    h2s = [html.unescape(re.sub(r"<[^>]+>", "", h)).strip() for h in re.findall(r"<h2[^>]*>(.*?)</h2>", page, re.DOTALL | re.IGNORECASE)]
    raw_title = " - ".join([h for h in h2s[:2] if h]) or None

    body = _extract_element_by_marker(page, r'<span\b[^>]*id="probtext-text"[^>]*>', "span")
    if not body:
        body = _extract_element_by_marker(page, r'<div\b[^>]*class="[^"]*problem-text[^"]*"[^>]*>', "div")
    if not body:
        return {"fetched": False, "fetch_status": "parse_miss", "fetch_source": "usaco_html", "error": "missing #probtext-text"}

    ins = [_clean_pre_text(p) for p in re.findall(r'<pre\b[^>]*class="[^"]*\bin\b[^"]*"[^>]*>([\s\S]*?)</pre>', body, re.IGNORECASE)]
    outs = [_clean_pre_text(p) for p in re.findall(r'<pre\b[^>]*class="[^"]*\bout\b[^"]*"[^>]*>([\s\S]*?)</pre>', body, re.IGNORECASE)]
    raw_samples: list[dict[str, str]] = []
    if ins and outs:
        for i in range(min(len(ins), len(outs))):
            raw_samples.append({"input": ins[i], "output": outs[i]})
    else:
        pres = [_clean_pre_text(p) for p in re.findall(r"<pre\b[^>]*>([\s\S]*?)</pre>", body, re.IGNORECASE)]
        for i in range(0, len(pres) - 1, 2):
            raw_samples.append({"input": pres[i], "output": pres[i + 1]})

    statement = _html_to_clean_markdown(body)
    return {
        "fetched": bool(statement),
        "fetch_status": "ok" if statement else "empty_statement",
        "fetch_source": "usaco_html",
        "locale": "en",
        "raw_title": raw_title,
        "raw_statement": statement,
        "raw_samples": raw_samples,
        "time_limit_ms": 2000,
        "memory_limit_mb": 256,
        "raw_tags": [],
        "error": None if statement else "empty parsed markdown",
    }


def _fetch_codeforces(item: dict[str, Any], *, timeout: float) -> dict[str, Any]:
    url = str(item.get("url") or "").strip()
    if not url:
        return {"fetched": False, "fetch_status": "no_url", "fetch_source": "codeforces_html", "error": "empty url"}
    _, raw, err = _http_fetch(url, timeout=timeout)
    if err:
        return {"fetched": False, "fetch_status": err, "fetch_source": "codeforces_html", "error": err}
    page = raw.decode("utf-8", errors="replace")
    if _looks_like_challenge(page):
        return {"fetched": False, "fetch_status": "blocked_or_challenge", "fetch_source": "codeforces_html", "error": "challenge page"}

    stmt_div = _extract_element_by_marker(page, r'<div\b[^>]*class="problem-statement"[^>]*>', "div")
    if not stmt_div:
        return {"fetched": False, "fetch_status": "blocked_or_parse_miss", "fetch_source": "codeforces_html", "error": "missing .problem-statement"}

    title_m = re.search(r'<div\b[^>]*class="title"[^>]*>([\s\S]*?)</div>', stmt_div, re.IGNORECASE)
    raw_title = html.unescape(re.sub(r"<[^>]+>", "", title_m.group(1))).strip() if title_m else None

    time_ms: int | None = None
    mem_mb: int | None = None
    tm = re.search(r"time limit per test</div>\s*([\d.]+)\s*second", stmt_div, re.IGNORECASE)
    if tm:
        time_ms = int(round(float(tm.group(1)) * 1000))
    mm = re.search(r"memory limit per test</div>\s*(\d+)\s*megabyte", stmt_div, re.IGNORECASE)
    if mm:
        mem_mb = int(mm.group(1))

    # Extract samples from `.sample-tests`
    raw_samples: list[dict[str, str]] = []
    samples_div = _extract_element_by_marker(stmt_div, r'<div\b[^>]*class="sample-tests"[^>]*>', "div")
    if samples_div:
        in_blocks = re.findall(
            r'<div\b[^>]*class="input"[^>]*>[\s\S]*?<pre\b[^>]*>([\s\S]*?)</pre>',
            samples_div,
            re.IGNORECASE,
        )
        out_blocks = re.findall(
            r'<div\b[^>]*class="output"[^>]*>[\s\S]*?<pre\b[^>]*>([\s\S]*?)</pre>',
            samples_div,
            re.IGNORECASE,
        )
        for i in range(min(len(in_blocks), len(out_blocks))):
            inp = _clean_pre_text(in_blocks[i])
            out = _clean_pre_text(out_blocks[i])
            if inp.strip() or out.strip():
                raw_samples.append({"input": inp, "output": out})

    # Remove header & sample-tests before turning narrative body into clean Markdown
    body_html = stmt_div
    header_div = _extract_element_by_marker(body_html, r'<div\b[^>]*class="header"[^>]*>', "div")
    if header_div:
        body_html = body_html.replace(header_div, "", 1)
    if samples_div:
        body_html = body_html.replace(samples_div, "", 1)

    # Convert CF section titles to <h3> so _html_to_clean_markdown makes them ## headings
    body_html = re.sub(
        r'<div\b[^>]*class="section-title"[^>]*>([\s\S]*?)</div>',
        r"<h3>\1</h3>",
        body_html,
        flags=re.IGNORECASE,
    )
    statement = _html_to_clean_markdown(body_html)
    return {
        "fetched": bool(statement),
        "fetch_status": "ok" if statement else "empty_statement",
        "fetch_source": "codeforces_html",
        "locale": "en",
        "raw_title": raw_title,
        "raw_statement": statement,
        "raw_samples": raw_samples,
        "time_limit_ms": time_ms,
        "memory_limit_mb": mem_mb,
        "raw_tags": [],
        "error": None if statement else "empty parsed markdown",
    }


def _try_extract_pdf_text(pdf_bytes: bytes) -> str:
    """Optionally extract PDF statement text if pypdf or PyMuPDF happens to be installed."""
    try:
        import pypdf  # type: ignore[import-not-found]

        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        pages = [(pg.extract_text() or "").strip() for pg in reader.pages[:12]]
        return "\n\n".join(p for p in pages if p).strip()
    except Exception:
        pass
    try:
        import fitz  # type: ignore[import-not-found]

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        pages = [doc[i].get_text("text").strip() for i in range(min(len(doc), 12))]
        return "\n\n".join(p for p in pages if p).strip()
    except Exception:
        pass
    return ""


def _fetch_ojuz(item: dict[str, Any], *, timeout: float) -> dict[str, Any]:
    url = str(item.get("url") or "").strip()
    if not url:
        return {"fetched": False, "fetch_status": "no_url", "fetch_source": "ojuz_html", "error": "empty url"}
    _, raw, err = _http_fetch(url, timeout=timeout)
    if err:
        return {"fetched": False, "fetch_status": err, "fetch_source": "ojuz_html", "error": err}
    page = raw.decode("utf-8", errors="replace")
    if _looks_like_challenge(page):
        return {"fetched": False, "fetch_status": "blocked_or_challenge", "fetch_source": "ojuz_html", "error": "challenge page"}

    title_m = re.search(r'<div\b[^>]*class="[^"]*problem-title[^"]*"[^>]*>[\s\S]*?<h1[^>]*>([^<]+)', page, re.IGNORECASE)
    raw_title = html.unescape(title_m.group(1)).strip() if title_m else None

    time_ms: int | None = None
    mem_mb: int | None = None
    lim_m = re.search(r"<td>\s*(\d+)\s*ms\s*</td>\s*<td>\s*(\d+)\s*(?:MiB|MB)\s*</td>", page, re.IGNORECASE)
    if lim_m:
        time_ms = int(lim_m.group(1))
        mem_mb = int(lim_m.group(2))

    stmt_div = _extract_element_by_marker(page, r'<div\b[^>]*id="statement"[^>]*>', "div")
    pdf_url: str | None = None
    pdf_m = re.search(r'viewer\.html\?file=([^&"\']+)', stmt_div, re.IGNORECASE)
    if pdf_m:
        pdf_url = urllib.parse.unquote(html.unescape(pdf_m.group(1)))

    statement = ""
    if pdf_url:
        _, pdf_raw, pdf_err = _http_fetch(pdf_url, timeout=timeout)
        if not pdf_err and pdf_raw[:4] == b"%PDF":
            extracted = _try_extract_pdf_text(pdf_raw)
            if extracted:
                statement = extracted[:_MAX_STATEMENT_CHARS]
    elif stmt_div:
        statement = _html_to_clean_markdown(stmt_div)

    if statement:
        return {
            "fetched": True,
            "fetch_status": "ok",
            "fetch_source": "ojuz_pdf" if pdf_url else "ojuz_html",
            "locale": "en",
            "raw_title": raw_title,
            "raw_statement": statement,
            "raw_samples": [],
            "time_limit_ms": time_ms,
            "memory_limit_mb": mem_mb,
            "raw_tags": [],
            "statement_pdf_url": pdf_url,
            "error": None,
        }

    return {
        "fetched": False,
        "fetch_status": "pdf_only" if pdf_url else "empty_statement",
        "fetch_source": "ojuz_html",
        "locale": "en",
        "raw_title": raw_title,
        "raw_statement": "",
        "raw_samples": [],
        "time_limit_ms": time_ms,
        "memory_limit_mb": mem_mb,
        "raw_tags": [],
        "statement_pdf_url": pdf_url,
        "error": "PDF statement requires optional pypdf/PyMuPDF parser" if pdf_url else "empty #statement",
    }


# ---------------------------------------------------------------------------
# Legacy Inventory Lookup & Dispatcher
# ---------------------------------------------------------------------------
def load_legacy_index(path: Path | None) -> tuple[dict[tuple[str, str, str], dict[str, Any]], dict[str, dict[str, Any]]]:
    by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    by_pid: dict[str, dict[str, Any]] = {}
    if path is None or not path.exists():
        return by_key, by_pid
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw.get("items") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    for it in items:
        if not isinstance(it, dict):
            continue
        src = str(it.get("source") or "").strip().lower()
        dom = str(it.get("domain") or "").strip().lower()
        pid = str(it.get("pid") or "").strip()
        if pid:
            by_key[(src, dom, pid.upper())] = it
            by_pid.setdefault(pid.upper(), it)
    return by_key, by_pid


def _lookup_legacy(
    item: dict[str, Any],
    legacy_by_key: dict[tuple[str, str, str], dict[str, Any]],
    legacy_by_pid: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    uid = str(item.get("source_uid") or "")
    parts = uid.split(":")
    if len(parts) >= 4 and parts[0] == "leg":
        hit = legacy_by_key.get((parts[1].lower(), parts[2].lower(), parts[3].upper()))
        if hit:
            return hit
        hit = legacy_by_pid.get(parts[3].upper())
        if hit:
            return hit
    code = str(item.get("code") or "")
    if code.upper().startswith("LEG_"):
        return legacy_by_pid.get(code[4:].upper())
    return None


def prefetch_single_item(
    item: dict[str, Any],
    *,
    legacy_by_key: dict[tuple[str, str, str], dict[str, Any]],
    legacy_by_pid: dict[str, dict[str, Any]],
    timeout: float = 15.0,
) -> dict[str, Any]:
    uid = str(item.get("source_uid") or "")
    url = str(item.get("url") or "").strip()
    host = urllib.parse.urlparse(url).netloc.lower() if url else ""

    base: dict[str, Any] = {
        "queue_id": item.get("queue_id"),
        "batch_id": item.get("batch_id"),
        "code": item.get("code"),
        "source": item.get("source"),
        "sub_source": item.get("sub_source"),
        "source_uid": uid,
        "orig_title": item.get("orig_title"),
        "url": url,
        "target_phase": item.get("target_phase"),
        "primary_kp": item.get("primary_kp"),
        "difficulty_rating": item.get("difficulty_rating"),
        "fetched": False,
        "fetch_status": "local_spec",
        "fetch_source": "none",
        "locale": None,
        "raw_title": item.get("orig_title"),
        "raw_statement": "",
        "raw_samples": [],
        "time_limit_ms": None,
        "memory_limit_mb": None,
        "raw_tags": list(item.get("tags") or []),
        "statement_pdf_url": None,
        "legacy_meta": None,
        "error": None,
    }

    # 1. Legacy OJ unimported candidate (`leg:*`)
    if uid.startswith("leg:") or str(item.get("sub_source") or "").startswith("legacy_"):
        leg = _lookup_legacy(item, legacy_by_key, legacy_by_pid)
        if leg:
            merged_tags = list(dict.fromkeys([*(item.get("tags") or []), *(leg.get("tags") or [])]))
            base.update(
                {
                    "fetched": False,
                    "fetch_status": "legacy_inventory",
                    "fetch_source": "legacy_oj_unimported",
                    "raw_title": str(leg.get("title") or item.get("orig_title") or ""),
                    "raw_tags": merged_tags,
                    "legacy_meta": {
                        "source": leg.get("source"),
                        "domain": leg.get("domain"),
                        "pid": leg.get("pid"),
                        "doc_id": leg.get("doc_id"),
                        "title": leg.get("title"),
                        "category": leg.get("category"),
                        "tags": leg.get("tags") or [],
                        "has_testdata": bool(leg.get("has_testdata")),
                        "has_solution": bool(leg.get("has_solution")),
                    },
                }
            )
        else:
            base["fetch_status"] = "legacy_not_found"
        return base

    # 2. Local curated / adapted specs without external URL (`elite_mock:*`, `ccf_adapt:*`)
    if not url:
        return base

    # 3. Route by host / uid prefix
    if uid.startswith("loj:") or host.endswith("loj.ac"):
        res = _fetch_loj(item, timeout=timeout)
    elif host.endswith("atcoder.jp") or uid.startswith(("atcoder:", "atcoder_joi:")):
        res = _fetch_atcoder(item, timeout=timeout)
    elif host.endswith("cses.fi") or uid.startswith("cses:"):
        res = _fetch_cses(item, timeout=timeout)
    elif host.endswith("usaco.org") or uid.startswith("usaco:"):
        res = _fetch_usaco(item, timeout=timeout)
    elif host.endswith("codeforces.com") or uid.startswith("cf:"):
        res = _fetch_codeforces(item, timeout=timeout)
    elif host.endswith("oj.uz") or uid.startswith("ojuz:"):
        res = _fetch_ojuz(item, timeout=timeout)
    else:
        res = {"fetched": False, "fetch_status": "unsupported_host", "fetch_source": host or "unknown", "error": f"unsupported host: {host}"}

    merged_tags = list(dict.fromkeys([*(item.get("tags") or []), *(res.get("raw_tags") or [])]))
    base.update(res)
    base["raw_tags"] = merged_tags
    if not base.get("raw_title"):
        base["raw_title"] = item.get("orig_title")
    return base


def prefetch_batch(
    batch_id: str,
    batch_items: list[dict[str, Any]],
    *,
    out_dir: Path,
    legacy_by_key: dict[tuple[str, str, str], dict[str, Any]],
    legacy_by_pid: dict[str, dict[str, Any]],
    workers: int = 4,
    timeout: float = 15.0,
    force: bool = False,
) -> dict[str, Any]:
    t0 = time.monotonic()
    out_path = out_dir / f"{batch_id}.json"

    # Resume existing fetched entries unless --force
    cached_by_qid: dict[str, dict[str, Any]] = {}
    if not force and out_path.exists():
        try:
            old = json.loads(out_path.read_text(encoding="utf-8"))
            for row in old.get("items") or []:
                if isinstance(row, dict) and row.get("fetched") and row.get("queue_id"):
                    cached_by_qid[str(row["queue_id"])] = row
        except Exception:
            cached_by_qid = {}

    def _work(it: dict[str, Any]) -> dict[str, Any]:
        qid = str(it.get("queue_id") or "")
        if qid and qid in cached_by_qid:
            return cached_by_qid[qid]
        return prefetch_single_item(
            it,
            legacy_by_key=legacy_by_key,
            legacy_by_pid=legacy_by_pid,
            timeout=timeout,
        )

    max_workers = max(1, min(int(workers or 4), 8))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = list(pool.map(_work, batch_items))

    by_status = Counter(str(r.get("fetch_status") or "unknown") for r in results)
    by_host = Counter(
        (urllib.parse.urlparse(str(r.get("url") or "")).netloc.lower() or "(local)")
        for r in results
    )
    fetched_cnt = sum(1 for r in results if r.get("fetched"))
    with_samples_cnt = sum(1 for r in results if r.get("raw_samples"))
    local_spec_cnt = sum(1 for r in results if r.get("fetch_status") == "local_spec")
    legacy_cnt = sum(1 for r in results if r.get("fetch_status") == "legacy_inventory")
    external_cnt = len(results) - local_spec_cnt - legacy_cnt
    failed_cnt = max(0, external_cnt - fetched_cnt)

    payload = {
        "batch_id": batch_id,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": {
            "total": len(results),
            "external_urls": external_cnt,
            "fetched": fetched_cnt,
            "with_samples": with_samples_cnt,
            "local_spec": local_spec_cnt,
            "legacy_inventory": legacy_cnt,
            "failed_or_skipped": failed_cnt,
            "external_hit_rate": round(fetched_cnt / external_cnt, 4) if external_cnt else 1.0,
            "elapsed_seconds": round(time.monotonic() - t0, 2),
            "by_status": dict(by_status),
            "by_host": dict(by_host),
        },
        "items": results,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = out_dir / f".{batch_id}.json.tmp"
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp_path.replace(out_path)
    return payload


def _parse_batch_ids(raw_args: list[str]) -> list[str]:
    out: list[str] = []
    for tok in raw_args:
        for part in tok.split(","):
            bid = part.strip()
            if bid and bid not in out:
                out.append(bid)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(
        description="V7 Stage 3B Read-Only Problem Statement & Sample Prefetcher."
    )
    parser.add_argument(
        "--queue",
        type=Path,
        default=_DEFAULT_QUEUE,
        help="Path to factory_queue_coding.json",
    )
    parser.add_argument(
        "--legacy-inventory",
        type=Path,
        default=_DEFAULT_LEGACY,
        help="Path to legacy_oj_unimported.json",
    )
    parser.add_argument(
        "--batch-ids",
        nargs="+",
        required=True,
        help="Batch IDs to prefetch (comma-separated or space-separated, e.g. pub_002,pub_003,exam_001,exam_002).",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=_DEFAULT_OUT_DIR,
        help="Output directory for per-batch prefetch cache JSONs.",
    )
    parser.add_argument("--workers", type=int, default=4, help="Concurrent HTTP workers (1..8).")
    parser.add_argument("--timeout", type=float, default=15.0, help="Per-request HTTP timeout in seconds.")
    parser.add_argument("--force", action="store_true", help="Re-fetch even if already cached.")
    args = parser.parse_args()

    batch_ids = _parse_batch_ids(args.batch_ids)
    if not batch_ids:
        print("No valid batch_ids supplied.", file=sys.stderr)
        sys.exit(2)

    q_data = json.loads(args.queue.read_text(encoding="utf-8"))
    all_items = list(q_data.get("public_items") or []) + list(q_data.get("exam_reserved_items") or [])
    by_batch: dict[str, list[dict[str, Any]]] = {}
    for it in all_items:
        bid = str(it.get("batch_id") or "")
        if bid:
            by_batch.setdefault(bid, []).append(it)

    legacy_by_key, legacy_by_pid = load_legacy_index(args.legacy_inventory)

    overall: dict[str, Any] = {"batches": {}, "totals": {"items": 0, "external_urls": 0, "fetched": 0, "with_samples": 0, "local_spec": 0, "legacy_inventory": 0, "failed_or_skipped": 0}}
    for bid in batch_ids:
        b_items = by_batch.get(bid)
        if not b_items:
            print(f"[WARN] batch_id '{bid}' not found in {args.queue}", file=sys.stderr)
            continue
        res = prefetch_batch(
            bid,
            b_items,
            out_dir=args.out_dir,
            legacy_by_key=legacy_by_key,
            legacy_by_pid=legacy_by_pid,
            workers=args.workers,
            timeout=args.timeout,
            force=args.force,
        )
        s = res["summary"]
        overall["batches"][bid] = s
        overall["totals"]["items"] += s["total"]
        overall["totals"]["external_urls"] += s["external_urls"]
        overall["totals"]["fetched"] += s["fetched"]
        overall["totals"]["with_samples"] += s["with_samples"]
        overall["totals"]["local_spec"] += s["local_spec"]
        overall["totals"]["legacy_inventory"] += s["legacy_inventory"]
        overall["totals"]["failed_or_skipped"] += s["failed_or_skipped"]

    ext = overall["totals"]["external_urls"]
    overall["totals"]["external_hit_rate"] = round(overall["totals"]["fetched"] / ext, 4) if ext else 1.0
    print(json.dumps(overall, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
