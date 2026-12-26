# 智竞学堂 V3 API Contract — Three Portals, Mixed Diagnostic, 68-Node PPT Studio & Institutional Console

> **Version**: `v3.0.0` (100% additive & backward-compatible with V1 `api-contract.md` and V2 `api-contract-v2.md`)
> **Base Prefix**: `/api/v1`
> **Auth**: `Authorization: Bearer <jwt>` (except `/auth/login`, `/auth/register`, `/health`, and `/public/parent-report/{token}`)

---

## 1. Auth, Portal Routing & Season-Year (`12.31`) Expiry Enforcement

### 1.1 `POST /api/v1/auth/login` & `GET /api/v1/auth/me`
`user` object includes all V1/V2 fields **plus** the following V3 fields:

```json
{
  "id": "uuid",
  "tenant_id": "uuid",
  "username": "student",
  "display_name": "林小码",
  "role": "student",
  "email": "student@example.com",
  "campus_id": "uuid",
  "campus_name": "总校区",
  "enabled_competitions": ["oi"],
  "assigned_track_code": "oi_csp_j",
  "target_track_code": "oi_csp_j",
  "expires_at": "2027-12-31T23:59:59+08:00",
  "days_until_expiry": 370,
  "default_portal": "/student",
  "oi_rating": 850,
  "impl_rating": 850,
  "model_rating": 850,
  "thinking_rating": 850,
  "opt_rating": 850,
  "theory_rating": 850,
  "stage_label": "Phase 1 · 思维与基础建模",
  "active_bootcamp_id": "uuid-or-null",
  "active_exam_attempt_id": "uuid-or-null"
}
```

- `default_portal` mapping:
  - `student` -> `"/student"`
  - `coach` / `content_author` -> `"/teacher"`
  - `super_admin` -> `"/console"`
- **Conditional OI/LLM Switch**: Frontend shows subject switcher **ONLY** when `user.enabled_competitions.length > 1`. Demo `student` defaults to `["oi"]`.
- **Season-Year (`12.31`) Expiry Rule**:
  - Competition seasons always expire at `YYYY-12-31T23:59:59+08:00` (Asia/Shanghai).
  - New student with `season_years=N` -> `(current_year + N)-12-31 23:59:59+08:00` (e.g. 2026 + 1 -> `2027-12-31`, +2 -> `2028-12-31`).
  - Renewing an active student whose `expires_at` is in future year `Y` by `+N` years -> `(Y + N)-12-31 23:59:59+08:00`.
  - When `user.role == "student"` and `expires_at < now()`, BOTH `POST /api/v1/auth/login` AND any JWT-authenticated endpoint immediately return **HTTP 403**:
    ```json
    {
      "detail": "ACCOUNT_EXPIRED",
      "code": "ACCOUNT_EXPIRED",
      "expires_at": "2025-12-31T23:59:59+08:00",
      "message": "账号赛年有效期已到期，请联系老师续期"
    }
    ```

---

## 2. Student Portal APIs (`/api/v1/student/*` & Clean Problems)

### 2.1 `GET /api/v1/student/home`
Single ultra-clean payload powering `/student` (Zero clutter, ONE CTA, optional active bootcamp schedule):

