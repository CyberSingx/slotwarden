"""Build and find the analysis image."""

from __future__ import annotations

import hashlib
import re
import subprocess
from collections.abc import Iterable
from importlib import resources

from slotwarden.errors import SandboxError

_VERSION = re.compile(r"0\.\d{1,2}\.\d{1,2}")
_SOLC_LINE = re.compile(r'^ARG SOLC_VERSIONS="([^"]*)"$', re.MULTILINE)


def _dockerfile() -> str:
    return resources.files("slotwarden.sandbox").joinpath("Dockerfile").read_text(encoding="utf-8")


def default_image() -> str:
    """The tag follows the Dockerfile, so an outdated image is never reused silently."""
    digest = hashlib.sha256(_dockerfile().encode()).hexdigest()[:12]
    return f"slotwarden-sandbox:{digest}"


def default_solc_versions() -> list[str]:
    match = _SOLC_LINE.search(_dockerfile())
    return match.group(1).split() if match else []


def _docker(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(  # noqa: S603
            ["docker", *args],  # noqa: S607
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise SandboxError(f"docker is not installed: {exc}") from exc


def require_image(image: str) -> None:
    if _docker("version", "--format", "{{.Server.Version}}").returncode != 0:
        raise SandboxError("docker is not running; start it, or accept the risk of --unsafe-local")
    if _docker("image", "inspect", image).returncode != 0:
        raise SandboxError(f"sandbox image {image} not found; run 'slotwarden prepare' first")


def build_image(extra_solc: Iterable[str] = ()) -> str:
    """Download everything the audits need. This is the only step that uses the network."""
    versions = default_solc_versions()
    for version in extra_solc:
        if not _VERSION.fullmatch(version):
            raise SandboxError(f"invalid solc version: {version!r}")
        if version not in versions:
            versions.append(version)
    image = default_image()
    argument = f"SOLC_VERSIONS={' '.join(versions)}"
    done = _docker("build", "--tag", image, "--build-arg", argument, "-", stdin=_dockerfile())
    if done.returncode != 0:
        raise SandboxError(f"cannot build the sandbox image:\n{done.stderr[-4000:]}")
    return image
