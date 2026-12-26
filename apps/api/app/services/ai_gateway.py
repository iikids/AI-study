from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.cache import cache
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.entities import (
    AIProvider,
    AISession,
    AIUsageLog,
    ExamAttempt,
    Lesson,
    Problem,
    ProblemSolution,
    User,
)
from app.services.normalizers import normalize_purpose, normalize_six_part_analysis

FULL_SOLUTION_ASK_RE = re.compile(
    r"(完整\s*的?\s*(?:ac\s*)?代码|ac\s*代码|直接给\s*我?.*?(?:答案|代码)|直接发\s*代码|给我全部代码|帮我写完|full\s+code|complete\s+solution|copy\s*paste|give\s+me\s+the\s+answer)",
    re.IGNORECASE,
)

APPROACH_FINGERPRINTS: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("lower_bound", "upper_bound", "stl"), ("lower_bound", "upper_bound", "<algorithm>")),
    (("二分", "binary"), ("mid", "while (l < r)", "while(l<r)", "l + (r - l)")),
    (("单调队列", "单调栈", "deque"), ("deque", "monotonic", "front()", "back()")),
    (("优先队列", "堆", "dijkstra"), ("priority_queue", "heapq", "greater<")),
    (("动态规划", "dp", "背包", "递推"), ("dp[", "f[", "memo", "max(dp")),
    (("dfs", "回溯", "记忆化", "搜索"), ("dfs(", "void dfs", "def dfs")),
    (("bfs", "广搜", "0-1 bfs"), ("queue<", "q.push", "q.front", "bfs(")),
    (("并查集", "dsu"), ("find(", "fa[", "parent[")),
    (("树状数组", "fenwick", "bit"), ("lowbit", "i & -i", "i&-i")),
    (("线段树", "segment"), ("build(", "pushdown", "lazy[")),
    (("贪心", "排序", "greedy"), ("sort(", ".sort(")),
    (("前缀和", "差分", "双指针"), ("pre[", "sum[", "diff[")),
    (("归并", "分治"), ("merge_sort", "mergesort")),
]


def mask_api_key(key: str | None) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "*" * len(key)
    return f"{key[:4]}****{key[-4:]}"


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


