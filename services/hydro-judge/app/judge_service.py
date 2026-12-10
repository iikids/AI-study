from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from redis.asyncio import Redis

from .checkers import run_builtin_checker
from .config import Settings
from .go_judge_client import GoJudgeClient, LANGUAGES, resolve_language
from .hydro_config import ResolvedSubtask, load_problem_spec
from .models import (
    CaseResult,
    JudgeRequest,
    JudgeResponse,
    RunRequest,
    RunResponse,
    SubtaskResult,
    VerdictType,
)

logger = logging.getLogger(__name__)


def _preview(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "...(truncated)"


def _subtask_verdict(cases: list[CaseResult]) -> VerdictType:
    if not cases:
        return "SE"
    for c in cases:
        if c.verdict != "AC":
            return c.verdict
    return "AC"


def _overall_verdict(subtasks: list[SubtaskResult], cases: list[CaseResult]) -> VerdictType:
    if not cases:
        return "SE"
    if any(c.verdict == "SE" for c in cases):
        return "SE"
    if all(c.verdict == "AC" for c in cases):
        return "AC"
    # Hydro convention: first non-AC case verdict while score holds exact partial points
    for c in cases:
        if c.verdict not in ("AC", "SKIPPED"):
            return c.verdict
    for st in subtasks:
        if st.verdict != "AC":
            return st.verdict
    return "WA"


class HydroJudgeService:
    def __init__(
        self,
        settings: Settings,
        client: GoJudgeClient,
        redis: Redis | None = None,
    ) -> None:
        self.settings = settings
        self.client = client
        self.redis = redis
        self._sem = asyncio.Semaphore(max(1, settings.max_concurrency))
        self._active_jobs = 0

    @property
    def active_jobs(self) -> int:
        return self._active_jobs

    async def _publish_progress(self, submission_id: str | None, payload: dict[str, Any]) -> None:
        if not submission_id or self.redis is None:
            return
        try:
            await self.redis.publish(
                f"judge:progress:{submission_id}",
                json.dumps(payload, ensure_ascii=False),
            )
        except Exception as exc:
            logger.debug("Redis progress publish skipped: %s", exc)

    async def run_custom(self, req: RunRequest) -> RunResponse:
        spec = resolve_language(req.language)
        time_ms = min(req.time_limit_ms, self.settings.max_time_limit_ms)
        mem_mb = min(req.memory_limit_mb, self.settings.max_memory_limit_mb)

        async with self._sem:
            self._active_jobs += 1
            binary_id: str | None = None
            try:
                comp = await self.client.compile_source(spec, req.code)
                if not comp.ok:
                    return RunResponse(
                        status="SE" if comp.system_error else "CE",
                        compile_output=comp.compile_output,
                        exit_code=1,
                    )
                binary_id = comp.file_id

                exec_res = await self.client.execute(
                    spec,
                    stdin=req.stdin,
                    time_limit_ms=time_ms,
                    memory_limit_mb=mem_mb,
                    binary_file_id=binary_id,
                    source_code=req.code if not spec.compiled else None,
                )
                return RunResponse(
                    status=exec_res.status,  # type: ignore[arg-type]
                    stdout=exec_res.stdout[:65536],
                    stderr=exec_res.stderr[:32768],
                    compile_output=comp.compile_output,
                    time_ms=exec_res.time_ms,
                    memory_kb=exec_res.memory_kb,
                    exit_code=exec_res.exit_code,
                )
            finally:
                self._active_jobs -= 1
                await self.client.delete_file(binary_id)

    async def evaluate(self, req: JudgeRequest) -> JudgeResponse:
        spec = resolve_language(req.language)
        problem = load_problem_spec(
            testdata_root=self.settings.testdata_root,
            testdata_dir=req.testdata_dir,
            config_yaml_override=req.config_yaml,
            inline_testcases=req.testcases,
            time_limit_override=req.time_limit_ms,
            memory_limit_override=req.memory_limit_mb,
            checker_type_override=req.checker_type,
            checker_code_override=req.checker_code,
            default_time_ms=self.settings.default_time_limit_ms,
            default_memory_mb=self.settings.default_memory_limit_mb,
        )

        if not problem.subtasks:
            return JudgeResponse(
                verdict="SE",
                score=0,
                max_score=100,
                message="No testcases found in testdata_dir or inline testcases.",
            )

        total_max_score = sum(st.score for st in problem.subtasks)

        async with self._sem:
            self._active_jobs += 1
            binary_id: str | None = None
            checker_file_id: str | None = None
            try:
                await self._publish_progress(
                    req.submission_id, {"event": "compiling", "submission_id": req.submission_id}
                )

                comp = await self.client.compile_source(spec, req.code)
                if not comp.ok:
                    verdict: VerdictType = "SE" if comp.system_error else "CE"
                    resp = JudgeResponse(
                        verdict=verdict,
                        score=0,
                        max_score=total_max_score,
                        compile_output=comp.compile_output,
                        message="Compile Error" if verdict == "CE" else "System Error during compilation",
                    )
                    await self._publish_progress(
                        req.submission_id,
                        {"event": "done", "verdict": resp.verdict, "score": 0, "max_score": total_max_score},
                    )
                    return resp
                binary_id = comp.file_id

                if problem.checker_type == "testlib" and problem.checker_code:
                    chk_comp = await self.client.compile_testlib_checker(problem.checker_code)
                    if not chk_comp.ok or not chk_comp.file_id:
                        return JudgeResponse(
                            verdict="SE",
                            score=0,
                            max_score=total_max_score,
                            compile_output=chk_comp.compile_output,
                            message="Failed to compile testlib checker",
                        )
                    checker_file_id = chk_comp.file_id

                all_cases: list[CaseResult] = []
                subtask_results: list[SubtaskResult] = []
                subtask_passed: dict[int, bool] = {}
                max_time_ms = 0
                max_memory_kb = 0

                for st in problem.subtasks:
                    st_res, st_cases, st_time, st_mem = await self._evaluate_subtask(
                        req=req,
                        spec=spec,
                        subtask=st,
                        checker_type=problem.checker_type,
                        binary_id=binary_id,
                        checker_file_id=checker_file_id,
                        subtask_passed=subtask_passed,
                    )
                    subtask_results.append(st_res)
                    all_cases.extend(st_cases)
                    subtask_passed[st.subtask_id] = st_res.verdict == "AC"
                    max_time_ms = max(max_time_ms, st_time)
                    max_memory_kb = max(max_memory_kb, st_mem)

                total_score = sum(st.score for st in subtask_results)
                verdict = _overall_verdict(subtask_results, all_cases)
                msg = "Accepted" if verdict == "AC" else f"{verdict} ({total_score}/{total_max_score})"

                result = JudgeResponse(
                    verdict=verdict,
                    score=total_score,
                    max_score=total_max_score,
                    time_ms=max_time_ms,
                    memory_kb=max_memory_kb,
                    compile_output=comp.compile_output,
                    message=msg,
                    subtasks=subtask_results,
                    cases=all_cases,
                )
                await self._publish_progress(
                    req.submission_id,
                    {
                        "event": "done",
                        "verdict": result.verdict,
                        "score": result.score,
                        "max_score": result.max_score,
                        "time_ms": result.time_ms,
                        "memory_kb": result.memory_kb,
                    },
                )
                return result
            finally:
                self._active_jobs -= 1
                if binary_id:
                    await self.client.delete_file(binary_id)
                if checker_file_id:
                    await self.client.delete_file(checker_file_id)

    async def _evaluate_subtask(
        self,
        *,
        req: JudgeRequest,
        spec: Any,
        subtask: ResolvedSubtask,
        checker_type: str,
        binary_id: str | None,
        checker_file_id: str | None,
        subtask_passed: dict[int, bool],
    ) -> tuple[SubtaskResult, list[CaseResult], int, int]:
        st_cases: list[CaseResult] = []
        st_time = 0
        st_mem = 0

        # Check subtask dependencies (`if: [...]`)
        unmet_deps = [d for d in subtask.dependencies if not subtask_passed.get(d, False)]
        if unmet_deps:
            for c in subtask.cases:
                st_cases.append(
                    CaseResult(
                        id=c.case_id,
                        subtask_id=subtask.subtask_id,
                        verdict="SKIPPED",
                        score=0,
                        max_score=c.score if subtask.scoring_type == "sum" else 0,
                        message=f"Skipped due to failed dependency subtask(s): {unmet_deps}",
                        input_name=c.input_name,
                    )
                )
            return (
                SubtaskResult(
                    id=subtask.subtask_id,
                    type=subtask.scoring_type,
                    verdict="SKIPPED",
                    score=0,
                    max_score=subtask.score,
                    cases=[c.case_id for c in subtask.cases],
                ),
                st_cases,
                0,
                0,
            )

        time_ms = min(subtask.time_limit_ms, self.settings.max_time_limit_ms)
        mem_mb = min(subtask.memory_limit_mb, self.settings.max_memory_limit_mb)
        short_circuit_failed = False

        for c in subtask.cases:
            if short_circuit_failed and subtask.scoring_type == "min":
                st_cases.append(
                    CaseResult(
                        id=c.case_id,
                        subtask_id=subtask.subtask_id,
                        verdict="SKIPPED",
                        score=0,
                        max_score=0,
                        message="Skipped after subtask failure",
                        input_name=c.input_name,
                    )
                )
                continue

            exec_res = await self.client.execute(
                spec,
                stdin=c.input_text,
                time_limit_ms=time_ms,
                memory_limit_mb=mem_mb,
                binary_file_id=binary_id,
                source_code=req.code if not spec.compiled else None,
            )

            case_verdict: VerdictType
            case_message = exec_res.message

            if exec_res.status != "OK":
                case_verdict = exec_res.status  # type: ignore[assignment]
            elif checker_file_id is not None:
                v, m = await self.client.run_testlib_checker(
                    checker_file_id,
                    input_text=c.input_text,
                    actual_output=exec_res.stdout,
                    expected_output=c.expected_output,
                )
                case_verdict = v  # type: ignore[assignment]
                case_message = m
            else:
                chk = run_builtin_checker(checker_type, exec_res.stdout, c.expected_output)
                case_verdict = "AC" if chk.ok else "WA"
                case_message = chk.message

            case_score = c.score if (case_verdict == "AC" and subtask.scoring_type == "sum") else 0
            case_max = c.score if subtask.scoring_type == "sum" else 0

            cr = CaseResult(
                id=c.case_id,
                subtask_id=subtask.subtask_id,
                verdict=case_verdict,
                time_ms=exec_res.time_ms,
                memory_kb=exec_res.memory_kb,
                score=case_score,
                max_score=case_max,
                message=case_message,
                input_name=c.input_name,
                stdout_preview=_preview(exec_res.stdout, self.settings.preview_chars),
                expected_preview=_preview(c.expected_output, self.settings.preview_chars),
            )
            st_cases.append(cr)
            st_time = max(st_time, exec_res.time_ms)
            st_mem = max(st_mem, exec_res.memory_kb)

            await self._publish_progress(
                req.submission_id,
                {
                    "event": "case",
                    "case_id": cr.id,
                    "subtask_id": cr.subtask_id,
                    "verdict": cr.verdict,
                    "time_ms": cr.time_ms,
                    "memory_kb": cr.memory_kb,
                },
            )

            if case_verdict != "AC" and subtask.scoring_type == "min":
                short_circuit_failed = True

        st_verdict = _subtask_verdict(st_cases)
        if subtask.scoring_type == "min":
            st_score = subtask.score if st_verdict == "AC" else 0
        elif subtask.scoring_type == "max":
            st_score = subtask.score if any(c.verdict == "AC" for c in st_cases) else 0
        else:
            st_score = sum(c.score for c in st_cases)

        return (
            SubtaskResult(
                id=subtask.subtask_id,
                type=subtask.scoring_type,
                verdict=st_verdict,
                score=st_score,
                max_score=subtask.score,
                cases=[c.id for c in st_cases],
            ),
            st_cases,
            st_time,
            st_mem,
        )

    @staticmethod
    def supported_languages() -> list[str]:
        return sorted(LANGUAGES.keys())
