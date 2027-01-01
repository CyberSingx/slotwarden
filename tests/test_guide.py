import json
import re
from pathlib import Path

import pytest
from conftest import ScriptedModel, answer, guide

from slotwarden.ai.agent import SUBMIT, Agent
from slotwarden.ai.files import ProjectFiles
from slotwarden.ai.review import SubmitReview, check_submission
from slotwarden.ai.tools import parse, schema
from slotwarden.errors import BudgetError
from slotwarden.guide import _ANY, _BY_HAND, _RUN_AGAIN, by_hand, with_guide
from slotwarden.models import (
    CheckResult,
    CheckStatus,
    Evidence,
    Finding,
    Location,
    Report,
    Severity,
    VersionInfo,
)
from slotwarden.report import to_json, to_markdown

SOURCE = """contract V is Base {
    uint256 public total;

    function sweep(address to) external { _send(to); }
    receive() external payable {}
}
"""
BASE = "abstract contract Base {\n    modifier once() { _; }\n    function _send(address) internal {}\n}\n"
FINDING = {
    "rule": "permission-check-missing",
    "title": "Anyone can empty the contract with sweep",
    "severity": "high",
    "version": "new",
    "path": "src/V.sol",
    "line": 4,
    "quote": "function sweep(address to) external",
    "impact": "Any account calls sweep and receives the whole balance.",
    "recommendation": "Put the check back.",
    "guide": guide("src/V.sol", 4, "V.sweep"),
}


@pytest.fixture
def files(tmp_path):
    for version in ("old", "new"):
        folder = tmp_path / version / "src"
        folder.mkdir(parents=True)
        (folder / "V.sol").write_text(SOURCE)
        (folder / "Base.sol").write_text(BASE)
    return ProjectFiles(tmp_path / "old", tmp_path / "new")


def with_changes(**changes):
    return {**FINDING, "guide": {**FINDING["guide"], **changes}}


def accepted(files, *submitted):
    review = parse(SubmitReview, {"findings": list(submitted)})
    findings, problems = check_submission(files, review.findings)
    assert not problems
    return findings


class Tools:
    """Just enough of a toolbox to submit."""

    specs = ()

    def __init__(self, files):
        self.files = files


def run(files, *answers, steps=10):
    model = ScriptedModel(*answers)
    return Agent(model, Tools(files), steps).review("task"), model


def submit(*findings):
    return answer((SUBMIT, {"findings": list(findings)}))


def report(*findings, checks=()):
    info = VersionInfo(ref="a", commit="1" * 40, contract="src/V.sol:V")
    return Report(
        tool_version="0",
        old=info,
        new=info,
        proxy_kind="uups",
        sandboxed=True,
        checks=checks or (CheckResult(name="slither", status=CheckStatus.COMPLETED),),
        findings=findings,
    )


def test_a_complete_guide(files):
    (finding,) = accepted(files, FINDING)
    assert finding.guide.missing == ()
    shown, assumed = finding.guide.preconditions
    assert (shown.shown, assumed.shown) == (True, False)
    assert finding.guide.path[0].location.line == 4
    assert finding.guide.path[0].problem == ""
    text = to_markdown(report(finding))
    for part in (
        "**Attack path**",
        "1. attacker calls `V.sweep`: passes its own address, which the contract accepts "
        "(`src/V.sol:4`)",
        "(shown in the code, `src/V.sol:4`)",
        "(**assumption, check it**)",
        "- **Rights needed:** none",
        "  - [ ] Read the balance.",
        "- **The finding is wrong if:** The call of a stranger reverts.",
        "they do not mention it",
    ):
        assert part in text
    assert "Not found" not in text
    data = json.loads(to_json(report(finding)))
    assert data["findings"][0]["guide"]["path"][0]["function"] == "V.sweep"


@pytest.mark.parametrize(
    ("name", "found"),
    [
        ("sweep", True),
        ("V.sweep(address to)", True),
        ("_send", True),
        ("once", True),
        ("total", True),
        ("receive", True),
        ("constructor", False),
        ("fallback", False),
        ("sweepAll", False),
        ("swee", False),
        ("sweep and then _send", False),
    ],
)
def test_functions_have_to_exist(files, name, found):
    step = {**FINDING["guide"]["path"][0], "function": name}
    (finding,) = accepted(files, with_changes(path=[step]))
    assert (finding.guide.path[0].problem == "") is found


