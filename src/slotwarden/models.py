"""Findings and the audit report.

A finding separates how bad an issue would be (``severity``) from how sure SlotWarden is about it
(``evidence``). The verdict is always computed from both, and is never set by hand.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator


class Severity(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"

    @property
    def rank(self) -> int:
        """0 is the most severe."""
        return list(Severity).index(self)


class Evidence(StrEnum):
    PROVEN = "proven"
    """Follows directly from compiler output."""
    SUPPORTED = "supported"
    """Matches a known unsafe pattern in the code, or an external tool reports it."""
    NEEDS_CONFIRMATION = "needs confirmation"
    """Depends on intent or on facts that are not in the code."""


class Verdict(StrEnum):
    BLOCK = "block upgrade"
    NEEDS_CONFIRMATION = "needs human confirmation"
    NO_BLOCKING_ISSUE = "no blocking issue found"


AI_SOURCE = "ai review"


class CheckStatus(StrEnum):
    COMPLETED = "completed"
    SKIPPED = "skipped"
    FAILED = "failed"
    NOT_APPLICABLE = "not applicable"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Location(_Model):
    """Where an issue is. ``version`` is ``old`` or ``new``."""

    path: str
    line: int | None = Field(default=None, ge=1)
    contract: str | None = None
    version: str = Field(default="new", pattern="^(old|new)$")


class StorageChange(_Model):
    """One storage position before and after the upgrade."""

    slot: str
    """Decimal for ordinary storage, 0x-prefixed for namespaced storage."""
    offset: int = Field(ge=0, le=31)
    old: str | None
    new: str | None
    consequence: str


class Finding(_Model):
    rule: str = Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    title: str
    severity: Severity
    evidence: Evidence
    impact: str
    recommendation: str
    location: Location | None = None
    storage: tuple[StorageChange, ...] = ()
    source: str = "slotwarden"
    preexisting: bool = False
    """The old version has the same issue. This does not lower the severity."""

    @model_validator(mode="after")
    def _a_model_proves_nothing(self) -> Finding:
        if self.source == AI_SOURCE and self.evidence is not Evidence.NEEDS_CONFIRMATION:
            raise ValueError("a finding of a language model always needs confirmation")
        return self

    @computed_field  # type: ignore[prop-decorator]
    @property
    def id(self) -> str:
        """Stable across runs, and does not change when code only moves to another line."""
        where = self.location
        parts = [
            self.source,
            self.rule,
            self.title,
            (where.contract or where.path) if where else "",
            *(f"{c.slot}:{c.offset}:{c.old}:{c.new}" for c in self.storage),
        ]
        return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:12]

    @property
    def blocking(self) -> bool:
        return (
            self.severity in (Severity.CRITICAL, Severity.HIGH)
            and self.evidence is not Evidence.NEEDS_CONFIRMATION
        )

    @property
    def needs_confirmation(self) -> bool:
        return not self.blocking and self.severity.rank <= Severity.MEDIUM.rank


class CheckResult(_Model):
    """What one check did. A check that did not run is a gap, not a pass."""

    name: str
    status: CheckStatus
    detail: str = ""

    @property
    def is_gap(self) -> bool:
        return self.status in (CheckStatus.SKIPPED, CheckStatus.FAILED)


class VersionInfo(_Model):
    ref: str
    commit: str
    contract: str


class PromptInfo(_Model):
    name: str
    version: int
    sha256: str


class AiRun(_Model):
    """How the AI review was made. Two reviews are only comparable if this is the same."""

    provider: str
    model: str
    answered_by: tuple[str, ...]
    """Model names in the provider's answers."""
    prompts: tuple[PromptInfo, ...]
    steps: int
    input_tokens: int
    output_tokens: int
    cost_usd: float
    """Upper estimate from the list prices."""
    budget_usd: float
    not_shown_at_first: tuple[str, ...]
    """Related code that the model only saw if it asked for it."""


class Report(_Model):
    tool_version: str
    old: VersionInfo
    new: VersionInfo
    proxy_kind: str
    sandboxed: bool
    checks: tuple[CheckResult, ...]
    findings: tuple[Finding, ...] = ()
    warnings: tuple[str, ...] = ()
    ai: AiRun | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def verdict(self) -> Verdict:
        if any(finding.blocking for finding in self.findings):
            return Verdict.BLOCK
        unresolved = any(finding.needs_confirmation for finding in self.findings)
        if unresolved or not self.checks or any(check.is_gap for check in self.checks):
            return Verdict.NEEDS_CONFIRMATION
        return Verdict.NO_BLOCKING_ISSUE


def sort_findings(findings: Iterable[Finding]) -> tuple[Finding, ...]:
    """Drop exact repeats and put the most severe first."""
    unique = {finding.id: finding for finding in findings}
    evidence = list(Evidence)
    return tuple(
        sorted(
            unique.values(),
            key=lambda f: (f.severity.rank, evidence.index(f.evidence), f.source, f.rule, f.title),
        )
    )
