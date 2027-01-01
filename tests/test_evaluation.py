import json

import pytest
import run as evaluation
from conftest import ScriptedModel, answer, guide, needs_docker

from slotwarden.ai.agent import SUBMIT
from slotwarden.ai.model import Usage
from slotwarden.ai.pricing import Budget
from slotwarden.ai.run import Reviewer
from slotwarden.audit import runner_factory
from slotwarden.config import Ai, Limits, Prices
from slotwarden.errors import ModelError, SlotWardenError
from slotwarden.models import AI_SOURCE, Evidence, Finding, Location, Severity

SOURCE = """contract C {
    uint256 public constant LIMIT = 5;
    modifier check() {
        _;
    }
    function f(uint256 a) external check {
        if (a > LIMIT) {
            revert();
        }
    }
    function fg() external;
    struct Entry {
        uint256 LIMITS;
    }
    mapping(address => mapping(uint256 => bool)) public seen;
}
"""
GOOD = {
    "rule": "permission-check-missing",
    "title": "Anyone can change the recipient of the fees",
    "severity": "high",
    "version": "new",
    "path": "src/Vault.sol",
    "line": 60,
    "quote": "function setFeeRecipient(address recipient) external {",
    "impact": "Any account calls setFeeRecipient and receives all later fees.",
    "recommendation": "Put onlyOwner back.",
    "guide": guide("src/Vault.sol", 60, "setFeeRecipient"),
}


def test_definition_lines():
    assert evaluation.definition_lines(SOURCE, "f") == set(range(6, 11))
    assert evaluation.definition_lines(SOURCE, "check") == {3, 4, 5}
    assert evaluation.definition_lines(SOURCE, "LIMIT") == {2}
    assert evaluation.definition_lines(SOURCE, "fg") == {11}
    assert evaluation.definition_lines(SOURCE, "Entry") == {12, 13, 14}
    assert evaluation.definition_lines(SOURCE, "seen") == {15}
    assert evaluation.definition_lines(SOURCE, "missing") == set()


def test_the_cases_cover_both_kinds_and_clean_upgrades():
    cases = evaluation.load_cases()
    kinds = [kind for case in cases for e in case.expected for kind in e.kinds]
    assert kinds.count("permission") >= 6
    assert kinds.count("business") >= 6
    assert sum(not case.expected for case in cases) >= 6
    for case in cases:
        # A name must not tell a person or a model what to look for.
        assert case.name.rpartition("-")[0] in ("vault", "token", "staking")
    with pytest.raises(SlotWardenError, match="unknown case"):
        evaluation.load_cases(["nope"])


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({}, True),
        ({"severity": Severity.LOW}, False),
        ({"rule": "business-other"}, False),
        ({"location": Location(path="src/Vault.sol", line=1)}, False),
        ({"location": None}, False),
    ],
)
def test_matching(change, expected):
    (case,) = evaluation.load_cases(["vault-01"])
    source = (case.folder / "new/src/Vault.sol").read_text()
    line = min(evaluation.definition_lines(source, "setFeeRecipient"))
    values = {
        "rule": "permission-check-missing",
        "title": "t",
        "severity": Severity.HIGH,
        "evidence": Evidence.NEEDS_CONFIRMATION,
        "impact": "i",
        "recommendation": "r",
        "source": AI_SOURCE,
        "location": Location(path="src/Vault.sol", line=line),
    }
    finding = Finding(**{**values, **change})
    assert evaluation.matches(case, case.expected[0], finding) is expected


