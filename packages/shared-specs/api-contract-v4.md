# 智竞学堂 V4 API Contract — Plain-Chinese C++ Error Translator, Keyboard Dojo, Learn-by-Doing Examples & 13-Tier Smart Exam Engine

> **Version**: `v4.0.0` (100% additive & backward-compatible with V1/V2/V3 contracts)
> **Base Prefix**: `/api/v1`
> **Auth**: `Authorization: Bearer <jwt>`

---

## 1. Plain-Chinese C++ Error Translator (`friendly_error`)

Attached as an optional `friendly_error` object on:
- `POST /api/v1/problems/{id}/run`
- `POST /api/v1/problems/{id}/submit`
- `POST /api/v1/run-code`
- `POST /api/v1/diagnostic/sessions/{id}/run-code` & `submit-code`
- `POST /api/v1/lessons/{lesson_id}/examples/{problem_id}/run` & `submit`

Shape (present whenever verdict/status is `CE`, `WA`, `TLE`, `MLE`, `RE`, `OLE`, `RUNTIME_ERROR`, `COMPILE_ERROR`, etc.; `null` on `AC` / `OK` / `PASS`):

```json
{
  "headline": "第 4 行前面可能漏写了一个英文分号 ;",
  "detail": "C++ 每条语句末尾都必须以英文分号 ; 结尾，请检查第 4 行以及上一行的末尾。",
  "line_no": 4,
  "suggestion": "切回英文输入法，在漏掉的语句末尾补上英文分号 ; 后再试一次。",
  "category": "missing_semicolon"
}
```

Categories covered: `chinese_punctuation`, `missing_semicolon`, `undeclared_identifier`, `brace_mismatch`, `stream_direction`, `missing_header`, `type_mismatch`, `segfault_oob`, `div_by_zero`, `tle`, `mle`, `wa`, `re`, `ce_generic`.

---

## 2. Phase 0 Beginner Keyboard Dojo Progress (`/api/v1/student/keyboard-progress`)

Supported `stage_code` values:
- `stage_1_keywords` — 常用关键字键位
- `stage_2_symbols` — C++ 高频符号特训
- `stage_3_statements` — 极短代码行跟打
- `stage_4_hello` — Hello World 主框架速打

### 2.1 `GET /api/v1/student/keyboard-progress`
Response `200`:
```json
{
  "stages": [
    {
      "stage_code": "stage_1_keywords",
      "best_wpm": 38,
      "best_accuracy": 96.5,
      "passed": true,
      "updated_at": "2026-12-26T07:20:00Z"
    }
  ],
  "completed_count": 1,
  "total_stages": 4,
  "all_passed": false
}
```

### 2.2 `POST /api/v1/student/keyboard-progress`
Request:
```json
{
  "stage_code": "stage_2_symbols",
  "wpm": 32,
  "accuracy": 94.0
}
```
- `passed` is auto-marked `true` when `accuracy >= 90.0` (preserves `best_wpm`, `best_accuracy`, and once-passed `true`).
- Response `200`: updated stage record + overall `{ completed_count, total_stages, all_passed }`.

---

## 3. Learn-by-Doing Interactive Example Runner (`/api/v1/lessons/{lesson_id}`)

### 3.1 Upgraded `GET /api/v1/lessons/{lesson_id}`
Each item inside `examples[]` includes all V2/V3 fields **plus**:
```json
{
  "id": "prob-uuid",
  "pid": "P...",
  "slug": "...",
  "title": "...",
  "difficulty_rating": 800,
  "cognitive_level": "T1",
  "source_series": "ccf_gesp",
  "quality_tier": "S",
  "content_md": "...",
  "samples": [{ "input": "1 2", "output": "3" }],
  "time_limit_ms": 1000,
  "memory_limit_mb": 256,
  "starter_code": { "cpp17": "#include <iostream>\n..." },
  "attempts_count": 0,
  "passed": false,
  "solution_unlocked": false,
  "latest_attempt": null,
  "solutions": [
    {
      "id": "sol-uuid",
      "approach_name": "解法一：...",
      "time_complexity": "O(N)",
      "space_complexity": "O(1)",
      "target_stage": "Phase 0",
      "required_node_ids": [],
      "is_verified": true
    }
  ]
}
```
- **Try-before-solution rule**:
  - For `role == "student"`: `solution_unlocked = (attempts_count >= 1 or passed)`.
  - While `solution_unlocked == false`, `solutions[]` **OMITS** `std_code` and `six_part_analysis` so students cannot copy before trying!
  - Once `solution_unlocked == true` (and ALWAYS for `coach` / `content_author` / `super_admin`), `solutions[]` includes full `six_part_analysis` and `std_code`.
