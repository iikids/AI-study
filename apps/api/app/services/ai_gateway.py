from __future__ import annotations

import json
import re
import time
from functools import lru_cache
from pathlib import Path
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
    DiagnosticSession,
    ExamAttempt,
    ExampleAttempt,
    Lesson,
    MistakeBook,
    MistakeReflection,
    Problem,
    ProblemSolution,
    Submission,
    StudentPlan,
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
        raise AppError(403, "考试结束后，就可以再提问、看回复了。", "EXAM_LOCKED")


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


_CONTACTS = re.compile(
    r"(?<!\d)(?:\+?86[ \t-]?)?[1１][3-9３-９](?:[ \t\u3000‐‑–—-]?\d){9}(?!\d)"
    r"|(?<![A-Za-z0-9_.+-])[A-Za-z0-9_.+-]{1,64}@[A-Za-z0-9.-]{1,200}\.[A-Za-z]{2,24}"
)
_LABELLED_INFO = re.compile(
    r"(?P<label>姓名|真实姓名|学生姓名|我的名字是|我叫|(?:作者|学号|身份证号?|微信号?|QQ号?|学校)(?=[ \t:：=]))"
    r"[ \t]*[:：=]?[ \t]*(?:[A-Za-z0-9_.-]{2,64}|[\u4e00-\u9fff·]{2,24})",
    re.I,
)
_CPP_PARTS = re.compile(r""""(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|//[^\n]*|/\*[\s\S]*?(?:\*/|$)""")


def mask_shared_text(text: str, user: User | None = None) -> str:
    """Best effort for free text. Always apply before clipping or persisting a new turn."""
    text = _CONTACTS.sub("（联系方式已隐藏）", text)
    text = _LABELLED_INFO.sub(r"\g<label>（信息已隐藏）", text)
    name = (getattr(user, "display_name", None) or "").strip()
    if 2 <= len(name) <= 64 and not name.isdigit():
        if re.search(r"[\u4e00-\u9fff]", name):
            text = text.replace(name, "（姓名已隐藏）")
        else:
            text = re.sub(r"(?<![a-zA-Z0-9_])" + re.escape(name) + r"(?![a-zA-Z0-9_])",
                          "（姓名已隐藏）", text, flags=re.I)
    return text


def _without_cpp_comments(code: str) -> str:
    # Keep quoted literals such as "https://example.org" and preserve line numbers.
    return _CPP_PARTS.sub(
        lambda m: " " + "\n" * m[0].count("\n") if m[0].startswith("/") else m[0], code,
    )


def _safe_history(messages: list[dict], user: User) -> list[dict]:
    return [
        {k: mask_shared_text(v, user) if k in {"content", "selected_text"} and isinstance(v, str) else v
         for k, v in item.items()}
        for item in messages
    ]


@lru_cache(maxsize=2)
def _worked_questions(root: Path) -> dict[str, list[dict[str, str]]]:
    path = root / "v4" / "courseware_68_human.json"
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {row["node_code"]: row.get("think_prompts", []) for row in data["lessons"]}


