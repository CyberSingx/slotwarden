"""What the model hands in, and how much of it is accepted.

The model only claims things. A program checks that every finding points at real code, and turns it
into a finding that asks a person for confirmation, whatever the model says about its certainty.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import PurePosixPath
from typing import Any, Literal, TypeVar

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidatorFunctionWrapHandler,
    field_validator,
)

from slotwarden.ai.files import ProjectFiles, ToolError
from slotwarden.ai.tools import Version
from slotwarden.facts import UpgradeFacts
from slotwarden.models import (
    AI_SOURCE,
    Evidence,
    Finding,
    GuideStep,
    Location,
    Precondition,
    ReviewGuide,
    Severity,
)

MAX_FINDINGS = 30
_MAX_STEPS = 12
_MAX_CHECKS = 6
_MAX_TEXT = 600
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


class SubmittedPrecondition(_Submitted):
    text: str = ""
    basis: Literal["code", "assumption"] = Field(
        default="assumption",
        description="code: the cited line shows it. assumption: the code does not show it, such as "
        "a token with callbacks or a careless admin.",
    )
    version: Version = "new"
    path: str = Field(default="", description="Only for code.")
    line: int | None = Field(default=None, description="Only for code.")


class SubmittedStep(_Submitted):
    actor: str = Field(default="", description="Who acts, such as attacker, user, owner.")
    function: str = Field(
        default="",
        description="One function of the project, such as Vault.withdraw. Empty if the step "
        "happens outside the project.",
    )
    action: str = Field(default="", description="What happens, and which state changes how.")
    version: Version = "new"
    path: str = Field(default="", description="The file that shows this step.")
    line: int | None = Field(default=None, description="The line that shows this step.")


class SubmittedGuide(_Submitted):
    """What a person needs to check the finding without trusting you."""

    kind: Literal["attack", "failure"] | None = Field(
        default=None,
        description="failure: harm in normal use without an attacker, such as lost funds after the "
        "upgrade, wrong accounting or too much power for a role.",
    )
    actor: str = Field(default="", description="The attacker, or who is harmed in a failure.")
    rights: str = Field(
        default="", description="Rights, roles or funds that the attacker needs, or none."
    )
    preconditions: list[SubmittedPrecondition] | None = Field(
        default=None, description="Everything that has to be true. An empty list if nothing."
    )
    path: list[SubmittedStep] = Field(
        default_factory=list, description="The steps from the start to the harm, in order."
    )
    result: str = Field(default="", description="Who loses what, compared with before the steps.")
    how_to_check: list[str] = Field(
        default_factory=list, description="Two to four concrete questions or actions."
    )
    refuted_if: str = Field(default="", description="What would show that the finding is wrong.")
    intended: Literal["yes", "no", "not mentioned"] | None = Field(
        default=None, description="Do the developers' notes describe this behaviour as intended?"
    )


T = TypeVar("T", bound=_Submitted)
_PARTS: dict[tuple[type[_Submitted], str], type[_Submitted]] = {
    (SubmittedGuide, "preconditions"): SubmittedPrecondition,
    (SubmittedGuide, "path"): SubmittedStep,
}


def _usable(model: type[T], value: Any) -> T:
    """Keep the fields that are right. A bad guide must not cost a finding."""
    kept: dict[str, Any] = {}
    for name in model.model_fields:
        if not isinstance(value, dict) or name not in value:
            continue
        try:
            kept[name] = getattr(model.model_validate({name: value[name]}), name)
        except ValidationError:
            part = _PARTS.get((model, name))
            if part and isinstance(value[name], list):
                kept[name] = [_usable(part, item) for item in value[name]]
    return model.model_validate(kept)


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
    guide: SubmittedGuide | None = Field(default=None, description="Always give this.")

    @field_validator("guide", mode="wrap")
    @classmethod
    def _keep_the_finding(
        cls, value: Any, handler: ValidatorFunctionWrapHandler
    ) -> SubmittedGuide | None:
        try:
            guide: SubmittedGuide | None = handler(value)
        except ValidationError:
            guide = _usable(SubmittedGuide, value)
        return guide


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


class _GuideCheck:
    """Looks up in the code what a guide mentions."""

    def __init__(self, files: ProjectFiles) -> None:
        self._files = files
        self._declared: dict[tuple[str, str], bool] = {}

    def place(self, version: Version, path: str, line: int | None) -> tuple[Location | None, str]:
        path = path.strip()
        if not path or line is None:
            return None, "no file and line given"
        location = Location(path=path, line=line if line > 0 else None, version=version)
        try:
            lines = self._files.lines(version, path)
        except ToolError as exc:
            return location, str(exc)
        if not 0 < line <= len(lines):
            return location, f"{path} has no line {line}"
        return location, "" if lines[line - 1].strip() else f"line {line} is empty"

    def function(self, version: Version, path: str, name: str) -> str:
        match = re.fullmatch(r"(?:[\w$]+\.)*([\w$]+)\s*(?:\(.*\))?", name.strip(), re.DOTALL)
        if match is None:
            return "this is not the name of one function"
        key = (version, match[1])
        if key not in self._declared:
            self._declared[key] = self._is_declared(version, path, match[1])
        return "" if self._declared[key] else f"there is no function {match[1]}"

    def _is_declared(self, version: Version, path: str, name: str) -> bool:
        if name in ("constructor", "receive", "fallback"):
            escaped, words = name, ""
        else:
            escaped, words = re.escape(name), r"(?:function|modifier)\s+"
        declaration = re.compile(
            rf"\b{words}{escaped}\b"
            rf"|\bpublic\b[^;=(]*\b{escaped}\s*[;=]",
            re.MULTILINE,
        )
        others = (n for n in self._files.names(version) if PurePosixPath(n).suffix == ".sol")
        for file in (path, *others):
            try:
                if declaration.search("\n".join(self._files.lines(version, file))):
                    return True
            except ToolError:
                continue
        return False

    def precondition(self, given: SubmittedPrecondition) -> Precondition:
        text = _cut(given.text) or "not described"
        if given.basis == "assumption":
            return Precondition(text=text, shown=False)
        location, problem = self.place(given.version, given.path, given.line)
        return Precondition(text=text, shown=not problem, location=location, problem=problem)

    def step(self, given: SubmittedStep) -> GuideStep:
        problems = []
        if not given.action:
            problems.append("nothing is described")
        location = None
        # What happens outside the project has no place in it.
        if given.function or given.path or given.line is not None:
            location, problem = self.place(given.version, given.path, given.line)
            problems.append(problem)
        if given.function:
            problems.append(self.function(given.version, given.path, given.function))
        return GuideStep(
            actor=_cut(given.actor),
            function=_cut(given.function),
            action=_cut(given.action),
            location=location,
            problem="; ".join(p for p in problems if p),
        )


def _cut(text: str) -> str:
    return text if len(text) <= _MAX_TEXT else text[: _MAX_TEXT - 3] + "..."


def _missing(guide: SubmittedGuide) -> tuple[str, ...]:
    attack = guide.kind != "failure"
    parts = {
        "whether it is an attack or a failure": guide.kind,
        "who the attacker is" if attack else "who is harmed": guide.actor,
        "the path": guide.path,
        "the result": guide.result,
        "how to check it": guide.how_to_check,
        "what would refute it": guide.refuted_if,
        "whether the notes describe it": guide.intended,
        "the preconditions": guide.preconditions is not None,
        "the rights that are needed": guide.rights or not attack,
    }
    return tuple(name for name, value in parts.items() if not value)


def to_guide(check: _GuideCheck, submitted: SubmittedFinding) -> ReviewGuide:
    given = submitted.guide or SubmittedGuide()
    return ReviewGuide(
        kind=given.kind or "",
        actor=_cut(given.actor),
        rights=_cut(given.rights),
        preconditions=tuple(
            check.precondition(item) for item in (given.preconditions or [])[:_MAX_STEPS]
        ),
        path=tuple(check.step(item) for item in given.path[:_MAX_STEPS]),
        result=_cut(given.result),
        checks=tuple(_cut(text) for text in given.how_to_check[:_MAX_CHECKS] if text),
        refuted_if=_cut(given.refuted_if),
        intended=given.intended or "",
        question=submitted.question,
        missing=_missing(given),
    )


def guide_problems(findings: Iterable[Finding]) -> list[str]:
    """What the model should complete. Low findings are not worth another turn."""
    problems = []
    for finding in findings:
        guide = finding.guide
        if guide is None or finding.severity is Severity.LOW:
            continue
        found = [f"missing: {', '.join(guide.missing)}"] if guide.missing else []
        found += [
            f"precondition {number}: {item.problem}"
            for number, item in enumerate(guide.preconditions, 1)
            if item.problem
        ]
        found += [
            f"step {n}: {step.problem}" for n, step in enumerate(guide.path, 1) if step.problem
        ]
        if found:
            problems.append(f"{finding.title}: {'; '.join(found)}")
    return problems


def keep_dropped(before: Iterable[Finding], after: Iterable[Finding]) -> tuple[Finding, ...]:
    """The new findings, and earlier ones that got lost while their guide was completed."""
    new = tuple(after)
    unmatched, lost = list(new), list(before)
    for field in ("line", "rule"):
        for old in tuple(lost):
            for item in unmatched:
                if _anchor(old, field) == _anchor(item, field):
                    unmatched.remove(item)
                    lost.remove(old)
                    break
    return (*new, *lost)


def _anchor(finding: Finding, field: str) -> tuple[object, ...]:
    where = finding.location
    path = (where.version, where.path) if where else ()
    return (*path, finding.rule if field == "rule" else where and where.line)


def to_finding(submitted: SubmittedFinding, guide: ReviewGuide) -> Finding:
    return Finding(
        rule=submitted.rule,
        title=submitted.title,
        severity=Severity(submitted.severity),
        evidence=Evidence.NEEDS_CONFIRMATION,
        impact=submitted.impact,
        recommendation=submitted.recommendation,
        location=Location(path=submitted.path, line=submitted.line, version=submitted.version),
        source=AI_SOURCE,
        guide=guide,
    )


def check_submission(
    files: ProjectFiles, submitted: Iterable[SubmittedFinding]
) -> tuple[list[Finding], list[str]]:
    accepted, problems = [], []
    check = _GuideCheck(files)
    for number, finding in enumerate(submitted, 1):
        if problem := citation_problem(files, finding):
            problems.append(f"finding {number}: {problem}")
        else:
            accepted.append(to_finding(finding, to_guide(check, finding)))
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
