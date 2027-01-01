"""Run the AI review as one more check of the audit."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from slotwarden.ai.agent import Agent, Review
from slotwarden.ai.client import HttpModel
from slotwarden.ai.context import ContextBuilder, Fence
from slotwarden.ai.files import ProjectFiles
from slotwarden.ai.keys import load_key
from slotwarden.ai.model import Model
from slotwarden.ai.pricing import Budget
from slotwarden.ai.prompts import load_prompt
from slotwarden.ai.review import text_for_reviewers
from slotwarden.ai.task import write_task
from slotwarden.ai.tools import Toolbox
from slotwarden.checks import ContractView
from slotwarden.config import AuditConfig
from slotwarden.facts import compare_code
from slotwarden.loader import Workspace
from slotwarden.models import AI_SOURCE, AiRun, CheckResult, CheckStatus, Finding, PromptInfo
from slotwarden.storage.layout import Layout


@dataclass(frozen=True)
class Reviewer:
    """A model that is ready to use, and what the user told it."""

    name: str
    address: str
    model: Model
    budget: Budget
    notes: str = ""

    @property
    def notice(self) -> str:
        return (
            f"AI review: source code of the audited project will be sent to {self.address} "
            f"({self.name}); it may cost up to {self.budget.limit:.2f} USD"
        )


def create_reviewer(config: AuditConfig, notes: str = "") -> Reviewer:
    model = HttpModel(config.ai, load_key(config.ai.provider, config.repo))
    return Reviewer(model.name, urlsplit(model.url).netloc, model, model.budget, notes)


@dataclass(frozen=True)
class Material:
    """What the deterministic part of the audit already knows."""

    workspace: Workspace
    old: ContractView
    new: ContractView
    layouts: tuple[Layout, Layout]
    checks: tuple[CheckResult, ...]
    findings: tuple[Finding, ...]


@dataclass(frozen=True)
class Outcome:
    check: CheckResult
    findings: tuple[Finding, ...] = ()
    run: AiRun | None = None


def _review(config: AuditConfig, reviewer: Reviewer, material: Material) -> Outcome:
    facts = compare_code(material.old, material.new)
    fence = Fence.create()
    context = ContextBuilder(facts, config.deps_dirs).build(config.ai.context_tokens, fence)
    files = ProjectFiles(material.workspace.old.root, material.workspace.new.root)
    agent = Agent(
        reviewer.model, Toolbox(files, facts, material.layouts, fence), config.ai.max_steps
    )
    task = load_prompt("task")
    text = write_task(
        task, config, context, material.checks, material.findings, reviewer.notes, fence
    )
    review = agent.review(text)
    run = AiRun(
        provider=config.ai.provider.value,
        model=reviewer.name,
        answered_by=review.models,
        prompts=tuple(
            PromptInfo(name=p.name, version=p.version, sha256=p.sha256)
            for p in (*agent.prompts, task)
        ),
        steps=review.steps,
        input_tokens=reviewer.budget.usage.prompt_tokens,
        output_tokens=reviewer.budget.usage.output_tokens,
        cost_usd=round(reviewer.budget.spent, 6),
        budget_usd=reviewer.budget.limit,
        not_shown_at_first=context.omitted,
    )
    findings = (*review.findings, *text_for_reviewers(files, facts))
    return Outcome(_check(review), findings, run)


def _check(review: Review) -> CheckResult:
    count = len(review.findings)
    if review.problem:
        detail = f"incomplete: {review.problem}"
        if count:
            detail += f"; {count} findings were submitted before that"
        return CheckResult(name=AI_SOURCE, status=CheckStatus.FAILED, detail=detail)
    detail = f"{count} findings; detection quality in real projects has not been measured"
    return CheckResult(name=AI_SOURCE, status=CheckStatus.COMPLETED, detail=detail)


def run_review(config: AuditConfig, reviewer: Reviewer, material: Material) -> Outcome:
    """Never raises, because the deterministic results must be reported in any case."""
    try:
        return _review(config, reviewer, material)
    except Exception as exc:
        # The message could contain anything, so only the type is reported.
        detail = f"incomplete: unexpected {type(exc).__name__}"
        spent = reviewer.budget.spent
        if spent:
            detail += f" after about {spent:.4f} USD"
        return Outcome(CheckResult(name=AI_SOURCE, status=CheckStatus.FAILED, detail=detail))
