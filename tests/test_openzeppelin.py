import json

import pytest
from conftest import build_workspace, needs_docker

from slotwarden.adapters.openzeppelin import parse, run_openzeppelin
from slotwarden.models import CheckStatus

NAME = "src/V.sol:V"


def output(**changes):
    item = {"contract": NAME, "reference": "x", "errors": [], "layoutCompared": True}
    return json.dumps({"notes": [], "contracts": [{**item, "operations": [], **changes}]})


def test_clean_result():
    result = parse(output(), NAME)
    assert (result.check.status, result.findings) == (CheckStatus.COMPLETED, ())


@pytest.mark.parametrize(
    "text",
    ['{"contracts": []}', output(layoutCompared=False), output(contract="src/Other.sol:V")],
)
def test_nothing_checked_is_a_failure(text):
    assert parse(text, NAME).check.status is CheckStatus.FAILED


def test_unknown_error_kinds_are_kept():
    (finding,) = parse(output(errors=[{"kind": "brand new", "src": "a.sol:3"}]), NAME).findings
    assert (finding.rule, finding.location.line) == ("oz-other", 3)
    assert finding.needs_confirmation


class BrokenRunner:
    sandboxed = True

    def __init__(self, present):
        self.present = present

    def has(self, tool):
        return self.present

    def path(self, path):
        return str(path)

    def run(self, *args):
        from slotwarden.sandbox import Result

        return Result(0, "not json", "")


@pytest.mark.parametrize(("present", "status"), [(True, "failed"), (False, "skipped")])
def test_unusable_tool_is_a_gap(tmp_path, present, status):
    from slotwarden.loader import SourceVersion, Workspace

    version = SourceVersion("r", "c", tmp_path)
    result = run_openzeppelin(
        BrokenRunner(present), Workspace(tmp_path, version, version), NAME, NAME
    )
    assert result.check.status == status
    assert result.check.is_gap


@needs_docker
@pytest.mark.parametrize(
    ("old", "new", "rules", "blocking"),
    [
        ("uint256 a;", "uint256 a; uint256 b;", [], False),
        ("uint256 a;", "address x; uint256 a;", ["oz-storage-layout"], True),
        ("uint256 a;", "uint256 b;", ["oz-storage-layout"], False),
        ("uint256 a;", "uint256 a = 1;", ["oz-state-variable-assignment"], True),
    ],
)
def test_real_run(tmp_path, old, new, rules, blocking):
    space, runner = build_workspace(tmp_path, f"contract V {{ {old} }}", f"contract V {{ {new} }}")
    result = run_openzeppelin(runner, space, NAME, NAME)
    assert result.check.status is CheckStatus.COMPLETED, result.check.detail
    assert [f.rule for f in result.findings] == rules
    assert any(f.blocking for f in result.findings) is blocking
