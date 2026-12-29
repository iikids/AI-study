from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import selectinload

# Make apps/api/scripts importable
_SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from v7_audit_existing_problems import (  # noqa: E402
    audit_existing_problems,
    load_problem_testcases,
    token_normalize_match,
)
from v7_import_verified_batch import load_input_items, run_import_batch  # noqa: E402

from app.core.database import get_session_factory  # noqa: E402
from app.models.entities import (  # noqa: E402
    KnowledgeNode,
    Problem,
    ProblemSolution,
    Tenant,
)

_CPP_A_PLUS_B_AC = r"""
#include <iostream>
using namespace std;
int main() {
    long long a, b;
    if (cin >> a >> b) cout << (a + b) << "\n";
    return 0;
}
"""

_CPP_A_PLUS_B_PARTIAL = r"""
#include <iostream>
using namespace std;
int main() {
    long long a, b;
    if (cin >> a >> b) {
        if (a <= 100 && b <= 100) cout << (a + b) << "\n";
        else cout << -1 << "\n";
    }
    return 0;
}
"""

_CPP_WA = r"""
#include <iostream>
using namespace std;
int main() {
    long long a, b;
    if (cin >> a >> b) cout << (a + b + 1) << "\n";
    return 0;
}
"""

_CPP_CE = r"""
#include <iostream>
int main() { undeclared_symbol_xyz(); }
"""


def _write_subtask_testdata_dir(td_dir: Path) -> None:
    td_dir.mkdir(parents=True, exist_ok=True)
    (td_dir / "1.in").write_text("2 3\n", encoding="utf-8")
    (td_dir / "1.out").write_text("5\n", encoding="utf-8")
    (td_dir / "2.in").write_text("10 20\n", encoding="utf-8")
    (td_dir / "2.out").write_text("30\n", encoding="utf-8")
    (td_dir / "3.in").write_text("1000000000 2000000000\n", encoding="utf-8")
    (td_dir / "3.out").write_text("3000000000\n", encoding="utf-8")
    (td_dir / "config.yaml").write_text(
        "type: default\n"
        "time: 1000ms\n"
        "memory: 256m\n"
        "subtasks:\n"
        "  - id: 1\n"
        "    type: min\n"
        "    score: 40\n"
        "    cases:\n"
        "      - input: 1.in\n"
        "        output: 1.out\n"
        "      - input: 2.in\n"
        "        output: 2.out\n"
        "  - id: 2\n"
        "    type: min\n"
        "    score: 60\n"
        "    cases:\n"
        "      - input: 3.in\n"
        "        output: 3.out\n",
        encoding="utf-8",
    )


def test_v7_stage2_token_match_and_zip_loader(tmp_path: Path) -> None:
    assert token_normalize_match("1  2\r\n3 \n\n", "1 2\n3") is True
    assert token_normalize_match("1 2", "1 3") is False

    # Test .zip archive loading with Hydro config.yaml
    zpath = tmp_path / "sample_td.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("1.in", "3 4\n")
        zf.writestr("1.out", "7\n")
        zf.writestr("config.yaml", "subtasks:\n  - id: 1\n    score: 100\n    cases:\n      - input: 1.in\n        output: 1.out\n")
    cases, ok, err = load_problem_testcases(
        testdata_path=str(zpath),
        config_yaml=None,
        eval_spec=None,
        testdata_root=tmp_path,
    )
    assert ok is True and err == ""
    assert len(cases) == 1
    assert cases[0].subtask_id == 1
    assert cases[0].expected_output.strip() == "7"

    # Corrupt zip returns data_ok=False
    bad_zip = tmp_path / "broken.zip"
    bad_zip.write_bytes(b"not a real zip file")
    _, bad_ok, bad_err = load_problem_testcases(
        testdata_path=str(bad_zip),
        config_yaml=None,
        eval_spec=None,
        testdata_root=tmp_path,
    )
    assert bad_ok is False and "corrupt" in bad_err


