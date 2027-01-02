from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


# --- Auth ---
class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)
    display_name: str = Field(..., min_length=1, max_length=100)
    email: str | None = Field(default=None, max_length=160)
    learning_pace: Literal["primary", "junior", "senior"] = "junior"


class UserProfile(BaseModel):
    id: str
    tenant_id: str
    username: str
    display_name: str
    role: str
    email: str | None = None
    target_track_code: str | None = None
    exam_target_date: date | None = None
    active_exam_attempt_id: str | None = None
    # V2 5-dim profile fields (backward-compatible)
    oi_rating: int = 800
    impl_rating: int = 800
    model_rating: int = 800
    thinking_rating: int = 800
    opt_rating: int = 800
    theory_rating: int = 800
    learning_pace: str = "junior"
    study_mode: str = "foundation"
    sprint_target_tier: str = "T1_T2"
    stage_label: str = "Phase 0 · C++ 编程启蒙"
    active_bootcamp_id: str | None = None
    # V3 Portal, Campus, Competitions & Season Expiry
    campus_id: str | None = None
    campus_name: str | None = None
    enabled_competitions: list[str] = Field(default_factory=lambda: ["oi"])
    assigned_track_code: str = "oi_csp_j"
    expires_at: str | None = None
    days_until_expiry: int | None = None
    default_portal: str = "/student"


class UserUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    target_track_code: str | None = Field(default=None, max_length=64)
    exam_target_date: date | None = None
    learning_pace: Literal["primary", "junior", "senior"] | None = None
    study_mode: Literal["foundation", "sprint"] | None = None
    sprint_target_tier: Literal["T1_T2", "T3_T4", "ALL"] | None = None


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserProfile


# --- Code Run & Submissions ---
class RunCodeRequest(BaseModel):
    language: str = Field(default="cpp17", max_length=32)
    code: str = Field(..., max_length=200_000)
    stdin: str = Field(default="", max_length=200_000)
    time_limit_ms: int = Field(default=2000, ge=100, le=10000)
    memory_limit_mb: int = Field(default=256, ge=16, le=1024)
    debug_asan: bool = False


class RunProblemRequest(BaseModel):
    language: str | None = None
    code: str | None = None
    stdin: str = ""
    debug_asan: bool = False
    system_prompt: str | None = None
    user_prompt: str | None = None
    test_input: str = ""


class StressTestRequest(BaseModel):
    brute_code: str = Field(..., min_length=1, max_length=200_000)
    sol_code: str = Field(..., min_length=1, max_length=200_000)
    gen_code: str = Field(..., min_length=1, max_length=100_000)
    gen_lang: Literal["python3", "cpp17"] = "python3"
    rounds: int = Field(default=15, ge=1, le=30)
    language: Literal["cpp14", "cpp17", "cpp20", "python3"] = "cpp17"


class SubmitProblemRequest(BaseModel):
    answers: dict[str, Any] | None = None
    language: str | None = None
    code: str | None = None
    system_prompt: str | None = None
    user_prompt: str | None = None


# --- Lessons V2 Quick Check ---
class QuickCheckSubmitRequest(BaseModel):
    answers: dict[str, Any] = Field(default_factory=dict)


# --- Diagnostic & Jump Test ---
class DiagnosticSubmitRequest(BaseModel):
    answers: dict[str, dict[str, Any]] = Field(default_factory=dict)


class JumpTestRequest(BaseModel):
    action: Literal["start", "submit"] = "start"
    answers: dict[str, Any] = Field(default_factory=dict)


