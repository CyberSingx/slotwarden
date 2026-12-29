import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from conftest import needs_docker

from slotwarden.config import Limits
from slotwarden.errors import SandboxError
from slotwarden.sandbox import DockerRunner, LocalRunner, image


def docker(tmp_path: Path, **limits) -> DockerRunner:
    return DockerRunner(tmp_path, Limits(**limits), image.default_image())


def test_docker_command_is_locked_down(tmp_path):
    runner = docker(tmp_path, memory_mb=512)
    command = runner.command("n", ["forge", "--version"], tmp_path / "old", {"A": "b"})
    for option in (
        "--network=none",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--read-only",
        "--pull=never",
        "--memory=512m",
        "--memory-swap=512m",
        "--workdir=/work/old",
        "--env=A=b",
    ):
        assert option in command
    assert sum(part.startswith("--mount") for part in command) == 1
    assert command[-3:] == [runner.image, "forge", "--version"]


def test_docker_runner_refuses_paths_outside_the_workspace(tmp_path):
    with pytest.raises(ValueError):
        docker(tmp_path / "a").path(tmp_path / "b")


def test_local_runner_hides_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", "secret")
    code = "import os; print(sorted(os.environ))"
    result = LocalRunner(tmp_path, Limits()).run([sys.executable, "-c", code], tmp_path)
    assert result.returncode == 0
    assert "GH_TOKEN" not in result.stdout


def test_local_timeout_kills_the_whole_process_group(tmp_path):
    runner = LocalRunner(tmp_path, Limits(timeout_seconds=1))
    with pytest.raises(SandboxError, match="1 seconds"):
        runner.run(["sh", "-c", "sleep 30 & echo $! > pid; wait"], tmp_path)
    child = int((tmp_path / "pid").read_text())
    done = subprocess.run(["ps", "-o", "stat=", "-p", str(child)], capture_output=True, text=True)
    assert done.stdout.strip() in ("", "Z")


def test_missing_tool_is_a_clean_error(tmp_path):
    runner = LocalRunner(tmp_path, Limits())
    assert not runner.has("no-such-tool")
    with pytest.raises(SandboxError, match="cannot run"):
        runner.run(["no-such-tool"], tmp_path)


def test_image_tag_follows_the_dockerfile(monkeypatch):
    before = image.default_image()
    monkeypatch.setattr(image, "_dockerfile", lambda: "FROM scratch")
    assert image.default_image() != before


def test_solc_versions(monkeypatch):
    assert "0.8.30" in image.default_solc_versions()
    calls = []

    def fake(*args, stdin=None):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(image, "_docker", fake)
    image.build_image(["0.8.19", "0.8.30"])
    versions = next(a for a in calls[0] if a.startswith("SOLC_VERSIONS=")).split("=")[1].split()
    assert versions.count("0.8.30") == 1
    assert versions[-1] == "0.8.19"
    with pytest.raises(SandboxError):
        image.build_image(["0.8.19; id"])


def test_missing_image_and_stopped_daemon(monkeypatch):
    codes = iter([1, 0, 1])
    monkeypatch.setattr(
        image, "_docker", lambda *a: subprocess.CompletedProcess(a, next(codes), "", "")
    )
    with pytest.raises(SandboxError, match="not running"):
        image.require_image("x")
    with pytest.raises(SandboxError, match="slotwarden prepare"):
        image.require_image("x")


@needs_docker
def test_sandbox_has_no_network_and_a_read_only_root(tmp_path):
    runner = docker(tmp_path)
    code = (
        "import socket, pathlib\n"
        "for action in (lambda: socket.create_connection(('1.1.1.1', 443), 3),\n"
        "               lambda: pathlib.Path('/opt/x').write_text('x')):\n"
        "    try: action(); print('allowed')\n"
        "    except OSError: print('blocked')\n"
        "pathlib.Path('made').write_text('x')\n"
    )
    result = runner.run(["python3", "-c", code], tmp_path)
    assert result.stdout.split() == ["blocked", "blocked"], result.stderr
    assert (tmp_path / "made").stat().st_uid == os.getuid()
    assert runner.has("forge")
    assert not runner.has("no-such-tool")


@needs_docker
def test_sandbox_timeout_removes_the_container(tmp_path, monkeypatch):
    # Other runs on this machine may have containers too, so look for this one only.
    number = uuid.uuid4()
    monkeypatch.setattr(uuid, "uuid4", lambda: number)
    with pytest.raises(SandboxError, match="seconds"):
        docker(tmp_path, timeout_seconds=2).run(["sleep", "60"], tmp_path)
    name = f"name=slotwarden-{number.hex[:12]}"
    listing = subprocess.run(
        ["docker", "ps", "-a", "--filter", name, "--format", "{{.Names}} {{.Status}}"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert listing.stdout == ""


@needs_docker
def test_sandbox_memory_limit(tmp_path):
    with pytest.raises(SandboxError, match="256 MB"):
        docker(tmp_path, memory_mb=256).run(["python3", "-c", "'x' * 10**9"], tmp_path)
