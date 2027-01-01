import json
import subprocess
import sys

import pytest
from conftest import (
    HEADER,
    GitRepo,
    ScriptedModel,
    answer,
    compile_sources,
    guide,
    needs_docker,
    needs_solc,
)

from slotwarden import cli
from slotwarden.ai import run
from slotwarden.ai.agent import SUBMIT
from slotwarden.ai.model import Usage
from slotwarden.ai.pricing import Budget
from slotwarden.ai.run import Material, Reviewer, run_review
from slotwarden.checks import ContractView
from slotwarden.config import Limits, Prices, load_config
from slotwarden.errors import BudgetError
from slotwarden.loader import SourceVersion, Workspace
from slotwarden.models import CheckStatus
from slotwarden.sandbox import LocalRunner
from slotwarden.soltree import SourceTree
from slotwarden.storage.layout import read_layout

OLD = """contract V {
    address owner;
    function sweep(address payable to) external {
        require(msg.sender == owner);
        to.transfer(address(this).balance);
    }
}
"""
NEW = OLD.replace("        require(msg.sender == owner);\n", "")
FINDING = {
    "rule": "permission-check-missing",
    "title": "Anyone can empty the contract with sweep",
    "severity": "critical",
    "version": "new",
    "path": "src/V.sol",
    "line": 6,
    "quote": "to.transfer(address(this).balance);",
    "impact": "Any account calls sweep with its own address and receives the whole balance.",
    "recommendation": "Put the check back.",
    "question": "Is sweep meant to be public?",
    "guide": guide("src/V.sol", 6, "V.sweep(address payable)"),
}
PRICES = Prices(input=1, cached_input=1, output=1)


def reviewer(*answers, notes=""):
    budget = Budget(2.0, PRICES)
    budget.charge(Usage(1000, 0, 0, 100))
    return Reviewer("fake-model", "api.example", ScriptedModel(*answers), budget, notes)


def submit(*findings):
    return answer((SUBMIT, {"findings": list(findings)}))


def options(repo, **more):
    return {
        "repo": repo,
        "old_ref": "v1",
        "new_ref": "v2",
        "contract": "src/V.sol:V",
        "proxy_kind": "transparent",
        **more,
    }


@pytest.fixture
def material(tmp_path):
    views, versions = [], []
    for name, source in (("old", OLD), ("new", NEW)):
        root = tmp_path / name
        unit = compile_sources(root, {"src/V.sol": source})
        views.append(ContractView(SourceTree(unit, root, name), "src/V.sol:V"))
        versions.append(SourceVersion(name, "0" * 40, root))
    layouts = tuple(read_layout(view.tree, "src/V.sol:V") for view in views)
    return Material(Workspace(tmp_path, *versions), *views, layouts, (), ())


@needs_solc
def test_a_review_records_how_it_was_made(material, tmp_path):
    ready = reviewer(submit(FINDING), notes="We only changed comments.")
    outcome = run_review(load_config(None, options(tmp_path)), ready, material)
    assert outcome.check.status is CheckStatus.COMPLETED
    assert outcome.findings[0].guide.question == "Is sweep meant to be public?"
    assert outcome.run.model == "fake-model"
    assert outcome.run.answered_by == ("fake",)
    assert [p.name for p in outcome.run.prompts] == ["auditor", "reminder", "task"]
    assert all(len(p.sha256) == 64 for p in outcome.run.prompts)
    assert outcome.run.cost_usd == pytest.approx(0.0011)
    task = ready.model.requests[0].messages[0].text
    assert "We only changed comments." in task
    assert "changed function V.sweep(address payable)" in task


@needs_solc
def test_failures_become_a_gap(material, tmp_path):
    config = load_config(None, options(tmp_path))
    stopped = run_review(config, reviewer(BudgetError("limit reached")), material)
    assert stopped.check.is_gap
    assert "limit reached" in stopped.check.detail
    broken = run_review(config, reviewer(RuntimeError("private detail")), material)
    assert broken.check.is_gap
    assert "RuntimeError" in broken.check.detail
    assert "private" not in broken.check.detail


