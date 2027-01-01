"""The tools that the model can call. All of them only read."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from slotwarden.ai.context import Fence, numbered
from slotwarden.ai.files import ProjectFiles, ToolError
from slotwarden.ai.model import ToolCall, ToolResult, ToolSpec
from slotwarden.facts import CodeFacts, UpgradeFacts
from slotwarden.storage.layout import Layout, Variable

MAX_LINES = 400
MAX_LINE_LENGTH = 400
MAX_OUTPUT = 40_000
MAX_MATCHES = 80
MAX_NAMES = 400
_MAX_DEPTH = 4

Version = Literal["old", "new"]
M = TypeVar("M", bound=BaseModel)


class _Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListFiles(_Arguments):
    version: Version
    folder: str = Field(default="", description="For example src. Empty for the whole project.")


class ReadFile(_Arguments):
    version: Version
    path: str
    first_line: int = Field(default=1, ge=1)
    last_line: int | None = Field(default=None, description=f"At most {MAX_LINES} lines per call.")


class Search(_Arguments):
    version: Version
    text: str = Field(
        min_length=2, max_length=200, description="Plain text, not a pattern. Case is ignored."
    )
    folder: str = ""


class ShowDefinition(_Arguments):
    version: Version
    name: str = Field(
        min_length=1,
        max_length=200,
        description="A function, modifier, variable, struct or enum, for example withdraw or "
        "Vault.withdraw.",
    )


class OneVersion(_Arguments):
    version: Version


def schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema without references and without the titles that pydantic adds."""
    whole = model.model_json_schema()
    shared = whole.pop("$defs", {})

    def clean(value: Any, names: bool = False) -> Any:
        if isinstance(value, dict):
            if "$ref" in value:
                return clean(shared[value["$ref"].rpartition("/")[2]])
            return {
                key: clean(item, names=key == "properties")
                for key, item in value.items()
                if names or key != "title"
            }
        return [clean(item) for item in value] if isinstance(value, list) else value

    result: dict[str, Any] = clean(whole)
    return result


def parse(model: type[M], arguments: dict[str, Any] | None) -> M:
    if arguments is None:
        raise ToolError("the arguments are not a JSON object")
    try:
        return model.model_validate(arguments)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in exc.errors()[:10]
        )
        raise ToolError(f"wrong arguments: {problems}") from None


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    arguments: type[BaseModel]
    run: Callable[[Any], str]


def _shortened(line: str) -> str:
    return line if len(line) <= MAX_LINE_LENGTH else f"{line[:MAX_LINE_LENGTH]} [line cut]"


class Toolbox:
    def __init__(
        self, files: ProjectFiles, facts: UpgradeFacts, layouts: tuple[Layout, Layout], fence: Fence
    ) -> None:
        self.files = files
        self._facts = {"old": facts.old, "new": facts.new}
        self._layouts = dict(zip(("old", "new"), layouts, strict=True))
        self._fence = fence
        tools = (
            Tool("list_files", "List the source files of a version.", ListFiles, self._list),
            Tool("read_file", "Read a source file with line numbers.", ReadFile, self._read),
            Tool("search", "Find text in the source files of a version.", Search, self._search),
            Tool(
                "show_definition",
                "Show the code of a definition that the contract uses, with callers and callees.",
                ShowDefinition,
                self._definition,
            ),
            Tool(
                "external_functions",
                "List every function that can be called from outside, with its caller checks and "
                "the state it can change.",
                OneVersion,
                self._external,
            ),
            Tool(
                "storage_layout",
                "Show the storage layout of the contract.",
                OneVersion,
                self._layout,
            ),
        )
        self._tools = {tool.name: tool for tool in tools}

    @property
    def specs(self) -> tuple[ToolSpec, ...]:
        return tuple(
            ToolSpec(t.name, t.description, schema(t.arguments)) for t in self._tools.values()
        )

    def run(self, call: ToolCall) -> ToolResult:
        tool = self._tools.get(call.name)
        try:
            if tool is None:
                raise ToolError(f"there is no such tool; use one of {', '.join(self._tools)}")
            output = tool.run(parse(tool.arguments, call.arguments))
        except ToolError as exc:
            return ToolResult(call.id, str(exc), failed=True)
        if len(output) > MAX_OUTPUT:
            output = f"{output[:MAX_OUTPUT]}\n[cut; ask for a smaller part]"
        return ToolResult(call.id, self._fence.wrap(output))

    def _list(self, arguments: ListFiles) -> str:
        names = list(self.files.names(arguments.version, arguments.folder))
        more = [f"[{len(names) - MAX_NAMES} more; name a folder]"] if len(names) > MAX_NAMES else []
        return "\n".join([*names[:MAX_NAMES], *more]) or "No source files."

    def _read(self, arguments: ReadFile) -> str:
        lines = self.files.lines(arguments.version, arguments.path)
        first = arguments.first_line
        last = min(arguments.last_line or len(lines), first + MAX_LINES - 1, len(lines))
        if first > last:
            raise ToolError(f"{arguments.path} has {len(lines)} lines")
        text = numbered("\n".join(map(_shortened, lines[first - 1 : last])), first)
        return f"{arguments.path}, lines {first} to {last} of {len(lines)}\n{text}"

    def _search(self, arguments: Search) -> str:
        wanted = arguments.text.lower()
        found: list[str] = []
        for name in self.files.names(arguments.version, arguments.folder):
            try:
                lines = self.files.lines(arguments.version, name)
            except ToolError:
                continue
            for number, line in enumerate(lines, 1):
                if wanted in line.lower():
                    if len(found) == MAX_MATCHES:
                        return "\n".join([*found, "[more matches; search for something longer]"])
                    found.append(f"{name}:{number}: {_shortened(line.strip())}")
        return "\n".join(found) or "No match."

    def _definition(self, arguments: ShowDefinition) -> str:
        side = self._facts[arguments.version]
        scope, _, name = arguments.name.partition("(")[0].rpartition(".")
        found = [
            item
            for item in side.items.values()
            if item.signature.partition("(")[0] == name and scope in ("", item.scope)
        ]
        if not found:
            raise ToolError("the contract uses no definition with that name in this version")
        parts = []
        for item in found:
            where = item.location
            parts += [
                f"{item.kind} {item.label}, {where.path}:{where.line}",
                numbered(item.source, where.line or 1),
                f"uses: {_labels(side, side.references(item))}",
                f"used by: {_labels(side, side.users(item))}",
                "",
            ]
        return "\n".join(parts).rstrip()

    def _external(self, arguments: OneVersion) -> str:
        entries = self._facts[arguments.version].entries
        return "\n".join(f"{name}: {entry.summary}" for name, entry in sorted(entries.items()))

    def _layout(self, arguments: OneVersion) -> str:
        layout = self._layouts[arguments.version]
        lines = _variables(layout.variables)
        for space in layout.namespaces:
            lines.append(f"namespace {space.id} at {space.slot:#x}: {space.struct.label}")
            lines += _variables(space.struct.members, 1)
        return "\n".join(lines) or "No storage."


def _labels(side: CodeFacts, ids: Iterable[int]) -> str:
    return ", ".join(sorted(side.by_id[i].label for i in ids)) or "nothing"


def _variables(variables: list[Variable], depth: int = 0) -> list[str]:
    lines = []
    for variable in variables:
        place = f"slot {variable.slot}, offset {variable.offset}"
        lines.append(f"{'  ' * depth}{place}: {variable}")
        if depth < _MAX_DEPTH:
            lines += _variables(variable.type.members, depth + 1)
    return lines
