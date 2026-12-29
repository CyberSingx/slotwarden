"""Write a report as Markdown or JSON."""

from __future__ import annotations

import re

from slotwarden.models import CheckStatus, Finding, Location, Report, Severity, Verdict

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
    return [*lines, ""]


def to_markdown(report: Report) -> str:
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
    lines.append("")
    main = [f for f in report.findings if f.severity is not Severity.INFO]
    notes = [f for f in report.findings if f.severity is Severity.INFO]
    lines += ["## Findings", ""]
    if not main:
        lines += ["None.", ""]
    for number, finding in enumerate(main, 1):
        lines += _finding(number, finding)
    if notes:
        lines += ["## Notes", ""]
        for number, finding in enumerate(notes, len(main) + 1):
            lines += _finding(number, finding)
    if report.warnings:
        lines += ["## Warnings", "", *(f"- {_text(w)}" for w in report.warnings), ""]
    return "\n".join(lines)


def to_json(report: Report) -> str:
    return report.model_dump_json(indent=2) + "\n"
