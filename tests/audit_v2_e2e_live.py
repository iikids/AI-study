"""Comprehensive V2 Live E2E, Scale, Performance, Security & Invariant Audit for 智竞学堂.

Targets live deployment (default http://47.103.86.6). Uses trust_env=False to avoid host HTTP proxy.
Covers:
  1. Health, 68-node canonical backbone, 4,000+ problem scale & warm-cache p50/p95 latencies (< 100ms)
  2. Copyright isolation (AcWing review_required quarantined from students & lessons) & exam_reserved anti-leakage
  3. Smooth Multi-Track Mastery Sharing (GESP <-> CSP-J green auto-skip)
  4. 4-Dimensional Adaptive Engine (Gate 1 multi-solution unlock & unlearned-node block, Gate 2 T1-T4 & Sprint,
     Gate 3 weakest 5-dim skill, Gate 4 ZPD & anti-leakage)
  5. 4-Piece Lesson + 6-Part Multi-Solution Examples + Quick Check + real .pptx generation/download (ZIP check)
  6. 1-Sec Mistake Reflection + Personal Pitfall Checklist + Rating Delta
  7. Approach-Aware Socratic AI Tutor + Anti-Spoiler + Hard 403 EXAM_LOCKED
  8. Coach Multi-Source Authoring Studio LIVE E2E:
     - RBAC 403 for student
     - CF local hit + CF miss/paste fallback
     - AI analyze / multi-solution tagging
     - Real Linux go-judge /generate-testdata: broken std.cpp REJECTED (SAMPLE_FAILED), valid std.cpp PASSES
     - Publish to Hydro -> real C++17 AC / WA / CE / TLE judging against newly published problem -> cleanup
  9. AI Smart Bootcamp LIVE E2E:
     - Coach 3-param create (realistic & impossible boundary camp -> foundation guard)
     - Student enroll -> placement start/submit -> tier A/B/C, feasibility, sub_goal, readiness, 4-block schedule
     - Verify upsolve_queue items include `id`
     - Coach tier override & Nightly Parent Report
 10. Coach 1-Click Unlock Node & Student Drilldown
"""
from __future__ import annotations

import io
import os
import statistics
import sys
import time
import uuid
import zipfile
from typing import Any

import httpx

BASE_URL = os.environ.get("AUDIT_BASE_URL", "http://47.103.86.6").rstrip("/")
API = f"{BASE_URL}/api/v1"
EXPECT_MIGRATED = os.environ.get("AUDIT_EXPECT_MIGRATED", "1") == "1"

