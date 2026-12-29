from __future__ import annotations

import asyncio
import json
import re
import shutil
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.entities import (
    AIUsageLog,
    KnowledgeNode,
    Problem,
    ProblemKnowledgeNode,
    ProblemSolution,
    Track,
    User,
)
from app.services.adaptive_engine import invalidate_track_cache
from app.services.ai_gateway import (
    _provider_is_callable,
    call_openai_compatible,
    resolve_provider,
)
from app.services.hydro_parser import _safe_slug
from app.services.judge_client import judge_client
from app.services.normalizers import (
    normalize_dimension_weights,
    normalize_six_part_analysis,
)

CF_ID_RE = re.compile(r"(?:cf)?\s*(\d{3,4})\s*([a-zA-Z]\d?)", re.IGNORECASE)
ATCODER_ID_RE = re.compile(r"(a[brcg]c\d{3}_[a-z]\d?)", re.IGNORECASE)

_CF_INDEX_CACHE: dict[str, tuple[str, int, list[str]]] = {}
_CF_INDEX_EXPIRES_AT: float = 0.0


def _extract_cf_code(identifier: str | None, url: str | None) -> tuple[int, str] | None:
    src = f"{identifier or ''} {url or ''}"
    m = re.search(r"/problem/(\d{3,4})/([A-Za-z]\d?)", src)
    if not m:
        m = CF_ID_RE.search(src)
    if not m:
        return None
    return int(m.group(1)), m.group(2).upper()


async def _lookup_cf_public_api(contest_id: int, index: str) -> dict[str, Any] | None:
    """Query official public Codeforces problemset API using an in-memory 1-hour compact index."""
    global _CF_INDEX_CACHE, _CF_INDEX_EXPIRES_AT
    code = f"{contest_id}{index.upper()}"
    cache_key = f"cf_meta:{code}"
    cached = await cache.get_json(cache_key)
    if cached is not None:
        return cached

    now = time.monotonic()
    if now >= _CF_INDEX_EXPIRES_AT or not _CF_INDEX_CACHE:
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0)) as client:
                resp = await client.get("https://codeforces.com/api/problemset.problems")
                if resp.status_code == 200:
                    data = resp.json()
                    if data.get("status") == "OK":
                        compact: dict[str, tuple[str, int, list[str]]] = {}
                        for p in data.get("result", {}).get("problems", []):
                            cid = p.get("contestId")
                            idx = str(p.get("index") or "").upper()
                            if cid and idx:
                                compact[f"{cid}{idx}"] = (
                                    str(p.get("name") or f"CF{cid}{idx}"),
                                    int(p.get("rating") or 1200),
                                    [str(t) for t in (p.get("tags") or [])],
                                )
                        _CF_INDEX_CACHE = compact
                        _CF_INDEX_EXPIRES_AT = now + 3600.0
        except Exception:
            return None

    hit = _CF_INDEX_CACHE.get(code)
    if hit is None:
        return None
    found = {"title": hit[0], "rating": hit[1], "tags": hit[2]}
    await cache.set_json(cache_key, found, ttl=3600)
    return found