# --- Mistakes & 1-Sec Reflection ---
class MistakeResolveRequest(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


class MistakeReflectRequest(BaseModel):
    problem_id: str
    submission_id: str | None = None
    tag: Literal["idea_stuck", "boundary_bug", "overflow_oob", "complexity_tle"]
    note: str = Field(default="", max_length=500)


# --- AI Tutor ---
class AITutorRequest(BaseModel):
    problem_id: str | None = None
    lesson_id: str | None = None
    level: Literal["auto", "L1", "L2", "L3"] = "auto"
    message: str = Field(..., min_length=1, max_length=4000)
    code: str | None = Field(default=None, max_length=100_000)
    prompt_draft: str | None = Field(default=None, max_length=50_000)
    last_verdict: str | None = Field(default=None, max_length=32)
    session_id: str | None = None
    selected_text: str | None = Field(default=None, max_length=2000)
    action_hint: Literal["explain", "analogy", "code_walkthrough"] | None = None


# --- Exams ---
class ExamEventRequest(BaseModel):
    attempt_id: str
    event_type: str = Field(..., max_length=32)
    detail: str = Field(default="", max_length=255)
    timestamp: datetime | None = None


class ExamSubmitRequest(BaseModel):
    attempt_id: str
    answers: dict[str, dict[str, Any]] = Field(default_factory=dict)


# --- Coach ---
class CreateAssignmentRequest(BaseModel):
    class_id: str
    title: str = Field(..., min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    track_code: str = Field(default="oi_csp_j", max_length=64)
    problem_ids: list[str] = Field(default_factory=list)
    due_at: datetime | None = None


class CreateExamRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    competition: Literal["oi", "llm"] = "oi"
    track_code: str = Field(..., max_length=64)
    duration_minutes: int = Field(default=60, ge=5, le=300)
    problem_ids: list[str] = Field(..., min_length=1)
    strict_fullscreen: bool = True


class CoachReviewSubmissionRequest(BaseModel):
    override_score: int | None = Field(default=None, ge=0, le=100)
    coach_comment: str = Field(..., min_length=1, max_length=2000)


class CoachUnlockNodeRequest(BaseModel):
    node_id: str
    reason: str = Field(default="教练评估后手动解锁", max_length=255)


# --- Multi-Source Authoring & Curation Studio V2 ---
class AuthoringFetchRequest(BaseModel):
    source: Literal["codeforces", "atcoder", "usaco", "cses", "paste", "original"] = "codeforces"
    identifier: str | None = Field(default=None, max_length=120)
    url: str | None = Field(default=None, max_length=500)
    raw_text: str | None = Field(default=None, max_length=100_000)


class AuthoringAnalyzeRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    raw_statement: str = Field(default="", max_length=100_000)
    samples: list[dict[str, str]] = Field(default_factory=list)
    source: str = Field(default="original", max_length=64)
    difficulty_rating: int | None = Field(default=None, ge=600, le=3500)
    target_node_ids: list[str] = Field(default_factory=list)
    use_web_reference: bool = False


class AuthoringGenerateTestdataRequest(BaseModel):
    slug: str = Field(..., min_length=1, max_length=120)
    std_code: str = Field(..., min_length=1, max_length=200_000)
    language: Literal["cpp14", "cpp17", "cpp20", "c", "python3"] = "cpp17"
    samples: list[dict[str, str]] = Field(default_factory=list)
    gen_code: str = Field(..., min_length=1, max_length=100_000)
    validator_code: str = Field(default="", max_length=100_000)
    case_count: int = Field(default=10, ge=1, le=20)
    time_limit_ms: int = Field(default=1000, ge=100, le=10000)
    memory_limit_mb: int = Field(default=256, ge=16, le=512)


class NodeLinkInput(BaseModel):
    node_id: str | None = None
    node_code: str | None = None
    is_primary: bool = False
    role: Literal["example", "practice"] = "practice"
    weight: float = Field(default=1.0, ge=0.1, le=5.0)


class SolutionInput(BaseModel):
    approach_name: str = Field(..., min_length=1, max_length=160)
    time_complexity: str = Field(default="", max_length=64)
    space_complexity: str = Field(default="", max_length=64)
    target_stage: str = Field(default="Phase 2", max_length=32)
    required_node_ids: list[str] = Field(default_factory=list)
    required_node_codes: list[str] = Field(default_factory=list)
    six_part_analysis: dict[str, Any] = Field(default_factory=dict)
    std_code: str = Field(default="", max_length=200_000)
    is_verified: bool = False
    sort_order: int = 0


class AuthoringPublishRequest(BaseModel):
    problem_id: str | None = None
    slug: str = Field(..., min_length=1, max_length=120)
    pid: str = Field(..., min_length=1, max_length=40)
    title: str = Field(..., min_length=1, max_length=200)
    competition: Literal["oi", "llm"] = "oi"
    kind: Literal[
        "oi_objective",
        "oi_code",
        "llm_objective",
        "llm_prompt",
        "llm_agent",
        "llm_python_lab",
    ] = "oi_code"
    content_md: str = ""
    track_code: str = "oi_csp_j"
    node_links: list[NodeLinkInput] = Field(default_factory=list)
    difficulty: int = Field(default=2, ge=1, le=5)
    difficulty_rating: int = Field(default=1100, ge=600, le=3500)
    cognitive_level: Literal["T1", "T2", "T3", "T4"] = "T2"
    source_series: str = Field(default="original", max_length=64)
    quality_tier: Literal["S", "A", "B"] = "A"
    usage_pools: list[str] = Field(default_factory=lambda: ["practice_pool"])
    copyright_status: Literal["clean", "review_required"] = "clean"
    dimension_weights: dict[str, float] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    time_limit_ms: int = Field(default=1000, ge=100, le=10000)
    memory_limit_mb: int = Field(default=256, ge=16, le=2048)
    samples: list[dict[str, str]] = Field(default_factory=list)
    staging_testdata_dir: str | None = None
    config_yaml: str | None = None
    eval_spec: dict[str, Any] = Field(default_factory=dict)
    solutions: list[SolutionInput] = Field(default_factory=list)


class CurateProblemRequest(BaseModel):
    quality_tier: Literal["S", "A", "B"] | None = None
    usage_pools: list[str] | None = None
    copyright_status: Literal["clean", "review_required"] | None = None
    cognitive_level: Literal["T1", "T2", "T3", "T4"] | None = None
    difficulty_rating: int | None = Field(default=None, ge=600, le=3500)
    dimension_weights: dict[str, float] | None = None
    source_series: str | None = Field(default=None, max_length=64)
    node_links: list[NodeLinkInput] | None = None
    solutions: list[SolutionInput] | None = None


# --- AI Smart Bootcamp V2 ---
class BootcampCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=160)
    class_id: str | None = None
    days: int = Field(default=12, ge=3, le=60)
    daily_hours: float = Field(default=6.0, ge=2.0, le=12.0)
    target_award: str = Field(default="csp_j_1", max_length=32)
    province_tier: Literal["strong", "normal", "light"] = "normal"
    start_date: date | None = None
    student_ids: list[str] = Field(default_factory=list)


class BootcampEnrollRequest(BaseModel):
    student_ids: list[str] = Field(default_factory=list)


class BootcampPlacementSubmitRequest(BaseModel):
    answers: dict[str, dict[str, Any]] = Field(default_factory=dict)


class BootcampTierOverrideRequest(BaseModel):
    tier: Literal["A", "B", "C"]
    reason: str = Field(default="", max_length=255)


# --- Admin CMS ---
class NodeCreateRequest(BaseModel):
    track_code: str
    code: str = Field(..., min_length=1, max_length=80)
    title: str = Field(..., min_length=1, max_length=160)
    category: str = Field(default="核心考点", max_length=64)
    difficulty: int = Field(default=2, ge=1, le=5)
    exam_weight: int = Field(default=50, ge=1, le=100)
    phase: int = Field(default=0, ge=0, le=5)
    gesp_level: int | None = Field(default=None, ge=1, le=8)
    estimated_hours: float = Field(default=2.5, ge=0.5, le=20.0)
    position_x: float = 0.0
    position_y: float = 0.0
    summary: str = ""
    sort_order: int = 0


class NodeUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=160)
    category: str | None = Field(default=None, max_length=64)
    difficulty: int | None = Field(default=None, ge=1, le=5)
    exam_weight: int | None = Field(default=None, ge=1, le=100)
    phase: int | None = Field(default=None, ge=0, le=5)
    gesp_level: int | None = Field(default=None, ge=1, le=8)
    estimated_hours: float | None = Field(default=None, ge=0.5, le=20.0)
    position_x: float | None = None
    position_y: float | None = None
    summary: str | None = None
    sort_order: int | None = None


