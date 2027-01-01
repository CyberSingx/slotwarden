"""Write the first message to the model."""

from __future__ import annotations

from collections.abc import Iterable

from slotwarden.ai.context import Context, Fence
from slotwarden.ai.prompts import Prompt
from slotwarden.config import AuditConfig
from slotwarden.models import CheckResult, Finding

_MAX_RESULTS = 60


def _results(checks: Iterable[CheckResult], findings: Iterable[Finding]) -> str:
    lines = [f"- {c.name}: {c.status.value}" for c in checks]
    found = list(findings)
    for finding in found[:_MAX_RESULTS]:
        lines.append(f"- {finding.severity.value}, {finding.evidence.value}: {finding.title}")
    if len(found) > _MAX_RESULTS:
        lines.append(f"- and {len(found) - _MAX_RESULTS} more findings")
    return "\n".join(lines)


def write_task(
    prompt: Prompt,
    config: AuditConfig,
    context: Context,
    checks: Iterable[CheckResult],
    findings: Iterable[Finding],
    notes: str,
    fence: Fence,
) -> str:
    return prompt.render(
        old_contract=config.contract,
        new_contract=config.target_contract,
        proxy_kind=config.proxy_kind.value,
        steps=str(config.ai.max_steps),
        # Titles contain names from the audited code.
        checks=fence.wrap(_results(checks, findings)),
        notes=fence.wrap(notes) if notes.strip() else "None were given.",
        facts=context.facts,
        code=context.code,
        left_out=context.left_out,
    )