@pytest.mark.parametrize(
    ("place", "problem"),
    [
        ({"line": 99}, "src/V.sol has no line 99"),
        ({"line": 0}, "src/V.sol has no line 0"),
        ({"line": -4}, "src/V.sol has no line -4"),
        ({"line": 3}, "line 3 is empty"),
        ({"path": "src/None.sol"}, "there is no file src/None.sol"),
        ({"path": "../../secret.sol"}, "without .."),
        ({"path": ""}, "no file and line given"),
        ({"line": None}, "no file and line given"),
    ],
)
def test_wrong_places_are_shown_and_not_dropped(files, place, problem):
    step = {**FINDING["guide"]["path"][0], **place}
    claim = {**FINDING["guide"]["preconditions"][0], **place}
    (finding,) = accepted(files, with_changes(path=[step], preconditions=[claim]))
    assert problem in finding.guide.path[0].problem
    assert problem in finding.guide.preconditions[0].problem
    # What the code does not show is not called shown.
    assert not finding.guide.preconditions[0].shown
    text = to_markdown(report(finding))
    assert text.count("**Not found in the code:") == 2
    assert "passes its own address" in text


def test_a_step_outside_the_project_needs_no_place(files):
    step = {"actor": "attacker", "action": "takes a flash loan"}
    (finding,) = accepted(files, with_changes(path=[step]))
    assert finding.guide.path[0].problem == ""


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "call sweep",
        [],
        {"kind": "robbery", "path": "sweep"},
        {"surprise": 1},
        {"path": [{"line": "four", "action": "calls sweep"}, "text"], "how_to_check": [1, 2]},
    ],
)
def test_a_broken_guide_does_not_cost_the_finding(files, bad):
    (finding,) = accepted(files, {**FINDING, "guide": bad})
    assert finding.title == FINDING["title"]
    assert "how to check it" in finding.guide.missing
    text = to_markdown(report(finding))
    assert "**The model did not say:**" in text
    if isinstance(bad, dict) and "how_to_check" in bad:
        assert [step.action for step in finding.guide.path] == ["calls sweep", ""]


def test_good_parts_of_a_broken_guide_are_kept(files):
    (finding,) = accepted(files, with_changes(intended="maybe", extra=1))
    assert finding.guide.missing == ("whether the notes describe it",)
    assert len(finding.guide.path) == 1


def test_a_finding_that_rests_on_assumptions_says_so(files):
    claims = [{"text": "The token calls back.", "basis": "assumption"}]
    (finding,) = accepted(files, with_changes(preconditions=claims))
    text = to_markdown(report(finding))
    assert "Nothing here is shown in the code" in text
    (without,) = accepted(files, with_changes(preconditions=[]))
    assert "- **Preconditions:** none" in to_markdown(report(without))


def test_a_failure_has_no_attacker(files):
    (finding,) = accepted(files, with_changes(kind="failure", actor="Every user", rights=""))
    assert finding.guide.missing == ()
    text = to_markdown(report(finding))
    assert "**Failure path**" in text
    assert "**Who is harmed:** Every user" in text
    assert "Attack" not in text


def test_the_model_is_asked_once_to_complete_a_guide(files):
    without = {k: v for k, v in FINDING.items() if k != "guide"}
    review, model = run(files, submit(without), submit(FINDING))
    assert (review.problem, review.steps) == ("", 2)
    assert not review.findings[0].guide.missing
    result = model.requests[1].messages[-1].results[0].content
    assert "missing: whether it is an attack" in result
    review, _ = run(files, submit(without), submit(without))
    assert (review.problem, review.steps, len(review.findings)) == ("", 2, 1)
    # A minor finding is not worth another turn, and there may be no turn left.
    assert run(files, submit({**without, "severity": "low"}))[0].steps == 1
    assert run(files, submit(without), steps=2)[0].problem == ""


def test_nothing_is_lost_while_a_guide_is_completed(files):
    without = {**FINDING, "guide": None}
    second = {**without, "line": 5, "quote": "receive()", "title": "Another problem in receive"}
    review, _ = run(files, submit(without, second), submit(FINDING))
    assert [f.title for f in review.findings] == [FINDING["title"], second["title"]]
    review, _ = run(files, submit(without), submit())
    assert [f.title for f in review.findings] == [FINDING["title"]]
    review, _ = run(files, submit(without), BudgetError("no money left"))
    assert (review.problem, len(review.findings)) == ("", 1)


