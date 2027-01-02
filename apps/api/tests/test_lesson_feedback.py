import json
from pathlib import Path

from app.services.normalizers import grade_quick_checks, public_quick_checks


def _bank():
    root = Path(__file__).resolve().parents[3] / "packages/shared-specs"
    return json.loads((root / "v5/quick_checks_68_v5.json").read_text(encoding="utf8"))["lessons"]


def test_lesson_fill_blank_recognizes_equivalent_conditions_without_merging_tokens():
    q = _bank()["p0_06_single_loop"][4]
    for answer in ("0 == i % 2", "!(i%2)", "i % 2 == 0", "!(i & 1)"):
        assert grade_quick_checks([q], {q["id"]: answer})["passed"]
    for answer in ("I % 2 == 0", "i % 2 == 0;", "i%2=0", "i%2", "i % 2 = = 0"):
        result = grade_quick_checks([q], {q["id"]: answer})
        assert not result["passed"]
        assert result["items"][0]["feedback"]
        assert not result["needs_review"]
    for answer in ("(i % 2) != 1", "i / 2 * 2 == i"):
        result = grade_quick_checks([q], {q["id"]: answer})
        assert not result["passed"] and result["needs_review"]


def test_all_course_keys_round_trip_and_safe_choices_keep_their_grading_keys():
    bank = _bank()
    assert len(bank) == 68
    assert sum(map(len, bank.values())) == 316
    for checks in bank.values():
        keys = {q["id"]: q["expected"] for q in checks}
        assert grade_quick_checks(checks, keys)["score"] == 100
        for public, private in zip(public_quick_checks(checks), checks):
            assert "expected" not in public and "accepted_answers" not in public
            if public["shuffle_choices"]:
                assert private["type"] == "single_choice"
                assert private["choices"] == public["choices"]
    q = dict(bank["p0_01_computer_env"][0])
    assert public_quick_checks([q])[0]["shuffle_choices"]
    for warning in ("A 有反例", "C 正确", "以上都不正确"):
        assert not public_quick_checks([{**q, "explanation": warning}])[0]["shuffle_choices"]


def test_incomplete_check_never_passes_even_if_threshold_is_met():
    checks = _bank()["p0_06_single_loop"]
    for answers in ({}, {q["id"]: q["expected"] for q in checks[:-1]}):
        result = grade_quick_checks(checks, answers)
        assert not result["passed"]
        assert result["answered_count"] == len(answers)
        assert "expected_answer" not in result["items"][-1]
    assert not grade_quick_checks([], {})["passed"]


def test_compiler_mode_requires_a_string_even_in_legacy_lessons():
    q = _bank()["p2_14_cspj_prelim_exam_craft"][-1]
    assert q["accepted_answers"] == ['"w"']
    legacy = {**q, "accepted_answers": ['"w"', "'w'"]}
    assert grade_quick_checks([legacy], {q["id"]: '"w"'})["passed"]
    feedback = grade_quick_checks([legacy], {q["id"]: "'w'"})
    assert not feedback["passed"] and "字符串" in feedback["items"][0]["feedback"]
