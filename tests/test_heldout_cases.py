import json
import shutil
import tomllib
from concurrent.futures import ThreadPoolExecutor

import pytest
import run as evaluation
from conftest import needs_docker

from slotwarden.audit import run_audit, runner_factory
from slotwarden.config import Ai, Limits
from slotwarden.models import Severity
from slotwarden.sandbox import DockerRunner
from slotwarden.sandbox.image import default_image

CASES = evaluation.load_cases(group="heldout")


def test_the_cases_are_described_completely():
    assert sum(not case.expected for case in CASES) == len(CASES) / 2
    others = [*evaluation.load_cases(), *evaluation.load_cases(group="hard")]
    families = {case.name.rpartition("-")[0] for case in CASES}
    assert not families & {case.name.rpartition("-")[0] for case in others}
    for case in CASES:
        assert case.notes
        for expected in case.expected:
            assert expected.proof.startswith("test_safe_")
            assert Severity(expected.severity) in expected.accepted


def test_a_right_and_a_wrong_version_have_the_same_notes():
    """So the notes do not tell which one is wrong."""
    notes: dict[str, list[bool]] = {}
    for case in CASES:
        notes.setdefault(case.notes, []).append(bool(case.expected))
    assert all(sorted(planted) == [False, True] for planted in notes.values())


@pytest.fixture(scope="module")
def proofs(tmp_path_factory):
    root = tmp_path_factory.mktemp("heldout").resolve()
    for name in ("heldout", "heldout-proofs", "proofs"):
        shutil.copytree(evaluation.HERE / name, root / name)
    shutil.copy(evaluation.HERE / "foundry.toml", root)
    assert "heldout" in tomllib.loads((root / "foundry.toml").read_text())["profile"]
    runner = DockerRunner(root, Limits(memory_mb=2048), default_image())
    command = ["env", "FOUNDRY_PROFILE=heldout", "forge", "test", "--offline", "--json"]
    suites = json.loads(runner.run(command, root).stdout)
    return {
        name.partition(":")[2]: {
            test.partition("(")[0]: result for test, result in suite["test_results"].items()
        }
        for name, suite in suites.items()
    }


@needs_docker
def test_every_planted_problem_is_real_and_nothing_else_is_wrong(proofs):
    assert len(proofs) == 2 * len(CASES)
    for case in CASES:
        name = case.name.title().replace("-", "")
        old, new = proofs[f"{name}Old"], proofs[f"{name}New"]
        assert old.keys() == new.keys()
        assert len(old) >= 7
        assert [t for t, r in old.items() if r["status"] != "Success"] == []
        failed = {t: r["reason"] for t, r in new.items() if r["status"] != "Success"}
        assert failed.keys() == {e.proof for e in case.expected}, case.name
        assert all(reason.startswith("UNSAFE: ") for reason in failed.values()), failed


def _sandbox(config):
    limited = config.model_copy(update={"limits": Limits(memory_mb=2048)})
    return runner_factory(limited, unsafe_local=False)


@needs_docker
def test_the_other_checks_do_not_name_a_planted_problem(tmp_path):
    def audit(case):
        project = tmp_path.resolve() / case.name
        evaluation.make_repository(case, project)
        config = evaluation.configuration(case, project, Ai())
        report = run_audit(config, _sandbox(config), lambda _: None)
        return {finding.rule for finding in report.findings}

    with ThreadPoolExecutor(4) as pool:
        for case, rules in zip(CASES, pool.map(audit, CASES), strict=True):
            assert rules <= {"storage-appended", "storage-struct-appended"}, case.name


@needs_docker
def test_the_cases_are_usable():
    assert evaluation.check_cases(CASES, _sandbox) == []
