"""Run configuration.

A configuration file is only read when it is named with ``--config``. SlotWarden never picks one
up from the audited repository, because that repository is untrusted input.
"""

from __future__ import annotations

import re
import tomllib
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError

from slotwarden.errors import ConfigError

_IDENTIFIER = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")


class ProxyKind(StrEnum):
    TRANSPARENT = "transparent"
    UUPS = "uups"


def relative_path(value: str) -> str:
    """Accept only a plain path that stays inside the repository."""
    path = PurePosixPath(value)
    unsafe = path.is_absolute() or ".." in path.parts or value.startswith("-")
    if not value or unsafe or not value.isprintable():
        raise ValueError(f"not a safe relative path: {value!r}")
    return str(path)


def qualified_name(value: str) -> str:
    """Validate ``path/File.sol:Contract``."""
    source, separator, name = value.rpartition(":")
    if not separator or not source.endswith(".sol") or not _IDENTIFIER.fullmatch(name):
        raise ValueError(f"expected 'path/File.sol:Contract', got {value!r}")
    return f"{relative_path(source)}:{name}"


QualifiedName = Annotated[str, AfterValidator(qualified_name)]
RelativePath = Annotated[str, AfterValidator(relative_path)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Limits(_Model):
    """Resource limits for each external process."""

    timeout_seconds: int = Field(default=300, ge=1, le=7200)
    memory_mb: int = Field(default=4096, ge=256)
    cpus: float = Field(default=2.0, gt=0)


class Tools(_Model):
    """External analysers. A disabled one is reported as a gap in coverage."""

    openzeppelin: bool = True
    slither: bool = True


class AuditConfig(_Model):
    repo: Path
    old_ref: str = Field(min_length=1)
    new_ref: str = Field(min_length=1)
    contract: QualifiedName
    new_contract: QualifiedName | None = None
    proxy_kind: ProxyKind
    proxy_contract: QualifiedName | None = None
    deps_dirs: tuple[RelativePath, ...] = ()
    image: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._/:@-]*$")
    limits: Limits = Limits()
    tools: Tools = Tools()

    @property
    def target_contract(self) -> str:
        """The contract to audit in the new version."""
        return self.new_contract or self.contract


def load_config(path: Path | None, overrides: dict[str, Any]) -> AuditConfig:
    """Merge a TOML file with command line values. Command line values win."""
    data: dict[str, Any] = {}
    if path is not None:
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"cannot read {path}: {exc}") from exc
        if "unsafe_local" in data:
            raise ConfigError("unsafe_local cannot be set in a file; pass --unsafe-local")
        if isinstance(data.get("repo"), str):
            data["repo"] = path.parent / data["repo"]
    for key, value in overrides.items():
        if value is None:
            continue
        section, _, field = key.partition(".")
        if not field:
            data[key] = value
            continue
        table = data.setdefault(section, {})
        if not isinstance(table, dict):
            raise ConfigError(f"{section} must be a table")
        table[field] = value
    try:
        return AuditConfig.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'config'}: {e['msg']}" for e in exc.errors()
        )
        raise ConfigError(f"invalid configuration: {problems}") from exc
