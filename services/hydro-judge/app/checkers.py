from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class CheckResult:
    ok: bool
    message: str = ""


def _normalize_lines(text: str) -> list[str]:
    """Hydro default normalization: strip trailing whitespace on each line and trailing blank lines."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def check_default(actual: str, expected: str) -> CheckResult:
    """Standard OI/Hydro default checker (ignores trailing spaces per line & trailing empty lines)."""
    act_lines = _normalize_lines(actual)
    exp_lines = _normalize_lines(expected)
    if act_lines == exp_lines:
        return CheckResult(True, "ok")

    max_len = max(len(act_lines), len(exp_lines))
    for i in range(max_len):
        if i >= len(act_lines):
            return CheckResult(False, f"Output too short at line {i + 1}: expected '{exp_lines[i][:60]}'")
        if i >= len(exp_lines):
            return CheckResult(False, f"Extra output at line {i + 1}: got '{act_lines[i][:60]}'")
        if act_lines[i] != exp_lines[i]:
            return CheckResult(
                False,
                f"Mismatch on line {i + 1}: expected '{exp_lines[i][:50]}', got '{act_lines[i][:50]}'",
            )
    return CheckResult(False, "Output mismatch")


def check_strict(actual: str, expected: str) -> CheckResult:
    act = actual.replace("\r\n", "\n")
    exp = expected.replace("\r\n", "\n")
    if act == exp:
        return CheckResult(True, "ok")
    return CheckResult(False, "Strict output mismatch")


def check_tokens(actual: str, expected: str) -> CheckResult:
    """Equivalent to testlib wcmp / ncmp (token-by-token comparison)."""
    act_tokens = actual.split()
    exp_tokens = expected.split()
    if act_tokens == exp_tokens:
        return CheckResult(True, f"ok ({len(exp_tokens)} tokens)")
    for idx, (a, e) in enumerate(zip(act_tokens, exp_tokens), start=1):
        if a != e:
            return CheckResult(False, f"Token #{idx} mismatch: expected '{e[:40]}', got '{a[:40]}'")
    return CheckResult(
        False,
        f"Token count mismatch: expected {len(exp_tokens)}, got {len(act_tokens)}",
    )


def check_float(actual: str, expected: str, eps: float) -> CheckResult:
    """Equivalent to testlib rcmp4/rcmp6/rcmp9 (absolute or relative error <= eps)."""
    act_tokens = actual.split()
    exp_tokens = expected.split()
    if len(act_tokens) != len(exp_tokens):
        return CheckResult(
            False,
            f"Token count mismatch: expected {len(exp_tokens)}, got {len(act_tokens)}",
        )
    for idx, (a, e) in enumerate(zip(act_tokens, exp_tokens), start=1):
        try:
            fa = float(a)
            fe = float(e)
        except ValueError:
            return CheckResult(False, f"Token #{idx} is not a valid float: '{a[:40]}'")
        if math.isnan(fa) or math.isinf(fa):
            return CheckResult(False, f"Token #{idx} is NaN/Inf")
        abs_err = abs(fa - fe)
        rel_err = abs_err / max(1.0, abs(fe))
        if min(abs_err, rel_err) > eps:
            return CheckResult(
                False,
                f"Float #{idx} out of tolerance ({eps:g}): expected {fe}, got {fa}",
            )
    return CheckResult(True, "ok")


def check_yesno(actual: str, expected: str) -> CheckResult:
    act = [t.upper() for t in actual.split()]
    exp = [t.upper() for t in expected.split()]
    if act == exp:
        return CheckResult(True, "ok")
    return CheckResult(False, f"Expected {' '.join(exp)[:40]}, got {' '.join(act)[:40]}")


def run_builtin_checker(checker_type: str, actual: str, expected: str) -> CheckResult:
    ct = (checker_type or "default").strip().lower()
    if ct in ("default", "lcmp"):
        return check_default(actual, expected)
    if ct in ("strict", "fcmp"):
        return check_strict(actual, expected)
    if ct in ("wcmp", "ncmp", "tokens"):
        return check_tokens(actual, expected)
    if ct == "rcmp4":
        return check_float(actual, expected, 1e-4)
    if ct == "rcmp6":
        return check_float(actual, expected, 1e-6)
    if ct == "rcmp9":
        return check_float(actual, expected, 1e-9)
    if ct == "yesno":
        return check_yesno(actual, expected)
    return check_default(actual, expected)
