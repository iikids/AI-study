# API & Hydro Judge Contract (`v1`)

> Single source of truth for `@frontend`, `@backend`, `@desktop`, and `@infra`.
> Base REST path: `/api/v1` | WebSocket path: `/ws`
> All responses are UTF-8 JSON. Timestamps are ISO-8601 UTC strings.

---

## 1. Authentication, Headers & Error Format

- **Auth Header**: `Authorization: Bearer <access_token>` (JWT HS256).
- **WebSocket Auth**: `?token=<access_token>` query parameter.
- **Error Format**:
  ```json
  {
    "detail": "Human-readable error message",
    "code": "MACHINE_ERROR_CODE"
  }
  ```
- **Standard Codes**: `UNAUTHORIZED` (401), `FORBIDDEN` (403), `EXAM_LOCKED` (403), `NOT_FOUND` (404), `VALIDATION_ERROR` (422), `QUOTA_EXCEEDED` (429), `JUDGE_UNAVAILABLE` (503).
- **Roles**: `super_admin` | `content_author` | `coach` | `student`.
  - `/api/v1/coach/*` requires `coach | content_author | super_admin`.
  - `/api/v1/admin/*` requires `content_author | super_admin` (AI provider & user write requires `super_admin`).

### Demo Accounts (Seeded)
| Username | Password | Role |
| :--- | :--- | :--- |
| `admin` | `Admin123!` | `super_admin` |
| `coach` | `Coach123!` | `coach` |
| `student` | `Student123!` | `student` |

---

## 2. Health & Auth

### `GET /api/v1/health`
Response `200`:
```json
{
  "status": "ok",
  "db": "ok",
  "redis": "ok",
  "judge": "ok"
}
```

### `POST /api/v1/auth/login`
Request:
```json
{ "username": "student", "password": "Student123!" }
```
Response `200`:
```json
{
  "access_token": "eyJ...",
  "token_type": "bearer",
  "expires_in": 86400,
  "user": {
    "id": "uuid",
    "tenant_id": "uuid",
    "username": "student",
    "display_name": "张小明",
    "role": "student",
    "email": "student@demo.local",
    "target_track_code": "oi_csp_j",
    "exam_target_date": "2026-10-18",
    "active_exam_attempt_id": null
  }
}
```

### `POST /api/v1/auth/register`
Request: `{ "username": "...", "password": "...", "display_name": "...", "email": "..." }` -> same response as login.

### `GET /api/v1/auth/me`
Response `200`: `user` object (same shape as above).

### `PATCH /api/v1/auth/me`
Request: `{ "display_name"?: string, "target_track_code"?: string, "exam_target_date"?: string | null }` -> updated `user`.

---

## 3. Tracks, Knowledge Graph & Interactive Lessons

### Track Codes (Seeded)
- **OI (`competition: "oi"`)**: `oi_cpp_0`, `oi_gesp`, `oi_csp_j`, `oi_csp_s`, `oi_noip`, `oi_provincial`
- **LLM (`competition: "llm"`)**: `llm_agent_innov`, `llm_engineering_noai`

### `GET /api/v1/tracks`
Query: `?competition=oi|llm` (optional).
Response `200`:
```json
[
  {
    "id": "uuid",
    "code": "oi_csp_j",
    "name": "CSP-J 入门级（初赛+复赛）",
    "competition": "oi",
    "stage": "L3",
    "description": "信息学奥赛入门级全链路备赛",
    "sort_order": 3,
    "node_count": 6,
    "mastery_avg": 62.5
  }
]
```

### `GET /api/v1/tracks/{track_code}/graph`
Response `200`:
```json
{
  "track": { "id": "uuid", "code": "oi_csp_j", "name": "...", "competition": "oi", "stage": "L3" },
  "nodes": [
    {
      "id": "uuid",
      "code": "cspj_binary_search",
      "title": "二分查找与二分答案",
      "category": "基础算法",
      "difficulty": 3,
      "exam_weight": 90,
      "position_x": 320,
      "position_y": 180,
      "summary": "单调性判定与边界控制",
      "lesson_count": 1,
      "problem_count": 2,
      "mastery_score": 45,
      "status": "weak",
      "unlocked": true,
      "next_review_at": null
    }
  ],
  "edges": [
    { "id": "uuid", "source_node_id": "uuid", "target_node_id": "uuid", "relation": "prerequisite" }
  ]
}
```
> Node `status`: `unstarted` (no attempts), `weak` (`<60`), `learning` (`60-79`), `mastered` (`>=80`).

