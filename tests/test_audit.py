import shutil

import pytest
from conftest import HEADER, needs_docker

from slotwarden.audit import run_audit, runner_factory
from slotwarden.config import load_config
from slotwarden.errors import BuildError
from slotwarden.models import CheckStatus, Verdict

PROXY = "contract P { address private admin; }"


def audit(repo, **options):
    values = {
        "repo": repo.path,
        "old_ref": "v1",
        "new_ref": "v2",
        "contract": "src/V.sol:V",
        "proxy_kind": "transparent",
        "limits": {"memory_mb": 2048},
    }
    config = load_config(None, {**values, **options})
    return run_audit(config, runner_factory(config, unsafe_local=False))


def commit(repo, old, new, new_file="src/V.sol"):
    repo.commit({"foundry.toml": "", "src/V.sol": HEADER + old}, tag="v1")
    repo.commit({new_file: HEADER + new}, tag="v2")


@needs_docker
def test_whole_run_reports_origin_and_checks(git_repo):
    commit(git_repo, "contract V { uint256 a = 1; }", "contract V { address b; uint256 a = 1; }")
    report = audit(git_repo)
    assert report.verdict is Verdict.BLOCK
    assert [c.status for c in report.checks].count(CheckStatus.COMPLETED) == 5
    by_rule = {f.rule: f for f in report.findings}
    assert by_rule["state-variable-initial-value"].preexisting
    assert not by_rule["storage-inserted"].preexisting
    assert {f.source for f in report.findings} == {"slotwarden", "openzeppelin", "slither"}
    assert report.new.commit == git_repo.git("rev-parse", "v2")


@needs_docker
def test_disabled_tools_prevent_a_clean_verdict(git_repo):
    source = "contract V { uint256 constant A = 1; }"
    commit(git_repo, source, source)
    assert audit(git_repo).verdict is Verdict.NO_BLOCKING_ISSUE
    partial = audit(git_repo, tools={"slither": False})
    assert partial.verdict is Verdict.NEEDS_CONFIRMATION


@needs_docker
def test_renamed_contract_and_custom_proxy(git_repo):
    old = "contract V { bool ready; uint256 a; } " + PROXY
    commit(git_repo, old, "contract W { bool ready; uint256 a; }", "src/W.sol")
    report = audit(git_repo, new_contract="src/W.sol:W", proxy_contract="src/V.sol:P")
    assert [f.rule for f in report.findings if f.blocking] == ["proxy-storage-collision"]


@needs_docker
def test_problems_that_end_the_run(git_repo):
    commit(git_repo, "abstract contract V { uint256 a; }", "contract V { uint256 a }")
    with pytest.raises(BuildError, match="new version does not compile"):
        audit(git_repo)
    with pytest.raises(BuildError, match="not a contract that can be deployed"):
        audit(git_repo, new_ref="v1")


@pytest.mark.skipif(not shutil.which("forge"), reason="forge is not installed on this machine")
def test_unsafe_local_run(git_repo):
    commit(git_repo, "contract V { uint256 a; }", "contract V { address b; uint256 a; }")
    config = load_config(
        None,
        {
            "repo": git_repo.path,
            "old_ref": "v1",
            "new_ref": "v2",
            "contract": "src/V.sol:V",
            "proxy_kind": "transparent",
        },
    )
    report = run_audit(config, runner_factory(config, unsafe_local=True))
    assert report.verdict is Verdict.BLOCK
    assert not report.sandboxed
    assert "--unsafe-local" in report.warnings[0]
