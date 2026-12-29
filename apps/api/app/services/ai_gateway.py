from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.core.cache import cache
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.entities import (
    AIProvider,
    AISession,
    AIUsageLog,
    ExamAttempt,
    ExampleAttempt,
    Lesson,
    MistakeReflection,
    Problem,
    ProblemSolution,
    Submission,
    User,
    UserMastery,
)
from app.services.normalizers import (
    REFLECTION_TAG_META,
    normalize_purpose,
    normalize_six_part_analysis,
)

STRATEGY_LABELS: dict[str, str] = {
    "explain": "详解",
    "debug": "找错",
    "hint": "启发",
    "step_by_step": "分步",
}

DEBUG_INTENT_RE = re.compile(
    r"(错|bug|报错|wa|tle|mle|re|ce|过不了|死循环|越界|编译|不对|哪里错|找错|调试)",
    re.IGNORECASE,
)
STEP_INTENT_RE = re.compile(
    r"(怎么写|步骤|思路|还是不会|没思路|伪代码|拆解|一步步|框架|流程)",
    re.IGNORECASE,
)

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
    max_tokens: int = 2048,
    timeout: float = 40.0,
    retry_on_truncate: bool = True,
    disable_thinking: bool | None = None,
) -> tuple[str, int, int]:
    """Call any OpenAI-compatible /chat/completions endpoint via pooled AsyncClient (reasoning-model safe + auto-retry on length truncation)."""
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url = f"{url}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    client = _get_ai_http_client()
    # V7.0.1: DeepSeek-V4.1-Flash defaults to effort="high" (>45s ReadTimeout on interactive tutor);
    # disable thinking automatically for deepseek-flash (with graceful 400 fallback if gateway rejects param).
    m_low = (model_name or "").lower()
    should_disable_thinking = (
        disable_thinking
        if disable_thinking is not None
        else ("deepseek" in m_low and "flash" in m_low)
    )

    async def _post_once(msgs: list[dict[str, str]], mt: int) -> tuple[str, int, int, str]:
        body: dict[str, Any] = {
            "model": model_name,
            "messages": msgs,
            "temperature": temperature,
            "max_tokens": mt,
        }
        if should_disable_thinking:
            body["thinking"] = {"type": "disabled"}
        resp = await client.post(
            url,
            headers=headers,
            json=body,
            timeout=httpx.Timeout(timeout, connect=4.0),
        )
        if resp.status_code in (400, 422) and "thinking" in body:
            # Graceful fallback for OpenAI-compatible gateways that reject unknown `thinking` param
            body.pop("thinking", None)
            resp = await client.post(
                url,
                headers=headers,
                json=body,
                timeout=httpx.Timeout(timeout, connect=4.0),
            )
        resp.raise_for_status()
        data = resp.json()
        choices = data.get("choices") or []
        choice0 = choices[0] if choices else {}
        msg = choice0.get("message") or {}
        finish_reason = str(choice0.get("finish_reason") or "").lower()
        raw_content = msg.get("content")
        text = str(raw_content or "").strip()
        usage = data.get("usage") or {}
        p_t = int(usage.get("prompt_tokens") or max(20, sum(len(m["content"]) for m in msgs) // 3))
        c_t = int(usage.get("completion_tokens") or max(20, len(text) // 3))
        return text, p_t, c_t, finish_reason

    content, p_tok, c_tok, finish_reason = await _post_once(messages, max_tokens)

    # V7: Auto-retry once with concise instruction if reasoning model hit max_tokens or returned empty content
    if retry_on_truncate and (finish_reason == "length" or not content):
        retry_msgs = [
            *messages,
            {
                "role": "user",
                "content": "请直接输出完整、精炼的最终中文答复（避免过长推理占用输出额度，不要中途截断）。",
            },
        ]
        try:
            r_content, r_p, r_c, _ = await _post_once(retry_msgs, max(max_tokens, 4096))
            p_tok += r_p
            c_tok += r_c
            if r_content and (not content or len(r_content) >= len(content)):
                content = r_content
        except Exception:
            pass

    return content, p_tok, c_tok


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


def _resolve_tutor_phase(
    user: User,
    lesson: Lesson | None,
    problem: Problem | None,
) -> int:
    if lesson is not None and getattr(lesson, "node", None) is not None:
        return int(lesson.node.phase or 0)
    if problem is not None and getattr(problem, "node", None) is not None:
        return int(problem.node.phase or 0)
    if (user.assigned_track_code or "").lower() == "oi_cpp_0":
        return 0
    r = int(user.oi_rating or 800)
    if r < 850:
        return 0
    if r < 1100:
        return 1
    if r < 1450:
        return 2
    if r < 1850:
        return 3
    if r < 2150:
        return 4
    return 5


def _extract_lesson_key_headings(lesson: Lesson | None) -> list[str]:
    if lesson is None:
        return []
    md = lesson.knowledge_md or lesson.content_md or ""
    headings: list[str] = []
    for ln in md.splitlines():
        m = re.match(r"^\s*#{2,3}\s+(.+)$", ln)
        if m:
            txt = re.sub(r"[`*#]+", "", m.group(1)).strip()
            if txt and "想一想" not in txt:
                headings.append(txt[:36])
        if len(headings) >= 4:
            break
    return headings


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
    student_phase: int = 1,
) -> str:
    prefix = ""
    if asked_full_solution:
        if student_phase <= 1:
            prefix = "为了让你自己真正学会写代码，老师不能直接发完整答案哦，但我可以一步步带你把关键地方想明白！\n\n"
        else:
            prefix = "为了真正掌握解题能力，伴学模式不能直接给出完整 AC 代码或可直接复制的最终答案，但我可以顺着你的思路带你突破。\n\n"

    title = problem.title if problem else (lesson.title if lesson else "当前内容")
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
                f"{prefix}【给点提示｜{title}】\n"
                "先核对提示词四要素：角色设定 → 任务步骤 → 输出格式约束 → 边界/拒答规则。\n"
                "思考两个问题：\n"
                "1. 如果用户输入越权或跑偏指令，你的提示词有没有明确说明怎么拒绝？\n"
                "2. 输出结构能不能被程序直接用 JSON 解析校验？"
            )
        if level == "L2":
            gaps = "、".join(missing) if missing else "边界样例一致性与少量示例（Few-shot）覆盖"
            return (
                f"{prefix}【帮我找错｜{title}】\n"
                f"结合你当前的提示词草稿，主要缺口集中在：{gaps}。\n"
                "建议对照左侧评分维度，把模糊描述改成可验证的硬规则（字段名、类型、长度上限与兜底输出）。"
            )
        return (
            f"{prefix}【讲讲步骤｜{title}】\n"
            "建议按这 4 段骨架补全你的提示词：\n"
            "1. `[角色]`：定义专业身份与核心职责\n"
            "2. `[规则与安全]`：写清 2–3 条硬禁令（含越权/注入时的固定安全回复）\n"
            "3. `[输出 Schema]`：列明 JSON 键名与类型，声明不要夹带多余解释\n"
            "4. `[少量示例]`：补充 1 个正常样例 + 1 个边界样例"
        )

    # Lesson-only Q&A (no coding problem attached): anchor directly to lesson headings & phase tone
    if problem is None and lesson is not None:
        headings = _extract_lesson_key_headings(lesson)
        outline = " → ".join(headings[:3]) if headings else f"「{lesson.title}」的核心写法"
        if student_phase <= 1:
            if level == "L1":
                return (
                    f"{prefix}【给点提示｜{title}】\n"
                    f"这节课咱们重点抓这几个小步骤：{outline}。\n"
                    "先拿课里最简单的那组小数字，拿草稿纸一步一步跟着代码走一遍，看看每个变量盒子里的数字怎么变！\n"
                    "你可以直接把看不明白的那一行代码粘给我，老师一句一句给你拆解。"
                )
            if level == "L2":
                return (
                    f"{prefix}【帮我找错｜{title}】\n"
                    "初学写这节课的代码，最容易踩 3 个小坑：\n"
                    "1. 英文标点：分号 `;`、双引号 `\"\"` 千万别打成中文的；\n"
                    "2. 箭头方向：`cin >>` 朝右（往盒子装数），`cout <<` 朝左（往屏幕吐数）；\n"
                    "3. 边界条件：拿最小的数字（比如 0 或 1）代入检查一遍有没有算错。\n"
                    "把你的代码贴上来，老师帮你精准圈出问题在哪一行！"
                )
            return (
                f"{prefix}【讲讲步骤｜{title}】\n"
                f"写「{title}」的代码，照着这 3 步动手最稳：\n"
                "1. 先搭好 `#include <iostream>` 和 `int main()` 的小房子；\n"
                "2. 想清楚题目要读进哪几个数，用合适的盒子（比如 `int`）存起来；\n"
                "3. 按讲义里的核心步骤算完结果，用 `cout <<` 照着样例格式印出来，先跑通样例再微调！"
            )
        if level == "L1":
            return (
                f"{prefix}【给点提示｜{title}】\n"
                f"本节主线是：{outline}。\n"
                "试着用本节的小样例自己推演一遍关键步骤，思考：相比最直接的做法，这一步省掉了哪些重复计算？"
            )
        if level == "L2":
            return (
                f"{prefix}【帮我找错｜{title}】\n"
                f"复盘「{title}」时，重点自查：初始化初值是否正确、下标从 0 还是 1 起始、以及数据极值是否需要 `long long`。"
            )
        return (
            f"{prefix}【讲讲步骤｜{title}】\n"
            f"实现「{title}」可拆成 4 步：① 明确输入规模与存储结构；② 完成初值/边界初始化；③ 写出核心推导或主循环；④ 用小样例手算核对输出格式。"
        )

    # Phase 0–1 (Kids / Beginners): ZERO scary algorithm jargon!
    if student_phase <= 1:
        kid_checks: list[str] = []
        if code:
            if any(ch in code for ch in ("；", "，", "“", "”", "（", "）")):
                kid_checks.append("代码里混进了中文标点（如 `；` 或 `“”`），切回英文输入法改成半角符号")
            if "cout" in code and ">>" in code:
                kid_checks.append("检查 `cout` 后面的箭头：往屏幕输出要朝左 `<<`，别写反成 `>>`")
            if "cin" in code and "<<" in code:
                kid_checks.append("检查 `cin` 后面的箭头：读入数据要朝右 `>>`，别写反成 `<<`")
            if re.search(r"\bif\s*\([^=<>!]*=[^=]", code):
                kid_checks.append("在 `if (...)` 里判断两个数相等要用两个等号 `==`，单个 `=` 是赋值哦")
            if "/" in code and "double" not in code and "1.0" not in code and ("小数" in (problem.content_md if problem else "") or "保留" in (problem.content_md if problem else "")):
                kid_checks.append("两个 `int` 整数相除会自动丢掉小数部分，可以改成 `double` 或乘以 `1.0`")
        if last_verdict == "CE":
            kid_checks.append("编译没通过时，先看报错第一行对应的那一行和它上一行，检查有没有漏英文分号 `;` 或大括号 `{}`")
        elif last_verdict == "WA":
            kid_checks.append("程序跑通了但结果和样例不太一样：检查是不是多了多余文字、漏了空格/换行，或者算 0 和 1 时不对")
        elif last_verdict == "TLE":
            kid_checks.append("程序跑得停不下来了：检查 `while` 或 `for` 循环里的变量有没有正常变化、能不能顺利结束")

        if level == "L1":
            return (
                f"{prefix}【给点提示｜{title}】\n"
                "咱们先把题目当成一道应用题，分 3 小步想清楚：\n"
                "1. 题目给了哪几个输入数字？需要准备几个变量盒子来装？\n"
                "2. 如果让你用纸和笔算一遍题目给的「样例输入」，你会先算哪一步、再算哪一步？\n"
                "3. 算出来的答案，要不要注意换行、空格或保留几位小数？"
            )
        if level == "L2":
            bullets = "\n".join(f"- {c}" for c in kid_checks) if kid_checks else (
                "- 先用题目给的样例数字，一行一行在草稿纸上追踪每个变量变成多少；\n"
                "- 检查 `if` 判断条件（`<` 还是 `<=`、`==` 有没有写成 `=`）和循环次数有没有多跑或少跑一轮。"
            )
            return (
                f"{prefix}【帮我找错｜{title}】\n"
                f"老师帮你看了当前状态（{last_verdict or '调试中'}），重点查这几处：\n{bullets}\n"
                "可以在「运行自测」里把关键变量先 `cout` 印出来看看，很快就能揪出小虫子！"
            )
        return (
            f"{prefix}【讲讲步骤｜{title}】\n"
            "照着下面 4 步把代码一步一步拼出来：\n"
            "1. 定义变量盒子，用 `cin >>` 按题目顺序把输入读进来；\n"
            "2. 如果数据可能很大（超过 20 亿），把盒子类型从 `int` 换成 `long long`；\n"
            "3. 把你在草稿纸上手算的步骤翻译成 `if` 或循环语句；\n"
            "4. 用 `cout <<` 按样例一模一样的格式输出结果，点运行自测验证！"
        )

    # Phase 2–5: Approach-aware OI Socratic coaching
    approach_note = ""
    pitfall_hints: list[str] = []
    if matched_solution is not None:
        approach_note = f"（检测到你正在尝试「{matched_solution.approach_name}」思路，参考复杂度 {matched_solution.time_complexity or '见题面约束'}）\n"
        six = normalize_six_part_analysis(matched_solution.six_part_analysis)
        pitfall_hints = six.get("pitfalls") or []

    hints_from_code: list[str] = []
    if code:
        if "int " in code and any(k in (problem.content_md if problem else "") for k in ("1e9", "10^9", "10^{9}", "10^12", "10^18")):
            hints_from_code.append("数据范围可能超出 32 位 `int`，检查累加/乘积/前缀和是否应改用 `long long`")
        if "while" in code and "mid" in code and "l=mid;" in code.replace(" ", ""):
            hints_from_code.append("二分循环中 `l + 1 == r` 时向下取整 `mid == l`，若执行 `l = mid` 会原地死循环，需改向上取整 `(l + r + 1) / 2`")
        if last_verdict == "TLE":
            hints_from_code.append("当前 TLE：核对最内层循环最坏操作数是否超 $10^8$，排查死循环、重复松弛或未关闭 `cin` 同步")
        elif last_verdict == "CE":
            hints_from_code.append("当前 CE：优先定位编译器第一条 `error:`，核对头文件、作用域与类型签名")
        elif last_verdict == "RE":
            hints_from_code.append("当前 RE：排查数组越界（空间是否按上限多开 +10）、空容器 `top()/front()` 访问或爆栈")
        elif last_verdict == "WA":
            hints_from_code.append("当前 WA：重点验证极值边界（n=1、全相等、无解 -1、取模负数 `(x % mod + mod) % mod`）")

    for pf in pitfall_hints[:2]:
        hints_from_code.append(f"该解法高频易错点：{pf}")

    if level == "L1":
        mantra = ""
        if matched_solution:
            six = normalize_six_part_analysis(matched_solution.six_part_analysis)
            if six.get("pattern_mantra"):
                mantra = f"\n- 题型辨识：{six['pattern_mantra']}"
        if student_phase >= 3:
            return (
                f"{prefix}【给点提示｜{title}】\n{approach_note}"
                "从竞赛分析视角切入三步：\n"
                "1. 由数据规模反推可接受的复杂度上界（$O(N \\log N)$ / $O(N \\sqrt{N})$ / $O(N^2)$）；\n"
                "2. 明确需要维护的状态定义或单调/图论性质，找出消除冗余转移的关键观察；\n"
                f"3. 用极小反例（n=1、退化链、重边/负权或极限值）验证思路是否严密。{mantra}"
            )
        return (
            f"{prefix}【给点提示｜{title}】\n{approach_note}"
            "按下面三步顺着样例理清思路：\n"
            "1. 先想最直接的枚举做法慢在哪里，数据范围允许大约多少次运算？\n"
            "2. 把题目小样例手算一遍，观察哪些结果可以复用或直接排除一半候选；\n"
            f"3. 检查最小边界（n=1、全 0、无解情况）的输出是否符合题意。{mantra}"
        )
    if level == "L2":
        detail = "\n".join(f"- {h}" for h in hints_from_code) if hints_from_code else (
            "- 检查循环起止边界（`< n` 还是 `<= n`）以及多组数据的数组清空；\n"
            "- 核对更新顺序（例如 0-1 背包倒序、区间 DP 先枚举长度、图论 visited 标记时机）。"
        )
        extra_tip = (
            "建议写一个 $N \\le 10$ 的暴力程序生成 200 组随机小数据做对拍，瞬间锁定最小反例。"
            if student_phase >= 3
            else "建议在自测区构造一组最小边界输入，打印中间变量定位偏离的第一步。"
        )
        return (
            f"{prefix}【帮我找错｜{title}】\n{approach_note}"
            f"结合你的代码与最近状态（{last_verdict or '调试中'}），重点排查：\n{detail}\n{extra_tip}"
        )
    if student_phase >= 3:
        return (
            f"{prefix}【讲讲步骤｜{title}】\n{approach_note}"
            "顺着当前思路的核心实现骨架（请结合本题状态与边界自行补全）：\n"
            "1. 输入与预处理：开启快速 IO，按最大范围确认 `long long` 及数组空间（多留 +10）；\n"
            "2. 核心结构/初值：完成建图/建树/DP 初值与 `INF` 哨兵设定（注意多测只清空用到区间）；\n"
            "3. 主过程转移：严格保证收敛/拓扑顺序或 `pushdown`/懒标记下传时机，避免无效重复计算；\n"
            "4. 边界收尾：核对无解判定、取模防负与极限大数据实测耗时。"
        )
    return (
        f"{prefix}【讲讲步骤｜{title}】\n{approach_note}"
        "顺着当前思路的 4 步骨架（请结合本题细节自己敲出来）：\n"
        "1. 读入规模与数据，确认关键累加/答案变量是否需要 `long long`；\n"
        "2. 做好初始状态或排序/预处理（有多组数据时别忘了重置）；\n"
        "3. 写出核心循环或递推/搜索步骤，确保区间不断缩小不死循环；\n"
        "4. 输出最终答案并对照样例和极值边界跑一遍自测。"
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


def _decide_tutor_strategy(
    *,
    requested_level: str,
    problem: Problem | None,
    lesson: Lesson | None,
    code: str | None,
    last_verdict: str | None,
    message: str,
    selected_text: str | None,
    action_hint: str | None,
    problem_attempts: int,
    prior_assistant_turns: int,
) -> tuple[str, str, str]:
    """V7 Profile + Intent Auto-Decision Router -> (strategy_used, strategy_label, effective_level)."""
    req = (requested_level or "auto").strip()
    # Explicit legacy L1/L2/L3 honored when no highlight action overrides
    if req in ("L1", "L2", "L3") and not selected_text and not action_hint:
        if req == "L1":
            strat = "explain" if (problem is None and lesson is not None) else "hint"
            return strat, STRATEGY_LABELS[strat], "L1"
        if req == "L2":
            return "debug", STRATEGY_LABELS["debug"], "L2"
        return "step_by_step", STRATEGY_LABELS["step_by_step"], "L3"

    # 1. Highlight-to-Ask on handout/statement/editorial -> thorough explain
    if selected_text or action_hint:
        eff_lv = "L2" if action_hint == "code_walkthrough" else "L1"
        return "explain", STRATEGY_LABELS["explain"], eff_lv

    # 2. Pure lesson concept Q&A (no coding problem attached, no failing verdict)
    verdict_up = (last_verdict or "").strip().upper()
    has_fail_verdict = verdict_up in ("WA", "TLE", "MLE", "RE", "CE", "PA", "OLE", "NZEC")
    if problem is None and lesson is not None and not has_fail_verdict and not (code and DEBUG_INTENT_RE.search(message)):
        return "explain", STRATEGY_LABELS["explain"], "L1"

    # 3. Debugging intent (failing verdict or student submitted code asking about bug)
    if has_fail_verdict or (code and code.strip() and DEBUG_INTENT_RE.search(message)):
        return "debug", STRATEGY_LABELS["debug"], "L2"

    # 4. Repeatedly stuck / follow-up asking for steps -> structured step-by-step guidance
    if problem_attempts >= 2 or prior_assistant_turns >= 2 or STEP_INTENT_RE.search(message):
        return "step_by_step", STRATEGY_LABELS["step_by_step"], "L3"

    # 5. First-time problem solving -> Socratic hint
    return "hint", STRATEGY_LABELS["hint"], "L1"


async def run_socratic_tutor(
    db: AsyncSession,
    *,
    user: User,
    level: str = "auto",
    message: str,
    problem_id: str | None = None,
    lesson_id: str | None = None,
    code: str | None = None,
    prompt_draft: str | None = None,
    last_verdict: str | None = None,
    session_id: str | None = None,
    selected_text: str | None = None,
    action_hint: str | None = None,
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
            .options(joinedload(Problem.node), selectinload(Problem.solutions))
            .where(Problem.id == problem_id, Problem.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none() if problem_id else None
    lesson = (
        await db.execute(
            select(Lesson)
            .options(joinedload(Lesson.node))
            .where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none() if lesson_id else None

    student_phase = _resolve_tutor_phase(user, lesson, problem)
    matched_sol = detect_student_approach(list(problem.solutions or []), code, message) if problem else None

    # V7: Read student profile signals (node mastery, problem attempts, Top-2 MistakeReflection pitfall tags)
    active_node_id = (problem.node_id if problem else None) or (lesson.node_id if lesson else None)
    node_mastery_score = 0.0
    if active_node_id:
        m_val = (
            await db.execute(
                select(UserMastery.mastery_score).where(
                    UserMastery.user_id == user.id,
                    UserMastery.node_id == active_node_id,
                )
            )
        ).scalar_one_or_none()
        node_mastery_score = round(float(m_val or 0.0), 1)

    problem_attempts = 0
    if problem is not None:
        sub_cnt = int(
            (
                await db.execute(
                    select(func.count(Submission.id)).where(
                        Submission.user_id == user.id, Submission.problem_id == problem.id
                    )
                )
            ).scalar()
            or 0
        )
        ex_cnt = int(
            (
                await db.execute(
                    select(func.count(ExampleAttempt.id)).where(
                        ExampleAttempt.user_id == user.id, ExampleAttempt.problem_id == problem.id
                    )
                )
            ).scalar()
            or 0
        )
        problem_attempts = sub_cnt + ex_cnt

    pitfall_rows = (
        await db.execute(
            select(MistakeReflection.tag, func.count(MistakeReflection.id))
            .where(MistakeReflection.user_id == user.id)
            .group_by(MistakeReflection.tag)
            .order_by(func.count(MistakeReflection.id).desc())
            .limit(2)
        )
    ).all()
    top_pitfalls = [
        f"{REFLECTION_TAG_META.get(str(tag), (str(tag), ''))[0]}（{int(cnt)}次）"
        for tag, cnt in pitfall_rows
    ]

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

    prior_history = list(session.messages or [])
    prior_assistant_turns = sum(1 for m in prior_history if m.get("role") == "assistant")

    strategy_used, strategy_label, eff_level = _decide_tutor_strategy(
        requested_level=level,
        problem=problem,
        lesson=lesson,
        code=code,
        last_verdict=last_verdict,
        message=message,
        selected_text=selected_text,
        action_hint=action_hint,
        problem_attempts=problem_attempts,
        prior_assistant_turns=prior_assistant_turns,
    )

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
        is_handout_only = (problem is None) and (lesson is not None)
        strategy_instruction = {
            "explain": (
                "当前模式为【详解】：把学生选中/提问的知识点彻底讲透，可给生活例子与极短 2–5 行演示语句；"
                + ("（当前在讲义学习中，可清晰举例，但无需写长篇整题代码。）" if is_handout_only else "（当前在做题中，严禁直接给出本题完整可 AC 代码！）")
            ),
            "debug": "当前模式为【找错】：结合学生代码、评测结果与历史常犯踩坑点，精准指出逻辑漏洞或边界隐患并引导如何修改，严禁直接贴出完整可 AC 代码。",
            "hint": "当前模式为【启发】：只提 2–3 个直击要害的苏格拉底式启发问题与思路切入点，严禁泄露代码片段或最终答案。",
            "step_by_step": "当前模式为【分步】：学生已多次思考或追问，请给出清晰的 3–4 步解题拆解骨架或精简伪代码，严禁直接提供可复制 AC 的完整程序。",
        }[strategy_used]

        if student_phase <= 1:
            tone_instruction = (
                "你是面向零基础青少年的亲切耐心 C++ 启蒙老师。回复多用生活类比和大白话，短句分点，清晰完整（不超过 280 字）。\n"
                "严格禁令：绝对不要使用「时间复杂度」「空间复杂度」「循环不变量」「状态转移」「单调性」「摊还」等晦涩术语！"
            )
            code_limit = 1800
        elif student_phase == 2:
            tone_instruction = (
                "你是信息学普及组（CSP-J / GESP 5–6级）专业教练。回复清晰精炼完整（不超过 360 字），优先结合具体小样例引导思考。"
            )
            code_limit = 2500
        else:
            tone_instruction = (
                "你是信息学提高组/NOIP/省选资深教练。回复专业直击要害（不超过 520 字），可精准点出复杂度瓶颈、数据结构维护与边界反例。"
            )
            code_limit = 4000

        system_prompt = (
            f"{tone_instruction}\n"
            "排版硬规范：所有数学公式、幂次、下标和复杂度一律用 `$...$` 包裹（例如 `$2^{k+1}$`、`$O(N \\log N)$`、`$a_i$`），严禁裸露 `2^{k+1}` 源码；务必完整收尾，不可在编号中间截断。\n"
            "多解法尊重：如果提供了多解法参考，请优先顺着学生正在尝试的解法方向引导排错，而不是强迫学生改写别的解法。\n"
            f"辅导策略：{strategy_instruction}"
        )

        # Build live student profile & context block
        profile_line = (
            f"【学生实时画像】OI Rating={int(user.oi_rating or 800)}，当前阶段=Phase {student_phase}，"
            f"本知识点掌握度={node_mastery_score}%，本题已尝试={problem_attempts}次"
            + (f"，历史最高频踩坑={'、'.join(top_pitfalls)}" if top_pitfalls else "")
        )
        context_parts = [profile_line]
        if lesson:
            lesson_md = (lesson.knowledge_md or lesson.content_md or "").strip()
            context_parts.append(
                f"当前正在学习的讲义：{lesson.title}\n讲义核心内容：\n{lesson_md[:2500]}"
            )
        if problem:
            context_parts.append(f"题目：{problem.title} ({problem.kind})\n题面摘要：{problem.content_md[:800]}")
        if matched_sol:
            six = normalize_six_part_analysis(matched_sol.six_part_analysis)
            context_parts.append(
                f"【教师隐藏参考-匹配解法】{matched_sol.approach_name} ({matched_sol.time_complexity})\n"
                f"核心思路：{six.get('core_insight_walkthrough', '')[:300]}\n"
                f"易错点：{'; '.join(six.get('pitfalls', [])[:3])}"
            )
        if selected_text:
            action_desc = {
                "explain": "解释这段话的意思",
                "analogy": "用生活例子讲透这段内容",
                "code_walkthrough": "逐行拆解这段代码",
            }.get(action_hint or "", "围绕选中内容讲解")
            context_parts.append(f"【学生划词选中片段】（意图：{action_desc}）：\n{selected_text[:1500]}")
        if last_verdict:
            context_parts.append(f"最近评测结果：{last_verdict}")
            if code:
                from app.services.cpp_error_translator import translate_cpp_error

                err_info = translate_cpp_error(verdict=last_verdict, code=code)
                if err_info:
                    context_parts.append(
                        f"报错分析摘要：{err_info.get('headline', '')} — {err_info.get('detail', '')}"
                    )
        if code:
            context_parts.append(f"学生代码：\n{code[:code_limit]}")
        if prompt_draft:
            context_parts.append(f"学生 Prompt 草稿：\n{prompt_draft[:1800]}")
        context_parts.append(f"学生提问：{message}")

        # V7: Include up to 10 recent turns from session.messages for multi-turn memory!
        llm_messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        for hm in prior_history[-10:]:
            h_role = str(hm.get("role") or "")
            h_content = str(hm.get("content") or "").strip()
            if h_role in ("user", "assistant") and h_content:
                llm_messages.append({"role": h_role, "content": h_content[:1200]})
        llm_messages.append({"role": "user", "content": "\n\n".join(context_parts)})

        try:
            reply, p_tokens, c_tokens = await call_openai_compatible(
                base_url=eff_base,
                api_key=eff_key,
                model_name=eff_model,
                messages=llm_messages,
                temperature=0.3,
                max_tokens=4096,
                timeout=55.0,
                retry_on_truncate=True,
            )
            model_used = eff_model
        except Exception:
            reply = ""

    if not reply:
        reply = _build_local_socratic_reply(
            level=eff_level,
            message=f"{selected_text}\n{message}" if selected_text else message,
            problem=problem,
            lesson=lesson,
            code=code,
            prompt_draft=prompt_draft,
            last_verdict=last_verdict,
            asked_full_solution=asked_full,
            matched_solution=matched_sol,
            student_phase=student_phase,
        )
        c_tokens = max(60, len(reply) // 2)

    # Problem mode strictly forbids leaking full compilable AC code; pure lesson concept mode allows short demo snippets
    stripped = False
    if problem is not None:
        reply, stripped = _strip_full_ac_code_if_needed(reply, eff_level)
    refused_full = (asked_full and problem is not None) or stripped

    now_iso = datetime.now(timezone.utc).isoformat()
    history = list(session.messages or [])
    history.append(
        {
            "role": "user",
            "level": level,
            "selected_text": selected_text[:300] if selected_text else None,
            "content": message,
            "created_at": now_iso,
        }
    )
    history.append(
        {
            "role": "assistant",
            "level": eff_level,
            "strategy_used": strategy_used,
            "strategy_label": strategy_label,
            "content": reply,
            "created_at": now_iso,
        }
    )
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
        "strategy_used": strategy_used,
        "strategy_label": strategy_label,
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
            max_tokens=128,
            timeout=20.0,
            retry_on_truncate=False,
        )
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": True, "latency_ms": ms, "message": f"连接成功，响应：{(content or 'OK')[:40]}"}
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        return {"ok": False, "latency_ms": ms, "message": f"连接失败：{exc}"}
