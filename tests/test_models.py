import pytest
from pydantic import ValidationError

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
    sort_findings,
)


def finding(severity=Severity.HIGH, evidence=Evidence.PROVEN, **extra) -> Finding:
    values = {
        "rule": "some-rule",
        "title": "Title",
        "severity": severity,
        "evidence": evidence,
        "impact": "Impact",
        "recommendation": "Fix",
    }
    return Finding(**{**values, **extra})


def report(*findings: Finding, checks=None) -> Report:
    done = CheckResult(name="layout", status=CheckStatus.COMPLETED)
    return Report(
        tool_version="0",
        old=VersionInfo(ref="a", commit="1" * 40, contract="A.sol:A"),
        new=VersionInfo(ref="b", commit="2" * 40, contract="A.sol:A"),
        proxy_kind="uups",
        sandboxed=True,
        checks=(done,) if checks is None else checks,
        findings=findings,
    )


@pytest.mark.parametrize(
    ("severity", "evidence", "verdict"),
    [
        (Severity.CRITICAL, Evidence.PROVEN, Verdict.BLOCK),
        (Severity.HIGH, Evidence.SUPPORTED, Verdict.BLOCK),
        (Severity.CRITICAL, Evidence.NEEDS_CONFIRMATION, Verdict.NEEDS_CONFIRMATION),
        (Severity.MEDIUM, Evidence.PROVEN, Verdict.NEEDS_CONFIRMATION),
        (Severity.LOW, Evidence.PROVEN, Verdict.NO_BLOCKING_ISSUE),
        (Severity.INFO, Evidence.NEEDS_CONFIRMATION, Verdict.NO_BLOCKING_ISSUE),
    ],
)
def test_verdict_from_one_finding(severity, evidence, verdict):
    assert report(finding(severity, evidence)).verdict is verdict


@pytest.mark.parametrize("status", [CheckStatus.SKIPPED, CheckStatus.FAILED])
def test_a_check_that_did_not_run_is_not_a_pass(status):
    gap = CheckResult(name="slither", status=status)
    assert report(checks=(gap,)).verdict is Verdict.NEEDS_CONFIRMATION
    assert report(finding(), checks=(gap,)).verdict is Verdict.BLOCK


def test_no_checks_at_all_is_not_a_pass():
    assert report(checks=()).verdict is Verdict.NEEDS_CONFIRMATION


def test_not_applicable_is_not_a_gap():
    skipped = CheckResult(name="proxy", status=CheckStatus.NOT_APPLICABLE)
    assert report(checks=(skipped,)).verdict is Verdict.NO_BLOCKING_ISSUE


def test_no_verdict_claims_safety():
    assert not any("safe" in verdict.value for verdict in Verdict)


def test_id_ignores_line_but_not_storage_position():
    first = finding(location=Location(path="A.sol", line=3))
    assert first.id == finding(location=Location(path="A.sol", line=30)).id
    change = StorageChange(slot="0", offset=0, old="a", new="b", consequence="c")
    moved = change.model_copy(update={"slot": "1"})
    assert finding(storage=(change,)).id != finding(storage=(moved,)).id


def test_sort_puts_severe_first_and_drops_repeats():
    low, high = finding(Severity.LOW, rule="a"), finding(Severity.HIGH, rule="b")
    assert sort_findings([low, high, low]) == (high, low)


def test_json_carries_the_computed_fields():
    data = report(finding()).model_dump(mode="json")
    assert data["verdict"] == "block upgrade"
    assert data["findings"][0]["id"]


def test_invalid_values_are_rejected():
    with pytest.raises(ValidationError):
        finding(rule="Not A Slug")
    with pytest.raises(ValidationError):
        StorageChange(slot="0", offset=32, old=None, new=None, consequence="")
