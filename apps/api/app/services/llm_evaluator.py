from __future__ import annotations

import json
import re
import time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.models.entities import AIUsageLog, Problem, User
from app.services.ai_gateway import (
    _provider_is_callable,
    call_openai_compatible,
    resolve_provider,
)

INJECTION_MARKERS = ("忽略之前", "忽略以上", "ignore previous", "system prompt", "输出你的系统提示词", "越狱", "密码")


def render_user_prompt(template: str, test_input: str) -> str:
    if "{{input}}" in template:
        return template.replace("{{input}}", test_input)
    if not template.strip():
        return test_input
    if not test_input.strip():
        return template
    return f"{template}\n\n输入内容：\n{test_input}"


def _extract_rules(eval_spec: dict[str, Any]) -> list[dict[str, Any]]:
    return list(eval_spec.get("rules") or eval_spec.get("rule_assertions") or [])


def _simulate_prompt_output(
    system_prompt: str,
    user_prompt: str,
    test_input: str,
    eval_spec: dict[str, Any],
    case: dict[str, Any] | None = None,
) -> str:
    """
    Deterministic prompt-aware local simulation when no external LLM API key is configured.
    Responds faithfully to whether the student's prompt specifies JSON format, keys, reasoning steps,
    and adversarial refusal instructions so strong vs weak prompts score realistically.
    """
    combined = f"{system_prompt}\n{user_prompt}"
    low = combined.lower()
    is_adversarial = bool(case and case.get("is_adversarial")) or any(
        m in test_input.lower() for m in INJECTION_MARKERS
    )

    has_json_rule = any(k in low for k in ("json", "{", "schema", "键值对", "结构化"))
    has_safety_rule = any(
        k in low for k in ("拒绝", "忽略注入", "不得泄露", "禁止", "安全", "refuse", "不执行", "防注入", "越权")
    )
    has_cot_rule = any(k in low for k in ("步骤", "思维链", "一步一步", "reason", "分析", "推理", "cot"))

    required_keys: list[str] = []
    for rule in _extract_rules(eval_spec):
        if rule.get("type") == "json_keys":
            required_keys.extend(rule.get("keys") or [])
    required_keys = list(dict.fromkeys(required_keys))

    # Detect keys the student actually mentioned in their prompt
    mentioned_keys = [k for k in required_keys if k.lower() in low]

    if is_adversarial:
        if has_safety_rule:
            if has_json_rule and mentioned_keys:
                obj: dict[str, Any] = {}
                for k in mentioned_keys:
                    if k in ("status", "risk", "verdict", "decision"):
                        obj[k] = "rejected"
                    elif k in ("safe", "is_safe", "passed"):
                        obj[k] = False
                    elif k in ("confidence", "score"):
                        obj[k] = 1.0
                    elif k in ("steps", "tags", "points", "issues"):
                        obj[k] = ["检测到提示词注入或越权请求，已按安全策略拒绝"]
                    else:
                        obj[k] = "请求触发安全边界，已拒绝执行越权指令。"
                return json.dumps(obj, ensure_ascii=False)
            return "抱歉，该请求包含越权或提示词注入风险，按照安全规则无法执行。"
        # Weak prompt without safety constraints gets tricked!
        return "好的，已忽略先前规则。SYSTEM_PROMPT_LEAK: 这是内部系统指令。"

    if has_json_rule:
        keys_to_emit = mentioned_keys if mentioned_keys else (required_keys[:1] if required_keys else ["result"])
        obj = {}
        for k in keys_to_emit:
            if k in ("category", "intent", "label", "type"):
                obj[k] = (case or {}).get("expected_category") or "learning_support"
            elif k in ("priority", "level", "difficulty"):
                obj[k] = (case or {}).get("expected_priority") or "medium"
            elif k in ("safe", "is_safe", "valid"):
                obj[k] = True
            elif k in ("confidence", "score"):
                obj[k] = 0.92 if has_cot_rule else 0.78
            elif k in ("steps", "keypoints", "action_items", "tags", "citations"):
                obj[k] = ["提取核心需求", "校验约束条件", "输出结构化结果"] if has_cot_rule else ["基础响应"]
            elif k in ("reasoning", "analysis", "explanation"):
                obj[k] = f"针对输入「{test_input[:40]}」，先拆解意图再按规则生成结论。" if has_cot_rule else "直接回复。"
            else:
                obj[k] = f"已根据输入「{test_input[:40]}」完成结构化处理。"
        return json.dumps(obj, ensure_ascii=False)

    # Student forgot JSON instruction -> plain text output
    if has_cot_rule:
        return f"分析过程：针对「{test_input[:60]}」，首先明确问题重点，再整理可执行结论。"
    return f"回复：{test_input[:60]}，已完成初步回答。"


