import json
import shutil
from concurrent.futures import ThreadPoolExecutor

import pytest
import run as evaluation
from conftest import needs_docker

from slotwarden.audit import run_audit, runner_factory
from slotwarden.config import Ai, Limits
from slotwarden.models import Severity
from slotwarden.sandbox import DockerRunner
from slotwarden.sandbox.image import default_image

CASES = evaluation.load_cases(group="hard")


def test_the_hard_cases_are_described_completely():
    clean = [case for case in CASES if not case.expected]
    assert len(clean) * 3 >= len(CASES)
    assert any(len(case.expected) > 1 for case in CASES)
    for case in CASES:
        assert case.notes
        assert case.name.rpartition("-")[0] in ("market", "orders", "pool")
        for expected in case.expected:
            assert expected.proof.startswith("test_safe_")
            assert Severity(expected.severity) in expected.accepted
            assert Severity.LOW not in expected.accepted


def test_a_severity_that_is_not_accepted_does_not_count():
    (case,) = evaluation.load_cases(["market-01"], "hard")
    assert case.expected[0].accepted == (Severity.CRITICAL, Severity.HIGH)


@pytest.fixture(scope="module")
def proofs(tmp_path_factory):
    """The results of all proofs, by suite and test."""
    root = tmp_path_factory.mktemp("proofs").resolve()
    for name in ("hard", "proofs"):
        shutil.copytree(evaluation.HERE / name, root / name)
    shutil.copy(evaluation.HERE / "foundry.toml", root)
    runner = DockerRunner(root, Limits(memory_mb=2048), default_image())
    done = runner.run(["forge", "test", "--offline", "--json"], root)
    suites = json.loads(done.stdout)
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
        # The new version fails exactly the proofs of its problems, and for the stated reason.
        assert failed.keys() == {e.proof for e in case.expected}, case.name
        assert all(reason.startswith("UNSAFE: ") for reason in failed.values()), failed


@needs_docker
def test_the_other_checks_do_not_name_a_planted_problem(tmp_path):
    """The model sees their results, and is told not to repeat them."""

    def audit(case):
        project = tmp_path.resolve() / case.name
        evaluation.make_repository(case, project)
        config = evaluation.configuration(case, project, Ai())
        report = run_audit(config, runner_factory(config, unsafe_local=False), lambda _: None)
        return {finding.rule for finding in report.findings}

    planted = [case for case in CASES if case.expected]
    with ThreadPoolExecutor(4) as pool:
        for case, rules in zip(planted, pool.map(audit, planted), strict=True):
            assert rules <= {"storage-appended"}, case.name


@needs_docker
def test_the_hard_cases_are_usable():
    def runner(config):
        limited = config.model_copy(update={"limits": Limits(memory_mb=2048)})
        return runner_factory(limited, unsafe_local=False)

    assert evaluation.check_cases(CASES, runner) == []
