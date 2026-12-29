from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

# V7.1 canonical student quality-gate audit status sets
VERIFIED_AUDIT_STATUSES: tuple[str, ...] = ("verified", "approved")
BLOCKED_AUDIT_STATUSES: tuple[str, ...] = ("needs_fix", "needs_revision", "rejected")

SOURCE_CATALOG: tuple[tuple[str, str], ...] = (
    ("ccf_gesp", "CCF / GESP 真题"),
    ("codeforces", "Codeforces 精选"),
    ("atcoder", "AtCoder"),
    ("usaco_intl", "USACO / 国际赛"),
    ("loj_cses", "LOJ / CSES 经典"),
    ("oi_mock", "国内模拟 / 原创"),
    ("legacy_bank", "存量题库精选"),
)

SOURCE_LABELS: dict[str, str] = dict(SOURCE_CATALOG)
SOURCE_ORDER: dict[str, int] = {key: idx for idx, (key, _) in enumerate(SOURCE_CATALOG)}

SOURCE_FILTER_ALIASES: dict[str, str] = {
    **{key: key for key, _ in SOURCE_CATALOG},
    "ccf": "ccf_gesp",
    "gesp": "ccf_gesp",
    "csp": "ccf_gesp",
    "noip": "ccf_gesp",
    "cf": "codeforces",
    "at": "atcoder",
    "usaco": "usaco_intl",
    "intl": "usaco_intl",
    "joi": "usaco_intl",
    "ojuz": "usaco_intl",
    "loj": "loj_cses",
    "cses": "loj_cses",
    "mock": "oi_mock",
    "original": "oi_mock",
    "legacy": "legacy_bank",
}

ALLOWED_PUBLIC_SOURCE_HOSTS: frozenset[str] = frozenset(
    {
        "atcoder.jp",
        "codeforces.com",
        "loj.ac",
        "cses.fi",
        "usaco.org",
        "oj.uz",
        "luogu.com.cn",
        "www.luogu.com.cn",
        "gesp.ccf.org.cn",
        "noi.cn",
        "www.noi.cn",
        "qoj.ac",
        "uoj.ac",
        "vjudge.net",
        "ac.nowcoder.com",
    }
)

# Forbidden internal handles / private or server IP patterns that must never leak to teachers/UI
_INTERNAL_LEAK_RE = re.compile(
    r"(?:"
    r"qycode|truing|changdejixun|ybttg|localhost|"
    r"\b(?:127|10)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b|"
    r"\b192\.168\.\d{1,3}\.\d{1,3}\b|"
    r"\b172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}\b|"
    r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b"
    r")",
    re.IGNORECASE,
)

# Canonical classification prefixes / series shared 1:1 between Python and SQL CASE expressions
_ATCODER_PID_PREFIXES = ("AT_", "ABC", "ARC", "AGC", "EDPC")
_USACO_INTL_PID_PREFIXES = ("USACO_", "OJUZ_", "JOI_", "COCI_", "EJOI_", "IOI_")
_LOJ_CSES_PID_PREFIXES = ("LOJ", "CSES")
_CCF_GESP_PID_PREFIXES = (
    "V7CCF_",
    "V7G1_",
    "V7G2_",
    "V7G3_",
    "V7G4_",
    "V7G5_",
    "V7G6_",
    "V7G7_",
    "V7G8_",
    "V7CSPS",
    "V7CSPJ",
    "GESP",
    "CSPJ",
    "CSPS",
    "NOIP",
    "CSP",
)
_OI_MOCK_PID_PREFIXES = ("V7EXM_", "V7PUB_")

_CCF_GESP_SERIES_PREFIXES = ("ccf", "v7_gesp", "v7_csp")
_CCF_GESP_SERIES_EXACT = ("gesp", "csp_j", "csp_s", "noip", "thupc")
_USACO_INTL_SERIES_PREFIXES = ("usaco", "international_oi")
_USACO_INTL_SERIES_EXACT = ("joi", "ojuz", "coci", "ejoi", "ioi", "boi", "ceoi")
_LOJ_CSES_SERIES_PREFIXES = ("loj", "cses")
_LOJ_CSES_SERIES_EXACT = ("libreoj",)
_OI_MOCK_SERIES_EXACT = (
    "oi_elite_mock",
    "mock_exam",
    "v5_curated_original",
    "original",
    "curated_original",
    "elite_mock",
    "v7_original",
)

