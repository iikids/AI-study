from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Any

import yaml
from redis.asyncio import Redis

from .checkers import run_builtin_checker
from .config import Settings
from .go_judge_client import GoJudgeClient, LANGUAGES, build_asan_compile_args, resolve_language
from .hydro_config import ResolvedSubtask, load_problem_spec, resolve_writable_testdata_dir
from .models import (
    CaseResult,
    GenerateTestdataRequest,
    GenerateTestdataResponse,
    GeneratedCaseMetric,
    JudgeRequest,
    JudgeResponse,
    RunRequest,
    RunResponse,
    SampleCheckResult,
    StressTestRequest,
    StressTestResponse,
    SubtaskResult,
    VerdictType,
)

MAX_GENERATED_CASE_BYTES = 2 * 1024 * 1024  # 2 MiB hard cap per generated .in/.out file
MAX_STRESS_IO_BYTES = 256 * 1024  # 256 KiB cap per stress test round input/output
_ASAN_RUN_ENV = [
    "ASAN_OPTIONS=detect_leaks=0:halt_on_error=1:color=never:allocator_may_return_null=1",
    "UBSAN_OPTIONS=print_stacktrace=1:halt_on_error=1:color=never",
]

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
        use_asan = bool(req.debug_asan and spec.compiled and spec.canonical in ("cpp14", "cpp17", "cpp20", "c"))
        if use_asan:
            time_ms = min(max(req.time_limit_ms * 2, 2000), min(5000, self.settings.max_time_limit_ms))
            mem_mb = max(min(req.memory_limit_mb, self.settings.max_memory_limit_mb), 512)
        else:
            time_ms = min(req.time_limit_ms, self.settings.max_time_limit_ms)
            mem_mb = min(req.memory_limit_mb, self.settings.max_memory_limit_mb)

        async with self._sem:
            self._active_jobs += 1
            binary_id: str | None = None
            try:
                if use_asan:
                    comp = await self.client.compile_source(
                        spec,
                        req.code,
                        compile_args_override=build_asan_compile_args(spec, mode="asan_ubsan"),
                    )
                    # Defensive fallback if minimal container image lacks libasan/libubsan
                    if not comp.ok and any(
                        tok in (comp.compile_output or "").lower()
                        for tok in ("cannot find -lasan", "libasan", "unrecognized command-line option '-fsanitize=address")
                    ):
                        comp = await self.client.compile_source(
                            spec,
                            req.code,
                            compile_args_override=build_asan_compile_args(spec, mode="ubsan_glibcxx"),
                        )
                        if not comp.ok and any(
                            tok in (comp.compile_output or "").lower()
                            for tok in ("cannot find -lubsan", "libubsan")
                        ):
                            comp = await self.client.compile_source(
                                spec,
                                req.code,
                                compile_args_override=build_asan_compile_args(spec, mode="glibcxx"),
                            )
                else:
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
                    extra_env=_ASAN_RUN_ENV if use_asan else None,
                    proc_limit=64 if use_asan else 32,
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

    async def stress_test(self, req: StressTestRequest) -> StressTestResponse:
        """V7 Online OI Stress Tester (对拍器): compile once, run up to 30 rounds within 12s wall cap."""
        t0 = time.monotonic()
        wall_cap_s = min(float(req.max_wall_seconds or 12.0), 12.0)
        total_rounds = max(1, min(int(req.rounds), 30))
        sol_spec = resolve_language(req.language)
        gen_spec = resolve_language(req.gen_lang)
        case_time_ms = min(req.time_limit_ms, 1500, self.settings.max_time_limit_ms)
        case_mem_mb = min(req.memory_limit_mb, self.settings.max_memory_limit_mb)

        def _elapsed_ms() -> int:
            return int(round((time.monotonic() - t0) * 1000))

        async with self._sem:
            self._active_jobs += 1
            brute_bin: str | None = None
            sol_bin: str | None = None
            gen_bin: str | None = None
            try:
                # 1. Compile brute-force reference once
                c_brute = await self.client.compile_source(sol_spec, req.brute_code)
                if not c_brute.ok:
                    return StressTestResponse(
                        status="CE_BRUTE",
                        total_rounds=total_rounds,
                        elapsed_ms=_elapsed_ms(),
                        compile_output=c_brute.compile_output,
                        message="暴力标程（brute_code）编译失败",
                    )
                brute_bin = c_brute.file_id

                # 2. Compile candidate solution once
                c_sol = await self.client.compile_source(sol_spec, req.sol_code)
                if not c_sol.ok:
                    return StressTestResponse(
                        status="CE_SOL",
                        total_rounds=total_rounds,
                        elapsed_ms=_elapsed_ms(),
                        compile_output=c_sol.compile_output,
                        message="待测优化解（sol_code）编译失败",
                    )
                sol_bin = c_sol.file_id

                # 3. Compile / syntax-check generator once
                c_gen = await self.client.compile_source(gen_spec, req.gen_code)
                if not c_gen.ok:
                    return StressTestResponse(
                        status="CE_GEN",
                        total_rounds=total_rounds,
                        elapsed_ms=_elapsed_ms(),
                        compile_output=c_gen.compile_output,
                        message="数据生成器（gen_code）编译/语法检查失败",
                    )
                gen_bin = c_gen.file_id

                rounds_run = 0
                for r in range(1, total_rounds + 1):
                    remaining_s = wall_cap_s - (time.monotonic() - t0)
                    if remaining_s <= 0.15:
                        return StressTestResponse(
                            status="TIMEOUT",
                            rounds_run=rounds_run,
                            total_rounds=total_rounds,
                            elapsed_ms=_elapsed_ms(),
                            message=f"已完成 {rounds_run}/{total_rounds} 组对拍，达到 12 秒总时长保护上限（前 {rounds_run} 组全部一致）",
                        )

                    step_tl = max(200, min(case_time_ms, int(remaining_s * 1000)))
                    seed_str = str(r)

                    if gen_spec.compiled:
                        gen_res = await self.client.execute(
                            gen_spec,
                            stdin=f"{seed_str}\n",
                            time_limit_ms=step_tl,
                            memory_limit_mb=case_mem_mb,
                            binary_file_id=gen_bin,
                            max_output_bytes=MAX_STRESS_IO_BYTES,
                            cli_args=[seed_str],
                            extra_env=[f"STRESS_SEED={seed_str}"],
                        )
                    else:
                        gen_res = await self.client.run_python_script(
                            req.gen_code,
                            filename="gen.py",
                            cli_args=[seed_str],
                            extra_env=[f"STRESS_SEED={seed_str}"],
                            stdin=f"{seed_str}\n",
                            time_limit_ms=step_tl,
                            memory_limit_mb=case_mem_mb,
                            max_output_bytes=MAX_STRESS_IO_BYTES,
                        )

                    if gen_res.status != "OK":
                        return StressTestResponse(
                            status="GEN_ERROR",
                            rounds_run=rounds_run,
                            total_rounds=total_rounds,
                            elapsed_ms=_elapsed_ms(),
                            failed_round=r,
                            message=f"第 {r} 组数据生成器运行失败（{gen_res.status}）: {(gen_res.stderr or gen_res.message)[:300]}",
                        )

                    in_text = gen_res.stdout
                    if not in_text.strip():
                        return StressTestResponse(
                            status="GEN_ERROR",
                            rounds_run=rounds_run,
                            total_rounds=total_rounds,
                            elapsed_ms=_elapsed_ms(),
                            failed_round=r,
                            message=f"第 {r} 组数据生成器输出为空，请确保生成器向 stdout 打印合法输入数据",
                        )

                    # Run brute-force solution
                    rem_after_gen = wall_cap_s - (time.monotonic() - t0)
                    if rem_after_gen <= 0.1:
                        return StressTestResponse(
                            status="TIMEOUT",
                            rounds_run=rounds_run,
                            total_rounds=total_rounds,
                            elapsed_ms=_elapsed_ms(),
                            message=f"已完成 {rounds_run}/{total_rounds} 组对拍，达到 12 秒总时长保护上限",
                        )
                    brute_res = await self.client.execute(
                        sol_spec,
                        stdin=in_text,
                        time_limit_ms=max(200, min(case_time_ms, int(rem_after_gen * 1000))),
                        memory_limit_mb=case_mem_mb,
                        binary_file_id=brute_bin,
                        source_code=req.brute_code if not sol_spec.compiled else None,
                        max_output_bytes=MAX_STRESS_IO_BYTES,
                    )
                    if brute_res.status != "OK":
                        return StressTestResponse(
                            status="BRUTE_ERROR",
                            rounds_run=rounds_run,
                            total_rounds=total_rounds,
                            elapsed_ms=_elapsed_ms(),
                            failed_round=r,
                            failing_input=in_text[:8192],
                            brute_output=(brute_res.stderr or brute_res.stdout)[:4096],
                            message=f"暴力标程在第 {r} 组运行异常（{brute_res.status}）: {(brute_res.stderr or brute_res.message)[:250]}",
                        )

                    # Run candidate optimized solution
                    rem_after_brute = wall_cap_s - (time.monotonic() - t0)
                    if rem_after_brute <= 0.1:
                        return StressTestResponse(
                            status="TIMEOUT",
                            rounds_run=rounds_run,
                            total_rounds=total_rounds,
                            elapsed_ms=_elapsed_ms(),
                            message=f"已完成 {rounds_run}/{total_rounds} 组对拍，达到 12 秒总时长保护上限",
                        )
                    sol_res = await self.client.execute(
                        sol_spec,
                        stdin=in_text,
                        time_limit_ms=max(200, min(case_time_ms, int(rem_after_brute * 1000))),
                        memory_limit_mb=case_mem_mb,
                        binary_file_id=sol_bin,
                        source_code=req.sol_code if not sol_spec.compiled else None,
                        max_output_bytes=MAX_STRESS_IO_BYTES,
                    )
                    rounds_run = r
                    if sol_res.status != "OK":
                        return StressTestResponse(
                            status="SOL_ERROR",
                            rounds_run=rounds_run,
                            total_rounds=total_rounds,
                            elapsed_ms=_elapsed_ms(),
                            failed_round=r,
                            failing_input=in_text[:8192],
                            brute_output=brute_res.stdout[:8192],
                            sol_output=(sol_res.stderr or sol_res.stdout)[:4096],
                            message=f"待测解在第 {r} 组触发 {sol_res.status}: {(sol_res.stderr or sol_res.message)[:250]}",
                        )

                    chk = run_builtin_checker("default", sol_res.stdout, brute_res.stdout)
                    if not chk.ok:
                        return StressTestResponse(
                            status="MISMATCH",
                            rounds_run=rounds_run,
                            total_rounds=total_rounds,
                            elapsed_ms=_elapsed_ms(),
                            failed_round=r,
                            failing_input=in_text[:8192],
                            brute_output=brute_res.stdout[:8192],
                            sol_output=sol_res.stdout[:8192],
                            message=f"第 {r} 组随机数据抓到反例（输出不一致）：{chk.message}",
                        )

                return StressTestResponse(
                    status="MATCHED",
                    rounds_run=rounds_run,
                    total_rounds=total_rounds,
                    elapsed_ms=_elapsed_ms(),
                    message=f"全部 {rounds_run} 组随机对拍通过，暂未发现反例！",
                )
            finally:
                self._active_jobs -= 1
                if brute_bin:
                    await self.client.delete_file(brute_bin)
                if sol_bin:
                    await self.client.delete_file(sol_bin)
                if gen_bin:
                    await self.client.delete_file(gen_bin)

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

    async def generate_testdata(self, req: GenerateTestdataRequest) -> GenerateTestdataResponse:
        """
        Authoring Studio sandbox pipeline:
        1. Validate target_dir inside TESTDATA_ROOT
        2. Compile std_code inside go-judge
        3. Verify std_code passes 100% of official samples (abort cleanly on mismatch)
        4. Run gen_code (Python3) -> optional validator_code -> std_code for 1..case_count
        5. Write clean Hydro config.yaml + 1.in..N.in + 1.out..N.out atomically
        """
        spec = resolve_language(req.language)
        resolved_dir = resolve_writable_testdata_dir(self.settings.testdata_root, req.target_dir)
        time_ms = min(req.time_limit_ms, self.settings.max_time_limit_ms)
        mem_mb = min(req.memory_limit_mb, self.settings.max_memory_limit_mb)
        case_count = max(1, min(req.case_count, 20))
        validator_code = (req.validator_code or "").strip()

        async with self._sem:
            self._active_jobs += 1
            binary_id: str | None = None
            try:
                # Step 1: Compile std_code
                comp = await self.client.compile_source(spec, req.std_code)
                if not comp.ok:
                    return GenerateTestdataResponse(
                        ok=False,
                        status="SE" if comp.system_error else "CE",
                        error="Reference solution failed to compile" if not comp.system_error else comp.compile_output,
                        compile_output=comp.compile_output,
                        target_dir=str(resolved_dir),
                    )
                binary_id = comp.file_id

                # Step 2: Verify ALL official samples before running generator
                sample_results: list[SampleCheckResult] = []
                first_sample_err = ""
                for idx, sample in enumerate(req.samples, start=1):
                    exec_res = await self.client.execute(
                        spec,
                        stdin=sample.input,
                        time_limit_ms=time_ms,
                        memory_limit_mb=mem_mb,
                        binary_file_id=binary_id,
                        source_code=req.std_code if not spec.compiled else None,
                        max_output_bytes=MAX_GENERATED_CASE_BYTES,
                    )
                    if exec_res.status != "OK":
                        s_verdict: VerdictType = exec_res.status  # type: ignore[assignment]
                        s_msg = exec_res.message
                    else:
                        chk = run_builtin_checker(req.checker_type, exec_res.stdout, sample.output)
                        s_verdict = "AC" if chk.ok else "WA"
                        s_msg = chk.message

                    sample_results.append(
                        SampleCheckResult(
                            sample_id=idx,
                            verdict=s_verdict,
                            time_ms=exec_res.time_ms,
                            memory_kb=exec_res.memory_kb,
                            actual_preview=_preview(exec_res.stdout, self.settings.preview_chars),
                            expected_preview=_preview(sample.output, self.settings.preview_chars),
                            message=s_msg,
                        )
                    )
                    if s_verdict != "AC" and not first_sample_err:
                        first_sample_err = f"Official sample #{idx} failed ({s_verdict}): {s_msg}"

                if first_sample_err:
                    return GenerateTestdataResponse(
                        ok=False,
                        status="SAMPLE_FAILED",
                        error=first_sample_err,
                        compile_output=comp.compile_output,
                        target_dir=str(resolved_dir),
                        sample_results=sample_results,
                    )

                # Step 3: Generate 1..case_count inputs, validate, and produce outputs
                generated_pairs: list[tuple[int, str, str]] = []
                case_metrics: list[GeneratedCaseMetric] = []
                total_bytes = 0

                for cid in range(1, case_count + 1):
                    seed_val = cid * 10007 + 42
                    gen_res = await self.client.run_python_script(
                        req.gen_code,
                        filename="gen.py",
                        cli_args=[str(cid), str(case_count)],
                        extra_env=[
                            f"CASE_INDEX={cid}",
                            f"CASE_COUNT={case_count}",
                            f"SEED={seed_val}",
                        ],
                        stdin=f"{cid} {case_count}\n",
                        time_limit_ms=5000,
                        memory_limit_mb=256,
                        max_output_bytes=MAX_GENERATED_CASE_BYTES,
                    )
                    if gen_res.status != "OK":
                        return GenerateTestdataResponse(
                            ok=False,
                            status="GEN_FAILED",
                            error=f"Generator failed on case #{cid} ({gen_res.status}): {gen_res.message}",
                            compile_output=comp.compile_output,
                            target_dir=str(resolved_dir),
                            sample_results=sample_results,
                            cases=case_metrics,
                        )

                    in_text = gen_res.stdout
                    in_bytes = len(in_text.encode("utf-8"))
                    if in_bytes == 0:
                        return GenerateTestdataResponse(
                            ok=False,
                            status="GEN_FAILED",
                            error=f"Generator produced empty input on case #{cid}",
                            compile_output=comp.compile_output,
                            target_dir=str(resolved_dir),
                            sample_results=sample_results,
                            cases=case_metrics,
                        )
                    if in_bytes > MAX_GENERATED_CASE_BYTES:
                        return GenerateTestdataResponse(
                            ok=False,
                            status="GEN_FAILED",
                            error=f"Generator input on case #{cid} exceeded 2 MiB cap ({in_bytes} bytes)",
                            compile_output=comp.compile_output,
                            target_dir=str(resolved_dir),
                            sample_results=sample_results,
                            cases=case_metrics,
                        )

                    if validator_code:
                        val_res = await self.client.run_python_script(
                            validator_code,
                            filename="validator.py",
                            cli_args=[str(cid)],
                            extra_env=[f"CASE_INDEX={cid}", f"CASE_COUNT={case_count}"],
                            stdin=in_text,
                            time_limit_ms=5000,
                            memory_limit_mb=256,
                            max_output_bytes=65536,
                        )
                        if val_res.status != "OK":
                            return GenerateTestdataResponse(
                                ok=False,
                                status="VALIDATOR_FAILED",
                                error=f"Validator rejected case #{cid} ({val_res.status}): {val_res.message}",
                                compile_output=comp.compile_output,
                                target_dir=str(resolved_dir),
                                sample_results=sample_results,
                                cases=case_metrics,
                            )

                    std_res = await self.client.execute(
                        spec,
                        stdin=in_text,
                        time_limit_ms=time_ms,
                        memory_limit_mb=mem_mb,
                        binary_file_id=binary_id,
                        source_code=req.std_code if not spec.compiled else None,
                        max_output_bytes=MAX_GENERATED_CASE_BYTES,
                    )
                    if std_res.status != "OK":
                        case_metrics.append(
                            GeneratedCaseMetric(
                                case_id=cid,
                                in_bytes=in_bytes,
                                out_bytes=0,
                                time_ms=std_res.time_ms,
                                memory_kb=std_res.memory_kb,
                                in_preview=_preview(in_text, self.settings.preview_chars),
                                out_preview="",
                                status=std_res.status,
                                message=std_res.message,
                            )
                        )
                        return GenerateTestdataResponse(
                            ok=False,
                            status="STD_FAILED",
                            error=f"Reference solution failed on generated case #{cid} ({std_res.status}): {std_res.message}",
                            compile_output=comp.compile_output,
                            target_dir=str(resolved_dir),
                            sample_results=sample_results,
                            cases=case_metrics,
                        )

                    out_text = std_res.stdout
                    out_bytes = len(out_text.encode("utf-8"))
                    if out_bytes > MAX_GENERATED_CASE_BYTES:
                        return GenerateTestdataResponse(
                            ok=False,
                            status="STD_FAILED",
                            error=f"Reference output on case #{cid} exceeded 2 MiB cap ({out_bytes} bytes)",
                            compile_output=comp.compile_output,
                            target_dir=str(resolved_dir),
                            sample_results=sample_results,
                            cases=case_metrics,
                        )

                    generated_pairs.append((cid, in_text, out_text))
                    total_bytes += in_bytes + out_bytes
                    case_metrics.append(
                        GeneratedCaseMetric(
                            case_id=cid,
                            in_bytes=in_bytes,
                            out_bytes=out_bytes,
                            time_ms=std_res.time_ms,
                            memory_kb=std_res.memory_kb,
                            in_preview=_preview(in_text, self.settings.preview_chars),
                            out_preview=_preview(out_text, self.settings.preview_chars),
                            status="OK",
                            message="ok",
                        )
                    )

                # Step 4: Write clean Hydro config.yaml + .in/.out atomically into target_dir
                cfg_obj: dict[str, Any] = {
                    "type": "default",
                    "time": f"{time_ms}ms",
                    "memory": f"{mem_mb}m",
                    "subtasks": [
                        {
                            "id": 1,
                            "type": "sum",
                            "score": 100,
                            "cases": [
                                {"input": f"{cid}.in", "output": f"{cid}.out"}
                                for cid, _, _ in generated_pairs
                            ],
                        }
                    ],
                }
                if req.checker_type and req.checker_type.strip().lower() != "default":
                    cfg_obj["checker_type"] = req.checker_type.strip().lower()

                config_yaml = yaml.safe_dump(cfg_obj, sort_keys=False, allow_unicode=True)
                await asyncio.to_thread(
                    self._write_testdata_bundle, resolved_dir, generated_pairs, config_yaml
                )

                return GenerateTestdataResponse(
                    ok=True,
                    status="OK",
                    compile_output=comp.compile_output,
                    target_dir=str(resolved_dir),
                    config_yaml=config_yaml,
                    total_bytes=total_bytes + len(config_yaml.encode("utf-8")),
                    sample_results=sample_results,
                    cases=case_metrics,
                )
            finally:
                self._active_jobs -= 1
                if binary_id:
                    await self.client.delete_file(binary_id)

    @staticmethod
    def _write_testdata_bundle(
        resolved_dir: Path,
        generated_pairs: list[tuple[int, str, str]],
        config_yaml: str,
    ) -> None:
        resolved_dir.mkdir(parents=True, exist_ok=True)
        # Clean stale testcase files in this target_dir before writing the fresh bundle
        for existing in resolved_dir.iterdir():
            if existing.is_file() and (
                existing.suffix.lower() in (".in", ".out", ".ans")
                or existing.name == "config.yaml"
            ):
                existing.unlink()
        for cid, in_text, out_text in generated_pairs:
            (resolved_dir / f"{cid}.in").write_text(in_text, encoding="utf-8", newline="\n")
            (resolved_dir / f"{cid}.out").write_text(out_text, encoding="utf-8", newline="\n")
        (resolved_dir / "config.yaml").write_text(config_yaml, encoding="utf-8", newline="\n")
