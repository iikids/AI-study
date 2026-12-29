from __future__ import annotations

import math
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


DRILL_TIER_LABELS: dict[str, str] = {
    "imitation": "热身模仿",
    "core": "核心实战",
    "variation": "变式巩固",
    "challenge": "进阶挑战",
}

_CN_PUNCT_TABLE = str.maketrans(
    {
        "；": ";",
        "，": ",",
        "（": "(",
        "）": ")",
        "［": "[",
        "］": "]",
        "｛": "{",
        "｝": "}",
        "＜": "<",
        "＞": ">",
        "＝": "=",
        "＋": "+",
        "－": "-",
        "＊": "*",
        "／": "/",
        "％": "%",
        "：": ":",
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
        "\u3000": " ",
        "\u00a0": " ",
    }
)


def _normalize_fill_blank(text: Any) -> str:
    """Normalize C++/OI fill-in-the-blank answer tolerating whitespace & full-width punctuation."""
    s = str(text if text is not None else "").translate(_CN_PUNCT_TABLE).strip()
    if not s:
        return ""
    # Collapse whitespace runs first
    s = re.sub(r"\s+", " ", s)
    # Remove spaces directly adjacent to common C++ operators / delimiters
    s = re.sub(r"\s*([+\-*/%=<>!&|^,:;()\[\]{}])\s*", r"\1", s)
    # Preserve case when quotes (char/string literals) are present; otherwise case-insensitive
    if "'" in s or '"' in s:
        return s
    return s.lower()


def _extract_bug_line_int(raw: Any) -> int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        return raw
    s = str(raw).strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)
    m = re.match(r"^(?:第\s*)?(\d+)\s*行?$", s)
    if m:
        return int(m.group(1))
    m = re.match(r"^(?:line|l)\s*#?\s*(\d+)$", s, re.IGNORECASE)
    if m:
        return int(m.group(1))
    return None