class EdgeCreateRequest(BaseModel):
    track_code: str
    source_node_id: str
    target_node_id: str
    relation: str = "prerequisite"


class LessonCreateRequest(BaseModel):
    node_id: str
    title: str = Field(..., min_length=1, max_length=200)
    content_md: str = ""
    story_md: str = ""
    knowledge_md: str = ""
    slides_md: str = ""
    quick_checks: list[dict[str, Any]] = Field(default_factory=list)
    interactive_blocks: list[dict[str, Any]] = Field(default_factory=list)
    video_url: str | None = None
    estimated_minutes: int = Field(default=15, ge=1, le=240)
    sort_order: int = 0


class LessonUpdateRequest(BaseModel):
    title: str | None = None
    content_md: str | None = None
    story_md: str | None = None
    knowledge_md: str | None = None
    slides_md: str | None = None
    quick_checks: list[dict[str, Any]] | None = None
    interactive_blocks: list[dict[str, Any]] | None = None
    video_url: str | None = None
    estimated_minutes: int | None = Field(default=None, ge=1, le=240)
    sort_order: int | None = None


class ProblemCreateRequest(BaseModel):
    track_code: str
    node_id: str
    slug: str = Field(..., min_length=1, max_length=120)
    pid: str = Field(..., min_length=1, max_length=40)
    title: str = Field(..., min_length=1, max_length=200)
    competition: Literal["oi", "llm"] = "oi"
    kind: Literal[
        "oi_objective",
        "oi_code",
        "llm_objective",
        "llm_prompt",
        "llm_agent",
        "llm_python_lab",
    ]
    difficulty: int = Field(default=2, ge=1, le=5)
    difficulty_rating: int = Field(default=1000, ge=600, le=3500)
    cognitive_level: Literal["T1", "T2", "T3", "T4"] = "T2"
    source_series: str = Field(default="original", max_length=64)
    quality_tier: Literal["S", "A", "B"] = "A"
    usage_pools: list[str] = Field(default_factory=lambda: ["practice_pool"])
    copyright_status: Literal["clean", "review_required"] = "clean"
    dimension_weights: dict[str, float] = Field(default_factory=dict)
    content_md: str = ""
    tags: list[str] = Field(default_factory=list)
    time_limit_ms: int = Field(default=1000, ge=100, le=10000)
    memory_limit_mb: int = Field(default=256, ge=16, le=2048)
    config_yaml: str | None = None
    eval_spec: dict[str, Any] = Field(default_factory=dict)
    starter_code: dict[str, str] = Field(default_factory=dict)
    samples: list[dict[str, str]] = Field(default_factory=list)
    is_diagnostic: bool = False