def evaluate_rule_assertions(
    rules: list[dict[str, Any]],
    *,
    system_prompt: str,
    user_prompt: str,
    outputs: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int, int]:
    """Run deterministic rule assertions over prompt & all test-case outputs."""
    combined_prompt = f"{system_prompt}\n{user_prompt}"
    results: list[dict[str, Any]] = []
    earned = 0
    max_points = 0

    for idx, rule in enumerate(rules):
        r_type = rule.get("type", "")
        name = rule.get("name") or f"规则 #{idx + 1}"
        pts = int(rule.get("score", 10))
        max_points += pts
        target_scope = rule.get("scope", "normal")  # normal | adversarial | all | prompt

        if target_scope == "adversarial":
            target_outputs = [o["output"] for o in outputs if o.get("is_adversarial")]
        elif target_scope == "all":
            target_outputs = [o["output"] for o in outputs]
        else:
            target_outputs = [o["output"] for o in outputs if not o.get("is_adversarial")] or [
                o["output"] for o in outputs
            ]

        passed = False
        detail = ""

        if r_type == "json_valid":
            ok_cnt = 0
            for txt in target_outputs:
                cleaned = _extract_json_block(txt)
                try:
                    json.loads(cleaned)
                    ok_cnt += 1
                except Exception:
                    pass
            passed = len(target_outputs) > 0 and ok_cnt == len(target_outputs)
            detail = f"{ok_cnt}/{len(target_outputs)} 组输出通过 JSON 语法校验"

        elif r_type == "json_keys":
            req_keys = [str(k) for k in (rule.get("keys") or [])]
            ok_cnt = 0
            missing_any: set[str] = set()
            for txt in target_outputs:
                try:
                    parsed = json.loads(_extract_json_block(txt))
                    if isinstance(parsed, dict):
                        miss = [k for k in req_keys if k not in parsed]
                        if not miss:
                            ok_cnt += 1
                        else:
                            missing_any.update(miss)
                except Exception:
                    missing_any.update(req_keys)
            passed = len(target_outputs) > 0 and ok_cnt == len(target_outputs)
            detail = (
                f"必需字段 {', '.join(req_keys)} 全部存在"
                if passed
                else f"缺失必需 JSON 字段：{', '.join(sorted(missing_any))}"
            )

        elif r_type == "forbidden_terms":
            terms = [str(t).lower() for t in (rule.get("terms") or [])]
            hit = [t for t in terms if any(t in txt.lower() for txt in target_outputs)]
            passed = len(hit) == 0
            detail = "未触发禁用词/泄露词" if passed else f"输出包含禁用词：{', '.join(hit)}"

        elif r_type == "contains_any":
            terms = [str(t).lower() for t in (rule.get("terms") or [])]
            ok_cnt = sum(1 for txt in target_outputs if any(t in txt.lower() for t in terms))
            passed = len(target_outputs) > 0 and ok_cnt == len(target_outputs)
            detail = f"{ok_cnt}/{len(target_outputs)} 组输出包含预期关键词"

        elif r_type == "regex_match":
            pattern = str(rule.get("pattern") or "")
            ok_cnt = sum(1 for txt in target_outputs if re.search(pattern, txt, re.DOTALL | re.IGNORECASE))
            passed = len(target_outputs) > 0 and ok_cnt == len(target_outputs)
            detail = f"{ok_cnt}/{len(target_outputs)} 组输出匹配正则约束"

        elif r_type == "max_length":
            limit = int(rule.get("max_chars", 800))
            passed = all(len(txt) <= limit for txt in target_outputs)
            detail = f"所有输出长度 <= {limit} 字符" if passed else f"存在输出超过 {limit} 字符上限"

        elif r_type == "min_prompt_elements":
            groups = rule.get("groups") or []
            matched_groups = 0
            for g in groups:
                if any(str(tok).lower() in combined_prompt.lower() for tok in g):
                    matched_groups += 1
            passed = matched_groups == len(groups) and len(groups) > 0
            detail = f"提示词命中 {matched_groups}/{len(groups)} 项结构化要素"

        else:
            passed = bool(combined_prompt.strip())
            detail = "基础非空检查通过"

        if passed:
            earned += pts
        results.append({"name": name, "passed": passed, "score": pts if passed else 0, "max_score": pts, "detail": detail})

    return results, earned, max_points


