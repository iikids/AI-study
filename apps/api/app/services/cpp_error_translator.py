from __future__ import annotations

import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import AIUsageLog, Problem, User
from app.services.ai_gateway import (
    _provider_is_callable,
    call_openai_compatible,
    resolve_provider,
)

CHINESE_PUNCT_MAP = {
    "；": ";",
    "，": ",",
    "（": "(",
    "）": ")",
    "“": '"',
    "”": '"',
    "‘": "'",
    "’": "'",
    "《": "<",
    "》": ">",
    "：": ":",
    "！": "!",
    "？": "?",
}

_LINE_RE = re.compile(r"(?:main|solution|prog|code)[^:\n]*:(\d+):(?:\d+:)?")
_UNDECLARED_RE = re.compile(r"'([^']+)'\s+was not declared in this scope")


def _extract_line_no(text: str) -> int | None:
    m = _LINE_RE.search(text or "")
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            return None
    return None


def _find_chinese_punct_in_code(code: str) -> tuple[int, str] | None:
    for idx, line in enumerate((code or "").splitlines(), start=1):
        # Ignore single-line comments so Chinese comments don't trigger false alarms
        cleaned = re.sub(r"//.*", "", line)
        # Also ignore string literals "..."
        cleaned = re.sub(r'"[^"]*"', "", cleaned)
        for ch in CHINESE_PUNCT_MAP:
            if ch in cleaned:
                return idx, ch
    return None


def _translate_python_error(raw: str, low: str, v: str, line_no: int | None) -> dict[str, Any] | None:
    """Translate common Python3 tracebacks into friendly Chinese explanations."""
    py_line_m = re.findall(r'File\s+"[^"]+",\s+line\s+(\d+)', raw)
    py_line = int(py_line_m[-1]) if py_line_m else line_no
    loc = f"第 {py_line} 行" if py_line else "代码里"

    if "indentationerror" in low or "taberror" in low:
        return {
            "headline": f"{loc}出现 Python 缩进错误（IndentationError）",
            "detail": "Python 严格依靠行首空格决定代码块归属，常见原因是混用了 Tab 和空格，或某一行多/少了空格。",
            "line_no": py_line,
            "suggestion": "统一使用 4 个空格缩进，检查 `if`/`for`/`def` 下一行是否对齐。",
            "category": "py_indentation",
        }
    if "syntaxerror" in low:
        return {
            "headline": f"{loc}存在 Python 语法错误（SyntaxError）",
            "detail": "解释器看不懂这一行写法，常见原因是漏了末尾英文冒号 `:`、括号/引号没配对，或混入了中文标点。",
            "line_no": py_line,
            "suggestion": "核对报错行及其上一行的冒号 `:`、括号配对和英文半角符号。",
            "category": "py_syntax",
        }
    m_name = re.search(r"NameError:\s+name\s+'([^']+)'\s+is not defined", raw)
    if m_name or "nameerror" in low:
        sym = f" `{m_name.group(1)}` " if m_name else ""
        return {
            "headline": f"{loc}的变量或函数名{sym}未定义（NameError）",
            "detail": f"程序使用{sym}之前还没有给它赋值或定义，或者是大小写拼错了。",
            "line_no": py_line,
            "suggestion": "先给变量赋初值再使用，核对拼写大小写或是否漏了 `import`。",
            "category": "py_name_error",
        }
    if "indexerror" in low:
        return {
            "headline": f"{loc}发生列表下标越界（IndexError）",
            "detail": "访问的位置超过了列表/字符串的长度（Python 下标从 `0` 到 `len - 1`，空列表不能直接取 `[0]`）。",
            "line_no": py_line,
            "suggestion": "检查 `range(...)` 的上界与列表长度，访问前确认列表非空。",
            "category": "py_index_error",
        }
    if "zerodivisionerror" in low:
        return {
            "headline": f"{loc}发生除以 0 错误（ZeroDivisionError）",
            "detail": "除法 `/`、`//` 或取余 `%` 的除数变成了 0。",
            "line_no": py_line,
            "suggestion": "在做除法或取余前先用 `if b != 0:` 检查除数。",
            "category": "py_zero_div",
        }
    if "recursionerror" in low:
        return {
            "headline": f"{loc}发生递归深度超限（RecursionError）",
            "detail": "递归函数无限调用或深度超过 Python 默认上限（约 1000 层）。",
            "line_no": py_line,
            "suggestion": "检查递归退出条件能否到达；深递归题目需在开头加 `sys.setrecursionlimit(200000)` 或改写循环。",
            "category": "py_recursion",
        }
    if "typeerror" in low:
        return {
            "headline": f"{loc}发生数据类型不匹配（TypeError）",
            "detail": "把不兼容的类型混在一起运算（例如直接把字符串和整数相加，或把整数当函数/列表调用）。",
            "line_no": py_line,
            "suggestion": "读入的数字记得先用 `int()` / `float()` 转换，拼接字符串时用 `str()` 或 f-string。",
            "category": "py_type_error",
        }
    if "valueerror" in low:
        return {
            "headline": f"{loc}发生数值转换或解包错误（ValueError）",
            "detail": "常见原因是 `int()` 转换了空字符串/非数字，或 `a, b = map(...)` 与实际输入个数不一致。",
            "line_no": py_line,
            "suggestion": "改用 `sys.stdin.read().split()` 统一按空白切分读入，避免空行或行末空格干扰。",
            "category": "py_value_error",
        }
    return None


