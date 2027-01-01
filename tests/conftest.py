from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from slotwarden.ai.model import AssistantMessage, Completion, Stop, ToolCall, Usage
from slotwarden.config import Limits
from slotwarden.errors import SandboxError
from slotwarden.foundry import CompilationUnit, build_project
from slotwarden.loader import SourceVersion, Workspace
from slotwarden.sandbox import DockerRunner
from slotwarden.sandbox.image import default_image, require_image


def _docker_problem() -> str:
    try:
        require_image(default_image())
    except SandboxError as exc:
        return str(exc)
    return ""


_problem = _docker_problem()


def needs_docker(test):
    """Skip visibly without docker. CI sets SLOTWARDEN_REQUIRE_DOCKER so that it fails instead."""
    skip = bool(_problem) and not os.environ.get("SLOTWARDEN_REQUIRE_DOCKER")
    return pytest.mark.docker(pytest.mark.skipif(skip, reason=_problem)(test))


def _find_solc() -> str | None:
    """Tests that only need compiler output use a local solc, because docker is slower."""
    named = os.environ.get("SLOTWARDEN_TEST_SOLC") or shutil.which("solc")
    if named:
        return named
    folders = [
        Path.home() / ".svm",
        Path.home() / ".local/share/svm",
        Path.home() / "Library/Application Support/svm",
    ]
    found = [p for f in folders for p in f.glob("0.8.*/solc-0.8.*") if p.is_file()]
    found.sort(key=lambda p: [int(n) for n in re.findall(r"\d+", p.name)])
    return str(found[-1]) if found and found[-1].name >= "solc-0.8.28" else None


SOLC = _find_solc()


def needs_solc(test):
    skip = SOLC is None and not os.environ.get("SLOTWARDEN_REQUIRE_SOLC")
    reason = "no local solc 0.8.28 or newer; set SLOTWARDEN_TEST_SOLC"
    return pytest.mark.solc(pytest.mark.skipif(skip, reason=reason)(test))


def compile_sources(root: Path, sources: dict[str, str]) -> CompilationUnit:
    assert SOLC is not None
    header = "// SPDX-License-Identifier: MIT\npragma solidity ^0.8.20;\n"
    full = {name: {"content": header + text} for name, text in sources.items()}
    for name, source in full.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source["content"])
    request = {
        "language": "Solidity",
        "sources": full,
        "settings": {"outputSelection": {"*": {"": ["ast"], "*": ["abi", "storageLayout"]}}},
    }
    done = subprocess.run(
        [SOLC, "--standard-json"], input=json.dumps(request), capture_output=True, text=True
    )
    output = json.loads(done.stdout)
    errors = [e["formattedMessage"] for e in output.get("errors", []) if e["severity"] == "error"]
    assert not errors, "\n".join(errors)
    return CompilationUnit("local", output["contracts"], output["sources"])


HEADER = "// SPDX-License-Identifier: MIT\npragma solidity ^0.8.20;\n"


def build_workspace(root: Path, old: str, new: str) -> tuple[Workspace, DockerRunner]:
    """Compile two one-file projects in the sandbox."""
    root = root.resolve()
    runner = DockerRunner(root, Limits(memory_mb=2048), default_image())
    versions = []
    for name, source in (("old", old), ("new", new)):
        folder = root / name
        (folder / "src").mkdir(parents=True)
        (folder / "foundry.toml").write_text("")
        (folder / "src/V.sol").write_text(HEADER + source)
        build_project(runner, folder)
        versions.append(SourceVersion(name, "0" * 40, folder))
    return Workspace(root, *versions), runner


class GitRepo:
    """Small helper around a throwaway repository."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.mkdir(parents=True)
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> str:
        env = {
            **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
        }
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        command = ["git", *identity, "-c", "protocol.file.allow=always", *args]
        done = subprocess.run(command, cwd=self.path, env=env, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def commit(self, files: dict[str, str], tag: str | None = None) -> str:
        for name, text in files.items():
            target = self.path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "change")
        if tag:
            self.git("tag", tag)
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def git_repo(tmp_path: Path) -> GitRepo:
    return GitRepo(tmp_path / "repo")


def guide(path, line, function):
    """A complete review guide, as a model should give it."""
    place = {"version": "new", "path": path, "line": line}
    return {
        "kind": "attack",
        "actor": "Any account",
        "rights": "none",
        "preconditions": [
            {"text": "The function has no check of the caller.", "basis": "code", **place},
            {"text": "The contract holds assets.", "basis": "assumption"},
        ],
        "path": [
            {
                "actor": "attacker",
                "function": function,
                "action": "passes its own address, which the contract accepts",
                **place,
            }
        ],
        "result": "The attacker has the assets, and the contract has none.",
        "how_to_check": ["Call the function as a stranger in a test.", "Read the balance."],
        "refuted_if": "The call of a stranger reverts.",
        "intended": "not mentioned",
    }


def answer(*calls, text="", stop=None, model="fake"):
    """What a model says: ``("tool", {...})`` for each call."""
    listed = tuple(ToolCall(f"c{n}", name, args) for n, (name, args) in enumerate(calls))
    stop = stop or (Stop.TOOLS if listed else Stop.END)
    return Completion(AssistantMessage(text, listed), stop, Usage(100, 0, 0, 10), model)


class ScriptedModel:
    """Gives the prepared answers in order and keeps the requests."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def complete(self, request):
        self.requests.append(request)
        item = self.answers.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