@pytest.mark.asyncio
async def test_v7_audit_existing_problems_real_gpp(client: httpx.AsyncClient, tmp_path: Path) -> None:
    td_ok = tmp_path / "td_ok"
    _write_subtask_testdata_dir(td_ok)

    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        p0_node = (
            await db.execute(
                select(KnowledgeNode)
                .where(
                    KnowledgeNode.tenant_id == tenant.id,
                    KnowledgeNode.is_canonical.is_(True),
                    KnowledgeNode.phase == 0,
                )
                .limit(1)
            )
        ).scalar_one()

        # Mark existing seeded problems already audited so `--only-unreviewed` focuses cleanly on our 4 test problems
        existing_probs = (
            await db.execute(select(Problem).where(Problem.tenant_id == tenant.id))
        ).scalars().all()
        for ep in existing_probs:
            ep.audit_status = "verified"

        # 1. Valid data + AC solution -> verified
        p_ac = Problem(
            tenant_id=tenant.id,
            track_id=p0_node.track_id,
            node_id=p0_node.id,
            slug="v7-aud-ac",
            pid="V7AUD01",
            title="V7 审核通过测试",
            competition="oi",
            kind="oi_code",
            testdata_path=str(td_ok),
            samples=[{"input": "2 3", "output": "5"}],
            audit_status="unreviewed",
            content_md="计算 A+B",
        )
        # 2. Valid data + WA solution -> needs_fix (and English title in Phase 0 -> captured!)
        p_wa = Problem(
            tenant_id=tenant.id,
            track_id=p0_node.track_id,
            node_id=p0_node.id,
            slug="v7-aud-wa",
            pid="V7AUD02",
            title="Sum Two Integers WA",
            competition="oi",
            kind="oi_code",
            testdata_path=str(td_ok),
            samples=[{"input": "2 3", "output": "5"}],
            audit_status="unreviewed",
            content_md="Given A and B output A+B.",
        )
        # 3. Valid data + 0 solutions -> unreviewed (in zero_solution_items)
        p_zero = Problem(
            tenant_id=tenant.id,
            track_id=p0_node.track_id,
            node_id=p0_node.id,
            slug="v7-aud-zero",
            pid="V7AUD03",
            title="V7 零标程测试",
            competition="oi",
            kind="oi_code",
            testdata_path=str(td_ok),
            samples=[{"input": "2 3", "output": "5"}],
            audit_status="unreviewed",
            content_md="零标程题面",
        )
        # 4. Missing testdata -> needs_fix
        p_nodata = Problem(
            tenant_id=tenant.id,
            track_id=p0_node.track_id,
            node_id=p0_node.id,
            slug="v7-aud-nodata",
            pid="V7AUD04",
            title="V7 缺数据测试",
            competition="oi",
            kind="oi_code",
            testdata_path=str(tmp_path / "does_not_exist"),
            samples=[],
            audit_status="unreviewed",
            content_md="缺数据题面",
        )
        db.add_all([p_ac, p_wa, p_zero, p_nodata])
        await db.flush()

        sol_ac = ProblemSolution(
            tenant_id=tenant.id,
            problem_id=p_ac.id,
            approach_name="AC 标程",
            std_code=_CPP_A_PLUS_B_AC,
            is_verified=False,
        )
        sol_wa = ProblemSolution(
            tenant_id=tenant.id,
            problem_id=p_wa.id,
            approach_name="WA 标程",
            std_code=_CPP_WA,
            is_verified=True,
        )
        db.add_all([sol_ac, sol_wa])
        await db.commit()

        # Dry run first -> does NOT mutate DB
        dry_rep = await audit_existing_problems(
            db,
            only_unreviewed=True,
            dry_run=True,
            workers=2,
            testdata_root=tmp_path,
        )
        assert dry_rep["ok"] is True
        assert dry_rep["summary"]["total_scanned"] == 4
        assert dry_rep["summary"]["verified"] == 1
        assert dry_rep["summary"]["needs_fix"] == 2
        assert dry_rep["summary"]["unreviewed"] == 1

        # Real run -> persists DB statuses
        rep = await audit_existing_problems(
            db,
            only_unreviewed=True,
            dry_run=False,
            workers=2,
            testdata_root=tmp_path,
        )
        assert rep["ok"] is True
        assert rep["summary"]["verified"] == 1
        assert rep["summary"]["needs_fix"] == 2
        assert rep["summary"]["unreviewed"] == 1
        assert any(it["pid"] == "V7AUD02" for it in rep["phase01_english_title_items"])
        assert any(it["pid"] == "V7AUD03" for it in rep["zero_solution_items"])
        assert any(it["pid"] == "V7AUD01" for it in rep["single_solution_items"])

        # Verify persisted DB columns
        p_ac_db = (
            await db.execute(
                select(Problem).options(selectinload(Problem.solutions)).where(Problem.slug == "v7-aud-ac")
            )
        ).scalar_one()
        assert p_ac_db.audit_status == "verified"
        assert p_ac_db.audited_by == "v7_real_judge_verifier"
        assert p_ac_db.audited_at is not None
        assert p_ac_db.solutions[0].is_verified is True

        p_wa_db = (
            await db.execute(
                select(Problem).options(selectinload(Problem.solutions)).where(Problem.slug == "v7-aud-wa")
            )
        ).scalar_one()
        assert p_wa_db.audit_status == "needs_fix"
        assert p_wa_db.solutions[0].is_verified is False

        p_zero_db = (await db.execute(select(Problem).where(Problem.slug == "v7-aud-zero"))).scalar_one()
        assert p_zero_db.audit_status == "unreviewed"