def _translate_sanitizer_error(raw: str, low: str, line_no: int | None) -> dict[str, Any] | None:
    """Translate ASan / UBSan diagnostic output into crisp Chinese debugging tips."""
    if "addresssanitizer" not in low and "runtime error:" not in low and "undefinedbehaviorsanitizer" not in low:
        return None
    asan_line_m = re.search(r"main\.cpp:(\d+)", raw)
    eff_line = int(asan_line_m.group(1)) if asan_line_m else line_no
    loc = f"第 {eff_line} 行" if eff_line else "代码运行中"

    if "buffer-overflow" in low or "out of bounds" in low or "insufficient space" in low:
        kind_cn = (
            "堆内存"
            if ("heap-buffer-overflow" in low or "insufficient space" in low)
            else ("栈数组" if "stack-buffer-overflow" in low else "全局数组")
        )
        return {
            "headline": f"ASan 调试捕获：{loc}发生{kind_cn}越界读写！",
            "detail": "AddressSanitizer/UBSan 精准抓到程序访问了数组合法下标之外的内存（常见如访问 `a[n]`、负数下标或数组开小了）。",
            "line_no": eff_line,
            "suggestion": f"立刻检查{loc}附近的数组大小与循环下标边界（按最大数据范围多开 `+10`）。",
            "category": "asan_oob",
        }
    if "signed integer overflow" in low:
        return {
            "headline": f"UBSan 调试捕获：{loc}发生 32 位整数溢出！",
            "detail": "算术运算结果超出了 `int` 的最大范围（约 $2.1 \\times 10^9$），触发未定义行为。",
            "line_no": eff_line,
            "suggestion": "把参与乘法/累加的变量和常量改成 `long long`（如 `1LL * a * b`）。",
            "category": "ubsan_overflow",
        }
    if "division by zero" in low:
        return {
            "headline": f"UBSan 调试捕获：{loc}发生除以 0 或对 0 取模！",
            "detail": "程序在运行期间执行了除数为 0 的运算。",
            "line_no": eff_line,
            "suggestion": f"在{loc}执行 `/` 或 `%` 之前加判零保护。",
            "category": "ubsan_div_zero",
        }
    if "shift exponent" in low:
        return {
            "headline": f"UBSan 调试捕获：{loc}发生非法位移动作！",
            "detail": "移位位数为负数或超过了变量位宽（如对 32 位 `int` 左移 `>= 32` 位，应写成 `1LL << k`）。",
            "line_no": eff_line,
            "suggestion": "使用 `1LL << k` 并确保移位量在合法范围 `[0, 62]` 内。",
            "category": "ubsan_shift",
        }
    if "addresssanitizer" in low:
        return {
            "headline": f"ASan 调试捕获：{loc}存在非法内存访问或内存错误",
            "detail": raw[:220],
            "line_no": eff_line,
            "suggestion": "检查数组边界、空容器 `top()/back()` 访问以及指针是否为空或已释放。",
            "category": "asan_generic",
        }
    return None


