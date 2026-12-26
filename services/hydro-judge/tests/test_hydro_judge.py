from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.checkers import run_builtin_checker
from app.config import Settings
from app.go_judge_client import CompileResult, ExecResult, resolve_language
from app.hydro_config import load_problem_spec, parse_memory_mb, parse_time_ms, resolve_writable_testdata_dir
from app.judge_service import HydroJudgeService
from app.models import GenerateTestdataRequest, InlineTestcase, JudgeRequest, SampleCase


def test_parse_hydro_units() -> None:
    assert parse_time_ms("1000ms") == 1000
    assert parse_time_ms("1.5s") == 1500
    assert parse_time_ms(2000) == 2000
    assert parse_memory_mb("256m") == 256
    assert parse_memory_mb("512MB") == 512
    assert parse_memory_mb("262144kb") == 256
    assert parse_memory_mb("1g") == 1024


def test_language_aliases() -> None:
    assert resolve_language("cpp").canonical == "cpp17"
    assert resolve_language("cc.cc17o2").canonical == "cpp17"
    assert resolve_language("cc.cc20o2").canonical == "cpp20"
    assert resolve_language("py.py3").canonical == "python3"
    with pytest.raises(ValueError):
        resolve_language("brainfuck")


def test_builtin_checkers() -> None:
    assert run_builtin_checker("default", "1 2  \r\n3\n\n", "1 2\n3").ok
    assert not run_builtin_checker("strict", "1 2  \n", "1 2\n").ok
    assert run_builtin_checker("wcmp", "1   2\n3", "1 2 3").ok
    assert run_builtin_checker("rcmp4", "3.14159", "3.14155").ok
    assert not run_builtin_checker("rcmp6", "3.14159", "3.14155").ok
    assert run_builtin_checker("yesno", "yes\n", "YES").ok


def test_load_hydro_testdata_subtasks_and_autodiscover(tmp_path: Path) -> None:
    p1 = tmp_path / "p1001"
    p1.mkdir()
    (p1 / "1.in").write_text("1 2\n", encoding="utf-8")
    (p1 / "1.out").write_text("3\n", encoding="utf-8")
    (p1 / "2.in").write_text("10 20\n", encoding="utf-8")
    (p1 / "2.out").write_text("30\n", encoding="utf-8")
    (p1 / "config.yaml").write_text(
        "type: default\ntime: 1.5s\nmemory: 128m\nsubtasks:\n"
        "  - score: 40\n    type: min\n    cases:\n      - input: 1.in\n        output: 1.out\n"
        "  - score: 60\n    type: min\n    if: [1]\n    cases:\n      - input: 2.in\n        output: 2.out\n",
        encoding="utf-8",
    )
    spec = load_problem_spec(
        testdata_root=str(tmp_path),
        testdata_dir="p1001",
        config_yaml_override=None,
        inline_testcases=None,
        time_limit_override=None,
        memory_limit_override=None,
        checker_type_override=None,
        checker_code_override=None,
    )
    assert spec.time_limit_ms == 1500
    assert spec.memory_limit_mb == 128
    assert len(spec.subtasks) == 2
    assert spec.subtasks[1].dependencies == [1]

    # Path traversal must be rejected
    with pytest.raises(ValueError):
        load_problem_spec(
            testdata_root=str(tmp_path),
            testdata_dir="../outside",
            config_yaml_override=None,
            inline_testcases=None,
            time_limit_override=None,
            memory_limit_override=None,
            checker_type_override=None,
            checker_code_override=None,
        )


