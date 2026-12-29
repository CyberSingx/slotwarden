import json

import pytest

from slotwarden import cli
from slotwarden.errors import BuildError
from slotwarden.models import (
    CheckResult,
    CheckStatus,
    Evidence,
    Finding,
    Location,
    Report,
    Severity,
    StorageChange,
    Verdict,
    VersionInfo,
)
from slotwarden.report import EXIT_CODES, to_json, to_markdown

ARGS = ["--repo", ".", "--old", "a", "--new", "b", "--contract", "A.sol:A", "--proxy-kind", "uups"]


def make(severity=None, evidence=Evidence.PROVEN, title="Title", status=CheckStatus.COMPLETED):
    row = StorageChange(slot="3", offset=16, old="uint256 a", new=None, consequence="lost")
    finding = severity and Finding(
        rule="some-rule",
        title=title,
        severity=severity,
        evidence=evidence,
        impact="Impact",
        recommendation="Fix",
        location=Location(path="src/A.sol", line=4),
        storage=(row,),
    )
    return Report(
        tool_version="0",
        old=VersionInfo(ref="a", commit="1" * 40, contract="A.sol:A"),
        new=VersionInfo(ref="b", commit="2" * 40, contract="A.sol:A"),
        proxy_kind="uups",
        sandboxed=True,
        checks=(CheckResult(name="slither", status=status, detail="why"),),
        findings=(finding,) if finding else (),
        warnings=("solc: something",),
    )


def test_markdown_shows_the_finding():
    text = to_markdown(make(Severity.CRITICAL))
    for part in (
        "block upgrade",
        "critical",
        "proven",
        "`src/A.sol:4`",
        "| `3` | 16 | `uint256 a` | nothing | lost |",
        "Fix",
        "solc: something",
    ):
        assert part in text


def test_untrusted_text_cannot_format_the_report():
    title = "x\n## Verdict: fine <script> [a](http://b) | `c` \x1b[31m"
    text = to_markdown(make(Severity.HIGH, title=title))
    assert "\n## Verdict" not in text
    for raw in ("<script>", "[a](", "\x1b"):
        assert raw not in text


def test_gaps_are_visible():
    text = to_markdown(make(status=CheckStatus.SKIPPED))
    assert "**skipped**" in text
    assert "did not run" in text
    assert "needs human confirmation" in text


def test_clean_report_does_not_promise_safety():
    text = to_markdown(make())
    assert "no blocking issue found" in text
    assert "does not prove" in text


def test_json_round_trip():
    data = json.loads(to_json(make(Severity.HIGH)))
    assert data["verdict"] == "block upgrade"
    assert data["findings"][0]["storage"][0]["slot"] == "3"


def test_exit_codes_are_distinct_and_leave_room_for_errors():
    assert set(EXIT_CODES) == set(Verdict)
    assert len(set(EXIT_CODES.values()) | {1, 2}) == 5


@pytest.mark.parametrize(
    ("report", "code"),
    [
        (make(), 0),
        (make(Severity.MEDIUM), 10),
        (make(status=CheckStatus.FAILED), 10),
        (make(Severity.HIGH), 20),
    ],
)
def test_audit_command(monkeypatch, tmp_path, capsys, report, code):
    used = []
    monkeypatch.setattr(cli, "runner_factory", lambda config, unsafe: used.append(unsafe))
    monkeypatch.setattr(cli, "run_audit", lambda *args: report)
    file = tmp_path / "report.json"
    assert cli.main(["audit", *ARGS, "--format", "json", "--output", str(file)]) == code
    assert json.loads(file.read_text())["verdict"] == report.verdict.value
    assert cli.main(["audit", *ARGS, "--unsafe-local"]) == code
    streams = capsys.readouterr()
    assert streams.out.startswith("# SlotWarden report")
    assert "without a sandbox" in streams.err
    assert used == [False, True]


def test_errors_are_not_a_verdict(monkeypatch, capsys):
    def fail(*args):
        raise BuildError("does not compile")

    monkeypatch.setattr(cli, "runner_factory", lambda *args: None)
    monkeypatch.setattr(cli, "run_audit", fail)
    assert cli.main(["audit", *ARGS]) == 1
    streams = capsys.readouterr()
    assert streams.out == ""
    assert "does not compile" in streams.err
