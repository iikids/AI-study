"""Read repository assets only. No database or network access. Never run imported generators."""

from __future__ import annotations

import ast
import csv
import io
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parents[3]
SPEC = ROOT / "packages/shared-specs"
DOCS = ROOT / "docs"
PACKS = (
    "v2/curated_s_tier.json",
    "v3/curated_v3_advanced.json",
    "v4/curated_v4_p0_examples.json",
    "v5/v5_problems_pack.json",
    "v8/oi_foundations.json",
    "v8/oi_advanced.json",
)


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def paired(z):
    """Inspect archive directory only. Empty stdin is valid for output-only exercises."""
    inp = [i.filename[:-3] for i in z.infolist() if i.filename.endswith(".in")]
    out = [i.filename[:-4] for i in z.infolist() if i.filename.endswith(".out") and i.file_size > 0]
    return bool(inp) and sorted(inp) == sorted(out) and len(inp) == len(set(inp))


def hydro_items():
    seed = ROOT / "apps/api/app/seed.py"
    mapping = next(
        ast.literal_eval(n.value)
        for n in ast.parse(seed.read_text(encoding="utf8")).body
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "HYDRO_ZIP_MAPPING"
    )
    for name, _, node, objective, *_ in mapping:
        if objective:
            continue
        with ZipFile(SPEC / "seeds" / name) as z:
            info = dict(re.findall(r"^(pid|slug):\s*(\S+)", z.read("problem.yaml").decode(), re.M))
            yield (
                dict(
                    **info,
                    content_md=z.read("problem_zh.md").decode(),
                    node_code=node,
                    usage_pools=["example"],
                ),
                paired(z),
                True,
                name,
            )


def materials():
    yield from hydro_items()
    for name in PACKS:
        if name.startswith("v8/") and not (SPEC / name).is_file():
            continue
        for p in load(SPEC / name)["problems"]:
            cases = p.get("testcases") or []
            data_ok = bool(cases) and all("input" in c and str(c.get("output") or "").strip() for c in cases)
            if not cases and name.startswith("v5/"):
                archive = SPEC / "v5/hydro_zips" / (p["pid"] + ".zip")
                if archive.exists():
                    with ZipFile(archive) as z:
                        data_ok = paired(z)
            ok = p.get("copyright_status") == "clean" and any(
                s.get("is_verified") and s.get("std_code") for s in p.get("solutions", ())
            )
            yield p, data_ok, ok, name
    batches = SPEC / "v7/coding_batches"
    for path in sorted(batches.glob("*.json")):
        marker = path.with_suffix(".reviewed.ok")
        proof = load(marker) if marker.exists() else {}
        approved = proof.get("review", {}).get("approved") is True or proof.get("verdict") == "APPROVED"
        for p in load(path):
            data_ok = False
            try:
                with ZipFile(batches / "_zips" / path.stem / p["slug"] / "testdata.zip") as z:
                    data_ok = paired(z)
            except (OSError, BadZipFile):
                pass
            covered = p["pid"] in proof.get("codes", [])
            ok = (
                approved
                and covered
                and any(
                    s.get("expected_verdict") == "AC" and s.get("std_code") for s in p.get("solutions", ())
                )
            )
            yield p, data_ok, ok, path.name + ("（审核清单漏列）" if approved and not covered else "")


def pool(p):
    tags = set(p.get("usage_pools", []))
    if "exam_reserved" in tags or p.get("exam_reserved") or p.get("pool") == "exam_reserved":
        return "保留"
    if "example" in tags or any(link.get("role") == "example" for link in p.get("node_links", ())):
        return "例题"
    return "练习"


def unique_groups(records):
    owner = {}
    roots = list(range(len(records)))

    def root(i):
        while roots[i] != i:
            roots[i] = roots[roots[i]]
            i = roots[i]
        return i

    for i, (p, *_) in enumerate(records):
        body = re.sub(r"^#\s+[^\n]+\n", "", p.get("content_md", "")).strip()
        keys = [(k, str(p.get(k) or "").strip().casefold()) for k in ("pid", "slug", "source_uid")]
        if len(body) >= 40:
            keys.append(("text", re.sub(r"[\r\n]+", "\n", body)))
        for key in keys:
            if key[1]:
                roots[root(i)] = root(owner.setdefault(key, i))
    grouped = defaultdict(list)
    for i, record in enumerate(records):
        grouped[root(i)].append(record)
    return grouped.values()


