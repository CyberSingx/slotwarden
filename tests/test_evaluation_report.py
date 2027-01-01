import json
import re

import pytest
import record
import report
import run as evaluation

from slotwarden.config import Ai

DOCS = evaluation.HERE.parent / "docs/evaluation"
REPORTS = sorted(DOCS.glob("*.md"))
RESULTS = sorted((evaluation.HERE / "results").glob("*.json"))


@pytest.mark.parametrize("path", REPORTS, ids=lambda p: p.stem)
def test_the_tables_come_from_the_saved_results(path):
    assert report.main([str(path), "--check"]) == 0


@pytest.mark.parametrize("path", RESULTS, ids=lambda p: p.stem)
def test_saved_results_are_consistent_and_contain_nothing_private(path):
    text = path.read_text()
    assert not re.search(r"/Users/|/home/|/private/|/tmp/|sk-\w{8}|api_key", text, re.IGNORECASE)
    data = json.loads(text)
    run = report.load(path)
    found = sum(bool(r.hits(n)) for r in run.reviews for n in range(len(r.case.expected)))
    assert found == data["summary"]["found"]
    assert len(run.reviews) == data["summary"]["reviews"]
    assert len(run.reviews) == data["setup"]["runs"] * len(
        evaluation.load_cases(group=data["setup"]["set"])
    )


def test_an_old_table_is_noticed(tmp_path, capsys):
    path = tmp_path / "report.md"
    names = " ".join(str(p) for p in RESULTS if "basic" in p.name)
    path.write_text(f"<!-- results: {names} -->\n<!-- table: overview -->\nold\n<!-- end -->\n")
    assert report.main([str(path), "--check"]) == 1
    assert report.main([str(path)]) == 0
    assert report.main([str(path), "--check"]) == 0
    assert "Planted problems found" in path.read_text()
    path.write_text("nothing")
    assert report.main([str(path)]) == 1
    assert "does not name its results" in capsys.readouterr().err


def test_each_table_uses_the_results_named_before_it(tmp_path):
    path = tmp_path / "report.md"
    table = "<!-- table: overview -->\n<!-- end -->\n"
    comments = [f"<!-- results: {p} -->\n{table}" for p in RESULTS if "flash" in p.name]
    path.write_text("".join(comments))
    assert report.main([str(path)]) == 0
    assert "42 of 42" in path.read_text().split("<!-- results:")[1]
    assert "35 of 36" in path.read_text().split("<!-- results:")[2]


def test_results_of_other_cases_are_refused(tmp_path, capsys):
    data = json.loads(RESULTS[0].read_text())
    data["setup"]["cases_sha256"] = "0"
    (tmp_path / "r.json").write_text(json.dumps(data))
    path = tmp_path / "report.md"
    path.write_text("<!-- results: r.json -->\n")
    assert report.main([str(path)]) == 1
    assert "measured with other cases" in capsys.readouterr().err


def test_new_results_can_be_loaded(tmp_path):
    result = evaluation.Result("vault-07", 0, seconds=1.0)
    text = evaluation.to_json("basic", Ai(), 1, [result], evaluation.summarize([result]))
    (tmp_path / "r.json").write_text(text)
    run = report.load(tmp_path / "r.json")
    assert run.name == "deepseek-flash"
    assert run.setup["usd_per_million_tokens"]["output"] == 1.2
    assert report.overview([run])
    assert report.costs([run])


def test_two_prompts_of_one_model_can_be_compared(tmp_path):
    names = " ".join(str(p) for p in RESULTS if "hard-flash" in p.name)
    path = tmp_path / "report.md"
    path.write_text(f"<!-- results: {names} -->\n<!-- table: guides -->\n<!-- end -->\n")
    assert report.main([str(path)]) == 0
    assert "deepseek-flash, prompt v1 | deepseek-flash, prompt v2" in path.read_text()
    # Three runs and two runs cannot share this table.
    path.write_text(path.read_text().replace("table: guides", "table: stability"))
    assert report.main([str(path)]) == 1


def test_the_table_about_dismissals_is_computed_from_the_saved_results(tmp_path):
    """The flow that dismissed suspicions does not exist any more, but its results do."""
    names = " ".join(str(p) for p in RESULTS if "heldout" in p.name)
    path = tmp_path / "report.md"
    path.write_text(f"<!-- results: {names} -->\n<!-- table: losses -->\n<!-- end -->\n")
    assert report.main([str(path)]) == 0
    text = path.read_text()
    assert "deepseek-flash, single flow | deepseek-flash, split flow" in text
    assert "| Missed: suspected, then dismissed | 0 | 0 | 0 |" in text


def test_the_record_comes_from_the_saved_results():
    assert record.main(["--check"]) == 0


def test_every_finding_of_the_held_out_cases_was_read():
    read = record.read_findings()
    paths = [p for p in RESULTS if "heldout" in p.name]
    assert {name for name, _, _ in read} == {p.stem for p in paths}
    for path in paths:
        seen: dict[str, int] = {}
        for review in json.loads(path.read_text())["reviews"]:
            number = seen[review["case"]] = seen.get(review["case"], 0) + 1
            rows = read.get((path.stem, number, review["case"]), [])
            titles = [r["text"] for r in rows if r["type"] == "finding"]
            assert titles == [f["title"] for f in review["findings"]]
            assert len(rows) - len(titles) == len(review["ai"]["dismissed"])
            assert all(r["read_by_ai"] and r["reason"] for r in rows)