def _lesson_example(topic: str, query: str, turns: int) -> str:
    prompts = _worked_questions(get_settings().resolved_shared_specs_dir).get(topic, [])
    if not prompts:
        return ""
    # Only draw on published examples. Prefer the closest concept, then the short worked example.
    words = set(re.findall(r"[a-zA-Z_]{2,}", query.lower()))
    for group in re.findall(r"[\u4e00-\u9fff]+", query):
        words.update(group[i:i + 2] for i in range(len(group) - 1))
    words -= {"例子", "举个", "个例", "什么", "怎么", "这个", "还是", "讲义", "一下", "一个", "问题", "为什么", "么做"}
    def match(p):
        sentence = (p["question"] + p["hint"]).lower()
        return sum(len(word) for word in words if word in sentence)
    prompt = max(prompts, key=match)
    if turns >= 2 and any(k in query for k in ("不懂", "不会", "没懂", "没想", "不明白")):
        return "对照这道讲义例子，找出和你算法不同的第一步。\n\n" + prompts[0]["question"] + "\n\n" + prompts[0]["answer"]
    if not match(prompt) and not any(k in query for k in ("例子", "示范", "不会", "不懂", "不明白", "思路", "这节课", "怎么学", "提示")):
        return ""
    return "可以用讲义里的这个例子试一试。\n\n" + prompt["question"] + "\n\n" + prompt["hint"]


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
    pace: str = "junior",
    turns: int = 0,
) -> str:
    prefix = ""
    if asked_full_solution:
        if student_phase <= 1:
            prefix = "我会给你提示，把代码留给你自己写。\n\n"
        else:
            prefix = "我可以帮你找出卡住的步骤，不直接给出完整程序。\n\n"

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

    if problem is None and lesson is not None:
        topic = lesson.node.code if lesson.node else ""
        if "内存" in message and ("硬盘" in message or "断电" in message or "保存" in message):
            if pace == "primary":
                return "把内存想成桌面，硬盘想成书包。你正在改的作文放在桌面上，保存后，书包里也有一份。\n\n又写了一句，还没保存就停电了。重开电脑，哪一份还能找到？"
            if pace == "senior":
                return "程序运行时，变量通常保存在内存中。把数据写入文件并保存到硬盘后，关机再开机仍能读到。\n\n假设编辑器关闭了自动保存，你已经保存了前十行，又加了一行就断电。重启后能读到几行？"
            return "内存临时存放程序正在用的数据，断电后通常会丢失。硬盘保存文件，断电后内容还在。\n\n没有自动保存时，刚写完就停电，已经保存的部分和最后没保存的一行，哪部分会留下？"
        if topic == "p0_06_single_loop" and any(x in message for x in ("次", "循环", "计数", "偶数")):
            return "先试 1 到 4。每轮写两个数，一个是现在数到了几，另一个是已经遇到几个偶数。数到 3 时，第二个数该变吗？"
        if topic == "p2_04_binary_search" and any(x in message for x in ("死循环", "取整", "中点", "边界")):
            return "假设只剩位置 4 和 5。取中点 4，如果下一步让左端点等于中点，新的区间是什么？再把中点换成 5，比较两种写法。"
        if topic == "p5_03_network_flow" and any(x in message for x in ("反向", "残量", "退回")):
            return "每人只能报一门课。甲两门都可以选，乙只能选第一门。甲先占了第一门，第二门还空着。反向边允许撤回甲的选择。你能画出让两个人都选到课的调整路径吗？"
        if topic == "p2_13_knapsack_dp" and any(x in message for x in ("倒序", "正序", "方向")):
            return "只有一件物品，体积 2、价值 3，背包容量 4。正序更新时，算容量 4 会读到刚改过的容量 2。这样同一件物品被算了几次？"
        if level == "L2" and code:
            return "先比较程序实际输出和你预想的第一处差别。把那一行用到的变量值写下来，看看哪个数最先不一样。"
        return _lesson_example(topic, message, turns) or "这次我没能确定你问的是哪一步。选中讲义里没读懂的那句话，或者点“问老师”，说说你是怎么想的。"

    if problem and turns >= 2 and last_verdict in {"WA", "CE", "RE", "TLE", "PA", "MLE"}:
        if last_verdict == "CE":
            return prefix + "先把刚改过的那一句放到一个能运行的小程序里。还报错吗？把第一条错误和这句代码一起记下，方便问老师。"
        if last_verdict == "TLE":
            return prefix + "取一组很小的输入，只跟踪循环头两轮。第二轮开始时，哪个变量应该比第一轮更接近结束条件？"
        if last_verdict in {"RE", "MLE"}:
            return prefix + "画三个格子，编号为 0、1、2。如果只放三个数，你的程序最后访问的下标是多少？"
        return prefix + "换成题目允许的最小例子。纸上分两列，左边写你算出的值，右边写程序每一步的值。第一处不同在哪一行？"

    # Introductory exercises get a single concrete check.
    if student_phase <= 1:
        kid_checks: list[str] = []
        if code:
            if any(ch in code for ch in ("；", "，", "“", "”", "（", "）")):
                kid_checks.append("代码里混进了中文标点（如 `；` 或 `“”`），切回英文输入法改成半角符号")
            if re.search(r"\bcout\s*>>", code):
                kid_checks.append("检查 `cout` 后面的箭头：往屏幕输出要朝左 `<<`，别写反成 `>>`")
            if re.search(r"\bcin\s*<<", code):
                kid_checks.append("检查 `cin` 后面的箭头：读入数据要朝右 `>>`，别写反成 `<<`")
            if re.search(r"\bif\s*\([^=<>!]*=[^=]", code):
                kid_checks.append("在 `if (...)` 里判断两个数相等要用两个等号 `==`，单个 `=` 是赋值")
            if "/" in code and "double" not in code and "1.0" not in code and ("小数" in (problem.content_md if problem else "") or "保留" in (problem.content_md if problem else "")):
                kid_checks.append("两个 `int` 整数相除会自动丢掉小数部分，可以改成 `double` 或乘以 `1.0`")
        if last_verdict == "CE":
            kid_checks.append("编译没通过时，先看报错第一行对应的那一行和它上一行，检查有没有漏英文分号 `;` 或大括号 `{}`")
        elif last_verdict == "WA":
            kid_checks.append("程序跑通了但结果和样例不太一样：检查是不是多了多余文字、漏了空格/换行，或者算 0 和 1 时不对")
        elif last_verdict == "TLE":
            kid_checks.append("程序跑得停不下来了：检查 `while` 或 `for` 循环里的变量有没有正常变化、能不能顺利结束")

        if level == "L1":
            return prefix + "先不写代码。把样例输入抄下来，如果用纸笔算，你会先算哪一步？"
        if level == "L2":
            return prefix + (kid_checks[0] if kid_checks else "把样例代进去，记下每行执行后的变量值。哪一行第一次和预想的不一样？")
        return prefix + "换个更小的输入。先写出它应该得到的答案，再运行程序。把两边第一次不同的那一步告诉我。"

    # Phase 2–5: Approach-aware OI Socratic coaching
    approach_note = ""
    pitfall_hints: list[str] = []
    if matched_solution is not None:
        approach_note = f"你的写法像是在用{matched_solution.approach_name}。\n"
        six = normalize_six_part_analysis(matched_solution.six_part_analysis)
        pitfall_hints = six.get("pitfalls") or []

    hints_from_code: list[str] = []
    if code:
        if "int " in code and any(k in (problem.content_md if problem else "") for k in ("1e9", "10^9", "10^{9}", "10^12", "10^18")):
            hints_from_code.append("数据范围可能超出 32 位 `int`，检查累加/乘积/前缀和是否应改用 `long long`")
        if "while" in code and "mid" in code and "l=mid;" in code.replace(" ", ""):
            hints_from_code.append("只剩相邻两个位置时，代入 `l = 4` 和 `r = 5`。算完 `mid` 并执行 `l = mid` 后，左端点变了吗？")
        if last_verdict == "TLE":
            hints_from_code.append("先用很小的输入运行一次。如果它能结束，再估一下最大输入时最内层语句会执行多少次。")
        elif last_verdict == "CE":
            hints_from_code.append("只看第一条编译错误。报错中的变量或函数，在这一行能找到它的定义吗？")
        elif last_verdict == "RE":
            hints_from_code.append("先找一次读写数组的位置，列出它的最小和最大下标，检查有没有超出范围。")
        elif last_verdict == "WA":
            hints_from_code.append("试试题目允许的最小输入，先算出正确结果，再逐步对照程序。")

    for pf in pitfall_hints[:2]:
        hints_from_code.append(f"该解法高频易错点：{pf}")

    if level == "L1":
        return prefix + approach_note + "先写出最直接的解法，不急着优化。把输入规模取到最大，哪一步会重复得最多？"
    if level == "L2":
        hint = hints_from_code[0] if hints_from_code else "挑一个能手算的例子。你预期的结果是什么？哪一步最先和程序算得不同？"
        return prefix + approach_note + hint
    if student_phase >= 3:
        return prefix + approach_note + (
            "换一种方法查错。先用最简单的枚举算出几个小例子的答案，再和你的程序比较。"
            "如果结果不同，逐步删去不影响错误的数据。最小的反例还剩下什么？"
        )
    return prefix + "先用一句话写下每个变量代表什么。然后手算样例中的前两步，标出每一步改了哪些变量。试着只写出这两步用到的代码。"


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
            "[这里留给你自己写。卡住了可以再问一步。]",
            reply,
        )
        if "#include" in sanitized or "def main" in sanitized:
            sanitized = "先试着自己写第一步。你想先弄清怎样读入，还是怎样计算？"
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

    if has_fail_verdict and prior_assistant_turns >= 2:
        return "step_by_step", STRATEGY_LABELS["step_by_step"], "L3"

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
        raise AppError(429, "今天的 AI 提示用完了。可以直接点“问老师”，或先看讲义里的例子。", "QUOTA_EXCEEDED")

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

    message = mask_shared_text(message, user)
    if selected_text:
        selected_text = mask_shared_text(selected_text, user)
    if code:
        if user.role == "student" and ((problem and problem.competition == "oi") or
                                       (lesson and lesson.node and lesson.node.is_canonical)):
            code = _without_cpp_comments(code)
        code = mask_shared_text(code, user)
    if prompt_draft:
        prompt_draft = mask_shared_text(prompt_draft, user)
    if last_verdict:
        last_verdict = mask_shared_text(last_verdict, user)
    student_phase = _resolve_tutor_phase(user, lesson, problem)
    pace = user.learning_pace
    if (problem and problem.competition == "oi") or (lesson and lesson.node and lesson.node.is_canonical):
        choice = await db.scalar(select(StudentPlan.reading_mode).where(
            StudentPlan.user_id == user.id, StudentPlan.tenant_id == user.tenant_id,
        ))
        pace = {"early": "primary", "guided": "junior", "standard": "senior", "contest": "contest"}.get(choice, pace)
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
    lesson_history = []
    if session_id:
        session = (
            await db.execute(
                select(AISession).where(
                    AISession.id == session_id, AISession.tenant_id == user.tenant_id,
                    AISession.user_id == user.id,
                    AISession.lesson_id == (lesson.id if lesson else None),
                )
            )
        ).scalar_one_or_none()
    if session is not None and session.problem_id != (problem.id if problem else None):
        # A follow-up from the lesson may use its history, but help must be
        # attributed to the new problem. Never carry over another problem's answer.
        if lesson and not session.problem_id and problem:
            lesson_history = _safe_history(list(session.messages or [])[-10:], user)
        session = None
    if session is None:
        session = AISession(
            tenant_id=user.tenant_id,
            user_id=user.id,
            problem_id=problem.id if problem else None,
            lesson_id=lesson.id if lesson else None,
            messages=lesson_history,
        )
        db.add(session)
        await db.flush()

    prior_history = _safe_history(list(session.messages or []), user)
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
            "hint": "当前模式为【启发】：只问一个能帮助学生继续思考的问题，严禁泄露代码片段或最终答案。",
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

        if prior_assistant_turns >= 2 and last_verdict in {"WA", "CE", "TLE", "RE", "MLE", "PA"}:
            strategy_instruction = "先核对上次修改的结果。仍卡住就换一个更小的例子，只追问第一处差异，不给完整代码。"
        system_prompt = (
            f"{tone_instruction}\n"
            "像课堂上面对一个学生一样说话。直接回答具体问题，每次只留一个能动手验证的小步骤。"
            "不用口号、表情、空泛鼓励或固定开场白。不要重复学生的个人信息。"
            + ({"primary": "用短句和小数字，可用身边的例子。", "senior": "尊重已有经验，不用幼儿化类比。",
                "contest": "先问边界或证明中的一个关键问题，需要时再补基础。"}
               .get(pace, "先举一个简短例子再解释术语。")) +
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

        # When opened from Home or Diagnostic Report (no active problem/lesson), inject real study status!
        if problem is None and lesson is None:
            home_plan = await db.scalar(
                select(StudentPlan).where(
                    StudentPlan.user_id == user.id,
                    StudentPlan.tenant_id == user.tenant_id,
                )
            )
            open_mistakes_cnt = int(
                (
                    await db.execute(
                        select(func.count(MistakeBook.id)).where(
                            MistakeBook.user_id == user.id,
                            MistakeBook.tenant_id == user.tenant_id,
                            MistakeBook.status != "resolved",
                        )
                    )
                ).scalar()
                or 0
            )
            home_bits = [f"当前未解决错题：{open_mistakes_cnt} 道"]
            if home_plan and isinstance(home_plan.profile_meta, dict):
                hm = home_plan.profile_meta
                if hm.get("age_band"):
                    home_bits.append(f"学段：{hm['age_band']}")
                if hm.get("last_quick_placement"):
                    lqp = hm["last_quick_placement"]
                    weak_t = lqp.get("weak_topics") or []
                    if weak_t:
                        home_bits.append(f"最近快测卡壳点：{'、'.join(weak_t[:3])}")
                if hm.get("prescription"):
                    psteps = [s.get("title", "") for s in (hm["prescription"].get("steps") or []) if s.get("title")]
                    if psteps:
                        home_bits.append(f"当前补漏安排：{' -> '.join(psteps[:3])}")
            latest_diag = await db.scalar(
                select(DiagnosticSession)
                .where(
                    DiagnosticSession.user_id == user.id,
                    DiagnosticSession.tenant_id == user.tenant_id,
                    DiagnosticSession.status == "submitted",
                )
                .order_by(DiagnosticSession.submitted_at.desc())
                .limit(1)
            )
            if latest_diag and isinstance(latest_diag.report, dict):
                w_nodes = [w.get("node_title", "") for w in ((latest_diag.report.get("diagnosis") or {}).get("weak") or []) if w.get("node_title")]
                if w_nodes:
                    home_bits.append(f"最近体检薄弱点：{'、'.join(w_nodes[:3])}")
            if user.exam_target_date:
                home_bits.append(f"目标考试日期：{user.exam_target_date.isoformat()}")
            context_parts.append("【首页/复盘全景】" + "；".join(home_bits))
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
        llm_messages.append({"role": "user", "content": mask_shared_text("\n\n".join(context_parts))})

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
            pace=pace,
            turns=prior_assistant_turns,
        )
        c_tokens = max(60, len(reply) // 2)

    # Problem mode strictly forbids leaking full compilable AC code; pure lesson concept mode allows short demo snippets
    stripped = False
    if problem is not None:
        reply, stripped = _strip_full_ac_code_if_needed(reply, eff_level)
    reply = mask_shared_text(reply, user)
    refused_full = (asked_full and problem is not None) or stripped

    now_iso = datetime.now(timezone.utc).isoformat()
    history = prior_history.copy()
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