```json
{
  "student": {
    "id": "uuid",
    "username": "student",
    "display_name": "林小码",
    "oi_rating": 850,
    "stage_label": "Phase 1 · 思维与基础建模",
    "assigned_track_code": "oi_csp_j",
    "enabled_competitions": ["oi"],
    "campus_name": "总校区",
    "expires_at": "2027-12-31T23:59:59+08:00",
    "days_until_expiry": 370
  },
  "current_stage": {
    "phase": 1,
    "code": "phase_1",
    "title": "Phase 1 · 思维与基础建模",
    "target_exam": "GESP 3–4 级",
    "oi_rating": 850,
    "rating_target": 1100,
    "core_green_rate": 40.0,
    "core_green_count": 4,
    "core_total_count": 10,
    "next_stage_title": "Phase 2 · 普及核心算法",
    "dual_condition_met": false
  },
  "radar_5dim": [
    { "key": "impl", "dimension": "代码实现", "rating": 850, "score": 18, "full_mark": 100 }
  ],
  "today_progress": {
    "solved_today": 2,
    "target_daily": 3,
    "open_mistakes": 1,
    "due_reviews": 1,
    "mastered_nodes": 5,
    "total_nodes": 68
  },
  "primary_cta": {
    "step": "学",
    "title": "继续学习：二分答案与单调性",
    "subtitle": "Phase 2 · 完成讲义与随堂检验后自动解锁智能练题",
    "route": "/student/learn",
    "node_id": "uuid",
    "lesson_id": "uuid",
    "problem_id": null,
    "exam_id": null
  },
  "phase_summary": [
    {
      "phase": 0,
      "title": "Phase 0 · C++ 编程启蒙",
      "subtitle": "GESP 1–2 级",
      "total_nodes": 12,
      "mastered_nodes": 5,
      "learning_nodes": 2,
      "avg_mastery": 54.2
    }
  ],
  "active_bootcamp": {
    "id": "uuid",
    "name": "CSP-J 一等 12 天暑期冲刺营",
    "target_award_name": "CSP-J 一等奖",
    "current_day": 1,
    "total_days": 12,
    "tier": "B",
    "feasibility": "reachable",
    "sub_goal": "冲击 CSP-J 一等 (T1+T2 满分 + T3 部分分)",
    "award_readiness": 58.4,
    "placement_completed": true,
    "upsolve_count": 1,
    "today_plan": {
      "day_index": 1,
      "day_type": "study",
      "theme": "核心专题攻坚",
      "blocks": []
    }
  }
}
```

### 2.2 `GET /api/v1/student/curriculum-68`
Returns **ALL 68 canonical OI nodes** explicitly grouped by Phases 0–5:

```json
{
  "total_nodes": 68,
  "mastered_count": 5,
  "learning_count": 3,
  "current_node_id": "uuid",
  "phases": [
    {
      "phase": 0,
      "title": "Phase 0 · C++ 编程启蒙",
      "subtitle": "GESP 1–2 级",
      "total_nodes": 12,
      "mastered_nodes": 5,
      "nodes": [
        {
          "id": "uuid",
          "code": "p0_01_io_variables",
          "title": "变量、数据类型与格式化输入输出",
          "category": "语法基础",
          "phase": 0,
          "gesp_level": 1,
          "difficulty": 1,
          "estimated_hours": 2.0,
          "summary": "...",
          "mastery_score": 85.0,
          "status": "mastered",
          "unlocked": true,
          "auto_skipped": true,
          "lesson_id": "uuid",
          "lesson_title": "...",
          "lesson_completed": true,
          "quick_check_passed": true,
          "slides_count": 13,
          "has_pptx": true,
          "pptx_prebuilt": true,
          "example_count": 2,
          "practice_count": 18
        }
      ]
    }
  ]
}
```

### 2.3 `GET /api/v1/problems` (V3 Clean Pool & Authoritative Sorting)
- Always excludes `is_archived=true` (staff may optionally pass `?include_archived=true`).
- Optional new filter: `?role=example|practice`.
- Default sort order:
  1. `quality_tier`: `S` -> `A` -> `B`
  2. `source_series` authority: `ccf_gesp` -> `ccf_csp_j` -> `ccf_csp_s` -> `ccf_noip` -> `atcoder_abc` -> `atcoder_edpc` -> `cses` -> `usaco` -> `codeforces` -> `joi` -> `classic_original` -> `mock_exam` -> others
  3. `difficulty_rating ASC`, `pid ASC`
- Every item also returns `"is_archived": false`.

---

## 3. Real Mixed Objective + C++ Coding Diagnostic (`测`)

### 3.1 `GET /api/v1/diagnostic/presets`
Returns the 4 realistic duration presets, student's recommended preset, any active unexpired session, and recent submitted sessions:

