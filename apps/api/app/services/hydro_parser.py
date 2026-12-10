from __future__ import annotations

import io
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.core.config import get_settings

OBJECTIVE_MARKER_RE = re.compile(
    r"\{\{\s*(select|multiselect|input)\(\s*([A-Za-z0-9_-]+)\s*\)\s*\}\}"
)
SAMPLE_INPUT_RE = re.compile(r"```input(\d*)\s*\n(.*?)```", re.DOTALL)
SAMPLE_OUTPUT_RE = re.compile(r"```output(\d*)\s*\n(.*?)```", re.DOTALL)
SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")
MAX_ZIP_FILES = 500
MAX_ZIP_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # 50 MiB zip-bomb guard


@dataclass
class ParsedHydroProblem:
    pid: str
    slug: str
    title: str
    kind: str  # oi_objective | oi_code | llm_objective
    competition: str  # oi | llm
    tags: list[str]
    content_md: str
    time_limit_ms: int
    memory_limit_mb: int
    config_yaml: str
    eval_spec: dict[str, Any]
    samples: list[dict[str, str]]
    testdata_files: dict[str, bytes] = field(default_factory=dict)
    additional_files: dict[str, bytes] = field(default_factory=dict)
    testcase_count: int = 0
    difficulty: int = 2
    warnings: list[str] = field(default_factory=list)


def parse_time_ms(val: Any, default: int = 1000) -> int:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return max(100, int(val))
    s = str(val).strip().lower()
    m = re.match(r"^(\d+(?:\.\d+)?)\s*(ms|s)?$", s)
    if not m:
        return default
    num = float(m.group(1))
    unit = m.group(2) or "ms"
    return max(100, int(num * 1000 if unit == "s" else num))


def parse_memory_mb(val: Any, default: int = 256) -> int:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return max(16, int(val))
    s = str(val).strip().lower()
    m = re.match(r"^(\d+(?:\.\d+)?)\s*(mb|m|kb|k|gb|g)?$", s)
    if not m:
        return default
    num = float(m.group(1))
    unit = m.group(2) or "m"
    if unit in ("g", "gb"):
        return max(16, int(num * 1024))
    if unit in ("k", "kb"):
        return max(16, int(num / 1024))
    return max(16, int(num))


def extract_objective_markers(content_md: str) -> list[dict[str, str]]:
    seen: set[str] = set()
    markers: list[dict[str, str]] = []
    for match in OBJECTIVE_MARKER_RE.finditer(content_md):
        q_type, q_id = match.group(1), str(match.group(2))
        if q_id not in seen:
            seen.add(q_id)
            markers.append({"id": q_id, "type": q_type})
    return markers


def extract_samples_from_md(content_md: str) -> list[dict[str, str]]:
    inputs = {m.group(1) or str(idx + 1): m.group(2) for idx, m in enumerate(SAMPLE_INPUT_RE.finditer(content_md))}
    outputs = {m.group(1) or str(idx + 1): m.group(2) for idx, m in enumerate(SAMPLE_OUTPUT_RE.finditer(content_md))}
    samples: list[dict[str, str]] = []
    for k in sorted(inputs.keys(), key=lambda x: (len(x), x)):
        if k in outputs:
            samples.append({"input": inputs[k], "output": outputs[k]})
    return samples