def test_summary():
    result = evaluation.Result
    summary = evaluation.summarize(
        [
            result("a", 1, 1, cost_usd=0.1),
            result("a", 1, 0, ["high x: y"], cost_usd=0.1),
            result("b", 1, 1),
            result("b", 1, 1),
            result("c", 0),
            result("c", 0, 0, ["medium x: y", "medium x: z"]),
            result("c", 0, 0, problem="incomplete: limit"),
        ]
    )
    assert summary["detection_rate"] == 0.75
    assert summary["cases_found_in_every_run"] == "1 of 2"
    # An incomplete review says nothing about false alarms.
    assert summary["false_positive_rate"] == 0.5
    assert summary["wrong_findings"] == 3
    assert summary["precision"] == 0.5
    assert summary["incomplete_reviews"] == 1
    assert summary["cost_usd"] == 0.2
    assert evaluation.summarize([])["detection_rate"] is None


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["--max-usd", "0"],
        ["--max-usd", "nan"],
        ["--max-usd", "5", "--runs", "2"],
        ["--max-usd", "0.1"],
    ],
)
def test_a_limit_and_enough_runs_are_required(arguments):
    def never(*_):
        pytest.fail("the model was used")

    with pytest.raises(SystemExit) as caught:
        evaluation.main(arguments, never)
    assert caught.value.code == 2


def sandbox(config):
    limited = config.model_copy(update={"limits": Limits(memory_mb=2048)})
    return runner_factory(limited, unsafe_local=False)


class Reviewers:
    """Creates a scripted model for each review."""

    def __init__(self, cost, *answers):
        self.cost = cost
        self.answers = answers
        self.models = []

    def __call__(self, config, notes):
        budget = Budget(config.ai.budget_usd, Prices(input=1, cached_input=1, output=1))
        budget.charge(Usage(input_tokens=int(self.cost * 1e6)))
        model = ScriptedModel(*self.answers)
        self.models.append(model)
        return Reviewer("fake", "api.example", model, budget, notes)


@needs_docker
def test_reviews_are_repeated_and_scored_without_telling_the_model():
    cases = evaluation.load_cases(["vault-01", "vault-09"])
    look = [
        ("search", {"version": v, "text": t}) for v in ("old", "new") for t in ("why", "summary")
    ]
    listing = [("list_files", {"version": v}) for v in ("old", "new")]
    reviewers = Reviewers(
        0.1,
        answer(*look, *listing),
        answer((SUBMIT, {"findings": [GOOD]})),
        # Only reached for the clean case, where the citation is wrong.
        answer((SUBMIT, {"findings": []})),
    )
    source = (cases[0].folder / "new/src/Vault.sol").read_text()
    assert GOOD["quote"] in source.splitlines()[GOOD["line"] - 1]
    results, stopped = evaluation.evaluate(cases, 3, Ai(budget_usd=0.5), 5, sandbox, reviewers)
    assert stopped == ""
    assert [(r.case, r.found) for r in results] == [("vault-01", 1), ("vault-09", 0)] * 3
    assert results[0].wrong == []
    for model in reviewers.models:
        seen = json.dumps([r.content for r in model.requests[1].messages[-1].results])
        seen += model.requests[0].messages[0].text
        for case in cases:
            assert case.name not in seen
            assert case.summary not in seen
            for expected in case.expected:
                assert expected.why not in seen
        assert "expected.toml" not in seen
    assert "goes down from 5% to 3%" in reviewers.models[1].requests[0].messages[0].text


@needs_docker
def test_the_total_limit_and_an_unusable_model_end_the_evaluation():
    cases = evaluation.load_cases(["token-01"])
    empty = answer((SUBMIT, {"findings": []}))
    costly = Reviewers(0.4, empty)
    results, stopped = evaluation.evaluate(cases, 3, Ai(budget_usd=0.5), 1.0, sandbox, costly)
    assert len(results) == 2
    assert "limit of 1.00 USD" in stopped
    broken = Reviewers(0, ModelError("HTTP 401"))
    results, stopped = evaluation.evaluate(cases, 3, Ai(budget_usd=0.5), 5, sandbox, broken)
    assert results == []
    assert "HTTP 401" in stopped


@needs_docker
def test_all_cases_are_usable():
    assert evaluation.check_cases(evaluation.load_cases(), sandbox) == []
