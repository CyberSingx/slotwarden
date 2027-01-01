"""Write a report as Markdown or JSON."""

from __future__ import annotations

import re

from slotwarden.models import (
    AI_SOURCE,
    AiRun,
    CheckStatus,
    Finding,
    Location,
    Report,
    ReviewGuide,
    Severity,
    Verdict,
)

EXIT_CODES = {
    Verdict.NO_BLOCKING_ISSUE: 0,
    Verdict.NEEDS_CONFIRMATION: 10,
    Verdict.BLOCK: 20,
}
_MARKDOWN = re.compile(r"([\\`*_\[\]<>|#~!])")
_MEANING = {
    Verdict.BLOCK: "At least one serious problem is proven or well supported.",
    Verdict.NEEDS_CONFIRMATION: "Someone has to look at the open points below.",
    Verdict.NO_BLOCKING_ISSUE: "The checks that ran found nothing serious. "
    "This does not prove that the upgrade is correct.",
}


def _text(value: object) -> str:
    """Names and messages come from untrusted code, so they must not format or link anything."""
    flat = "".join(c if c.isprintable() else " " for c in str(value))
    return _MARKDOWN.sub(r"\\\1", " ".join(flat.split()))


def _code(value: object) -> str:
    flat = "".join(c if c.isprintable() else " " for c in str(value))
    return "`" + flat.replace("`", "'").replace("|", "\\|") + "`"


def _place(location: Location) -> str:
    line = f":{location.line}" if location.line else ""
    suffix = " (old version)" if location.version == "old" else ""
    return f"{_code(location.path + line)}{suffix}"


_INTENDED = {
    "yes": "yes. That does not make it safe",
    "no": "no, they say something else",
    "not mentioned": "they do not mention it",
}


def _problem(text: str) -> str:
    return f" **Not found in the code: {_text(text)}.**" if text else ""


def _claims(guide: ReviewGuide) -> list[str]:
    """What the model says about how the harm comes about."""
    failure = guide.kind == "failure"
    lines = []
    if guide.actor:
        lines.append(f"- **{'Who is harmed' if failure else 'Attacker'}:** {_text(guide.actor)}")
    if guide.rights:
        lines.append(f"- **Rights needed:** {_text(guide.rights)}")
    if guide.preconditions:
        lines.append("- **Preconditions:**")
        for item in guide.preconditions:
            basis = "shown in the code" if item.shown else "**assumption, check it**"
            place = f", {_place(item.location)}" if item.location else ""
            lines.append(f"  - {_text(item.text)} ({basis}{place}){_problem(item.problem)}")
        if not any(item.shown for item in guide.preconditions):
            lines.append("  - Nothing here is shown in the code. Check the assumptions first.")
    elif "the preconditions" not in guide.missing:
        lines.append("- **Preconditions:** none")
    if guide.path:
        lines += ["", f"**{'Failure path' if failure else 'Attack path'}**", ""]
        for number, step in enumerate(guide.path, 1):
            call = f" calls {_code(step.function)}" if step.function else ""
            place = f" ({_place(step.location)})" if step.location else ""
            lines.append(
                f"{number}. {_text(step.actor) or 'Somebody'}{call}: "
                f"{_text(step.action) or 'not described'}{place}{_problem(step.problem)}"
            )
        lines.append("")
    if guide.result:
        lines.append(f"- **Result:** {_text(guide.result)}")
    if guide.intended:
        lines.append(f"- **Described in the developers' notes:** {_INTENDED[guide.intended]}")
    return lines


def _guide(finding: Finding) -> list[str]:
    guide = finding.guide
    if guide is None or finding.severity is Severity.INFO:
        return []
    lines = ["", "#### How to check this", ""]
    checks, refuted_if = guide.checks, guide.refuted_if
    if finding.source == AI_SOURCE:
        lines += [
            "A language model wrote this. A program only checked that the places and functions "
            "exist, not that the steps are true. Try to prove it wrong.",
            "",
            *_claims(guide),
        ]
        # The other texts are SlotWarden's own.
        checks, refuted_if = tuple(map(_text, checks)), _text(refuted_if)
    if guide.question:
        lines.append(f"- **Question to answer:** {_text(guide.question)}")
    if checks:
        lines += ["- **To do:**", *(f"  - [ ] {check}" for check in checks)]
    if refuted_if:
        lines.append(f"- **The finding is wrong if:** {refuted_if}")
    if guide.missing:
        lines.append(f"- **The model did not say:** {_text(', '.join(guide.missing))}")
    return lines


def _to_do(report: Report, numbers: dict[str, int]) -> list[str]:
    findings = {finding.id: finding for finding in report.findings}
    lines = []
    for key in report.to_do:
        finding = findings[key]
        what = "fix" if finding.blocking else "check"
        place = f", {_place(finding.location)}" if finding.location else ""
        lines.append(
            f"- [ ] **{finding.severity.value}**, {what} finding {numbers[key]}: "
            f"{_text(finding.title)}{place}"
        )
    for check in report.checks:
        if check.is_gap:
            lines.append(f"- [ ] **{check.status.value}**, make up for: {_text(check.name)}")
    return ["## To do", "", *lines, ""] if lines else []