def translate_cpp_error(
    *,
    verdict: str,
    compile_output: str = "",
    stderr: str = "",
    code: str = "",
    language: str = "cpp17",
) -> dict[str, Any] | None:
    """Translate raw g++ / ASan / UBSan / Python3 verdicts into kid-friendly plain Chinese explanations."""
    v = (verdict or "").strip().upper()
    if v in ("AC", "OK", "PASS", "ACCEPTED", "PENDING", "JUDGING", ""):
        # Even on OK/AC, surface ASan/UBSan runtime warnings if stderr reported one
        if "runtime error:" not in (stderr or "").lower() and "addresssanitizer" not in (stderr or "").lower():
            return None

    raw = f"{compile_output or ''}\n{stderr or ''}".strip()
    # Normalize Linux UTF-8 GCC curly quotes (‘’ “”) to ASCII quotes so all patterns match reliably
    raw = (
        raw.replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )
    low = raw.lower()
    line_no = _extract_line_no(raw)

    # 0a. ASan / UBSan diagnostics (highest precision when debug_asan=True!)
    san_err = _translate_sanitizer_error(raw, low, line_no)
    if san_err is not None:
        return san_err

    # 0b. Python3 tracebacks & errors
    if (language or "").lower().startswith("py") or "traceback (most recent call last):" in low:
        py_err = _translate_python_error(raw, low, v, line_no)
        if py_err is not None:
            return py_err

    # 1. Chinese full-width punctuation (most common Phase 0 rookie mistake!)
    if re.search(r"stray\s+'\\(?:357|343|274|243|342|302)", raw) or (
        v in ("CE", "COMPILE_ERROR") and _find_chinese_punct_in_code(code) is not None
    ):
        found = _find_chinese_punct_in_code(code)
        eff_line = line_no or (found[0] if found else None)
        bad_ch = found[1] if found else "；"
        right_ch = CHINESE_PUNCT_MAP.get(bad_ch, ";")
        loc = f"第 {eff_line} 行" if eff_line else "代码里"
        return {
            "headline": f"{loc}混进了中文标点符号（例如 `{bad_ch}`）",
            "detail": f"C++ 只能识别英文半角符号，检测到中文标点（如 `{bad_ch}`），编译器无法看懂。",
            "line_no": eff_line,
            "suggestion": f"按一下键盘上的 Shift 切回英文输入法，把 `{bad_ch}` 改成英文 `{right_ch}` 再试一次。",
            "category": "chinese_punctuation",
        }

    # 2. Missing semicolon
    if "expected ';'" in low or "expected ',' or ';'" in low:
        loc = f"第 {line_no} 行前面" if line_no else "某条语句末尾"
        return {
            "headline": f"{loc}可能漏写了一个英文分号 `;`",
            "detail": "C++ 每条语句结束后都必须加上英文分号 `;`，报错指向的往往是漏分号的下一行。",
            "line_no": line_no,
            "suggestion": f"检查第 {max(1, (line_no or 2) - 1)}～{line_no or 2} 行的末尾，补上英文分号 `;`。",
            "category": "missing_semicolon",
        }

    # 3. Stream arrow direction reversed (cout >> or cin <<)
    if (
        "no match for 'operator<<'" in low
        or "no match for 'operator>>'" in low
        or ("cout" in low and "operator>>" in low)
        or ("cin" in low and "operator<<" in low)
    ):
        loc = f"第 {line_no} 行" if line_no else "输入输出语句"
        return {
            "headline": f"{loc}的 `cout <<` 或 `cin >>` 箭头方向写反了",
            "detail": "记住小口诀：输入 `cin >>` 箭头指向右边（数据流进变量），输出 `cout <<` 箭头指向左边（数据流向屏幕）。",
            "line_no": line_no,
            "suggestion": "把 `cin` 后面的箭头改成 `>>`，把 `cout` 后面的箭头改成 `<<`。",
            "category": "stream_direction",
        }

    # 4. Undeclared variable or function
    m_undec = _UNDECLARED_RE.search(raw)
    if m_undec or "was not declared" in low:
        sym = m_undec.group(1) if m_undec else ""
        sym_txt = f" `{sym}` " if sym else ""
        loc = f"第 {line_no} 行" if line_no else "代码里"
        extra_tip = ""
        if sym in ("cin", "cout", "endl", "string", "vector", "sort", "max", "min"):
            extra_tip = "（提示：检查开头是否漏写了 `using namespace std;` 或对应头文件）"
        return {
            "headline": f"{loc}的名字{sym_txt}拼错了，或者忘了先定义",
            "detail": f"编译器不认识{sym_txt}这个名字：可能是字母大小写拼错、忘了先写 `int {sym or 'x'};` 定义，或少了头文件。{extra_tip}",
            "line_no": line_no,
            "suggestion": "核对拼写与大小写，确认使用前已经先定义好变量并引入所需头文件。",
            "category": "undeclared_identifier",
        }

    # 5. Unmatched braces / parentheses
    if (
        "expected '}'" in low
        or "expected ')'" in low
        or "expected declaration before '}'" in low
        or "at end of input" in low
    ):
        loc = f"第 {line_no} 行附近" if line_no else "代码末尾"
        return {
            "headline": f"{loc}的大括号 `{{ }}` 或小括号 `( )` 没有配对闭合",
            "detail": "每一个左括号 `{` 或 `(` 都必须有一个对应的右括号 `}` 或 `)`，多写或少写一个都会编译失败。",
            "line_no": line_no,
            "suggestion": "把光标点在每个 `{` 或 `(` 上看配对高亮，补齐或删掉多余的括号。",
            "category": "brace_mismatch",
        }

    # 6. Missing header
    if "no such file or directory" in low:
        loc = f"第 {line_no} 行" if line_no else "头文件"
        return {
            "headline": f"{loc}的 `#include` 头文件名拼错了",
            "detail": "系统找不到你引入的头文件，通常是拼写漏字母（例如把 `<iostream>` 写成了 `<iostrem>`）。",
            "line_no": line_no,
            "suggestion": "把头文件改成标准的 `#include <iostream>` 或 `#include <bits/stdc++.h>`。",
            "category": "missing_header",
        }

    # 7. Runtime errors: SIGSEGV / SIGFPE / RE
    if "sigsegv" in low or "segmentation fault" in low or "out_of_range" in low:
        return {
            "headline": "数组越界访问或非法内存访问（运行崩溃）",
            "detail": "程序读写了数组范围之外的位置（例如数组只开了 100 个，却访问了 `a[100]` 或负数下标）。",
            "line_no": line_no,
            "suggestion": "检查数组大小是否开够（按最大数据范围多开 `+10`），并核对循环下标边界。",
            "category": "segfault_oob",
        }
    if "sigfpe" in low or "floating point exception" in low or "division by zero" in low:
        return {
            "headline": "程序运行中发生了除以 0 或对 0 取模",
            "detail": "除法 `/` 或取模 `%` 的除数变成了 0，导致程序崩溃。",
            "line_no": line_no,
            "suggestion": "在做 `a / b` 或 `a % b` 前，先判断除数 `b` 是否可能为 0。",
            "category": "div_by_zero",
        }

    # 8. Verdict-based friendly messages
    if v in ("TLE", "TIME_LIMIT_EXCEEDED"):
        return {
            "headline": "运行超时（TLE）：程序跑得太慢或进入了死循环",
            "detail": "在规定时间内程序没有运行结束，常见原因是 `while`/`for` 条件永远成立，或算法层数过多。",
            "line_no": line_no,
            "suggestion": "先检查循环变量是否正常递增/退出；若无死循环，再思考能否减少一层循环。",
            "category": "tle",
        }
    if v in ("MLE", "MEMORY_LIMIT_EXCEEDED"):
        return {
            "headline": "内存超限（MLE）：数组或容器开得太大了",
            "detail": "程序占用的内存超过了题目限制，常见原因是二维数组维度过大或无限递归爆栈。",
            "line_no": line_no,
            "suggestion": "估算数组总字节数（`10^7` 个 `int` 约 40MB），检查递归是否有正确终止条件。",
            "category": "mle",
        }
    if v in ("WA", "WRONG_ANSWER"):
        return {
            "headline": "答案错误（WA）：输出结果与标准答案不一致",
            "detail": "代码能正常编译运行，但在某些测试数据上算出的结果不对（或多了/少了空格与换行）。",
            "line_no": None,
            "suggestion": "先用题目样例自测，再重点检查边界数据（如 0、1、最大值）以及是否需要用 `long long` 防溢出。",
            "category": "wa",
        }
    if v in ("RE", "RUNTIME_ERROR", "NZEC"):
        return {
            "headline": "运行时错误（RE）：程序在运行中途异常退出",
            "detail": "常见原因：数组下标越界、除以 0、空容器取元素（如空 `stack`/`queue` 调 `top()`），或递归过深。",
            "line_no": line_no,
            "suggestion": "检查数组开的大小、所有除数以及容器访问前是否判断 `!empty()`。",
            "category": "re",
        }
    if v in ("CE", "COMPILE_ERROR"):
        loc = f"第 {line_no} 行附近" if line_no else "代码里"
        first_err = next((ln.strip() for ln in raw.splitlines() if "error:" in ln.lower()), raw[:160])
        return {
            "headline": f"编译失败（CE）：{loc}存在语法错误",
            "detail": f"编译器提示：{first_err[:180]}",
            "line_no": line_no,
            "suggestion": "先核对报错行及其上一行的分号、括号、变量拼写和类型匹配。",
            "category": "ce_generic",
        }
    return {
        "headline": f"评测未通过（{v}）",
        "detail": raw[:180] or "程序未通过全部测试点。",
        "line_no": line_no,
        "suggestion": "点击「运行自测」核对样例输出，检查边界条件后重新提交。",
        "category": "other",
    }


