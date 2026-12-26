from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .models import InlineTestcase


_NATURAL_RE = re.compile(r"(\d+)")


def natural_sort_key(text: str) -> list[Any]:
    return [int(part) if part.isdigit() else part.lower() for part in _NATURAL_RE.split(text)]


def parse_time_ms(value: Any, default: int = 1000) -> int:
    """Parse Hydro time spec: 1000, '1000ms', '1.5s', '2s'."""
    if value is None:
        return default
    if isinstance(value, (int, float)):
        # Hydro integers are typically milliseconds unless <= 20? Standard Hydro uses ms for ints or '1000ms'/'1s'
        return max(100, int(round(value)))
    s = str(value).strip().lower()
    if not s:
        return default
    m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*(ms|s)?", s)
    if not m:
        return default
    num = float(m.group(1))
    unit = m.group(2) or "ms"
    if unit == "s":
        return max(100, int(round(num * 1000)))
    return max(100, int(round(num)))


def parse_memory_mb(value: Any, default: int = 256) -> int:
    """Parse Hydro memory spec: 256, '256m', '256MB', '262144k', '1g'."""
    if value is None:
        return default
    if isinstance(value, (int, float)):
        val = float(value)
        if val > 4096:  # Likely KB
            return max(16, int(round(val / 1024)))
        return max(16, int(round(val)))
    s = str(value).strip().lower()
    if not s:
        return default
    m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)\s*(b|k|kb|kib|m|mb|mib|g|gb|gib)?", s)
    if not m:
        return default
    num = float(m.group(1))
    unit = m.group(2) or "m"
    if unit in ("g", "gb", "gib"):
        return max(16, int(round(num * 1024)))
    if unit in ("m", "mb", "mib"):
        return max(16, int(round(num)))
    if unit in ("k", "kb", "kib"):
        return max(16, int(round(num / 1024)))
    return max(16, int(round(num / (1024 * 1024))))


@dataclass
class ResolvedCase:
    case_id: str
    subtask_id: int
    input_text: str
    expected_output: str
    input_name: str = ""
    score: int = 0


@dataclass
class ResolvedSubtask:
    subtask_id: int
    score: int
    scoring_type: str  # "sum" | "min" | "max"
    time_limit_ms: int
    memory_limit_mb: int
    dependencies: list[int] = field(default_factory=list)
    cases: list[ResolvedCase] = field(default_factory=list)


@dataclass
class ResolvedProblemSpec:
    problem_type: str = "default"
    time_limit_ms: int = 1000
    memory_limit_mb: int = 256
    checker_type: str = "default"
    checker_code: str | None = None
    checker_name: str | None = None
    subtasks: list[ResolvedSubtask] = field(default_factory=list)


def resolve_safe_testdata_dir(testdata_root: str, raw_dir: str | None) -> Path | None:
    """Safely resolve a testdata directory strictly inside testdata_root."""
    if not raw_dir:
        return None
    root = Path(testdata_root).resolve()
    cleaned = raw_dir.strip()
    if not cleaned:
        return None

    candidate = Path(cleaned)
    if candidate.is_absolute():
        resolved = candidate.resolve()
    else:
        resolved = (root / cleaned.lstrip("/\\")).resolve()

    # Prevent path traversal outside testdata_root
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"testdata_dir '{raw_dir}' escapes TESTDATA_ROOT '{root}'") from exc

    if resolved.exists() and resolved.is_dir():
        return resolved
    return None


def resolve_writable_testdata_dir(testdata_root: str, raw_dir: str) -> Path:
    """Safely resolve a writable subdirectory strictly inside testdata_root (never root itself)."""
    cleaned = (raw_dir or "").strip()
    if not cleaned:
        raise ValueError("target_dir must not be empty")
    if "\x00" in cleaned:
        raise ValueError("target_dir contains invalid null byte")

    root = Path(testdata_root).resolve()
    candidate = Path(cleaned)
    if candidate.is_absolute():
        resolved = candidate.resolve()
    else:
        resolved = (root / cleaned.lstrip("/\\")).resolve()

    try:
        rel = resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"target_dir '{raw_dir}' escapes TESTDATA_ROOT '{root}'") from exc

    if not rel.parts or str(rel) in (".", ""):
        raise ValueError("target_dir must point to a subdirectory inside TESTDATA_ROOT, not root itself")

    return resolved