def node(p):
    return p.get("primary_node_code") or p["node_code"]


def write_reports():
    nodes = load(SPEC / "v2/curriculum_v2.json")["nodes"]
    counts = {n["code"]: Counter() for n in nodes}
    records = list(materials())
    groups = unique_groups(records)
    issues = []
    conflicts = []
    missing = []
    for p, data, ok, name in records:
        if not data or not ok:
            counts[node(p)]["待核行"] += 1
            problem = "测试文件不成对" if not data else "待核审核记录或标程"
            issues.append(f"| {name} | {p['pid']} | {node(p)} | {problem} |")
            if "漏列" in name:
                missing.append(p["pid"])
    for group in groups:
        roles = {pool(p) for p, *_ in group}
        if len(roles) > 1:
            conflicts.append(group[0][0]["pid"])
        role = next(k for k in ("保留", "例题", "练习") if k in roles)
        eligible = [(p, name) for p, data, ok, name in group if data and ok and pool(p) == role]
        if not eligible:
            continue
        chosen, source_pack = eligible[0]
        tally = counts[node(chosen)]
        tally[role] += 1
        if role == "练习":
            tally[chosen.get("cognitive_level") or "未分级"] += 1
            if source_pack.startswith(("v5/", "v8/")):
                tally["基础库练习"] += 1
                if all(
                    set(sol.get("required_node_codes", [])) - {node(chosen)}
                    for sol in chosen.get("solutions", [])
                    if sol.get("is_verified")
                ):
                    tally["另有前置要求"] += 1
            if source_pack.startswith("v8/"):
                tally["本次新增"] += 1

    new_tasks = [p for p, _, _, name in records if name.startswith("v8/")]
    examples = SPEC / "v8/lesson_examples.json"
    if examples.exists():
        for code, example in load(examples).items():
            if all(example.get(k) for k in ("title", "task", "walkthrough", "code", "output")):
                counts[code]["讲义示例"] += 1
    details = Counter(p["primary_node_code"][:2] for p in new_tasks)
    checks = sum(len(p["testcases"]) for p in new_tasks)
    titles = {n["code"]: n["title"] for n in nodes}
    output = io.StringIO()
    writer = csv.writer(output)
    fields = [
        "例题",
        "讲义示例",
        "基础库练习",
        "另有前置要求",
        "练习",
        "T1",
        "T2",
        "T3",
        "T4",
        "未分级",
        "本次新增",
        "保留",
        "待核行",
    ]
    writer.writerow(["课号", "课程", *fields, "练习少于4题时还差", "建议"])
    for code, c in counts.items():
        gap = max(0, 4 - c["基础库练习"])
        note = (
            "先补可独立作答的题"
            if not c["基础库练习"]
            else ("补订正后或隔天的新题" if gap else "抽查难度和解法")
        )
        if not gap and c["另有前置要求"]:
            note = "检查前置知识，必要时先回上一课练习"
        writer.writerow([code, titles[code], *[c[k] for k in fields], gap, note])
    (DOCS / "oi_local_inventory.csv").write_bytes(output.getvalue().encode("utf-8-sig"))

    total = sum(counts.values(), Counter())
    empty = [titles[k] for k, c in counts.items() if c["基础库练习"] == 0]
    gap = sum(max(0, 4 - c["基础库练习"]) for c in counts.values())
    low = sum(c["基础库练习"] < 4 for c in counts.values())
    noexample = sum(not c["例题"] and not c["讲义示例"] for c in counts.values())
    by_phase = []
    for i in range(6):
        rows = [counts[n["code"]] for n in nodes if n["phase"] == i]
        s = sum(rows, Counter())
        by_phase.append(
            f"| {i} | {len(rows)} | {s['例题']} | {s['基础库练习']} | {s['练习']} | {s['保留']} | {sum(r['基础库练习'] < 4 for r in rows)} |"
        )
    status = f"{low} 节课的独立练习少于 4 道，缺口共 {gap} 道。" if gap else "每节课都有至少 4 道独立练习。"
    example_status = f"还有 {noexample} 节课没有示例。" if noexample else "每节课都能找到讲解示例。"
    md = f"""# 信奥编程题逐课清点

[查看 {len(nodes)} 节课的明细](oi_local_inventory.csv)

基础库采用 V5 和 V8 的 {total["基础库练习"]} 道独立练习。{status}算上仍需核实的 V7 材料，本地共找到 {total["练习"]} 道独立练习候选，另有 {total["例题"]} 道例题、{total["保留"]} 道考试保留题。

{total["讲义示例"]} 节课另配了讲义示例，没有重复计入题库。{example_status}这里没有查询线上数据库，也没有把历史导入记录加进来。

基础库中有 {total["另有前置要求"]} 道题还要用到其他课的知识。学生没学过所需的方法、已经做过这道题或接受过提示时，能选的独立练习会相应减少。

每课先按四次不同的练习机会检查，分别留给第一次独立尝试、订正后换题、隔天回忆和一周后再练。这个数量便于排补题顺序。达到四道后，还要核对知识范围、难度和学生真实表现。

| 阶段 | 课数 | 例题 | 基础库练习 | 含 V7 的练习候选 | 考试保留 | 基础库少于 4 道的课 |
|---|---:|---:|---:|---:|---:|---:|
{chr(10).join(by_phase)}

## 还需核对什么

{"缺少独立练习的课有 " + "、".join(empty) if empty else "表中“基础库练习”只统计 V5 和 V8。“练习”还含 V7 候选，“本次新增”只统计 V8。这三列相互包含，不能相加。"}

本次新增 {total["本次新增"]} 道原创练习，分布在 {sum(c["本次新增"] > 0 for c in counts.values())} 节课。启蒙 {details["p0"]} 道，基础建模 {details["p1"]} 道，普及算法 {details["p2"]} 道，提高算法 {details["p3"]} 道，联赛 {details["p4"]} 道。已用 C++17 编译参考程序并对照 {checks} 组预先写好的输入输出。其中启蒙前两课的 6 道原创题没有输入，判题只能检查屏幕上的结果。还应看学生能否读懂并修改变量，不能只凭输出相同认定学会。

## 统计方法和边界

- 读取 Hydro 的 4 道编程例题、V2 至 V5 主包、V7 编程批次和 V8 原创包。共 {len(records)} 条，合并同一题号、同一短名、同一来源编号或去掉标题后相同的长题面后，得到 {len(groups)} 组。按主课号计一次。语义改写仍需人工核对。
- 分片、配套压缩包、修订题解、抓取缓存、客观题与试卷计划不另算。{len(conflicts)} 组有多种用途，先留给考试，再留给例题。备考题不能拿来填平时练习的缺口。
- V2 至 V5 和 V8 检查权属标记、已验证的参考程序及输入输出。Hydro 只作例题。V7 要求审核通过、题号列在同批审核清单、有标为 AC 的代码，且压缩包目录中的输入输出成对、答案文件非空。审核记录没有列出的题号有 {", ".join(missing) or "0 个"}。V7 仍须确认可用授权、实际导入和判题服务能否运行。未执行外部生成器，也没有重新判定全部旧题。
- 下表按原始记录列出待核条目，共 {len(issues)} 行。同题在另一批次通过时只采用通过的版本。运行 `python apps/api/scripts/oi_local_inventory.py` 可在仓库根目录重新生成本页和表格。核对实际部署可使用 `apps/api/scripts/oi_course_inventory.py`。

| 材料 | 题号 | 课号 | 待核原因 |
|---|---|---|---|
{chr(10).join(issues)}
"""
    (DOCS / "oi_local_inventory.md").write_text(md, encoding="utf8", newline="\n")
    print(len(records), len(groups), total)


if __name__ == "__main__":
    write_reports()