def arguments(repo, *more):
    base = ["audit", "--repo", str(repo), "--old", "v1", "--new", "v2", "--memory", "2048"]
    return [*base, "--contract", "src/V.sol:V", "--proxy-kind", "transparent", *more]


def test_the_command_line_stops_early_without_a_key(tmp_path, monkeypatch, capsys):
    for name in ("DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    repo = tmp_path / "repo"
    assert cli.main(arguments(repo, "--ai")) == 1
    assert "set DEEPSEEK_API_KEY" in capsys.readouterr().err
    assert cli.main(arguments(repo, "--ai", "--ai-provider", "anthropic")) == 1
    assert "set ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_notes_are_checked(tmp_path, capsys):
    notes = tmp_path / "notes.md"
    notes.write_text("x" * 20_001)
    assert cli.main(arguments(tmp_path, "--ai-notes", str(notes))) == 1
    assert "together with --ai" in capsys.readouterr().err
    assert cli.main(arguments(tmp_path, "--ai", "--ai-notes", str(notes))) == 1
    assert "longer than" in capsys.readouterr().err
    assert cli.main(arguments(tmp_path, "--ai", "--ai-notes", str(tmp_path / "none"))) == 1
    assert "cannot read the notes" in capsys.readouterr().err


def test_missing_packages_are_explained(tmp_path, monkeypatch, capsys):
    for name in [n for n in sys.modules if n.startswith("slotwarden.ai")]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setitem(sys.modules, "langgraph.graph", None)
    assert cli.main(arguments(tmp_path, "--ai")) == 1
    assert "pip install 'slotwarden[ai]'" in capsys.readouterr().err


def test_the_ai_packages_are_not_loaded_without_the_option():
    code = (
        "import sys, slotwarden.cli, slotwarden.audit;"
        "print([m for m in sys.modules if m.startswith(('httpx', 'lang', 'slotwarden.ai'))])"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"


def test_keys_do_not_reach_local_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-very-secret")
    done = LocalRunner(tmp_path, Limits()).run(["env"], tmp_path)
    assert done.returncode == 0
    assert "sk-very-secret" not in done.stdout


@pytest.fixture
def upgrade(git_repo: GitRepo):
    git_repo.commit({"foundry.toml": "", "src/V.sol": HEADER + OLD}, tag="v1")
    git_repo.commit({"src/V.sol": HEADER + NEW}, tag="v2")
    return git_repo.path


@needs_docker
def test_the_whole_command_with_a_fake_model(upgrade, monkeypatch, capsys):
    monkeypatch.setattr(run, "create_reviewer", lambda config, notes: reviewer(submit(FINDING)))
    assert cli.main(arguments(upgrade, "--ai", "--format", "json")) == 10
    printed = capsys.readouterr()
    assert "source code of the audited project will be sent to api.example" in printed.err
    report = json.loads(printed.out)
    (finding,) = [f for f in report["findings"] if f["source"] == "ai review"]
    assert finding["severity"] == "critical"
    assert finding["evidence"] == "needs confirmation"
    assert not finding["guide"]["missing"]
    assert finding["guide"]["path"][0]["location"]["line"] == 6
    assert finding["guide"]["path"][0]["problem"] == ""
    assert finding["id"] in report["to_do"]
    assert report["ai"]["model"] == "fake-model"

    monkeypatch.setattr(
        run, "create_reviewer", lambda config, notes: reviewer(BudgetError("limit"))
    )
    assert cli.main(arguments(upgrade, "--ai")) == 10
    text = capsys.readouterr().out
    assert "| ai review | **failed** | incomplete: limit |" in text
    assert "Instead of ai review, check by hand:" in text
    assert "| storage layout | completed |" in text
    assert "## AI review" in text


@needs_docker
def test_without_the_option_nothing_changes(upgrade, monkeypatch, capsys):
    monkeypatch.setattr(run, "create_reviewer", lambda *_: pytest.fail("the model was used"))
    assert cli.main(arguments(upgrade, "--format", "json")) == 10
    report = json.loads(capsys.readouterr().out)
    assert "ai" not in report
    assert "ai review" not in {check["name"] for check in report["checks"]}
