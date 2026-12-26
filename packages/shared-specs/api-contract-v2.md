# API & Hydro Judge Contract (`v2` — Closed-Loop OI + Multi-Source Authoring + AI Smart Bootcamp)

> Authoritative V2 contract for `@frontend`, `@backend`, `@infra`, `@curator`, and `@auditor`.
> Extends `packages/shared-specs/api-contract.md` (`v1`) **100% backward-compatibly**.
> Base REST path: `/api/v1` | WebSocket path: `/ws`

---

## 1. Canonical 68-Node Multi-Track Model & Profile Extensions

### 1.1 Updated `UserProfile` (`/auth/login`, `/auth/me`, `PATCH /auth/me`)
Adds V2 student 5-dim profile fields (all additive to V1):
```json
{
  "id": "uuid",
  "tenant_id": "uuid",
  "username": "student",
  "display_name": "张小明",
  "role": "student",
  "email": "student@demo.local",
  "target_track_code": "oi_csp_j",
  "exam_target_date": "2026-10-18",
  "active_exam_attempt_id": null,
  "oi_rating": 1180,
  "impl_rating": 1220,
  "model_rating": 1140,
  "thinking_rating": 1160,
  "opt_rating": 1090,
  "theory_rating": 1250,
  "learning_pace": "junior",
  "study_mode": "foundation",
  "sprint_target_tier": "T1_T2",
  "stage_label": "Phase 2 · 普及核心算法",
  "active_bootcamp_id": null
}
```
- `PATCH /api/v1/auth/me` accepts: `{ display_name?, target_track_code?, exam_target_date?, learning_pace?: "primary"|"junior"|"senior", study_mode?: "foundation"|"sprint", sprint_target_tier?: "T1_T2"|"T3_T4"|"ALL" }`.

### 1.2 Goal Track Views & Shared Canonical 68-Node DAG
- **5 OI Goal Views** (all mapped onto the single canonical 68-node backbone via `goal_track_nodes`, sharing `user_mastery`):
  - `oi_gesp` (supports optional `?gesp_level=1..8`)
  - `oi_csp_j` (Phase 0–2)
  - `oi_csp_s` (Phase 2–3)
  - `oi_noip` (Phase 3–4)
  - `oi_provincial` (Phase 4–5)
- **2 LLM Tracks**: `llm_agent_innov`, `llm_engineering_noai` (unchanged; inherit the V2 4-step UI shell).

### `GET /api/v1/tracks/{track_code}/graph`
Query: `?gesp_level=1..8&phase=0..5` (optional).
Each node in `nodes[]` adds:
```json
{
  "id": "uuid",
  "code": "p2_binary_answer",
  "title": "二分答案建模专题",
  "phase": 2,
  "gesp_level": 5,
  "estimated_hours": 3.0,
  "category": "基础算法",
  "difficulty": 3,
  "exam_weight": 95,
  "position_x": 320,
  "position_y": 180,
  "summary": "...",
  "lesson_count": 1,
  "problem_count": 18,
  "example_count": 2,
  "practice_count": 16,
  "mastery_score": 82.0,
  "status": "mastered",
  "unlocked": true,
  "unlock_source": "normal",
  "auto_skipped": true,
  "quick_check_passed": true,
  "next_review_at": null
}
```

---

## 2. 「测 → 学 → 练 → 考」Closed-Loop & 4-Dimensional Adaptive Engine

