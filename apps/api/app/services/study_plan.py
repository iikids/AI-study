"""The bookmark, study preferences and review queue never grant learning credit."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import (
    GoalCheck,
    LessonPractice,
    MistakeReflection,
    Problem,
    StudentPlan,
    Submission,
    User,
)
from app.services.normalizers import REFLECTION_TAG_META
from app.services.practice_rules import choose_followup, judged_attempt


def default_plan(user: User) -> StudentPlan:
    return StudentPlan(
        user_id=user.id,
        tenant_id=user.tenant_id,
        reading_mode={"primary": "early", "junior": "guided"}.get(user.learning_pace, "standard"),
        minutes=10 if user.learning_pace == "primary" else 20,
        goal="learn",
        checkpoint=0,
        profile_meta={},
    )


def preferences(plan: StudentPlan) -> dict[str, Any]:
    return {
        name: getattr(plan, name)
        for name in ("reading_mode", "minutes", "goal", "node_id", "step", "checkpoint")
    }


async def load_plan(db: AsyncSession, user: User) -> StudentPlan:
    return await db.scalar(
        select(StudentPlan).where(
            StudentPlan.tenant_id == user.tenant_id,
            StudentPlan.user_id == user.id,
        )
    ) or default_plan(user)


def action(node: dict[str, Any], step: str, title: str, subtitle: str, route: str) -> dict[str, Any]:
    return {
        "step": step,
        "title": title,
        "subtitle": subtitle,
        "route": route,
        "node_id": node["id"],
        "node_code": node["code"],
        "course_phase": node["phase"],
        "lesson_id": node["lesson_id"],
        "problem_id": None,
        "exam_id": None,
    }


def _build_session_steps(
    *,
    minutes: int,
    primary: dict[str, Any],
    queue: list[dict[str, Any]],
    alternative: dict[str, Any] | None,
    refresh_node: dict[str, Any] | None,
    available: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build 1-3 concrete, time-matched steps (warmup -> core -> verify) in plain Chinese."""
    steps: list[dict[str, Any]] = []
    seen_routes: set[str] = set()

    def _add(step_type: str, label: str, title: str, reason: str, est_min: int, route: str, node_id: str | None = None) -> None:
        if route in seen_routes:
            return
        seen_routes.add(route)
        steps.append({
            "step_type": step_type,
            "label": label,
            "title": title,
            "reason": reason,
            "est_minutes": est_min,
            "route": route,
            "node_id": node_id,
        })

    # Step 1: Primary action always comes first
    primary_min = 10 if minutes == 10 else (5 if primary["step"] in ("回想", "复刷") else 15)
    primary_type = "warmup" if primary["step"] in ("回想", "复刷") else ("verify" if primary["step"] in ("练", "考") else "core")
    primary_label = {"warmup": "先热个身", "core": "今天主课", "verify": "动手试一题"}[primary_type]
    _add(
        primary_type,
        primary_label,
        primary["title"],
        primary["subtitle"],
        primary_min,
        primary["route"],
        primary.get("node_id"),
    )

    if minutes <= 10:
        return steps

    # Step 2 (20m+): pair warmup with core, or core with practice/refresh
    if primary_type == "warmup":
        if alternative:
            _add(
                "core",
                "接着学新课",
                alternative["title"],
                alternative["subtitle"],
                15 if minutes == 20 else 20,
                alternative["route"],
                alternative.get("node_id"),
            )
    else:
        if queue:
            q0 = queue[0]
            _add("warmup", "顺手复习", q0["title"], q0["subtitle"], 5, q0["route"], q0.get("node_id"))
        elif refresh_node:
            _add(
                "warmup",
                "防忘小抽查",
                f"回头看看「{refresh_node['title']}」",
                "这课过了一个月啦，花 5 分钟试一题防生疏。",
                5,
                f"/student/practice?node={refresh_node['id']}",
                refresh_node["id"],
            )
        elif primary.get("node_id") and primary["node_id"] in available:
            nd = available[primary["node_id"]]
            if primary["step"] in ("学", "续读", "回顾"):
                _add(
                    "verify",
                    "做几道随堂题",
                    f"检验「{nd['title']}」",
                    "读完例子合上书，自己选几道小题试一试。",
                    8 if minutes == 20 else 12,
                    f"/student/learn?node={nd['id']}&tab=drill",
                    nd["id"],
                )

    if minutes < 40:
        return steps[:2]

    # Step 3 (40m): independent problem transfer check
    target_nid = primary.get("node_id") or (alternative.get("node_id") if alternative else None)
    if target_nid and target_nid in available:
        nd = available[target_nid]
        _add(
            "verify",
            "独立写一题",
            f"自己做一道「{nd['title']}」新题",
            "不看提示独立写对，才算真正吃透。",
            15,
            f"/student/practice?node={nd['id']}",
            nd["id"],
        )
    elif refresh_node:
        _add(
            "warmup",
            "防忘小抽查",
            f"回头看看「{refresh_node['title']}」",
            "这课学完一阵子了，做道新题保持手感。",
            10,
            f"/student/practice?node={refresh_node['id']}",
            refresh_node["id"],
        )

    return steps[:3]