_PUBLIC_PID_UID_RE = re.compile(
    r"^(?:"
    r"CF\d{1,5}[A-Z]\d?|"
    r"A[BRG]C\d{2,4}_?[A-Z]\d?|"
    r"EDPC_[A-Z0-9_]+|"
    r"LOJ_?\d+|"
    r"CSES_?\d+|"
    r"USACO_[A-Z0-9_]+|"
    r"OJUZ_[A-Z0-9_]+|"
    r"JOI_[A-Z0-9_]+|"
    r"COCI_[A-Z0-9_]+|"
    r"EJOI_[A-Z0-9_]+|"
    r"IOI_[A-Z0-9_]+|"
    r"GESP[A-Z0-9_]+|"
    r"CSPJ[A-Z0-9_]+|"
    r"CSPS[A-Z0-9_]+|"
    r"NOIP[A-Z0-9_]+|"
    r"CSP[A-Z0-9_]+|"
    r"V7CCF_[A-Z0-9_]+|"
    r"V7G[1-8]_[A-Z0-9_]+|"
    r"V7CSPS[A-Z0-9_]*|"
    r"V7CSPJ[A-Z0-9_]*|"
    r"V7EXM_[A-Z0-9_]+|"
    r"V7PUB_[A-Z0-9_]+"
    r")$"
)
_PUBLIC_COMPETITION_TOKEN_RE = re.compile(r"^(?:GESP|CSPJ|CSPS|NOIP|CSP)[A-Z0-9_]+$")


def contains_internal_handle(value: str | None) -> bool:
    if not value:
        return False
    return bool(_INTERNAL_LEAK_RE.search(value))


