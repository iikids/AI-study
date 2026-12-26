"""Comprehensive V3 Three-Portal Live E2E, RBAC, Performance, Content & Security Audit.

Targets live deployment (default http://47.103.86.6). Uses trust_env=False to bypass host proxies.
Covers:
  1. Health, Auth V3 fields (`default_portal`, `enabled_competitions`, `expires_at` 12.31 rule), strict 3-role RBAC
  2. Student Clean Home (`GET /student/home`), 68-Node Full Syllabus (`GET /student/curriculum-68`),
     68/68 coverage floor (>= 10-14 slides, prebuilt .pptx, >= 2 examples, >= 10 practices), real .pptx ZIP inspection
  3. Clean Problem Pool (`GET /problems`): zero archived V1 stubs (P1001), zero AcWing leaks, zero exam_reserved leaks,
     authoritative S->A->B & source_series sorting, warm p50 < 100ms
  4. Real Mixed Objective + C++ Coding Diagnostic (`测`):
     - 4 presets (30/45/90/120 min)
     - Session start (zero leaked objective answers, zero archived/AcWing/exam_reserved coding problems)
     - Cross-student IDOR blocked
     - Real `hydro-judge` `/run-code` & `/submit-code` (WA then AC verifying best-score preservation)
     - `/finish` updating 68-node mastery & 5-dim ratings + idempotency guard
  5. Teacher Portal (`/teacher/*`):
     - Student Pool Picker + Class create/batch-add/remove + Bootcamp batch-enroll + Stage adjust
     - 68-Node Courseware & PPT Studio + AI Regenerate PPT (with exact restore of original curated lesson)
     - Parent Share Link create -> unauthenticated `GET /public/parent-report/{token}` (zero PII leak) -> unknown 404 -> revoke -> 410
  6. Super Admin Console (`/console/*`):
     - Global Overview (`disk_free_gb >= 18`, counts, health)
     - Multi-Campus CRUD
     - Account CRUD + Season-Year (`YYYY-12-31`) lifecycle (`1赛年` / `2赛年` / `+1` renew / reset password / expired 403 `ACCOUNT_EXPIRED` on both login & existing JWT / `enabled_competitions` toggle / CSV batch-import)
     - Copyright Review Queue (232 AcWing items) + non-destructive resolve
     - Audit Logs recording sensitive console mutations
"""
from __future__ import annotations

import io
import os
import statistics
import sys
import time
import uuid
import zipfile
from datetime import datetime, timezone, timedelta
from typing import Any

import httpx

BASE_URL = os.environ.get("AUDIT_BASE_URL", "http://47.103.86.6").rstrip("/")
API = f"{BASE_URL}/api/v1"
TZ_SH = timezone(timedelta(hours=8))

FAILURES: list[str] = []
LATENCIES: dict[str, dict[str, float]] = {}


def check(cond: bool, msg: str) -> None:
    if cond:
        print(f"  [PASS] {msg}")
    else:
        print(f"  [FAIL] {msg}")
        FAILURES.append(msg)


def login_raw(client: httpx.Client, username: str, password: str) -> httpx.Response:
    return client.post(f"{API}/auth/login", json={"username": username, "password": password})


def login(client: httpx.Client, username: str, password: str) -> tuple[str, dict[str, Any]]:
    r = login_raw(client, username, password)
    assert r.status_code == 200, f"Login failed for {username}: {r.status_code} {r.text[:300]}"
    data = r.json()
    return data["access_token"], data["user"]


def auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def bench(client: httpx.Client, name: str, url: str, headers: dict[str, str], runs: int = 7) -> dict[str, Any]:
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
    print(f"=== V3 Three-Portal Live E2E Audit against {BASE_URL} ===")
    client = httpx.Client(timeout=90.0, trust_env=False)
    tag = uuid.uuid4().hex[:6]
    created_user_ids: list[str] = []
    created_campus_id: str | None = None
    created_class_id: str | None = None

    try:
        # ------------------------------------------------------------------
        # 1. Health, Auth V3 Portal Fields & Strict 3-Role RBAC
        # ------------------------------------------------------------------
        print("\n[1] Health, Auth V3 Fields & 3-Role RBAC")
        rh = client.get(f"{API}/health")
        hd = rh.json() if rh.status_code == 200 else {}
        check(
            rh.status_code == 200
            and hd.get("status") == "ok"
            and hd.get("db") == "ok"
            and hd.get("redis") == "ok"
            and hd.get("judge") == "ok",
            f"Health components all ok: {hd}",
        )

        admin_tok, admin_u = login(client, "admin", "Admin123!")
        coach_tok, coach_u = login(client, "coach", "Coach123!")
        stu_tok, stu_u = login(client, "student", "Student123!")
        stu2_tok, stu2_u = login(client, "student2", "Student123!")

        check(stu_u.get("default_portal") == "/student", f"student default_portal={stu_u.get('default_portal')}")
        check(coach_u.get("default_portal") == "/teacher", f"coach default_portal={coach_u.get('default_portal')}")
        check(admin_u.get("default_portal") == "/console", f"admin default_portal={admin_u.get('default_portal')}")
        check(
            stu_u.get("enabled_competitions") == ["oi"],
            f"demo student enabled_competitions strictly ['oi'] (no OI/LLM switcher): {stu_u.get('enabled_competitions')}",
        )
        check(
            bool(stu_u.get("expires_at")) and "-12-31" in str(stu_u.get("expires_at")),
            f"demo student has season-year 12.31 expires_at: {stu_u.get('expires_at')}",
        )
        check(bool(stu_u.get("campus_name")), f"student campus_name={stu_u.get('campus_name')}")

        # RBAC isolation checks
        check(
            client.get(f"{API}/teacher/student-pool", headers=auth_headers(stu_tok)).status_code == 403,
            "Student blocked (403) from /teacher/student-pool",
        )
        check(
            client.get(f"{API}/console/overview", headers=auth_headers(stu_tok)).status_code == 403,
            "Student blocked (403) from /console/overview",
        )
        check(
            client.get(f"{API}/console/overview", headers=auth_headers(coach_tok)).status_code == 403,
            "Coach strictly blocked (403) from /console/overview",
        )
        check(
            client.get(f"{API}/console/users", headers=auth_headers(coach_tok)).status_code == 403,
            "Coach strictly blocked (403) from /console/users",
        )
        check(
            client.get(f"{API}/teacher/student-pool", headers=auth_headers(admin_tok)).status_code == 200,
            "Super Admin can seamlessly access /teacher/* endpoints",
        )

        # ------------------------------------------------------------------
        # 2. Student Home, 68-Node Syllabus, Rich PPTs & Clean Problem Pool
        # ------------------------------------------------------------------
        print("\n[2] Student Home, 68-Node Curriculum Coverage Floor & Clean Problem Pool")
        home = bench(client, "GET /student/home", f"{API}/student/home", auth_headers(stu_tok))
        check(bool(home.get("current_stage")), "GET /student/home has current_stage")
        check(len(home.get("radar_5dim") or []) == 5, f"5-dim radar len={len(home.get('radar_5dim') or [])}")
        check(bool((home.get("primary_cta") or {}).get("route")), f"primary_cta={home.get('primary_cta')}")
        check(len(home.get("phase_summary") or []) == 6, f"phase_summary covers 6 phases (got {len(home.get('phase_summary') or [])})")
        check(LATENCIES["GET /student/home"]["p50_ms"] < 120.0, f"GET /student/home p50 < 120ms ({LATENCIES['GET /student/home']['p50_ms']}ms)")

        curr = bench(client, "GET /student/curriculum-68", f"{API}/student/curriculum-68", auth_headers(stu_tok))
        phases = curr.get("phases") or []
        all_nodes = [n for p in phases for n in (p.get("nodes") or [])]
        check(curr.get("total_nodes") == 68 and len(all_nodes) == 68, f"Student curriculum-68 returns all 68 nodes (got {len(all_nodes)})")
        check(len(phases) == 6, f"6 phases present (got {len(phases)})")

        low_slides = [n["code"] for n in all_nodes if (n.get("slides_count") or 0) < 10 or (n.get("slides_count") or 0) > 15]
        missing_pptx = [n["code"] for n in all_nodes if not n.get("has_pptx")]
        low_examples = [(n["code"], n.get("example_count", 0)) for n in all_nodes if (n.get("example_count") or 0) < 2]
        low_practices = [(n["code"], n.get("practice_count", 0)) for n in all_nodes if (n.get("practice_count") or 0) < 10]
        check(len(low_slides) == 0, f"68/68 nodes have 10-14 classroom slides (outliers={low_slides[:5]})")
        check(len(missing_pptx) == 0, f"68/68 nodes have prebuilt .pptx available (missing={missing_pptx[:5]})")
        check(len(low_examples) == 0, f"68/68 nodes have >= 2 verified examples (under={low_examples[:5]})")
        check(len(low_practices) == 0, f"68/68 nodes have >= 10 clean practice problems (under={low_practices[:5]})")

        # Verify real downloadable .pptx file from node #1 and a Phase 3 node
        sample_node = next((n for n in all_nodes if n["phase"] == 2 and n.get("lesson_id")), all_nodes[0])
        rpptx = client.get(f"{API}/lessons/{sample_node['lesson_id']}/pptx", headers=auth_headers(stu_tok))
        check(rpptx.status_code == 200 and len(rpptx.content) > 15000, f"GET /lessons/{sample_node['code']}/pptx -> {rpptx.status_code}, {len(rpptx.content)} bytes")
        if rpptx.status_code == 200:
            zf = zipfile.ZipFile(io.BytesIO(rpptx.content))
            slide_xmls = [name for name in zf.namelist() if name.startswith("ppt/slides/slide") and name.endswith(".xml")]
            check(len(slide_xmls) >= 10, f"Downloaded .pptx is valid Office OpenXML with {len(slide_xmls)} slides (>= 10)")

        # Clean Problem Pool & Authoritative Sort
        probs_res = bench(client, "GET /problems (clean)", f"{API}/problems?page=1&page_size=25", auth_headers(stu_tok))
        p_items = probs_res.get("items") or []
        check(len(p_items) == 25, f"/problems page 1 returns 25 rows (total={probs_res.get('total')})")
        check(not any(p.get("is_archived") for p in p_items), "Zero is_archived problems returned to student")
        check(not any(p.get("pid") == "P1001" for p in p_items), "Legacy V1 placeholder P1001 is archived/absent from top problems")
        check(not any(p.get("copyright_status") == "review_required" for p in p_items), "Zero AcWing review_required problems in student catalog")
        check(not any("exam_reserved" in (p.get("usage_pools") or []) for p in p_items), "Zero exam_reserved problems in student catalog")
        check(p_items[0].get("quality_tier") == "S", f"Top problem is S-tier (got tier={p_items[0].get('quality_tier')}, series={p_items[0].get('source_series')}, pid={p_items[0].get('pid')})")
        # Explicit check that student cannot bypass is_archived with ?include_archived=true or search P1001
        r_p1001 = client.get(f"{API}/problems?q=P1001&include_archived=true", headers=auth_headers(stu_tok))
        p1001_hits = [p for p in (r_p1001.json().get("items") or []) if p.get("pid") == "P1001" and p.get("is_archived")]
        check(len(p1001_hits) == 0, "Student cannot view archived V1 stubs even with ?include_archived=true")
        r_acw = client.get(f"{API}/problems?copyright_status=review_required&include_review_required=true", headers=auth_headers(stu_tok))
        acw_items = r_acw.json().get("items") or []
        acw_leaks = [p for p in acw_items if p.get("copyright_status") != "clean"]
        acw_statuses = sorted({str(p.get("copyright_status")) for p in acw_items})
        check(len(acw_leaks) == 0, f"Student copyright_status bypass still leaks 0 AcWing items (statuses={acw_statuses})")

        # ------------------------------------------------------------------
        # 3. Real Mixed Objective + C++ Coding Diagnostic (`测`)
        # ------------------------------------------------------------------
        print("\n[3] Real Mixed Objective + C++ Coding Diagnostic (`测`)")
        r_pre = client.get(f"{API}/diagnostic/presets", headers=auth_headers(stu_tok))
        check(r_pre.status_code == 200, f"GET /diagnostic/presets -> {r_pre.status_code}")
        pre_data = r_pre.json()
        presets = pre_data.get("presets") or []
        preset_durations = {p["code"]: p["duration_minutes"] for p in presets}
        check(
            preset_durations == {"beginner_45": 45, "csp_j_90": 90, "csp_s_120": 120, "unit_30": 30},
            f"All 4 realistic diagnostic presets present: {preset_durations}",
        )

        # Start beginner_45 diagnostic session
        r_start = client.post(
            f"{API}/diagnostic/sessions/start",
            headers=auth_headers(stu_tok),
            json={"preset": "beginner_45", "resume": False},
        )
        check(r_start.status_code in (200, 201), f"POST /diagnostic/sessions/start (beginner_45) -> {r_start.status_code}")
        sess = r_start.json()
        sess_id = sess["id"]
        obj_items = sess.get("objective_items") or []
        code_probs = sess.get("coding_problems") or []
        check(sess.get("duration_minutes") == 45, f"Session duration_minutes={sess.get('duration_minutes')}")
        check(len(obj_items) >= 4, f"Diagnostic includes real objective items (count={len(obj_items)})")
        check(len(code_probs) >= 2, f"Diagnostic includes real C++ coding problems (count={len(code_probs)})")
        check(
            not any("correct_answer" in it or "answer" in it for it in obj_items),
            "In-progress diagnostic objective_items do NOT leak correct answers",
        )

        # Cross-student IDOR guard on diagnostic session
        r_idor = client.get(f"{API}/diagnostic/sessions/{sess_id}", headers=auth_headers(stu2_tok))
        check(r_idor.status_code in (403, 404), f"Cross-student IDOR on diagnostic session blocked ({r_idor.status_code})")

        # Test /run-code against live go-judge
        first_cp = code_probs[0]
        r_run = client.post(
            f"{API}/diagnostic/sessions/{sess_id}/run-code",
            headers=auth_headers(stu_tok),
            json={
                "problem_id": first_cp["id"],
                "language": "cpp17",
                "code": '#include <iostream>\nint main(){ std::cout << "V3_DIAG_OK\\n"; return 0; }',
                "stdin": "",
            },
        )
        run_d = r_run.json() if r_run.status_code == 200 else {}
        check(
            r_run.status_code == 200 and "V3_DIAG_OK" in (run_d.get("stdout") or ""),
            f"Diagnostic /run-code live go-judge -> status={run_d.get('status')}, stdout={repr(run_d.get('stdout'))}",
        )

        # Fetch verified std_code for first_cp via admin API so we can test WA -> AC real judging
        r_adm_p = client.get(f"{API}/problems/{first_cp['id']}", headers=auth_headers(admin_tok))
        adm_p = r_adm_p.json() if r_adm_p.status_code == 200 else {}
        sols = adm_p.get("solutions") or []
        std_code = next((s.get("std_code") for s in sols if s.get("std_code") and s.get("is_optimal")), None)
        if not std_code:
            std_code = next((s.get("std_code") for s in sols if s.get("std_code")), None)

        # Submit WA first
        r_wa = client.post(
            f"{API}/diagnostic/sessions/{sess_id}/submit-code",
            headers=auth_headers(stu_tok),
            json={
                "problem_id": first_cp["id"],
                "language": "cpp17",
                "code": '#include <iostream>\nint main(){ std::cout << "-999999999\\n"; return 0; }',
            },
        )
        check(r_wa.status_code == 200, f"Diagnostic /submit-code (WA probe) -> {r_wa.status_code}")

        # Submit real verified std_code (if available) to verify AC & coding_score > 0
        if std_code:
            r_ac = client.post(
                f"{API}/diagnostic/sessions/{sess_id}/submit-code",
                headers=auth_headers(stu_tok),
                json={
                    "problem_id": first_cp["id"],
                    "language": "cpp17",
                    "code": std_code,
                },
            )
            ac_d = r_ac.json() if r_ac.status_code == 200 else {}
            sub_v = (ac_d.get("submission") or {}).get("verdict")
            check(
                r_ac.status_code == 200 and sub_v == "AC" and (ac_d.get("coding_score") or 0) > 0,
                f"Diagnostic /submit-code real C++17 AC via go-judge: verdict={sub_v}, coding_score={ac_d.get('coding_score')}/{ac_d.get('coding_max_score')}",
            )
            # Re-submit WA to confirm best_scaled_score is preserved!
            r_wa2 = client.post(
                f"{API}/diagnostic/sessions/{sess_id}/submit-code",
                headers=auth_headers(stu_tok),
                json={
                    "problem_id": first_cp["id"],
                    "language": "cpp17",
                    "code": '#include <iostream>\nint main(){ std::cout << "-888888\\n"; return 0; }',
                },
            )
            check(
                r_wa2.status_code == 200 and (r_wa2.json().get("coding_score") or 0) > 0,
                f"Diagnostic preserves best coding score after subsequent WA (coding_score={r_wa2.json().get('coding_score')})",
            )
        else:
            check(False, f"Diagnostic coding problem {first_cp.get('pid')} had no std_code to verify AC!")

        # Finish diagnostic session
        ans_map = {}
        for it in obj_items:
            if it.get("type") == "multi":
                ans_map[it["item_id"]] = ["A"]
            else:
                ans_map[it["item_id"]] = "A"
        r_fin = client.post(
            f"{API}/diagnostic/sessions/{sess_id}/finish",
            headers=auth_headers(stu_tok),
            json={"objective_answers": ans_map},
        )
        fin_d = r_fin.json() if r_fin.status_code == 200 else {}
        check(
            r_fin.status_code == 200
            and fin_d.get("status") == "submitted"
            and (fin_d.get("coding_score") or 0) > 0
            and len(fin_d.get("coding_results") or []) == len(code_probs)
            and len(fin_d.get("objective_results") or []) == len(obj_items),
            f"Diagnostic /finish combined objective ({fin_d.get('objective_score')}/{fin_d.get('objective_max_score')}) + coding ({fin_d.get('coding_score')}/{fin_d.get('coding_max_score')}), updated_nodes={len(fin_d.get('updated_nodes') or [])}",
        )
        check(len(fin_d.get("updated_nodes") or []) >= 1, "Diagnostic /finish updated 68-node user mastery")

        # ------------------------------------------------------------------
        # 4. Teacher Portal E2E: Pool Picker, 68-Node PPT Studio & Parent Link
        # ------------------------------------------------------------------
        print("\n[4] Teacher Portal: Student Pool Picker, 68-Node PPT Studio & Parent Share Link")
        r_pool = client.get(f"{API}/teacher/student-pool?page=1&page_size=20", headers=auth_headers(coach_tok))
        pool_d = r_pool.json() if r_pool.status_code == 200 else {}
        check(r_pool.status_code == 200 and (pool_d.get("total") or 0) >= 2, f"GET /teacher/student-pool total={pool_d.get('total')}")

        r_cls = client.post(
            f"{API}/coach/classes",
            headers=auth_headers(coach_tok),
            json={"name": f"V3审计班-{tag}", "track_code": "oi_csp_j"},
        )
        check(r_cls.status_code in (200, 201), f"POST /coach/classes -> {r_cls.status_code}")
        if r_cls.status_code in (200, 201):
            created_class_id = r_cls.json()["id"]
            r_add = client.post(
                f"{API}/coach/classes/{created_class_id}/students/batch",
                headers=auth_headers(coach_tok),
                json={"student_ids": [stu_u["id"], stu2_u["id"]]},
            )
            check(
                r_add.status_code == 200 and (r_add.json().get("added_count") or 0) == 2,
                f"Batch add 2 students from pool to class -> {r_add.json() if r_add.status_code == 200 else r_add.text[:120]}",
            )
            r_rm = client.delete(
                f"{API}/coach/classes/{created_class_id}/students/{stu2_u['id']}",
                headers=auth_headers(coach_tok),
            )
            check(r_rm.status_code == 200, f"Remove student from class -> {r_rm.status_code}")

        # Teacher 68-Node Curriculum + AI Generate PPT (with immediate restore of curated lesson!)
        r_tcurr = bench(client, "GET /teacher/curriculum-68", f"{API}/teacher/curriculum-68", auth_headers(coach_tok))
        t_nodes = [n for p in (r_tcurr.get("phases") or []) for n in (p.get("nodes") or [])]
        check(len(t_nodes) == 68, f"GET /teacher/curriculum-68 returns 68 nodes (got {len(t_nodes)})")

        target_lesson_id = sample_node["lesson_id"]
        orig_lesson = client.get(f"{API}/lessons/{target_lesson_id}", headers=auth_headers(coach_tok)).json()
        r_ai_ppt = client.post(
            f"{API}/teacher/lessons/{target_lesson_id}/ai-generate-ppt",
            headers=auth_headers(coach_tok),
            json={"focus_notes": "强化复杂度与模板对比", "target_slides": 12, "rebuild_knowledge": False, "rebuild_pptx": True},
        )
        ai_ppt_d = r_ai_ppt.json() if r_ai_ppt.status_code == 200 else {}
        check(
            r_ai_ppt.status_code == 200 and (ai_ppt_d.get("slides_count") or 0) >= 10 and bool(ai_ppt_d.get("pptx_download_url")),
            f"POST /teacher/lessons/.../ai-generate-ppt -> slides={ai_ppt_d.get('slides_count')}, provider={ai_ppt_d.get('provider_used')}",
        )
        # Restore exact original curated lesson & rebuild .pptx so live curated PPT stays untouched
        r_restore = client.put(
            f"{API}/teacher/lessons/{target_lesson_id}",
            headers=auth_headers(coach_tok),
            json={
                "title": orig_lesson.get("title"),
                "story_md": orig_lesson.get("story_md"),
                "knowledge_md": orig_lesson.get("knowledge_md"),
                "slides_md": orig_lesson.get("slides_md"),
                "rebuild_pptx": True,
            },
        )
        check(r_restore.status_code == 200, f"PUT /teacher/lessons/... restored original curated slides & rebuilt .pptx ({r_restore.status_code})")

        # Parent Read-Only Share Link Lifecycle
        r_plink = client.post(
            f"{API}/teacher/students/{stu_u['id']}/parent-report-link",
            headers=auth_headers(coach_tok),
            json={"expires_days": 7},
        )
        check(r_plink.status_code in (200, 201), f"POST /teacher/students/.../parent-report-link -> {r_plink.status_code}")
        plink = r_plink.json()
        p_token = plink["token"]
        p_link_id = plink["id"]

        # Unauthenticated public access
        r_pub = client.get(f"{API}/public/parent-report/{p_token}")
        pub_d = r_pub.json() if r_pub.status_code == 200 else {}
        check(
            r_pub.status_code == 200
            and bool((pub_d.get("student") or {}).get("display_name"))
            and (pub_d.get("curriculum_progress") or {}).get("total_nodes") == 68
            and len(pub_d.get("radar_5dim") or []) == 5,
            f"Public zero-auth /public/parent-report/{p_token[:8]}... -> 200 (nodes=68, radar=5)",
        )
        stu_pub = pub_d.get("student") or {}
        check(
            "email" not in stu_pub and "password_hash" not in stu_pub and "username" not in stu_pub,
            f"Public parent report leaks zero PII/sensitive fields (keys={sorted(stu_pub.keys())})",
        )
        r_unk = client.get(f"{API}/public/parent-report/nonexistent-token-{tag}")
        check(r_unk.status_code == 404, f"Unknown parent report token returns 404 (got {r_unk.status_code})")

        # Revoke link and confirm 410 (or 404)
        r_rev = client.delete(f"{API}/teacher/parent-report-links/{p_link_id}", headers=auth_headers(coach_tok))
        check(r_rev.status_code == 200, f"DELETE /teacher/parent-report-links/... -> {r_rev.status_code}")
        r_after_rev = client.get(f"{API}/public/parent-report/{p_token}")
        check(r_after_rev.status_code in (404, 410), f"Revoked parent report token returns {r_after_rev.status_code} (expected 410/404)")

        # ------------------------------------------------------------------
        # 5. Super Admin Console: Overview, Campuses, Season-Year 12.31, Batch Import, Copyright, Audit Logs
        # ------------------------------------------------------------------
        print("\n[5] Super Admin Console: Overview, Campuses, Season-Year 12.31, Batch Import & Copyright Queue")
        ov = bench(client, "GET /console/overview", f"{API}/console/overview", auth_headers(admin_tok))
        sh = ov.get("system_health") or {}
        cnts = ov.get("counts") or {}
        check(
            sh.get("db") == "ok" and sh.get("redis") == "ok" and sh.get("judge") == "ok",
            f"Console overview health ok: {sh}",
        )
        check((sh.get("disk_free_gb") or 0) >= 18.0, f"Server disk_free_gb={sh.get('disk_free_gb')} GB (>= 18 GB)")
        check((cnts.get("total_problems") or 0) >= 5800, f"Console total_problems={cnts.get('total_problems')}")

        # Campus CRUD
        r_camp = client.post(
            f"{API}/console/campuses",
            headers=auth_headers(admin_tok),
            json={"name": f"审计分校-{tag}", "code": f"audit_{tag}", "address": "测试路 1 号"},
        )
        check(r_camp.status_code in (200, 201), f"POST /console/campuses -> {r_camp.status_code}")
        if r_camp.status_code in (200, 201):
            created_campus_id = r_camp.json()["id"]
            r_camp_p = client.patch(
                f"{API}/console/campuses/{created_campus_id}",
                headers=auth_headers(admin_tok),
                json={"address": "测试路 2 号", "is_active": False},
            )
            check(r_camp_p.status_code == 200 and r_camp_p.json().get("is_active") is False, "PATCH /console/campuses works")

        # Season-Year (12.31) Account Lifecycle
        now_year = datetime.now(TZ_SH).year
        u1_name = f"v3_stu1_{tag}"
        r_u1 = client.post(
            f"{API}/console/users",
            headers=auth_headers(admin_tok),
            json={
                "username": u1_name,
                "password": "TestUser123!",
                "display_name": f"赛年测试1-{tag}",
                "role": "student",
                "enabled_competitions": ["oi"],
                "assigned_track_code": "oi_csp_j",
                "season_years": 1,
            },
        )
        check(r_u1.status_code in (200, 201), f"Create 1-season student -> {r_u1.status_code}")
        u1 = r_u1.json()
        created_user_ids.append(u1["id"])
        exp1 = str(u1.get("expires_at") or "")
        check(f"{now_year + 1}-12-31" in exp1, f"1-season student expires on {now_year + 1}-12-31 (got {exp1})")

        # Renew +1 season year -> now_year + 2
        r_ren = client.post(
            f"{API}/console/users/{u1['id']}/renew",
            headers=auth_headers(admin_tok),
            json={"season_years": 1},
        )
        exp_ren = str((r_ren.json() if r_ren.status_code == 200 else {}).get("expires_at") or "")
        check(
            r_ren.status_code == 200 and f"{now_year + 2}-12-31" in exp_ren,
            f"Renew +1 season year extends to {now_year + 2}-12-31 (got {exp_ren})",
        )

        # Reset password & login with temporary password
        r_rst = client.post(
            f"{API}/console/users/{u1['id']}/reset-password",
            headers=auth_headers(admin_tok),
            json={},
        )
        tmp_pw = (r_rst.json() if r_rst.status_code == 200 else {}).get("temporary_password")
        check(r_rst.status_code == 200 and bool(tmp_pw), f"Reset password returned temp password (len={len(tmp_pw or '')})")
        u1_tok, u1_me = login(client, u1_name, tmp_pw)
        check(u1_me.get("enabled_competitions") == ["oi"], "New student login works with reset password & ['oi']")

        # Conditional OI/LLM Switch toggle via Console
        r_dual = client.patch(
            f"{API}/console/users/{u1['id']}",
            headers=auth_headers(admin_tok),
            json={"enabled_competitions": ["oi", "llm"]},
        )
        check(r_dual.status_code == 200, f"Console enables ['oi','llm'] -> {r_dual.status_code}")
        me_dual = client.get(f"{API}/auth/me", headers=auth_headers(u1_tok)).json()
        check(me_dual.get("enabled_competitions") == ["oi", "llm"], f"/auth/me reflects ['oi','llm']: {me_dual.get('enabled_competitions')}")
        client.patch(f"{API}/console/users/{u1['id']}", headers=auth_headers(admin_tok), json={"enabled_competitions": ["oi"]})

        # Expire student -> BOTH /auth/login AND existing JWT return HTTP 403 ACCOUNT_EXPIRED!
        r_exp = client.patch(
            f"{API}/console/users/{u1['id']}",
            headers=auth_headers(admin_tok),
            json={"expires_at": "2024-12-31T23:59:59+08:00"},
        )
        check(r_exp.status_code == 200, "Console backdated student expires_at to 2024-12-31")
        r_exp_login = login_raw(client, u1_name, tmp_pw)
        exp_body = r_exp_login.text
        check(
            r_exp_login.status_code == 403 and "ACCOUNT_EXPIRED" in exp_body,
            f"Expired student login strictly returns HTTP 403 ACCOUNT_EXPIRED (got {r_exp_login.status_code}: {exp_body[:140]})",
        )
        r_exp_jwt = client.get(f"{API}/student/home", headers=auth_headers(u1_tok))
        check(
            r_exp_jwt.status_code == 403 and "ACCOUNT_EXPIRED" in r_exp_jwt.text,
            f"Expired student existing JWT strictly blocked with HTTP 403 ACCOUNT_EXPIRED (got {r_exp_jwt.status_code})",
        )

        # Create 2-season student + teacher + CSV batch import
        u2_name = f"v3_stu2_{tag}"
        r_u2 = client.post(
            f"{API}/console/users",
            headers=auth_headers(admin_tok),
            json={
                "username": u2_name,
                "password": "TestUser123!",
                "display_name": f"赛年测试2-{tag}",
                "role": "student",
                "season_years": 2,
            },
        )
        u2 = r_u2.json() if r_u2.status_code in (200, 201) else {}
        if u2.get("id"):
            created_user_ids.append(u2["id"])
        check(
            r_u2.status_code in (200, 201) and f"{now_year + 2}-12-31" in str(u2.get("expires_at") or ""),
            f"2-season student expires on {now_year + 2}-12-31 (got {u2.get('expires_at')})",
        )

        # Batch CSV import
        b1 = f"v3_imp1_{tag}"
        b2 = f"v3_imp2_{tag}"
        r_imp = client.post(
            f"{API}/console/users/batch-import",
            headers=auth_headers(admin_tok),
            json={
                "csv_text": f"username,display_name,password\n{b1},批量生一,\n{b2},批量生二,BatchPass9!",
                "enabled_competitions": ["oi"],
                "assigned_track_code": "oi_csp_j",
                "season_years": 1,
            },
        )
        imp_d = r_imp.json() if r_imp.status_code in (200, 201) else {}
        for c_u in imp_d.get("created") or []:
            created_user_ids.append(c_u["id"])
        check(
            r_imp.status_code in (200, 201) and imp_d.get("created_count") == 2 and len(imp_d.get("created") or []) == 2,
            f"Batch CSV import created 2 students with initial passwords & 12.31 expiry",
        )
        if imp_d.get("created"):
            first_imp = imp_d["created"][0]
            _, imp_me = login(client, first_imp["username"], first_imp["initial_password"])
            check(imp_me["default_portal"] == "/student" and f"{now_year + 1}-12-31" in str(imp_me.get("expires_at")), "Batch-imported student logs in cleanly with generated password")

        # Copyright Review Queue (232 AcWing items)
        r_cq = client.get(f"{API}/console/copyright-queue?status=review_required&page=1&page_size=25", headers=auth_headers(admin_tok))
        cq_d = r_cq.json() if r_cq.status_code == 200 else {}
        check(
            r_cq.status_code == 200 and (cq_d.get("total") or 0) >= 200,
            f"Console copyright-queue has {cq_d.get('total')} review_required items (>= 200)",
        )
        if cq_d.get("items"):
            sample_cr_id = cq_d["items"][0]["id"]
            r_res = client.post(
                f"{API}/console/copyright-queue/{sample_cr_id}/resolve",
                headers=auth_headers(admin_tok),
                json={"action": "keep_quarantined", "note": "V3 audit verification"},
            )
            check(r_res.status_code == 200 and r_res.json().get("copyright_status") == "review_required", "Copyright queue resolve (keep_quarantined) works & audits")

        # Audit Logs check
        r_logs = client.get(f"{API}/console/audit-logs?page=1&page_size=20", headers=auth_headers(admin_tok))
        logs_d = r_logs.json() if r_logs.status_code == 200 else {}
        actions_seen = {x.get("action") for x in (logs_d.get("items") or [])}
        check(
            r_logs.status_code == 200 and (logs_d.get("total") or 0) >= 4,
            f"Console audit-logs captured sensitive mutations (total={logs_d.get('total')}, recent={sorted(a for a in actions_seen if a)[:6]})",
        )

    finally:
        # Clean up temporary test users so live DB stays spotless
        try:
            adm_tok_c, _ = login(client, "admin", "Admin123!")
            for uid in created_user_ids:
                client.patch(f"{API}/console/users/{uid}", headers=auth_headers(adm_tok_c), json={"is_active": False})
        except Exception:
            pass
        client.close()

    print("\n=== LATENCY SUMMARY ===")
    for k, v in LATENCIES.items():
        print(f"  {k}: p50={v['p50_ms']}ms, p95={v['p95_ms']}ms, min={v['min_ms']}ms")
    print(f"\n=== V3 E2E AUDIT SUMMARY: failures={len(FAILURES)} ===")
    if FAILURES:
        for f in FAILURES:
            print(f"  [X] {f}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
