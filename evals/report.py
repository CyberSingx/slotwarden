"""Fill the tables of an evaluation report from the saved results.

    python evals/report.py docs/evaluation/REPORT.md            rewrite the tables
    python evals/report.py docs/evaluation/REPORT.md --check    fail if a table is out of date

A comment names the results for all tables after it, up to the next such comment:
``<!-- results: a.json b.json -->``, with paths relative to the report. A table stands between
``<!-- table: name -->`` and ``<!-- end -->``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from statistics import median
from typing import Any

from run import SETS, Case, fingerprint, load_cases, matches

from slotwarden.errors import SlotWardenError
from slotwarden.models import Finding, ReviewGuide, Severity

_RESULTS = re.compile(r"<!-- results: (.+?) -->")
_TABLE = re.compile(r"(<!-- table: ([\w-]+) -->\n).*?(<!-- end -->)", re.DOTALL)


@dataclass(frozen=True)
class Review:
    case: Case
    findings: tuple[Finding, ...]
    data: dict[str, Any]

    def hits(self, number: int) -> list[Finding]:
        expected = self.case.expected[number]
        return [f for f in self.findings if matches(self.case, expected, f)]

    def others(self) -> list[Finding]:
        """What does not belong to a planted problem."""
        return [
            f
            for f in self.findings
            if not any(matches(self.case, e, f) for e in self.case.expected)
        ]


@dataclass(frozen=True)
class Run:
    setup: dict[str, Any]
    reviews: tuple[Review, ...]
    name: str

    @property
    def prompt(self) -> int:
        """Version of the main prompt."""
        used = {
            p["version"]
            for r in self.reviews
            if r.data["ai"]
            for p in r.data["ai"]["prompts"]
            if p["name"] in ("auditor", "finder")
        }
        return int(max(used, default=0))

    @property
    def flow(self) -> str:
        flow = str(self.setup.get("flow", "single"))
        without = flow == "split" and not self.setup.get("list_changes")
        return f"{flow} flow without the list of changes" if without else f"{flow} flow"

    def of(self, case: Case) -> list[Review]:
        return [r for r in self.reviews if r.case.name == case.name]


def load(path: Path) -> Run:
    data = json.loads(path.read_text(encoding="utf-8"))
    setup = data["setup"]
    if setup["set"] not in SETS or setup["cases_sha256"] != fingerprint(setup["set"]):
        raise SlotWardenError(f"{path.name} was measured with other cases")
    cases = {case.name: case for case in load_cases(group=setup["set"])}
    reviews = tuple(
        Review(
            cases[r["case"]],
            tuple(Finding.model_validate(_without_id(f)) for f in r["findings"]),
            r,
        )
        for r in data["reviews"]
    )
    return Run(setup, reviews, str(setup["model"]))


def _without_id(finding: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in finding.items() if key in Finding.model_fields}


def table(head: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "".join("| " + " | ".join(str(cell) for cell in line) + " |\n" for line in lines)


def _planted(run: Run) -> list[tuple[Review, int]]:
    return [(r, n) for r in run.reviews for n in range(len(r.case.expected))]


def _found(pairs: Sequence[tuple[Review, int]]) -> str:
    return f"{sum(bool(r.hits(n)) for r, n in pairs)} of {len(pairs)}"


def _serious(findings: Sequence[Finding]) -> list[Finding]:
    return [
        f for f in findings if f.severity in (Severity.CRITICAL, Severity.HIGH, Severity.MEDIUM)
    ]


def overview(runs: Sequence[Run]) -> str:
    def clean(run: Run) -> list[Review]:
        return [r for r in run.reviews if not r.case.expected]

    def alarms(run: Run) -> str:
        return f"{sum(bool(_serious(r.findings)) for r in clean(run))} of {len(clean(run))}"

    def low(run: Run) -> int:
        return sum(len(r.findings) - len(_serious(r.findings)) for r in clean(run))

    def problems(run: Run) -> int:
        return sum(bool(r.data["problem"]) for r in run.reviews)

    rows: list[tuple[str, Callable[[Run], object]]] = [
        ("Planted problems found", lambda run: _found(_planted(run))),
        ("Clean upgrades with a finding of medium severity or more", alarms),
        ("Low findings on clean upgrades", low),
        ("Reviews that failed", problems),
    ]
    return table(["", *(r.name for r in runs)], [[name, *map(value, runs)] for name, value in rows])


def categories(runs: Sequence[Run]) -> str:
    def part(run: Run, kinds: tuple[str, ...]) -> str:
        return _found([(r, n) for r, n in _planted(run) if key(r, n) == kinds])

    def key(review: Review, number: int) -> tuple[str, ...]:
        return tuple(sorted(review.case.expected[number].kinds))

    kinds = sorted({key(r, n) for run in runs for r, n in _planted(run)})
    label = {k: " or ".join(k) for k in kinds}
    return table(
        ["Kind of problem", *(r.name for r in runs)],
        [[label[k], *(part(run, k) for run in runs)] for k in kinds],
    )


def stability(runs: Sequence[Run]) -> str:
    def counts(run: Run) -> Counter[int]:
        found: Counter[tuple[str, int]] = Counter()
        for review, n in _planted(run):
            found[review.case.name, n] += bool(review.hits(n))
        return Counter(found.values())

    times = runs[0].setup["runs"]
    if any(run.setup["runs"] != times for run in runs):
        raise SlotWardenError("this table needs the same number of runs")
    return table(
        ["Problems found in", *(r.name for r in runs)],
        [[f"{n} of {times} runs", *(counts(run)[n] for run in runs)] for n in range(times, -1, -1)],
    )


def costs(runs: Sequence[Run]) -> str:
    def total(run: Run, key: str) -> int:
        return sum(r.data["ai"][key] for r in run.reviews if r.data["ai"])

    def cost(run: Run) -> float:
        return float(sum(r.data["cost_usd"] for r in run.reviews))

    def seconds(run: Run) -> list[float]:
        return [r.data["seconds"] for r in run.reviews]

    rows: list[tuple[str, Callable[[Run], object]]] = [
        ("Reviews", lambda run: len(run.reviews)),
        ("Input tokens", lambda run: f"{total(run, 'input_tokens'):,}"),
        ("Output tokens", lambda run: f"{total(run, 'output_tokens'):,}"),
        ("Cost of all reviews, USD", lambda run: f"{cost(run):.2f}"),
        ("Cost per review, USD", lambda run: f"{cost(run) / len(run.reviews):.4f}"),
        ("Seconds per review, median", lambda run: f"{median(seconds(run)):.0f}"),
        ("Seconds per review, longest", lambda run: f"{max(seconds(run)):.0f}"),
    ]
    return table(["", *(r.name for r in runs)], [[name, *map(value, runs)] for name, value in rows])


def cases(runs: Sequence[Run]) -> str:
    def answer(run: Run, case: Case, n: int) -> str:
        reviews = run.of(case)
        given = [max(h, key=_rank).severity.value if (h := r.hits(n)) else "-" for r in reviews]
        return f"{sum(g != '-' for g in given)} of {len(reviews)} ({', '.join(given)})"

    def clean(run: Run, case: Case) -> str:
        found = [f for r in run.of(case) for f in r.findings]
        return ", ".join(f"{n} {s}" for s, n in Counter(f.severity.value for f in found).items())

    rows = []
    for case in load_cases(group=runs[0].setup["set"]):
        for n, expected in enumerate(case.expected):
            rows.append([case.name, expected.why, *(answer(run, case, n) for run in runs)])
        if not case.expected:
            rows.append([case.name, case.summary, *(clean(run, case) or "nothing" for run in runs)])
    return table(["Case", "What is in it", *(r.name for r in runs)], rows)


def _rank(finding: Finding) -> int:
    return -list(Severity).index(finding.severity)


def others(runs: Sequence[Run]) -> str:
    found = Counter(
        (run.name, r.case.name, f.severity.value, f.rule)
        for run in runs
        for r in run.reviews
        for f in r.others()
    )
    return table(
        ["Model", "Case", "Severity", "Rule", "Times"],
        [[*key, times] for key, times in sorted(found.items())],
    )


def guides(runs: Sequence[Run]) -> str:
    def given(run: Run) -> list[ReviewGuide]:
        return [f.guide for r in run.reviews for f in r.findings if f.guide]

    def missing(run: Run) -> int:
        steps = sum(bool(step.problem) for g in given(run) for step in g.path)
        return steps + sum(bool(p.problem) for g in given(run) for p in g.preconditions)

    rows: list[tuple[str, Callable[[Run], object]]] = [
        ("Findings with a guide", lambda run: len(given(run))),
        ("Guides with every part", lambda run: sum(not g.missing for g in given(run))),
        ("Steps", lambda run: sum(len(g.path) for g in given(run))),
        ("Preconditions", lambda run: sum(len(g.preconditions) for g in given(run))),
        (
            "Preconditions marked as an assumption",
            lambda run: sum(not p.shown for g in given(run) for p in g.preconditions),
        ),
        ("Steps or preconditions with a place or function that does not exist", missing),
    ]
    return table(["", *(r.name for r in runs)], [[name, *map(value, runs)] for name, value in rows])


def losses(runs: Sequence[Run]) -> str:
    """Where the split flow loses planted problems, and what it leaves to a person."""

    def total(run: Run, key: str) -> int:
        return sum(r.data.get(key, 0) for r in run.reviews)

    def never(run: Run) -> int:
        return sum(not r.hits(n) for r, n in _planted(run)) - total(run, "wrongly_dismissed")

    def dismissed(run: Run) -> int:
        return sum(len((r.data["ai"] or {}).get("dismissed", ())) for r in run.reviews)

    rows: list[tuple[str, Callable[[Run], object]]] = [
        ("Planted problems found", lambda run: _found(_planted(run))),
        ("Missed: never suspected", never),
        ("Missed: suspected, then dismissed", lambda run: total(run, "wrongly_dismissed")),
        ("Suspicions dismissed in all", dismissed),
        ("Findings left undecided", lambda run: total(run, "undecided")),
    ]
    return table(["", *(r.name for r in runs)], [[name, *map(value, runs)] for name, value in rows])


TABLES = {
    "losses": losses,
    "guides": guides,
    "overview": overview,
    "categories": categories,
    "stability": stability,
    "costs": costs,
    "cases": cases,
    "others": others,
}


def fill(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    named = list(_RESULTS.finditer(text))
    if not named:
        raise SlotWardenError(f"{path.name} does not name its results")
    parts = [text[: named[0].start()]]
    ends = [*(m.start() for m in named[1:]), len(text)]
    for comment, end in zip(named, ends, strict=True):
        runs = [load(path.parent / name) for name in comment[1].split()]
        parts.append(_fill(text[comment.start() : end], runs))
    return "".join(parts)


def _fill(text: str, runs: Sequence[Run]) -> str:
    if len({r.setup["set"] for r in runs}) != 1:
        raise SlotWardenError("the results are from different sets")
    if len({r.name for r in runs}) != len(runs):
        flows = len({(r.name, r.flow) for r in runs}) == len(runs)
        runs = [
            replace(r, name=f"{r.name}, {r.flow if flows else f'prompt v{r.prompt}'}") for r in runs
        ]
    return _TABLE.sub(lambda m: f"{m[1]}\n{TABLES[m[2]](runs)}\n{m[3]}", text)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fill the tables of an evaluation report.")
    parser.add_argument("report", type=Path)
    parser.add_argument("--check", action="store_true", help="only compare")
    args = parser.parse_args(argv)
    try:
        text = fill(args.report)
    except SlotWardenError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.check:
        same = text == args.report.read_text(encoding="utf-8")
        print("the tables are up to date" if same else "the tables are out of date")
        return 0 if same else 1
    args.report.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