def normalize_source_filter_key(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = raw.strip().lower()
    if not cleaned:
        return None
    return SOURCE_FILTER_ALIASES.get(cleaned, cleaned)


def classify_problem_source_key(
    source_series: str | None,
    pid: str | None = None,
) -> str:
    """Classify a problem into one of the canonical teacher source keys (1:1 parity with SQL CASE)."""
    ss = (source_series or "").strip().lower()
    pid_u = (pid or "").strip().upper()

    # Priority 1: unambiguous pid prefixes (handles missing source_series or legacy overrides)
    if pid_u.startswith("LEG_GESP"):
        return "ccf_gesp"
    if pid_u.startswith("LEG_"):
        return "legacy_bank"
    if pid_u.startswith(_ATCODER_PID_PREFIXES):
        return "atcoder"
    if pid_u.startswith(_USACO_INTL_PID_PREFIXES):
        return "usaco_intl"
    if pid_u.startswith(_LOJ_CSES_PID_PREFIXES):
        return "loj_cses"
    if pid_u.startswith("CF"):
        return "codeforces"
    if pid_u.startswith(_CCF_GESP_PID_PREFIXES):
        return "ccf_gesp"
    if pid_u.startswith(_OI_MOCK_PID_PREFIXES):
        return "oi_mock"

    # Priority 2: explicit source_series mapping
    if ss.startswith("atcoder"):
        return "atcoder"
    if ss.startswith("codeforces") or ss == "cf":
        return "codeforces"
    if ss.startswith(_CCF_GESP_SERIES_PREFIXES) or ss in _CCF_GESP_SERIES_EXACT:
        return "ccf_gesp"
    if ss.startswith(_USACO_INTL_SERIES_PREFIXES) or ss in _USACO_INTL_SERIES_EXACT:
        return "usaco_intl"
    if ss.startswith(_LOJ_CSES_SERIES_PREFIXES) or ss in _LOJ_CSES_SERIES_EXACT:
        return "loj_cses"
    if ss in _OI_MOCK_SERIES_EXACT:
        return "oi_mock"

    return "legacy_bank"


def problem_source_key_sql_expr():
    """SQLAlchemy CASE expression mirroring classify_problem_source_key 1:1 (PostgreSQL & SQLite safe)."""
    from sqlalchemy import case, func, or_

    from app.models.entities import Problem

    ss = func.lower(func.coalesce(Problem.source_series, ""))
    pid_u = func.upper(func.coalesce(Problem.pid, ""))

    def _starts_any(col: Any, prefixes: tuple[str, ...]):
        return or_(*(col.startswith(pf, autoescape=True) for pf in prefixes))

    return case(
        # Priority 1: unambiguous pid prefixes
        (pid_u.startswith("LEG_GESP", autoescape=True), "ccf_gesp"),
        (pid_u.startswith("LEG_", autoescape=True), "legacy_bank"),
        (_starts_any(pid_u, _ATCODER_PID_PREFIXES), "atcoder"),
        (_starts_any(pid_u, _USACO_INTL_PID_PREFIXES), "usaco_intl"),
        (_starts_any(pid_u, _LOJ_CSES_PID_PREFIXES), "loj_cses"),
        (pid_u.startswith("CF", autoescape=True), "codeforces"),
        (_starts_any(pid_u, _CCF_GESP_PID_PREFIXES), "ccf_gesp"),
        (_starts_any(pid_u, _OI_MOCK_PID_PREFIXES), "oi_mock"),
        # Priority 2: explicit source_series mapping
        (ss.startswith("atcoder", autoescape=True), "atcoder"),
        (or_(ss.startswith("codeforces", autoescape=True), ss == "cf"), "codeforces"),
        (
            or_(_starts_any(ss, _CCF_GESP_SERIES_PREFIXES), ss.in_(_CCF_GESP_SERIES_EXACT)),
            "ccf_gesp",
        ),
        (
            or_(_starts_any(ss, _USACO_INTL_SERIES_PREFIXES), ss.in_(_USACO_INTL_SERIES_EXACT)),
            "usaco_intl",
        ),
        (
            or_(_starts_any(ss, _LOJ_CSES_SERIES_PREFIXES), ss.in_(_LOJ_CSES_SERIES_EXACT)),
            "loj_cses",
        ),
        (ss.in_(_OI_MOCK_SERIES_EXACT), "oi_mock"),
        else_="legacy_bank",
    )


def sanitize_public_source_url(raw_url: str | None) -> str | None:
    """Allow only verified public HTTPS problem URLs on known OJ domains; reject IPs/internal hosts."""
    if not raw_url:
        return None
    s = str(raw_url).strip()
    if not s or contains_internal_handle(s):
        return None
    try:
        parsed = urlparse(s)
    except Exception:
        return None
    if parsed.scheme.lower() != "https":
        return None
    if parsed.username or parsed.password:
        return None
    host = (parsed.hostname or "").strip().lower()
    if host not in ALLOWED_PUBLIC_SOURCE_HOSTS:
        return None
    return s


def derive_public_source_url(pid: str | None, source_uid: str | None = None) -> str | None:
    """Deterministically derive verified public https:// OJ links from canonical pid/source_uid."""
    candidates = [c for c in ((pid or "").strip().upper(), (source_uid or "").strip().upper()) if c]
    for token in candidates:
        m = re.fullmatch(r"CF(\d{1,5})([A-Z]\d?)", token)
        if m:
            return f"https://codeforces.com/problemset/problem/{m.group(1)}/{m.group(2)}"
        m = re.fullmatch(r"(?:AT_)?(A[BRG]C\d{3})_([A-Z]\d?)", token)
        if m:
            contest = m.group(1).lower()
            task = m.group(2).lower()
            return f"https://atcoder.jp/contests/{contest}/tasks/{contest}_{task}"
        m = re.fullmatch(r"(A[BRG]C\d{3})([A-Z])", token)
        if m:
            contest = m.group(1).lower()
            task = m.group(2).lower()
            return f"https://atcoder.jp/contests/{contest}/tasks/{contest}_{task}"
        m = re.fullmatch(r"LOJ_?(\d+)", token)
        if m:
            return f"https://loj.ac/p/{m.group(1)}"
        m = re.fullmatch(r"CSES_?(\d+)", token)
        if m:
            return f"https://cses.fi/problemset/task/{m.group(1)}"
        m = re.fullmatch(r"USACO_[A-Z0-9_]+_(\d{2,5})", token)
        if m:
            return f"https://usaco.org/index.php?page=viewproblem2&cpid={m.group(1)}"
    return None


def clean_source_uid(
    raw_uid: str | None,
    pid: str | None = None,
    source_key: str | None = None,
) -> str | None:
    """Return a clean human-readable original problem ID (e.g. ABC133_E, CF1700C, LOJ41190) or None."""
    pid_u = (pid or "").strip().upper()
    raw = (raw_uid or "").strip()

    if raw:
        low = raw.lower()
        # Strip structured V7 queue prefixes cleanly
        if low.startswith("leg:"):
            tail = raw.rsplit(":", 1)[-1].strip().upper()
            if _PUBLIC_COMPETITION_TOKEN_RE.fullmatch(tail) and not contains_internal_handle(tail):
                return tail
            raw = ""
        elif low.startswith("atcoder:"):
            raw = raw.split(":", 1)[1].strip().upper()
        elif low.startswith("atcoder_joi:"):
            raw = raw.split(":", 1)[1].strip().upper()
        elif low.startswith("cf:"):
            tail = raw.split(":", 1)[1].strip().upper()
            raw = tail if tail.startswith("CF") else f"CF{tail}"
        elif low.startswith("loj:"):
            tail = raw.split(":", 1)[1].strip().upper()
            raw = tail if tail.startswith("LOJ") else f"LOJ{tail}"
        elif low.startswith("cses:"):
            tail = raw.split(":", 1)[1].strip().upper()
            raw = tail if tail.startswith("CSES") else f"CSES_{tail}"
        elif low.startswith("usaco:"):
            tail = raw.split(":", 1)[1].strip().upper()
            raw = pid_u if pid_u.startswith("USACO_") else f"USACO_{tail}"
        elif low.startswith("ojuz:"):
            tail = raw.split(":", 1)[1].strip().upper()
            raw = pid_u if pid_u.startswith("OJUZ_") else f"OJUZ_{tail}"
        elif low.startswith(("elite_mock:", "ccf_adapt:")):
            raw = raw.rsplit(":", 1)[-1].strip().upper()
        elif low.startswith("v7_obj_") and pid_u.startswith("V7"):
            raw = pid_u

        if raw and not contains_internal_handle(raw) and not raw.lower().startswith(("http://", "https://")):
            if raw.upper().startswith("AT_"):
                raw = raw[3:].upper()
            return raw[:80]

    # Fallback inference from pid for already-imported problems
    if pid_u and not contains_internal_handle(pid_u):
        if pid_u.startswith("AT_") and len(pid_u) > 3:
            return pid_u[3:]
        if pid_u.startswith("LEG_GESP"):
            return pid_u[4:]
        if _PUBLIC_PID_UID_RE.fullmatch(pid_u):
            return pid_u

    return None


def sanitize_source_series(source_series: str | None) -> str:
    raw = (source_series or "").strip()
    if not raw:
        return "original"
    if contains_internal_handle(raw):
        return "legacy_bank"
    return raw[:64]


def build_source_meta_from_item(item: dict[str, Any]) -> dict[str, Any]:
    """Extract clean, non-leaking source_meta dict from an importer batch item for Problem.eval_spec."""
    pid = str(item.get("pid") or item.get("code") or "").strip()
    raw_series = item.get("source_series") or item.get("source")
    source_key = classify_problem_source_key(str(raw_series or ""), pid)

    raw_source = str(item.get("source") or "").strip()
    raw_sub = str(item.get("sub_source") or "").strip()
    raw_uid = str(item.get("source_uid") or "").strip()
    raw_url = str(item.get("url") or item.get("source_url") or "").strip()

    clean_uid = clean_source_uid(raw_uid, pid, source_key)
    clean_url = sanitize_public_source_url(raw_url) or derive_public_source_url(pid, clean_uid)

    meta: dict[str, Any] = {}
    if raw_source and not contains_internal_handle(raw_source):
        meta["source"] = raw_source[:64]
    if raw_sub and not contains_internal_handle(raw_sub):
        meta["sub_source"] = raw_sub[:80]
    if clean_uid:
        meta["source_uid"] = clean_uid
    if clean_url:
        meta["source_url"] = clean_url
    return meta


def resolve_problem_source(
    *,
    source_series: str | None,
    pid: str | None,
    slug: str | None = None,
    eval_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve unified teacher-facing problem source fields with zero internal handle leaks."""
    _ = slug  # Reserved; never expose internal slug prefixes (e.g. qy-*) in source metadata
    safe_series = sanitize_source_series(source_series)
    source_key = classify_problem_source_key(safe_series, pid)
    source_label = SOURCE_LABELS.get(source_key, "存量题库精选")

    meta = eval_spec.get("source_meta") if isinstance(eval_spec, dict) else None
    raw_uid = meta.get("source_uid") if isinstance(meta, dict) else None
    raw_url = meta.get("source_url") if isinstance(meta, dict) else None

    source_uid = clean_source_uid(str(raw_uid) if raw_uid else None, pid, source_key)
    source_url = sanitize_public_source_url(str(raw_url) if raw_url else None) or derive_public_source_url(
        pid, source_uid
    )

    return {
        "source_key": source_key,
        "source_label": source_label,
        "source_series": safe_series,
        "source_uid": source_uid,
        "source_url": source_url,
    }


def format_source_breakdown(counts_by_key: dict[str, int]) -> list[dict[str, Any]]:
    """Format SQL GROUP BY source counts into canonical ordered list[{key, label, count}]."""
    out: list[dict[str, Any]] = []
    for key, label in SOURCE_CATALOG:
        cnt = int(counts_by_key.get(key) or 0)
        if cnt > 0:
            out.append({"key": key, "label": label, "count": cnt})
    for key, cnt in sorted(counts_by_key.items()):
        if key not in SOURCE_LABELS and int(cnt or 0) > 0:
            out.append({"key": key, "label": key, "count": int(cnt)})
    return out