@pytest.mark.asyncio
async def test_evaluate_subtask_dependency_and_verdicts(tmp_path: Path) -> None:
    p1 = tmp_path / "p_sub"
    p1.mkdir()
    (p1 / "1.in").write_text("1\n", encoding="utf-8")
    (p1 / "1.out").write_text("1\n", encoding="utf-8")
    (p1 / "2.in").write_text("2\n", encoding="utf-8")
    (p1 / "2.out").write_text("2\n", encoding="utf-8")
    (p1 / "config.yaml").write_text(
        "subtasks:\n"
        "  - score: 40\n    type: min\n    cases:\n      - input: 1.in\n        output: 1.out\n"
        "  - score: 60\n    type: min\n    if: [1]\n    cases:\n      - input: 2.in\n        output: 2.out\n",
        encoding="utf-8",
    )

    mock_client = AsyncMock()
    mock_client.compile_source.return_value = CompileResult(ok=True, file_id="bin1")
    mock_client.execute.return_value = ExecResult(status="OK", stdout="999\n", time_ms=5, memory_kb=1024)

    svc = HydroJudgeService(Settings(testdata_root=str(tmp_path)), mock_client)
    res = await svc.evaluate(
        JudgeRequest(language="cpp17", code="int main(){}", testdata_dir="p_sub")
    )
    assert res.verdict == "WA"
    assert res.score == 0
    assert res.subtasks[0].verdict == "WA"
    assert res.subtasks[1].verdict == "SKIPPED"
    mock_client.delete_file.assert_called_with("bin1")


@pytest.mark.asyncio
async def test_evaluate_inline_ac_and_tle(tmp_path: Path) -> None:
    mock_client = AsyncMock()
    mock_client.compile_source.return_value = CompileResult(ok=True, file_id="bin2")
    mock_client.execute.side_effect = [
        ExecResult(status="OK", stdout="3\n", time_ms=4, memory_kb=2048),
        ExecResult(status="TLE", stdout="", time_ms=1000, memory_kb=2048, message="Time Limit Exceeded"),
    ]
    svc = HydroJudgeService(Settings(testdata_root=str(tmp_path)), mock_client)
    res = await svc.evaluate(
        JudgeRequest(
            language="cpp17",
            code="int main(){}",
            testcases=[
                InlineTestcase(id="1", subtask_id=1, input="1 2\n", expected_output="3\n", score=50),
                InlineTestcase(id="2", subtask_id=1, input="3 4\n", expected_output="7\n", score=50),
            ],
        )
    )
    assert res.verdict == "TLE"
    assert res.score == 50
    assert res.max_score == 100
    assert len(res.cases) == 2


def test_writable_target_dir_guards(tmp_path: Path) -> None:
    resolved = resolve_writable_testdata_dir(str(tmp_path), "authoring/cf-1920a")
    assert resolved == (tmp_path / "authoring" / "cf-1920a").resolve()

    with pytest.raises(ValueError):
        resolve_writable_testdata_dir(str(tmp_path), "../escape")
    with pytest.raises(ValueError):
        resolve_writable_testdata_dir(str(tmp_path), ".")
    with pytest.raises(ValueError):
        resolve_writable_testdata_dir(str(tmp_path), str(tmp_path))


@pytest.mark.asyncio
async def test_generate_testdata_aborts_on_sample_mismatch(tmp_path: Path) -> None:
    mock_client = AsyncMock()
    mock_client.compile_source.return_value = CompileResult(ok=True, file_id="std1")
    mock_client.execute.return_value = ExecResult(status="OK", stdout="999\n", time_ms=2, memory_kb=2048)

    svc = HydroJudgeService(Settings(testdata_root=str(tmp_path)), mock_client)
    res = await svc.generate_testdata(
        GenerateTestdataRequest(
            std_code="int main(){}",
            language="cpp17",
            samples=[SampleCase(input="1 2\n", output="3\n")],
            gen_code="print('1 2')",
            case_count=3,
            target_dir="authoring/broken-std",
        )
    )
    assert not res.ok
    assert res.status == "SAMPLE_FAILED"
    assert len(res.sample_results) == 1
    assert res.sample_results[0].verdict == "WA"
    assert not (tmp_path / "authoring" / "broken-std").exists()
    mock_client.run_python_script.assert_not_called()
    mock_client.delete_file.assert_called_with("std1")