- `latest_attempt` (when `attempts_count >= 1`): `{ id, language, code, verdict, score, max_score, friendly_error, ai_error_hint, created_at }`.

### 3.2 `POST /api/v1/lessons/{lesson_id}/examples/{problem_id}/run`
Request: `{ "language": "cpp17", "code": "...", "stdin": "..." }`
Response `200`:
```json
{
  "status": "OK",
  "stdout": "3\n",
  "stderr": "",
  "compile_output": "",
  "time_ms": 4,
  "memory_kb": 2048,
  "friendly_error": null
}
```

### 3.3 `POST /api/v1/lessons/{lesson_id}/examples/{problem_id}/submit`
Request: `{ "language": "cpp17", "code": "..." }`
Executes real `hydro-judge` evaluation, saves `example_attempts`, generates `friendly_error` + targeted `ai_error_hint` (comparing student code with hidden `std_code` on non-AC verdicts), and **immediately unlocks & returns full `solutions[]`**!
Response `200`:
```json
{
  "attempt_id": "uuid",
  "lesson_id": "uuid",
  "problem_id": "uuid",
  "verdict": "CE",
  "score": 0,
  "max_score": 100,
  "time_ms": 0,
  "memory_kb": 0,
  "compile_output": "...",
  "details": { "cases": [], "subtasks": [], "summary": "..." },
  "friendly_error": {
    "headline": "第 4 行前面可能漏写了一个英文分号 ;",
    "detail": "...",
    "line_no": 4,
    "suggestion": "...",
    "category": "missing_semicolon"
  },
  "ai_error_hint": "你的第 4 行 `cout << a + b` 末尾漏写了英文分号 `;`，补上即可通过编译。",
  "attempts_count": 1,
  "passed": false,
  "solution_unlocked": true,
  "solutions": [
    {
      "id": "sol-uuid",
      "approach_name": "...",
      "time_complexity": "...",
      "space_complexity": "...",
      "target_stage": "...",
      "required_node_ids": [],
      "six_part_analysis": {},
      "std_code": "#include <iostream>...",
      "is_verified": true
    }
  ]
}
```

### 3.4 `POST /api/v1/lessons/{lesson_id}/examples/{problem_id}/hint`
Request (optional): `{ "code": "" }`
Returns 1 crisp non-spoiler conceptual hint (never leaks full `std_code`):
```json
{
  "problem_id": "uuid",
  "hint": "先读入题目给的两个数，用 long long 保存中间结果，再按题目要求输出即可。"
}
```

---

## 4. 13-Tier Official Smart Exam Engine (`/api/v1/exams/*` & `/api/v1/teacher/exams/*`)

### 4.1 13 Official Exam Presets (`exam_level`)
| `exam_level` | Name | Duration | Total | Pass / Award Line | Structure |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `gesp_1` .. `gesp_4` | GESP 1–4 级认证模拟 | 120 min | 100 | 60 / 80 | 客观题(50) + 2道C++编程(25+25) |
| `gesp_5` .. `gesp_8` | GESP 5–8 级认证模拟 | 180 min | 100 | 60 / 80 | 客观题(50) + 2道C++编程(25+25) |
| `csp_j_prelim` | CSP-J 初赛仿真模拟 | 120 min | 100 | 65 / 80 | 初赛客观/读程/完善程序(100) |
| `csp_j_final` | CSP-J 复赛全真模拟 | 210 min | 400 | 180 / 260 | 4道C++编程 T1[800-1050]..T4[1400-1650] |
| `csp_s_prelim` | CSP-S 初赛仿真模拟 | 120 min | 100 | 60 / 75 | 提高组初赛客观/读程/完善(100) |
| `csp_s_final` | CSP-S 复赛全真模拟 | 240 min | 400 | 140 / 220 | 4道C++编程 T1[1300-1550]..T4[1900-2200] |
| `noip` | NOIP 联赛全真模拟 | 270 min | 400 | 160 / 250 | 4道C++编程 T1[1450-1700]..T4[2100-2400] |
| `provincial` | 省选高阶仿真模拟 | 270 min | 300 | 120 / 200 | 3道C++编程 T1[2050-2250]..T3[2350-2600] |

