from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field, AliasChoices


VerdictType = Literal["AC", "WA", "TLE", "MLE", "RE", "OLE", "CE", "SE", "SKIPPED"]
RunStatusType = Literal["OK", "CE", "TLE", "MLE", "RE", "OLE", "SE"]
GenerateStatusType = Literal[
    "OK",
    "CE",
    "SAMPLE_FAILED",
    "GEN_FAILED",
    "VALIDATOR_FAILED",
    "STD_FAILED",
    "SE",
]


class RunRequest(BaseModel):
    language: str = Field(..., description="cpp14 | cpp17 | cpp20 | c | python3 (or Hydro aliases)")
    code: str = Field(..., min_length=1, max_length=256_000)
    stdin: str = Field(default="")
    time_limit_ms: int = Field(default=2000, ge=100, le=10000)
    memory_limit_mb: int = Field(default=256, ge=16, le=512)
    debug_asan: bool = Field(default=False)


class RunResponse(BaseModel):
    status: RunStatusType
    stdout: str = ""
    stderr: str = ""
    compile_output: str = ""
    time_ms: int = 0
    memory_kb: int = 0
    exit_code: int = 0


class InlineTestcase(BaseModel):
    id: str = Field(default="")
    subtask_id: int = Field(default=1, ge=1)
    input: str = Field(default="")
    expected_output: str = Field(
        default="",
        validation_alias=AliasChoices("expected_output", "output"),
    )
    score: int | None = Field(default=None, ge=0, le=1000)


class JudgeRequest(BaseModel):
    submission_id: str | None = None
    language: str = Field(..., description="cpp14 | cpp17 | cpp20 | c | python3")
    code: str = Field(..., min_length=1, max_length=256_000)
    time_limit_ms: int | None = Field(default=None, ge=100, le=10000)
    memory_limit_mb: int | None = Field(default=None, ge=16, le=512)
    testdata_dir: str | None = Field(
        default=None,
        validation_alias=AliasChoices("testdata_dir", "testdata_path"),
    )
    config_yaml: str | None = None
    checker_type: str | None = None
    checker_code: str | None = None
    testcases: list[InlineTestcase] | None = Field(
        default=None,
        validation_alias=AliasChoices("testcases", "cases"),
    )


class CaseResult(BaseModel):
    id: str
    subtask_id: int
    verdict: VerdictType
    time_ms: int = 0
    memory_kb: int = 0
    score: int = 0
    max_score: int = 0
    message: str = ""
    input_name: str = ""
    stdout_preview: str = ""
    expected_preview: str = ""


class SubtaskResult(BaseModel):
    id: int
    type: str = "sum"
    verdict: VerdictType
    score: int = 0
    max_score: int = 0
    cases: list[str] = Field(default_factory=list)


class JudgeResponse(BaseModel):
    verdict: VerdictType
    score: int = 0
    max_score: int = 100
    time_ms: int = 0
    memory_kb: int = 0
    compile_output: str = ""
    message: str = ""
    subtasks: list[SubtaskResult] = Field(default_factory=list)
    cases: list[CaseResult] = Field(default_factory=list)


class SubmitJobResponse(BaseModel):
    job_id: str
    status: str = "queued"


class HealthResponse(BaseModel):
    status: str
    go_judge: str
    go_judge_ok: bool
    go_judge_version: str = ""
    languages: list[str]
    max_concurrency: int
    active_jobs: int


class SampleCase(BaseModel):
    input: str = Field(default="")
    output: str = Field(
        default="",
        validation_alias=AliasChoices("output", "expected_output"),
    )


class GenerateTestdataRequest(BaseModel):
    std_code: str = Field(..., min_length=1, max_length=256_000)
    language: str = Field(default="cpp17", description="cpp14 | cpp17 | cpp20 | c | python3")
    samples: list[SampleCase] = Field(default_factory=list, max_length=20)
    gen_code: str = Field(..., min_length=1, max_length=256_000)
    validator_code: str | None = Field(default=None, max_length=256_000)
    case_count: int = Field(default=10, ge=1, le=20)
    time_limit_ms: int = Field(default=1000, ge=100, le=10000)
    memory_limit_mb: int = Field(default=256, ge=16, le=512)
    target_dir: str = Field(..., min_length=1, max_length=256)
    checker_type: str = Field(default="default")


class SampleCheckResult(BaseModel):
    sample_id: int
    verdict: VerdictType
    time_ms: int = 0
    memory_kb: int = 0
    actual_preview: str = ""
    expected_preview: str = ""
    message: str = ""


class GeneratedCaseMetric(BaseModel):
    case_id: int
    in_bytes: int = 0
    out_bytes: int = 0
    time_ms: int = 0
    memory_kb: int = 0
    in_preview: str = ""
    out_preview: str = ""
    status: str = "OK"
    message: str = ""


class GenerateTestdataResponse(BaseModel):
    ok: bool
    status: GenerateStatusType
    error: str = ""
    compile_output: str = ""
    target_dir: str = ""
    config_yaml: str = ""
    total_bytes: int = 0
    sample_results: list[SampleCheckResult] = Field(default_factory=list)
    cases: list[GeneratedCaseMetric] = Field(default_factory=list)


StressStatusType = Literal[
    "MATCHED",
    "MISMATCH",
    "CE_BRUTE",
    "CE_SOL",
    "CE_GEN",
    "GEN_ERROR",
    "BRUTE_ERROR",
    "SOL_ERROR",
    "TIMEOUT",
]


class StressTestRequest(BaseModel):
    brute_code: str = Field(..., min_length=1, max_length=256_000)
    sol_code: str = Field(..., min_length=1, max_length=256_000)
    gen_code: str = Field(..., min_length=1, max_length=256_000)
    gen_lang: Literal["python3", "cpp17"] = "python3"
    rounds: int = Field(default=20, ge=1, le=30)
    language: str = Field(default="cpp17", description="cpp14 | cpp17 | cpp20 | c | python3")
    time_limit_ms: int = Field(default=1000, ge=100, le=3000)
    memory_limit_mb: int = Field(default=256, ge=16, le=512)
    max_wall_seconds: float = Field(default=12.0, ge=2.0, le=15.0)


class StressTestResponse(BaseModel):
    status: StressStatusType
    rounds_run: int = 0
    total_rounds: int = 0
    elapsed_ms: int = 0
    failed_round: int | None = None
    failing_input: str = ""
    brute_output: str = ""
    sol_output: str = ""
    compile_output: str = ""
    message: str = ""