### `GET /api/v1/nodes/{node_id}`
Response `200`:
```json
{
  "node": { "...": "KnowledgeNodeWithMastery" },
  "prerequisites": [{ "id": "uuid", "code": "...", "title": "...", "mastery_score": 85 }],
  "lessons": [{ "id": "uuid", "title": "...", "estimated_minutes": 15, "has_video": false, "completed": true }],
  "problems": [
    {
      "id": "uuid", "slug": "oi-binary-search", "pid": "P1002", "title": "有序数组二分查找",
      "kind": "oi_code", "difficulty": 2, "solved": false, "best_score": 0
    }
  ]
}
```

### `GET /api/v1/lessons/{lesson_id}`
Response `200`:
```json
{
  "id": "uuid",
  "node_id": "uuid",
  "node_title": "二分查找与二分答案",
  "track_code": "oi_csp_j",
  "competition": "oi",
  "title": "二分查找核心模板与防死循环技巧",
  "content_md": "# 二分查找\n...",
  "interactive_blocks": [
    {
      "id": "demo-1",
      "type": "code",
      "title": "C++ 二分模板演示",
      "language": "cpp17",
      "code": "#include <iostream>\n...",
      "stdin": "5 3\n1 2 3 4 5\n"
    }
  ],
  "video_url": null,
  "estimated_minutes": 15,
  "completed": false,
  "linked_problems": [{ "id": "uuid", "title": "...", "kind": "oi_code", "difficulty": 2, "solved": false }]
}
```
> `interactive_blocks` items have `type: "code" | "prompt"`.

### `POST /api/v1/lessons/{lesson_id}/complete`
Response `200`: `{ "ok": true, "node_id": "uuid", "mastery_score": 30 }`

---

## 4. Adaptive Dashboard & Diagnostic Assessment

