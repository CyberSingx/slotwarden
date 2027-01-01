"""Run configuration.

A configuration file is only read when it is named with ``--config``. SlotWarden never picks one
up from the audited repository, because that repository is untrusted input.
"""

from __future__ import annotations

import re
import tomllib
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError, model_validator

from slotwarden.errors import ConfigError

_IDENTIFIER = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")


class ProxyKind(StrEnum):
    TRANSPARENT = "transparent"
    UUPS = "uups"


class Provider(StrEnum):
    DEEPSEEK = "deepseek"
    ANTHROPIC = "anthropic"
    OPENAI = "openai"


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


def api_url(value: str) -> str:
    """The API key and the audited code go to this address, so it must be encrypted or local."""
    url = urlsplit(value)
    local = url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")
    if not url.hostname or url.username or url.query or not (url.scheme == "https" or local):
        raise ValueError("expected an https address without credentials or query")
    return value.rstrip("/")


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


class Prices(_Model):
    """US dollars per million tokens."""

    input: float = Field(ge=0, allow_inf_nan=False)
    cached_input: float = Field(ge=0, allow_inf_nan=False)
    output: float = Field(gt=0, allow_inf_nan=False)
    cache_write: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    """Only some providers charge extra for this. Defaults to ``input``."""


class Ai(_Model):
    """The language model. Whether it is used at all is decided on the command line only."""

    provider: Provider = Provider.DEEPSEEK
    model: str | None = Field(default=None, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
    base_url: Annotated[str, AfterValidator(api_url)] | None = None
    effort: Literal["low", "medium", "high", "max"] = "high"
    max_output_tokens: int = Field(default=32_000, ge=1024, le=128_000)
    timeout_seconds: int = Field(default=600, ge=1, le=3600)
    """For one call, including the time the model spends thinking."""
    budget_usd: float = Field(default=2.0, gt=0, le=1000)
    """Hard limit for one audit."""
    context_tokens: int = Field(default=40_000, ge=1000, le=500_000)
    """How much code the first message may hold. The model can read the rest with its tools."""
    max_steps: int = Field(default=30, ge=2, le=200)
    """How often the model may answer before it has to submit its review."""
    prices: Prices | None = None
    """Needed for a model whose prices SlotWarden does not know."""

    @model_validator(mode="after")
    def _check_effort(self) -> Ai:
        if self.provider is Provider.DEEPSEEK and self.effort == "medium":
            raise ValueError("DeepSeek has the effort levels low, high and max")
        return self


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
    ai: Ai = Ai()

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