async def fetch_problem_source(
    db: AsyncSession,
    *,
    tenant_id: str,
    source: str,
    identifier: str | None = None,
    url: str | None = None,
    raw_text: str | None = None,
) -> dict[str, Any]:
    ident = (identifier or "").strip()
    src_url = (url or "").strip()

    if source in ("paste", "original"):
        return {
            "source": source,
            "identifier": ident or "ORIGINAL",
            "local_hit": False,
            "local_problem_id": None,
            "needs_manual_paste": False,
            "title": ident or "自创竞赛新题",
            "raw_statement": (raw_text or "").strip(),
            "samples": [],
            "difficulty_rating": 1100,
            "source_tags": [],
            "time_limit_ms": 1000,
            "memory_limit_mb": 256,
            "message": "已载入原文/原创编辑模式，可直接点击 AI 解析打标",
        }

    if source == "codeforces":
        cf = _extract_cf_code(ident, src_url)
        if cf is None:
            raise AppError(422, "请输入合法的 Codeforces 题号（如 1920A）或题目 URL", "VALIDATION_ERROR")
        cid, idx = cf
        cf_code = f"{cid}{idx}"
        # 1. Exact local imported CF library hit FIRST (no substring false matches like 100A -> 1100A!)
        cf_low = cf_code.lower()
        local_prob = (
            await db.execute(
                select(Problem)
                .where(
                    Problem.tenant_id == tenant_id,
                    or_(
                        func.upper(Problem.pid).in_([f"CF{cf_code}", cf_code, f"CF-{cf_code}"]),
                        func.lower(Problem.slug).in_(
                            [
                                f"cf-{cf_low}",
                                f"cf{cf_low}",
                                f"qy-cf{cf_low}",
                                f"qy-cf-{cf_low}",
                                f"codeforces-{cf_low}",
                            ]
                        ),
                    ),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if local_prob is not None:
            return {
                "source": "codeforces",
                "identifier": cf_code,
                "local_hit": True,
                "local_problem_id": local_prob.id,
                "needs_manual_paste": False,
                "title": local_prob.title,
                "raw_statement": local_prob.content_md,
                "samples": local_prob.samples or [],
                "difficulty_rating": int(local_prob.difficulty_rating or 1100),
                "source_tags": local_prob.tags or [],
                "time_limit_ms": local_prob.time_limit_ms,
                "memory_limit_mb": local_prob.memory_limit_mb,
                "message": f"已秒命中本地 CF 题库 ({local_prob.pid})",
            }

        # 2. Official Codeforces public API for metadata (never bypasses Cloudflare HTML gates)
        api_meta = await _lookup_cf_public_api(cid, idx)
        official_url = f"https://codeforces.com/problemset/problem/{cid}/{idx}"
        if api_meta is not None:
            return {
                "source": "codeforces",
                "identifier": cf_code,
                "local_hit": False,
                "local_problem_id": None,
                "needs_manual_paste": True,
                "title": f"CF{cf_code} {api_meta['title']}",
                "raw_statement": "",
                "samples": [],
                "difficulty_rating": api_meta["rating"],
                "source_tags": api_meta["tags"],
                "time_limit_ms": 2000,
                "memory_limit_mb": 256,
                "official_url": official_url,
                "message": "已通过 CF 官方 API 同步标题、Rating 与标签；请粘贴题面原文与样例以完成 AI 精翻与造数据",
            }
        return {
            "source": "codeforces",
            "identifier": cf_code,
            "local_hit": False,
            "local_problem_id": None,
            "needs_manual_paste": True,
            "title": f"CF{cf_code}",
            "raw_statement": (raw_text or "").strip(),
            "samples": [],
            "difficulty_rating": 1200,
            "source_tags": ["codeforces"],
            "time_limit_ms": 2000,
            "memory_limit_mb": 256,
            "official_url": official_url,
            "message": "本地未命中且上游受限，已自动切换至粘贴原文模式",
        }

    # AtCoder / USACO / CSES: check local DB first, then graceful paste handoff
    key = ident
    if source == "atcoder":
        m = ATCODER_ID_RE.search(f"{ident} {src_url}")
        if m:
            key = m.group(1).lower()
    if key:
        local_prob = (
            await db.execute(
                select(Problem)
                .where(
                    Problem.tenant_id == tenant_id,
                    or_(
                        Problem.pid.ilike(f"%{key}%"),
                        Problem.slug.ilike(f"%{key}%"),
                    ),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if local_prob is not None:
            return {
                "source": source,
                "identifier": key,
                "local_hit": True,
                "local_problem_id": local_prob.id,
                "needs_manual_paste": False,
                "title": local_prob.title,
                "raw_statement": local_prob.content_md,
                "samples": local_prob.samples or [],
                "difficulty_rating": int(local_prob.difficulty_rating or 1200),
                "source_tags": local_prob.tags or [],
                "time_limit_ms": local_prob.time_limit_ms,
                "memory_limit_mb": local_prob.memory_limit_mb,
                "message": f"已命中本地 {source.upper()} 题库 ({local_prob.pid})",
            }

    return {
        "source": source,
        "identifier": key or source.upper(),
        "local_hit": False,
        "local_problem_id": None,
        "needs_manual_paste": True,
        "title": f"{source.upper()} {key}".strip(),
        "raw_statement": (raw_text or "").strip(),
        "samples": [],
        "difficulty_rating": 1300,
        "source_tags": [source],
        "time_limit_ms": 1000,
        "memory_limit_mb": 256,
        "message": f"已识别 {source.upper()} 来源，请粘贴英文/中文题面与样例继续 AI 拆解",
    }


def _match_nodes_by_text(nodes: list[KnowledgeNode], blob: str) -> list[KnowledgeNode]:
    low = blob.lower()
    keyword_hints = [
        ("二分", ["binary", "二分", "单调"]),
        ("背包", ["knapsack", "背包"]),
        ("动态规划", ["dp", "动态规划", "转移"]),
        ("最短路", ["dijkstra", "最短路", "shortest"]),
        ("并查集", ["dsu", "union", "并查集"]),
        ("线段树", ["segment", "线段树", "区间修改"]),
        ("贪心", ["greedy", "贪心"]),
        ("前缀和", ["prefix", "前缀", "差分"]),
        ("搜索", ["dfs", "bfs", "搜索", "迷宫"]),
        ("排序", ["sort", "排序"]),
    ]
    matched: list[KnowledgeNode] = []
    for kw, tokens in keyword_hints:
        if any(t in low for t in tokens):
            for n in nodes:
                if kw in n.title and n not in matched:
                    matched.append(n)
                    break
    if not matched and nodes:
        matched.append(nodes[0])
    return matched[:2]


async def analyze_problem_draft(
    db: AsyncSession,
    *,
    user: User,
    title: str,
    raw_statement: str,
    samples: list[dict[str, str]],
    source: str,
    difficulty_rating: int | None,
    target_node_ids: list[str],
) -> dict[str, Any]:
    all_nodes = (
        await db.execute(
            select(KnowledgeNode)
            .where(KnowledgeNode.tenant_id == user.tenant_id)
            .order_by(KnowledgeNode.phase, KnowledgeNode.sort_order)
        )
    ).scalars().all()
    node_by_id = {n.id: n for n in all_nodes}
    node_by_code = {n.code: n for n in all_nodes}

    chosen_nodes = [node_by_id[nid] for nid in target_node_ids if nid in node_by_id]
    if not chosen_nodes:
        chosen_nodes = _match_nodes_by_text(all_nodes, f"{title}\n{raw_statement}")

    eff_rating = int(difficulty_rating or (700 + (chosen_nodes[0].phase if chosen_nodes else 2) * 280))
    cog = "T1" if eff_rating < 950 else ("T2" if eff_rating < 1350 else ("T3" if eff_rating < 1750 else "T4"))
    provider = await resolve_provider(db, user.tenant_id, purpose="authoring")

    if provider and _provider_is_callable(provider):
        try:
            node_catalog_brief = ", ".join(f"{n.code}:{n.title}" for n in all_nodes[:68])
            prompt = (
                "你是顶级信奥教练与题目教研专家。请将下方题目整理为规范中文 Hydro Markdown + KaTeX，并输出严格 JSON：\n"
                '{"translated_title":"...","content_md":"...","difficulty_rating":1200,"cognitive_level":"T2",'
                '"suggested_node_codes":["..."],"dimension_weights":{"impl":0.25,"model":0.3,"thinking":0.25,"opt":0.15,"theory":0.05},'
                '"solutions":[{"approach_name":"...","time_complexity":"O(N)","space_complexity":"O(N)","target_stage":"Phase 2",'
                '"required_node_codes":["..."],"six_part_analysis":{"problem_breakdown":"...","brute_force_bottleneck":"...",'
                '"core_insight_walkthrough":"...","pitfalls":["..."],"annotated_code_notes":"...","pattern_mantra":"..."},'
                '"std_code":"..."}],"gen_code":"...","validator_code":"..."}\n\n'
                f"可用知识点编码：{node_catalog_brief}\n"
                f"来源：{source} | 标题：{title}\n原文：{raw_statement[:2500]}\n样例：{json.dumps(samples, ensure_ascii=False)[:800]}"
            )
            raw_out, p_tok, c_tok = await call_openai_compatible(
                base_url=provider.base_url,
                api_key=provider.api_key,
                model_name=provider.model_name,
                messages=[
                    {"role": "system", "content": "仅输出合法 JSON，不含多余解释文字。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
                max_tokens=2000,
                timeout=35.0,
            )
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_out.strip())
            parsed = json.loads(cleaned)
            db.add(
                AIUsageLog(
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    provider_id=provider.id,
                    purpose="authoring",
                    model_name=provider.model_name,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    total_tokens=p_tok + c_tok,
                )
            )
            sug_nodes = []
            for idx, ncode in enumerate(parsed.get("suggested_node_codes") or []):
                nd = node_by_code.get(ncode)
                if nd:
                    sug_nodes.append(
                        {"node_id": nd.id, "code": nd.code, "title": nd.title, "is_primary": idx == 0, "role": "practice"}
                    )
            if not sug_nodes:
                sug_nodes = [
                    {"node_id": n.id, "code": n.code, "title": n.title, "is_primary": i == 0, "role": "practice"}
                    for i, n in enumerate(chosen_nodes)
                ]
            sols = []
            for s in parsed.get("solutions") or []:
                sols.append(
                    {
                        "approach_name": str(s.get("approach_name") or "标准解法"),
                        "time_complexity": str(s.get("time_complexity") or "O(N)"),
                        "space_complexity": str(s.get("space_complexity") or "O(N)"),
                        "target_stage": str(s.get("target_stage") or "Phase 2"),
                        "required_node_codes": [str(c) for c in (s.get("required_node_codes") or [])],
                        "six_part_analysis": normalize_six_part_analysis(s.get("six_part_analysis")),
                        "std_code": str(s.get("std_code") or ""),
                    }
                )
            return {
                "mode": "llm",
                "translated_title": str(parsed.get("translated_title") or title),
                "content_md": str(parsed.get("content_md") or raw_statement),
                "difficulty_rating": int(parsed.get("difficulty_rating") or eff_rating),
                "cognitive_level": str(parsed.get("cognitive_level") or cog),
                "suggested_nodes": sug_nodes,
                "dimension_weights": normalize_dimension_weights(parsed.get("dimension_weights")),
                "solutions": sols,
                "gen_code": str(parsed.get("gen_code") or ""),
                "validator_code": str(parsed.get("validator_code") or ""),
            }
        except Exception:
            pass

    # Clean deterministic template fallback (zero error without external API key!)
    primary_node = chosen_nodes[0] if chosen_nodes else None
    sample_md = ""
    for i, sm in enumerate(samples, start=1):
        sample_md += f"\n```input{i}\n{sm.get('input', '')}\n```\n\n```output{i}\n{sm.get('output', '')}\n```\n"
    content_md = raw_statement.strip() or (
        f"## 题目描述\n\n给定输入数据，请根据「{title}」的约束求解最优结果。\n\n"
        f"## 输入格式\n\n第一行输入规模参数，后续输入数据序列。\n\n"
        f"## 输出格式\n\n输出一行结果。\n"
        + (f"\n## 样例\n{sample_md}" if sample_md else "")
    )
    primary_code = primary_node.code if primary_node else "p2_04_binary_search"
    primary_title = primary_node.title if primary_node else "核心算法模型"
    default_std = (
        "#include <iostream>\n"
        "using namespace std;\n"
        "int main() {\n"
        "    ios::sync_with_stdio(false);\n"
        "    cin.tie(nullptr);\n"
        "    long long a, b;\n"
        "    if (cin >> a >> b) cout << a + b << '\\n';\n"
        "    return 0;\n"
        "}\n"
    )
    default_gen = (
        "import random, sys\n"
        "idx = int(sys.argv[1]) if len(sys.argv) > 1 else 1\n"
        "random.seed(202600 + idx)\n"
        "limit = 100 if idx <= 3 else 10**9\n"
        "print(random.randint(-limit, limit), random.randint(-limit, limit))\n"
    )
    default_val = (
        "import sys\n"
        "parts = sys.stdin.read().strip().split()\n"
        "assert len(parts) == 2\n"
        "a, b = map(int, parts)\n"
        "assert -10**12 <= a <= 10**12 and -10**12 <= b <= 10**12\n"
    )

    return {
        "mode": "template",
        "translated_title": title,
        "content_md": content_md,
        "difficulty_rating": eff_rating,
        "cognitive_level": cog,
        "suggested_nodes": [
            {
                "node_id": n.id,
                "code": n.code,
                "title": n.title,
                "is_primary": i == 0,
                "role": "example" if i == 0 else "practice",
            }
            for i, n in enumerate(chosen_nodes)
        ],
        "dimension_weights": {"impl": 0.25, "model": 0.3, "thinking": 0.25, "opt": 0.15, "theory": 0.05},
        "solutions": [
            {
                "approach_name": f"解法一：{primary_title}核心正解",
                "time_complexity": "O(N log N)",
                "space_complexity": "O(N)",
                "target_stage": f"Phase {primary_node.phase if primary_node else 2}",
                "required_node_codes": [primary_code],
                "six_part_analysis": {
                    "problem_breakdown": f"剥离题面背景：重点关注数据范围与时间限制，识别「{primary_title}」核心目标。",
                    "brute_force_bottleneck": "朴素双重枚举在数据规模增大时时间复杂度达到 O(N^2)，会触发 TLE。",
                    "core_insight_walkthrough": f"围绕「{primary_title}」建立不变量或高效状态转移，降低单步查询/更新代价。",
                    "pitfalls": ["中间结果注意使用 long long 防止 32 位溢出", "核对边界条件 n=1 及无解特判"],
                    "annotated_code_notes": "关闭 cin/cout 同步，保持核心循环边界简洁清晰。",
                    "pattern_mantra": f"看到与「{primary_title}」相符的约束特征时，优先尝试该模型并校验复杂度。",
                },
                "std_code": default_std,
            }
        ],
        "gen_code": default_gen,
        "validator_code": default_val,
    }


async def generate_sandbox_testdata(
    *,
    slug: str,
    std_code: str,
    language: str,
    samples: list[dict[str, str]],
    gen_code: str,
    validator_code: str = "",
    case_count: int = 10,
    time_limit_ms: int = 1000,
    memory_limit_mb: int = 256,
) -> dict[str, Any]:
    safe = _safe_slug(slug)
    root = get_settings().TESTDATA_ROOT.rstrip("/")
    staging_dir = f"{root}/_staging/{safe}"
    return await judge_client.generate_testdata(
        std_code=std_code,
        language=language,
        samples=samples,
        gen_code=gen_code,
        validator_code=validator_code,
        case_count=case_count,
        time_limit_ms=time_limit_ms,
        memory_limit_mb=memory_limit_mb,
        target_dir=staging_dir,
    )


def _promote_staging_dir(staging_dir: str, safe_slug: str) -> str | None:
    root = Path(get_settings().TESTDATA_ROOT).resolve()
    staging_root = (root / "_staging").resolve()
    src = Path(staging_dir).resolve()
    try:
        src.relative_to(staging_root)
    except ValueError:
        return None
    if not src.exists() or not src.is_dir():
        return None
    dst = (root / safe_slug).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    shutil.rmtree(src, ignore_errors=True)
    return str(dst)


async def publish_authored_problem(
    db: AsyncSession, *, user: User, payload: Any
) -> dict[str, Any]:
    track = (
        await db.execute(
            select(Track).where(Track.tenant_id == user.tenant_id, Track.code == payload.track_code)
        )
    ).scalar_one_or_none()
    if track is None:
        track = (
            await db.execute(
                select(Track).where(Track.tenant_id == user.tenant_id).order_by(Track.sort_order).limit(1)
            )
        ).scalar_one_or_none()
    if track is None:
        raise AppError(404, "未找到目标赛项", "NOT_FOUND")

    all_nodes = (
        await db.execute(select(KnowledgeNode).where(KnowledgeNode.tenant_id == user.tenant_id))
    ).scalars().all()
    node_by_id = {n.id: n for n in all_nodes}
    node_by_code = {n.code: n for n in all_nodes}

    resolved_links: list[tuple[KnowledgeNode, bool, str, float]] = []
    for lnk in payload.node_links:
        nd = node_by_id.get(lnk.node_id) if lnk.node_id else node_by_code.get(lnk.node_code or "")
        if nd is not None:
            resolved_links.append((nd, bool(lnk.is_primary), lnk.role, float(lnk.weight)))

    if not resolved_links:
        if not all_nodes:
            raise AppError(400, "暂无可用知识节点", "VALIDATION_ERROR")
        resolved_links.append((all_nodes[0], True, "practice", 1.0))

    primary_node = next((x[0] for x in resolved_links if x[1]), resolved_links[0][0])
    safe_slug = _safe_slug(payload.slug)

    promoted_path: str | None = None
    if payload.staging_testdata_dir:
        promoted_path = await asyncio.to_thread(_promote_staging_dir, payload.staging_testdata_dir, safe_slug)

    prob: Problem | None = None
    if payload.problem_id:
        prob = (
            await db.execute(
                select(Problem).where(Problem.id == payload.problem_id, Problem.tenant_id == user.tenant_id)
            )
        ).scalar_one_or_none()
    if prob is None:
        prob = (
            await db.execute(
                select(Problem).where(Problem.tenant_id == user.tenant_id, Problem.slug == safe_slug)
            )
        ).scalar_one_or_none()

    norm_weights = normalize_dimension_weights(payload.dimension_weights)
    pools = list(dict.fromkeys([str(x).strip() for x in (payload.usage_pools or ["practice_pool"]) if str(x).strip()]))

    if prob is None:
        prob = Problem(
            tenant_id=user.tenant_id,
            track_id=track.id,
            node_id=primary_node.id,
            slug=safe_slug,
            pid=payload.pid.strip(),
            title=payload.title.strip(),
            competition=payload.competition,
            kind=payload.kind,
            difficulty=payload.difficulty,
            difficulty_rating=payload.difficulty_rating,
            cognitive_level=payload.cognitive_level,
            source_series=payload.source_series.strip() or "original",
            quality_tier=payload.quality_tier,
            usage_pools=pools,
            copyright_status=payload.copyright_status,
            audit_status="verified" if payload.copyright_status == "clean" else "unreviewed",
            dimension_weights=norm_weights,
            content_md=payload.content_md,
            tags=payload.tags,
            time_limit_ms=payload.time_limit_ms,
            memory_limit_mb=payload.memory_limit_mb,
            config_yaml=payload.config_yaml,
            eval_spec=payload.eval_spec or {},
            testdata_path=promoted_path,
            samples=payload.samples,
        )
        db.add(prob)
        await db.flush()
    else:
        prob.track_id = track.id
        prob.node_id = primary_node.id
        prob.pid = payload.pid.strip()
        prob.title = payload.title.strip()
        prob.competition = payload.competition
        prob.kind = payload.kind
        prob.difficulty = payload.difficulty
        prob.difficulty_rating = payload.difficulty_rating
        prob.cognitive_level = payload.cognitive_level
        prob.source_series = payload.source_series.strip() or "original"
        prob.quality_tier = payload.quality_tier
        prob.usage_pools = pools
        prob.copyright_status = payload.copyright_status
        if payload.copyright_status == "clean" and (prob.audit_status or "unreviewed") == "unreviewed":
            prob.audit_status = "verified"
        prob.dimension_weights = norm_weights
        prob.content_md = payload.content_md
        prob.tags = payload.tags
        prob.time_limit_ms = payload.time_limit_ms
        prob.memory_limit_mb = payload.memory_limit_mb
        if payload.config_yaml is not None:
            prob.config_yaml = payload.config_yaml
        if payload.eval_spec:
            prob.eval_spec = payload.eval_spec
        if promoted_path:
            prob.testdata_path = promoted_path
        prob.samples = payload.samples

    # Replace ProblemKnowledgeNode links cleanly
    old_links = (
        await db.execute(select(ProblemKnowledgeNode).where(ProblemKnowledgeNode.problem_id == prob.id))
    ).scalars().all()
    for ol in old_links:
        await db.delete(ol)
    await db.flush()

    seen_nids: set[str] = set()
    for nd, is_p, role, weight in resolved_links:
        if nd.id in seen_nids:
            continue
        seen_nids.add(nd.id)
        db.add(
            ProblemKnowledgeNode(
                tenant_id=user.tenant_id,
                problem_id=prob.id,
                node_id=nd.id,
                is_primary=is_p or (nd.id == primary_node.id),
                role=role,
                weight=weight,
            )
        )

    # Replace ProblemSolution rows if provided
    if payload.solutions is not None:
        old_sols = (
            await db.execute(select(ProblemSolution).where(ProblemSolution.problem_id == prob.id))
        ).scalars().all()
        for os_row in old_sols:
            await db.delete(os_row)
        await db.flush()
        for idx, s in enumerate(payload.solutions):
            req_ids = list(s.required_node_ids or [])
            for rcode in s.required_node_codes or []:
                nd = node_by_code.get(rcode)
                if nd and nd.id not in req_ids:
                    req_ids.append(nd.id)
            db.add(
                ProblemSolution(
                    tenant_id=user.tenant_id,
                    problem_id=prob.id,
                    approach_name=s.approach_name.strip(),
                    time_complexity=s.time_complexity.strip(),
                    space_complexity=s.space_complexity.strip(),
                    target_stage=s.target_stage.strip(),
                    required_node_ids=req_ids,
                    six_part_analysis=normalize_six_part_analysis(s.six_part_analysis),
                    std_code=s.std_code,
                    is_verified=bool(s.is_verified or promoted_path),
                    sort_order=s.sort_order or idx,
                )
            )

    await db.commit()
    await cache.delete(f"problem_meta:{user.tenant_id}:{prob.id}")
    await invalidate_track_cache(user.tenant_id)
    return {
        "ok": True,
        "problem_id": prob.id,
        "slug": prob.slug,
        "pid": prob.pid,
        "quality_tier": prob.quality_tier,
        "usage_pools": prob.usage_pools,
        "testdata_path": prob.testdata_path,
        "solution_count": len(payload.solutions or []),
    }


async def get_curation_queue(
    db: AsyncSession,
    *,
    tenant_id: str,
    phase: int | None = None,
    quality_tier: str | None = None,
    copyright_status: str | None = None,
) -> dict[str, Any]:
    cache_key = f"curation_queue:{tenant_id}:p{phase if phase is not None else 'all'}:q{quality_tier or 'all'}:c{copyright_status or 'all'}"
    cached = await cache.get_json(cache_key)
    if cached is not None:
        return cached

    node_stmt = (
        select(KnowledgeNode)
        .join(Track, Track.id == KnowledgeNode.track_id)
        .where(
            KnowledgeNode.tenant_id == tenant_id,
            Track.competition == "oi",
            KnowledgeNode.is_canonical.is_(True),
        )
        .order_by(KnowledgeNode.phase, KnowledgeNode.sort_order)
    )
    if phase is not None:
        node_stmt = node_stmt.where(KnowledgeNode.phase == phase)
    nodes = (await db.execute(node_stmt)).scalars().all()
    node_ids = [n.id for n in nodes]

    # Single SQL aggregation for overall summary
    all_prob_rows = (
        await db.execute(
            select(
                Problem.id,
                Problem.quality_tier,
                Problem.copyright_status,
                Problem.usage_pools,
            ).where(
                Problem.tenant_id == tenant_id,
                Problem.competition == "oi",
                Problem.is_archived.is_(False),
            )
        )
    ).all()

    total_problems = len(all_prob_rows)
    s_total = a_total = b_total = rev_total = exam_res_total = 0
    for _, qt, cs, pools in all_prob_rows:
        if qt == "S":
            s_total += 1
        elif qt == "A":
            a_total += 1
        else:
            b_total += 1
        if cs == "review_required":
            rev_total += 1
        if isinstance(pools, list) and "exam_reserved" in pools:
            exam_res_total += 1

    # Single batched SQL aggregation per node across ProblemKnowledgeNode + Problem
    node_stats: dict[str, dict[str, int]] = defaultdict(
        lambda: {"s": 0, "a": 0, "b": 0, "example": 0, "practice": 0, "total": 0}
    )
    if node_ids:
        agg_stmt = (
            select(
                ProblemKnowledgeNode.node_id,
                ProblemKnowledgeNode.role,
                Problem.quality_tier,
                func.count(ProblemKnowledgeNode.id),
            )
            .join(Problem, Problem.id == ProblemKnowledgeNode.problem_id)
            .where(
                ProblemKnowledgeNode.node_id.in_(node_ids),
                Problem.is_archived.is_(False),
            )
            .group_by(ProblemKnowledgeNode.node_id, ProblemKnowledgeNode.role, Problem.quality_tier)
        )
        if quality_tier:
            agg_stmt = agg_stmt.where(Problem.quality_tier == quality_tier)
        if copyright_status:
            agg_stmt = agg_stmt.where(Problem.copyright_status == copyright_status)

        for nid, role, qt, cnt in (await db.execute(agg_stmt)).all():
            c = int(cnt)
            st = node_stats[nid]
            st["total"] += c
            if qt == "S":
                st["s"] += c
            elif qt == "A":
                st["a"] += c
            else:
                st["b"] += c
            if role == "example":
                st["example"] += c
            else:
                st["practice"] += c

    node_rows = []
    nodes_with_s = 0
    for n in nodes:
        st = node_stats[n.id]
        if st["s"] > 0:
            nodes_with_s += 1
        node_rows.append(
            {
                "node_id": n.id,
                "code": n.code,
                "title": n.title,
                "phase": int(n.phase or 0),
                "gesp_level": n.gesp_level,
                "s_count": st["s"],
                "a_count": st["a"],
                "b_count": st["b"],
                "example_count": st["example"],
                "practice_count": st["practice"],
                "total_count": st["total"],
                "needs_curation": st["s"] < 1 or st["total"] < 3,
            }
        )

    result = {
        "summary": {
            "total_problems": total_problems,
            "s_count": s_total,
            "a_count": a_total,
            "b_count": b_total,
            "review_required_count": rev_total,
            "exam_reserved_count": exam_res_total,
            "nodes_with_s_example": nodes_with_s,
            "total_nodes": len(nodes),
        },
        "nodes": node_rows,
    }
    await cache.set_json(cache_key, result, ttl=60)
    return result
