"""Write one line per review, and a summary, from the saved results and the judged findings.

    python evals/record.py            write evals/data/reviews.csv and evals/data/summary.md
    python evals/record.py --check    fail if one of them is out of date

``evals/data/findings.csv`` holds these judgements. An AI assistant made them by comparing each
finding with the code, and the author of the project checked every one. Nobody outside the
project has. They only exist for the held-out cases.
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from collections import defaultdict
from collections.abc import Sequence
from statistics import median

from report import Review, Run, load, table
from run import HERE

DATA = HERE / "data"
SERIOUS = ("critical", "high", "medium")
# The last module of docs/modules.md that the measured code contained.
CODE = {
    "2026-12-31-basic": 17,
    "2026-12-31-hard": 18,
    "2027-01-01-basic": 20,
    "2027-01-01-hard": 20,
    "2027-01-01-heldout": 25,
}
# Measured outside DeepSeek's peak hours, when half of the list price is charged.
HALF_PRICE = ("2027-01-01-",)
COLUMNS = (
    "results date model flow prompt code_up_to_module set case planted run found_automatic "
    "found_read_by_ai serious_automatic serious_false_read_by_ai undecided dismissed "
    "dismissed_wrongly_read_by_ai findings incomplete input_tokens output_tokens list_price_usd "
    "charged_usd seconds"
).split()

Row = dict[str, str]


def read_findings() -> dict[tuple[str, int, str], list[Row]]:
    found: dict[tuple[str, int, str], list[Row]] = defaultdict(list)
    with (DATA / "findings.csv").open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            found[row["results"], int(row["run"]), row["case"]].append(row)
    return found


def line(name: str, run: Run, number: int, review: Review, read: list[Row] | None) -> Row:
    """What was not read is empty, which is not the same as zero."""
    data = review.data
    ai = data["ai"]
    row: dict[str, object] = {
        "results": name,
        "date": run.setup["date"],
        "model": run.setup["model"],
        "flow": run.flow,
        "prompt": f"v{run.prompt}",
        "code_up_to_module": next(n for start, n in CODE.items() if name.startswith(start)),
        "set": run.setup["set"],
        "case": review.case.name,
        "planted": len(review.case.expected),
        "run": number,
        "found_automatic": sum(bool(review.hits(n)) for n in range(len(review.case.expected))),
        "serious_automatic": len(data["wrong"]),
        "undecided": data.get("undecided", 0),
        "dismissed": len(ai.get("dismissed", ())),
        "findings": len(review.findings),
        "incomplete": "yes" if data["problem"] else "no",
        "input_tokens": ai["input_tokens"],
        "output_tokens": ai["output_tokens"],
        "list_price_usd": f"{data['cost_usd']:.6f}",
        "charged_usd": f"{data['cost_usd'] / 2:.6f}" if name.startswith(HALF_PRICE) else "",
        "seconds": data["seconds"],
    }
    if read is not None:
        given = [r for r in read if r["type"] == "finding"]
        row["found_read_by_ai"] = int(any(r["read_by_ai"] == "planted" for r in given))
        row["serious_false_read_by_ai"] = sum(
            r["read_by_ai"] != "planted" and r["severity"] in SERIOUS for r in given
        )
        row["dismissed_wrongly_read_by_ai"] = sum(
            r["type"] == "dismissed" and r["read_by_ai"] != "right" for r in read
        )
    return {column: str(row.get(column, "")) for column in COLUMNS}


def reviews() -> list[Row]:
    read = read_findings()
    names = {name for name, _, _ in read}
    rows = []
    for path in sorted((HERE / "results").glob("*.json")):
        run = load(path)
        seen: dict[str, int] = defaultdict(int)
        for review in run.reviews:
            case = review.case.name
            seen[case] += 1
            judged = read.get((path.stem, seen[case], case), [])
            known = judged if path.stem in names else None
            rows.append(line(path.stem, run, seen[case], review, known))
    return rows


def summary(rows: Sequence[Row]) -> str:
    groups: dict[str, list[Row]] = defaultdict(list)
    for row in rows:
        groups[row["results"]].append(row)

    def total(part: Sequence[Row], column: str) -> float:
        return sum(float(r[column]) for r in part)

    lines = []
    for name, part in groups.items():
        clean = [r for r in part if r["planted"] == "0"]
        planted = int(total(part, "planted"))
        was_read = part[0]["found_read_by_ai"] != ""
        alarms = sum(r["serious_automatic"] != "0" for r in clean)
        real = sum(r["serious_false_read_by_ai"] not in ("", "0") for r in clean)
        lines.append(
            [
                name,
                len(part),
                f"{total(part, 'found_automatic'):.0f} of {planted}",
                f"{total(part, 'found_read_by_ai'):.0f} of {planted}" if was_read else "see report",
                f"{alarms} of {len(clean)}",
                f"{real} of {len(clean)}" if was_read else "see report",
                f"{total(part, 'findings') / len(part):.2f}",
                f"{total(part, 'list_price_usd') / len(part):.4f}",
                f"{median(float(r['seconds']) for r in part):.0f}",
            ]
        )
    head = [
        "Results",
        "Reviews",
        "Found, automatic",
        "Found, read by an AI assistant",
        "Clean reviews with a false alarm, automatic",
        "The same, read by an AI assistant",
        "Findings per review",
        "List price per review, USD",
        "Seconds, median",
    ]
    return (
        "# All measured reviews\n\n"
        "Written by `python evals/record.py`. The sets differ in difficulty, so only compare rows\n"
        "of the same set. A false alarm has medium severity or more. Findings were read by an AI\n"
        "assistant. The author checked those in findings.csv one by one, and nobody outside the\n"
        "project has.\n\n" + table(head, lines)
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the record of all measured reviews.")
    parser.add_argument("--check", action="store_true", help="only compare")
    args = parser.parse_args(argv)
    rows = reviews()
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    same = True
    for path, text in (
        (DATA / "reviews.csv", buffer.getvalue()),
        (DATA / "summary.md", summary(rows)),
    ):
        if args.check:
            same &= path.is_file() and path.read_text(encoding="utf-8") == text
        else:
            path.write_text(text, encoding="utf-8")
    if args.check:
        print("the record is up to date" if same else "the record is out of date")
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
