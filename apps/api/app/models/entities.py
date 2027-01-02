from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

JSONType = JSON().with_variant(JSONB(), "postgresql")


def _uuid() -> str:
    return str(uuid.uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _default_usage_pools() -> list[str]:
    return ["practice_pool"]


def _default_enabled_competitions() -> list[str]:
    return ["oi"]


def _default_dimension_weights() -> dict[str, float]:
    return {"impl": 0.25, "model": 0.25, "thinking": 0.2, "opt": 0.15, "theory": 0.15}


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    plan: Mapped[str] = mapped_column(String(32), default="standard", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class Campus(Base):
    __tablename__ = "campuses"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_campuses_tenant_code"),
        Index("ix_campuses_tenant_active", "tenant_id", "is_active"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    address: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("tenant_id", "username", name="uq_users_tenant_username"),
        Index("ix_users_tenant_role", "tenant_id", "role"),
        Index("ix_users_tenant_rating", "tenant_id", "oi_rating"),
        Index("ix_users_tenant_campus", "tenant_id", "campus_id"),
        Index("ix_users_tenant_expires", "tenant_id", "role", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    campus_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("campuses.id", ondelete="SET NULL"), nullable=True, index=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    email: Mapped[str | None] = mapped_column(String(160), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="student", nullable=False)
    target_track_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    assigned_track_code: Mapped[str] = mapped_column(String(64), default="oi_csp_j", nullable=False)
    enabled_competitions: Mapped[list[str]] = mapped_column(JSONType, default=_default_enabled_competitions, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    exam_target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # V2 5-Dimension OI Rating & Study Profile
    oi_rating: Mapped[int] = mapped_column(Integer, default=800, nullable=False)
    impl_rating: Mapped[int] = mapped_column(Integer, default=800, nullable=False)
    model_rating: Mapped[int] = mapped_column(Integer, default=800, nullable=False)
    thinking_rating: Mapped[int] = mapped_column(Integer, default=800, nullable=False)
    opt_rating: Mapped[int] = mapped_column(Integer, default=800, nullable=False)
    theory_rating: Mapped[int] = mapped_column(Integer, default=800, nullable=False)
    learning_pace: Mapped[str] = mapped_column(String(24), default="junior", nullable=False)
    study_mode: Mapped[str] = mapped_column(String(24), default="foundation", nullable=False)
    sprint_target_tier: Mapped[str] = mapped_column(String(24), default="T1_T2", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    campus: Mapped[Campus | None] = relationship("Campus")


class ClassRoom(Base):
    __tablename__ = "classes"
    __table_args__ = (
        Index("ix_classes_tenant_coach", "tenant_id", "coach_id"),
        Index("ix_classes_tenant_campus", "tenant_id", "campus_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    campus_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("campuses.id", ondelete="SET NULL"), nullable=True, index=True)
    coach_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    track_code: Mapped[str] = mapped_column(String(64), default="oi_csp_j", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class ClassMember(Base):
    __tablename__ = "class_members"
    __table_args__ = (
        UniqueConstraint("class_id", "user_id", name="uq_class_members_class_user"),
        Index("ix_class_members_tenant_class", "tenant_id", "class_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    class_id: Mapped[str] = mapped_column(String(36), ForeignKey("classes.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class ActivationCode(Base):
    __tablename__ = "activation_codes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    track_codes: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    duration_days: Mapped[int] = mapped_column(Integer, default=365, nullable=False)
    max_uses: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    used_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class UserEntitlement(Base):
    __tablename__ = "user_entitlements"
    __table_args__ = (Index("ix_entitlements_tenant_user_track", "tenant_id", "user_id", "track_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    track_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_code_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("activation_codes.id", ondelete="SET NULL"), nullable=True)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Track(Base):
    __tablename__ = "tracks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_tracks_tenant_code"),
        Index("ix_tracks_tenant_comp", "tenant_id", "competition", "sort_order"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    competition: Mapped[str] = mapped_column(String(16), nullable=False)  # oi | llm
    stage: Mapped[str] = mapped_column(String(32), default="L1", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class KnowledgeNode(Base):
    __tablename__ = "knowledge_nodes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_nodes_tenant_code"),
        Index("ix_nodes_tenant_track", "tenant_id", "track_id", "sort_order"),
        Index("ix_nodes_tenant_phase_gesp", "tenant_id", "phase", "gesp_level"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    track_id: Mapped[str] = mapped_column(String(36), ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False, index=True)
    code: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    category: Mapped[str] = mapped_column(String(64), default="核心考点", nullable=False)
    difficulty: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    exam_weight: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    position_x: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    position_y: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    summary: Mapped[str] = mapped_column(Text, default="", nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # V2 Canonical 6-Stage Curriculum Metadata
    phase: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    gesp_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    estimated_hours: Mapped[float] = mapped_column(Float, default=2.5, nullable=False)
    is_canonical: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    track: Mapped[Track] = relationship("Track")


class GoalTrackNode(Base):
    """Maps canonical 68-node backbone onto the 5 OI Goal Track Views (sharing user_mastery)."""

    __tablename__ = "goal_track_nodes"
    __table_args__ = (
        UniqueConstraint("track_id", "node_id", name="uq_goal_track_nodes_track_node"),
        Index("ix_goal_track_nodes_tenant_track", "tenant_id", "track_id", "sort_order"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    track_id: Mapped[str] = mapped_column(String(36), ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False, index=True)
    node_id: Mapped[str] = mapped_column(String(36), ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), nullable=False, index=True)
    gesp_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_core: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    node: Mapped[KnowledgeNode] = relationship("KnowledgeNode")


class KnowledgeEdge(Base):
    __tablename__ = "knowledge_edges"
    __table_args__ = (
        UniqueConstraint("source_node_id", "target_node_id", name="uq_edges_src_tgt"),
        Index("ix_edges_tenant_track", "tenant_id", "track_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    track_id: Mapped[str] = mapped_column(String(36), ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False, index=True)
    source_node_id: Mapped[str] = mapped_column(String(36), ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), nullable=False, index=True)
    target_node_id: Mapped[str] = mapped_column(String(36), ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), nullable=False, index=True)
    relation: Mapped[str] = mapped_column(String(32), default="prerequisite", nullable=False)


class Lesson(Base):
    __tablename__ = "lessons"
    __table_args__ = (Index("ix_lessons_tenant_node", "tenant_id", "node_id", "sort_order"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    node_id: Mapped[str] = mapped_column(String(36), ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content_md: Mapped[str] = mapped_column(Text, default="", nullable=False)
    # V2 4-Piece Courseware fields
    story_md: Mapped[str] = mapped_column(Text, default="", nullable=False)
    knowledge_md: Mapped[str] = mapped_column(Text, default="", nullable=False)
    slides_md: Mapped[str] = mapped_column(Text, default="", nullable=False)
    pptx_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # V5.2 Structured Slides, Vibe Script/Audio & Exam Value Metadata
    slides_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    vibe_script_json: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    vibe_audio_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    vibe_duration_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    exam_value_meta: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    quick_checks: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    interactive_blocks: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    video_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    estimated_minutes: Mapped[int] = mapped_column(Integer, default=15, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    node: Mapped[KnowledgeNode] = relationship("KnowledgeNode")


class LessonCompletion(Base):
    __tablename__ = "lesson_completions"
    __table_args__ = (
        UniqueConstraint("user_id", "lesson_id", name="uq_lesson_completions_user_lesson"),
        Index("ix_lesson_completions_tenant_user", "tenant_id", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    lesson_id: Mapped[str] = mapped_column(String(36), ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False, index=True)
    quick_check_passed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    quick_check_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class Problem(Base):
    __tablename__ = "problems"
    __table_args__ = (
        UniqueConstraint("tenant_id", "slug", name="uq_problems_tenant_slug"),
        Index("ix_problems_tenant_track_node_kind", "tenant_id", "track_id", "node_id", "kind"),
        Index("ix_problems_tenant_comp_kind", "tenant_id", "competition", "kind"),
        Index(
            "ix_problems_tenant_rating_tier",
            "tenant_id",
            "competition",
            "copyright_status",
            "difficulty_rating",
            "quality_tier",
        ),
        Index("ix_problems_tenant_source_cog", "tenant_id", "source_series", "cognitive_level"),
        Index("ix_problems_tenant_archived", "tenant_id", "is_archived", "copyright_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    track_id: Mapped[str] = mapped_column(String(36), ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False, index=True)
    node_id: Mapped[str] = mapped_column(String(36), ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    pid: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    competition: Mapped[str] = mapped_column(String(16), nullable=False)  # oi | llm
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    difficulty: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    # V2 Curation, Rating, Cognitive Level & 5-Dim Weights
    source_series: Mapped[str] = mapped_column(String(64), default="original", nullable=False, index=True)
    quality_tier: Mapped[str] = mapped_column(String(8), default="A", nullable=False, index=True)  # S | A | B
    usage_pools: Mapped[list[str]] = mapped_column(JSONType, default=_default_usage_pools, nullable=False)
    copyright_status: Mapped[str] = mapped_column(String(24), default="clean", nullable=False, index=True)  # clean | review_required
    cognitive_level: Mapped[str] = mapped_column(String(8), default="T2", nullable=False, index=True)  # T1 | T2 | T3 | T4
    difficulty_rating: Mapped[int] = mapped_column(Integer, default=1000, nullable=False, index=True)
    dimension_weights: Mapped[dict[str, float]] = mapped_column(JSONType, default=_default_dimension_weights, nullable=False)
    content_md: Mapped[str] = mapped_column(Text, default="", nullable=False)
    tags: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    time_limit_ms: Mapped[int] = mapped_column(Integer, default=1000, nullable=False)
    memory_limit_mb: Mapped[int] = mapped_column(Integer, default=256, nullable=False)
    config_yaml: Mapped[str | None] = mapped_column(Text, nullable=True)
    eval_spec: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    testdata_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    starter_code: Mapped[dict[str, str]] = mapped_column(JSONType, default=dict, nullable=False)
    samples: Mapped[list[dict[str, str]]] = mapped_column(JSONType, default=list, nullable=False)
    is_diagnostic: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    # V7 Problem Audit & Verification Metadata
    audit_status: Mapped[str] = mapped_column(String(24), default="unreviewed", nullable=False, index=True)  # unreviewed | verified | needs_fix
    audit_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    audited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    audited_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    track: Mapped[Track] = relationship("Track")
    node: Mapped[KnowledgeNode] = relationship("KnowledgeNode")
    node_links: Mapped[list[ProblemKnowledgeNode]] = relationship(
        "ProblemKnowledgeNode", back_populates="problem", cascade="all, delete-orphan"
    )
    solutions: Mapped[list[ProblemSolution]] = relationship(
        "ProblemSolution", back_populates="problem", cascade="all, delete-orphan", order_by="ProblemSolution.sort_order"
    )


class ProblemKnowledgeNode(Base):
    """Many-to-many link between Problems and Canonical Knowledge Nodes."""

    __tablename__ = "problem_knowledge_nodes"
    __table_args__ = (
        UniqueConstraint("problem_id", "node_id", name="uq_pkn_problem_node"),
        Index("ix_pkn_tenant_node_role", "tenant_id", "node_id", "role"),
        Index("ix_pkn_tenant_node_role_sort", "tenant_id", "node_id", "role", "sort_order"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    problem_id: Mapped[str] = mapped_column(String(36), ForeignKey("problems.id", ondelete="CASCADE"), nullable=False, index=True)
    node_id: Mapped[str] = mapped_column(String(36), ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), nullable=False, index=True)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    role: Mapped[str] = mapped_column(String(24), default="practice", nullable=False)  # example | practice
    drill_tier: Mapped[str | None] = mapped_column(String(32), nullable=True)  # imitation | core | variation | challenge
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    weight: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)

    problem: Mapped[Problem] = relationship("Problem", back_populates="node_links")
    node: Mapped[KnowledgeNode] = relationship("KnowledgeNode")


class ProblemSolution(Base):
    """Multi-solution approaches with 6-part golden example analysis & verified std.cpp."""

    __tablename__ = "problem_solutions"
    __table_args__ = (Index("ix_psol_tenant_problem", "tenant_id", "problem_id", "sort_order"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    problem_id: Mapped[str] = mapped_column(String(36), ForeignKey("problems.id", ondelete="CASCADE"), nullable=False, index=True)
    approach_name: Mapped[str] = mapped_column(String(256), nullable=False)
    time_complexity: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    space_complexity: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    target_stage: Mapped[str] = mapped_column(String(32), default="Phase 2", nullable=False)
    required_node_ids: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    six_part_analysis: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    std_code: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    problem: Mapped[Problem] = relationship("Problem", back_populates="solutions")


class Submission(Base):
    __tablename__ = "submissions"
    __table_args__ = (
        Index("ix_submissions_tenant_user_problem", "tenant_id", "user_id", "problem_id", "created_at"),
        Index("ix_submissions_tenant_user_created", "tenant_id", "user_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    problem_id: Mapped[str] = mapped_column(String(36), ForeignKey("problems.id", ondelete="CASCADE"), nullable=False, index=True)
    exam_attempt_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("exam_attempts.id", ondelete="SET NULL"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    language: Mapped[str | None] = mapped_column(String(32), nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="completed", nullable=False)
    verdict: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False)
    score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_score: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    time_ms: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    memory_kb: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    compile_output: Mapped[str] = mapped_column(Text, default="", nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    coach_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False, index=True)

    problem: Mapped[Problem] = relationship("Problem")


class UserMastery(Base):
    __tablename__ = "user_mastery"
    __table_args__ = (
        UniqueConstraint("user_id", "node_id", name="uq_user_mastery_user_node"),
        Index("ix_mastery_tenant_user", "tenant_id", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    node_id: Mapped[str] = mapped_column(String(36), ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), nullable=False, index=True)
    mastery_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    attempts_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    correct_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_review_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class MistakeBook(Base):
    __tablename__ = "mistake_book"
    __table_args__ = (
        UniqueConstraint("user_id", "problem_id", name="uq_mistake_book_user_problem"),
        Index("ix_mistake_tenant_user_status_review", "tenant_id", "user_id", "status", "next_review_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    problem_id: Mapped[str] = mapped_column(String(36), ForeignKey("problems.id", ondelete="CASCADE"), nullable=False, index=True)
    node_id: Mapped[str] = mapped_column(String(36), ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), nullable=False, index=True)
    last_submission_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("submissions.id", ondelete="SET NULL"), nullable=True)
    error_tag: Mapped[str] = mapped_column(String(64), default="WA", nullable=False)
    last_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    wrong_detail: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="open", nullable=False)  # open | reviewing | resolved
    review_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    next_review_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False, index=True)
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    problem: Mapped[Problem] = relationship("Problem")
    node: Mapped[KnowledgeNode] = relationship("KnowledgeNode")


class MistakeReflection(Base):
    """1-second post-AC error reflection feeding personal pre-exam pitfall checklist."""

    __tablename__ = "mistake_reflections"
    __table_args__ = (Index("ix_mref_tenant_user_tag", "tenant_id", "user_id", "tag"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    problem_id: Mapped[str] = mapped_column(String(36), ForeignKey("problems.id", ondelete="CASCADE"), nullable=False, index=True)
    submission_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("submissions.id", ondelete="SET NULL"), nullable=True)
    tag: Mapped[str] = mapped_column(String(32), nullable=False)  # idea_stuck | boundary_bug | overflow_oob | complexity_tle
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    problem: Mapped[Problem] = relationship("Problem")


class UserNodeOverride(Base):
    """Coach manual unlocks and jump-test node skips."""

    __tablename__ = "user_node_overrides"
    __table_args__ = (
        UniqueConstraint("user_id", "node_id", name="uq_user_node_override"),
        Index("ix_uno_tenant_user", "tenant_id", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    node_id: Mapped[str] = mapped_column(String(36), ForeignKey("knowledge_nodes.id", ondelete="CASCADE"), nullable=False, index=True)
    override_type: Mapped[str] = mapped_column(String(32), default="coach_override", nullable=False)  # jump_test | coach_override
    granted_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reason: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class Exam(Base):
    __tablename__ = "exams"
    __table_args__ = (
        Index("ix_exams_tenant_comp_track", "tenant_id", "competition", "track_code"),
        Index("ix_exams_tenant_source_status", "tenant_id", "source_type", "status"),
        Index("ix_exams_tenant_owner", "tenant_id", "owner_student_id"),
        Index("ix_exams_tenant_level", "tenant_id", "exam_level"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    track_id: Mapped[str] = mapped_column(String(36), ForeignKey("tracks.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    competition: Mapped[str] = mapped_column(String(16), nullable=False)
    track_code: Mapped[str] = mapped_column(String(64), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    problem_ids: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    strict_fullscreen: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # V4 Smart Exam & Targeted Push Fields
    source_type: Mapped[str] = mapped_column(String(24), default="template", nullable=False, index=True)  # teacher_assigned | smart_personal | template
    exam_level: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)  # gesp_1..gesp_8, csp_j_prelim, csp_j_final, csp_s_prelim, csp_s_final, noip, provincial
    status: Mapped[str] = mapped_column(String(24), default="published", nullable=False, index=True)  # draft | published
    owner_student_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    target_class_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("classes.id", ondelete="SET NULL"), nullable=True, index=True)
    target_bootcamp_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("bootcamps.id", ondelete="SET NULL"), nullable=True, index=True)
    target_student_ids: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    paper_blueprint: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class ExamAttempt(Base):
    __tablename__ = "exam_attempts"
    __table_args__ = (Index("ix_exam_attempts_tenant_user_exam", "tenant_id", "user_id", "exam_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    exam_id: Mapped[str] = mapped_column(String(36), ForeignKey("exams.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(24), default="in_progress", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    focus_loss_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    report: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)

    exam: Mapped[Exam] = relationship("Exam")


class ExamEvent(Base):
    __tablename__ = "exam_events"
    __table_args__ = (Index("ix_exam_events_attempt_created", "attempt_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    attempt_id: Mapped[str] = mapped_column(String(36), ForeignKey("exam_attempts.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    detail: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class AIProvider(Base):
    __tablename__ = "ai_providers"
    __table_args__ = (Index("ix_ai_providers_tenant_active", "tenant_id", "is_active", "purpose"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    provider_type: Mapped[str] = mapped_column(String(32), default="openai_compatible", nullable=False)
    base_url: Mapped[str] = mapped_column(String(300), nullable=False)
    api_key: Mapped[str] = mapped_column(String(300), default="", nullable=False)
    model_name: Mapped[str] = mapped_column(String(120), nullable=False)
    purpose: Mapped[str] = mapped_column(String(32), default="general", nullable=False)  # general | tutor | judge | authoring
    daily_token_limit_per_student: Mapped[int] = mapped_column(Integer, default=50000, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class AISession(Base):
    __tablename__ = "ai_sessions"
    __table_args__ = (Index("ix_ai_sessions_tenant_user_problem", "tenant_id", "user_id", "problem_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    problem_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("problems.id", ondelete="SET NULL"), nullable=True, index=True)
    lesson_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("lessons.id", ondelete="SET NULL"), nullable=True, index=True)
    messages: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class AIUsageLog(Base):
    __tablename__ = "ai_usage_logs"
    __table_args__ = (Index("ix_ai_usage_tenant_user_created", "tenant_id", "user_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    provider_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("ai_providers.id", ondelete="SET NULL"), nullable=True, index=True)
    purpose: Mapped[str] = mapped_column(String(32), default="tutor", nullable=False)
    model_name: Mapped[str] = mapped_column(String(120), default="local-socratic", nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False, index=True)


class Assignment(Base):
    __tablename__ = "assignments"
    __table_args__ = (Index("ix_assignments_tenant_class", "tenant_id", "class_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    class_id: Mapped[str] = mapped_column(String(36), ForeignKey("classes.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    track_code: Mapped[str] = mapped_column(String(64), default="oi_csp_j", nullable=False)
    problem_ids: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class Bootcamp(Base):
    __tablename__ = "bootcamps"
    __table_args__ = (
        Index("ix_bootcamps_tenant_coach", "tenant_id", "coach_id"),
        Index("ix_bootcamps_tenant_campus", "tenant_id", "campus_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    campus_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("campuses.id", ondelete="SET NULL"), nullable=True, index=True)
    class_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("classes.id", ondelete="SET NULL"), nullable=True, index=True)
    coach_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    days: Mapped[int] = mapped_column(Integer, default=12, nullable=False)
    daily_hours: Mapped[float] = mapped_column(Float, default=6.0, nullable=False)
    target_award: Mapped[str] = mapped_column(String(32), default="csp_j_1", nullable=False)
    province_tier: Mapped[str] = mapped_column(String(16), default="normal", nullable=False)  # strong | normal | light
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class BootcampMember(Base):
    __tablename__ = "bootcamp_members"
    __table_args__ = (
        UniqueConstraint("bootcamp_id", "user_id", name="uq_bootcamp_member_camp_user"),
        Index("ix_bm_tenant_camp", "tenant_id", "bootcamp_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    bootcamp_id: Mapped[str] = mapped_column(String(36), ForeignKey("bootcamps.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    tier: Mapped[str | None] = mapped_column(String(8), nullable=True)  # A | B | C
    feasibility: Mapped[str | None] = mapped_column(String(24), nullable=True)  # reachable | borderline | foundation
    sub_goal: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    placement_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    placement_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    gap_hours: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    award_readiness: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    promotion_suggestion: Mapped[str | None] = mapped_column(String(255), nullable=True)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)

    user: Mapped[User] = relationship("User")


class BootcampDailyPlan(Base):
    __tablename__ = "bootcamp_daily_plans"
    __table_args__ = (
        UniqueConstraint("bootcamp_id", "user_id", "day_index", name="uq_bdp_camp_user_day"),
        Index("ix_bdp_camp_user_day", "bootcamp_id", "user_id", "day_index"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    bootcamp_id: Mapped[str] = mapped_column(String(36), ForeignKey("bootcamps.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    day_index: Mapped[int] = mapped_column(Integer, nullable=False)
    day_type: Mapped[str] = mapped_column(String(24), default="study", nullable=False)  # study | exam | review
    theme: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    blocks: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class ParentReportToken(Base):
    """Zero-auth read-only parent learning report share tokens (expirable & revocable)."""

    __tablename__ = "parent_report_tokens"
    __table_args__ = (
        Index("ix_prt_tenant_student", "tenant_id", "student_id", "revoked"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    student_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    token: Mapped[str] = mapped_column(String(96), unique=True, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)

    student: Mapped[User] = relationship("User", foreign_keys=[student_id])


class DiagnosticSession(Base):
    """V3 Mixed Objective + C++ Coding Diagnostic Session (30 / 45 / 90 / 120 min)."""

    __tablename__ = "diagnostic_sessions"
    __table_args__ = (
        Index("ix_diag_sessions_tenant_user_status", "tenant_id", "user_id", "status", "started_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    preset: Mapped[str] = mapped_column(String(32), default="csp_j_90", nullable=False)  # beginner_45 | csp_j_90 | csp_s_120 | unit_30
    duration_minutes: Mapped[int] = mapped_column(Integer, default=90, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="in_progress", nullable=False)  # in_progress | submitted
    objective_items: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)
    coding_problem_ids: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)
    objective_answers: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    coding_submission_ids: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    objective_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    coding_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_score: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    report: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)


class AuditLog(Base):
    """Institutional Super Admin & sensitive action audit log."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_tenant_created", "tenant_id", "created_at"),
        Index("ix_audit_logs_tenant_action", "tenant_id", "action"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    actor_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    actor_username: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    target_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    detail: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False, index=True)


class ExampleAttempt(Base):
    """V4 Learn-by-Doing interactive example attempts (try-before-solution unlock & friendly error)."""

    __tablename__ = "example_attempts"
    __table_args__ = (
        Index("ix_example_attempts_user_lesson_prob", "user_id", "lesson_id", "problem_id", "created_at"),
        Index("ix_example_attempts_tenant_user", "tenant_id", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    lesson_id: Mapped[str] = mapped_column(String(36), ForeignKey("lessons.id", ondelete="CASCADE"), nullable=False, index=True)
    problem_id: Mapped[str] = mapped_column(String(36), ForeignKey("problems.id", ondelete="CASCADE"), nullable=False, index=True)
    language: Mapped[str] = mapped_column(String(32), default="cpp17", nullable=False)
    code: Mapped[str] = mapped_column(Text, default="", nullable=False)
    verdict: Mapped[str] = mapped_column(String(24), default="PENDING", nullable=False)
    score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_score: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    friendly_error: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    ai_error_hint: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, nullable=False)


class KeyboardProgress(Base):
    """V4 Phase 0 Beginner Keyboard & C++ Symbol Trainer stage progress."""

    __tablename__ = "keyboard_progress"
    __table_args__ = (
        UniqueConstraint("user_id", "stage_code", name="uq_keyboard_progress_user_stage"),
        Index("ix_keyboard_progress_tenant_user", "tenant_id", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(String(36), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    stage_code: Mapped[str] = mapped_column(String(40), nullable=False)
    best_wpm: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    best_accuracy: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    passed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False)


class ClassQuestion(Base):
    """Teacher help for one student in one class. No automatic code or chat attachments."""
    __tablename__ = "class_questions"
    __table_args__ = (
        Index("ix_question_class_state", "tenant_id", "class_id", "state", "updated_at"),
        Index("ix_question_student", "tenant_id", "student_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    class_id: Mapped[str] = mapped_column(ForeignKey("classes.id", ondelete="CASCADE"))
    student_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    node_id: Mapped[str | None] = mapped_column(ForeignKey("knowledge_nodes.id", ondelete="SET NULL"))
    problem_id: Mapped[str | None] = mapped_column(ForeignKey("problems.id", ondelete="SET NULL"))
    check_id: Mapped[str | None] = mapped_column(ForeignKey("problems.id", ondelete="SET NULL"))
    state: Mapped[str] = mapped_column(String(20), default="waiting")
    messages: Mapped[list[dict[str, str]]] = mapped_column(JSONType, default=list)
    diagnostic_context: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)

class LessonPractice(Base):
    """Low-stakes lesson review is separate from independent programming evidence."""

    __tablename__ = "lesson_practice"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "lesson_id", name="uq_lesson_practice_student"),
        Index("ix_practice_due", "tenant_id", "user_id", "next_review_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    lesson_id: Mapped[str] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"))
    node_id: Mapped[str] = mapped_column(ForeignKey("knowledge_nodes.id", ondelete="CASCADE"))
    state: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict)
    next_review_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class StudentPlan(Base):
    """Student choices and last checkpoint. Never grants access or mastery."""

    __tablename__ = "student_plans"
    __table_args__ = (Index("ix_plan_tenant_user", "tenant_id", "user_id"),)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    reading_mode: Mapped[str] = mapped_column(String(16), default="standard")
    goal: Mapped[str] = mapped_column(String(16), default="learn")
    minutes: Mapped[int] = mapped_column(Integer, default=20)
    node_id: Mapped[str | None] = mapped_column(ForeignKey("knowledge_nodes.id", ondelete="SET NULL"))
    step: Mapped[str | None] = mapped_column(String(16))
    checkpoint: Mapped[int] = mapped_column(Integer, default=0)
    profile_meta: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, onupdate=_utcnow)


class GoalCheck(Base):
    """First response to a short transfer check. It is never programming mastery."""
    __tablename__ = "goal_checks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "lesson_id", "goal", "form", name="uq_goal_once"),
        Index("ix_goal_due", "tenant_id", "user_id", "due_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    tenant_id: Mapped[str] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    lesson_id: Mapped[str] = mapped_column(ForeignKey("lessons.id", ondelete="CASCADE"))
    goal: Mapped[int] = mapped_column(Integer)
    form: Mapped[str] = mapped_column(String(1))
    correct: Mapped[list[bool]] = mapped_column(JSONType)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