### `GET /api/v1/adaptive/dashboard`
Query: `?track_code=oi_csp_j` (optional; defaults to user's `target_track_code` or first track in `?competition=oi|llm`).
Response `200`:
```json
{
  "track": { "id": "uuid", "code": "oi_csp_j", "name": "...", "competition": "oi", "stage": "L3" },
  "exam_countdown_days": 120,
  "overall_mastery": 54.0,
  "stage_progress": { "mastered_nodes": 2, "total_nodes": 6, "percent": 33.3 },
  "radar": [
    { "dimension": "初赛基础", "score": 72, "full_mark": 100 },
    { "dimension": "基础算法", "score": 45, "full_mark": 100 },
    { "dimension": "动态规划", "score": 30, "full_mark": 100 }
  ],
  "today_tasks": [
    {
      "id": "task-1",
      "task_type": "lesson",
      "title": "二分查找核心模板与防死循环技巧",
      "subtitle": "薄弱前置知识点精学",
      "node_id": "uuid",
      "node_title": "二分查找与二分答案",
      "target_id": "lesson_uuid",
      "problem_kind": null,
      "difficulty": 3,
      "reason": "前置已达标，当前掌握度 45%",
      "completed": false
    }
  ],
  "stats": {
    "solved_count": 4,
    "due_reviews_count": 2,
    "active_assignments_count": 1,
    "ai_tokens_used_today": 1200,
    "ai_tokens_limit_today": 50000
  },
  "active_exam_lock": { "locked": false, "attempt_id": null, "exam_id": null }
}
```

### `GET /api/v1/diagnostic/{track_code}`
Response `200`:
```json
{
  "track": { "code": "oi_csp_j", "name": "...", "competition": "oi" },
  "duration_minutes": 15,
  "questions": [
    {
      "problem_id": "uuid",
      "node_id": "uuid",
      "node_title": "初赛基础与阅读程序",
      "title": "CSP-J 初赛综合诊断",
      "kind": "oi_objective",
      "content_md": "...",
      "objective_schema": [
        { "id": "1", "type": "select", "max_score": 10 },
        { "id": "2", "type": "multiselect", "max_score": 10 },
        { "id": "3", "type": "input", "max_score": 10 }
      ]
    }
  ]
}
```

### `POST /api/v1/diagnostic/{track_code}/submit`
Request:
```json
{
  "answers": {
    "<problem_id>": { "1": "B", "2": ["A", "C"], "3": "15" }
  }
}
```
Response `200`:
```json
{
  "score": 70,
  "max_score": 100,
  "accuracy": 70.0,
  "radar": [{ "dimension": "初赛基础", "score": 70, "full_mark": 100 }],
  "node_results": [
    { "node_id": "uuid", "node_title": "...", "old_mastery": 0, "new_mastery": 70, "status": "learning" }
  ],
  "recommended_start_node": { "id": "uuid", "code": "...", "title": "...", "mastery_score": 30 }
}
```

---

## 5. Problems, Hydro OI Judge & LLM Lab

### Problem Kinds
- `oi_objective`: Hydro `type: objective` (Markdown containing `{{ select(n) }}`, `{{ multiselect(n) }}`, `{{ input(n) }}`).
- `oi_code`: Hydro `type: default` (C++14/17/20, Python3 judged via Hydro Judge / `go-judge`).
- `llm_objective`: AI theory objective questions (same Hydro objective syntax).
- `llm_prompt`: Teaching LLM Prompt Lab task (`eval_spec`: sample inputs, deterministic rule assertions, multi-dimension Rubric).

### `GET /api/v1/problems`
Query: `?competition=oi|llm&track_code=&node_id=&kind=&difficulty=&q=&page=1&page_size=20`
Response `200`:
```json
{
  "items": [
    {
      "id": "uuid", "slug": "oi-a-plus-b", "pid": "P1001", "title": "A + B Problem",
      "competition": "oi", "kind": "oi_code", "difficulty": 1,
      "track_code": "oi_cpp_0", "node_id": "uuid", "node_title": "变量与输入输出",
      "tags": ["入门", "模拟"], "solved": true, "best_score": 100
    }
  ],
  "total": 12, "page": 1, "page_size": 20
}
```

### `GET /api/v1/problems/{problem_id}`
Response `200`:
```json
{
  "id": "uuid",
  "slug": "oi-a-plus-b",
  "pid": "P1001",
  "title": "A + B Problem",
  "competition": "oi",
  "kind": "oi_code",
  "difficulty": 1,
  "track_code": "oi_cpp_0",
  "node_id": "uuid",
  "node_title": "变量与输入输出",
  "content_md": "## 题目描述\n...",
  "tags": ["入门"],
  "time_limit_ms": 1000,
  "memory_limit_mb": 256,
  "samples": [{ "input": "1 2\n", "output": "3\n" }],
  "languages": ["cpp17", "cpp20", "python3"],
  "starter_code": { "cpp17": "#include <iostream>\n...", "python3": "a, b = map(int, input().split())\n" },
  "objective_schema": null,
  "prompt_spec": null,
  "user_status": { "solved": false, "best_score": 0, "attempts": 0 }
}
```
> For `oi_objective` / `llm_objective`, `objective_schema` is `[{ "id": "1", "type": "select"|"multiselect"|"input", "max_score": 10, "choices": ["A","B","C","D"] }]` (never leaks answers).
> For `llm_prompt`, `prompt_spec` is:
> ```json
> {
>   "scenario": "...",
>   "constraints": ["必须输出合法 JSON", "不得包含泄露词"],
>   "sample_inputs": [{ "name": "正常输入", "input": "..." }],
>   "rubric": [{ "dimension": "指令清晰度", "max_score": 25, "criteria": "..." }],
>   "starter_system_prompt": "...",
>   "starter_user_prompt": "{{input}}"
> }
> ```

### `POST /api/v1/run-code` (Lesson Sandbox Dry-Run)
Request: `{ "language": "cpp17", "code": "...", "stdin": "1 2\n" }`
Response `200`:
```json
{
  "status": "OK",
  "stdout": "3\n",
  "stderr": "",
  "compile_output": "",
  "time_ms": 8,
  "memory_kb": 3100,
  "exit_code": 0
}
```

### `POST /api/v1/problems/{problem_id}/run`
- For `oi_code`: Request `{ "language": "cpp17", "code": "...", "stdin": "..." }` -> same response as `/api/v1/run-code`.
- For `llm_prompt`:
  Request: `{ "system_prompt": "...", "user_prompt": "...", "test_input": "..." }`
  Response `200`:
  ```json
  {
    "output": "{\"category\":\"math\",\"answer\":42}",
    "latency_ms": 180,
    "tokens_used": 95,
    "mode": "llm",
    "preview_assertions": [{ "name": "合法 JSON 格式", "passed": true, "detail": "JSON 解析成功" }]
  }
  ```

### `POST /api/v1/problems/{problem_id}/submit`
- For `oi_objective` / `llm_objective`: `{ "answers": { "1": "A", "2": ["A", "C"], "3": "42" } }`
- For `oi_code`: `{ "language": "cpp17", "code": "..." }`
- For `llm_prompt`: `{ "system_prompt": "...", "user_prompt": "..." }`

Response `200`:
```json
{
  "id": "uuid",
  "problem_id": "uuid",
  "problem_title": "A + B Problem",
  "kind": "oi_code",
  "status": "completed",
  "verdict": "AC",
  "score": 100,
  "max_score": 100,
  "time_ms": 12,
  "memory_kb": 3240,
  "compile_output": "",
  "details": {
    "subtasks": [{ "id": 1, "verdict": "AC", "score": 100, "max_score": 100, "cases": ["1", "2"] }],
    "cases": [{ "id": "1", "subtask_id": 1, "verdict": "AC", "time_ms": 4, "memory_kb": 3200, "score": 50, "message": "" }]
  },
  "mastery_delta": 18,
  "added_to_mistakes": false,
  "created_at": "2026-12-10T10:20:00Z"
}
```
> For `oi_objective` / `llm_objective`, `details` is:
> `{ "items": [{ "id": "1", "correct": true, "user_answer": "A", "expected_answer": "A", "score": 10, "max_score": 10, "explanation": "..." }], "wrong_items": [] }`
> For `llm_prompt`, `details` is:
> ```json
> {
>   "mode": "llm",
>   "rule_score": 40,
>   "rule_max_score": 40,
>   "rubric_score": 52,
>   "rubric_max_score": 60,
>   "case_outputs": [{ "case_name": "正常输入", "input": "...", "output": "..." }],
>   "rule_assertions": [{ "name": "JSON Schema 校验", "passed": true, "detail": "字段完整" }],
>   "rubric_scores": [{ "dimension": "指令清晰度", "score": 22, "max_score": 25, "feedback": "..." }],
>   "overall_feedback": "结构清晰，边界约束可进一步强化。",
>   "improvements": ["在系统提示词中增加越界拒答示例"]
> }
> ```

### `GET /api/v1/submissions`
Query: `?problem_id=&limit=20` -> array of submission summaries.

### `GET /api/v1/submissions/{submission_id}`
Response `200`: full `SubmissionDetail`.

### `WS /ws/submissions/{submission_id}?token=<jwt>`
Server sends JSON frames: `{ "type": "status"|"result", "submission": SubmissionDetail }`.

---

## 6. Mistake Book & Forgetting Curve

### `GET /api/v1/mistakes`
Query: `?competition=&track_code=&node_id=&status=open|reviewing|resolved&due_only=false`
Response `200`:
```json
{
  "items": [
    {
      "id": "uuid",
      "problem_id": "uuid",
      "problem_title": "有序数组二分查找",
      "problem_kind": "oi_code",
      "competition": "oi",
      "track_code": "oi_csp_j",
      "node_id": "uuid",
      "node_title": "二分查找与二分答案",
      "error_tag": "WA",
      "last_score": 40,
      "status": "open",
      "review_count": 0,
      "next_review_at": "2026-12-11T10:00:00Z",
      "is_due": false,
      "wrong_detail": { "summary": "测试点 #3 输出越界" },
      "updated_at": "2026-12-10T10:25:00Z"
    }
  ],
  "due_count": 1,
  "total": 3
}
```

### `POST /api/v1/mistakes/{mistake_id}/resolve`
Request: `{ "note"?: string }`
Response `200`: updated `MistakeItem` (schedules next Ebbinghaus review interval `+1d / +3d / +7d / +15d / +30d`).

### `GET /api/v1/mistakes/{mistake_id}/variants`
Response `200`: `{ "node_id": "uuid", "node_title": "...", "variants": ProblemListItem[] }`

---

## 7. Socratic AI Tutor & Quota (Hard Exam Lock Enforced)

### `POST /api/v1/ai/tutor`
Request:
```json
{
  "problem_id": "uuid",
  "lesson_id": null,
  "level": "L1",
  "message": "我的二分总是死循环，哪里不对？",
  "code": "while (l < r) { int mid = (l + r) / 2; ... }",
  "prompt_draft": null,
  "last_verdict": "TLE",
  "session_id": null
}
```
Response `200`:
```json
{
  "session_id": "uuid",
  "level": "L1",
  "reply": "观察一下当 l + 1 == r 时 mid 的取值以及 l = mid 分支是否会停在原地...",
  "refused_full_solution": true,
  "model_used": "deepseek-chat",
  "tokens_used": 210,
  "tokens_remaining_today": 48590
}
```
> **Exam Lock**: Returns `403` with `code: "EXAM_LOCKED"` whenever Redis `exam_lock:{user_id}` is active.

### `GET /api/v1/ai/sessions`
Query: `?problem_id=` -> `{ "sessions": [{ "id": "uuid", "problem_id": "uuid", "messages": [{ "role": "user"|"assistant", "level"?: "L1"|"L2"|"L3", "content": "...", "created_at": "..." }] }] }`

### `GET /api/v1/ai/quota`
Response `200`: `{ "used_today": 1200, "daily_limit": 50000, "remaining": 48800, "locked_by_exam": false }`

---

## 8. Mock Exams & Anti-Cheat Telemetry

### `GET /api/v1/exams`
Query: `?competition=&track_code=`
Response `200`:
```json
[
  {
    "id": "uuid",
    "title": "CSP-J 全真模拟考 #1",
    "competition": "oi",
    "track_code": "oi_csp_j",
    "duration_minutes": 60,
    "problem_count": 3,
    "strict_fullscreen": true,
    "latest_attempt": null
  }
]
```

### `POST /api/v1/exams/{exam_id}/start`
Response `200`:
```json
{
  "attempt_id": "uuid",
  "exam_id": "uuid",
  "title": "CSP-J 全真模拟考 #1",
  "started_at": "2026-12-10T10:30:00Z",
  "ends_at": "2026-12-10T11:30:00Z",
  "duration_minutes": 60,
  "exam_locked": true,
  "problems": [ "...ProblemDetail objects..." ]
}
```

### `POST /api/v1/exams/{exam_id}/events`
Request:
```json
{
  "attempt_id": "uuid",
  "event_type": "blur",
  "detail": "window_lost_focus",
  "timestamp": "2026-12-10T10:35:00Z"
}
```
Response `200`: `{ "ok": true, "focus_loss_count": 1 }`

### `POST /api/v1/exams/{exam_id}/submit`
Request:
```json
{
  "attempt_id": "uuid",
  "answers": {
    "<problem_id>": { "answers": { "1": "A" } },
    "<code_problem_id>": { "language": "cpp17", "code": "..." },
    "<prompt_problem_id>": { "system_prompt": "...", "user_prompt": "..." }
  }
}
```
Response `200` (Exam Diagnostic Report):
```json
{
  "attempt_id": "uuid",
  "exam_id": "uuid",
  "exam_title": "CSP-J 全真模拟考 #1",
  "score": 160,
  "max_score": 200,
  "accuracy": 80.0,
  "duration_seconds": 1420,
  "focus_loss_count": 1,
  "submitted_at": "2026-12-10T10:53:40Z",
  "item_results": [
    { "problem_id": "uuid", "title": "...", "kind": "oi_objective", "verdict": "AC", "score": 100, "max_score": 100, "submission_id": "uuid" }
  ],
  "node_breakdown": [
    { "node_id": "uuid", "node_title": "...", "score": 100, "max_score": 100, "mastery_after": 82 }
  ],
  "weak_nodes": []
}
```

### `GET /api/v1/exams/{exam_id}/attempts/{attempt_id}/report`
Response `200`: same Exam Diagnostic Report.

---

## 9. Coach Portal (`/api/v1/coach/*`)

### `GET /api/v1/coach/classes`
Response `200`: `[{ "id": "uuid", "name": "CSP-J 冲刺 1 班", "track_code": "oi_csp_j", "student_count": 3 }]`

### `GET /api/v1/coach/classes/{class_id}/heatmap`
Query: `?track_code=oi_csp_j` (optional).
Response `200`:
```json
{
  "class_info": { "id": "uuid", "name": "CSP-J 冲刺 1 班", "track_code": "oi_csp_j" },
  "track_code": "oi_csp_j",
  "nodes": [{ "id": "uuid", "code": "cspj_binary_search", "title": "二分查找", "category": "基础算法" }],
  "students": [
    {
      "user_id": "uuid",
      "username": "student",
      "display_name": "张小明",
      "avg_mastery": 54.0,
      "solved_count": 4,
      "risk_level": "medium",
      "scores": { "<node_id>": 45 }
    }
  ]
}
```

### `GET /api/v1/coach/students/{student_id}`
Response `200`:
```json
{
  "student": { "id": "uuid", "username": "student", "display_name": "张小明", "target_track_code": "oi_csp_j" },
  "mastery": [{ "node_id": "uuid", "node_title": "...", "track_code": "...", "mastery_score": 45, "status": "weak" }],
  "recent_submissions": [ "...SubmissionSummary..." ],
  "mistakes_open_count": 2,
  "exam_attempts": [
    {
      "attempt_id": "uuid", "exam_title": "...", "score": 160, "max_score": 200,
      "focus_loss_count": 2, "status": "submitted", "started_at": "...",
      "events": [{ "event_type": "blur", "detail": "...", "created_at": "..." }]
    }
  ]
}
```

### `GET /api/v1/coach/assignments` & `POST /api/v1/coach/assignments`
POST Request: `{ "class_id": "uuid", "title": "二分专项补弱", "description": "...", "track_code": "oi_csp_j", "problem_ids": ["uuid"], "due_at": "2026-12-20T12:00:00Z" }`
Response `201`: `{ "id": "uuid", "class_id": "uuid", "title": "...", "problem_ids": [...], "due_at": "...", "created_at": "..." }`

### `POST /api/v1/coach/exams`
Request: `{ "title": "...", "competition": "oi", "track_code": "oi_csp_j", "duration_minutes": 60, "problem_ids": ["uuid"], "strict_fullscreen": true }`
Response `201`: created exam object.

### `PATCH /api/v1/coach/submissions/{submission_id}/review`
Request: `{ "override_score"?: number, "coach_comment": string }` -> updated submission.

---

## 10. Admin & Content Author CMS (`/api/v1/admin/*`)

### `POST /api/v1/admin/problems/import-hydro`
`multipart/form-data`:
- `file`: `.zip` (single Hydro problem archive OR multi-problem folder ZIP)
- `track_code` (optional form field)
- `node_id` (optional form field)
Response `200`:
```json
{
  "imported_count": 1,
  "problems": [
    { "id": "uuid", "slug": "...", "pid": "P1001", "title": "...", "kind": "oi_code", "testcase_count": 5, "node_id": "uuid" }
  ],
  "warnings": []
}
```

### Knowledge Graph & Lessons CRUD
- `POST /api/v1/admin/nodes` | `PATCH /api/v1/admin/nodes/{id}` | `DELETE /api/v1/admin/nodes/{id}`
- `POST /api/v1/admin/edges` | `DELETE /api/v1/admin/edges/{id}`
- `POST /api/v1/admin/lessons` | `PATCH /api/v1/admin/lessons/{id}` | `DELETE /api/v1/admin/lessons/{id}`

### Problems CRUD
- `POST /api/v1/admin/problems` | `PATCH /api/v1/admin/problems/{id}` | `DELETE /api/v1/admin/problems/{id}`

### AI-Assisted Authoring
- `POST /api/v1/admin/ai/generate-draft`
  Request: `{ "mode": "variant"|"explanation"|"rubric", "source_problem_id"?: "uuid", "topic"?: string, "difficulty"?: 1..5 }`
  Response `200`: `{ "title": "...", "content_md": "...", "eval_spec"?: {...}, "explanation"?: "...", "mode": "llm"|"template" }`

### AI Providers & Token Quota (`super_admin`)
- `GET /api/v1/admin/ai-providers` -> array of providers (`api_key_masked`, `has_api_key`, never raw secret)
- `POST /api/v1/admin/ai-providers` -> create provider
- `PATCH /api/v1/admin/ai-providers/{id}` -> update provider
- `DELETE /api/v1/admin/ai-providers/{id}` -> delete provider
- `POST /api/v1/admin/ai-providers/{id}/test` -> `{ "ok": true, "latency_ms": 120, "message": "..." }`

---

## 11. Internal Hydro Judge Service Contract (`@infra` <-> `@backend`)

Base URL via env `HYDRO_JUDGE_URL` (default `http://hydro-judge:8080`). Shared testdata directory via env `TESTDATA_ROOT` (default `/data/testdata`, shared Docker volume between `api` and `hydro-judge`).

### `GET /health`
Response `200`: `{ "status": "ok", "go_judge": "ok" }`

### `POST /api/run` (Custom stdin dry-run)
Request:
```json
{
  "language": "cpp17",
  "code": "#include <iostream>\n...",
  "stdin": "1 2\n",
  "time_limit_ms": 2000,
  "memory_limit_mb": 256
}
```
Response `200`:
```json
{
  "status": "OK",
  "stdout": "3\n",
  "stderr": "",
  "compile_output": "",
  "time_ms": 10,
  "memory_kb": 3200,
  "exit_code": 0
}
```
> `status`: `OK | CE | TLE | MLE | RE | SE`. `language`: `cpp14 | cpp17 | cpp20 | python3`.

### `POST /api/judge` (Full Hydro Testdata / Subtask Evaluation)
Request:
```json
{
  "submission_id": "uuid",
  "language": "cpp17",
  "code": "#include <iostream>\n...",
  "time_limit_ms": 1000,
  "memory_limit_mb": 256,
  "testdata_dir": "/data/testdata/oi-a-plus-b",
  "config_yaml": "type: default\ntime: 1000ms\nmemory: 256m\n",
  "testcases": [
    { "id": "1", "subtask_id": 1, "input": "1 2\n", "expected_output": "3\n", "score": 25 }
  ]
}
```
> Judge service reads testcases from `testdata_dir` (`config.yaml` + `.in`/`.out`) when present, OR falls back to inline `testcases` when `testdata_dir` is omitted/missing.

Response `200`:
```json
{
  "verdict": "AC",
  "score": 100,
  "max_score": 100,
  "time_ms": 12,
  "memory_kb": 3240,
  "compile_output": "",
  "subtasks": [
    { "id": 1, "verdict": "AC", "score": 100, "max_score": 100, "cases": ["1", "2"] }
  ],
  "cases": [
    { "id": "1", "subtask_id": 1, "verdict": "AC", "time_ms": 5, "memory_kb": 3200, "score": 50, "message": "" }
  ]
}
```
> `verdict`: `AC | WA | TLE | MLE | RE | CE | SE | PA`.