```json
{
  "recommended_preset": "csp_j_90",
  "presets": [
    {
      "code": "beginner_45",
      "name": "入门语法综合测",
      "duration_minutes": 45,
      "objective_count": 8,
      "coding_count": 2,
      "objective_max_score": 40,
      "coding_max_score": 60,
      "target_phases": [0, 1],
      "audience": "新生入班 / GESP 1–2 级定级",
      "description": "8 道语法/读程客观题（40分）+ 2 道 C++ 编程题（60分）"
    },
    {
      "code": "csp_j_90",
      "name": "普及组综合定级测",
      "duration_minutes": 90,
      "objective_count": 10,
      "coding_count": 3,
      "objective_max_score": 40,
      "coding_max_score": 60,
      "target_phases": [0, 1, 2],
      "audience": "GESP 3–6 级 / CSP-J 摸底定级",
      "description": "10 道初赛高频客观题（40分）+ 3 道阶梯 C++ 编程题（60分）"
    },
    {
      "code": "csp_s_120",
      "name": "提高组综合定级测",
      "duration_minutes": 120,
      "objective_count": 6,
      "coding_count": 3,
      "objective_max_score": 30,
      "coding_max_score": 70,
      "target_phases": [2, 3, 4],
      "audience": "GESP 7–8 级 / CSP-S / NOIP 定级",
      "description": "6 道数据结构/图论/复杂度客观题（30分）+ 3 道提高 C++ 编程题（70分）"
    },
    {
      "code": "unit_30",
      "name": "阶段查漏快测",
      "duration_minutes": 30,
      "objective_count": 4,
      "coding_count": 1,
      "objective_max_score": 40,
      "coding_max_score": 60,
      "target_phases": [1, 2],
      "audience": "阶段查漏补缺",
      "description": "4 道阶段核心概念客观题（40分）+ 1 道实战 C++ 编程题（60分）"
    }
  ],
  "active_session": null,
  "recent_sessions": []
}
```

### 3.2 `POST /api/v1/diagnostic/sessions/start`
Request:
```json
{
  "preset": "beginner_45",
  "phase": null,
  "resume": false
}
```
Response (`201` or `200` if resumed):
```json
{
  "id": "session-uuid",
  "preset": "beginner_45",
  "preset_name": "入门语法综合测",
  "duration_minutes": 45,
  "status": "in_progress",
  "started_at": "2026-12-26T06:10:00Z",
  "ends_at": "2026-12-26T06:55:00Z",
  "objective_max_score": 40,
  "coding_max_score": 60,
  "max_score": 100,
  "objective_score": 0,
  "coding_score": 0,
  "total_score": 0,
  "objective_items": [
    {
      "item_id": "obj_1",
      "problem_id": "uuid",
      "question_id": "1",
      "node_id": "uuid",
      "node_title": "变量、数据类型与格式化输入输出",
      "title": "...",
      "prompt_md": "...",
      "type": "single",
      "options": [{ "key": "A", "text": "..." }],
      "points": 5
    }
  ],
  "coding_problems": [
    {
      "id": "prob-uuid",
      "pid": "P...",
      "slug": "...",
      "title": "...",
      "node_id": "uuid",
      "node_title": "...",
      "difficulty_rating": 800,
      "source_series": "ccf_gesp",
      "content_md": "...",
      "samples": [{ "input": "...", "output": "..." }],
      "time_limit_ms": 1000,
      "memory_limit_mb": 256,
      "languages": ["cpp17", "cpp20", "cpp14", "python3"],
      "starter_code": { "cpp17": "..." },
      "session_points": 30,
      "best_verdict": null,
      "best_raw_score": 0,
      "best_scaled_score": 0,
      "last_submission_id": null
    }
  ],
  "saved_objective_answers": {},
  "report": null
}
```

### 3.3 `GET /api/v1/diagnostic/sessions/{session_id}`
Returns the same session payload (including `report` once `status == "submitted"`).

### 3.4 `POST /api/v1/diagnostic/sessions/{session_id}/run-code`
Request: `{ "problem_id": "uuid", "language": "cpp17", "code": "...", "stdin": "..." }`
Response: live `hydro-judge` `/api/run` output `{ status, stdout, stderr, compile_output, time_ms, memory_kb }`.

### 3.5 `POST /api/v1/diagnostic/sessions/{session_id}/submit-code`
Request: `{ "problem_id": "uuid", "language": "cpp17", "code": "..." }`
Response:
```json
{
  "submission": {
    "id": "sub-uuid",
    "problem_id": "uuid",
    "verdict": "AC",
    "score": 100,
    "max_score": 100,
    "time_ms": 4,
    "memory_kb": 3200,
    "compile_output": "",
    "details": { "cases": [], "summary": "AC · 100/100 分 (4ms)" }
  },
  "session_problem_status": {
    "problem_id": "uuid",
    "best_verdict": "AC",
    "best_raw_score": 100,
    "best_scaled_score": 30,
    "session_points": 30,
    "last_submission_id": "sub-uuid"
  },
  "coding_score": 30,
  "coding_max_score": 60
}
```

