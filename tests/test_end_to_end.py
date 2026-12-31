"""Audit complete upgrades from the command line. Every case states the verdict it expects."""

import json
import shutil
import tomllib
from pathlib import Path

import pytest
from conftest import needs_docker

from slotwarden.cli import main
from slotwarden.models import Verdict
from slotwarden.report import EXIT_CODES

FIXTURES = Path(__file__).parent / "fixtures"
MODULES = FIXTURES / "deps/node_modules"
CASES = sorted(path.parent.name for path in FIXTURES.glob("cases/*/case.toml"))


def prepare(repo, name):
    case = FIXTURES / "cases" / name
    (repo.path / ".gitignore").write_text("node_modules\n")
    for version in ("old", "new"):
        shutil.rmtree(repo.path / "src", ignore_errors=True)
        # Fresh times: git skips a file whose size, time and inode are the same as before.
        shutil.copytree(
            case / version, repo.path, dirs_exist_ok=True, copy_function=shutil.copyfile
        )
        repo.commit({}, tag=version)
    assert repo.git("diff", "--name-only", "old", "new"), "both versions are the same"
    shutil.copytree(MODULES, repo.path / "node_modules")
    return tomllib.loads((case / "case.toml").read_text())


@needs_docker
@pytest.mark.parametrize("name", CASES)
def test_case(git_repo, tmp_path, name):
    assert MODULES.is_dir(), "run 'npm ci --ignore-scripts' in tests/fixtures/deps first"
    case = prepare(git_repo, name)
    output = tmp_path / "report.json"
    command = [
        "audit",
        *("--repo", str(git_repo.path), "--old", "old", "--new", "new"),
        *("--contract", case["contract"], "--proxy-kind", case["proxy_kind"]),
        *("--deps-dir", "node_modules", "--memory", "2048"),
        *("--format", "json", "--output", str(output)),
    ]
    if "proxy_contract" in case:
        command += ["--proxy-contract", case["proxy_contract"]]
    code = main(command)
    report = json.loads(output.read_text())

    summary = [(f["rule"], f["severity"], f["evidence"], f["title"]) for f in report["findings"]]
    assert {c["status"] for c in report["checks"]} <= {"completed", "not applicable"}, report[
        "checks"
    ]
    assert report["verdict"] == case["verdict"], summary
    assert code == EXIT_CODES[Verdict(case["verdict"])]
    own = {f["rule"] for f in report["findings"] if f["source"] == "slotwarden"}
    assert set(case["rules"]) <= own, summary
    if case["verdict"] == "block upgrade":
        # The planted issue itself has to block, not something else that happens to be there.
        blocking = {
            f["rule"]
            for f in report["findings"]
            if f["severity"] in ("critical", "high") and f["evidence"] != "needs confirmation"
        }
        assert set(case["rules"]) <= blocking, summary


def test_every_kind_of_verdict_is_covered():
    verdicts = {
        tomllib.loads((FIXTURES / "cases" / name / "case.toml").read_text())["verdict"]
        for name in CASES
    }
    assert verdicts == {verdict.value for verdict in Verdict}
