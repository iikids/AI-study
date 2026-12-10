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


class UserUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    target_track_code: str | None = Field(default=None, max_length=64)
    exam_target_date: date | None = None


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


class RunProblemRequest(BaseModel):
    # OI code fields
    language: str | None = None
    code: str | None = None
    stdin: str = ""
    # LLM prompt fields
    system_prompt: str | None = None
    user_prompt: str | None = None
    test_input: str = ""


class SubmitProblemRequest(BaseModel):
    # Objective
    answers: dict[str, Any] | None = None
    # OI code
    language: str | None = None
    code: str | None = None
    # LLM prompt
    system_prompt: str | None = None
    user_prompt: str | None = None


# --- Diagnostic ---
class DiagnosticSubmitRequest(BaseModel):
    answers: dict[str, dict[str, Any]] = Field(default_factory=dict)


# --- Mistakes ---
class MistakeResolveRequest(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


# --- AI Tutor ---
class AITutorRequest(BaseModel):
    problem_id: str | None = None
    lesson_id: str | None = None
    level: Literal["L1", "L2", "L3"] = "L1"
    message: str = Field(..., min_length=1, max_length=4000)
    code: str | None = Field(default=None, max_length=100_000)
    prompt_draft: str | None = Field(default=None, max_length=50_000)
    last_verdict: str | None = Field(default=None, max_length=32)
    session_id: str | None = None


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


# --- Admin CMS ---
class NodeCreateRequest(BaseModel):
    track_code: str
    code: str = Field(..., min_length=1, max_length=80)
    title: str = Field(..., min_length=1, max_length=160)
    category: str = Field(default="核心考点", max_length=64)
    difficulty: int = Field(default=2, ge=1, le=5)
    exam_weight: int = Field(default=50, ge=1, le=100)
    position_x: float = 0.0
    position_y: float = 0.0
    summary: str = ""
    sort_order: int = 0


class NodeUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=160)
    category: str | None = Field(default=None, max_length=64)
    difficulty: int | None = Field(default=None, ge=1, le=5)
    exam_weight: int | None = Field(default=None, ge=1, le=100)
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
    interactive_blocks: list[dict[str, Any]] = Field(default_factory=list)
    video_url: str | None = None
    estimated_minutes: int = Field(default=15, ge=1, le=240)
    sort_order: int = 0


class LessonUpdateRequest(BaseModel):
    title: str | None = None
    content_md: str | None = None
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
    content_md: str | None = None
    tags: list[str] | None = None
    time_limit_ms: int | None = Field(default=None, ge=100, le=10000)
    memory_limit_mb: int | None = Field(default=None, ge=16, le=2048)
    config_yaml: str | None = None
    eval_spec: dict[str, Any] | None = None
    starter_code: dict[str, str] | None = None
    samples: list[dict[str, str]] | None = None
    is_diagnostic: bool | None = None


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
    purpose: Literal["general", "tutor", "judge", "author"] = "general"
    daily_token_limit_per_student: int = Field(default=50000, ge=1000, le=10_000_000)
    is_active: bool = True
    is_default: bool = False


class AIProviderUpdateRequest(BaseModel):
    name: str | None = None
    provider_type: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    model_name: str | None = None
    purpose: Literal["general", "tutor", "judge", "author"] | None = None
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
    class_id: str | None = None