### 3.6 `POST /api/v1/diagnostic/sessions/{session_id}/finish`
Request:
```json
{
  "objective_answers": {
    "obj_1": "A",
    "obj_2": ["A", "C"],
    "obj_3": "42"
  }
}
```
Response:
```json
{
  "session_id": "uuid",
  "preset": "beginner_45",
  "preset_name": "入门语法综合测",
  "status": "submitted",
  "objective_score": 35,
  "objective_max_score": 40,
  "coding_score": 60,
  "coding_max_score": 60,
  "total_score": 95,
  "max_score": 100,
  "accuracy": 95.0,
  "oi_rating": 1020,
  "stage_label": "Phase 1 · 思维与基础建模",
  "radar_5dim": [],
  "objective_results": [
    {
      "item_id": "obj_1",
      "node_id": "uuid",
      "node_title": "...",
      "correct": true,
      "user_answer": "A",
      "correct_answer": "A",
      "points": 5,
      "earned": 5,
      "explanation": "..."
    }
  ],
  "coding_results": [
    {
      "problem_id": "uuid",
      "pid": "...",
      "title": "...",
      "node_id": "uuid",
      "node_title": "...",
      "verdict": "AC",
      "raw_score": 100,
      "scaled_score": 30,
      "session_points": 30,
      "submission_id": "sub-uuid"
    }
  ],
  "updated_nodes": [
    { "node_id": "uuid", "node_title": "...", "old_mastery": 0.0, "new_mastery": 85.0, "status": "mastered" }
  ],
  "recommended_start_node": { "id": "uuid", "code": "...", "title": "...", "mastery_score": 40.0 }
}
```

---

## 4. Teacher Portal APIs (`/api/v1/teacher/*` & Batch Class/Bootcamp)

RBAC: `coach`, `content_author`, `super_admin`.

### 4.1 Student Pool Picker & Class / Bootcamp Batch Enrollment
- **`GET /api/v1/teacher/student-pool`**:
  - Query: `q`, `campus_id`, `phase` (`0..5`), `unassigned_only` (`bool`), `exclude_class_id`, `exclude_bootcamp_id`, `page=1`, `page_size=30`.
  - Response: `{ items: [{ id, username, display_name, campus_id, campus_name, oi_rating, stage_label, assigned_track_code, enabled_competitions, expires_at, days_until_expiry, class_ids, class_names }], total, page, page_size }`.
- **`POST /api/v1/coach/classes`** (`201`):
  - Request: `{ "name": "CSP-J 春季提高班", "track_code": "oi_csp_j", "campus_id": null }`
  - Response: `{ id, name, track_code, campus_id, student_count: 0 }`.
- **`POST /api/v1/coach/classes/{class_id}/students/batch`**:
  - Request: `{ "student_ids": ["uid1", "uid2"] }`
  - Response: `{ ok: true, added_count: 2, total_students: 5 }`.
- **`DELETE /api/v1/coach/classes/{class_id}/students/{student_id}`**:
  - Response: `{ ok: true }`.
- **`POST /api/v1/bootcamps/{bootcamp_id}/enroll-batch`**:
  - Request: `{ "student_ids": ["uid1", "uid2"] }`
  - Response: `{ ok: true, enrolled_count: 2, total_members: 4 }`.
- **`PATCH /api/v1/teacher/students/{student_id}/stage`**:
  - Request: `{ "assigned_track_code": "oi_csp_j", "learning_pace": "junior", "oi_rating": null }`
  - Response: `{ ok: true, student_id, assigned_track_code, oi_rating, stage_label }`.

### 4.2 68-Node Courseware & PPT Studio
- **`GET /api/v1/teacher/curriculum-68`**:
  - Same 6-phase 68-node response shape as `/student/curriculum-68`, enriched with `knowledge_len`, `s_count`, `pptx_download_url`, `updated_at` on each node.
