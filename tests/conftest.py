from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from slotwarden.errors import SandboxError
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