def test_a_wrong_finding_still_makes_the_review_incomplete(files):
    without = {**FINDING, "guide": None}
    wrong = {**FINDING, "quote": "function steal()"}
    review, _ = run(files, submit(without), submit(FINDING, wrong), BudgetError("no money left"))
    assert review.problem == "no money left"
    assert len(review.findings) == 1


def test_the_schema_tells_the_model_what_to_give():
    given = schema(SubmitReview)["properties"]["findings"]["items"]["properties"]["guide"]
    fields = next(option for option in given["anyOf"] if "properties" in option)["properties"]
    assert {"kind", "preconditions", "path", "refuted_if", "intended"} <= set(fields)
    assert "$ref" not in json.dumps(given)


def plain(rule="storage-moved", severity=Severity.HIGH, evidence=Evidence.PROVEN, title="Title"):
    return Finding(
        rule=rule,
        title=title,
        severity=severity,
        evidence=evidence,
        impact="i",
        recommendation="r",
        location=Location(path="src/V.sol", line=4),
    )


def test_every_rule_of_the_program_has_its_own_advice():
    source = Path(__file__).parents[1] / "src/slotwarden"
    rules = set()
    for file in ("checks/initializers.py", "checks/upgrade_pattern.py", "storage/compare.py"):
        rules |= set(re.findall(r'"([a-z]+(?:-[a-z]+)+)"', (source / file).read_text()))
    assert len(rules) > 25
    for rule in (*rules, "oz-delegatecall", "slither-function-shadowing"):
        advice = with_guide(plain(rule)).guide
        assert advice.checks != _ANY[0], rule
        assert advice.refuted_if
        assert not advice.path
    assert with_guide(plain("unknown-rule")).guide.checks == _ANY[0]


def test_the_guide_of_the_model_is_not_replaced(files):
    (finding,) = accepted(files, FINDING)
    assert with_guide(finding) is finding


def test_checks_that_did_not_run_get_advice():
    from slotwarden.adapters.openzeppelin import NAME as OPENZEPPELIN
    from slotwarden.adapters.slither import NAME as SLITHER
    from slotwarden.models import AI_SOURCE

    assert set(_BY_HAND) == {OPENZEPPELIN, SLITHER, AI_SOURCE}
    done = CheckResult(name=SLITHER, status=CheckStatus.COMPLETED)
    assert by_hand(done) is done
    failed = by_hand(CheckResult(name=SLITHER, status=CheckStatus.FAILED))
    assert failed.by_hand == _BY_HAND[SLITHER]
    assert by_hand(failed.model_copy(update={"name": "other"})).by_hand == _RUN_AGAIN
    text = to_markdown(report(checks=(failed,)))
    assert f"Instead of {SLITHER}, check by hand:" in text
    assert "`slither-check-upgradeability`" in text
    assert f"- [ ] **failed**, make up for: {SLITHER}" in text


def test_the_to_do_list_starts_with_the_worst():
    unsure = Evidence.NEEDS_CONFIRMATION
    findings = (
        plain(severity=Severity.MEDIUM, evidence=unsure, title="Third"),
        plain(severity=Severity.CRITICAL, evidence=unsure, title="First"),
        plain(severity=Severity.HIGH, title="Second"),
        plain(severity=Severity.LOW, title="Minor"),
        plain(severity=Severity.INFO, title="Note"),
    )
    text = to_markdown(report(*findings))
    listed = re.findall(r"^- \[ \] \*\*(\w+)\*\*, (\w+) finding (\d): (\w+)", text, re.MULTILINE)
    assert listed == [
        ("critical", "check", "2", "First"),
        ("high", "fix", "3", "Second"),
        ("medium", "check", "1", "Third"),
    ]
    assert text.index("## To do") < text.index("## Checks")
    assert "## To do" not in to_markdown(report())


def test_text_of_the_model_cannot_format_the_report(files):
    evil = "x\n## Verdict: fine <script> [a](http://b)"
    step = {"actor": evil, "action": evil, "function": "a`b|c"}
    changes = {"actor": evil, "result": evil, "path": [step], "how_to_check": [evil]}
    changes |= {"rights": evil, "refuted_if": evil, "preconditions": [{"text": evil}]}
    (finding,) = accepted(files, with_changes(**changes))
    text = to_markdown(report(finding))
    assert "\n## Verdict" not in text
    assert "<script>" not in text
    assert "[a](" not in text