async def today(
    db: AsyncSession,
    user: User,
    nodes: list[dict[str, Any]],
    primary: dict[str, Any],
    now: datetime,
    onboard: bool,
    *,
    days_since_last_active: int | None = None,
    weeks_to_exam: int | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    plan = await load_plan(db, user)
    result = preferences(plan)
    pmeta = dict(plan.profile_meta or {})
    available = {n["id"]: n for n in nodes if n["unlocked"] and n["lesson_id"]}
    queue: list[dict[str, Any]] = []
    result["reviews"] = queue
    result["session_steps"] = []
    result["coach_opening"] = ""
    result["stuck_alert"] = None
    result["fast_track_hint"] = None
    result["refresh_node"] = None

    if not available or onboard:
        return result, primary

    due_goals = set(
        await db.scalars(
            select(GoalCheck.lesson_id).where(
                GoalCheck.tenant_id == user.tenant_id,
                GoalCheck.user_id == user.id,
                GoalCheck.due_at <= now,
            )
        )
    )
    for node in available.values():
        if node["lesson_id"] in due_goals:
            queue.append(
                action(
                    node,
                    "回想",
                    node["title"],
                    "上次做过的小题换了条件，看看你会怎么想。",
                    f"/student/learn?node={node['id']}&tab=drill&recall=1",
                )
            )
    due = await db.scalars(
        select(LessonPractice)
        .where(
            LessonPractice.tenant_id == user.tenant_id,
            LessonPractice.user_id == user.id,
            LessonPractice.node_id.in_(available.keys()),
            LessonPractice.next_review_at <= now,
        )
        .order_by(LessonPractice.next_review_at, LessonPractice.id)
    )
    stuck_from_practice: dict[str, Any] | None = None
    for record in due:
        node = available[record.node_id]
        if node["lesson_id"] != record.lesson_id or record.lesson_id in due_goals:
            continue
        state = record.state or {}
        if state.get("fail_streak", 0) >= 2 and stuck_from_practice is None:
            stuck_from_practice = {
                "node_id": node["id"],
                "node_title": node["title"],
                "reason": f"「{node['title']}」的随堂题连错了两次，先退一步看个小例子不着急。",
                "review_route": f"/student/learn?node={node['id']}&tab=lecture",
                "easier_route": f"/student/practice?node={node['id']}",
            }
        if state.get("repair") or state.get("fail_streak"):
            reason = "上次有一道没想清楚。换个例子再试试。"
        elif state.get("day1_done"):
            reason = "再做一道新题，看看这个方法还会不会用。"
        else:
            reason = "先不看讲义，试试能不能想起上次的做法。"
        queue.append(
            action(
                node,
                "回想",
                node["title"],
                reason,
                f"/student/learn?node={node['id']}&tab=drill",
            )
        )

    # Check 30-day mastered nodes needing gentle anti-forgetting refresh
    refresh_node = next(
        (n for n in available.values() if n.get("needs_refresh")),
        None,
    )
    if refresh_node:
        result["refresh_node"] = {
            "id": refresh_node["id"],
            "title": refresh_node["title"],
            "route": f"/student/practice?node={refresh_node['id']}",
        }

    bookmark = available.get(plan.node_id)
    current = available.get(primary.get("node_id"))
    if bookmark and (
        bookmark["quick_check_passed"]
        or bookmark["independent"]
        or bookmark["status"] == "mastered"
        or bookmark["exempt"]
    ):
        bookmark = None
    if bookmark is None:
        result.update(node_id=None, step=None, checkpoint=0)
    if primary["step"] != "复刷" and not (current and current["review_due"]):
        if plan.goal == "practice":
            practice = next(
                (
                    n
                    for n in available.values()
                    if n["quick_check_passed"] and not n["independent"] and n["status"] != "mastered"
                ),
                None,
            )
            if practice:
                primary = action(
                    practice,
                    "练",
                    practice["title"],
                    "先自己写一道，遇到困难再用提示。",
                    "/student/practice",
                )
            elif bookmark or (current and primary["step"] == "学"):
                target = bookmark or current
                primary = action(
                    target,
                    "随堂练",
                    target["title"],
                    "先做随堂题。哪一步想不起来，就回到讲义看例子。",
                    f"/student/learn?node={target['id']}&tab=drill",
                )
        elif plan.goal == "exam":
            if any(n["independent"] or n["status"] == "mastered" for n in available.values()):
                primary = {
                    **primary,
                    "step": "考",
                    "title": "选一套合适的模拟卷",
                    "subtitle": "先看题量和时限。时间不够，可以先复习一道错题。",
                    "route": "/student/exam",
                    "node_id": None,
                    "lesson_id": None,
                    "node_code": None,
                }
            elif current:
                primary = action(
                    current,
                    "随堂练",
                    current["title"],
                    "先试试这课的题，做完再选一套模拟卷。",
                    f"/student/learn?node={current['id']}&tab=drill",
                )
        elif bookmark and plan.step:
            drill = plan.step == "drill"
            primary = action(
                bookmark,
                "随堂练" if drill else "续读",
                bookmark["title"],
                "上次读到了随堂练。可以接着做，也可以回看讲义。"
                if drill
                else f"上次读到第 {plan.checkpoint + 1} 段。先想想上一段说了什么。",
                f"/student/learn?node={bookmark['id']}&tab={plan.step}",
            )
    if primary["step"] == "练" and primary.get("node_id") in available:
        node = available[primary["node_id"]]
        order = [node] + [n for n in available.values() if n["id"] != node["id"] and n["review_due"]]
        order.extend(
            n
            for n in available.values()
            if not n["review_due"]
            and n["id"] != node["id"]
            and not n["exempt"]
            and n["status"] != "mastered"
            and not n["independent"]
        )
        for candidate in order:
            if not (candidate["quick_check_passed"] or candidate["review_due"]):
                primary = action(
                    candidate,
                    "学",
                    candidate["title"],
                    "先读一段，看看例子里发生了什么。",
                    "/student/learn",
                )
                break
            tasks = await choose_followup(db, user, node_id=candidate["id"], limit=1)
            if tasks:
                if candidate["id"] != node["id"]:
                    primary = action(
                        candidate,
                        "练",
                        candidate["title"],
                        "这课有一道没做过的题，先自己试试。",
                        "/student/practice",
                    )
                primary = {
                    **primary,
                    "route": f"/student/problems/{tasks[0].id}",
                    "problem_id": tasks[0].id,
                }
                break
        else:
            primary = action(
                node,
                "回顾",
                node["title"],
                "这课暂时没有合适的新题。可以先看例子，换个条件自己算一遍。",
                f"/student/learn?node={node['id']}&tab=lecture",
            )
    if queue:
        if primary["route"] != queue[0]["route"]:
            result["alternative"] = primary
        else:
            node = available[primary["node_id"]]
            result["alternative"] = action(
                node,
                "读",
                "读讲义",
                "先看本课的例子。",
                f"/student/learn?node={node['id']}&tab=lecture",
            )
        primary = queue[0]

    # Detect recent coding stall (same unsolved problem failed >= 2 times in last 7 days)
    stuck_alert = stuck_from_practice
    week_ago = now - timedelta(days=7)
    recent_subs = (
        await db.execute(
            select(Submission.problem_id, Problem.node_id, Problem.title, Submission.verdict)
            .join(Problem, Problem.id == Submission.problem_id)
            .where(
                Submission.tenant_id == user.tenant_id,
                Submission.user_id == user.id,
                Problem.competition == "oi",
                Submission.created_at >= week_ago,
                judged_attempt(),
            )
            .order_by(Submission.created_at.desc())
            .limit(20)
        )
    ).all()
    if stuck_alert is None and recent_subs:
        fail_counter: Counter[str] = Counter()
        passed_pids: set[str] = set()
        meta_by_pid: dict[str, tuple[str, str]] = {}
        for pid, nid, ptitle, verdict in recent_subs:
            meta_by_pid[pid] = (nid, ptitle)
            if verdict in ("AC", "PASS"):
                passed_pids.add(pid)
            elif pid not in passed_pids:
                fail_counter[pid] += 1
        for pid, cnt in fail_counter.most_common(1):
            if cnt >= 2:
                nid, ptitle = meta_by_pid[pid]
                nd_title = available.get(nid, {}).get("title") or ptitle
                stuck_alert = {
                    "node_id": nid,
                    "node_title": nd_title,
                    "problem_id": pid,
                    "problem_title": ptitle,
                    "reason": f"「{ptitle}」连着试了 {cnt} 次没过，别硬死磕啦，换个简单例子热热身，或者找人点拨一下。",
                    "review_route": f"/student/learn?node={nid}&tab=lecture",
                    "easier_route": f"/student/practice?node={nid}",
                }
    result["stuck_alert"] = stuck_alert

    # Detect fast-track learners (3+ independent nodes & zero recent stall) -> gentle jump suggestion
    independent_cnt = sum(1 for n in available.values() if n.get("independent") or n["status"] == "mastered")
    remaining_unmastered = sum(1 for n in nodes if not n.get("exempt") and n["status"] != "mastered")
    if stuck_alert is None and independent_cnt >= 3 and remaining_unmastered >= 10 and int(user.oi_rating or 800) < 1600:
        recent_pass_only = bool(recent_subs) and all(v in ("AC", "PASS") for _, _, _, v in recent_subs[:4])
        if recent_pass_only:
            result["fast_track_hint"] = {
                "show": True,
                "message": "最近几道题做得都很顺手！要是觉得前面的课偏简单，可以花几分钟测一下，把已经熟的课直接跳过去。",
                "route": "/student/test?quick=1",
            }

    # Build real 1-3 step time-matched session plan
    result["session_steps"] = _build_session_steps(
        minutes=int(plan.minutes or 20),
        primary=primary,
        queue=queue[1:] if queue else [],
        alternative=result.get("alternative"),
        refresh_node=refresh_node,
        available=available,
    )

    # Craft 1 warm, plain-Chinese opening sentence (zero AI-ese!)
    recent_ref_tag = await db.scalar(
        select(MistakeReflection.tag)
        .where(
            MistakeReflection.tenant_id == user.tenant_id,
            MistakeReflection.user_id == user.id,
        )
        .order_by(MistakeReflection.created_at.desc())
        .limit(1)
    )
    focus_topic = (
        available.get(primary.get("node_id"), {}).get("title")
        or primary["title"].replace("继续学习：", "").replace("再试一次：", "").replace("自己试试：", "")
    )
    prescription = pmeta.get("prescription") if isinstance(pmeta, dict) else None
    if days_since_last_active is not None and days_since_last_active >= 5:
        opening = f"好几天没见啦，欢迎回来！今天不用赶进度，先花 {plan.minutes} 分钟找找手感就行。"
    elif stuck_alert is not None:
        opening = f"上次在「{stuck_alert['node_title']}」卡了一小下很正常，今天先换个轻松一点的方式顺一遍。"
    elif primary["step"] == "复刷" and recent_ref_tag:
        tag_name = REFLECTION_TAG_META.get(str(recent_ref_tag), (str(recent_ref_tag), ""))[0]
        opening = f"上次主要卡在「{tag_name}」，今天先花 5 分钟换道新题踩稳，过关了再学新内容。"
    elif isinstance(prescription, dict) and prescription.get("steps") and primary.get("node_id") in (prescription.get("focus_node_ids") or []):
        opening = f"按上次「{prescription.get('preset_name') or '体检'}」的结果，咱们先把「{focus_topic}」这块补牢。"
    elif weeks_to_exam is not None and weeks_to_exam <= 16:
        opening = f"离目标考试还有 {max(1, weeks_to_exam)} 周，今天顺着「{focus_topic}」往前推一步就稳在节奏上。"
    elif result["fast_track_hint"]:
        opening = f"最近手感很顺，今天花 {plan.minutes} 分钟推进「{focus_topic}」，轻松拿下。"
    elif plan.reading_mode == "early":
        opening = f"今天只要花 {plan.minutes} 分钟，咱们先把「{focus_topic}」弄明白，一步步来。"
    else:
        opening = f"今天安排好了 {plan.minutes} 分钟的节奏，先从「{focus_topic}」开始。"
    result["coach_opening"] = opening

    return result, primary