@pytest.mark.asyncio
async def test_generate_testdata_aborts_on_validator_failure(tmp_path: Path) -> None:
    mock_client = AsyncMock()
    mock_client.compile_source.return_value = CompileResult(ok=True, file_id="std2")
    mock_client.execute.return_value = ExecResult(status="OK", stdout="3\n", time_ms=2, memory_kb=2048)
    mock_client.run_python_script.side_effect = [
        ExecResult(status="OK", stdout="-5 10\n", time_ms=10, memory_kb=4096),
        ExecResult(status="RE", stderr="AssertionError: a must be >= 0", exit_code=1, message="AssertionError: a must be >= 0"),
    ]

    svc = HydroJudgeService(Settings(testdata_root=str(tmp_path)), mock_client)
    res = await svc.generate_testdata(
        GenerateTestdataRequest(
            std_code="int main(){}",
            language="cpp17",
            samples=[SampleCase(input="1 2\n", output="3\n")],
            gen_code="print('-5 10')",
            validator_code="assert int(input().split()[0]) >= 0",
            case_count=2,
            target_dir="authoring/bad-val",
        )
    )
    assert not res.ok
    assert res.status == "VALIDATOR_FAILED"
    assert "case #1" in res.error
    assert not (tmp_path / "authoring" / "bad-val").exists()


@pytest.mark.asyncio
async def test_generate_testdata_success_writes_hydro_bundle(tmp_path: Path) -> None:
    # Seed a stale file to verify cleanup
    target = tmp_path / "authoring" / "ok-prob"
    target.mkdir(parents=True)
    (target / "99.in").write_text("stale", encoding="utf-8")

    mock_client = AsyncMock()
    mock_client.compile_source.return_value = CompileResult(ok=True, file_id="std3")
    mock_client.execute.side_effect = [
        ExecResult(status="OK", stdout="3\n", time_ms=2, memory_kb=3000),   # sample 1
        ExecResult(status="OK", stdout="11\n", time_ms=3, memory_kb=3100),  # case 1
        ExecResult(status="OK", stdout="22\n", time_ms=4, memory_kb=3200),  # case 2
    ]
    mock_client.run_python_script.side_effect = [
        ExecResult(status="OK", stdout="5 6\n", time_ms=8, memory_kb=4000),   # gen 1
        ExecResult(status="OK", stdout="", time_ms=5, memory_kb=4000),        # val 1
        ExecResult(status="OK", stdout="10 12\n", time_ms=8, memory_kb=4000), # gen 2
        ExecResult(status="OK", stdout="", time_ms=5, memory_kb=4000),        # val 2
    ]

    svc = HydroJudgeService(Settings(testdata_root=str(tmp_path)), mock_client)
    res = await svc.generate_testdata(
        GenerateTestdataRequest(
            std_code="int main(){}",
            language="cpp17",
            samples=[SampleCase(input="1 2\n", output="3\n")],
            gen_code="print('5 6')",
            validator_code="assert True",
            case_count=2,
            time_limit_ms=1500,
            memory_limit_mb=128,
            target_dir="authoring/ok-prob",
        )
    )
    assert res.ok
    assert res.status == "OK"
    assert len(res.cases) == 2
    assert (target / "1.in").read_text(encoding="utf-8") == "5 6\n"
    assert (target / "1.out").read_text(encoding="utf-8") == "11\n"
    assert (target / "2.in").read_text(encoding="utf-8") == "10 12\n"
    assert (target / "2.out").read_text(encoding="utf-8") == "22\n"
    assert not (target / "99.in").exists()

    # Verify generated config.yaml parses cleanly via load_problem_spec
    loaded = load_problem_spec(
        testdata_root=str(tmp_path),
        testdata_dir="authoring/ok-prob",
        config_yaml_override=None,
        inline_testcases=None,
        time_limit_override=None,
        memory_limit_override=None,
        checker_type_override=None,
        checker_code_override=None,
    )
    assert loaded.time_limit_ms == 1500
    assert loaded.memory_limit_mb == 128
    assert len(loaded.subtasks) == 1
    assert len(loaded.subtasks[0].cases) == 2

