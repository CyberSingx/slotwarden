"""Run external tools on untrusted source code.

``DockerRunner`` is the default: no network, no capabilities, read-only root file system, limited
memory, processes and time, and only the temporary workspace mounted. ``LocalRunner`` has none of
that isolation and is only used with ``--unsafe-local``.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import uuid
from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from slotwarden.config import Limits
from slotwarden.errors import SandboxError

MAX_OUTPUT_BYTES = 256 * 1024 * 1024
OUT_OF_MEMORY = 137
_CONTAINER_WORKSPACE = "/work"


@dataclass(frozen=True)
class Result:
    returncode: int
    stdout: str
    stderr: str


class Runner(ABC):
    sandboxed: bool

    def __init__(self, workspace: Path, limits: Limits) -> None:
        self.workspace = workspace.resolve()
        self.limits = limits

    @abstractmethod
    def path(self, host_path: Path) -> str:
        """Translate a path in the workspace to the path the tool sees."""

    @abstractmethod
    def has(self, tool: str) -> bool:
        """Whether an executable is available where tools run."""

    @abstractmethod
    def run(
        self, command: Sequence[str], cwd: Path, env: Mapping[str, str] | None = None
    ) -> Result:
        """Run a command and wait for it."""


def _read(stream: IO[bytes]) -> str:
    if stream.seek(0, os.SEEK_END) > MAX_OUTPUT_BYTES:
        raise SandboxError("a tool produced too much output")
    stream.seek(0)
    return stream.read().decode(errors="replace")


def _stop(process: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def _execute(
    command: Sequence[str], timeout: int, env: Mapping[str, str], cwd: Path | None = None
) -> Result:
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            process = subprocess.Popen(  # noqa: S603
                list(command),
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                cwd=cwd,
                env=dict(env),
                start_new_session=True,
            )
        except OSError as exc:
            raise SandboxError(f"cannot run {command[0]}: {exc}") from exc
        try:
            code = process.wait(timeout=timeout)
        except BaseException as exc:
            _stop(process)
            if isinstance(exc, subprocess.TimeoutExpired):
                raise SandboxError(f"stopped after {timeout} seconds") from exc
            raise
        return Result(code, _read(out), _read(err))


class DockerRunner(Runner):
    sandboxed = True

    def __init__(self, workspace: Path, limits: Limits, image: str) -> None:
        super().__init__(workspace, limits)
        self.image = image

    def path(self, host_path: Path) -> str:
        relative = host_path.resolve().relative_to(self.workspace)
        return str(Path(_CONTAINER_WORKSPACE) / relative)

    def has(self, tool: str) -> bool:
        return self.run(["which", tool], self.workspace).returncode == 0

    def command(
        self, name: str, command: Sequence[str], cwd: Path, env: Mapping[str, str]
    ) -> list[str]:
        memory = f"{self.limits.memory_mb}m"
        options = [
            f"--name={name}",
            "--rm",
            "--pull=never",
            "--network=none",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--read-only",
            "--tmpfs=/tmp:rw,noexec,nosuid,size=512m",
            f"--memory={memory}",
            f"--memory-swap={memory}",
            f"--cpus={self.limits.cpus}",
            "--pids-limit=512",
            f"--user={os.getuid()}:{os.getgid()}",
            f"--mount=type=bind,source={self.workspace},target={_CONTAINER_WORKSPACE}",
            f"--workdir={self.path(cwd)}",
            *(f"--env={key}={value}" for key, value in env.items()),
        ]
        return ["docker", "run", *options, self.image, *command]

    def run(
        self, command: Sequence[str], cwd: Path, env: Mapping[str, str] | None = None
    ) -> Result:
        name = f"slotwarden-{uuid.uuid4().hex[:12]}"
        try:
            result = _execute(
                self.command(name, command, cwd, env or {}),
                self.limits.timeout_seconds,
                os.environ,
            )
        except BaseException:
            # Stopping the docker client does not stop the container.
            subprocess.run(  # noqa: S603
                ["docker", "rm", "--force", name],  # noqa: S607
                capture_output=True,
                check=False,
            )
            raise
        if result.returncode == 125:
            raise SandboxError(f"docker could not start the sandbox: {result.stderr.strip()}")
        if result.returncode == OUT_OF_MEMORY:
            raise SandboxError(f"killed, probably over the {self.limits.memory_mb} MB limit")
        return result


class LocalRunner(Runner):
    """Runs tools directly on this machine, with only the time limit enforced."""

    sandboxed = False
    _KEEP = ("PATH", "HOME", "LANG", "TMPDIR", "XDG_DATA_HOME", "NODE_PATH")

    def path(self, host_path: Path) -> str:
        return str(host_path)

    def has(self, tool: str) -> bool:
        return shutil.which(tool) is not None

    def run(
        self, command: Sequence[str], cwd: Path, env: Mapping[str, str] | None = None
    ) -> Result:
        # Tokens and keys in the caller's environment must not reach the tools.
        clean = {key: os.environ[key] for key in self._KEEP if key in os.environ}
        return _execute(command, self.limits.timeout_seconds, {**clean, **(env or {})}, cwd)
