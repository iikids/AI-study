"""Publish shipped lesson revisions without replacing a teacher's own materials."""

from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.models.entities import Lesson


def _fingerprint(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def lesson_baseline(root: Path) -> dict[str, dict[str, Any]]:
    file = root / "v7" / "handout_baseline_898f8ef.json"
    return json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}


def refresh_unedited_material(
    lesson: Lesson,
    previous: dict[str, Any],
    *,
    intro: str,
    body: str,
    checks: list[dict[str, Any]],
) -> None:
    """Use independent guards so a local quiz edit survives an update to the handout."""
    if not previous:
        return
    if intro and _fingerprint(lesson.story_md) == previous["intro"]:
        lesson.story_md = intro
    if body and _fingerprint(lesson.knowledge_md) in (previous["text"], previous.get("first_revision")):
        if lesson.content_md == lesson.knowledge_md:
            lesson.content_md = body
        lesson.knowledge_md = body
    if checks and _fingerprint(lesson.quick_checks) in previous["checks"]:
        lesson.quick_checks = checks


@lru_cache(maxsize=2)
def demonstrations(root: Path) -> dict[str, dict[str, Any]]:
    path = root / "v8" / "lesson_examples.json"
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}


def student_title(name: str) -> str:
    """Keep custom course names; shorten a few old catalog labels for learners."""
    return {
        "Phase 0 综合测评与 GESP 1-2 模考": "入门综合练习与 GESP 1–2 级模拟考试",
        "CSP-J 初赛高频思维、考场骗分与对拍": "CSP-J 初赛常见题型、部分分与对拍",
        "线性动态规划与状态定义方法论": "线性动态规划，怎样定义状态",
        "树形 DP 与换根 DP 模板体系": "树形动态规划与换根",
        "字符串哈希、Trie 与 CSP-S Subtask 策略": "字符串哈希、字典树与 CSP-S 分档得分",
        "NOIP 真题全真复盘与省一冲刺策略": "NOIP 真题复习与考场安排",
        "高阶 DP 优化：斜率优化、决策单调性与 WQS 二分": "动态规划进阶，斜率优化、决策单调性与 WQS 二分",
        "线性基、多项式/生成函数初探与省选压轴思维": "线性基、多项式与生成函数入门",
    }.get(name, name)
