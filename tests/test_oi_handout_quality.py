"""Keep the independent practice and feedback visible in each handout."""

import json
import re
from pathlib import Path

SPECS = Path(__file__).resolve().parents[1] / "packages" / "shared-specs"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_handouts_have_three_questions_before_optional_topics():
    master = load(SPECS / "v4" / "courseware_68_human.json")
    source = [
        lesson
        for name in ("p01", "p2", "p3", "p45")
        for lesson in load(SPECS / "v6" / f"handouts_{name}.json")["lessons"]
    ]
    by_code = {lesson["node_code"]: lesson for lesson in source}
    assert len(by_code) == len(source) == len(master["lessons"]) == 68
    assert {lesson["node_code"] for lesson in master["lessons"]} == set(by_code)
    questions = set()
    for lesson in master["lessons"]:
        code = lesson["node_code"]
        prompts = lesson["think_prompts"]
        assert prompts == by_code[code]["think_prompts"], code
        assert len(prompts) == len({item["question"] for item in prompts}) == 3, code
        for item in prompts:
            assert all(item[key].strip() for key in ("question", "hint", "answer")), code
            assert item["hint"] != item["answer"], code
            questions.add(item["question"])
        for version in (lesson, by_code[code]):
            text = version["knowledge_md"]
            cards = re.findall(r"<details>\s*<summary>(.*?)</summary>(.*?)</details>", text, re.S)
            assert len(cards) == text.count("<details>") == text.count("</details>"), code
            assert sum(title.startswith("想一想：") for title, _ in cards) == 3, code
            assert all(title.startswith("想一想：") for title, _ in cards[:3]), code
            # The reader strips HTML tags from summary text. Catch C++ comparisons
            # that would accidentally hide part of the question.
            assert not any(re.search(r"<[^>]+>", title) for title, _ in cards[:3]), code
            title, body = cards[0]
            assert title == "想一想：" + prompts[0]["question"], code
            assert prompts[0]["hint"] in body and prompts[0]["answer"] in body, code
    assert len(questions) == master["think_details_total"] == len(source) * 3
