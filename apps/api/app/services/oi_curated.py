"""Fill missing previously reviewed local exercises without running the full V5 seeder."""

import json
import re
from pathlib import Path
from shutil import disk_usage
from tempfile import mkdtemp

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.entities import Problem, ProblemKnowledgeNode, ProblemSolution
from app.services.hydro_parser import parse_hydro_zip
from app.services.normalizers import normalize_dimension_weights, normalize_six_part_analysis

RENAMED = {
    "p2_03_two_pointers": "p1_10_complexity_prefix_two_ptr",
    "p4_04_number_theory_crt": "p4_08_number_theory_adv",
}
PACKS = ("v3/curated_v3_advanced.json", "v4/curated_v4_p0_examples.json", "v5/v5_problems_pack.json")


def _validate_cases(root: Path, pid: str):
    """Never execute generators. The same checks run before and during a publish."""
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", pid):
        raise ValueError("题号不合法。")
    path = root / "v5" / "hydro_zips" / (pid + ".zip")
    problem, = parse_hydro_zip(path.read_bytes())
    files = problem.testdata_files
    inputs = {name[:-3] for name in files if name.endswith(".in")}
    outputs = {name[:-4] for name in files if name.endswith(".out") and files[name].strip()}
    if not inputs or inputs != outputs or not problem.config_yaml:
        raise ValueError(f"{pid} 测试数据不完整。")
    if not all(re.fullmatch(r"[a-zA-Z0-9_-]+", name) for name in inputs):
        raise ValueError(f"{pid} 测试点名称不合法。")
    return inputs, files, problem.config_yaml


def _zip_cases(root: Path, pid: str) -> tuple[str, str]:
    """Only write standard input, output and YAML to a brand new directory."""
    inputs, files, config = _validate_cases(root, pid)
    parent = Path(get_settings().TESTDATA_ROOT).resolve()
    parent.mkdir(parents=True, exist_ok=True)
    target = Path(mkdtemp(prefix=f"oi-{pid}-", dir=parent))
    for name in sorted(inputs):
        for suffix in (".in", ".out"):
            (target / (name + suffix)).write_bytes(files[name + suffix])
    (target / "config.yaml").write_text(config, encoding="utf-8")
    return str(target), config


async def install_curated(db: AsyncSession, tid: str, nodes, root: Path, *, apply: bool) -> dict[str, int]:
    existing = (await db.execute(select(Problem.pid, Problem.slug).where(Problem.tenant_id == tid))).all()
    pids = {r.pid for r in existing}
    slugs = {r.slug for r in existing}
    tally = {"examples": 0, "practice": 0}
    required = 0
    pending = []
    for filename in PACKS:
        for row in json.loads((root / filename).read_text(encoding="utf-8"))["problems"]:
            if row["pid"] in pids or row["slug"] in slugs:
                continue
            solutions = [s for s in row["solutions"] if s.get("is_verified") and s.get("std_code")]
            if (not solutions or row["copyright_status"] != "clean" or row["kind"] != "oi_code"
                    or "exam_reserved" in row["usage_pools"] or row.get("audit_status", "verified") != "verified"):
                continue
            pids.add(row["pid"])
            slugs.add(row["slug"])
            tally["examples" if "example" in row["usage_pools"] else "practice"] += 1
            codes = {row["primary_node_code"], *(link["code"] for link in row["node_codes"])}
            for solution in solutions:
                codes.update(solution.get("required_node_codes") or [])
            if any(RENAMED.get(code, code) not in nodes for code in codes):
                raise ValueError(f"{row['pid']} 未找到对应的先修课程。")
            if not row.get("testcases"):
                _, files, _ = _validate_cases(root, row["pid"])
                required += sum(len(content) + 4096 for content in files.values())
            elif any(not tc.get("output", "").strip() for tc in row["testcases"]):
                raise ValueError(f"{row['pid']} 缺少预期输出。")
            pending.append((row, solutions))
    if required:
        rootdir = Path(get_settings().TESTDATA_ROOT).resolve()
        while not rootdir.exists():
            if rootdir.parent == rootdir:
                raise ValueError("找不到判题测试数据目录。")
            rootdir = rootdir.parent
        if disk_usage(rootdir).free < required:
            raise ValueError("判题卷可用空间不足，未写入新题。")
    if not apply:
        return tally
    for row, solutions in pending:
        node = nodes[row["primary_node_code"]]
        problem = Problem(
            tenant_id=tid, node_id=node.id, track_id=node.track_id, audit_status="verified",
            dimension_weights=normalize_dimension_weights(row["dimension_weights"]),
            **{k: row[k] for k in (
                "pid", "slug", "title", "competition", "kind", "difficulty", "difficulty_rating",
                "cognitive_level", "source_series", "quality_tier", "usage_pools", "copyright_status",
                "content_md", "samples", "tags", "time_limit_ms", "memory_limit_mb",
            )},
        )
        cases = row.get("testcases") or []
        if cases:
            if any(not tc.get("output", "").strip() for tc in cases):
                raise ValueError(f"{row['pid']} 缺少预期输出。")
            problem.eval_spec = {"type": "default", "testcases": [
                {"id": str(i + 1), "subtask_id": 1, "input": tc["input"], "expected_output": tc["output"],
                 "score": 100 // len(cases) + int(i < 100 % len(cases))}
                for i, tc in enumerate(cases)
            ]}
        else:
            problem.testdata_path, problem.config_yaml = _zip_cases(root, row["pid"])
        db.add(problem)
        await db.flush()
        for link in row["node_codes"]:
            db.add(ProblemKnowledgeNode(
                tenant_id=tid, problem_id=problem.id, node_id=nodes[RENAMED.get(link["code"], link["code"])].id,
                is_primary=link["is_primary"], role=link["role"], weight=link.get("weight", 1.0),
                drill_tier=link.get("drill_tier"), sort_order=link.get("sort_order", 0),
            ))
        for i, solution in enumerate(solutions):
            db.add(ProblemSolution(
                tenant_id=tid, problem_id=problem.id, sort_order=solution.get("sort_order", i),
                required_node_ids=[nodes[RENAMED.get(c, c)].id for c in solution.get("required_node_codes", [])],
                approach_name=solution["approach_name"], std_code=solution["std_code"], is_verified=True,
                six_part_analysis=normalize_six_part_analysis(solution["six_part_analysis"]),
                target_stage=solution.get("target_stage", f"Phase {node.phase}"),
                time_complexity=solution.get("time_complexity", ""),
                space_complexity=solution.get("space_complexity", ""),
            ))
    await db.flush()
    return tally