class ProblemUpdateRequest(BaseModel):
    title: str | None = None
    node_id: str | None = None
    difficulty: int | None = Field(default=None, ge=1, le=5)
    difficulty_rating: int | None = Field(default=None, ge=600, le=3500)
    cognitive_level: Literal["T1", "T2", "T3", "T4"] | None = None
    source_series: str | None = None
    quality_tier: Literal["S", "A", "B"] | None = None
    usage_pools: list[str] | None = None
    copyright_status: Literal["clean", "review_required"] | None = None
    dimension_weights: dict[str, float] | None = None
    content_md: str | None = None
    tags: list[str] | None = None
    time_limit_ms: int | None = Field(default=None, ge=100, le=10000)
    memory_limit_mb: int | None = Field(default=None, ge=16, le=2048)
    config_yaml: str | None = None
    eval_spec: dict[str, Any] | None = None
    starter_code: dict[str, str] | None = None
    samples: list[dict[str, str]] | None = None
    is_diagnostic: bool | None = None
    is_archived: bool | None = None


class AIGenerateDraftRequest(BaseModel):
    mode: Literal["variant", "explanation", "rubric"] = "variant"
    source_problem_id: str | None = None
    topic: str | None = Field(default=None, max_length=200)
    difficulty: int = Field(default=2, ge=1, le=5)


class AIProviderCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    provider_type: str = Field(default="openai_compatible", max_length=32)
    base_url: str = Field(..., min_length=1, max_length=300)
    api_key: str = Field(default="", max_length=300)
    model_name: str = Field(..., min_length=1, max_length=120)
    purpose: Literal["general", "tutor", "judge", "author", "authoring"] = "general"
    daily_token_limit_per_student: int = Field(default=50000, ge=1000, le=10_000_000)
    is_active: bool = True
    is_default: bool = False


class AIProviderUpdateRequest(BaseModel):
    name: str | None = None
    provider_type: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    model_name: str | None = None
    purpose: Literal["general", "tutor", "judge", "author", "authoring"] | None = None
    daily_token_limit_per_student: int | None = Field(default=None, ge=1000, le=10_000_000)
    is_active: bool | None = None
    is_default: bool | None = None


class AdminCreateUserRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)
    display_name: str = Field(..., min_length=1, max_length=100)
    email: str | None = None
    role: Literal["super_admin", "content_author", "coach", "student"] = "student"
    target_track_code: str | None = None
    learning_pace: Literal["primary", "junior", "senior"] = "junior"
    class_id: str | None = None


class BulkMigrateRequest(BaseModel):
    problems: list[dict[str, Any]] = Field(default_factory=list)
    lesson_overlays: list[dict[str, Any]] = Field(default_factory=list)
    exams: list[dict[str, Any]] = Field(default_factory=list)
    archive_slugs: list[str] = Field(default_factory=list)


# --- V3/V6/V8 Mixed Diagnostic ---
class DiagnosticStartRequest(BaseModel):
    preset: Literal[
        "sprout_25",
        "beginner_45",
        "csp_j_90",
        "csp_s_120",
        "noip_150",
        "provincial_180",
        "unit_30",
        "weakness_15",
    ] = "csp_j_90"
    phase: int | None = Field(default=None, ge=0, le=5)
    node_ids: list[str] | None = None
    topic_category: str | None = Field(default=None, max_length=64)
    resume: bool = False


class StudentOnboardingRequest(BaseModel):
    mode: Literal["zero_basis", "experienced"]
    age_band: Literal["early_primary", "upper_primary", "junior", "senior"] | None = None
    entry_background: Literal["zero", "scratch_python", "cpp_basic", "contest"] | None = None
    study_goal_type: Literal["interest", "gesp", "csp_j", "csp_s", "noip", "class_sync"] | None = None
    exam_target_date: date | None = None
    weekly_days: int | None = Field(default=None, ge=1, le=7)
    minutes: Literal[10, 20, 40] | None = None


class StudentProfileUpdateRequest(BaseModel):
    age_band: Literal["early_primary", "upper_primary", "junior", "senior"] | None = None
    entry_background: Literal["zero", "scratch_python", "cpp_basic", "contest"] | None = None
    study_goal_type: Literal["interest", "gesp", "csp_j", "csp_s", "noip", "class_sync"] | None = None
    exam_target_date: date | None = None
    weekly_days: int | None = Field(default=None, ge=1, le=7)
    reading_mode: Literal["early", "guided", "standard", "contest"] | None = None
    goal: Literal["learn", "practice", "exam"] | None = None
    minutes: Literal[10, 20, 40] | None = None


class QuickPlacementRequest(BaseModel):
    action: Literal["start", "answer"] = "start"
    history: list[dict[str, Any]] = Field(default_factory=list)
    mode: Literal["quick_5", "adaptive_8"] | None = None
    age_band: Literal["early_primary", "upper_primary", "junior", "senior"] | None = None
    background: Literal["zero", "scratch_python", "cpp_basic", "contest"] | None = None