def _normalize_objective_answers(config: dict[str, Any], content_md: str) -> dict[str, Any]:
    """Normalize Hydro `type: objective` answers into a clean internal eval_spec."""
    markers = extract_objective_markers(content_md)
    marker_type_map = {m["id"]: m["type"] for m in markers}
    raw_answers = config.get("answers") or {}
    explanations = config.get("explanations") or {}

    questions: list[dict[str, Any]] = []
    ordered_ids = [m["id"] for m in markers]
    for raw_k in raw_answers.keys():
        sk = str(raw_k)
        if sk not in ordered_ids:
            ordered_ids.append(sk)

    for qid in ordered_ids:
        raw_val = raw_answers.get(qid)
        if raw_val is None and qid.isdigit():
            raw_val = raw_answers.get(int(qid))
        q_type = marker_type_map.get(qid, "select")
        expected: Any = ""
        score = 10
        explanation = str(explanations.get(qid, explanations.get(int(qid), "")) if qid.isdigit() else explanations.get(qid, ""))
        choices = ["A", "B", "C", "D"] if q_type in ("select", "multiselect") else []

        if isinstance(raw_val, list):
            # Hydro standard: [answer, score] or [[A, C], score]
            if len(raw_val) >= 2 and isinstance(raw_val[1], (int, float)):
                expected = raw_val[0]
                score = int(raw_val[1])
            elif len(raw_val) >= 1:
                expected = raw_val[0]
        elif isinstance(raw_val, dict):
            expected = raw_val.get("answer", raw_val.get("expected", ""))
            score = int(raw_val.get("score", 10))
            if raw_val.get("type"):
                q_type = str(raw_val["type"])
            if raw_val.get("explanation"):
                explanation = str(raw_val["explanation"])
            if raw_val.get("choices"):
                choices = [str(c) for c in raw_val["choices"]]
        elif raw_val is not None:
            expected = str(raw_val)

        if q_type == "multiselect" and isinstance(expected, str):
            expected = [c.strip() for c in re.split(r"[,\s]+", expected) if c.strip()]

        questions.append(
            {
                "id": qid,
                "type": q_type,
                "expected": expected,
                "max_score": score,
                "choices": choices,
                "explanation": explanation,
            }
        )

    return {"type": "objective", "questions": questions}


