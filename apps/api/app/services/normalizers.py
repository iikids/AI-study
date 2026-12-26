from __future__ import annotations

import re
from typing import Any

DIM_LABELS: dict[str, str] = {
    "impl": "代码实现力",
    "model": "算法模型力",
    "thinking": "思维构造力",
    "opt": "复杂度优化力",
    "theory": "初赛理论力",
}

REFLECTION_TAG_META: dict[str, tuple[str, str]] = {
    "idea_stuck": (
        "思路没转过来",
        "读题后先手模小样例，按「数据范围 -> 复杂度上界 -> 常见模型」逐项排查。",
    ),
    "boundary_bug": (
        "边界细节错",
        "提交前必查 n=0/1、极值、重复元素、下标 0/1 起始以及多组测试数据清空。",
    ),
    "overflow_oob": (
        "忘开 long long 或越界",
        "写代码前先估算中间乘积是否超 2e9（改用 long long），数组大小比上限多开 +10。",
    ),
    "complexity_tle": (
        "复杂度超时",
        "估算最坏运算量是否超 1e8，排查隐性 O(N^2) 循环、死循环与未关闭 cin 同步。",
    ),
}

AWARD_ALIAS_MAP = {
    "provincial_team": "provincial",
    "csp_j_1st": "csp_j_1",
    "csp_j_2nd": "csp_j_2",
    "csp_s_1st": "csp_s_1",
    "csp_s_2nd": "csp_s_2",
    "noip_1st": "noip_1",
    "noip_2nd": "noip_2",
}


def normalize_target_award(raw: str) -> str:
    key = (raw or "csp_j_1").strip().lower()
    return AWARD_ALIAS_MAP.get(key, key)


def normalize_purpose(raw: str | None) -> str:
    val = (raw or "general").strip().lower()
    if val == "author":
        return "authoring"
    return val if val in ("general", "tutor", "judge", "authoring") else "general"


def normalize_dimension_weights(raw: dict[str, Any] | None) -> dict[str, float]:
    base = {"impl": 0.25, "model": 0.25, "thinking": 0.2, "opt": 0.15, "theory": 0.15}
    if not isinstance(raw, dict) or not raw:
        return base
    out = {k: max(0.0, float(raw.get(k, 0.0) or 0.0)) for k in base}
    total = sum(out.values())
    if total <= 0:
        return base
    return {k: round(v / total, 4) for k, v in out.items()}


def normalize_six_part_analysis(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Normalize both api-contract-v2 keys and curator curated_s_tier keys cleanly."""
    if not isinstance(raw, dict):
        raw = {}
    pitfalls = raw.get("pitfalls")
    if isinstance(pitfalls, str):
        pitfalls = [line.strip("- •").strip() for line in pitfalls.splitlines() if line.strip()]
    elif not isinstance(pitfalls, list):
        pitfalls = []

    res = {
        "problem_breakdown": str(raw.get("problem_breakdown") or raw.get("breakdown") or "").strip(),
        "brute_force_bottleneck": str(
            raw.get("brute_force_bottleneck") or raw.get("naive_bottleneck") or ""
        ).strip(),
        "core_insight_walkthrough": str(
            raw.get("core_insight_walkthrough") or raw.get("core_derivation") or ""
        ).strip(),
        "pitfalls": [str(p).strip() for p in pitfalls if str(p).strip()],
        "annotated_code_notes": str(
            raw.get("annotated_code_notes") or raw.get("code_walkthrough") or ""
        ).strip(),
        "pattern_mantra": str(raw.get("pattern_mantra") or "").strip(),
    }
    if raw.get("editorial_md"):
        res["editorial_md"] = str(raw["editorial_md"]).strip()
    return res


def normalize_quick_checks_storage(raw_list: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Normalize curator/author quick_checks into canonical storage format."""
    if not isinstance(raw_list, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_list):
        if not isinstance(item, dict):
            continue
        qid = str(item.get("id") or f"qc{idx + 1}")
        q_type = str(item.get("type") or "select").lower()
        prompt = str(item.get("prompt") or item.get("prompt_md") or "").strip()
        expected = item.get("expected") if item.get("expected") is not None else item.get("answer", "")
        choices = item.get("choices") or (["A", "B", "C", "D"] if q_type in ("select", "multiselect") else [])
        explanation = str(item.get("explanation") or "").strip()
        out.append(
            {
                "id": qid,
                "type": q_type,
                "prompt": prompt,
                "choices": [str(c) for c in choices],
                "expected": expected,
                "explanation": explanation,
            }
        )
    return out


def public_quick_checks(raw_list: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Strip expected/answer keys before returning quick_checks to students."""
    normalized = normalize_quick_checks_storage(raw_list)
    return [
        {
            "id": q["id"],
            "type": q["type"],
            "prompt": q["prompt"],
            "choices": q["choices"],
        }
        for q in normalized
    ]


def grade_quick_checks(
    raw_list: list[dict[str, Any]] | None, user_answers: dict[str, Any]
) -> dict[str, Any]:
    checks = normalize_quick_checks_storage(raw_list)
    if not checks:
        return {"passed": True, "score": 100, "max_score": 100, "items": []}

    per_score = 100 // len(checks)
    rem = 100 - per_score * len(checks)
    earned = 0
    items: list[dict[str, Any]] = []
    correct_count = 0

    for idx, q in enumerate(checks):
        qid = q["id"]
        q_pts = per_score + (1 if idx < rem else 0)
        q_type = q["type"]
        expected = q["expected"]
        raw_user = user_answers.get(qid)
        correct = False

        if q_type == "multiselect":
            exp_set = {
                str(x).strip().upper()[:1] if len(str(x).strip()) <= 2 else str(x).strip().upper()
                for x in (expected if isinstance(expected, list) else [expected])
                if str(x).strip()
            }
            if isinstance(raw_user, list):
                usr_set = {str(x).strip().upper() for x in raw_user if str(x).strip()}
            elif isinstance(raw_user, str):
                usr_set = {c.strip().upper() for c in re.split(r"[,\s]+", raw_user) if c.strip()}
            else:
                usr_set = set()
            correct = bool(exp_set) and usr_set == exp_set
        elif q_type == "input":
            usr_s = str(raw_user).strip().lower() if raw_user is not None else ""
            acc = [str(e).strip().lower() for e in (expected if isinstance(expected, list) else str(expected).split("|"))]
            correct = bool(usr_s) and usr_s in acc
        else:
            usr_s = str(raw_user).strip().upper() if raw_user is not None else ""
            exp_s = str(expected).strip().upper()
            # Accept either "A" or "A. ..."
            if usr_s and len(usr_s) > 1 and usr_s[1] in (".", "、", " "):
                usr_s = usr_s[0]
            if exp_s and len(exp_s) > 1 and exp_s[1] in (".", "、", " "):
                exp_s = exp_s[0]
            correct = bool(exp_s) and usr_s == exp_s

        if correct:
            earned += q_pts
            correct_count += 1

        items.append(
            {
                "id": qid,
                "correct": correct,
                "user_answer": raw_user,
                "expected_answer": expected,
                "explanation": q["explanation"],
            }
        )

    passed = correct_count == len(checks)
    return {
        "passed": passed,
        "score": earned,
        "max_score": 100,
        "items": items,
    }