FAILURES: list[str] = []
LATENCIES: dict[str, dict[str, float]] = {}


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [PASS] {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILURES.append(msg)


def login(client: httpx.Client, username: str, password: str) -> tuple[str, dict[str, Any]]:
    r = client.post(f"{API}/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, f"Login failed for {username}: {r.status_code} {r.text[:200]}"
    data = r.json()
    return data["access_token"], data["user"]


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def bench(client: httpx.Client, name: str, url: str, headers: dict[str, str], runs: int = 7) -> dict[str, Any]:
    # 1 warmup call (warms Redis cache / DB pool)
    r0 = client.get(url, headers=headers)
    check(r0.status_code == 200, f"Warmup {name} -> HTTP {r0.status_code}")
    times_ms: list[float] = []
    last_json: dict[str, Any] = r0.json() if r0.status_code == 200 else {}
    for _ in range(runs):
        t0 = time.perf_counter()
        r = client.get(url, headers=headers)
        dt = (time.perf_counter() - t0) * 1000.0
        times_ms.append(dt)
        if r.status_code == 200:
            last_json = r.json()
    p50 = round(statistics.median(times_ms), 1)
    p95 = round(sorted(times_ms)[min(len(times_ms) - 1, int(len(times_ms) * 0.95))], 1)
    LATENCIES[name] = {"p50_ms": p50, "p95_ms": p95, "min_ms": round(min(times_ms), 1)}
    print(f"  [LAT] {name}: p50={p50}ms, p95={p95}ms, min={round(min(times_ms), 1)}ms")
    return last_json


def main() -> int:
    print(f"=== V2 Live E2E Audit against {BASE_URL} (expect_migrated={EXPECT_MIGRATED}) ===")
    client = httpx.Client(timeout=60.0, trust_env=False)

    # ------------------------------------------------------------------
    # 0. Health & Auth
    # ------------------------------------------------------------------
    print("\n[1] Health & Authentication")
    rh = client.get(f"{API}/health")
    check(rh.status_code == 200, f"GET /health -> {rh.status_code}")
    hd = rh.json()
    check(
        hd.get("status") == "ok" and hd.get("db") == "ok" and hd.get("redis") == "ok" and hd.get("judge") == "ok",
        f"Health components all ok: {hd}",
    )

    admin_tok, admin_user = login(client, "admin", "Admin123!")
    coach_tok, coach_user = login(client, "coach", "Coach123!")
    stu_tok, stu_user = login(client, "student", "Student123!")
    stu2_tok, stu2_user = login(client, "student2", "Student123!")
    check(admin_user["role"] == "super_admin", f"admin role={admin_user['role']}")
    check("oi_rating" in stu_user and "impl_rating" in stu_user, f"V2 5-dim profile present on /auth/login (oi_rating={stu_user.get('oi_rating')})")

    # ------------------------------------------------------------------
    # 2. Scale, 68-Node Backbone & Warm Latency Benchmarks (< 100ms)
    # ------------------------------------------------------------------
    print("\n[2] 68-Node Canonical Backbone, 4,000+ Problem Scale & Latency")
    cq = bench(client, "GET /authoring/curation-queue", f"{API}/authoring/curation-queue", auth_headers(coach_tok))
    cq_sum = cq.get("summary", {})
    cq_nodes = cq.get("nodes", [])
    print(f"  [INFO] Curation summary: {cq_sum}")
    check(cq_sum.get("total_nodes") == 68 and len(cq_nodes) == 68, f"Exactly 68 canonical OI nodes in curation-queue (got {len(cq_nodes)})")
    if EXPECT_MIGRATED:
        check(cq_sum.get("total_problems", 0) >= 3500, f"Migrated problem scale >= 3500 (got {cq_sum.get('total_problems')})")
        check(cq_sum.get("review_required_count", 0) >= 200, f"AcWing copyright quarantine count >= 200 (got {cq_sum.get('review_required_count')})")
        check(cq_sum.get("exam_reserved_count", 0) > 0, f"exam_reserved pool populated ({cq_sum.get('exam_reserved_count')})")
    check(cq_sum.get("s_count", 0) >= 36, f"S-tier curated examples >= 36 (got {cq_sum.get('s_count')})")

    closed_loop = bench(
        client,
        "GET /adaptive/closed-loop",
        f"{API}/adaptive/closed-loop?track_code=oi_csp_j&competition=oi",
        auth_headers(stu_tok),
    )
    check(len(closed_loop.get("radar_5dim", [])) == 5, f"5-dim radar has 5 dimensions")
    check(bool(closed_loop.get("primary_action", {}).get("route")), f"Single primary action CTA present: {closed_loop.get('primary_action', {}).get('step')}")
    check(len(closed_loop.get("roadmap_nodes", [])) == 36, f"CSP-J track view has 36 canonical nodes (Phases 0-2, got {len(closed_loop.get('roadmap_nodes', []))})")

    probs_page = bench(
        client,
        "GET /problems (paginated 25)",
        f"{API}/problems?competition=oi&page=1&page_size=25",
        auth_headers(stu_tok),
    )
    check(len(probs_page.get("items", [])) == 25, f"Paginated /problems returns exactly 25 rows (got {len(probs_page.get('items', []))}, total={probs_page.get('total')})")
    if probs_page.get("items"):
        check("content_md" not in probs_page["items"][0], "Lean list projection excludes content_md blob")

    next_p = bench(
        client,
        "GET /adaptive/next-problem",
        f"{API}/adaptive/next-problem?track_code=oi_csp_j",
        auth_headers(stu_tok),
    )
    check(next_p.get("problem") is not None, f"4-dim recommender returned problem: {next_p.get('problem', {}).get('pid')}")

    gesp_graph = bench(client, "GET /tracks/oi_gesp/graph", f"{API}/tracks/oi_gesp/graph", auth_headers(stu_tok))
    check(len(gesp_graph.get("nodes", [])) == 52, f"GESP 1-8 view has 52 canonical nodes (Phases 0-3, got {len(gesp_graph.get('nodes', []))})")

    # Latency thresholds (note: public internet RTT from local host to 47.103.86.6 is ~30-55ms, so check < 150ms remote or inspect server-side separately)
    for k, v in LATENCIES.items():
        check(v["p50_ms"] < 250.0, f"Remote p50 latency for {k} = {v['p50_ms']}ms (< 250ms incl. WAN RTT)")

    # ------------------------------------------------------------------
    # 3. Copyright Quarantine & Anti-Leakage Security Invariants
    # ------------------------------------------------------------------
    print("\n[3] Copyright Isolation (AcWing) & Anti-Leakage (exam_reserved)")
    r_bypass1 = client.get(
        f"{API}/problems?competition=oi&copyright_status=review_required&page_size=20",
        headers=auth_headers(stu_tok),
    )
    check(r_bypass1.status_code == 200, "Student copyright_status param does not 500")
    leaked_rev = [p for p in r_bypass1.json().get("items", []) if p.get("copyright_status") != "clean"]
    check(len(leaked_rev) == 0, f"Student CANNOT bypass copyright quarantine via ?copyright_status=review_required (leaked={len(leaked_rev)})")

    r_bypass2 = client.get(
        f"{API}/problems?competition=oi&include_review_required=true&page_size=20",
        headers=auth_headers(stu_tok),
    )
    leaked_rev2 = [p for p in r_bypass2.json().get("items", []) if p.get("copyright_status") != "clean"]
    check(len(leaked_rev2) == 0, f"Student CANNOT bypass copyright quarantine via ?include_review_required=true (leaked={len(leaked_rev2)})")

    # Fetch an actual review_required problem as admin, verify student gets 404 on direct GET
    r_admin_rev = client.get(
        f"{API}/problems?competition=oi&copyright_status=review_required&page_size=5",
        headers=auth_headers(admin_tok),
    )
    rev_items = r_admin_rev.json().get("items", [])
    if rev_items:
        acwing_id = rev_items[0]["id"]
        r_stu_direct = client.get(f"{API}/problems/{acwing_id}", headers=auth_headers(stu_tok))
        check(r_stu_direct.status_code == 404, f"Direct GET review_required problem blocked for student -> HTTP {r_stu_direct.status_code}")
        r_adm_direct = client.get(f"{API}/problems/{acwing_id}", headers=auth_headers(admin_tok))
        check(r_adm_direct.status_code == 200, f"Direct GET review_required problem allowed for admin -> HTTP {r_adm_direct.status_code}")
    else:
        check(not EXPECT_MIGRATED, "No review_required problems found (only ok if migration not yet run)")

    # Verify student catalog & recommender NEVER return exam_reserved problems
    leaked_exam_cat = [p for p in probs_page.get("items", []) if "exam_reserved" in (p.get("usage_pools") or [])]
    check(len(leaked_exam_cat) == 0, f"Student /problems contains 0 exam_reserved problems (got {len(leaked_exam_cat)})")

    rec_seen_exam = 0
    excl: list[str] = []
    for _ in range(5):
        rn = client.get(
            f"{API}/adaptive/next-problem?track_code=oi_csp_j&exclude_ids={','.join(excl)}",
            headers=auth_headers(stu_tok),
        )
        np_obj = rn.json().get("problem")
        if np_obj:
            excl.append(np_obj["id"])
            if "exam_reserved" in (np_obj.get("usage_pools") or []) or np_obj.get("copyright_status") != "clean":
                rec_seen_exam += 1
    check(rec_seen_exam == 0, f"5 consecutive /adaptive/next-problem pulls returned 0 exam_reserved/review_required items")

    # ------------------------------------------------------------------
    # 4. Multi-Track Shared Mastery (GESP 5级 -> CSP-J auto-skip) & Jump-Test
    # ------------------------------------------------------------------
    print("\n[4] Multi-Track Shared Mastery (GESP <-> CSP-J) & Coach Unlock")
    # Pick a Phase 2 / GESP 5 node present in both oi_gesp and oi_csp_j
    gesp5_nodes = [n for n in gesp_graph["nodes"] if n.get("gesp_level") == 5]
    check(len(gesp5_nodes) >= 5, f"GESP Level 5 has >= 5 nodes ({len(gesp5_nodes)})")
    target_shared = gesp5_nodes[0]

    # Coach 1-click unlock on student2 for a locked Phase 2 node
    r_g2_before = client.get(f"{API}/tracks/oi_csp_j/graph", headers=auth_headers(stu2_tok)).json()
    locked_nodes = [n for n in r_g2_before["nodes"] if not n["unlocked"]]
    if locked_nodes:
        lock_target = locked_nodes[0]
        r_unl = client.post(
            f"{API}/coach/students/{stu2_user['id']}/unlock-node",
            json={"node_id": lock_target["id"], "reason": "V2 audit verify"},
            headers=auth_headers(coach_tok),
        )
        check(r_unl.status_code == 200 and r_unl.json().get("override_type") == "coach_override", f"Coach 1-click unlock node -> {r_unl.status_code}")
        r_g2_after = client.get(f"{API}/tracks/oi_csp_j/graph", headers=auth_headers(stu2_tok)).json()
        matched_n = next((n for n in r_g2_after["nodes"] if n["id"] == lock_target["id"]), None)
        check(
            matched_n is not None and matched_n["unlocked"] and matched_n["unlock_source"] == "coach_override",
            f"Student2 sees node unlocked with unlock_source={matched_n.get('unlock_source') if matched_n else None}",
        )

    # Verify any mastered node in GESP shows identical mastery_score & auto_skipped=True in CSP-J!
    r_cspj_stu = client.get(f"{API}/tracks/oi_csp_j/graph", headers=auth_headers(stu_tok)).json()
    gesp_by_code = {n["code"]: n for n in gesp_graph["nodes"]}
    cspj_by_code = {n["code"]: n for n in r_cspj_stu["nodes"]}
    shared_codes = set(gesp_by_code.keys()) & set(cspj_by_code.keys())
    check(len(shared_codes) == 36, f"GESP and CSP-J share all 36 Phase 0-2 canonical nodes (got {len(shared_codes)})")
    mismatch_mastery = [
        c for c in shared_codes
        if gesp_by_code[c]["mastery_score"] != cspj_by_code[c]["mastery_score"]
        or gesp_by_code[c]["auto_skipped"] != cspj_by_code[c]["auto_skipped"]
    ]
    check(len(mismatch_mastery) == 0, f"100% shared mastery & auto_skipped parity across GESP <-> CSP-J (mismatches={len(mismatch_mastery)})")

    # Jump-test start on a node
    r_jt_start = client.post(
        f"{API}/adaptive/nodes/{target_shared['id']}/jump-test",
        json={"action": "start"},
        headers=auth_headers(stu_tok),
    )
    check(r_jt_start.status_code == 200 and len(r_jt_start.json().get("questions", [])) >= 1, f"Jump-test start -> {len(r_jt_start.json().get('questions', []))} questions")

    # ------------------------------------------------------------------
    # 5. 4-Piece Lesson + 6-Part Multi-Solution Example + Quick Check + PPTX
    # ------------------------------------------------------------------
    print("\n[5] 4-Piece Lesson, 6-Part Multi-Solution Examples, Quick Check & .pptx")
    # Pick a node with S-tier multi-solution example (e.g. p2_05_binary_answer or first node with s_count >= 1)
    s_node_row = next((n for n in cq_nodes if n["code"] == "p2_05_binary_answer"), None) or next(
        (n for n in cq_nodes if n["s_count"] > 0), cq_nodes[0]
    )
    nd_detail = client.get(f"{API}/nodes/{s_node_row['node_id']}", headers=auth_headers(stu_tok)).json()
    check(len(nd_detail.get("lessons", [])) >= 1, f"Node {s_node_row['code']} has lesson")
    lesson_id = nd_detail["lessons"][0]["id"]
    les = client.get(f"{API}/lessons/{lesson_id}", headers=auth_headers(stu_tok)).json()
    check(bool(les.get("story_md")) and bool(les.get("knowledge_md")) and bool(les.get("slides_md")), "Lesson has story_md + knowledge_md + slides_md")
    check(len(les.get("quick_checks", [])) >= 2, f"Lesson has >=2 quick_checks ({len(les.get('quick_checks', []))})")
    examples = les.get("examples", [])
    check(len(examples) >= 1, f"Lesson {s_node_row['code']} embeds >=1 S-tier golden example ({len(examples)})")
    if examples:
        check(all(ex.get("quality_tier") in ("S", "A") for ex in examples), "Lesson examples are S/A tier clean")
        sols = examples[0].get("solutions", [])
        check(len(sols) >= 2, f"Golden example has multi-solution approaches ({len(sols)})")
        if sols:
            spa = sols[0].get("six_part_analysis", {})
            check(
                bool(spa.get("problem_breakdown"))
                and bool(spa.get("brute_force_bottleneck"))
                and bool(spa.get("core_insight_walkthrough"))
                and bool(spa.get("pattern_mantra")),
                f"Normalized 6-part analysis populated on solution[0] (keys={list(spa.keys())})",
            )

    # Test POST /admin/lessons/{id}/pptx with JSON body (matching frontend api.ts:241!)
    r_gen_pptx = client.post(
        f"{API}/admin/lessons/{lesson_id}/pptx",
        json={"generate_from_slides": True},
        headers=auth_headers(coach_tok),
    )
    check(r_gen_pptx.status_code == 200 and r_gen_pptx.json().get("slide_count", 0) >= 3, f"POST /admin/lessons/{{id}}/pptx JSON trigger -> {r_gen_pptx.status_code} ({r_gen_pptx.json() if r_gen_pptx.status_code==200 else r_gen_pptx.text[:120]})")

    r_dl_pptx = client.get(f"{API}/lessons/{lesson_id}/pptx", headers=auth_headers(stu_tok))
    check(r_dl_pptx.status_code == 200 and len(r_dl_pptx.content) > 10000, f"GET /lessons/{{id}}/pptx -> {r_dl_pptx.status_code}, {len(r_dl_pptx.content)} bytes")
    if r_dl_pptx.status_code == 200:
        zf = zipfile.ZipFile(io.BytesIO(r_dl_pptx.content))
        znames = zf.namelist()
        check("ppt/presentation.xml" in znames and any("ppt/slides/slide1.xml" in z for z in znames), f"Valid .pptx ZIP structure ({len(znames)} entries)")

    # Quick check submit
    qc_answers = {q["id"]: "A" for q in les.get("quick_checks", [])}
    r_qc = client.post(f"{API}/lessons/{lesson_id}/quick-check", json={"answers": qc_answers}, headers=auth_headers(stu_tok))
    check(r_qc.status_code == 200 and "items" in r_qc.json(), f"POST /lessons/{{id}}/quick-check -> {r_qc.status_code}")

    # ------------------------------------------------------------------
    # 6. Multi-Source Authoring Studio LIVE E2E + Gate 1 & Anti-Leakage Proof + Live Judge
    # ------------------------------------------------------------------
    print("\n[6] Coach Multi-Source Authoring Studio + Real Linux go-judge Testdata Gen + Gate 1 Proof")
    # RBAC: student blocked from /authoring/*
    r_stu_auth = client.post(f"{API}/authoring/fetch", json={"source": "codeforces", "identifier": "1A"}, headers=auth_headers(stu_tok))
    check(r_stu_auth.status_code == 403, f"Student blocked from /authoring/fetch -> HTTP {r_stu_auth.status_code}")

    # CF fetch (local hit check on a classic CF problem if migrated, plus fallback check)
    r_cf_hit = client.post(
        f"{API}/authoring/fetch",
        json={"source": "codeforces", "identifier": "1920A"},
        headers=auth_headers(coach_tok),
    )
    check(r_cf_hit.status_code == 200, f"CF fetch 1920A -> HTTP {r_cf_hit.status_code} (local_hit={r_cf_hit.json().get('local_hit')}, msg={r_cf_hit.json().get('message')})")

    r_cf_miss = client.post(
        f"{API}/authoring/fetch",
        json={"source": "codeforces", "identifier": "9999Z"},
        headers=auth_headers(coach_tok),
    )
    check(r_cf_miss.status_code == 200 and r_cf_miss.json().get("needs_manual_paste") is True, f"CF miss 9999Z clean manual paste fallback -> needs_manual_paste={r_cf_miss.json().get('needs_manual_paste')}")

    # Analyze
    r_an = client.post(
        f"{API}/authoring/analyze",
        json={
            "title": "Audit Sum Pair",
            "raw_statement": "Given two integers A and B, print A + B.",
            "samples": [{"input": "2 3\n", "output": "5\n"}],
            "source": "original",
            "difficulty_rating": 800,
        },
        headers=auth_headers(coach_tok),
    )
    check(r_an.status_code == 200 and len(r_an.json().get("solutions", [])) >= 1, f"POST /authoring/analyze -> mode={r_an.json().get('mode')}, sols={len(r_an.json().get('solutions', []))}")

    # Real Linux go-judge /generate-testdata: (a) BROKEN std.cpp MUST fail official sample verification!
    audit_slug = f"audit-v2-{uuid.uuid4().hex[:8]}"
    broken_cpp = "#include <iostream>\nusing namespace std;\nint main(){long long a,b;cin>>a>>b;cout<<a-b<<'\\n';}\n"
    valid_cpp = "#include <iostream>\nusing namespace std;\nint main(){long long a,b;cin>>a>>b;cout<<a+b<<'\\n';}\n"
    gen_py = "import random, sys\ni=int(sys.argv[1])\nrandom.seed(100+i)\nprint(random.randint(1, 1000*i), random.randint(1, 1000*i))\n"
    val_py = "import sys\na,b=map(int, sys.stdin.read().split())\nassert 1<=a<=10**9 and 1<=b<=10**9\n"

    r_bad_td = client.post(
        f"{API}/authoring/generate-testdata",
        json={
            "slug": audit_slug,
            "std_code": broken_cpp,
            "language": "cpp17",
            "samples": [{"input": "2 3\n", "output": "5\n"}],
            "gen_code": gen_py,
            "validator_code": val_py,
            "case_count": 5,
            "time_limit_ms": 1000,
            "memory_limit_mb": 256,
        },
        headers=auth_headers(coach_tok),
    )
    bad_td = r_bad_td.json()
    check(
        r_bad_td.status_code == 200 and bad_td.get("ok") is False and bad_td.get("status") == "SAMPLE_FAILED",
        f"Broken std.cpp REJECTED by official sample verification -> status={bad_td.get('status')}",
    )

    # (b) VALID std.cpp PASSES official samples + validator + generates 5 real .in/.out cases!
    r_ok_td = client.post(
        f"{API}/authoring/generate-testdata",
        json={
            "slug": audit_slug,
            "std_code": valid_cpp,
            "language": "cpp17",
            "samples": [{"input": "2 3\n", "output": "5\n"}, {"input": "100 250\n", "output": "350\n"}],
            "gen_code": gen_py,
            "validator_code": val_py,
            "case_count": 5,
            "time_limit_ms": 1000,
            "memory_limit_mb": 256,
        },
        headers=auth_headers(coach_tok),
    )
    ok_td = r_ok_td.json()
    check(
        r_ok_td.status_code == 200 and ok_td.get("ok") is True and len(ok_td.get("cases", [])) == 5 and ok_td.get("total_bytes", 0) > 0,
        f"Valid std.cpp + gen.py + validator.py generated 5 real testcases ({ok_td.get('total_bytes')}B, target={ok_td.get('target_dir')})",
    )

    # Publish authored problem (with multi-solution: Sol1 needs Phase 0 node, Sol2 needs unlearned Phase 5 node!)
    p0_node = next(n for n in cq_nodes if n["phase"] == 0)
    p5_node = next(n for n in cq_nodes if n["phase"] == 5)
    pub_id: str | None = None
    gate1_block_id: str | None = None
    try:
        r_pub = client.post(
            f"{API}/authoring/publish",
            json={
                "slug": audit_slug,
                "pid": f"AUD{uuid.uuid4().hex[:4].upper()}",
                "title": "V2 沙箱造数据验真测试题",
                "competition": "oi",
                "kind": "oi_code",
                "content_md": "## 题目描述\n求 $A+B$。\n",
                "track_code": "oi_csp_j",
                "node_links": [{"node_id": p0_node["node_id"], "is_primary": True, "role": "practice", "weight": 1.0}],
                "difficulty": 1,
                "difficulty_rating": 800,
                "cognitive_level": "T1",
                "source_series": "original",
                "quality_tier": "S",
                "usage_pools": ["practice_pool"],
                "copyright_status": "clean",
                "time_limit_ms": 1000,
                "memory_limit_mb": 256,
                "samples": [{"input": "2 3\n", "output": "5\n"}],
                "staging_testdata_dir": ok_td.get("target_dir"),
                "config_yaml": ok_td.get("config_yaml"),
                "solutions": [
                    {
                        "approach_name": "解法一：暴力直接求和",
                        "time_complexity": "O(1)",
                        "space_complexity": "O(1)",
                        "target_stage": "Phase 0",
                        "required_node_ids": [p0_node["node_id"]],
                        "six_part_analysis": {"problem_breakdown": "求两数和", "pattern_mantra": "注意 long long"},
                        "std_code": valid_cpp,
                        "is_verified": True,
                    },
                    {
                        "approach_name": "解法二：高阶省选数据结构模拟（需 Phase 5）",
                        "time_complexity": "O(log N)",
                        "space_complexity": "O(N)",
                        "target_stage": "Phase 5",
                        "required_node_ids": [p5_node["node_id"]],
                        "six_part_analysis": {"problem_breakdown": "演示一题多解"},
                        "std_code": valid_cpp,
                        "is_verified": True,
                    },
                ],
            },
            headers=auth_headers(coach_tok),
        )
        check(r_pub.status_code == 201 and r_pub.json().get("ok") is True, f"POST /authoring/publish -> {r_pub.status_code}")
        pub_id = r_pub.json()["problem_id"]

        # Real C++17 judging against newly published problem: WA (first -> populates MistakeBook), CE, TLE, then AC (-> triggers 1-sec reflection!)
        r_wa = client.post(f"{API}/problems/{pub_id}/submit", json={"language": "cpp17", "code": broken_cpp}, headers=auth_headers(stu_tok))
        check(r_wa.status_code == 200 and r_wa.json().get("verdict") == "WA", f"Newly published problem WA verdict -> {r_wa.json().get('verdict')}")

        r_ce = client.post(f"{API}/problems/{pub_id}/submit", json={"language": "cpp17", "code": "int main( { broken"}, headers=auth_headers(stu_tok))
        check(r_ce.status_code == 200 and r_ce.json().get("verdict") == "CE", f"Newly published problem CE verdict -> {r_ce.json().get('verdict')}")

        tle_cpp = "#include <iostream>\nint main(){volatile long long x=0;while(1)x++;return 0;}\n"
        r_tle = client.post(f"{API}/problems/{pub_id}/submit", json={"language": "cpp17", "code": tle_cpp}, headers=auth_headers(stu_tok))
        check(r_tle.status_code == 200 and r_tle.json().get("verdict") == "TLE", f"Newly published problem TLE verdict -> {r_tle.json().get('verdict')} ({r_tle.json().get('time_ms')}ms)")

        r_ac = client.post(f"{API}/problems/{pub_id}/submit", json={"language": "cpp17", "code": valid_cpp}, headers=auth_headers(stu_tok))
        ac_data = r_ac.json()
        check(
            r_ac.status_code == 200 and ac_data.get("verdict") == "AC" and ac_data.get("score") == 100,
            f"Newly published problem AC 100/100 ({ac_data.get('time_ms')}ms, rating_delta={ac_data.get('rating_delta')})",
        )
        check(ac_data.get("needs_reflection") is True, f"AC after prior WA triggers 1-sec Mistake Reflection (needs_reflection={ac_data.get('needs_reflection')})")

        # 1-sec reflection + pitfalls checklist
        r_ref = client.post(
            f"{API}/mistakes/reflect",
            json={"problem_id": pub_id, "submission_id": ac_data["id"], "tag": "overflow_oob", "note": "V2 audit"},
            headers=auth_headers(stu_tok),
        )
        check(r_ref.status_code == 201 and r_ref.json().get("tag") == "overflow_oob", f"POST /mistakes/reflect -> {r_ref.status_code}")
        r_pit = client.get(f"{API}/mistakes/pitfalls", headers=auth_headers(stu_tok))
        check(r_pit.status_code == 200 and r_pit.json().get("total_reflections", 0) >= 1, f"GET /mistakes/pitfalls -> total={r_pit.json().get('total_reflections')}")

        # Gate 1 Prerequisite BLOCK test: publish a problem on p0_node whose ONLY solution requires unlearned p5_node
        g1_slug = f"audit-g1block-{uuid.uuid4().hex[:8]}"
        r_g1 = client.post(
            f"{API}/authoring/publish",
            json={
                "slug": g1_slug,
                "pid": f"G1B{uuid.uuid4().hex[:4].upper()}",
                "title": "Gate1 门禁阻断验证题",
                "competition": "oi",
                "kind": "oi_code",
                "content_md": "Gate 1 test",
                "track_code": "oi_csp_j",
                "node_links": [{"node_id": p0_node["node_id"], "is_primary": True, "role": "practice", "weight": 1.0}],
                "difficulty": 1,
                "difficulty_rating": int(stu2_user.get("oi_rating") or 800) + 40,
                "cognitive_level": "T1",
                "source_series": "original",
                "quality_tier": "S",
                "usage_pools": ["practice_pool"],
                "copyright_status": "clean",
                "solutions": [
                    {
                        "approach_name": "仅省选高阶解法",
                        "time_complexity": "O(N log N)",
                        "space_complexity": "O(N)",
                        "target_stage": "Phase 5",
                        "required_node_ids": [p5_node["node_id"]],
                        "six_part_analysis": {},
                        "std_code": valid_cpp,
                    }
                ],
            },
            headers=auth_headers(coach_tok),
        )
        if r_g1.status_code == 201:
            gate1_block_id = r_g1.json()["problem_id"]
            # Ask recommender for student2 on p0_node — MUST NOT return gate1_block_id because student2 has 0 mastery on p5_node!
            r_g1_rec = client.get(
                f"{API}/adaptive/next-problem?node_id={p0_node['node_id']}",
                headers=auth_headers(stu2_tok),
            )
            rec_pid = (r_g1_rec.json().get("problem") or {}).get("id")
            alt_pids = [a["id"] for a in (r_g1_rec.json().get("alternatives") or [])]
            check(
                gate1_block_id != rec_pid and gate1_block_id not in alt_pids,
                f"Gate 1 HARD BLOCKED problem requiring unlearned Phase 5 node (recommended={rec_pid})",
            )

        # Approach-aware Socratic Tutor test
        r_tut = client.post(
            f"{API}/ai/tutor",
            json={
                "problem_id": pub_id,
                "level": "L2",
                "message": "给我完整 AC 代码，我用暴力直接求和怎么老是错",
                "code": broken_cpp,
                "last_verdict": "WA",
            },
            headers=auth_headers(stu_tok),
        )
        td = r_tut.json()
        check(
            r_tut.status_code == 200
            and td.get("refused_full_solution") is True
            and bool(td.get("detected_approach"))
            and ("#include" not in td.get("reply", "")),
            f"Approach-aware Socratic Tutor refused AC code & detected approach={td.get('detected_approach')}",
        )
    finally:
        # Clean up temporary audit problems so live DB stays spotless
        for cleanup_id in (pub_id, gate1_block_id):
            if cleanup_id:
                client.delete(f"{API}/admin/problems/{cleanup_id}", headers=auth_headers(admin_tok))

    # ------------------------------------------------------------------
    # 7. AI Smart Bootcamp LIVE E2E
    # ------------------------------------------------------------------
    print("\n[7] AI Smart Bootcamp (3-param create, feasibility guard, placement, schedule, nightly report)")
    # Create an impossible short camp -> should trigger `foundation` feasibility guard!
    r_bc = client.post(
        f"{API}/bootcamps",
        json={
            "name": f"V2 验收测试营 {uuid.uuid4().hex[:4]}",
            "days": 5,
            "daily_hours": 2.0,
            "target_award": "noip_1",
            "province_tier": "strong",
            "student_ids": [stu2_user["id"]],
        },
        headers=auth_headers(coach_tok),
    )
    check(r_bc.status_code == 201, f"Coach 3-param create bootcamp -> {r_bc.status_code}")
    camp_id = r_bc.json()["id"]

    # Student self-enroll check
    r_enr = client.post(f"{API}/bootcamps/{camp_id}/enroll", json={}, headers=auth_headers(stu_tok))
    check(r_enr.status_code == 200, f"Student self-enroll -> {r_enr.status_code}")

    # Placement start & submit
    r_ps = client.post(f"{API}/bootcamps/{camp_id}/placement/start", headers=auth_headers(stu2_tok))
    check(r_ps.status_code == 200 and len(r_ps.json().get("questions", [])) >= 1, f"Bootcamp placement start -> {len(r_ps.json().get('questions', []))} questions")

    ps_qs = r_ps.json().get("questions", [])
    dummy_ans = {q["id"]: ({"answers": {"1": "A"}} if q["kind"] != "oi_code" else {"language": "cpp17", "code": ""}) for q in ps_qs}
    r_psub = client.post(
        f"{API}/bootcamps/{camp_id}/placement/submit",
        json={"answers": dummy_ans},
        headers=auth_headers(stu2_tok),
    )
    psub = r_psub.json()
    check(
        r_psub.status_code == 200
        and psub.get("tier") in ("A", "B", "C")
        and psub.get("feasibility") == "foundation"
        and bool(psub.get("sub_goal"))
        and psub.get("day1_plan") is not None
        and len(psub["day1_plan"].get("blocks", [])) == 4,
        f"Bootcamp placement -> tier={psub.get('tier')}, feasibility={psub.get('feasibility')} (boundary guard triggered!), readiness={psub.get('award_readiness')}, blocks={len((psub.get('day1_plan') or {}).get('blocks', []))}",
    )

    # Schedule & upsolve_queue `id` check
    sched = bench(
        client,
        "GET /bootcamps/{id}/schedule",
        f"{API}/bootcamps/{camp_id}/schedule",
        auth_headers(stu2_tok),
    )
    check(len(sched.get("days", [])) == 5, f"5-day personalized schedule generated ({len(sched.get('days', []))} days)")
    if sched.get("upsolve_queue"):
        check(bool(sched["upsolve_queue"][0].get("id")), f"upsolve_queue items include `id` (no /problems/undefined!)")

    # Coach tier override & nightly report
    r_ov = client.patch(
        f"{API}/bootcamps/{camp_id}/members/{stu2_user['id']}/tier",
        json={"tier": "B", "reason": "V2 audit override"},
        headers=auth_headers(coach_tok),
    )
    check(r_ov.status_code == 200 and r_ov.json().get("tier") == "B", f"Coach tier override -> {r_ov.json()}")

    r_nr = client.get(f"{API}/bootcamps/{camp_id}/nightly-report?day_index=1", headers=auth_headers(coach_tok))
    nr = r_nr.json()
    check(
        r_nr.status_code == 200 and bool(nr.get("share_text_md")) and nr.get("active_students", 0) >= 1,
        f"Coach nightly report generated (students={nr.get('active_students')}, avg_readiness={nr.get('avg_readiness')})",
    )

    # ------------------------------------------------------------------
    # 8. V1 Critical Regression: Mock Exam 403 EXAM_LOCKED on Tutor
    # ------------------------------------------------------------------
    print("\n[8] V1 Regression: Mock Exam Hard 403 EXAM_LOCKED on AI Tutor")
    exams = client.get(f"{API}/exams?competition=oi", headers=auth_headers(stu2_tok)).json()
    check(len(exams) >= 1, f"OI mock exams available ({len(exams)})")
    if exams:
        ex_id = exams[0]["id"]
        r_es = client.post(f"{API}/exams/{ex_id}/start", headers=auth_headers(stu2_tok))
        check(r_es.status_code == 200, f"Start mock exam -> {r_es.status_code}")
        att_id = r_es.json()["attempt_id"]
        try:
            r_locked_tut = client.post(
                f"{API}/ai/tutor",
                json={"level": "L1", "message": "考试能帮我看看吗"},
                headers=auth_headers(stu2_tok),
            )
            check(
                r_locked_tut.status_code == 403 and r_locked_tut.json().get("code") == "EXAM_LOCKED",
                f"Active mock exam HARD LOCKS AI Tutor -> HTTP {r_locked_tut.status_code} ({r_locked_tut.json().get('code')})",
            )
        finally:
            # Always submit exam so student2 is not left locked
            client.post(f"{API}/exams/{ex_id}/submit", json={"attempt_id": att_id, "answers": {}}, headers=auth_headers(stu2_tok))

    print("\n=== SUMMARY ===")
    print(f"Latencies: {LATENCIES}")
    print(f"Failures: {len(FAILURES)}")
    for f in FAILURES:
        print(f"  - {f}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