def _finding(number: int, finding: Finding) -> list[str]:
    lines = [
        f"### {number}. {_text(finding.title)}",
        "",
        f"- **Severity:** {finding.severity.value}",
        f"- **Evidence:** {finding.evidence.value}",
    ]
    if finding.location:
        lines.append(f"- **Location:** {_place(finding.location)}")
    lines += [
        f"- **Rule:** {_code(finding.rule)} ({_text(finding.source)}, id {_code(finding.id)})",
        f"- **Impact:** {_text(finding.impact)}",
        f"- **Recommendation:** {_text(finding.recommendation)}",
    ]
    if finding.preexisting:
        lines.append("- **Note:** the old version has the same issue.")
    if finding.storage:
        lines += [
            "",
            "| Slot | Offset | Old | New | Consequence |",
            "| --- | --- | --- | --- | --- |",
        ]
        for row in finding.storage:
            old = _code(row.old) if row.old else "nothing"
            new = _code(row.new) if row.new else "nothing"
            consequence = _text(row.consequence)
            lines.append(f"| {_code(row.slot)} | {row.offset} | {old} | {new} | {consequence} |")
    return [*lines, *_guide(finding), ""]


def _ai(run: AiRun) -> list[str]:
    prompts = ", ".join(f"{p.name} v{p.version} ({p.sha256[:12]})" for p in run.prompts)
    lines = [
        "## AI review",
        "",
        "Findings with the source `ai review` are claims of a language model. They always need "
        "confirmation and never block an upgrade on their own. How many problems it finds in real "
        "projects, and how often it is wrong there, has not been measured.",
        "",
        f"- **Model:** {_code(run.model)} from {_text(run.provider)}, "
        f"answered by {', '.join(map(_code, run.answered_by)) or 'nobody'}",
        f"- **Prompts:** {_text(prompts)}",
        f"- **Effort:** {run.steps} steps, {run.input_tokens} input and {run.output_tokens} "
        "output tokens",
        f"- **Cost:** at most {run.cost_usd:.4f} USD of {run.budget_usd:.2f} USD allowed",
    ]
    if run.not_shown_at_first:
        names = ", ".join(map(_code, run.not_shown_at_first))
        lines.append(f"- **Too long for the first message, read only on request:** {names}")
    return [*lines, ""]


def to_markdown(report: Report) -> str:
    main = [f for f in report.findings if f.severity is not Severity.INFO]
    notes = [f for f in report.findings if f.severity is Severity.INFO]
    numbers = {finding.id: number for number, finding in enumerate((*main, *notes), 1)}
    lines = [
        "# SlotWarden report",
        "",
        f"**Verdict: {report.verdict.value}.** {_MEANING[report.verdict]}",
        "",
        "| | Old | New |",
        "| --- | --- | --- |",
        f"| Ref | {_code(report.old.ref)} | {_code(report.new.ref)} |",
        f"| Commit | {_code(report.old.commit)} | {_code(report.new.commit)} |",
        f"| Contract | {_code(report.old.contract)} | {_code(report.new.contract)} |",
        "",
        f"Proxy: {report.proxy_kind}. SlotWarden {report.tool_version}.",
        "",
        *_to_do(report, numbers),
        "## Checks",
        "",
        "| Check | Status | Detail |",
        "| --- | --- | --- |",
    ]
    for check in report.checks:
        status = f"**{check.status.value}**" if check.is_gap else check.status.value
        lines.append(f"| {_text(check.name)} | {status} | {_text(check.detail)} |")
    gaps = [c for c in report.checks if c.status in (CheckStatus.FAILED, CheckStatus.SKIPPED)]
    if gaps:
        lines += ["", "Checks in bold did not run, so their problems would not show up here."]
        for check in gaps:
            if check.by_hand:
                lines += ["", f"Instead of {_text(check.name)}, check by hand:", ""]
                # Fixed texts of SlotWarden, so nothing to escape.
                lines += [f"- [ ] {advice}" for advice in check.by_hand]
    lines.append("")
    lines += ["## Findings", ""]
    if not main:
        lines += ["None.", ""]
    for number, finding in enumerate(main, 1):
        lines += _finding(number, finding)
    if notes:
        lines += ["## Notes", ""]
        for number, finding in enumerate(notes, len(main) + 1):
            lines += _finding(number, finding)
    if report.ai:
        lines += _ai(report.ai)
    if report.warnings:
        lines += ["## Warnings", "", *(f"- {_text(w)}" for w in report.warnings), ""]
    return "\n".join(lines)


def to_json(report: Report) -> str:
    unused = {"ai"} if report.ai is None else None
    return report.model_dump_json(indent=2, exclude=unused) + "\n"