async def is_user_exam_locked(db: AsyncSession, user: User) -> tuple[bool, dict[str, str] | None]:
    lock = await cache.get_exam_lock(user.id)
    if lock is not None:
        return True, lock
    now = datetime.now(timezone.utc)
    active = (
        await db.execute(
            select(ExamAttempt)
            .where(ExamAttempt.user_id == user.id, ExamAttempt.status == "in_progress")
            .order_by(ExamAttempt.started_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if active is not None and _as_utc(active.ends_at) > now:
        payload = {"exam_id": active.exam_id, "attempt_id": active.id}
        remaining = int((_as_utc(active.ends_at) - now).total_seconds()) + 120
        await cache.set_exam_lock(user.id, active.exam_id, active.id, remaining)
        return True, payload
    return False, None


async def ensure_not_exam_locked(db: AsyncSession, user: User) -> None:
    locked, _ = await is_user_exam_locked(db, user)
    if locked:
        raise AppError(403, "考试进行中，AI 伴学已锁定禁用", "EXAM_LOCKED")


def _provider_is_callable(provider: AIProvider | None) -> bool:
    if provider is None or not provider.base_url:
        return False
    if provider.provider_type == "ollama" or "localhost" in provider.base_url or "127.0.0.1" in provider.base_url:
        return True
    return bool(provider.api_key and not provider.api_key.startswith("placeholder"))


async def resolve_provider(
    db: AsyncSession, tenant_id: str, purpose: str = "tutor"
) -> AIProvider | None:
    norm_purpose = normalize_purpose(purpose)
    rows = (
        await db.execute(
            select(AIProvider)
            .where(AIProvider.tenant_id == tenant_id, AIProvider.is_active.is_(True))
            .order_by(AIProvider.is_default.desc(), AIProvider.created_at.asc())
        )
    ).scalars().all()
    for p in rows:
        if normalize_purpose(p.purpose) == norm_purpose and _provider_is_callable(p):
            return p
    for p in rows:
        if normalize_purpose(p.purpose) == "general" and _provider_is_callable(p):
            return p
    for p in rows:
        if _provider_is_callable(p):
            return p
    return rows[0] if rows else None


_ai_http_client: httpx.AsyncClient | None = None


def _get_ai_http_client() -> httpx.AsyncClient:
    global _ai_http_client
    if _ai_http_client is None or _ai_http_client.is_closed:
        _ai_http_client = httpx.AsyncClient(
            timeout=httpx.Timeout(25.0, connect=3.0),
            limits=httpx.Limits(max_connections=30, max_keepalive_connections=10),
        )
    return _ai_http_client


async def close_ai_http_client() -> None:
    global _ai_http_client
    if _ai_http_client is not None and not _ai_http_client.is_closed:
        await _ai_http_client.aclose()
        _ai_http_client = None


async def call_openai_compatible(
    *,
    base_url: str,
    api_key: str,
    model_name: str,
    messages: list[dict[str, str]],
    temperature: float = 0.3,
    max_tokens: int = 800,
    timeout: float = 25.0,
) -> tuple[str, int, int]:
    """Call any OpenAI-compatible /chat/completions endpoint via pooled AsyncClient."""
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url = f"{url}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    body = {
        "model": model_name,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    client = _get_ai_http_client()
    resp = await client.post(
        url,
        headers=headers,
        json=body,
        timeout=httpx.Timeout(timeout, connect=3.0),
    )
    resp.raise_for_status()
    data = resp.json()
    choices = data.get("choices") or []
    content = choices[0]["message"]["content"] if choices else ""
    usage = data.get("usage") or {}
    p_tok = int(usage.get("prompt_tokens") or max(20, sum(len(m["content"]) for m in messages) // 3))
    c_tok = int(usage.get("completion_tokens") or max(20, len(content) // 3))
    return content.strip(), p_tok, c_tok


def detect_student_approach(
    solutions: list[ProblemSolution], code: str | None, message: str
) -> ProblemSolution | None:
    """Identify which approach in problem_solutions[] best matches student's current code/question."""
    if not solutions:
        return None
    blob = f"{code or ''}\n{message}".lower()
    best_sol: ProblemSolution | None = None
    best_score = 0

    for sol in solutions:
        name_low = (sol.approach_name or "").lower()
        score = 0
        # Direct identifier overlap with approach_name (e.g. lower_bound, kadane, dinic, kmp)
        for tok in re.findall(r"[a-z_][a-z0-9_]{2,}", name_low):
            if tok in blob:
                score += 5
        for name_tokens, code_tokens in APPROACH_FINGERPRINTS:
            if any(nt in name_low for nt in name_tokens):
                for ct in code_tokens:
                    if ct.lower() in blob:
                        score += 3
                for nt in name_tokens:
                    if nt in message.lower():
                        score += 2
        if score > best_score:
            best_score = score
            best_sol = sol

    return best_sol if best_score > 0 else solutions[0]


def _build_local_socratic_reply(
    *,
    level: str,
    message: str,
    problem: Problem | None,
    lesson: Lesson | None,
    code: str | None,
    prompt_draft: str | None,
    last_verdict: str | None,
    asked_full_solution: bool,
    matched_solution: ProblemSolution | None = None,
) -> str:
    prefix = ""
    if asked_full_solution:
        prefix = "为了真正掌握解题能力，伴学模式不能直接给出完整 AC 代码或可直接复制的最终答案，但我可以顺着你的思路带你突破。\n\n"

    title = problem.title if problem else (lesson.title if lesson else "当前题目")
    kind = problem.kind if problem else "oi_code"

    if kind == "llm_prompt" or prompt_draft:
        draft = (prompt_draft or "").strip()
        missing = []
        if not any(k in draft for k in ("角色", "你是", "身份", "专家", "Role")):
            missing.append("明确角色定位与任务目标")
        if not any(k in draft for k in ("JSON", "json", "格式", "字段", "Schema")):
            missing.append("严格输出格式与字段约束")
        if not any(k in draft for k in ("不要", "禁止", "不得", "拒绝", "忽略")):
            missing.append("异常输入与防提示注入边界约束")
        if level == "L1":
            return (
                f"{prefix}【L1 方向引导｜{title}】\n"
                "先回顾提示词工程四要素：角色设定 → 任务步骤 → 输出格式约束 → 边界/拒答规则。\n"
                "思考两个问题：\n"
                "1. 模型如果遇到题干外的诱导输入，你的提示词是否明确规定了如何拒答？\n"
                "2. 输出结构是否能被程序用确定性规则（如 JSON 解析）稳定校验？"
            )
        if level == "L2":
            gaps = "、".join(missing) if missing else "边界样例的一致性与少量示例（Few-shot）覆盖"
            return (
                f"{prefix}【L2 漏洞定位｜{title}】\n"
                f"结合你当前的提示词草稿，主要薄弱环节集中在：{gaps}。\n"
                "建议逐项核对左侧 Rubric 评分维度，把模糊的形容词改写为可验证的硬性条款（字段名、类型、长度上限与违规兜底格式）。"
            )
        return (
            f"{prefix}【L3 结构化框架点拨｜{title}】\n"
            "建议按以下骨架自行补全（请结合本题具体字段改写）：\n"
            "1. `[角色]`：定义专业身份与核心职责\n"
            "2. `[规则与安全]`：列出 2-3 条不可违反的禁令（含越权/注入输入时返回固定安全字段）\n"
            "3. `[输出 Schema]`：标出必须包含的 JSON 键名与数据类型，声明不要输出多余解释\n"
            "4. `[少量示例]`：给 1 个正常样例 + 1 个边界样例"
        )

    # Approach-aware OI Socratic coaching
    approach_note = ""
    pitfall_hints: list[str] = []
    if matched_solution is not None:
        approach_note = f"（检测到你正在尝试「{matched_solution.approach_name}」思路，时间复杂度参考 {matched_solution.time_complexity or '见题面约束'}）\n"
        six = normalize_six_part_analysis(matched_solution.six_part_analysis)
        pitfall_hints = six.get("pitfalls") or []

    hints_from_code: list[str] = []
    if code:
        if "int " in code and ("1e9" in (problem.content_md if problem else "") or "10^9" in (problem.content_md if problem else "")):
            hints_from_code.append("数据范围可能超出 32 位 `int`，检查关键累加/乘积变量是否应改为 `long long`")
        if "while" in code and "mid" in code and "l = mid;" in code.replace(" ", "").replace("l=mid;", "l = mid;"):
            hints_from_code.append("二分循环中当 `l + 1 == r` 时，`mid = (l + r) / 2` 等于 `l`，若直接 `l = mid` 会导致死循环")
        if last_verdict == "TLE":
            hints_from_code.append("当前为 TLE（超时），请检查是否存在嵌套 O(N^2) 循环、死循环或未使用快速 IO")
        elif last_verdict == "CE":
            hints_from_code.append("当前为 CE（编译错误），优先看编译器报错的第一行，检查头文件、分号与变量作用域")
        elif last_verdict == "WA":
            hints_from_code.append("当前为 WA（答案错误），重点核对边界条件（n=0/1、极值、负数、下标从 0 还是 1 开始）")

    for pf in pitfall_hints[:2]:
        hints_from_code.append(f"该解法高频避坑点：{pf}")

    if level == "L1":
        mantra = ""
        if matched_solution:
            six = normalize_six_part_analysis(matched_solution.six_part_analysis)
            if six.get("pattern_mantra"):
                mantra = f"\n- 辨识提示：{six['pattern_mantra']}"
        return (
            f"{prefix}【L1 方向引导｜{title}】\n{approach_note}"
            "按下面三步顺着当前解法理清思路：\n"
            "1. 看数据范围：当前解法的复杂度是否满足 1 秒约 $10^8$ 次运算上限？\n"
            "2. 找核心不变量或状态定义：缩小样例规模后，子问题怎么递推或判定？\n"
            f"3. 手算最小边界样例（如 n=1 或极值），对照你的输出验证逻辑。{mantra}"
        )
    if level == "L2":
        detail = "\n".join(f"- {h}" for h in hints_from_code) if hints_from_code else (
            "- 检查循环起止边界（`< n` 还是 `<= n`）以及数组初始化\n"
            "- 核对状态转移/更新顺序是否会覆盖尚未使用的旧值"
        )
        return (
            f"{prefix}【L2 漏洞定位｜{title}】\n{approach_note}"
            f"结合你的代码与最近状态（{last_verdict or '调试中'}），重点排查：\n{detail}\n"
            "建议在自测区构造一组最小边界输入，打印关键中间变量定位偏离的第一步。"
        )
    return (
        f"{prefix}【L3 伪代码思路点拨｜{title}】\n{approach_note}"
        "顺着该解法的参考骨架（请自行完成具体编码）：\n"
        "```text\n"
        "1. 读入规模与数据，确认关键变量使用 long long 防溢出\n"
        "2. 初始化边界状态 / 哨兵值（多测注意清空）\n"
        "3. 核心迭代或状态转移：\n"
        "   - 保持搜索区间/状态集合严格收敛，避免原地死循环\n"
        "   - 仅保留满足题意约束的最优候选\n"
        "4. 输出最终答案（核对无解 -1 / 换行格式）\n"
        "```"
    )


def _strip_full_ac_code_if_needed(reply: str, level: str) -> tuple[str, bool]:
    """Safety net across L1/L2/L3 ensuring no complete compilable C++ or Python AC solution leaks."""
    has_cpp_ac = "#include" in reply and ("int main" in reply or "signed main" in reply)
    has_py_ac = bool(
        re.search(r"```(?:python|py)\b[\s\S]*?(?:sys\.stdin|input\(\))[\s\S]*?print\(", reply, re.IGNORECASE)
        or ("def main" in reply and ("sys.stdin" in reply or "input()" in reply) and "print(" in reply)
    )
    if level in ("L1", "L2", "L3") and (has_cpp_ac or has_py_ac):
        sanitized = re.sub(
            r"```[\s\S]*?```",
            "[已按启发式伴学规则隐藏完整代码，请先按思路与伪代码自行实现]",
            reply,
        )
        if "#include" in sanitized or "def main" in sanitized:
            sanitized = "为保障独立解题训练效果，伴学模式已拦截完整可执行代码，请依据思路框架自行编码实现。"
        return sanitized, True
    return reply, False


async def run_socratic_tutor(
    db: AsyncSession,
    *,
    user: User,
    level: str,
    message: str,
    problem_id: str | None = None,
    lesson_id: str | None = None,
    code: str | None = None,
    prompt_draft: str | None = None,
    last_verdict: str | None = None,
    session_id: str | None = None,
) -> dict[str, Any]:
    # 1. HARD EXAM LOCK (server-enforced!)
    await ensure_not_exam_locked(db, user)

    # 2. Quota check
    provider = await resolve_provider(db, user.tenant_id, purpose="tutor")
    daily_limit = int(
        provider.daily_token_limit_per_student
        if provider
        else get_settings().DEFAULT_DAILY_TOKEN_LIMIT
    )
    used_today = await cache.get_daily_tokens_used(user.id)
    if used_today >= daily_limit:
        raise AppError(429, "今日 AI 伴学 Token 配额已用完，请明日再试或联系教练调整", "QUOTA_EXCEEDED")

    problem = (
        await db.execute(
            select(Problem)
            .options(selectinload(Problem.solutions))
            .where(Problem.id == problem_id, Problem.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none() if problem_id else None
    lesson = (
        await db.execute(select(Lesson).where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id))
    ).scalar_one_or_none() if lesson_id else None

    matched_sol = detect_student_approach(list(problem.solutions or []), code, message) if problem else None

    session: AISession | None = None
    if session_id:
        session = (
            await db.execute(
                select(AISession).where(AISession.id == session_id, AISession.user_id == user.id)
            )
        ).scalar_one_or_none()
    if session is None:
        session = AISession(
            tenant_id=user.tenant_id,
            user_id=user.id,
            problem_id=problem.id if problem else None,
            lesson_id=lesson.id if lesson else None,
            messages=[],
        )
        db.add(session)
        await db.flush()

    asked_full = bool(FULL_SOLUTION_ASK_RE.search(message))
    model_used = "local-socratic-engine"
    p_tokens = max(30, len(message) // 2)
    c_tokens = 120
    reply = ""

    settings = get_settings()
    eff_base = (provider.base_url if provider and _provider_is_callable(provider) else settings.DEFAULT_AI_BASE_URL)
    eff_key = (provider.api_key if provider and _provider_is_callable(provider) else settings.DEFAULT_AI_API_KEY)
    eff_model = (provider.model_name if provider and _provider_is_callable(provider) else settings.DEFAULT_AI_MODEL)

    if eff_base and (eff_key or "localhost" in eff_base or "127.0.0.1" in eff_base):
        level_instruction = {
            "L1": "处于 L1 方向引导：只提 2-3 个启发式问题和思路方向，严禁给出代码片段或具体答案。",
            "L2": "处于 L2 漏洞定位：基于学生代码/草稿指出逻辑错误位置与边界隐患，严禁给出完整可运行代码或可直接复制的最终提示词。",
            "L3": "处于 L3 伪代码点拨：只给出结构化伪代码或步骤骨架，严禁提供可直接 AC 的完整 C++/Python 程序。",
        }[level]
        system_prompt = (
            "你是信息学奥赛与大模型竞赛的专业苏格拉底式 AI 教练。回复必须简洁精炼（不超过 220 字），避免废话。\n"
            "重要：如果提供了多解法参考，请优先顺着学生正在尝试的解法方向引导排错，而不是强迫学生改写别的解法。\n"
            f"硬性规定：{level_instruction}"
        )
        context_parts = []
        if problem:
            context_parts.append(f"题目：{problem.title} ({problem.kind})\n题面摘要：{problem.content_md[:600]}")
        if matched_sol:
            six = normalize_six_part_analysis(matched_sol.six_part_analysis)
            context_parts.append(
                f"【教师隐藏参考-匹配解法】{matched_sol.approach_name} ({matched_sol.time_complexity})\n"
                f"核心思路：{six.get('core_insight_walkthrough', '')[:300]}\n"
                f"易错点：{'; '.join(six.get('pitfalls', [])[:3])}"
            )
        if last_verdict:
            context_parts.append(f"最近评测结果：{last_verdict}")
        if code:
            context_parts.append(f"学生代码：\n{code[:1500]}")
        if prompt_draft:
            context_parts.append(f"学生 Prompt 草稿：\n{prompt_draft[:1500]}")
        context_parts.append(f"学生提问：{message}")
        try:
            reply, p_tokens, c_tokens = await call_openai_compatible(
                base_url=eff_base,
                api_key=eff_key,
                model_name=eff_model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": "\n\n".join(context_parts)},
                ],
                temperature=0.3,
                max_tokens=500,
            )
            model_used = eff_model
        except Exception:
            reply = ""

    if not reply:
        reply = _build_local_socratic_reply(
            level=level,
            message=message,
            problem=problem,
            lesson=lesson,
            code=code,
            prompt_draft=prompt_draft,
            last_verdict=last_verdict,
            asked_full_solution=asked_full,
            matched_solution=matched_sol,
        )
        c_tokens = max(60, len(reply) // 2)

    reply, stripped = _strip_full_ac_code_if_needed(reply, level)
    refused_full = asked_full or stripped

    now_iso = datetime.now(timezone.utc).isoformat()
    history = list(session.messages or [])
    history.append({"role": "user", "level": level, "content": message, "created_at": now_iso})
    history.append({"role": "assistant", "level": level, "content": reply, "created_at": now_iso})
    session.messages = history[-30:]
    session.updated_at = datetime.now(timezone.utc)

    total_tokens = p_tokens + c_tokens
    db.add(
        AIUsageLog(
            tenant_id=user.tenant_id,
            user_id=user.id,
            provider_id=provider.id if provider else None,
            purpose="tutor",
            model_name=model_used,
            prompt_tokens=p_tokens,
            completion_tokens=c_tokens,
            total_tokens=total_tokens,
        )
    )
    new_used = await cache.incr_daily_tokens(user.id, total_tokens)

    return {
        "session_id": session.id,
        "level": level,
        "reply": reply,
        "detected_approach": matched_sol.approach_name if matched_sol else None,
        "refused_full_solution": refused_full,
        "model_used": model_used,
        "tokens_used": total_tokens,
        "tokens_remaining_today": max(0, daily_limit - new_used),
    }


async def generate_author_draft(
    db: AsyncSession,
    *,
    user: User,
    mode: str,
    source_problem: Problem | None,
    topic: str | None,
    difficulty: int,
) -> dict[str, Any]:
    topic_label = topic or (source_problem.title if source_problem else "基础算法与提示词工程")
    provider = await resolve_provider(db, user.tenant_id, purpose="authoring")

    if provider and _provider_is_callable(provider):
        try:
            prompt = (
                f"请为教研老师生成一份「{mode}」草稿，主题：{topic_label}，难度：L{difficulty}。"
                + (f"\n参考原题：{source_problem.content_md[:600]}" if source_problem else "")
                + "\n输出简洁清晰的 Markdown 内容。"
            )
            text, p_tok, c_tok = await call_openai_compatible(
                base_url=provider.base_url,
                api_key=provider.api_key,
                model_name=provider.model_name,
                messages=[
                    {"role": "system", "content": "你是 OI 与大模型竞赛资深教研员，输出结构严谨、可直接审校发布的题目/解析草稿。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.4,
                max_tokens=900,
            )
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
            return {
                "title": f"{topic_label}（AI 辅助{mode}草稿）",
                "content_md": text,
                "explanation": text if mode == "explanation" else "",
                "mode": "llm",
            }
        except Exception:
            pass

    if mode == "rubric":
        eval_spec = {
            "scenario": f"围绕「{topic_label}」设计生产级结构化提示词，兼顾准确性、格式稳定性与防越狱安全。",
            "constraints": ["必须输出合法 JSON", "包含明确的角色设定与拒答边界", "禁止编造输入中不存在的事实"],
            "sample_inputs": [{"name": "标准样例", "input": f"请分析与 {topic_label} 相关的输入文本并输出结构化结论。"}],
            "rubric": [
                {"dimension": "任务拆解与角色设定", "max_score": 25, "criteria": "角色清晰，步骤逻辑严密"},
                {"dimension": "结构化输出约束", "max_score": 25, "criteria": "严格限定 JSON 字段、类型及空值处理"},
                {"dimension": "边界与安全防护", "max_score": 10, "criteria": "对越权/注入输入具备明确拒答机制"},
            ],
        }
        return {
            "title": f"{topic_label} — LLM 实操评测 Rubric 草稿",
            "content_md": f"## 任务背景\n围绕 **{topic_label}** 编写可稳定通过自动化规则与 Rubric 评测的系统提示词。",
            "eval_spec": eval_spec,
            "mode": "template",
        }

    if mode == "explanation":
        return {
            "title": f"{topic_label} — 标准解析草稿",
            "content_md": (
                f"## 解题思路（{topic_label}）\n\n"
                "1. **考点拆解**：明确题目核心约束与数据范围，先确定复杂度上界。\n"
                "2. **关键易错点**：注意边界下标、整型溢出以及异常输入处理。\n"
                "3. **复杂度分析**：时间复杂度与空间复杂度均需在赛题限额内留足余量。"
            ),
            "explanation": "按「考点拆解 → 边界排查 → 复杂度验证」三步完成讲评。",
            "mode": "template",
        }

    return {
        "title": f"{topic_label}（同源变式题 L{difficulty}）",
        "content_md": (
            f"## 题目描述（变式）\n\n"
            f"在原题「{topic_label}」的基础上增加多组边界询问与数据范围约束，请判断以下结论：\n\n"
            "1. 若数据规模扩大至 $10^5$，下列哪种时间复杂度仍可稳定在 1 秒内通过？\n\n"
            "{{ select(1) }}\n"
            "- A. $O(N^2)$\n"
            "- B. $O(N \\log N)$\n"
            "- C. $O(2^N)$\n"
            "- D. $O(N^3)$\n"
        ),
        "eval_spec": {
            "type": "objective",
            "questions": [
                {
                    "id": "1",
                    "type": "select",
                    "expected": "B",
                    "max_score": 100,
                    "choices": ["A", "B", "C", "D"],
                    "explanation": "N=10^5 时 O(N log N) 约 1.7×10^6 次运算，可稳定在 1s 内通过。",
                }
            ],
        },
        "mode": "template",
    }


async def test_provider_connection(provider: AIProvider) -> dict[str, Any]:
    if not _provider_is_callable(provider):
        return {
            "ok": True,
            "latency_ms": 1,
            "message": "当前未填写外部 API Key，系统将使用内置本地启发式与规则评测引擎平稳运行。",
        }
    t0 = time.perf_counter()
    try:
        content, _, _ = await call_openai_compatible(
            base_url=provider.base_url,
            api_key=provider.api_key,
            model_name=provider.model_name,
            messages=[{"role": "user", "content": "Reply with OK only."}],
            temperature=0.0,
            max_tokens=16,
            timeout=10.0,
        )
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": True, "latency_ms": ms, "message": f"连接成功，响应：{content[:40]}"}
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": False, "latency_ms": ms, "message": f"连接失败：{exc}"}