def normalize_quick_checks_storage(raw_list: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Normalize curator/author quick_checks (V2/V3/V5.2 3-type) into canonical storage format."""
    if not isinstance(raw_list, list):
        return []
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_list):
        if not isinstance(item, dict):
            continue
        qid = str(item.get("id") or f"qc{idx + 1}")
        q_type = str(item.get("type") or "single_choice").strip().lower()
        prompt = str(item.get("prompt") or item.get("prompt_md") or item.get("question") or "").strip()
        code_snippet = str(item.get("code_snippet") or item.get("code") or "").rstrip()
        explanation = str(item.get("explanation") or "").strip()

        raw_expected = item.get("expected") if item.get("expected") is not None else item.get("answer")
        raw_choices = item.get("choices") or item.get("options")

        if q_type == "code_bug_hunt":
            bug_line = _extract_bug_line_int(item.get("bug_line"))
            if bug_line is None:
                bug_line = _extract_bug_line_int(raw_expected)
            expected: Any = raw_expected if raw_expected is not None else (bug_line if bug_line is not None else "")
            choices = [str(c) for c in raw_choices] if isinstance(raw_choices, list) else []
            entry: dict[str, Any] = {
                "id": qid,
                "type": "code_bug_hunt",
                "prompt": prompt,
                "code_snippet": code_snippet,
                "choices": choices,
                "bug_line": bug_line,
                "expected": expected,
                "explanation": explanation,
            }
            out.append(entry)
        elif q_type in ("fill_blank", "input"):
            acc_raw = item.get("accepted_answers")
            accepted: list[str] = []
            if isinstance(acc_raw, list):
                accepted = [str(x).strip() for x in acc_raw if str(x).strip()]
            elif isinstance(acc_raw, str) and acc_raw.strip():
                accepted = [x.strip() for x in acc_raw.split("|") if x.strip()]
            if not accepted and raw_expected is not None:
                if isinstance(raw_expected, list):
                    accepted = [str(x).strip() for x in raw_expected if str(x).strip()]
                else:
                    accepted = [x.strip() for x in str(raw_expected).split("|") if x.strip()]
            expected = raw_expected if raw_expected is not None else (accepted[0] if accepted else "")
            out.append(
                {
                    "id": qid,
                    "type": q_type,
                    "prompt": prompt,
                    "code_snippet": code_snippet,
                    "choices": [],
                    "accepted_answers": accepted,
                    "expected": expected,
                    "explanation": explanation,
                }
            )
        else:
            choices = (
                [str(c) for c in raw_choices]
                if isinstance(raw_choices, list) and raw_choices
                else (["A", "B", "C", "D"] if q_type in ("select", "single_choice", "multiselect") else [])
            )
            entry = {
                "id": qid,
                "type": q_type,
                "prompt": prompt,
                "choices": choices,
                "expected": raw_expected if raw_expected is not None else "",
                "explanation": explanation,
            }
            if code_snippet:
                entry["code_snippet"] = code_snippet
            out.append(entry)
    return out


def public_quick_checks(raw_list: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Strip expected/answer/bug_line/accepted_answers keys before returning quick_checks to students."""
    normalized = normalize_quick_checks_storage(raw_list)
    result: list[dict[str, Any]] = []
    for q in normalized:
        pub: dict[str, Any] = {
            "id": q["id"],
            "type": q["type"],
            "prompt": q["prompt"],
            "choices": q.get("choices", []),
        }
        if q.get("code_snippet") or q["type"] in ("code_bug_hunt", "fill_blank"):
            pub["code_snippet"] = q.get("code_snippet", "")
        result.append(pub)
    return result


def quick_check_pass_required(total: int) -> int:
    """V7 unified quick-check pass count: >=75% when total<=4 (3/4 passes), >=80% when total>=5 (5/6 passes)."""
    if total <= 0:
        return 0
    threshold = 0.75 if total <= 4 else 0.80
    return int(math.ceil(total * threshold - 1e-9))


def grade_quick_checks(
    raw_list: list[dict[str, Any]] | None, user_answers: dict[str, Any]
) -> dict[str, Any]:
    checks = normalize_quick_checks_storage(raw_list)
    if not checks:
        return {
            "passed": True,
            "score": 100,
            "max_score": 100,
            "correct_count": 0,
            "total_count": 0,
            "quick_check_pass_required": 0,
            "quick_check_total": 0,
            "items": [],
        }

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
        bug_line = q.get("bug_line")
        accepted_answers = list(q.get("accepted_answers") or [])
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
        elif q_type == "code_bug_hunt":
            usr_line = _extract_bug_line_int(raw_user)
            if bug_line is not None and usr_line is not None:
                correct = usr_line == bug_line
            else:
                usr_s = str(raw_user).strip().upper() if raw_user is not None else ""
                exp_s = str(expected).strip().upper()
                if usr_s and len(usr_s) > 1 and usr_s[1] in (".", "、", " "):
                    usr_s = usr_s[0]
                if exp_s and len(exp_s) > 1 and exp_s[1] in (".", "、", " "):
                    exp_s = exp_s[0]
                correct = bool(exp_s) and usr_s == exp_s
        elif q_type in ("fill_blank", "input"):
            usr_norm = _normalize_fill_blank(raw_user)
            cand_list = accepted_answers or (
                [str(e) for e in expected] if isinstance(expected, list) else str(expected).split("|")
            )
            acc_norms = [_normalize_fill_blank(c) for c in cand_list if _normalize_fill_blank(c)]
            if usr_norm:
                if usr_norm in acc_norms:
                    correct = True
                elif usr_norm.endswith(";"):
                    # Forgive an extra trailing semicolon when accepted answer itself omits semicolon
                    stripped = usr_norm[:-1].strip()
                    if stripped and any(a == stripped and not a.endswith(";") for a in acc_norms):
                        correct = True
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
                "type": q_type,
                "correct": correct,
                "user_answer": raw_user,
                "expected_answer": expected,
                "bug_line": bug_line,
                "accepted_answers": accepted_answers,
                "explanation": q["explanation"],
            }
        )

    total_count = len(checks)
    pass_required = quick_check_pass_required(total_count)
    passed = correct_count >= pass_required
    return {
        "passed": passed,
        "score": earned,
        "max_score": 100,
        "correct_count": correct_count,
        "total_count": total_count,
        "quick_check_pass_required": pass_required,
        "quick_check_total": total_count,
        "items": items,
    }
