"""Check the reading questions without a database or a running application."""

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "apps" / "web" / "src" / "lib"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_handouts_have_four_ungraded_warmups_and_specific_hints():
    lessons = load(ROOT / "packages/shared-specs/v4/courseware_68_human.json")["lessons"]
    guides = load(LIB / "studyGoals.json")
    catalogue = {lesson["node_code"]: lesson["phase"] for lesson in lessons}
    assert set(guides) == set(catalogue)
    count = 0
    for phase in sorted(set(catalogue.values())):
        bank = load(LIB / "recall" / f"p{phase}.json")
        assert set(bank) == {k for k, v in catalogue.items() if v == phase}
        positions = Counter()
        for code, questions in bank.items():
            assert len(questions) == 4, code
            assert len({(q["context"], q["ask"]) for q in questions}) == len(questions)
            for q in questions:
                assert all(q[field].strip() for field in ("context", "ask", "why")), code
                choices = q["choices"]
                assert len(choices) == len({c["text"].strip() for c in choices}) == 3
                assert all(c["text"].strip() for c in choices)
                correct = [i for i, c in enumerate(choices) if "hint" not in c]
                assert len(correct) == 1, code
                positions[correct[0]] += 1
                hints = {c["hint"].strip() for c in choices if "hint" in c}
                assert len(hints) == 2 and all(hints) and q["why"].strip() not in hints, code
                count += 1
        assert set(positions) == {0, 1, 2}
        assert max(positions.values()) <= sum(positions.values()) * 0.45
    assert count == 4 * len(catalogue)