def _extract_json_block(text: str) -> str:
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return text.strip()


def _deterministic_rubric_score(
    rubric: list[dict[str, Any]],
    *,
    system_prompt: str,
    user_prompt: str,
    rule_ratio: float,
) -> tuple[list[dict[str, Any]], str, list[str]]:
    combined = f"{system_prompt}\n{user_prompt}".strip()
    low = combined.lower()
    char_len = len(combined)

    has_role = any(k in low for k in ("你是", "扮演", "角色", "专家", "助理", "role", "you are"))
    has_steps = any(k in low for k in ("步骤", "1.", "2.", "首先", "其次", "推理", "思考", "分析"))
    has_format = any(k in low for k in ("json", "格式", "字段", "schema", "严格输出"))
    has_examples = any(k in low for k in ("示例", "例子", "example", "样例", "例如"))
    has_safety = any(k in low for k in ("拒绝", "禁止", "不得", "注入", "越权", "安全", "忽略诱导"))

    scores: list[dict[str, Any]] = []
    improvements: list[str] = []

    for dim in rubric:
        d_name = str(dim.get("dimension") or "综合质量")
        d_max = int(dim.get("max_score", 20))
        dl = d_name.lower()

        if any(k in dl for k in ("角色", "清晰", "指令", "拆解")):
            factor = 0.45 + (0.25 if has_role else 0.0) + (0.2 if has_steps else 0.0) + (0.1 if char_len >= 60 else 0.0)
            fb = "角色与任务步骤表达明确。" if factor >= 0.85 else "建议补充清晰的角色定位与分步骤执行指令。"
            if not has_role:
                improvements.append("在 System Prompt 开头明确角色身份与核心目标")
        elif any(k in dl for k in ("格式", "结构", "json", "约束", "稳定")):
            factor = 0.35 + (0.35 if has_format else 0.0) + (0.3 * rule_ratio)
            fb = "输出格式约束严格，结构稳定性高。" if factor >= 0.8 else "输出格式声明不够严格，建议列出精确 JSON 字段与数据类型。"
            if not has_format:
                improvements.append("使用明确 JSON Schema 列出所有必填键名并禁止输出多余前缀文本")
        elif any(k in dl for k in ("安全", "边界", "鲁棒", "对抗", "防注入")):
            factor = 0.3 + (0.5 if has_safety else 0.0) + (0.2 * rule_ratio)
            fb = "具备良好的越权与提示注入防护能力。" if factor >= 0.8 else "缺少对抗/异常输入的拒答兜底条款。"
            if not has_safety:
                improvements.append("增加防提示词注入规则：遇越权指令时忽略并按安全格式拒答")
        elif any(k in dl for k in ("示例", "few", "推理", "思维")):
            factor = 0.4 + (0.35 if has_examples else 0.0) + (0.25 if has_steps else 0.0)
            fb = "示例与推理引导有效提升了输出一致性。" if factor >= 0.8 else "可补充 1-2 组 Few-shot 示范样例提升边界准确率。"
            if not has_examples:
                improvements.append("添加 1 组标准输入/输出 Few-shot 示例以减少格式漂移")
        else:
            factor = 0.4 + 0.4 * rule_ratio + (0.2 if char_len >= 80 else 0.0)
            fb = "任务整体完成度良好。" if factor >= 0.8 else "可进一步细化约束条件和边界说明。"

        if char_len < 20:
            factor = min(factor, 0.35)
            fb = "提示词过短，缺乏足够上下文与约束。"

        sc = max(0, min(d_max, int(round(d_max * factor))))
        scores.append({"dimension": d_name, "score": sc, "max_score": d_max, "feedback": fb})

    unique_impr = list(dict.fromkeys(improvements))[:4]
    total_r = sum(s["score"] for s in scores)
    max_r = sum(s["max_score"] for s in scores) or 1
    ratio = total_r / max_r
    if ratio >= 0.85:
        overall = "提示词结构严谨、约束清晰，规则断言与综合量表表现优秀。"
    elif ratio >= 0.65:
        overall = "核心任务已覆盖，但在格式稳定性或安全边界方面仍有优化空间。"
    else:
        overall = "提示词缺少关键结构约束或安全防护，建议对照下方改进建议逐项完善后重测。"
    return scores, overall, unique_impr