@pytest.mark.asyncio
async def test_v7_import_verified_batch_all_4_modes(client: httpx.AsyncClient, tmp_path: Path) -> None:
    td_root = tmp_path / "testdata"
    td_existing = td_root / "v7-enrich-target"
    _write_subtask_testdata_dir(td_existing)

    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        p3_node = (
            await db.execute(
                select(KnowledgeNode)
                .where(
                    KnowledgeNode.tenant_id == tenant.id,
                    KnowledgeNode.is_canonical.is_(True),
                    KnowledgeNode.phase == 3,
                )
                .limit(1)
            )
        ).scalar_one()
        p1_node = (
            await db.execute(
                select(KnowledgeNode)
                .where(
                    KnowledgeNode.tenant_id == tenant.id,
                    KnowledgeNode.is_canonical.is_(True),
                    KnowledgeNode.phase == 1,
                )
                .limit(1)
            )
        ).scalar_one()

        prob_target = Problem(
            tenant_id=tenant.id,
            track_id=p1_node.track_id,
            node_id=p1_node.id,
            slug="v7-enrich-target",
            pid="V7IMP01",
            title="Original English Title",
            competition="oi",
            kind="oi_code",
            testdata_path=str(td_existing),
            audit_status="unreviewed",
            content_md="读入两数求其和。",
        )
        db.add(prob_target)
        await db.commit()

        # --- Mode 1: `titles` (JSON file loader + idempotency) ---
        titles_file = tmp_path / "titles.json"
        titles_file.write_text(
            json.dumps(
                [
                    {"pid": "V7IMP01", "zh_title": "两数之和（汉化标题）"},
                    {"pid": "NON_EXISTENT_999", "zh_title": "不存在的题"},
                ],
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        t_items = load_input_items([titles_file])
        r_t1 = await run_import_batch(db, mode="titles", items=t_items)
        assert r_t1["updated"] == 1
        assert r_t1["rejected_count"] == 1
        r_t2 = await run_import_batch(db, mode="titles", items=t_items)
        assert r_t2["updated"] == 0 and r_t2["unchanged"] == 1

        # --- Mode 2: `enrich-solutions` (Accept optimal+partial; Reject CE & WA!) ---
        # (a) Reject CE & WA without mutating DB
        r_enr_bad = await run_import_batch(
            db,
            mode="enrich-solutions",
            testdata_dir=td_root,
            workers=2,
            items=[
                {
                    "slug": "v7-enrich-target",
                    "solutions": [{"approach_name": "CE错解", "std_code": _CPP_CE}],
                },
                {
                    "slug": "v7-enrich-target",
                    "solutions": [{"approach_name": "WA错解", "std_code": _CPP_WA}],
                },
            ],
        )
        assert r_enr_bad["accepted_count"] == 0
        assert r_enr_bad["rejected_count"] == 2

        # (b) Accept optimal 100% AC + partial Subtask-1 solution
        r_enr_ok = await run_import_batch(
            db,
            mode="enrich-solutions",
            testdata_dir=td_root,
            workers=2,
            items=[
                {
                    "slug": "v7-enrich-target",
                    "solutions": [
                        {
                            "approach_name": "解法一：小范围部分分",
                            "time_complexity": "O(1)",
                            "space_complexity": "O(1)",
                            "expected_verdict": "partial",
                            "expected_subtasks": [1],
                            "std_code": _CPP_A_PLUS_B_PARTIAL,
                            "six_part_analysis": {"problem_breakdown": "仅处理 a,b <= 100"},
                        },
                        {
                            "approach_name": "解法二：long long 正解",
                            "time_complexity": "O(1)",
                            "space_complexity": "O(1)",
                            "required_node_codes": [p1_node.code],
                            "std_code": _CPP_A_PLUS_B_AC,
                            "six_part_analysis": {"problem_breakdown": "使用 long long 防溢出"},
                        },
                    ],
                }
            ],
        )
        assert r_enr_ok["accepted_count"] == 1
        assert r_enr_ok["rejected_count"] == 0

        refreshed = (
            await db.execute(
                select(Problem)
                .options(selectinload(Problem.solutions))
                .where(Problem.slug == "v7-enrich-target")
            )
        ).scalar_one()
        assert refreshed.audit_status == "verified"
        assert refreshed.audited_by == "v7_dual_neon_xhigh"
        assert len(refreshed.solutions) == 2
        assert all(s.is_verified for s in refreshed.solutions)

        # --- Mode 3: `import-objective` (Accept complete GESP paper; Reject incomplete) ---
        r_obj = await run_import_batch(
            db,
            mode="import-objective",
            items=[
                {
                    "pid": "V7OBJ01",
                    "slug": "v7-gesp5-paper-1",
                    "title": "GESP 5级模拟客观卷 #1",
                    "node_code": p3_node.code,
                    "source_series": "gesp",
                    "exam_reserved": True,
                    "questions": [
                        {
                            "id": "1",
                            "type": "select",
                            "prompt": "快速排序的平均时间复杂度是？",
                            "options": ["A. O(N)", "B. O(N log N)", "C. O(N^2)", "D. O(log N)"],
                            "expected": "B",
                            "max_score": 50,
                            "explanation": "随机/平均分治递归深度 O(log N)，每层 O(N)。",
                        },
                        {
                            "id": "2",
                            "type": "input",
                            "prompt": "2^10 等于多少？",
                            "expected": "1024",
                            "max_score": 50,
                            "explanation": "2 的 10 次方为 1024。",
                        },
                    ],
                },
                {
                    # Invalid: missing explanation -> MUST be rejected!
                    "pid": "V7OBJ_BAD",
                    "title": "缺解析非法卷",
                    "node_code": p3_node.code,
                    "questions": [
                        {
                            "id": "1",
                            "type": "select",
                            "prompt": "测试题",
                            "options": ["A. 1", "B. 2"],
                            "expected": "A",
                            "max_score": 100,
                            "explanation": "",
                        }
                    ],
                },
            ],
        )
        assert r_obj["accepted_count"] == 1
        assert r_obj["rejected_count"] == 1
        obj_db = (await db.execute(select(Problem).where(Problem.slug == "v7-gesp5-paper-1"))).scalar_one()
        assert obj_db.kind == "oi_objective"
        assert obj_db.audit_status == "verified"
        assert "exam_reserved" in (obj_db.usage_pools or [])

        # --- Mode 4: `import-coding` (Generator -> Compact <=250KB ZIP + ASan + -O2; Reject WA & >250KB!) ---
        good_gen = (
            "import sys\n"
            "s = int(sys.argv[1])\n"
            "if s <= 2:\n"
            "    print(s * 10, s * 20)\n"
            "else:\n"
            "    print(1000000000 + s, 2000000000 + s)\n"
        )
        # Generator outputting > 260 KB of incompressible pseudo-random digits -> exceeds 250 KB ZIP cap!
        huge_gen = (
            "import random, sys\n"
            "rng = random.Random(int(sys.argv[1]))\n"
            "chunk = ''.join(str(rng.randrange(10)) for _ in range(320000))\n"
            "print(chunk)\n"
        )

        r_cod = await run_import_batch(
            db,
            mode="import-coding",
            testdata_dir=td_root,
            workers=2,
            max_zip_kb=250,
            items=[
                {
                    "pid": "V7COD01",
                    "slug": "v7-new-coding-exam-01",
                    "title": "V7 高阶模考独占新题",
                    "node_code": p3_node.code,
                    "difficulty": 4,
                    "difficulty_rating": 1850,
                    "cognitive_level": "T3",
                    "quality_tier": "S",
                    "exam_reserved": True,
                    "content_md": "## 题目描述\n给定两个整数 $A, B$，输出 $A+B$。",
                    "samples": [{"input": "2 3\n", "output": "5\n"}],
                    "testdata_generator": good_gen,
                    "subtasks": [
                        {"id": 1, "score": 40, "type": "min", "cases": [{"seed": 1}, {"seed": 2}]},
                        {"id": 2, "score": 60, "type": "min", "cases": [{"seed": 3}, {"seed": 4}]},
                    ],
                    "solutions": [
                        {
                            "approach_name": "部分分暴力",
                            "expected_verdict": "partial",
                            "expected_subtasks": [1],
                            "std_code": _CPP_A_PLUS_B_PARTIAL,
                        },
                        {
                            "approach_name": "64位整数正解",
                            "time_complexity": "O(1)",
                            "space_complexity": "O(1)",
                            "required_node_codes": [p3_node.code],
                            "std_code": _CPP_A_PLUS_B_AC,
                            "six_part_analysis": {"problem_breakdown": "注意 64 位整数范围"},
                        },
                    ],
                },
                {
                    # Oversized > 250 KB testdata.zip -> MUST be rejected!
                    "pid": "V7COD_HUGE",
                    "slug": "v7-huge-zip-reject",
                    "title": "超大测试包拒收测试",
                    "node_code": p3_node.code,
                    "content_md": "超大测试包",
                    "testdata_generator": huge_gen,
                    "case_count": 3,
                    "solutions": [
                        {
                            "approach_name": "直出长度",
                            "std_code": "#include <iostream>\n#include <string>\nusing namespace std;\nint main(){ string s; if(cin>>s) cout<<s.size()<<'\\n'; }\n",
                        }
                    ],
                },
                {
                    # Optimal solution WA on sample -> MUST be rejected!
                    "pid": "V7COD_WA",
                    "slug": "v7-wa-coding-reject",
                    "title": "WA 标程拒收测试",
                    "node_code": p3_node.code,
                    "content_md": "WA 拒收",
                    "samples": [{"input": "2 3\n", "output": "5\n"}],
                    "testcases": [{"input": "2 3\n", "expected_output": "5\n"}],
                    "solutions": [{"approach_name": "WA 解法", "std_code": _CPP_WA}],
                },
            ],
        )
        assert r_cod["accepted_count"] == 1
        assert r_cod["rejected_count"] == 2
        assert any("exceeds" in r["reason"] for r in r_cod["rejected"])
        assert not (td_root / "v7-huge-zip-reject").exists()

        cod_db = (
            await db.execute(
                select(Problem)
                .options(selectinload(Problem.solutions), selectinload(Problem.node_links))
                .where(Problem.slug == "v7-new-coding-exam-01")
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        assert cod_db.audit_status == "verified"
        assert cod_db.audited_by == "v7_dual_neon_xhigh"
        assert "exam_reserved" in (cod_db.usage_pools or [])
        assert len(cod_db.solutions) == 2
        assert len(cod_db.node_links) >= 1

        zip_out = Path(cod_db.testdata_path or "") / "testdata.zip"
        assert zip_out.exists() and zip_out.stat().st_size <= 250 * 1024
        assert (Path(cod_db.testdata_path or "") / "config.yaml").exists()

        # Re-importing the exact same coding item must remain 100% idempotent (still 2 solutions, no duplicates)
        r_cod_dup = await run_import_batch(
            db,
            mode="import-coding",
            testdata_dir=td_root,
            workers=2,
            max_zip_kb=250,
            items=[
                {
                    "pid": "V7COD01",
                    "slug": "v7-new-coding-exam-01",
                    "title": "V7 高阶模考独占新题（更新）",
                    "node_code": p3_node.code,
                    "exam_reserved": True,
                    "content_md": "## 题目描述\n给定两个整数 $A, B$，输出 $A+B$。",
                    "samples": [{"input": "2 3\n", "output": "5\n"}],
                    "testdata_generator": good_gen,
                    "subtasks": [
                        {"id": 1, "score": 40, "type": "min", "cases": [{"seed": 1}, {"seed": 2}]},
                        {"id": 2, "score": 60, "type": "min", "cases": [{"seed": 3}, {"seed": 4}]},
                    ],
                    "solutions": [
                        {
                            "approach_name": "部分分暴力",
                            "expected_verdict": "partial",
                            "expected_subtasks": [1],
                            "std_code": _CPP_A_PLUS_B_PARTIAL,
                        },
                        {
                            "approach_name": "64位整数正解",
                            "std_code": _CPP_A_PLUS_B_AC,
                        },
                    ],
                }
            ],
        )
        assert r_cod_dup["accepted_count"] == 1
        cod_db2 = (
            await db.execute(
                select(Problem)
                .options(selectinload(Problem.solutions), selectinload(Problem.node_links))
                .where(Problem.slug == "v7-new-coding-exam-01")
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        assert len(cod_db2.solutions) == 2
        assert cod_db2.title == "V7 高阶模考独占新题（更新）"


def test_v7_verify_coding_batch_hard_gate(tmp_path: Path) -> None:
    """Verify Stage 3 dual-agent coding hard gate: PASS authentic 3-solution problem; REJECT clone, WA/CE, >250KB."""
    root_scripts = Path(__file__).resolve().parents[3] / "scripts"
    if str(root_scripts) not in sys.path:
        sys.path.insert(0, str(root_scripts))
    from v7_verify_coding_batch import verify_coding_batch  # noqa: E402

    # 3 genuinely distinct solutions for Range Sum Query:
    # 1) Partial O(NQ) brute force (Subtask 1)
    # 2) AC #1: O(N + Q) Prefix Sum array
    # 3) AC #2: O((N + Q) log N) Fenwick Tree (BIT)
    sol_brute = r"""
#include <iostream>
#include <vector>
using namespace std;
int main() {
    int n, q;
    if (!(cin >> n >> q)) return 0;
    vector<long long> a(n + 1);
    for (int i = 1; i <= n; ++i) cin >> a[i];
    while (q--) {
        int l, r;
        cin >> l >> r;
        if (n > 200) { cout << -1 << "\n"; continue; }
        long long s = 0;
        for (int i = l; i <= r; ++i) s += a[i];
        cout << s << "\n";
    }
    return 0;
}
"""
    sol_prefix = r"""
#include <iostream>
#include <vector>
using namespace std;
int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    int n, q;
    if (!(cin >> n >> q)) return 0;
    vector<long long> pre(n + 1, 0);
    for (int i = 1; i <= n; ++i) {
        long long x;
        cin >> x;
        pre[i] = pre[i - 1] + x;
    }
    while (q--) {
        int l, r;
        cin >> l >> r;
        cout << (pre[r] - pre[l - 1]) << "\n";
    }
    return 0;
}
"""
    sol_bit = r"""
#include <iostream>
#include <vector>
using namespace std;
struct Fenwick {
    int sz;
    vector<long long> tr;
    explicit Fenwick(int n) : sz(n), tr(n + 1, 0) {}
    void add(int idx, long long delta) {
        for (; idx <= sz; idx += idx & -idx) tr[idx] += delta;
    }
    long long ask(int idx) const {
        long long res = 0;
        for (; idx > 0; idx -= idx & -idx) res += tr[idx];
        return res;
    }
};
int main() {
    ios::sync_with_stdio(false);
    cin.tie(nullptr);
    int n, q;
    if (!(cin >> n >> q)) return 0;
    Fenwick bit(n);
    for (int i = 1; i <= n; ++i) {
        long long v;
        cin >> v;
        bit.add(i, v);
    }
    for (int k = 0; k < q; ++k) {
        int l, r;
        cin >> l >> r;
        long long ans = bit.ask(r) - bit.ask(l - 1);
        cout << ans << "\n";
    }
    return 0;
}
"""
    # Disguised clone of sol_prefix (only comments & variable name changed -> similarity > 0.88!)
    sol_prefix_clone = r"""
#include <iostream>
#include <vector>
using namespace std;
// Fake clone: identical algorithm with a comment!
int main() {
    int n, q;
    if (!(cin >> n >> q)) return 0;
    vector<long long> pre(n + 1, 0);
    for (int i = 1; i <= n; ++i) {
        long long x;
        cin >> x;
        pre[i] = pre[i - 1] + x;
    }
    while (q--) {
        int l, r;
        cin >> l >> r;
        cout << (pre[r] - pre[l - 1]) << "\n";
    }
    return 0;
}
"""

    good_six = {
        "problem_breakdown": "给定长度为 N 的序列与 Q 次区间和查询，每次快速输出闭区间 [L, R] 之和。",
        "brute_force_bottleneck": "每次暴力遍历 [L, R] 累加耗时 O(NQ)，当 N, Q 达到 10^5 时会超时。",
        "core_insight_walkthrough": "预处理前缀和或使用树状数组维护前缀累加值，单次查询降至 O(1) 或 O(log N)。",
        "pitfalls": ["总和可能超过 32 位 int，必须使用 long long", "注意左端点是 L-1 而非 L"],
        "annotated_code_notes": "读入时同步维护累加结构，查询直接做差分相减。",
        "pattern_mantra": "静态区间和用前缀，动态单点改上树状数组。",
    }
    good_md = (
        "## 题目描述\n给定一个长度为 $N$ 的整数数组和 $Q$ 次询问，每次给出闭区间 $[L, R]$，请计算区间内所有元素的和。\n\n"
        "## 输入格式\n第一行输入两个正整数 $N, Q$。第二行输入 $N$ 个整数。接下来 $Q$ 行每行输入两个整数 $L, R$。\n\n"
        "## 输出格式\n输出共 $Q$ 行，每行一个整数表示对应区间的元素和。\n\n"
        "## 数据范围\nSubtask 1 (40分)：$1 \\le N, Q \\le 100$；Subtask 2 (60分)：$1 \\le N, Q \\le 5000$，$|a_i| \\le 10^9$。"
    )
    good_samples = [
        {"input": "4 2\n1 2 3 4\n1 3\n2 4\n", "output": "6\n9\n"},
        {"input": "3 1\n10 -5 7\n1 3\n", "output": "12\n"},
    ]
    good_gen = (
        "import random, sys\n"
        "seed = int(sys.argv[1])\n"
        "rng = random.Random(seed)\n"
        "n = 20 if seed <= 4 else 300\n"
        "q = 10 if seed <= 4 else 50\n"
        "print(n, q)\n"
        "print(' '.join(str(rng.randint(-1000000, 1000000)) for _ in range(n)))\n"
        "for _ in range(q):\n"
        "    l = rng.randint(1, n)\n"
        "    r = rng.randint(l, n)\n"
        "    print(l, r)\n"
    )
    huge_gen = (
        "import random, sys\n"
        "rng = random.Random(int(sys.argv[1]))\n"
        "n = 35000\n"
        "print(n, 1)\n"
        "print(' '.join(str(rng.randint(100000, 999999)) for _ in range(n)))\n"
        "print(1, n)\n"
    )

    good_item = {
        "pid": "V7GATE_OK",
        "slug": "v7-gate-range-sum-ok",
        "title": "区间和动态与静态双解",
        "content_md": good_md,
        "samples": good_samples,
        "testdata_generator": good_gen,
        "subtasks": [
            {"id": 1, "score": 40, "type": "min", "cases": [{"seed": 1}, {"seed": 2}, {"seed": 3}, {"seed": 4}]},
            {"id": 2, "score": 60, "type": "min", "cases": [{"seed": i} for i in range(5, 11)]},
        ],
        "solutions": [
            {"approach_name": "部分分：直接暴力累加", "expected_verdict": "partial", "expected_subtasks": [1], "std_code": sol_brute, "six_part_analysis": good_six},
            {"approach_name": "正解一：一维前缀和", "expected_verdict": "AC", "std_code": sol_prefix, "six_part_analysis": good_six},
            {"approach_name": "正解二：树状数组 BIT", "expected_verdict": "AC", "std_code": sol_bit, "six_part_analysis": good_six},
        ],
    }

    clone_item = {
        **good_item,
        "pid": "V7GATE_CLONE",
        "slug": "v7-gate-clone-reject",
        "solutions": [
            {"approach_name": "部分分：暴力", "expected_verdict": "partial", "expected_subtasks": [1], "std_code": sol_brute, "six_part_analysis": good_six},
            {"approach_name": "解法一：前缀和", "expected_verdict": "AC", "std_code": sol_prefix, "six_part_analysis": good_six},
            {"approach_name": "解法二：换皮前缀和", "expected_verdict": "AC", "std_code": sol_prefix_clone, "six_part_analysis": good_six},
        ],
    }

    wa_item = {
        **good_item,
        "pid": "V7GATE_WA",
        "slug": "v7-gate-wa-reject",
        "solutions": [
            {"approach_name": "部分分：暴力", "expected_verdict": "partial", "expected_subtasks": [1], "std_code": sol_brute, "six_part_analysis": good_six},
            {"approach_name": "正解一：前缀和", "expected_verdict": "AC", "std_code": sol_prefix, "six_part_analysis": good_six},
            {"approach_name": "错解：WA 标程", "expected_verdict": "AC", "std_code": _CPP_WA, "six_part_analysis": good_six},
        ],
    }

    huge_item = {
        **good_item,
        "pid": "V7GATE_HUGE",
        "slug": "v7-gate-huge-reject",
        "testdata_generator": huge_gen,
        "subtasks": None,
        "case_count": 10,
    }

    zip_out = tmp_path / "verified_zips"
    rep = verify_coding_batch(
        [good_item, clone_item, wa_item, huge_item],
        workers=2,
        zip_out_dir=zip_out,
    )
    assert rep["ok"] is False
    assert rep["summary"]["passed"] == 1
    assert rep["summary"]["failed"] == 3
    assert rep["passed_items"][0]["pid"] == "V7GATE_OK"
    assert rep["passed_items"][0]["case_count"] == 10
    assert (zip_out / "v7-gate-range-sum-ok" / "testdata.zip").exists()

    fail_by_pid = {r["pid"]: r for r in rep["failed_items"]}
    assert "clone" in " ".join(fail_by_pid["V7GATE_CLONE"]["errors"]).lower()
    assert fail_by_pid["V7GATE_WA"]["stage"] == "judge_cross_check"
    assert fail_by_pid["V7GATE_HUGE"]["stage"] == "zip_size_cap"


def test_v7_verify_coding_batch_zero_dependency_stdlib_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure scripts/v7_verify_coding_batch.py works under bare system Python (-S) with no PyYAML/SQLAlchemy."""
    import subprocess
    import sys

    import v7_verify_coding_batch as gate_mod
    import yaml

    repo_root = Path(__file__).resolve().parents[3]
    script = repo_root / "scripts" / "v7_verify_coding_batch.py"

    # 1. Bare system Python (-S: skip site-packages completely) must run `--help` cleanly
    proc = subprocess.run(
        [sys.executable, "-S", str(script), "--help"],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert proc.returncode == 0, f"bare python -S --help failed: {proc.stderr}"
    assert "V7 Stage 3 Dual-Agent Coding Batch Hard Gate" in proc.stdout

    # 2. Pure-stdlib `_dump_config_yaml` fallback (`yaml = None`) emits valid Hydro config.yaml
    sample_subtasks = [
        {"id": 1, "type": "min", "score": 40, "cases": [{"input": "1.in", "output": "1.out"}]},
        {"id": 2, "type": "min", "score": 60, "cases": [{"input": "2.in", "output": "2.out"}]},
    ]
    monkeypatch.setattr(gate_mod, "yaml", None)
    dumped = gate_mod._dump_config_yaml(1000, 256, sample_subtasks)
    parsed = yaml.safe_load(dumped)
    assert parsed == {
        "type": "default",
        "time": "1000ms",
        "memory": "256m",
        "subtasks": sample_subtasks,
    }

    # 3. `_safe_temp_dir` retries transient Windows WinError 5/PermissionError and falls back to ignore_errors
    real_rmtree = gate_mod.shutil.rmtree
    calls: list[tuple[str, bool]] = []

    def _flaky_rmtree(path: str | Path, ignore_errors: bool = False, **kwargs: object) -> None:
        calls.append((str(path), bool(ignore_errors)))
        if not ignore_errors:
            raise PermissionError(13, "Access is denied (WinError 5)")
        real_rmtree(path, ignore_errors=True)

    monkeypatch.setattr(gate_mod.shutil, "rmtree", _flaky_rmtree)
    monkeypatch.setattr(gate_mod.time, "sleep", lambda _s: None)
    with gate_mod._safe_temp_dir(prefix="v7_winerr5_") as td:
        (td / "dummy.exe").write_bytes(b"MZ")
        created_path = str(td)
    # 4 retry attempts + 1 final ignore_errors=True fallback -> zero exception raised
    assert len(calls) == 5
    assert calls[-1] == (created_path, True)
    assert not Path(created_path).exists()


@pytest.mark.asyncio
async def test_v7_enrich_solutions_replace_unverified_clears_needs_fix(
    client: httpx.AsyncClient, tmp_path: Path
) -> None:
    """Verify `--replace-unverified` purges stale is_verified=False solutions only when new solutions pass real judge."""
    td_root = tmp_path / "testdata_replace"
    p_dir = td_root / "v7-needs-fix-replace"
    _write_subtask_testdata_dir(p_dir)

    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        p1_node = (
            await db.execute(
                select(KnowledgeNode)
                .where(KnowledgeNode.tenant_id == tenant.id, KnowledgeNode.is_canonical.is_(True))
                .order_by(KnowledgeNode.phase.asc())
                .limit(1)
            )
        ).scalar_one()

        prob = Problem(
            tenant_id=tenant.id,
            track_id=p1_node.track_id,
            node_id=p1_node.id,
            slug="v7-needs-fix-replace",
            pid="V7FIX01",
            title="V7 坏标程替换测试",
            competition="oi",
            kind="oi_code",
            difficulty=2,
            difficulty_rating=1050,
            testdata_path=str(p_dir),
            audit_status="needs_fix",
            audit_notes="WA on c1",
            eval_spec={"std_code": _CPP_WA},
            samples=[{"input": "1 2\n", "output": "3\n"}],
            content_md="给定两数输出和。",
        )
        db.add(prob)
        await db.flush()
        db.add(
            ProblemSolution(
                tenant_id=tenant.id,
                problem_id=prob.id,
                approach_name="旧坏标程",
                std_code=_CPP_WA,
                is_verified=False,
                sort_order=0,
            )
        )
        await db.commit()

        # 1. If replacement fails judge -> MUST reject and keep stale solution untouched!
        r_fail = await run_import_batch(
            db,
            mode="enrich-solutions",
            testdata_dir=td_root,
            workers=1,
            replace_unverified=True,
            items=[
                {
                    "pid": "V7FIX01",
                    "solutions": [{"approach_name": "仍错解", "std_code": _CPP_WA}],
                }
            ],
        )
        assert r_fail["accepted_count"] == 0
        assert r_fail["rejected_count"] == 1
        p_still = (
            await db.execute(
                select(Problem)
                .options(selectinload(Problem.solutions))
                .where(Problem.id == prob.id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        assert p_still.audit_status == "needs_fix"
        assert len(p_still.solutions) == 1
        assert p_still.solutions[0].approach_name == "旧坏标程"

        # 2. When new verified solutions pass 100% AC -> purges stale is_verified=False & flips to verified!
        r_ok = await run_import_batch(
            db,
            mode="enrich-solutions",
            testdata_dir=td_root,
            workers=1,
            replace_unverified=True,
            items=[
                {
                    "pid": "V7FIX01",
                    "solutions": [
                        {
                            "approach_name": "解法一：暴力部分分",
                            "expected_verdict": "partial",
                            "expected_subtasks": [1],
                            "std_code": _CPP_A_PLUS_B_PARTIAL,
                            "six_part_analysis": {"problem_breakdown": "32位整数"},
                        },
                        {
                            "approach_name": "解法二：64位满分正解",
                            "expected_verdict": "AC",
                            "std_code": _CPP_A_PLUS_B_AC,
                            "six_part_analysis": {"problem_breakdown": "使用 long long"},
                        },
                    ],
                }
            ],
        )
        assert r_ok["accepted_count"] == 1
        assert r_ok["rejected_count"] == 0
        assert r_ok["total_replaced_unverified"] == 1
        assert r_ok["accepted"][0]["replaced_unverified_count"] == 1

        p_fixed = (
            await db.execute(
                select(Problem)
                .options(selectinload(Problem.solutions))
                .where(Problem.id == prob.id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        assert p_fixed.audit_status == "verified"
        assert p_fixed.audit_notes == "已由 V7 双代理修复坏标程并真机全点 AC 验真"
        assert p_fixed.eval_spec.get("std_code") == _CPP_A_PLUS_B_AC
        assert len(p_fixed.solutions) == 2
        assert all(s.is_verified for s in p_fixed.solutions)
        assert all(s.approach_name != "旧坏标程" for s in p_fixed.solutions)


@pytest.mark.asyncio
async def test_v7_repair_dirty_out_consensus_float_and_spj_checker(
    client: httpx.AsyncClient, tmp_path: Path
) -> None:
    """Verify `--repair-dirty-out` strict consensus guards, orphan cleanup, backup, `rcmp6`, and C++17 SPJ."""
    import os

    from v7_audit_existing_problems import check_output_match, resolve_checker_spec

    assert check_output_match("1.66666667", "1.6666666667", "rcmp6") is True
    assert check_output_match("1.66", "1.67", "rcmp6") is False
    assert check_output_match("yes", "YES", "yesno") is True

    td_root = tmp_path / "td_repair"
    bak_root = tmp_path / "dirty_bak"

    # --- Case 1: Deterministic dirty `.out` (HARDLINKED to another problem!) + orphan `15.out` ---
    d_other = td_root / "v7-other-prob-shared-blob"
    d_other.mkdir(parents=True, exist_ok=True)
    shared_blob = d_other / "1.out"
    shared_blob.write_text("5\n", encoding="utf-8")

    d_det = td_root / "v7-dirty-det"
    d_det.mkdir(parents=True, exist_ok=True)
    (d_det / "1.in").write_text("2 3\n", encoding="utf-8")
    os.link(shared_blob, d_det / "1.out")  # Hardlinked to shared_blob!
    (d_det / "2.in").write_text("10 20\n", encoding="utf-8")
    os.link(shared_blob, d_det / "2.out")  # DIRTY hardlink copy of shared_blob (nlink == 3)!
    (d_det / "15.out").write_text("999\n", encoding="utf-8")  # ORPHAN .out with no 15.in!
    assert (d_det / "2.out").stat().st_nlink == 3
    orig_shared_ino = shared_blob.stat().st_ino

    sol_ab_alt = r"""
#include <iostream>
#include <numeric>
#include <vector>
using namespace std;
int main() {
    vector<long long> v(2);
    if (cin >> v[0] >> v[1]) {
        long long total = accumulate(v.begin(), v.end(), 0LL);
        cout << total << "\n";
    }
    return 0;
}
"""
    sol_ab_wrong_on_2 = r"""
#include <iostream>
using namespace std;
int main() {
    long long a, b;
    if (cin >> a >> b) {
        cout << (a == 2 ? a + b : a + b + 1) << "\n";
    }
    return 0;
}
"""

    # --- Case 2: Float tolerance (`rcmp6`) + dirty `.out` ---
    d_flt = td_root / "v7-dirty-float"
    d_flt.mkdir(parents=True, exist_ok=True)
    (d_flt / "1.in").write_text("5 3\n", encoding="utf-8")
    (d_flt / "1.out").write_text("99.000000\n", encoding="utf-8")  # DIRTY!

    sol_flt_1 = r"""
#include <iomanip>
#include <iostream>
using namespace std;
int main() {
    double a, b;
    if (cin >> a >> b) cout << fixed << setprecision(8) << (a / b) << "\n";
    return 0;
}
"""
    sol_flt_2 = r"""
#include <cstdio>
int main() {
    long double a, b;
    if (scanf("%Lf%Lf", &a, &b) == 2) printf("%.10Lf\n", a / b);
    return 0;
}
"""

    # --- Case 3: Custom C++17 SPJ (`checker.cpp`) + dirty `.out` ---
    d_spj = td_root / "v7-dirty-spj"
    d_spj.mkdir(parents=True, exist_ok=True)
    (d_spj / "1.in").write_text("10\n", encoding="utf-8")
    (d_spj / "1.out").write_text("99 99\n", encoding="utf-8")  # DIRTY!

    # SPJ: accepts any two positive integers x, y with x + y == n
    spj_checker = r"""
#include <fstream>
#include <iostream>
using namespace std;
int main(int argc, char** argv) {
    if (argc < 4) return 2;
    ifstream fin(argv[1]), fout(argv[2]);
    long long n, x, y;
    if (!(fin >> n)) return 2;
    if (!(fout >> x >> y)) return 1;
    if (x >= 1 && y >= 1 && x + y == n) return 0;
    return 1;
}
"""
    sol_spj_1 = r"""
#include <iostream>
using namespace std;
int main() {
    long long n;
    if (cin >> n) cout << 1 << " " << (n - 1) << "\n";
    return 0;
}
"""
    sol_spj_2 = r"""
#include <iostream>
#include <vector>
using namespace std;
int main() {
    long long n;
    if (cin >> n) {
        long long half = n / 2;
        vector<long long> ans = {half, n - half};
        cout << ans[0] << " " << ans[1] << "\n";
    }
    return 0;
}
"""

    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        node = (
            await db.execute(
                select(KnowledgeNode)
                .where(KnowledgeNode.tenant_id == tenant.id, KnowledgeNode.is_canonical.is_(True))
                .limit(1)
            )
        ).scalar_one()

        p_det = Problem(
            tenant_id=tenant.id,
            track_id=node.track_id,
            node_id=node.id,
            slug="v7-dirty-det",
            pid="V7DET01",
            title="V7 脏输出共识修复测试",
            competition="oi",
            kind="oi_code",
            difficulty=1,
            difficulty_rating=900,
            testdata_path=str(d_det),
            audit_status="needs_fix",
            samples=[{"input": "2 3\n", "output": "5\n"}],
            content_md="输出 A+B。",
        )
        p_flt = Problem(
            tenant_id=tenant.id,
            track_id=node.track_id,
            node_id=node.id,
            slug="v7-dirty-float",
            pid="V7FLT01",
            title="V7 浮点容差测试",
            competition="oi",
            kind="oi_code",
            difficulty=1,
            difficulty_rating=950,
            testdata_path=str(d_flt),
            audit_status="needs_fix",
            samples=[{"input": "5 3\n", "output": "1.66666667\n"}],
            content_md="输出 A/B，误差 1e-6。",
        )
        p_spj = Problem(
            tenant_id=tenant.id,
            track_id=node.track_id,
            node_id=node.id,
            slug="v7-dirty-spj",
            pid="V7SPJ01",
            title="V7 自定义 SPJ 测试",
            competition="oi",
            kind="oi_code",
            difficulty=1,
            difficulty_rating=1000,
            testdata_path=str(d_spj),
            audit_status="needs_fix",
            samples=[{"input": "10\n", "output": "3 7\n"}],
            content_md="输出任意两正整数和为 n。",
        )
        db.add_all([p_det, p_flt, p_spj])
        await db.commit()

        # Guard A: Reject when 2 solutions disagree on 2.in -> MUST NOT modify 2.out or delete 15.out!
        r_disagree = await run_import_batch(
            db,
            mode="enrich-solutions",
            testdata_dir=td_root,
            workers=1,
            replace_unverified=True,
            repair_dirty_out=True,
            backup_dir=bak_root,
            items=[
                {
                    "pid": "V7DET01",
                    "solutions": [
                        {"approach_name": "解1", "std_code": _CPP_A_PLUS_B_AC},
                        {"approach_name": "解2(在2.in错)", "std_code": sol_ab_wrong_on_2},
                    ],
                }
            ],
        )
        assert r_disagree["accepted_count"] == 0
        assert r_disagree["rejected_count"] == 1
        assert "consensus mismatch" in r_disagree["rejected"][0]["reason"].lower()
        assert (d_det / "2.out").read_text(encoding="utf-8").strip() == "5"
        assert (d_det / "15.out").exists()

        # Guard B: Reject when only 1 full-AC solution supplied
        r_one = await run_import_batch(
            db,
            mode="enrich-solutions",
            testdata_dir=td_root,
            workers=1,
            replace_unverified=True,
            repair_dirty_out=True,
            backup_dir=bak_root,
            items=[{"pid": "V7DET01", "solutions": [{"approach_name": "仅1解", "std_code": _CPP_A_PLUS_B_AC}]}],
        )
        assert r_one["accepted_count"] == 0 and ">= 2" in r_one["rejected"][0]["reason"]

        # Success: All 3 buckets (det consensus + orphan prune, float rcmp6, SPJ checker.cpp) pass!
        r_all = await run_import_batch(
            db,
            mode="enrich-solutions",
            testdata_dir=td_root,
            workers=1,
            replace_unverified=True,
            repair_dirty_out=True,
            backup_dir=bak_root,
            items=[
                {
                    "pid": "V7DET01",
                    "solutions": [
                        {"approach_name": "解一：直接相加", "std_code": _CPP_A_PLUS_B_AC},
                        {"approach_name": "解二：accumulate", "std_code": sol_ab_alt},
                    ],
                },
                {
                    "pid": "V7FLT01",
                    "checker_type": "rcmp6",
                    "solutions": [
                        {"approach_name": "解一：double", "std_code": sol_flt_1},
                        {"approach_name": "解二：long double", "std_code": sol_flt_2},
                    ],
                },
                {
                    "pid": "V7SPJ01",
                    "checker_type": "testlib",
                    "checker_cpp": spj_checker,
                    "solutions": [
                        {"approach_name": "解一：1 与 n-1", "std_code": sol_spj_1},
                        {"approach_name": "解二：对半拆分", "std_code": sol_spj_2},
                    ],
                },
            ],
        )
        assert r_all["accepted_count"] == 3, f"Unexpected rejections: {r_all['rejected']}"
        assert r_all["rejected_count"] == 0
        assert r_all["total_removed_orphans"] == 1

        # Verify dirty 2.out repaired to "30" on a NEW inode (nlink=1), NEVER mutating shared_blob!
        assert (d_det / "2.out").read_text(encoding="utf-8").strip() == "30"
        assert (d_det / "2.out").stat().st_nlink == 1
        assert (d_det / "2.out").stat().st_ino != orig_shared_ino
        assert (d_det / "1.out").read_text(encoding="utf-8").strip() == "5"
        assert (d_det / "1.out").stat().st_nlink == 1
        assert shared_blob.read_text(encoding="utf-8").strip() == "5"
        assert shared_blob.stat().st_ino == orig_shared_ino
        assert not (d_det / "15.out").exists()
        assert (bak_root / "v7-dirty-det" / "2.out").read_text(encoding="utf-8").strip() == "5"
        assert (bak_root / "v7-dirty-det" / "15.out").read_text(encoding="utf-8").strip() == "999"

        # Verify rcmp6 & testlib checker persisted on disk & in DB and resolved cleanly by auditor
        ct_flt, cc_flt = resolve_checker_spec(testdata_path=str(d_flt), config_yaml=None, testdata_root=td_root)
        assert ct_flt == "rcmp6" and cc_flt is None
        ct_spj, cc_spj = resolve_checker_spec(testdata_path=str(d_spj), config_yaml=None, testdata_root=td_root)
        assert ct_spj == "testlib" and cc_spj is not None and "ifstream" in cc_spj

        p_spj_db = (
            await db.execute(select(Problem).where(Problem.id == p_spj.id).execution_options(populate_existing=True))
        ).scalar_one()
        assert p_spj_db.audit_status == "verified"
        assert "checker_type: testlib" in (p_spj_db.config_yaml or "")


def test_v7_importer_source_meta_and_series_normalization() -> None:
    """Verify v7_import_verified_batch preserves clean source_meta and blocks internal handle/IP leaks."""
    from app.services.problem_sources import build_source_meta_from_item, resolve_problem_source
    from v7_import_verified_batch import _resolve_import_source_series

    at_item = {
        "pid": "AT_ARC143_B",
        "source": "atcoder",
        "sub_source": "atcoder_arc",
        "source_uid": "atcoder:arc143_b",
        "url": "https://atcoder.jp/contests/arc143/tasks/arc143_b",
    }
    assert _resolve_import_source_series(at_item, "AT_ARC143_B", default="original") == "atcoder"
    at_meta = build_source_meta_from_item(at_item)
    assert at_meta == {
        "source": "atcoder",
        "sub_source": "atcoder_arc",
        "source_uid": "ARC143_B",
        "source_url": "https://atcoder.jp/contests/arc143/tasks/arc143_b",
    }
    resolved_at = resolve_problem_source(
        source_series="atcoder",
        pid="AT_ARC143_B",
        eval_spec={"source_meta": at_meta},
    )
    assert resolved_at["source_key"] == "atcoder"
    assert resolved_at["source_label"] == "AtCoder"
    assert resolved_at["source_uid"] == "ARC143_B"
    assert resolved_at["source_url"] == "https://atcoder.jp/contests/arc143/tasks/arc143_b"

    leg_item = {
        "pid": "LEG_TR118",
        "source": "cses_classic",
        "source_series": "cses_classic",
        "sub_source": "legacy_ybt_classic",
        "source_uid": "leg:truing:ybttg:TR118",
        "url": "http://198.51.100.10/problem/TR118",
    }
    assert _resolve_import_source_series(leg_item, "LEG_TR118", default="original") == "legacy_bank"
    leg_meta = build_source_meta_from_item(leg_item)
    assert "source_uid" not in leg_meta
    assert "source_url" not in leg_meta

    leg_gesp = {
        "pid": "LEG_GESP310",
        "source": "ccf_icpc",
        "sub_source": "legacy_gesp",
        "source_uid": "leg:truing:GESP:GESP310",
    }
    assert _resolve_import_source_series(leg_gesp, "LEG_GESP310", default="original") == "ccf_gesp"
    assert build_source_meta_from_item(leg_gesp)["source_uid"] == "GESP310"