### 4.2 Student Smart Exam Center
- **`GET /api/v1/exams/student-center`**:
  Returns ONLY teacher-assigned exams targeting this student (via class / bootcamp / direct `target_student_ids`) + this student's own `smart_personal` exams (NO raw dump of 40 static legacy templates!):
  ```json
  {
    "recommended_level": "csp_j_final",
    "recommended_level_label": "CSP-J 复赛全真模拟",
    "presets": [
      {
        "exam_level": "gesp_1",
        "name": "GESP 1 级认证模拟",
        "category": "GESP",
        "duration_minutes": 120,
        "total_score": 100,
        "pass_line": 60,
        "award_line": 80,
        "structure_summary": "客观题(50分) + 2道C++编程(50分)",
        "slot_count": 3
      }
    ],
    "teacher_assigned": [
      {
        "id": "exam-uuid",
        "title": "...",
        "source_type": "teacher_assigned",
        "exam_level": "csp_j_final",
        "exam_level_label": "CSP-J 复赛全真模拟",
        "duration_minutes": 210,
        "total_score": 400,
        "pass_line": 180,
        "award_line": 260,
        "problem_count": 4,
        "strict_fullscreen": true,
        "created_at": "...",
        "latest_attempt": null
      }
    ],
    "my_smart_exams": []
  }
  ```
- **`POST /api/v1/exams/smart-generate`** (`201`):
  Request: `{ "exam_level": "csp_j_final" | null }` (omitting auto-uses student's recommended level).
  - Strictly excludes archived, `review_required`, and already-AC problems for this student; blends 70% core + 30% weak nodes; zero duplicate problems inside a paper!
  - Response `201`: `{ id, title, source_type: "smart_personal", exam_level, exam_level_label, duration_minutes, total_score, pass_line, award_line, problem_count, paper_blueprint: [...], created_at }`.

### 4.3 Teacher Smart Exam Generator, Slot Reviewer & Targeted Push
RBAC: `coach`, `content_author`, `super_admin`.
- **`GET /api/v1/teacher/exams/presets`**: returns all 13 official presets.
- **`POST /api/v1/teacher/exams/smart-draft`** (`201`):
  Request:
  ```json
  {
    "exam_level": "csp_j_final",
    "title": null,
    "target_class_id": null,
    "target_bootcamp_id": null,
    "focus_node_ids": [],
    "duration_minutes": null
  }
  ```
  - Creates a `status="draft"` exam with 70% core + 30% class-weak/focus-node targeting and returns full `exam` detail including hydrated `slots[]` (each slot has `slot_index`, `slot_label`, `problem_id`, `pid`, `title`, `kind`, `score`, `difficulty_rating`, `source_series`, `quality_tier`, `node_id`, `node_title`, `target_rating_min`, `target_rating_max`, `content_md`, `samples`, `std_code`).
- **`GET /api/v1/teacher/exams`**: lists teacher's drafts & published exams (`source_type`, `status`, `exam_level`, `duration_minutes`, `total_score`, `problem_count`, `target_class_id`, `target_class_name`, `target_bootcamp_id`, `target_student_ids`, `attempt_count`, `avg_score`, `created_at`).
- **`GET /api/v1/teacher/exams/{exam_id}`**: returns full exam detail with hydrated `slots[]` (including `content_md` & `std_code` preview) + `attempt_count` + `avg_score`.
- **`POST /api/v1/teacher/exams/{exam_id}/replace-slot`**:
  Request: `{ "slot_index": 0, "replacement_problem_id": null }`
  - If `replacement_problem_id` is omitted, automatically picks a fresh non-duplicate alternative matching that slot's kind & rating band (excluding all current problems in the paper + the old slot problem!).
  - Response `200`: updated full teacher exam detail + `replaced_slot`.
- **`PATCH /api/v1/teacher/exams/{exam_id}`**:
  Request: `{ "title": "...", "duration_minutes": 210, "slot_scores": { "0": 100, "1": 100 } }`
  - Response `200`: updated full teacher exam detail.
- **`POST /api/v1/teacher/exams/{exam_id}/publish`**:
  Request: `{ "target_class_id": null, "target_bootcamp_id": null, "target_student_ids": [] }`
  - Sets `status="published"`, `source_type="teacher_assigned"`, saves push targets -> immediately pinned in targeted students' `GET /api/v1/exams/student-center`!
  - Response `200`: updated full teacher exam detail.

### 4.4 Upgraded `POST /api/v1/exams/{exam_id}/submit` Report Fields
In addition to all existing V1–V3 fields, `report` includes:
- `exam_level`, `exam_level_label`, `pass_line`, `award_line`, `evaluation_badge`, `evaluation_summary`.
- Scores scale accurately to each slot's `paper_blueprint` score (e.g., 100 pts for GESP, 400 pts for CSP-J/S/NOIP, 300 pts for Provincial).