- **`PUT /api/v1/teacher/lessons/{lesson_id}`** (also accepts `PATCH`):
  - Request: `{ title?, story_md?, knowledge_md?, slides_md?, quick_checks?, interactive_blocks?, video_url?, estimated_minutes?, rebuild_pptx?: true }`
  - Response: `{ ok: true, id, node_id, title, slides_count, has_pptx, pptx_download_url }`.
- **`POST /api/v1/teacher/lessons/{lesson_id}/ai-generate-ppt`**:
  - Request: `{ "focus_notes": "", "target_slides": 12, "rebuild_knowledge": true, "rebuild_pptx": true }`
  - Uses configured `purpose="authoring"` provider (or rich deterministic 12-slide OI template fallback), updates `slides_md` (+ `knowledge_md`), and builds styled `.pptx`.
  - Response: `{ ok: true, lesson_id, title, slides_count, slides_md, knowledge_md, pptx_download_url, provider_used }`.
- **`POST /api/v1/admin/lessons/batch-build-pptx`**:
  - RBAC: `coach`, `content_author`, `super_admin`.
  - Request (optional JSON): `{ "only_missing": false, "node_codes": null }`.
  - Response: `{ ok: true, built_count: 68, skipped_count: 0, total_lessons: 68, results: [{ lesson_id, node_code, slide_count, file_size_bytes }] }`.

### 4.3 Parent Read-Only Share Links & Public Report
- **`POST /api/v1/teacher/students/{student_id}/parent-report-link`** (`201`):
  - Request: `{ "expires_days": 30 }`
  - Response: `{ id, student_id, token, share_path: "/parent-report/<token>", expires_at, revoked: false, created_at }`.
- **`GET /api/v1/teacher/students/{student_id}/parent-report-links`**:
  - Response: `[{ id, student_id, token, share_path, expires_at, revoked, created_at }]`.
- **`DELETE /api/v1/teacher/parent-report-links/{link_id}`**:
  - Response: `{ ok: true, id, revoked: true }`.
- **`GET /api/v1/public/parent-report/{token}`** (**NO AUTH REQUIRED**):
  - Returns `404` if unknown token, `410` if revoked or expired.
  - Response `200`:
    ```json
    {
      "student": {
        "display_name": "林小码",
        "stage_label": "Phase 1 · 思维与基础建模",
        "oi_rating": 850,
        "campus_name": "总校区",
        "assigned_track_code": "oi_csp_j"
      },
      "radar_5dim": [],
      "curriculum_progress": {
        "mastered_nodes": 5,
        "learning_nodes": 3,
        "total_nodes": 68,
        "overall_pct": 7.4,
        "phases": []
      },
      "recent_exams": [],
      "pitfall_checklist": [],
      "bootcamp_readiness": null,
      "generated_at": "2026-12-26T06:30:00Z",
      "expires_at": "2027-01-25T06:30:00Z"
    }
    ```

---

## 5. Super Admin Console APIs (`/api/v1/console/*`, STRICT `super_admin` RBAC)

All mutating actions record an entry in `audit_logs`. Non-`super_admin` callers receive HTTP `403`.

### 5.1 Global Ops Dashboard & Audit Logs
- **`GET /api/v1/console/overview`**:
  ```json
  {
    "counts": {
      "campuses": 1,
      "teachers": 2,
      "students": 15,
      "active_students": 14,
      "expiring_30d": 2,
      "expired_students": 1,
      "classes": 3,
      "active_bootcamps": 1,
      "total_problems": 5814,
      "active_clean_problems": 5576,
      "quarantined_problems": 232,
      "archived_problems": 6,
      "exam_reserved_problems": 225,
      "total_submissions": 120,
      "submissions_24h": 15
    },
    "expiring_students": [],
    "ai_usage": {
      "total_tokens_7d": 12000,
      "total_tokens_24h": 2400,
      "calls_24h": 12,
      "by_purpose": [{ "purpose": "tutor", "tokens": 1800, "calls": 9 }]
    },
    "system_health": {
      "db": "ok",
      "redis": "ok",
      "judge": "ok",
      "disk_free_gb": 24.8,
      "disk_total_gb": 40.0,
      "disk_used_pct": 38.0
    },
    "recent_audit_logs": []
  }
  ```
