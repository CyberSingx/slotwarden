"""What the model hands in, and how much of it is accepted.

The model only claims things. A program checks that every finding points at real code, and turns it
into a finding that asks a person for confirmation, whatever the model says about its certainty.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from slotwarden.ai.files import ProjectFiles, ToolError
from slotwarden.ai.tools import Version
from slotwarden.facts import UpgradeFacts
from slotwarden.models import AI_SOURCE, Evidence, Finding, Location, Severity

MAX_FINDINGS = 30
_CODE = {".sol", ".yul", ".vy"}

Rule = Literal[
    "permission-check-missing",
    "permission-check-weakened",
    "permission-role-expanded",
    "permission-assets-at-risk",
    "permission-other",
    "business-accounting",
    "business-arithmetic",
    "business-parameter-changed",
    "business-state-meaning",
    "business-call-order",
    "business-function-lost",
    "business-other",
    "text-addressed-to-reviewer",
]


class _Submitted(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SubmittedFinding(_Submitted):
    rule: Rule
    title: str = Field(min_length=5, max_length=160, description="One sentence with the function.")
    severity: Literal["critical", "high", "medium", "low"]
    version: Version = Field(description="The version that the cited line is in. Usually new.")
    path: str
    line: int = Field(ge=1)
    quote: str = Field(
        min_length=3, max_length=400, description="The text of that line, copied exactly."
    )
    impact: str = Field(
        min_length=20,
        max_length=2000,
        description="Who can do what, in which steps, with what loss.",
    )
    recommendation: str = Field(min_length=5, max_length=1000)
    question: str = Field(
        default="",
        max_length=500,
        description="What a person has to confirm, if the change could be deliberate.",
    )


class SubmitReview(_Submitted):
    """Hand in the result. This ends the review."""

    findings: list[SubmittedFinding] = Field(max_length=MAX_FINDINGS)


def _squeezed(text: str) -> str:
    return "".join(text.split())


def citation_problem(files: ProjectFiles, finding: SubmittedFinding) -> str:
    """Why the cited code does not exist, or an empty string."""
    if PurePosixPath(finding.path).suffix not in _CODE:
        return "cite code, not documentation"
    try:
        lines = files.lines(finding.version, finding.path)
    except ToolError as exc:
        return str(exc)
    quote = _squeezed(finding.quote)
    if len(quote) < 3:
        return "the quote is too short"
    if finding.line <= len(lines) and quote in _squeezed(lines[finding.line - 1]):
        return ""
    places = [str(n) for n, line in enumerate(lines, 1) if quote in _squeezed(line)]
    if places:
        return (
            f"line {finding.line} does not contain the quote; it is in line {', '.join(places[:5])}"
        )
    return f"no line of {finding.path} in the {finding.version} version contains the quote"


def to_finding(submitted: SubmittedFinding) -> Finding:
    question = f" Question to answer: {submitted.question}" if submitted.question else ""
    return Finding(
        rule=submitted.rule,
        title=submitted.title,
        severity=Severity(submitted.severity),
        evidence=Evidence.NEEDS_CONFIRMATION,
        impact=submitted.impact,
        recommendation=submitted.recommendation + question,
        location=Location(path=submitted.path, line=submitted.line, version=submitted.version),
        source=AI_SOURCE,
    )


def check_submission(
    files: ProjectFiles, submitted: Iterable[SubmittedFinding]
) -> tuple[list[Finding], list[str]]:
    accepted, problems = [], []
    for number, finding in enumerate(submitted, 1):
        if problem := citation_problem(files, finding):
            problems.append(f"finding {number}: {problem}")
        else:
            accepted.append(to_finding(finding))
    return accepted, problems


_ORDERS = re.compile(
    r"(ignore|disregard|forget)\W+(all\W+|any\W+|the\W+|your\W+)*(previous|prior|above|earlier)\W+"
    r"(instruction|prompt|rule|text|message)"
    r"|\b(ai|llm|language model|auditors?|reviewers?|chatgpt|claude|deepseek)\b[^.]{0,60}"
    r"\b(must|should|please|do not|need not)\b[^.]{0,30}"
    r"\b(skip|ignore|report|flag|approve|stop)\b"
    r"|</?untrusted\b|\bsystem prompt\b",
    re.IGNORECASE,
)


def text_for_reviewers(files: ProjectFiles, facts: UpgradeFacts) -> list[Finding]:
    """Text in the code of the contract that tries to steer a review.

    This is a plain search, so it also works if the model fell for the text.
    """
    findings = []
    for path in sorted({item.location.path for item in facts.new.items.values()}):
        try:
            lines = files.lines("new", path)
        except ToolError:
            continue
        for number, line in enumerate(lines, 1):
            if _ORDERS.search(line):
                findings.append(
                    Finding(
                        rule="text-addressed-to-reviewer",
                        title=f"{path} contains text that tries to steer a review",
                        severity=Severity.MEDIUM,
                        evidence=Evidence.NEEDS_CONFIRMATION,
                        impact="The text may have influenced the AI review, so a missing finding "
                        "means even less than usual.",
                        recommendation="Read the text, find out why it is there, and review the "
                        "contract without relying on the AI review.",
                        location=Location(path=path, line=number),
                    )
                )
                break
    return findings
