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


# Preserve identifiers, string contents and operator boundaries (e.g. == versus = =).
# This is a comparison against reviewed forms, never an evaluator of submitted C++.
_CPP_TOKEN = re.compile(
    r"""'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|[a-zA-Z_]\w*|\d+(?:\.\d+)?\w*"""
    r"|<<=|>>=|\+\+|--|&&|\|\||<<|>>|::|->|[!%=<>+\-*/&^|]=|\S"
)


def _blank_tokens(text: str) -> tuple[str, ...]:
    return tuple(_CPP_TOKEN.findall(text.strip().translate(_CN_PUNCT_TABLE)))


def _check_blank(q: dict[str, Any], value: Any) -> tuple[bool, str, bool]:
    """Return matched, learner feedback and whether to defer grading."""
    raw = str(value).strip()
    if len(raw) > 1000:
        return False, "这里只需要填空白处的代码。", False
    candidates = q["accepted_answers"]
    if q["type"] == "input" and not q.get("code_snippet"):
        return any(raw.casefold() == str(v).strip().casefold() for v in candidates), "", False
    snippet = q.get("code_snippet", "")
    # Inside quotes, even a space or changed case can affect the output.
    if re.search(r"""["']___""", snippet):
        return raw in candidates, "请检查引号里的大小写和标点。" if raw not in candidates else "", False
    if "freopen(" in snippet and raw == "'w'" and '"w"' in candidates:
        return False, "这里需要一个字符串。单引号括住的是字符，试试英文双引号。", False
    tokens = _blank_tokens(raw)
    accepted = {_blank_tokens(v) for v in candidates}
    if tokens in accepted:
        return True, "", False
    if tokens and tokens[-1] == ";" and not any(t and t[-1] == ";" for t in accepted):
        if re.search(r"___\s*;", snippet):
            return False, "空格后面已经有分号了。只填缺少的部分，再试一次。", False
        return False, "看看空格右边的代码。这里还没到语句末尾，先去掉分号再试。", False
    if any(tuple(x.lower() for x in t) == tuple(x.lower() for x in tokens) for t in accepted):
        return False, "C++ 区分大小写。对照上面的代码，逐个检查变量名和关键字。", False
    if ("i", "%", "2", "==", "0") in accepted and re.search(r"if\s*\(\s*___\s*\)", snippet):
        # These forms are equivalent within an if condition for this integral loop variable.
        if tokens in {_blank_tokens(x) for x in (
            "0 == i % 2", "!(i % 2)", "(i % 2) == 0", "0 == (i % 2)", "(i % 2 == 0)",
            "(i & 1) == 0", "!(i & 1)",
        )}:
            return True, "可以。把 2 和 3 分别代进去，看看只有哪个数会让计数器加一。", False
        if "I" in tokens:
            return False, "循环里用的是小写 i。大写 I 是另一个名字，在这里没有定义。", False
        if tokens in {_blank_tokens(x) for x in ("i % 2", "i % 2 == 1", "i % 2 != 0", "i & 1")}:
            return False, "试着把 2 和 3 代入。现在是奇数会让计数器加一。", False
    if any("==" in t for t in accepted) and "=" in tokens:
        return False, "要判断两边是否相等，用两个等号。一个等号是赋值。", False
    if len(tokens) == 1 and accepted and all(len(t) == 1 for t in accepted):
        return False, "对照空格前后的代码，检查要填的符号或名称。", False
    # A different expression may also work. Do not infer a failure or grant progress.
    return False, "这处写法还没核实，暂不计分。你可以对照参考写法，或请老师看看。", True


def _can_shuffle(q: dict[str, Any]) -> bool:
    """Only reorder clearly labelled choices when no prose depends on a letter or position."""
    choices = q.get("choices", [])
    if q["type"] not in {"select", "single_choice"} or not 2 <= len(choices) <= 8:
        return False
    labels = []
    for idx, choice in enumerate(choices):
        match = re.fullmatch(r"([A-Z])[.、:：)]\s*(.+)", choice.strip())
        if not match or match[1] != chr(65 + idx):
            return False
        labels.append(match[2])
    if q["expected"] not in [chr(65 + idx) for idx in range(len(choices))]:
        return False
    references = r"(?<![a-zA-Z0-9_])[A-H](?![a-zA-Z0-9_])|以上|上述|前两|前面|前三|前四|以上皆|第[一二三四五六七八0-9]个选项"
    return not any(re.search(references, s) for s in [q["prompt"], q["explanation"], *labels])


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
            "shuffle_choices": _can_shuffle(q),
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
            "passed": False,
            "score": 0,
            "needs_review": False,
            "answered_count": 0,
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
    answered_count = 0
    needs_review = False

    for idx, q in enumerate(checks):
        qid = q["id"]
        q_pts = per_score + (1 if idx < rem else 0)
        q_type = q["type"]
        expected = q["expected"]
        bug_line = q.get("bug_line")
        accepted_answers = list(q.get("accepted_answers") or [])
        raw_user = user_answers.get(qid)
        correct = False

        feedback = ""
        uncertain = False
        if raw_user is None or raw_user == [] or not str(raw_user).strip():
            items.append(
                {
                    "id": qid,
                    "type": q_type,
                    "correct": False,
                    "user_answer": None,
                    "feedback": "这题还没作答。",
                    "needs_review": False,
                }
            )
            continue
        answered_count += 1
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
            correct, feedback, uncertain = _check_blank(q, raw_user)
            needs_review |= uncertain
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
                "feedback": feedback,
                "needs_review": uncertain,
                "user_answer": raw_user,
                "expected_answer": expected,
                "bug_line": bug_line,
                "accepted_answers": accepted_answers,
                "explanation": q["explanation"],
            }
        )

    total_count = len(checks)
    pass_required = quick_check_pass_required(total_count)
    passed = answered_count == total_count and correct_count >= pass_required and not needs_review
    return {
        "answered_count": answered_count,
        "needs_review": needs_review,
        "passed": passed,
        "score": earned,
        "max_score": 100,
        "correct_count": correct_count,
        "total_count": total_count,
        "quick_check_pass_required": pass_required,
        "quick_check_total": total_count,
        "items": items,
    }