### `GET /api/v1/adaptive/closed-loop`
Query: `?track_code=oi_csp_j&competition=oi`
Response `200` (One-screen Student Home payload):
```json
{
  "stage": {
    "phase": 2,
    "code": "phase_2",
    "title": "Phase 2 · 普及核心算法",
    "target_exam": "GESP 5–6 级 / CSP-J 一等",
    "oi_rating": 1180,
    "next_stage_title": "Phase 3 · 提高核心算法",
    "core_green_rate": 64.3,
    "core_green_count": 9,
    "core_total_count": 14,
    "rating_target": 1450,
    "dual_condition_met": false
  },
  "profile": {
    "oi_rating": 1180,
    "impl_rating": 1220,
    "model_rating": 1140,
    "thinking_rating": 1160,
    "opt_rating": 1090,
    "theory_rating": 1250,
    "learning_pace": "junior",
    "study_mode": "foundation",
    "sprint_target_tier": "T1_T2"
  },
  "radar_5dim": [
    { "key": "impl", "dimension": "代码实现力", "rating": 1220, "score": 61, "full_mark": 100 },
    { "key": "model", "dimension": "算法模型力", "rating": 1140, "score": 57, "full_mark": 100 },
    { "key": "thinking", "dimension": "思维构造力", "rating": 1160, "score": 58, "full_mark": 100 },
    { "key": "opt", "dimension": "复杂度优化力", "rating": 1090, "score": 55, "full_mark": 100 },
    { "key": "theory", "dimension": "初赛理论力", "rating": 1250, "score": 63, "full_mark": 100 }
  ],
  "primary_action": {
    "step": "learn",
    "title": "精学：二分答案建模专题",
    "subtitle": "完成 4 件套课件与 2 题随堂确认，解锁精准闯关",
    "node_id": "uuid",
    "node_title": "二分答案建模专题",
    "target_id": "lesson_uuid",
    "route": "/lessons/lesson_uuid",
    "reason": "当前最优先未掌握核心节点"
  },
  "track_view": {
    "id": "uuid",
    "code": "oi_csp_j",
    "name": "CSP-J 普及组",
    "competition": "oi",
    "mastered_nodes": 9,
    "total_nodes": 36,
    "percent": 25.0,
    "auto_skipped_count": 9
  },
  "roadmap_nodes": [
    {
      "id": "uuid",
      "code": "p2_binary_answer",
      "title": "二分答案建模专题",
      "phase": 2,
      "gesp_level": 5,
      "category": "基础算法",
      "mastery_score": 45.0,
      "status": "weak",
      "unlocked": true,
      "unlock_source": "normal",
      "auto_skipped": false,
      "quick_check_passed": false,
      "lesson_id": "lesson_uuid",
      "problem_count": 12
    }
  ],
  "stats": {
    "solved_count": 14,
    "due_reviews_count": 2,
    "pitfalls_count": 3,
    "ai_tokens_used_today": 1200,
    "ai_tokens_limit_today": 50000
  },
  "active_bootcamp": null,
  "active_exam_lock": { "locked": false, "attempt_id": null, "exam_id": null }
}
```
> `primary_action.step`: `"diagnose" | "learn" | "practice" | "exam"`.