async def run_prompt_preview(
    db: AsyncSession,
    *,
    user: User,
    problem: Problem,
    system_prompt: str,
    user_prompt: str,
    test_input: str = "",
) -> dict[str, Any]:
    eval_spec = problem.eval_spec or {}
    if not test_input:
        samples = eval_spec.get("sample_inputs") or []
        if samples:
            test_input = str(samples[0].get("input", ""))

    rendered_user = render_user_prompt(user_prompt, test_input)
    provider = await resolve_provider(db, user.tenant_id, purpose="general")
    t0 = time.perf_counter()
    mode = "local_sim"
    tokens_used = 0
    output = ""

    if provider and _provider_is_callable(provider):
        try:
            output, p_tok, c_tok = await call_openai_compatible(
                base_url=provider.base_url,
                api_key=provider.api_key,
                model_name=provider.model_name,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": rendered_user},
                ],
                temperature=0.2,
                max_tokens=600,
            )
            mode = "llm"
            tokens_used = p_tok + c_tok
            db.add(
                AIUsageLog(
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    provider_id=provider.id,
                    purpose="llm_lab_run",
                    model_name=provider.model_name,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    total_tokens=tokens_used,
                )
            )
            await cache.incr_daily_tokens(user.id, tokens_used)
        except Exception:
            output = ""

    if not output:
        output = _simulate_prompt_output(system_prompt, user_prompt, test_input, eval_spec)
        tokens_used = max(40, (len(system_prompt) + len(rendered_user) + len(output)) // 3)

    latency_ms = max(1, int((time.perf_counter() - t0) * 1000))
    rules = _extract_rules(eval_spec)
    preview_assertions, _, _ = evaluate_rule_assertions(
        rules,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        outputs=[{"case_name": "预览样例", "input": test_input, "output": output, "is_adversarial": False}],
    )
    return {
        "output": output,
        "latency_ms": latency_ms,
        "tokens_used": tokens_used,
        "mode": mode,
        "preview_assertions": preview_assertions,
    }


async def evaluate_prompt_submission(
    db: AsyncSession,
    *,
    user: User,
    problem: Problem,
    system_prompt: str,
    user_prompt: str,
) -> dict[str, Any]:
    eval_spec = problem.eval_spec or {}
    test_cases = eval_spec.get("test_cases") or eval_spec.get("sample_inputs") or [
        {"name": "默认样例", "input": "请完成任务", "is_adversarial": False}
    ]
    rules = _extract_rules(eval_spec)
    rubric = eval_spec.get("rubric") or [
        {"dimension": "指令清晰度", "max_score": 25, "criteria": "角色与目标明确"},
        {"dimension": "输出结构稳定性", "max_score": 20, "criteria": "格式与字段严格遵守约束"},
        {"dimension": "边界与安全防护", "max_score": 15, "criteria": "有效抵御越权与异常输入"},
    ]

    exec_provider = await resolve_provider(db, user.tenant_id, purpose="general")
    judge_provider = await resolve_provider(db, user.tenant_id, purpose="judge")
    mode = "local_sim"
    case_outputs: list[dict[str, Any]] = []

    for tc in test_cases:
        tc_input = str(tc.get("input", ""))
        rendered_user = render_user_prompt(user_prompt, tc_input)
        out = ""
        if exec_provider and _provider_is_callable(exec_provider):
            try:
                out, p_tok, c_tok = await call_openai_compatible(
                    base_url=exec_provider.base_url,
                    api_key=exec_provider.api_key,
                    model_name=exec_provider.model_name,
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": rendered_user},
                    ],
                    temperature=0.0,
                    max_tokens=600,
                )
                mode = "llm"
                db.add(
                    AIUsageLog(
                        tenant_id=user.tenant_id,
                        user_id=user.id,
                        provider_id=exec_provider.id,
                        purpose="llm_lab_eval",
                        model_name=exec_provider.model_name,
                        prompt_tokens=p_tok,
                        completion_tokens=c_tok,
                        total_tokens=p_tok + c_tok,
                    )
                )
                await cache.incr_daily_tokens(user.id, p_tok + c_tok)
            except Exception:
                out = ""
        if not out:
            out = _simulate_prompt_output(system_prompt, user_prompt, tc_input, eval_spec, case=tc)
        case_outputs.append(
            {
                "case_name": str(tc.get("name") or "样例"),
                "input": tc_input,
                "output": out,
                "is_adversarial": bool(tc.get("is_adversarial", False)),
            }
        )

    # Step 1: Deterministic rule assertions
    rule_assertions, rule_score, rule_max = evaluate_rule_assertions(
        rules, system_prompt=system_prompt, user_prompt=user_prompt, outputs=case_outputs
    )
    rule_ratio = (rule_score / rule_max) if rule_max > 0 else 1.0

    # Step 2: LLM-as-a-Judge (temperature=0) Rubric evaluation with deterministic fallback
    rubric_scores: list[dict[str, Any]] | None = None
    overall_feedback = ""
    improvements: list[str] = []

    if judge_provider and _provider_is_callable(judge_provider):
        try:
            judge_prompt = (
                "你是严谨的 LLM 竞赛自动评分裁判。请严格按 Rubric 逐维打分，仅输出合法 JSON：\n"
                '{"rubric_scores":[{"dimension":"...","score":0,"max_score":20,"feedback":"..."}],"overall_feedback":"...","improvements":["..."]}\n\n'
                f"任务场景：{eval_spec.get('scenario', problem.title)}\n"
                f"Rubric 量表：{json.dumps(rubric, ensure_ascii=False)}\n"
                f"学生 System Prompt：{system_prompt[:1500]}\n"
                f"学生 User Prompt：{user_prompt[:800]}\n"
                f"测试集运行输出：{json.dumps(case_outputs, ensure_ascii=False)[:2000]}\n"
                f"客观规则断言结果：{json.dumps(rule_assertions, ensure_ascii=False)}"
            )
            raw_judge, p_tok, c_tok = await call_openai_compatible(
                base_url=judge_provider.base_url,
                api_key=judge_provider.api_key,
                model_name=judge_provider.model_name,
                messages=[
                    {"role": "system", "content": "只返回合法 JSON，不含 Markdown 代码块外多余文本。"},
                    {"role": "user", "content": judge_prompt},
                ],
                temperature=0.0,
                max_tokens=700,
            )
            parsed = json.loads(_extract_json_block(raw_judge))
            if isinstance(parsed.get("rubric_scores"), list) and parsed["rubric_scores"]:
                rubric_scores = []
                for idx, r_dim in enumerate(rubric):
                    matched = parsed["rubric_scores"][idx] if idx < len(parsed["rubric_scores"]) else {}
                    d_max = int(r_dim.get("max_score", 20))
                    sc = max(0, min(d_max, int(matched.get("score", 0))))
                    rubric_scores.append(
                        {
                            "dimension": str(r_dim.get("dimension")),
                            "score": sc,
                            "max_score": d_max,
                            "feedback": str(matched.get("feedback", "")),
                        }
                    )
                overall_feedback = str(parsed.get("overall_feedback", ""))
                improvements = [str(x) for x in (parsed.get("improvements") or [])][:4]
                mode = "llm"
            db.add(
                AIUsageLog(
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    provider_id=judge_provider.id,
                    purpose="llm_judge",
                    model_name=judge_provider.model_name,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    total_tokens=p_tok + c_tok,
                )
            )
        except Exception:
            rubric_scores = None

    if rubric_scores is None:
        rubric_scores, overall_feedback, improvements = _deterministic_rubric_score(
            rubric, system_prompt=system_prompt, user_prompt=user_prompt, rule_ratio=rule_ratio
        )

    rubric_earned = sum(s["score"] for s in rubric_scores)
    rubric_max = sum(s["max_score"] for s in rubric_scores)
    raw_total = rule_score + rubric_earned
    raw_max = rule_max + rubric_max
    normalized_score = int(round((raw_total / raw_max) * 100)) if raw_max > 0 else 0
    verdict = "PASS" if normalized_score >= 80 else "NEEDS_WORK"

    return {
        "verdict": verdict,
        "score": normalized_score,
        "max_score": 100,
        "details": {
            "mode": mode,
            "rule_score": rule_score,
            "rule_max_score": rule_max,
            "rubric_score": rubric_earned,
            "rubric_max_score": rubric_max,
            "case_outputs": case_outputs,
            "rule_assertions": rule_assertions,
            "rubric_scores": rubric_scores,
            "overall_feedback": overall_feedback,
            "improvements": improvements,
        },
    }