def _distribute_scores(total: int, count: int) -> list[int]:
    if count <= 0:
        return []
    base = total // count
    rem = total % count
    return [base + (1 if i < rem else 0) for i in range(count)]


def _read_text_file(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _autodiscover_pairs(td_dir: Path) -> list[tuple[Path, Path]]:
    """Auto-discover matching *.in and *.out/*.ans pairs in Hydro style."""
    in_files = sorted(
        [p for p in td_dir.iterdir() if p.is_file() and p.suffix.lower() == ".in"],
        key=lambda p: natural_sort_key(p.name),
    )
    pairs: list[tuple[Path, Path]] = []
    for inf in in_files:
        stem = inf.stem
        out_candidates = [
            td_dir / f"{stem}.out",
            td_dir / f"{stem}.ans",
            td_dir / f"{stem}.OUT",
            td_dir / f"{stem}.ANS",
        ]
        matched = next((c for c in out_candidates if c.is_file()), None)
        if matched is not None:
            pairs.append((inf, matched))
    return pairs


def load_problem_spec(
    *,
    testdata_root: str,
    testdata_dir: str | None,
    config_yaml_override: str | None,
    inline_testcases: list[InlineTestcase] | None,
    time_limit_override: int | None,
    memory_limit_override: int | None,
    checker_type_override: str | None,
    checker_code_override: str | None,
    default_time_ms: int = 1000,
    default_memory_mb: int = 256,
) -> ResolvedProblemSpec:
    td_path = resolve_safe_testdata_dir(testdata_root, testdata_dir)
    root_path = Path(testdata_root).resolve()

    cfg: dict[str, Any] = {}
    if td_path is not None:
        cfg_file = td_path / "config.yaml"
        if cfg_file.is_file():
            loaded = yaml.safe_load(_read_text_file(cfg_file))
            if isinstance(loaded, dict):
                cfg = loaded

    if config_yaml_override:
        loaded_override = yaml.safe_load(config_yaml_override)
        if isinstance(loaded_override, dict):
            cfg = {**cfg, **loaded_override}

    problem_type = str(cfg.get("type", "default")).strip().lower() or "default"
    base_time_ms = time_limit_override or parse_time_ms(cfg.get("time"), default_time_ms)
    base_memory_mb = memory_limit_override or parse_memory_mb(cfg.get("memory"), default_memory_mb)

    checker_type = (checker_type_override or str(cfg.get("checker_type", "default"))).strip().lower()
    checker_name = cfg.get("checker")
    checker_code = checker_code_override

    if checker_type == "testlib" and not checker_code and checker_name and td_path is not None:
        chk_file = (td_path / str(checker_name)).resolve()
        try:
            chk_file.relative_to(td_path)
            if chk_file.is_file():
                checker_code = _read_text_file(chk_file)
        except ValueError:
            pass
    elif checker_name and str(checker_name).lower() in ("wcmp", "ncmp", "fcmp", "rcmp4", "rcmp6", "rcmp9", "yesno"):
        checker_type = str(checker_name).lower()

    subtasks: list[ResolvedSubtask] = []

    # 1) Try Hydro testdata_dir with config.yaml subtasks
    raw_subtasks = cfg.get("subtasks")
    if td_path is not None and isinstance(raw_subtasks, list) and len(raw_subtasks) > 0:
        case_counter = 0
        for idx, raw_st in enumerate(raw_subtasks, start=1):
            if not isinstance(raw_st, dict):
                continue
            st_id = int(raw_st.get("id", idx))
            st_score = int(raw_st.get("score", 100 // max(1, len(raw_subtasks))))
            raw_deps = raw_st.get("if") or raw_st.get("dependencies") or []
            deps = [int(d) for d in raw_deps] if isinstance(raw_deps, list) else []
            default_st_type = "min" if (deps or len(raw_subtasks) > 1) else "sum"
            st_type = str(raw_st.get("type", default_st_type)).strip().lower()
            if st_type not in ("min", "sum", "max"):
                st_type = default_st_type
            st_time = parse_time_ms(raw_st.get("time"), base_time_ms)
            st_mem = parse_memory_mb(raw_st.get("memory"), base_memory_mb)

            raw_cases = raw_st.get("cases") or []
            st_cases: list[ResolvedCase] = []
            for raw_c in raw_cases:
                if not isinstance(raw_c, dict):
                    continue
                in_name = str(raw_c.get("input", "")).strip()
                out_name = str(raw_c.get("output", "")).strip()
                if not in_name or not out_name or ".." in Path(in_name).parts or ".." in Path(out_name).parts:
                    continue
                in_path = (td_path / in_name).resolve()
                out_path = (td_path / out_name).resolve()
                try:
                    # Allow hardlinks or symlinks targeting shared content-addressed _blobs inside TESTDATA_ROOT
                    in_path.relative_to(root_path)
                    out_path.relative_to(root_path)
                except ValueError:
                    continue
                if not in_path.is_file() or not out_path.is_file():
                    continue
                case_counter += 1
                st_cases.append(
                    ResolvedCase(
                        case_id=str(raw_c.get("id") or case_counter),
                        subtask_id=st_id,
                        input_text=_read_text_file(in_path),
                        expected_output=_read_text_file(out_path),
                        input_name=os.path.basename(in_name),
                    )
                )

            if st_cases:
                if st_type == "sum":
                    per_scores = _distribute_scores(st_score, len(st_cases))
                    for c, sc in zip(st_cases, per_scores):
                        c.score = sc
                else:
                    for c in st_cases:
                        c.score = st_score
                subtasks.append(
                    ResolvedSubtask(
                        subtask_id=st_id,
                        score=st_score,
                        scoring_type=st_type,
                        time_limit_ms=st_time,
                        memory_limit_mb=st_mem,
                        dependencies=deps,
                        cases=st_cases,
                    )
                )

    # 2) Auto-discover *.in + *.out/*.ans in testdata_dir if no subtasks matched
    if not subtasks and td_path is not None:
        pairs = _autodiscover_pairs(td_path)
        if pairs:
            per_scores = _distribute_scores(100, len(pairs))
            cases = [
                ResolvedCase(
                    case_id=str(i),
                    subtask_id=1,
                    input_text=_read_text_file(inf),
                    expected_output=_read_text_file(outf),
                    input_name=inf.name,
                    score=sc,
                )
                for i, ((inf, outf), sc) in enumerate(zip(pairs, per_scores), start=1)
            ]
            subtasks.append(
                ResolvedSubtask(
                    subtask_id=1,
                    score=sum(per_scores),
                    scoring_type="sum",
                    time_limit_ms=base_time_ms,
                    memory_limit_mb=base_memory_mb,
                    cases=cases,
                )
            )

    # 3) Fall back to inline testcases
    if not subtasks and inline_testcases:
        grouped: dict[int, list[InlineTestcase]] = {}
        for tc in inline_testcases:
            grouped.setdefault(tc.subtask_id, []).append(tc)

        case_counter = 0
        any_explicit_score = any(tc.score is not None for tc in inline_testcases)
        default_per_case = _distribute_scores(100, len(inline_testcases)) if not any_explicit_score else []

        for st_id in sorted(grouped.keys()):
            group = grouped[st_id]
            st_cases: list[ResolvedCase] = []
            for tc in group:
                case_counter += 1
                sc = tc.score if tc.score is not None else (
                    default_per_case[case_counter - 1] if default_per_case else 0
                )
                st_cases.append(
                    ResolvedCase(
                        case_id=tc.id or str(case_counter),
                        subtask_id=st_id,
                        input_text=tc.input,
                        expected_output=tc.expected_output,
                        input_name=f"{tc.id or case_counter}.in",
                        score=sc,
                    )
                )
            subtasks.append(
                ResolvedSubtask(
                    subtask_id=st_id,
                    score=sum(c.score for c in st_cases),
                    scoring_type="sum",
                    time_limit_ms=base_time_ms,
                    memory_limit_mb=base_memory_mb,
                    cases=st_cases,
                )
            )

    return ResolvedProblemSpec(
        problem_type=problem_type,
        time_limit_ms=base_time_ms,
        memory_limit_mb=base_memory_mb,
        checker_type=checker_type,
        checker_code=checker_code,
        checker_name=str(checker_name) if checker_name else None,
        subtasks=subtasks,
    )