async def generate_targeted_example_hint(
    db: AsyncSession,
    *,
    user: User,
    problem: Problem,
    code: str,
    verdict: str,
    compile_output: str,
    friendly_error: dict[str, Any] | None,
    std_code: str,
) -> str:
    """Generate a concise, targeted Chinese error hint comparing student code against hidden std_code."""
    v = (verdict or "").upper()
    if v in ("AC", "PASS"):
        return "太棒了！代码一次通过全部测试点，现在可以展开下方的多解法精讲，对比一下时间空间复杂度和代码简洁度。"

    # Deterministic smart fallback first (fast & always accurate)
    fallback_parts: list[str] = []
    if friendly_error and friendly_error.get("headline"):
        fallback_parts.append(str(friendly_error["headline"]) + "。")
    if v in ("WA", "WRONG_ANSWER"):
        if "long long" in std_code and "long long" not in code:
            fallback_parts.append("注意观察数据范围：标程使用了 `long long` 防止 32 位整数溢出，而你的代码目前只用了 `int`。")
        elif "sort(" in std_code and "sort(" not in code:
            fallback_parts.append("这道题需要先对数据排序再处理，检查你的代码是否漏了排序步骤。")
        elif "cin" not in code and "scanf" not in code:
            fallback_parts.append("你的代码好像还没有读入测试数据（`cin` 或 `scanf`），记得从标准输入读取题目数据。")
        else:
            fallback_parts.append("对照题目样例逐步打印中间变量，重点核对边界值（如最小值、最大值、相等情况）和输出格式。")
    elif v in ("TLE", "TIME_LIMIT_EXCEEDED"):
        fallback_parts.append("检查循环终止条件是否会陷入死循环，或观察是否能把双重循环降到单层扫描/二分。")
    elif friendly_error and friendly_error.get("suggestion"):
        fallback_parts.append(str(friendly_error["suggestion"]))

    fallback_hint = " ".join(fallback_parts).strip() or "检查输入输出格式与边界条件，再对照下方已解锁的精讲思路排查差异。"

    provider = await resolve_provider(db, user.tenant_id, purpose="tutor")
    if _provider_is_callable(provider) and provider is not None:
        try:
            prompt = (
                f"题目：{problem.title}\n"
                f"判题结果：{v}\n"
                f"编译/报错信息：{(compile_output or '')[:400]}\n"
                f"学生代码：\n```cpp\n{code[:1500]}\n```\n"
                f"隐藏标程（仅供你定位错因，严禁把完整标程发给学生）：\n```cpp\n{std_code[:1500]}\n```\n"
                f"请用温柔、简短的大白话（2~3句话，不超过120字）指出学生代码里最核心的 1 个错误点并告诉怎么改，不要直接粘贴完整代码。"
            )
            ai_text, p_tok, c_tok = await call_openai_compatible(
                base_url=provider.base_url,
                api_key=provider.api_key,
                model_name=provider.model_name,
                messages=[
                    {"role": "system", "content": "你是一位耐心亲切的青少年 C++ 竞赛老师，擅长用简短人话帮孩子定位代码里的 1 个关键 bug。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
                max_tokens=1200,
                timeout=30.0,
            )
            db.add(
                AIUsageLog(
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    provider_id=provider.id,
                    purpose="tutor",
                    model_name=provider.model_name,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    total_tokens=p_tok + c_tok,
                )
            )
            if ai_text and "#include" not in ai_text:
                return ai_text.strip()
        except Exception:
            pass

    return fallback_hint