- **`GET /api/v1/console/audit-logs`**:
  - Query: `action`, `actor_username`, `page=1`, `page_size=30`.
  - Response: `{ items: [{ id, actor_id, actor_username, action, target_type, target_id, detail, created_at }], total, page, page_size }`.

### 5.2 Account Center & Season-Year (`12.31`) Lifecycle
- **`GET /api/v1/console/users`**:
  - Query: `role`, `campus_id`, `q`, `is_active`, `expiring_within_days`, `expired` (`bool`), `page=1`, `page_size=25`.
  - Response: `{ items: [...], total, page, page_size, summary: { total_users, active_students, teachers, expiring_30d, expired_count } }`.
- **`POST /api/v1/console/users`** (`201`):
  - Request:
    ```json
    {
      "username": "stu_2027_01",
      "password": "Password123!",
      "display_name": "张三",
      "email": null,
      "role": "student",
      "campus_id": "uuid-or-null",
      "enabled_competitions": ["oi"],
      "assigned_track_code": "oi_csp_j",
      "learning_pace": "junior",
      "season_years": 1,
      "custom_end_year": null,
      "expires_at": null,
      "class_id": null
    }
    ```
- **`PATCH /api/v1/console/users/{user_id}`**:
  - Request (all optional): `{ display_name, email, role, campus_id, enabled_competitions, assigned_track_code, learning_pace, oi_rating, is_active, season_years, custom_end_year, expires_at, new_password }`.
- **`POST /api/v1/console/users/{user_id}/renew`**:
  - Request: `{ "season_years": 1, "custom_end_year": null }`
  - Response: updated console user object with new `YYYY-12-31T23:59:59+08:00` `expires_at`.
- **`POST /api/v1/console/users/{user_id}/reset-password`**:
  - Request: `{ "new_password": null }` (optional; auto-generates strong temporary password if omitted).
  - Response: `{ ok: true, user_id, username, temporary_password }`.
- **`POST /api/v1/console/users/batch-import`** (`201`):
  - Request:
    ```json
    {
      "csv_text": "username,display_name,password\nstu01,王小明,\nstu02,李小红,Pass1234!",
      "rows": null,
      "campus_id": null,
      "class_id": null,
      "enabled_competitions": ["oi"],
      "assigned_track_code": "oi_csp_j",
      "season_years": 1,
      "custom_end_year": null
    }
    ```
  - Response: `{ created_count, skipped_count, created: [{ id, username, display_name, initial_password, expires_at, assigned_track_code }], skipped: [{ line, username, reason }] }`.

### 5.3 Multi-Campus Management
- **`GET /api/v1/console/campuses`**: `[{ id, name, code, address, is_active, teacher_count, student_count, class_count, created_at }]`.
- **`POST /api/v1/console/campuses`** (`201`): `{ name, code, address?, is_active? }`.
- **`PATCH /api/v1/console/campuses/{campus_id}`**: `{ name?, address?, is_active? }`.

### 5.4 Copyright Review Queue (232 Quarantined AcWing Items)
- **`GET /api/v1/console/copyright-queue`**:
  - Query: `status` (`review_required|archived|all`, default `review_required`), `q`, `page=1`, `page_size=25`.
  - Response: `{ items: [...], total, page, page_size, summary: { review_required_count, archived_count, exam_reserved_count, clean_active_count } }`.
- **`POST /api/v1/console/copyright-queue/{problem_id}/resolve`**:
  - Request: `{ "action": "archive" | "approve_clean" | "keep_quarantined", "note": "" }`
  - Response: `{ ok: true, problem_id, copyright_status, is_archived }`.

---

## 6. Curator V3 Bulk Reorg Extensions (`POST /api/v1/admin/migrate/bulk-import` & `PATCH /api/v1/admin/problems/{id}`)
- `BulkMigrateRequest` additionally accepts:
  - `archive_slugs: list[str]` (archives legacy V1 stub problems idempotently: `is_archived = True`).
  - `problems[*].is_archived: bool` (optional).
  - `lesson_overlays[*].quick_checks` and `lesson_overlays[*].interactive_blocks` (optional, allowing V3 68-node rich courseware sync across all 68 nodes!).
- `ProblemUpdateRequest` (`PATCH /api/v1/admin/problems/{problem_id}`) additionally accepts `is_archived: bool | None`.