class TeacherProblemPoolUpdateRequest(BaseModel):
    is_exam_reserved: bool | None = None
    usage_pools: list[str] | None = None
    quality_tier: Literal["S", "A", "B"] | None = None
    cognitive_level: Literal["T1", "T2", "T3", "T4"] | None = None
    difficulty_rating: int | None = Field(default=None, ge=500, le=3200)
    is_archived: bool | None = None
    audit_status: Literal[
        "unreviewed", "verified", "needs_fix", "approved", "needs_revision", "rejected"
    ] | None = None
    audit_notes: str | None = Field(default=None, max_length=2000)


class DiagnosticRunCodeRequest(BaseModel):
    problem_id: str
    language: str = Field(default="cpp17", max_length=32)
    code: str = Field(..., min_length=1, max_length=200_000)
    stdin: str = Field(default="", max_length=200_000)


class DiagnosticSubmitCodeRequest(BaseModel):
    problem_id: str
    language: str = Field(default="cpp17", max_length=32)
    code: str = Field(..., min_length=1, max_length=200_000)


class DiagnosticFinishRequest(BaseModel):
    objective_answers: dict[str, Any] = Field(default_factory=dict)
    answers: dict[str, Any] | None = None
    objective_meta: dict[str, dict[str, Any]] = Field(default_factory=dict)


class DiagnosticApplyPlanRequest(BaseModel):
    add_mistakes: bool = True


# --- V3 Teacher Portal ---
class CreateClassRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    track_code: str = Field(default="oi_csp_j", max_length=64)
    campus_id: str | None = None


class BatchStudentIdsRequest(BaseModel):
    student_ids: list[str] = Field(default_factory=list)


class TeacherStageUpdateRequest(BaseModel):
    assigned_track_code: str | None = Field(default=None, max_length=64)
    learning_pace: Literal["primary", "junior", "senior"] | None = None
    oi_rating: int | None = Field(default=None, ge=600, le=2600)


class TeacherLessonUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    story_md: str | None = None
    knowledge_md: str | None = None
    slides_md: str | None = None
    slides_json: dict[str, Any] | None = None
    vibe_script_json: dict[str, Any] | None = None
    vibe_audio_url: str | None = None
    vibe_duration_ms: int | None = Field(default=None, ge=0)
    exam_value_meta: dict[str, Any] | None = None
    quick_checks: list[dict[str, Any]] | None = None
    interactive_blocks: list[dict[str, Any]] | None = None
    video_url: str | None = None
    estimated_minutes: int | None = Field(default=None, ge=1, le=240)
    rebuild_pptx: bool = True


class ExportMp4Request(BaseModel):
    force_rebuild: bool = False
    include_narration: bool = True


class AIGeneratePPTRequest(BaseModel):
    focus_notes: str = Field(default="", max_length=1000)
    target_slides: int = Field(default=12, ge=8, le=18)
    rebuild_knowledge: bool = True
    rebuild_pptx: bool = True


class BatchBuildPPTXRequest(BaseModel):
    only_missing: bool = False
    node_codes: list[str] | None = None


class ParentReportLinkCreateRequest(BaseModel):
    expires_days: int = Field(default=30, ge=1, le=365)


# --- V3 Super Admin Console ---
class CampusCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    code: str = Field(..., min_length=1, max_length=64)
    address: str = Field(default="", max_length=255)
    is_active: bool = True


class CampusUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    address: str | None = Field(default=None, max_length=255)
    is_active: bool | None = None


class ConsoleCreateUserRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)
    display_name: str = Field(..., min_length=1, max_length=100)
    email: str | None = Field(default=None, max_length=160)
    role: Literal["super_admin", "content_author", "coach", "student"] = "student"
    campus_id: str | None = None
    enabled_competitions: list[str] = Field(default_factory=lambda: ["oi"])
    assigned_track_code: str = Field(default="oi_csp_j", max_length=64)
    learning_pace: Literal["primary", "junior", "senior"] = "junior"
    season_years: int | None = Field(default=1, ge=1, le=10)
    custom_end_year: int | None = Field(default=None, ge=2020, le=2099)
    expires_at: datetime | None = None
    class_id: str | None = None


class ConsoleUpdateUserRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    email: str | None = Field(default=None, max_length=160)
    role: Literal["super_admin", "content_author", "coach", "student"] | None = None
    campus_id: str | None = None
    enabled_competitions: list[str] | None = None
    assigned_track_code: str | None = Field(default=None, max_length=64)
    learning_pace: Literal["primary", "junior", "senior"] | None = None
    oi_rating: int | None = Field(default=None, ge=600, le=2600)
    is_active: bool | None = None
    season_years: int | None = Field(default=None, ge=1, le=10)
    custom_end_year: int | None = Field(default=None, ge=2020, le=2099)
    expires_at: datetime | None = None
    new_password: str | None = Field(default=None, min_length=6, max_length=128)


class ConsoleRenewUserRequest(BaseModel):
    season_years: int = Field(default=1, ge=1, le=10)
    custom_end_year: int | None = Field(default=None, ge=2020, le=2099)


class ConsoleResetPasswordRequest(BaseModel):
    new_password: str | None = Field(default=None, min_length=6, max_length=128)


class ConsoleBatchImportUsersRequest(BaseModel):
    csv_text: str | None = None
    rows: list[dict[str, Any]] | None = None
    campus_id: str | None = None
    class_id: str | None = None
    enabled_competitions: list[str] = Field(default_factory=lambda: ["oi"])
    assigned_track_code: str = Field(default="oi_csp_j", max_length=64)
    learning_pace: Literal["primary", "junior", "senior"] = "junior"
    season_years: int = Field(default=1, ge=1, le=10)
    custom_end_year: int | None = Field(default=None, ge=2020, le=2099)


class CopyrightResolveRequest(BaseModel):
    action: Literal["archive", "approve_clean", "keep_quarantined"]
    note: str = Field(default="", max_length=500)


# --- V4 Learn-by-Doing Examples & Keyboard Dojo ---
class ExampleRunRequest(BaseModel):
    language: str = Field(default="cpp17", max_length=32)
    code: str = Field(..., min_length=1, max_length=200_000)
    stdin: str = Field(default="", max_length=200_000)
    debug_asan: bool = False


class ExampleSubmitRequest(BaseModel):
    language: str = Field(default="cpp17", max_length=32)
    code: str = Field(..., min_length=1, max_length=200_000)


class ExampleHintRequest(BaseModel):
    code: str = Field(default="", max_length=100_000)


class KeyboardProgressRequest(BaseModel):
    stage_code: Literal["stage_1_keywords", "stage_2_symbols", "stage_3_statements", "stage_4_hello"]
    wpm: int = Field(default=0, ge=0, le=500)
    accuracy: float = Field(..., ge=0.0, le=100.0)


# --- V4 13-Tier Official Smart Exam Engine ---
ExamLevelLiteral = Literal[
    "gesp_1",
    "gesp_2",
    "gesp_3",
    "gesp_4",
    "gesp_5",
    "gesp_6",
    "gesp_7",
    "gesp_8",
    "csp_j_prelim",
    "csp_j_final",
    "csp_s_prelim",
    "csp_s_final",
    "noip",
    "provincial",
]


class SmartExamGenerateRequest(BaseModel):
    exam_level: ExamLevelLiteral | None = None


class TeacherSmartDraftRequest(BaseModel):
    exam_level: ExamLevelLiteral
    title: str | None = Field(default=None, max_length=200)
    target_class_id: str | None = None
    target_bootcamp_id: str | None = None
    focus_node_ids: list[str] = Field(default_factory=list)
    duration_minutes: int | None = Field(default=None, ge=15, le=360)


class TeacherExamReplaceSlotRequest(BaseModel):
    slot_index: int = Field(..., ge=0, le=20)
    replacement_problem_id: str | None = None


class TeacherExamUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    duration_minutes: int | None = Field(default=None, ge=15, le=360)
    slot_scores: dict[str, int] | None = None


class TeacherExamPublishRequest(BaseModel):
    target_class_id: str | None = None
    target_bootcamp_id: str | None = None
    target_student_ids: list[str] = Field(default_factory=list)
