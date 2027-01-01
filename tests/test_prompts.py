import json
from pathlib import Path

import pytest

from slotwarden.ai.prompts import NAMES, load_prompt, parse_prompt

# After a change of the text, raise the version in the file and update the entry here.
RELEASED = {
    "auditor": (2, "2575fbdd6a85f5d5"),
    "task": (1, "d59a41735aa63620"),
    "reminder": (1, "d8417d84d4a3ace1"),
}


@pytest.mark.parametrize("name", NAMES)
def test_text_does_not_change_without_a_new_version(name):
    prompt = load_prompt(name)
    assert (prompt.version, prompt.sha256[:16]) == RELEASED[name]


def test_the_prompt_of_the_published_evaluation_is_kept():
    prompt = load_prompt("auditor", 1)
    assert (prompt.version, prompt.sha256[:16]) == (1, "0bbb9c76f5a5ea28")
    used = set()
    for path in (Path(__file__).parents[1] / "evals/results").glob("2026-12-31-*.json"):
        for review in json.loads(path.read_text())["reviews"]:
            used |= {p["sha256"] for p in review["ai"]["prompts"] if p["name"] == "auditor"}
    assert used == {prompt.sha256}


def test_values_are_inserted_only_once():
    prompt = parse_prompt("x", "+++\nversion = 3\n+++\n{{a}} and {{b}}\n")
    assert prompt.version == 3
    assert prompt.render(a="{{b}}", b=r"\1") == r"{{b}} and \1"
    for values in ({"a": "1"}, {"a": "1", "b": "2", "c": "3"}):
        with pytest.raises(ValueError, match="exactly these values"):
            prompt.render(**values)


@pytest.mark.parametrize(
    "content", ["no header", "+++\nversion = 0\n+++\nx", "+++\nversion = true\n+++\nx"]
)
def test_broken_files_are_refused(content):
    with pytest.raises(ValueError, match="prompt x"):
        parse_prompt("x", content)


def test_unknown_names_are_refused():
    with pytest.raises(ValueError, match="unknown prompt"):
        load_prompt("../auditor")
