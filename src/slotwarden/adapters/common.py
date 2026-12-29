from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from slotwarden.errors import SandboxError
from slotwarden.models import CheckResult, CheckStatus, Finding


@dataclass(frozen=True)
class AdapterResult:
    check: CheckResult
    findings: tuple[Finding, ...] = ()


def failed(name: str, reason: str) -> AdapterResult:
    detail = " ".join(reason.split())[-600:] or "no output"
    return AdapterResult(CheckResult(name=name, status=CheckStatus.FAILED, detail=detail))


def skipped(name: str, reason: str) -> AdapterResult:
    return AdapterResult(CheckResult(name=name, status=CheckStatus.SKIPPED, detail=reason))


def parse_object(text: str) -> dict[str, Any]:
    """Tool output is untrusted, so anything but a JSON object is an error."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise SandboxError(f"unreadable output: {exc}") from exc
    if not isinstance(data, dict):
        raise SandboxError("unreadable output: not an object")
    return data
