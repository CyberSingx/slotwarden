"""Measure how well the AI review finds planted problems, and how often it is wrong.

    python evals/run.py --check                 compile every case, without a model
    python evals/run.py --max-usd 20            real calls, which cost money
    python evals/run.py --set hard ...          the harder cases

Each case is audited several times, because the answers of a model vary. The model only gets the two
versions and the notes. ``expected.toml`` is never copied to where the model can read.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from slotwarden.ai.pricing import model_name, prices_for
from slotwarden.ai.run import Reviewer, create_reviewer
from slotwarden.audit import RunnerFactory, run_audit, runner_factory
from slotwarden.config import Ai, AuditConfig, Provider, load_config
from slotwarden.errors import SlotWardenError
from slotwarden.models import AI_SOURCE, AiRun, Finding, Report, Severity

HERE = Path(__file__).parent
SETS = {"basic": HERE / "cases", "hard": HERE / "hard", "heldout": HERE / "heldout"}
MIN_RUNS = 3
_COUNTED = (Severity.CRITICAL, Severity.HIGH, Severity.MEDIUM)

ReviewerFactory = Callable[[AuditConfig, str], Reviewer]


@dataclass(frozen=True)
class Expected:
    kinds: tuple[str, ...]
    """``permission`` or ``business``, the first part of a rule."""
    definitions: tuple[str, ...]
    """The cited line has to be inside one of these."""
    why: str
    severity: str = ""
    """What a careful reviewer would say. Only for comparison."""
    accepted: tuple[Severity, ...] = _COUNTED
    """Severities that count as found."""
    proof: str = ""
    """The test in ``proofs/`` that fails in the new version because of this problem."""


@dataclass(frozen=True)
class Case:
    name: str
    folder: Path
    summary: str
    contract: str
    expected: tuple[Expected, ...]

    @property
    def notes(self) -> str:
        path = self.folder / "notes.md"
        return path.read_text(encoding="utf-8") if path.is_file() else ""


@dataclass
class Result:
    case: str
    planted: int
    found: int = 0
    wrong: list[str] = field(default_factory=list)
    """Findings of medium severity or more that match no planted problem."""
    problem: str = ""
    findings: list[Finding] = field(default_factory=list)
    """Everything the model reported."""
    seconds: float = 0.0
    cost_usd: float = 0.0
    ai: AiRun | None = None


def load_case(folder: Path) -> Case:
    data = tomllib.loads((folder / "expected.toml").read_text(encoding="utf-8"))
    expected = tuple(
        Expected(
            tuple(e["kinds"]),
            tuple(e["definitions"]),
            e["why"],
            e.get("severity", ""),
            tuple(Severity(name) for name in e.get("accepted", _COUNTED)),
            e.get("proof", ""),
        )
        for e in data.get("expected", [])
    )
    return Case(folder.name, folder, data["summary"], data["contract"], expected)


def load_cases(names: Iterable[str] = (), group: str = "basic") -> list[Case]:
    wanted = set(names)
    cases = [load_case(path.parent) for path in sorted(SETS[group].glob("*/expected.toml"))]
    unknown = wanted - {case.name for case in cases}
    if unknown:
        raise SlotWardenError(f"unknown case: {', '.join(sorted(unknown))}")
    return [case for case in cases if not wanted or case.name in wanted]


# Scoring


def definition_lines(source: str, name: str) -> set[int]:
    """Lines of the functions, modifiers, structs and variables with this name."""
    found: set[int] = set()
    escaped = re.escape(name)
    for match in re.finditer(rf"\b(?:function|modifier|struct)\s+{escaped}\b", source):
        first = source.count("\n", 0, match.start()) + 1
        depth, position = 0, match.end()
        while position < len(source):
            character = source[position]
            depth += {"{": 1, "}": -1}.get(character, 0)
            if (character == "}" and depth == 0) or (character == ";" and depth == 0):
                break
            position += 1
        found |= set(range(first, source.count("\n", 0, position) + 2))
    variable = rf"^\s*(?:mapping\(.*\)|\w)[^\n(){{}}]*\b{escaped}\s*[=;]"
    for match in re.finditer(variable, source, re.MULTILINE):
        found.add(source.count("\n", 0, match.end()) + 1)
    return found


def matches(case: Case, expected: Expected, finding: Finding) -> bool:
    where = finding.location
    if where is None or where.line is None:
        return False
    kind = finding.rule.partition("-")[0]
    if kind not in expected.kinds or finding.severity not in expected.accepted:
        return False
    source = (case.folder / where.version / where.path).read_text(encoding="utf-8")
    return any(where.line in definition_lines(source, name) for name in expected.definitions)


def score(case: Case, report: Report) -> Result:
    findings = [f for f in report.findings if f.source == AI_SOURCE]
    check = next((c for c in report.checks if c.name == AI_SOURCE), None)
    problem = "" if check and not check.is_gap else (check.detail if check else "did not run")
    return Result(
        case=case.name,
        planted=len(case.expected),
        # An incomplete review counts with what it handed in.
        found=sum(any(matches(case, e, f) for f in findings) for e in case.expected),
        wrong=[
            f"{f.severity.value} {f.rule}: {f.title}"
            for f in findings
            if f.severity in _COUNTED
            and not any(matches(case, e, f) for e in case.expected)
            and f.rule != "text-addressed-to-reviewer"
        ],
        problem=problem,
        findings=findings,
        ai=report.ai,
    )


def summarize(results: Sequence[Result]) -> dict[str, object]:
    planted = sum(r.planted for r in results)
    found = sum(r.found for r in results)
    clean = [r for r in results if not r.planted and not r.problem]
    alarms = sum(bool(r.wrong) for r in clean)
    wrong = sum(len(r.wrong) for r in results)
    by_case: dict[str, list[Result]] = {}
    for result in results:
        by_case.setdefault(result.case, []).append(result)
    with_problem = [runs for runs in by_case.values() if runs[0].planted]
    stable = sum(all(r.found == r.planted for r in runs) for runs in with_problem)
    cost = sum(r.cost_usd for r in results)

    def rate(part: int, whole: int) -> float | None:
        return round(part / whole, 3) if whole else None

    return {
        "reviews": len(results),
        "incomplete_reviews": sum(bool(r.problem) for r in results),
        "planted": planted,
        "found": found,
        "detection_rate": rate(found, planted),
        "cases_found_in_every_run": f"{stable} of {len(with_problem)}",
        "clean_reviews": len(clean),
        "clean_reviews_with_false_alarm": alarms,
        "false_positive_rate": rate(alarms, len(clean)),
        "wrong_findings": wrong,
        "precision": rate(found, found + wrong),
        "cost_usd": round(cost, 4),
        "cost_per_review_usd": round(cost / len(results), 4) if results else None,
    }


def fingerprint(group: str) -> str:
    """Changes when any file of the set changes, so that results are only compared if they match."""
    digest = hashlib.sha256()
    for path in sorted(p for p in SETS[group].rglob("*") if p.is_file()):
        digest.update(path.relative_to(SETS[group]).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def to_json(
    group: str, ai: Ai, runs: int, results: Sequence[Result], summary: dict[str, object]
) -> str:
    """Everything that ``report.py`` needs. Contains no key and no local path."""
    prices = prices_for(ai)
    setup = {
        "date": datetime.now(UTC).date().isoformat(),
        "set": group,
        "cases_sha256": fingerprint(group),
        "runs": runs,
        "provider": ai.provider.value,
        "model": model_name(ai),
        "effort": ai.effort,
        "max_steps": ai.max_steps,
        "context_tokens": ai.context_tokens,
        "usd_per_million_tokens": prices.model_dump(mode="json"),
    }
    reviews = [
        {
            **asdict(r),
            "findings": [f.model_dump(mode="json") for f in r.findings],
            "ai": r.ai.model_dump(mode="json") if r.ai else None,
        }
        for r in results
    ]
    return json.dumps({"setup": setup, "summary": summary, "reviews": reviews}, indent=1) + "\n"


# Running


def _git(folder: Path, *arguments: str) -> None:
    environment = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    environment |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    identity = ["-c", "user.name=eval", "-c", "user.email=eval@example.invalid"]
    subprocess.run(  # noqa: S603
        ["git", *identity, *arguments],  # noqa: S607
        cwd=folder,
        env=environment,
        check=True,
        capture_output=True,
    )


def make_repository(case: Case, folder: Path) -> None:
    """Both versions as tags of a new repository, and nothing that tells what is expected."""
    folder.mkdir()
    _git(folder, "init", "-q")
    for version in ("old", "new"):
        for path in sorted((case.folder / version).rglob("*")):
            if path.is_file():
                target = folder / path.relative_to(case.folder / version)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(path.read_bytes())
        _git(folder, "add", "-A")
        _git(folder, "commit", "-q", "-m", version)
        _git(folder, "tag", version)


def configuration(case: Case, repository: Path, ai: Ai) -> AuditConfig:
    return load_config(
        None,
        {
            "repo": repository,
            "old_ref": "old",
            "new_ref": "new",
            "contract": case.contract,
            "proxy_kind": "transparent",
            "tools": {"openzeppelin": False, "slither": False},
            "ai": ai.model_dump(exclude_none=True),
        },
    )


def _quiet(_: str) -> None:
    pass


def evaluate(
    cases: Sequence[Case],
    runs: int,
    ai: Ai,
    max_usd: float,
    runner: Callable[[AuditConfig], RunnerFactory],
    reviewers: ReviewerFactory = create_reviewer,
    progress: Callable[[str], None] = _quiet,
) -> tuple[list[Result], str]:
    """The results, and why some reviews are missing."""
    results: list[Result] = []
    spent = 0.0
    with tempfile.TemporaryDirectory(prefix="slotwarden-eval-") as temporary:
        folders: dict[str, Path] = {}
        for case in cases:
            folders[case.name] = Path(temporary).resolve() / f"project-{len(folders)}"
            make_repository(case, folders[case.name])
        # All cases once, then all again, so that a small budget still covers every case.
        for number in range(runs):
            for case in cases:
                # A review with less money than the others would not be comparable.
                if spent + ai.budget_usd > max_usd:
                    return results, f"the next review could pass the limit of {max_usd:.2f} USD"
                config = configuration(case, folders[case.name], ai)
                reviewer = reviewers(config, case.notes)
                start = time.monotonic()
                try:
                    report = run_audit(config, runner(config), _quiet, reviewer)
                finally:
                    spent += reviewer.budget.spent
                result = score(case, report)
                result.cost_usd = reviewer.budget.spent
                result.seconds = round(time.monotonic() - start, 1)
                if result.problem and not result.cost_usd:
                    return results, f"the model cannot be used: {result.problem}"
                results.append(result)
                progress(
                    f"run {number + 1} {case.name}: found {result.found} of {result.planted}, "
                    f"{len(result.wrong)} wrong, {spent:.4f} USD so far {result.problem}"
                )
    return results, ""


def _check_case(case: Case, folder: Path, runner: Callable[[AuditConfig], RunnerFactory]) -> str:
    make_repository(case, folder)
    config = configuration(case, folder, Ai())
    report = run_audit(config, runner(config), _quiet)
    if blocking := [f.title for f in report.findings if f.blocking]:
        return f"{case.name}: the other checks already block it: {blocking}"
    sources = [path.read_text(encoding="utf-8") for path in (case.folder / "new").rglob("*.sol")]
    for name in (name for expected in case.expected for name in expected.definitions):
        if not any(definition_lines(source, name) for source in sources):
            return f"{case.name}: {name} does not exist in the new version"
    return ""


def check_cases(cases: Sequence[Case], runner: Callable[[AuditConfig], RunnerFactory]) -> list[str]:
    """Problems of the cases themselves."""
    with tempfile.TemporaryDirectory(prefix="slotwarden-eval-") as temporary:
        root = Path(temporary).resolve()
        with ThreadPoolExecutor(max_workers=4) as pool:
            jobs = [
                pool.submit(_check_case, case, root / f"project-{number}", runner)
                for number, case in enumerate(cases)
            ]
            return [problem for job in jobs if (problem := job.result())]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Evaluate the AI review on known upgrades.")
    parser.add_argument(
        "--check", action="store_true", help="only check the cases, without a model"
    )
    parser.add_argument("--max-usd", type=float, help="spending limit for everything (required)")
    parser.add_argument("--max-usd-per-review", type=float, default=0.5, help="default: 0.5")
    parser.add_argument("--runs", type=int, default=MIN_RUNS, help=f"per case, at least {MIN_RUNS}")
    parser.add_argument("--set", choices=sorted(SETS), default="basic", help="default: basic")
    parser.add_argument("--case", action="append", default=[], metavar="NAME", help="repeatable")
    parser.add_argument("--provider", choices=[p.value for p in Provider], default="deepseek")
    parser.add_argument("--model")
    parser.add_argument("--output", type=Path, metavar="FILE", help="write all results as JSON")
    parser.add_argument("--unsafe-local", action="store_true", help="compile without a sandbox")
    return parser


def main(argv: Sequence[str] | None = None, reviewers: ReviewerFactory = create_reviewer) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if not args.check and (args.max_usd is None or not 0 < args.max_usd <= 1000):
        parser.error("--max-usd is required, because every review costs money (0 to 1000)")
    if not args.check and not 0 < args.max_usd_per_review <= args.max_usd:
        parser.error("--max-usd-per-review must be positive and not more than --max-usd")
    if args.runs < MIN_RUNS:
        parser.error(f"--runs must be at least {MIN_RUNS}, because answers vary")

    def runner(config: AuditConfig) -> RunnerFactory:
        return runner_factory(config, args.unsafe_local)

    def progress(message: str) -> None:
        print(message, file=sys.stderr)

    try:
        cases = load_cases(args.case, args.set)
        if args.check:
            problems = check_cases(cases, runner)
            print("\n".join(problems) or f"{len(cases)} cases are fine")
            return 1 if problems else 0
        ai = Ai(provider=args.provider, model=args.model, budget_usd=args.max_usd_per_review)
        results, stopped = evaluate(cases, args.runs, ai, args.max_usd, runner, reviewers, progress)
    except SlotWardenError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    summary = summarize(results)
    missing = len(cases) * args.runs - len(results)
    summary |= {"missing_reviews": missing, "stopped": stopped}
    print(json.dumps(summary, indent=2))
    if args.output:
        text = to_json(args.set, ai, args.runs, results, summary)
        args.output.write_text(text, encoding="utf-8")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