def public_objective_schema(eval_spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Strip answer keys before sending objective schema to clients."""
    questions = eval_spec.get("questions") or []
    return [
        {
            "id": str(q["id"]),
            "type": q.get("type", "select"),
            "max_score": int(q.get("max_score", 10)),
            "choices": q.get("choices") or (["A", "B", "C", "D"] if q.get("type") in ("select", "multiselect") else []),
        }
        for q in questions
    ]


def grade_objective(eval_spec: dict[str, Any], user_answers: dict[str, Any]) -> dict[str, Any]:
    """Instant server-side Hydro objective grading with per-subquestion attribution."""
    questions = eval_spec.get("questions") or []
    total_score = 0
    max_score = 0
    items: list[dict[str, Any]] = []
    wrong_items: list[dict[str, Any]] = []

    for q in questions:
        qid = str(q["id"])
        q_type = q.get("type", "select")
        expected = q.get("expected", "")
        q_max = int(q.get("max_score", 10))
        explanation = q.get("explanation", "")
        max_score += q_max

        raw_user = user_answers.get(qid)
        correct = False
        earned = 0

        if q_type == "multiselect":
            exp_set = {str(x).strip().upper() for x in (expected if isinstance(expected, list) else [expected]) if str(x).strip()}
            if isinstance(raw_user, list):
                usr_set = {str(x).strip().upper() for x in raw_user if str(x).strip()}
            elif isinstance(raw_user, str):
                usr_set = {c.strip().upper() for c in re.split(r"[,\s]+", raw_user) if c.strip()}
            else:
                usr_set = set()
            if usr_set == exp_set and len(exp_set) > 0:
                correct = True
                earned = q_max
            elif usr_set and usr_set.issubset(exp_set):
                earned = max(1, q_max // 2)
        elif q_type == "input":
            usr_str = str(raw_user).strip() if raw_user is not None else ""
            if isinstance(expected, list):
                accepted = [str(e).strip() for e in expected]
            else:
                accepted = [part.strip() for part in str(expected).split("|")]
            if usr_str in accepted or usr_str.lower() in [a.lower() for a in accepted]:
                correct = True
                earned = q_max
        else:  # select
            usr_str = str(raw_user).strip().upper() if raw_user is not None else ""
            exp_str = str(expected).strip().upper()
            if usr_str == exp_str and exp_str != "":
                correct = True
                earned = q_max

        total_score += earned
        item = {
            "id": qid,
            "type": q_type,
            "correct": correct,
            "user_answer": raw_user,
            "expected_answer": expected,
            "score": earned,
            "max_score": q_max,
            "explanation": explanation,
        }
        items.append(item)
        if not correct:
            wrong_items.append(
                {
                    "id": qid,
                    "user_answer": raw_user,
                    "expected_answer": expected,
                    "explanation": explanation,
                }
            )

    if max_score == 0:
        verdict = "AC"
    elif total_score == max_score:
        verdict = "AC"
    elif total_score > 0:
        verdict = "PA"
    else:
        verdict = "WA"

    return {
        "verdict": verdict,
        "score": total_score,
        "max_score": max_score or 100,
        "details": {
            "items": items,
            "wrong_items": wrong_items,
            "summary": f"答对 {len(items) - len(wrong_items)}/{len(items)} 小题"
            if items
            else "无客观题项",
        },
    }


def _safe_slug(raw: str) -> str:
    cleaned = SAFE_SLUG_RE.sub("-", raw.strip().lower()).strip("-")
    return cleaned[:80] or "problem"


def _discover_testdata_cases(testdata_files: dict[str, bytes]) -> list[dict[str, Any]]:
    """Auto-discover paired .in and .out/.ans files in natural numeric order."""
    in_files: dict[str, bytes] = {}
    out_files: dict[str, bytes] = {}
    for rel, content in testdata_files.items():
        stem = Path(rel).stem
        suffix = Path(rel).suffix.lower()
        if suffix == ".in":
            in_files[stem] = content
        elif suffix in (".out", ".ans"):
            out_files[stem] = content

    def _nat_key(s: str) -> list[Any]:
        return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]

    paired_stems = sorted([k for k in in_files if k in out_files], key=_nat_key)
    if not paired_stems:
        return []
    base_score = 100 // len(paired_stems)
    rem = 100 - base_score * len(paired_stems)
    cases: list[dict[str, Any]] = []
    for idx, stem in enumerate(paired_stems):
        cases.append(
            {
                "id": str(idx + 1),
                "name": stem,
                "subtask_id": 1,
                "input": in_files[stem].decode("utf-8", errors="replace"),
                "expected_output": out_files[stem].decode("utf-8", errors="replace"),
                "score": base_score + (1 if idx < rem else 0),
            }
        )
    return cases


def _parse_single_problem_files(
    prefix: str, files: dict[str, bytes], default_competition: str = "oi"
) -> ParsedHydroProblem:
    warnings: list[str] = []
    problem_yaml_raw = files.get("problem.yaml", b"").decode("utf-8", errors="replace")
    meta = yaml.safe_load(problem_yaml_raw) or {} if problem_yaml_raw.strip() else {}
    if not isinstance(meta, dict):
        meta = {}

    pid = str(meta.get("pid") or prefix or "P1000").strip()
    title = str(meta.get("title") or pid).strip()
    raw_tags = meta.get("tag") or meta.get("tags") or []
    tags = [str(t) for t in raw_tags] if isinstance(raw_tags, list) else [str(raw_tags)]
    difficulty = int(meta.get("difficulty", 2) or 2)
    difficulty = max(1, min(5, difficulty))

    content_md = ""
    for candidate in ("problem_zh.md", "problem.md", "problem_en.md", "statement.md"):
        if candidate in files:
            content_md = files[candidate].decode("utf-8", errors="replace")
            break
    if not content_md:
        warnings.append("未找到 problem_zh.md，已使用空题面")

    config_yaml_str = ""
    for candidate in ("testdata/config.yaml", "config.yaml"):
        if candidate in files:
            config_yaml_str = files[candidate].decode("utf-8", errors="replace")
            break
    config = yaml.safe_load(config_yaml_str) or {} if config_yaml_str.strip() else {}
    if not isinstance(config, dict):
        config = {}

    hydro_type = str(config.get("type") or ("objective" if OBJECTIVE_MARKER_RE.search(content_md) else "default")).lower()
    competition = str(meta.get("competition") or default_competition).lower()
    if competition not in ("oi", "llm"):
        competition = "llm" if any("llm" in t.lower() or "ai" in t.lower() for t in tags) else "oi"

    testdata_files: dict[str, bytes] = {}
    additional_files: dict[str, bytes] = {}
    for rel, raw_bytes in files.items():
        if rel.startswith("testdata/"):
            sub = rel[len("testdata/"):]
            if sub:
                testdata_files[sub] = raw_bytes
        elif rel.startswith("additional_file/"):
            sub = rel[len("additional_file/"):]
            if sub:
                additional_files[sub] = raw_bytes

    time_limit_ms = parse_time_ms(config.get("time"), 1000)
    memory_limit_mb = parse_memory_mb(config.get("memory"), 256)
    samples = extract_samples_from_md(content_md)

    if hydro_type == "objective":
        kind = "llm_objective" if competition == "llm" else "oi_objective"
        eval_spec = _normalize_objective_answers(config, content_md)
        testcase_count = len(eval_spec.get("questions", []))
    else:
        kind = "oi_code"
        cases = _discover_testdata_cases(testdata_files)
        if not samples and cases:
            samples = [{"input": cases[0]["input"], "output": cases[0]["expected_output"]}]
        eval_spec = {
            "type": "default",
            "subtasks": config.get("subtasks") or [],
            "checker_type": config.get("checker_type", "default"),
            "testcases": cases,
        }
        testcase_count = len(cases)
        if testcase_count == 0:
            warnings.append("testdata 中未检测到成对的 .in/.out 测试数据")

    slug = _safe_slug(meta.get("slug") or f"{competition}-{pid}")

    return ParsedHydroProblem(
        pid=pid,
        slug=slug,
        title=title,
        kind=kind,
        competition=competition,
        tags=tags,
        content_md=content_md,
        time_limit_ms=time_limit_ms,
        memory_limit_mb=memory_limit_mb,
        config_yaml=config_yaml_str,
        eval_spec=eval_spec,
        samples=samples,
        testdata_files=testdata_files,
        additional_files=additional_files,
        testcase_count=testcase_count,
        difficulty=difficulty,
        warnings=warnings,
    )


def parse_hydro_zip(zip_bytes: bytes, default_competition: str = "oi") -> list[ParsedHydroProblem]:
    """Parse a single-problem or multi-problem Hydro ZIP archive safely with zip-bomb limits."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        all_files: dict[str, bytes] = {}
        file_count = 0
        total_uncompressed = 0
        for info in zf.infolist():
            if info.is_dir():
                continue
            norm = info.filename.replace("\\", "/").lstrip("/")
            if not norm or ".." in Path(norm).parts or norm.startswith("__MACOSX/"):
                continue
            file_count += 1
            if file_count > MAX_ZIP_FILES:
                raise ValueError(f"压缩包内文件数量超过上限 ({MAX_ZIP_FILES})")
            total_uncompressed += max(0, int(info.file_size))
            if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise ValueError("压缩包解压体积超过 50MB 安全上限")
            raw = zf.read(info.filename)
            if len(raw) > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise ValueError("压缩包内单文件解压体积超过 50MB 安全上限")
            all_files[norm] = raw

    if not all_files:
        return []

    # Locate problem roots by finding every directory containing problem.yaml or problem_zh.md
    roots: set[str] = set()
    for path in all_files:
        parts = path.split("/")
        filename = parts[-1]
        if filename in ("problem.yaml", "problem_zh.md", "problem.md"):
            root = "/".join(parts[:-1])
            roots.add(root)

    if not roots:
        roots.add("")

    # Remove child roots if parent already is a root (e.g., avoid treating testdata/ as root)
    sorted_roots = sorted(roots, key=lambda r: len(r))
    final_roots: list[str] = []
    for r in sorted_roots:
        if any((r.startswith(p + "/") if p else True) and p != r for p in final_roots):
            continue
        final_roots.append(r)

    parsed: list[ParsedHydroProblem] = []
    for root in final_roots:
        prefix = f"{root}/" if root else ""
        sub_files: dict[str, bytes] = {}
        for path, raw in all_files.items():
            if prefix:
                if path.startswith(prefix):
                    sub_files[path[len(prefix):]] = raw
            else:
                sub_files[path] = raw
        if sub_files:
            name_hint = root.split("/")[-1] if root else "P1000"
            parsed.append(_parse_single_problem_files(name_hint, sub_files, default_competition))

    return parsed


def persist_testdata_to_disk(slug: str, testdata_files: dict[str, bytes], config_yaml: str = "") -> str | None:
    """Write Hydro testdata files to shared TESTDATA_ROOT/<slug> for hydro-judge."""
    if not testdata_files and not config_yaml:
        return None
    root = Path(get_settings().TESTDATA_ROOT)
    target = root / _safe_slug(slug)
    try:
        target.mkdir(parents=True, exist_ok=True)
        # Clear stale files safely inside target directory
        for child in list(target.iterdir()):
            if child.is_file():
                child.unlink()
            elif child.is_dir():
                shutil.rmtree(child)
        for rel, content in testdata_files.items():
            clean_rel = Path(rel)
            if clean_rel.is_absolute() or ".." in clean_rel.parts:
                continue
            out_path = target / clean_rel
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_bytes(content)
        if config_yaml and "config.yaml" not in testdata_files:
            (target / "config.yaml").write_text(config_yaml, encoding="utf-8")
        return str(target)
    except OSError:
        return None
