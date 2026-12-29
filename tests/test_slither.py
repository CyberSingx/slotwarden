import json
import subprocess
import sys

import pytest
from conftest import build_workspace, needs_docker

from slotwarden.adapters.slither import parse, run_slither
from slotwarden.models import CheckStatus, Severity

NAME = "src/V.sol:V"
ROOTS = {"old": "/work/old", "new": "/work/new"}


def output(*detectors, compared=True, **top):
    results = {"contract_v2-present": compared, "detectors": list(detectors)}
    return json.dumps({"success": True, "error": None, "results": results, **top})


def detector(check, *files):
    elements = [{"source_mapping": {"filename_absolute": f, "lines": [7]}} for f in files]
    return {"check": check, "description": f"{check} in {files}", "elements": elements}


def test_findings_are_mapped():
    result = parse(output(detector("variables-initialized", "/work/new/src/V.sol")), ROOTS)
    (finding,) = result.findings
    assert (finding.severity, finding.blocking) == (Severity.HIGH, True)
    assert (finding.location.path, finding.location.line) == ("src/V.sol", 7)
    assert "/work" not in finding.title


def test_simplified_checks_only_ask_for_confirmation():
    (finding,) = parse(output(detector("missing-calls", "/work/new/a.sol")), ROOTS).findings
    assert finding.needs_confirmation


def test_inexact_storage_checks_are_hints():
    """Slither reports unchanged structs and enums, so this must not affect the verdict."""
    (finding,) = parse(output(detector("order-vars-contracts", "/work/new/a.sol")), ROOTS).findings
    assert finding.severity is Severity.LOW


def test_findings_only_about_the_old_version_are_dropped():
    old_only = detector("variables-initialized", "/work/old/src/V.sol")
    compared = detector("missing-variables", "/work/old/src/V.sol")
    findings = parse(output(old_only, compared), ROOTS).findings
    assert [f.rule for f in findings] == ["slither-missing-variables"]
    assert findings[0].location.version == "old"


@pytest.mark.parametrize("text", [output(success=False, error="boom"), output(compared=False)])
def test_incomplete_runs_are_failures(text):
    assert parse(text, ROOTS).check.status is CheckStatus.FAILED


def test_slither_is_never_imported():
    """AGPL-3.0: it has to stay a separate program."""
    code = "import sys, slotwarden.adapters.slither; print('slither' in sys.modules)"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "False"


@needs_docker
@pytest.mark.parametrize(
    ("old", "new", "rule"),
    [
        ("uint256 a;", "address x; uint256 a;", "slither-order-vars-contracts"),
        ("uint256 a;", "uint256 a = 1;", "slither-variables-initialized"),
        ("uint256 a;", "uint256 constant a = 1;", "slither-became-constant"),
    ],
)
def test_real_run(tmp_path, old, new, rule):
    space, runner = build_workspace(tmp_path, f"contract V {{ {old} }}", f"contract V {{ {new} }}")
    result = run_slither(runner, space, NAME, NAME)
    assert result.check.status is CheckStatus.COMPLETED, result.check.detail
    assert rule in [f.rule for f in result.findings]


@needs_docker
def test_real_run_with_a_proxy_and_with_a_missing_contract(tmp_path):
    source = "contract V { bool a; } contract P { address admin; }"
    space, runner = build_workspace(tmp_path, source, source)
    result = run_slither(runner, space, NAME, NAME, "src/V.sol:P")
    assert "slither-order-vars-proxy" in [f.rule for f in result.findings]
    missing = run_slither(runner, space, "src/V.sol:Nope", NAME)
    assert missing.check.status is CheckStatus.FAILED
