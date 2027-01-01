import json

import pytest
from conftest import compile_sources, needs_solc

from slotwarden.ai import tools as tools_module
from slotwarden.ai.context import Fence
from slotwarden.ai.files import ProjectFiles, ToolError
from slotwarden.ai.model import ToolCall
from slotwarden.ai.tools import Toolbox
from slotwarden.checks import ContractView
from slotwarden.facts import compare_code
from slotwarden.soltree import SourceTree
from slotwarden.storage.layout import read_layout

SOURCE = """
contract V {
    struct P { uint128 a; uint128 b; }
    address owner; P point;
    function set(uint128 a) external { require(msg.sender == owner); _set(a); }
    function _set(uint128 a) internal { point.a = a; }
}
"""


@pytest.fixture
def files(tmp_path):
    for version in ("old", "new"):
        folder = tmp_path / version
        (folder / "src").mkdir(parents=True)
        (folder / "src/A.sol").write_text(f"line one\nLine TWO {version}\n")
        (folder / ".env").write_text("SECRET=1")
        (folder / "key.json").write_text("{}")
        (folder / "out").mkdir()
        (folder / "out/A.sol").write_text("built")
    (tmp_path / "secret.txt").write_text("outside")
    return ProjectFiles(tmp_path / "old", tmp_path / "new")


@pytest.mark.parametrize(
    "path",
    [
        "../secret.txt",
        "src/../../secret.txt",
        "/etc/passwd",
        "../new/src/A.sol",
        "",
        "a\0b.sol",
        "~/x.txt",
    ],
)
def test_paths_cannot_leave_the_project(files, path):
    with pytest.raises(ToolError) as caught:
        files.lines("old", path)
    assert "outside" not in str(caught.value) or "project" in str(caught.value)


@pytest.mark.parametrize("path", [".env", "key.json", "out/A.sol", "src", "."])
def test_only_source_files_can_be_read(files, path):
    with pytest.raises(ToolError, match="only source and text files"):
        files.lines("old", path)


def test_links_cannot_leave_the_project_or_hide_a_file_type(files, tmp_path):
    source = tmp_path / "old/src"
    (source / "Out.sol").symlink_to(tmp_path / "secret.txt")
    (source / "Env.sol").symlink_to("../.env")
    (source / "Loop.sol").symlink_to("Loop.sol")
    (source / "Good.sol").symlink_to("A.sol")
    (source / "up").symlink_to(tmp_path)
    for name in ("Out.sol", "Env.sol", "Loop.sol", "up/secret.txt"):
        with pytest.raises(ToolError):
            files.lines("old", f"src/{name}")
    assert files.lines("old", "src/Good.sol")[0] == "line one"
    assert list(files.names("old")) == ["src/A.sol"]
    with pytest.raises(ToolError, match="outside"):
        list(files.names("old", "src/up"))


def test_large_files_are_refused(files, tmp_path):
    (tmp_path / "old/Big.sol").write_bytes(b"a" * (1024**2 + 1))
    with pytest.raises(ToolError, match="too large"):
        files.lines("old", "Big.sol")


@pytest.fixture
def toolbox(tmp_path):
    roots = [tmp_path / "old", tmp_path / "new"]
    trees = [SourceTree(compile_sources(r, {"src/V.sol": SOURCE}), r, r.name) for r in roots]
    layouts = tuple(read_layout(tree, "src/V.sol:V") for tree in trees)
    facts = compare_code(*(ContractView(tree, "src/V.sol:V") for tree in trees))
    return Toolbox(ProjectFiles(*roots), facts, layouts, Fence("abc"))


def call(toolbox, tool, **arguments):
    return toolbox.run(ToolCall("1", tool, arguments))


@needs_solc
def test_every_tool_answers_inside_the_fence(toolbox):
    answers = {
        "list_files": (call(toolbox, "list_files", version="new"), "src/V.sol"),
        "read_file": (
            call(toolbox, "read_file", version="old", path="src/V.sol", first_line=4, last_line=4),
            "lines 4 to 4 of 10\n    4  contract V {",
        ),
        "search": (
            call(toolbox, "search", version="new", text="POINT.A"),
            "src/V.sol:8: function _set",
        ),
        "show_definition": (
            call(toolbox, "show_definition", version="new", name="V._set"),
            "used by: V.set(uint128)",
        ),
        "external_functions": (
            call(toolbox, "external_functions", version="new"),
            "set(uint128): nonpayable, in V; checks msg.sender == owner; writes point",
        ),
        "storage_layout": (
            call(toolbox, "storage_layout", version="old"),
            "slot 1, offset 0: struct V.P point\n  slot 0, offset 0: uint128 a",
        ),
    }
    assert set(answers) == {spec.name for spec in toolbox.specs}
    for result, expected in answers.values():
        assert not result.failed
        assert expected in result.content
        assert result.content.startswith("<untrusted abc>\n")
        assert result.content.endswith("\n</untrusted abc>")


@needs_solc
def test_mistakes_are_explained_to_the_model(toolbox):
    cases = [
        (ToolCall("1", "shell", {"command": "ls"}), "no such tool"),
        (ToolCall("1", "read_file", None), "not a JSON object"),
        (ToolCall("1", "read_file", {"version": "main", "path": "a.sol"}), "version"),
        (ToolCall("1", "list_files", {"version": "new", "extra": 1}), "extra"),
        (ToolCall("1", "read_file", {"version": "new", "path": "no.sol"}), "no file"),
        (
            ToolCall("1", "read_file", {"version": "new", "path": "src/V.sol", "first_line": 99}),
            "10 lines",
        ),
        (ToolCall("1", "show_definition", {"version": "new", "name": "nope"}), "no definition"),
        (ToolCall("1", "search", {"version": "new", "text": "x" * 300}), "text"),
    ]
    for wrong, message in cases:
        result = toolbox.run(wrong)
        assert result.failed
        assert message in result.content


@needs_solc
def test_output_is_limited(toolbox, monkeypatch, tmp_path):
    (tmp_path / "new/src/Long.sol").write_text("match\n" * 1000 + "y" * 5000)
    monkeypatch.setattr(tools_module, "MAX_OUTPUT", 3000)
    found = call(toolbox, "search", version="new", text="match").content
    assert found.count("Long.sol") == tools_module.MAX_MATCHES
    read = call(toolbox, "read_file", version="new", path="src/Long.sol").content
    assert "lines 1 to 400 of 1001" in read
    assert "[cut; ask for a smaller part]" in read
    last = call(toolbox, "read_file", version="new", path="src/Long.sol", first_line=1001).content
    assert "[line cut]" in last
    assert len(last) < 600


@needs_solc
def test_schemas_are_plain(toolbox):
    for spec in toolbox.specs:
        assert spec.parameters["type"] == "object"
        assert spec.parameters["additionalProperties"] is False
        text = json.dumps(spec.parameters)
        assert "$ref" not in text
        assert '"title"' not in text