### `GET /api/v1/adaptive/next-problem` (4-Gate Adaptive Recommender)
Query: `?node_id=&track_code=&study_mode=foundation|sprint&sprint_tier=T1_T2|T3_T4|ALL&exclude_ids=id1,id2`
- **Hard Exclusions**: NEVER recommends problems containing `"exam_reserved"` in `usage_pools`, NEVER recommends `copyright_status == "review_required"`.
- **Gate 1 (Multi-Solution Prerequisite Gate)**: Problem unlocks iff AT LEAST ONE solution in `problem_solutions` (or problem's required nodes) has all non-target nodes at `mastery_score >= 60` (or node unlocked via override).
- **Gate 2 (`T1 -> T2 -> T3 -> T4`)**: Selects cognitive tier from target node mastery & streak.
- **Gate 3 (5-Dim Weakest Skill Match)**: Scores candidates by alignment with student's weakest dimension (`impl/model/thinking/opt/theory`).
- **Gate 4 (ZPD 65–75% Target Difficulty + 20% Ebbinghaus Interleave)**: Matches `oi_rating` + streak adjustment, interleaving overdue mastered nodes at ~20% cadence.

Response `200`:
```json
{
  "problem": { "...ProblemDetail..." },
  "recommendation": {
    "mode": "foundation",
    "gate1_unlocked_via_solution": "二分答案 + 贪心校验",
    "gate2_cognitive_level": "T2",
    "gate3_target_dimension": "opt",
    "gate3_target_dimension_label": "复杂度优化力",
    "gate4_target_rating": 1220,
    "problem_rating": 1200,
    "estimated_pass_prob": 0.72,
    "is_review": false,
    "reason": "前置已达标 · T2 情境变式 · 强化复杂度优化力"
  },
  "alternatives": [ "...up to 3 ProblemListItem objects..." ]
}
```

### `POST /api/v1/adaptive/nodes/{node_id}/jump-test`
- **Start**: Request `{ "action": "start" }` ->
  Response `200`: `{ "node_id": "uuid", "node_title": "...", "pass_threshold": 80, "questions": [ "...2-3 objective/coding ProblemDetail objects..." ] }`
- **Submit**: Request `{ "action": "submit", "answers": { "<problem_id>": { ... } } }` ->
  Response `200`: `{ "passed": true, "score": 100, "max_score": 100, "accuracy": 100.0, "mastery_score": 85.0, "unlocked_node_ids": ["uuid"] }`

### 1-Second Post-AC Mistake Reflection & Personal Pitfall Checklist
- `POST /api/v1/mistakes/reflect`
  Request: `{ "problem_id": "uuid", "submission_id"?: "uuid", "tag": "idea_stuck" | "boundary_bug" | "overflow_oob" | "complexity_tle", "note"?: string }`
  Response `201`: `{ "id": "uuid", "problem_id": "uuid", "tag": "overflow_oob", "label": "忘开 long long 或越界", "created_at": "..." }`
- `GET /api/v1/mistakes/pitfalls`
  Response `200`:
  ```json
  {
    "total_reflections": 5,
    "items": [
      {
        "tag": "overflow_oob",
        "label": "忘开 long long 或越界",
        "count": 3,
        "advice": "写代码前先核对数据范围是否超 2e9，数组上限多开 +10。",
        "recent_problems": [{ "problem_id": "uuid", "title": "...", "note": "", "created_at": "..." }]
      }
    ]
  }
  ```

---

## 3. 「学」4-Piece Courseware, Web PPT, `.pptx` & Multi-Solution 6-Part Examples

### `GET /api/v1/lessons/{lesson_id}`
Response `200` extends V1 with:
```json
{
  "id": "uuid",
  "node_id": "uuid",
  "node_title": "二分答案建模专题",
  "track_code": "oi_csp_j",
  "competition": "oi",
  "title": "二分答案建模专题",
  "content_md": "...",
  "story_md": "### 场景导入\n...",
  "knowledge_md": "## 核心知识与避坑\n...",
  "slides_md": "# 二分答案\n---\n## 核心模板\n...",
  "has_pptx": true,
  "pptx_download_url": "/api/v1/lessons/{lesson_id}/pptx",
  "quick_checks": [
    { "id": "qc1", "type": "select", "prompt": "...", "choices": ["A. ...", "B. ...", "C. ...", "D. ..."] }
  ],
  "quick_check_passed": false,
  "interactive_blocks": [],
  "video_url": null,
  "estimated_minutes": 45,
  "completed": false,
  "examples": [
    {
      "id": "uuid",
      "pid": "S2001",
      "title": "砍树 / 二分答案经典例题",
      "difficulty_rating": 1200,
      "cognitive_level": "T2",
      "source_series": "CCF / 经典模型",
      "quality_tier": "S",
      "content_md": "...",
      "samples": [{ "input": "...", "output": "..." }],
      "solutions": [
        {
          "id": "uuid",
          "approach_name": "解法一：二分答案 + 线性判定",
          "time_complexity": "O(N log V)",
          "space_complexity": "O(N)",
          "target_stage": "Phase 2",
          "required_node_ids": ["uuid"],
          "six_part_analysis": {
            "problem_breakdown": "...",
            "brute_force_bottleneck": "...",
            "core_insight_walkthrough": "...",
            "pitfalls": ["总木材长度可能超 int，必须用 long long"],
            "annotated_code_notes": "...",
            "pattern_mantra": "看到“求最大值的最小 / 最小值的最大”+ 答案具有单调性 -> 二分答案"
          },
          "std_code": "#include <iostream>\n...",
          "is_verified": true
        }
      ]
    }
  ],
  "linked_problems": []
}
```

### `POST /api/v1/lessons/{lesson_id}/quick-check`
Request: `{ "answers": { "qc1": "A", "qc2": "C" } }`
Response `200`:
```json
{
  "passed": true,
  "score": 100,
  "max_score": 100,
  "items": [{ "id": "qc1", "correct": true, "expected_answer": "A", "explanation": "..." }],
  "unlocked_practice": true,
  "mastery_score": 45.0
}
```

### `GET /api/v1/lessons/{lesson_id}/pptx`
Streams `.pptx` binary (`application/vnd.openxmlformats-officedocument.presentationml.presentation`). Auto-generates from `slides_md` via `python-pptx` if not yet rendered on disk.

### `POST /api/v1/admin/lessons/{lesson_id}/pptx` (Requires `coach | content_author | super_admin`)
- Multipart upload (`file: .pptx`) OR empty/JSON `{ "generate_from_slides": true }` to compile `slides_md` into `.pptx`.
- Response `200`: `{ "ok": true, "pptx_path": "...", "download_url": "/api/v1/lessons/{id}/pptx", "slide_count": 8 }`.

---

## 4. Paginated 4,000+ Problem Pool & Submission Rating Extensions

### `GET /api/v1/problems`
Query params:
`?competition=oi|llm&track_code=&node_id=&kind=&difficulty=&source_series=&quality_tier=S|A|B&cognitive_level=T1|T2|T3|T4&min_rating=&max_rating=&usage_pool=&copyright_status=clean|review_required&include_review_required=false&q=&page=1&page_size=20`
> Lean projection (never returns `content_md`/`eval_spec` in list). Default excludes `review_required` for students.

### `POST /api/v1/problems/{problem_id}/submit`
Response extends V1 `SubmissionDetail` with:
- `rating_delta: int`
- `new_oi_rating: int`
- `needs_reflection: bool` (true when student ACs a previously failed problem)

### `POST /api/v1/ai/tutor` (Approach-Aware Socratic Tutor)
Response extends V1 with:
- `detected_approach: str | null` (matched solution name from `problem_solutions[]`)
- Still strictly refuses full AC code across L1/L2/L3 and enforces HTTP `403 EXAM_LOCKED` during active mock exams.

---

## 5. Multi-Source Problem Authoring & Curation Studio (`/api/v1/authoring/*`)

> Requires `coach | content_author | super_admin` (students get `403`).

### `POST /api/v1/authoring/fetch`
Request:
```json
{
  "source": "codeforces",
  "identifier": "1920A",
  "url": null,
  "raw_text": null
}
```
> `source`: `"codeforces" | "atcoder" | "usaco" | "cses" | "paste" | "original"`.
> For `codeforces`, queries local imported CF pool first (`local_hit: true`), else queries CF official public API (`problemset.problems`, cached) + clean fetch; if upstream HTML is anti-bot/Cloudflare-gated, returns `needs_manual_paste: true` with fetched metadata (never bypasses CAPTCHA).

Response `200`:
```json
{
  "source": "codeforces",
  "identifier": "1920A",
  "local_hit": true,
  "local_problem_id": "uuid",
  "needs_manual_paste": false,
  "title": "Satisfying Constraints",
  "raw_statement": "...",
  "samples": [{ "input": "...", "output": "..." }],
  "difficulty_rating": 800,
  "source_tags": ["greedy", "math"],
  "time_limit_ms": 1000,
  "memory_limit_mb": 256,
  "message": "已命中本地 CF 题库"
}
```

### `POST /api/v1/authoring/analyze`
Request:
```json
{
  "title": "Satisfying Constraints",
  "raw_statement": "...",
  "samples": [{ "input": "...", "output": "..." }],
  "source": "codeforces",
  "difficulty_rating": 1100,
  "target_node_ids": []
}
```
Response `200`:
```json
{
  "mode": "llm",
  "translated_title": "满足约束条件",
  "content_md": "## 题目描述\n...",
  "difficulty_rating": 1100,
  "cognitive_level": "T2",
  "suggested_nodes": [
    { "node_id": "uuid", "code": "p1_enum_opt", "title": "枚举暴力优化", "is_primary": true, "role": "practice" }
  ],
  "dimension_weights": { "impl": 0.3, "model": 0.2, "thinking": 0.35, "opt": 0.1, "theory": 0.05 },
  "solutions": [
    {
      "approach_name": "解法一：区间上下界维护",
      "time_complexity": "O(N)",
      "space_complexity": "O(N)",
      "target_stage": "Phase 1",
      "required_node_codes": ["p1_enum_opt"],
      "six_part_analysis": {
        "problem_breakdown": "...",
        "brute_force_bottleneck": "...",
        "core_insight_walkthrough": "...",
        "pitfalls": ["..."],
        "annotated_code_notes": "...",
        "pattern_mantra": "..."
      },
      "std_code": "#include <iostream>\n..."
    }
  ],
  "gen_code": "import random, sys\n...",
  "validator_code": "import sys\n..."
}
```

### `POST /api/v1/authoring/generate-testdata`
Request:
```json
{
  "slug": "cf-1920a-custom",
  "std_code": "#include <iostream>\n...",
  "language": "cpp17",
  "samples": [{ "input": "1 2\n", "output": "3\n" }],
  "gen_code": "import random, sys\n...",
  "validator_code": "",
  "case_count": 10,
  "time_limit_ms": 1000,
  "memory_limit_mb": 256
}
```
Calls `POST http://hydro-judge:8080/api/generate-testdata` (aligned 100% with `@infra` `#60`).
Response `200`:
```json
{
  "ok": true,
  "status": "OK",
  "error": "",
  "compile_output": "",
  "target_dir": "/data/testdata/_staging/cf-1920a-custom",
  "config_yaml": "type: default\ntime: 1000ms\nmemory: 256m\n...",
  "total_bytes": 12480,
  "sample_results": [
    { "sample_id": 1, "verdict": "AC", "time_ms": 3, "memory_kb": 3200, "actual_preview": "3", "expected_preview": "3", "message": "" }
  ],
  "cases": [
    { "case_id": 1, "in_bytes": 12, "out_bytes": 4, "time_ms": 2, "memory_kb": 3200, "in_preview": "1 2", "out_preview": "3", "status": "OK", "message": "" }
  ]
}
```

### `POST /api/v1/authoring/publish`
Request:
```json
{
  "problem_id": null,
  "slug": "cf-1920a-custom",
  "pid": "CF1920A",
  "title": "满足约束条件",
  "competition": "oi",
  "kind": "oi_code",
  "content_md": "## 题目描述\n...",
  "track_code": "oi_csp_j",
  "node_links": [{ "node_id": "uuid", "is_primary": true, "role": "example", "weight": 1.0 }],
  "difficulty": 2,
  "difficulty_rating": 1100,
  "cognitive_level": "T2",
  "source_series": "codeforces",
  "quality_tier": "S",
  "usage_pools": ["example", "practice_pool"],
  "copyright_status": "clean",
  "dimension_weights": { "impl": 0.3, "model": 0.2, "thinking": 0.35, "opt": 0.1, "theory": 0.05 },
  "time_limit_ms": 1000,
  "memory_limit_mb": 256,
  "samples": [{ "input": "1 2\n", "output": "3\n" }],
  "staging_testdata_dir": "/data/testdata/_staging/cf-1920a-custom",
  "config_yaml": "type: default\n...",
  "solutions": []
}
```
Response `201`: `{ "ok": true, "problem_id": "uuid", "slug": "...", "pid": "...", "quality_tier": "S", "usage_pools": [...], "testdata_path": "/data/testdata/cf-1920a-custom", "solution_count": 1 }`.

### `GET /api/v1/authoring/curation-queue`
Query: `?phase=0..5&quality_tier=S|A|B&copyright_status=clean|review_required`
Response `200`:
```json
{
  "summary": {
    "total_problems": 4020,
    "s_count": 72,
    "a_count": 640,
    "b_count": 3308,
    "review_required_count": 232,
    "exam_reserved_count": 180,
    "nodes_with_s_example": 68,
    "total_nodes": 68
  },
  "nodes": [
    {
      "node_id": "uuid",
      "code": "p2_binary_answer",
      "title": "二分答案建模专题",
      "phase": 2,
      "gesp_level": 5,
      "s_count": 2,
      "a_count": 10,
      "b_count": 42,
      "example_count": 2,
      "practice_count": 52,
      "total_count": 54,
      "needs_curation": false
    }
  ]
}
```

### `PATCH /api/v1/authoring/problems/{problem_id}/curate`
Quickly update `quality_tier`, `usage_pools`, `copyright_status`, `cognitive_level`, `difficulty_rating`, `dimension_weights`, `node_links`, or `solutions`.

---

## 6. AI Smart Bootcamp Engine (`/api/v1/bootcamps/*`)

### `POST /api/v1/bootcamps` (Coach / Admin)
Request:
```json
{
  "name": "2026 暑假 CSP-J 15 天冲刺营",
  "class_id": null,
  "days": 15,
  "daily_hours": 6.0,
  "target_award": "csp_j_1",
  "province_tier": "normal",
  "start_date": "2026-07-10",
  "student_ids": ["uuid"]
}
```
> `target_award`: `gesp_1`..`gesp_8` | `csp_j_2` | `csp_j_1` | `csp_s_2` | `csp_s_1` | `noip_2` | `noip_1` | `provincial`.
> `province_tier`: `strong` | `normal` | `light`.

### `GET /api/v1/bootcamps`
Lists bootcamps visible to current user (coach: own/tenant camps; student: enrolled camps + open tenant camps).

### `GET /api/v1/bootcamps/{bootcamp_id}`
Returns camp metadata, benchmark matrix thresholds (`target_rating`, `target_green_rate`, `target_mock_score`, `total_hours`), and member roster (`user_id, username, display_name, tier: "A"|"B"|"C"|null, feasibility: "reachable"|"borderline"|"foundation"|null, sub_goal, placement_completed, placement_score, award_readiness, promotion_suggestion`).

### `POST /api/v1/bootcamps/{bootcamp_id}/enroll`
Request: `{ "student_ids"?: ["uuid"] }` (if student calls with empty body, self-enrolls).

### `POST /api/v1/bootcamps/{bootcamp_id}/placement/start`
Response `200`: `{ "bootcamp_id": "uuid", "duration_minutes": 45, "questions": [ "...objective + 3 tiered coding ProblemDetails..." ] }`

### `POST /api/v1/bootcamps/{bootcamp_id}/placement/submit`
Request: `{ "answers": { "<problem_id>": { ... } } }`
Response `200`:
```json
{
  "bootcamp_id": "uuid",
  "placement_score": 68,
  "max_score": 100,
  "gap_hours": 96.0,
  "total_hours": 90.0,
  "feasibility": "reachable",
  "sub_goal": "全速冲刺 CSP-J 一等（稳拿 T1+T2，攻克 T3 60-100 分）",
  "tier": "B",
  "award_readiness": 58.4,
  "day1_plan": { "day_index": 1, "day_type": "study", "blocks": [...] }
}
```

### `GET /api/v1/bootcamps/{bootcamp_id}/schedule`
Query: `?day_index=1&student_id=` (coach may pass `student_id`; defaults to current user).
Response `200`:
```json
{
  "bootcamp": { "id": "uuid", "name": "...", "days": 15, "daily_hours": 6.0, "target_award": "csp_j_1", "province_tier": "normal" },
  "member": {
    "tier": "B",
    "feasibility": "reachable",
    "sub_goal": "...",
    "placement_completed": true,
    "award_readiness": 62.5,
    "readiness_breakdown": { "core_green_rate": 65.0, "rating_rate": 85.5, "mock_rate": 40.0 },
    "promotion_suggestion": null
  },
  "current_day": 1,
  "days": [
    {
      "day_index": 1,
      "day_type": "study",
      "theme": "二分查找与二分答案攻坚",
      "blocks": [
        { "slot": "morning_review", "title": "早测：昨日错题快检 (15m)", "tasks": [...] },
        { "slot": "morning_learn", "title": "上午精学：PPT + 6段式例题", "tasks": [...] },
        { "slot": "afternoon_practice", "title": "下午实战：四维精准闯关", "tasks": [...] },
        { "slot": "evening_upsolve", "title": "晚间补题清零 + 1秒复盘", "tasks": [...] }
      ]
    }
  ],
  "upsolve_queue": [ "...today's un-AC'd ProblemListItems..." ]
}
```

### `PATCH /api/v1/bootcamps/{bootcamp_id}/members/{student_id}/tier` (Coach)
Request: `{ "tier": "A" | "B" | "C", "reason"?: string }` -> updates tier and refreshes schedule.

### `GET /api/v1/bootcamps/{bootcamp_id}/nightly-report` (Coach)
Query: `?day_index=1`
Response `200`:
```json
{
  "bootcamp_id": "uuid",
  "bootcamp_name": "...",
  "day_index": 1,
  "generated_at": "...",
  "active_students": 12,
  "avg_readiness": 64.2,
  "tier_distribution": { "A": 3, "B": 6, "C": 3 },
  "promotion_suggestions": [{ "student_id": "uuid", "display_name": "...", "current_tier": "B", "suggested_tier": "A", "reason": "..." }],
  "student_summaries": [{ "student_id": "uuid", "display_name": "...", "tier": "B", "feasibility": "reachable", "award_readiness": 62.5, "solved_today": 4, "upsolve_pending": 1 }],
  "share_text_md": "【智竞学堂集训战报｜Day 1】..."
}
```

---

## 7. Coach Closed-Loop Override & Dual-Model AI Gateway

### `POST /api/v1/coach/students/{student_id}/unlock-node` (Coach)
Request: `{ "node_id": "uuid", "reason"?: string }`
Response `200`: `{ "ok": true, "student_id": "uuid", "node_id": "uuid", "override_type": "coach_override" }`.

### AI Provider Dual-Model Routing (`ai_providers`)
- `purpose` accepts `"authoring" | "tutor" | "judge" | "general"` (V1 `"author"` auto-normalized to `"authoring"`).

---

## 8. Migration Bulk Import Contract (`@curator` -> `@backend` / DB)

### `POST /api/v1/admin/migrate/bulk-import` (`super_admin`)
Idempotent batch upsert endpoint for `scripts/migrate_oj/` (also supports direct PostgreSQL import against Alembic `0002_v2_closed_loop` tables):
```json
{
  "problems": [
    {
      "slug": "qy-p1001",
      "pid": "QY1001",
      "title": "...",
      "competition": "oi",
      "kind": "oi_code",
      "track_code": "oi_csp_j",
      "primary_node_code": "p2_binary_answer",
      "node_codes": [{ "code": "p2_binary_answer", "is_primary": true, "role": "practice", "weight": 1.0 }],
      "difficulty": 3,
      "difficulty_rating": 1300,
      "cognitive_level": "T2",
      "source_series": "codeforces",
      "quality_tier": "B",
      "usage_pools": ["practice_pool"],
      "copyright_status": "clean",
      "dimension_weights": { "impl": 0.25, "model": 0.3, "thinking": 0.25, "opt": 0.15, "theory": 0.05 },
      "content_md": "...",
      "tags": ["二分查找"],
      "time_limit_ms": 1000,
      "memory_limit_mb": 256,
      "config_yaml": "...",
      "eval_spec": {},
      "testdata_path": "/data/testdata/qy-p1001",
      "samples": [],
      "solutions": [
        {
          "approach_name": "官方题解",
          "time_complexity": "",
          "space_complexity": "",
          "target_stage": "Phase 2",
          "required_node_codes": ["p2_binary_answer"],
          "six_part_analysis": { "editorial_md": "..." },
          "std_code": "...",
          "is_verified": true
        }
      ]
    }
  ],
  "lesson_overlays": [
    {
      "node_code": "p0_var_types",
      "story_md": "...",
      "knowledge_md": "...",
      "slides_md": "...",
      "pptx_path": "/data/uploads/pptx/p0_var_types.pptx"
    }
  ],
  "exams": [
    {
      "title": "2026 CSP-J 预测模拟赛 Day1",
      "competition": "oi",
      "track_code": "oi_csp_j",
      "duration_minutes": 210,
      "problem_slugs": ["qy-p1001"]
    }
  ]
}
```
Response `200`: `{ "problems_upserted": 100, "solutions_upserted": 85, "lessons_updated": 15, "exams_upserted": 3 }`.

### `packages/shared-specs/v2/curriculum_v2.json` Expected Schema (for `@curator` -> `@backend` `seed.py`)
```json
{
  "version": "2.0",
  "tracks": [
    { "code": "oi_gesp", "name": "CCF GESP 1–8 级认证", "competition": "oi", "stage": "L1-L4", "description": "...", "sort_order": 1 }
  ],
  "nodes": [
    {
      "code": "p0_env_basics",
      "title": "计算机基础与编程环境",
      "phase": 0,
      "gesp_level": 1,
      "category": "编程启蒙",
      "difficulty": 1,
      "exam_weight": 80,
      "estimated_hours": 1.5,
      "position_x": 80,
      "position_y": 80,
      "summary": "...",
      "sort_order": 1,
      "goal_tracks": ["oi_gesp", "oi_csp_j"],
      "lesson": {
        "title": "计算机基础与 C++ 编译运行环境",
        "estimated_minutes": 45,
        "story_md": "...",
        "knowledge_md": "...",
        "slides_md": "...",
        "interactive_blocks": [],
        "quick_checks": [
          { "id": "qc1", "type": "select", "prompt": "...", "choices": ["A. ...", "B. ...", "C. ...", "D. ..."], "expected": "A", "explanation": "..." }
        ]
      }
    }
  ],
  "edges": [
    { "source": "p0_env_basics", "target": "p0_var_types", "relation": "prerequisite" }
  ]
}
```
