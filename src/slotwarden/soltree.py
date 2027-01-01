"""Read-only index over the solc AST of one compilation."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

from slotwarden.errors import BuildError
from slotwarden.foundry import CompilationUnit
from slotwarden.models import Location

Node = dict[str, Any]


def walk(value: Any) -> Iterator[Node]:
    """Yield every AST node below ``value``, including itself, in source order."""
    stack = [value]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            if "nodeType" in current:
                yield current
            stack.extend(reversed(list(current.values())))
        elif isinstance(current, list):
            stack.extend(reversed(current))


def documentation(node: Node) -> str:
    text = node.get("documentation")
    if isinstance(text, dict):
        text = text.get("text")
    return text if isinstance(text, str) else ""


class SourceTree:
    def __init__(self, unit: CompilationUnit, root: Path, version: str = "new") -> None:
        self.unit = unit
        self.root = root
        self.version = version
        self._nodes: dict[int, Node] = {}
        self._owner: dict[int, Node] = {}
        self._path: dict[int, str] = {}
        self._text: dict[str, bytes] = {}
        for path, source in unit.sources.items():
            tree = source.get("ast")
            if not isinstance(tree, dict):
                raise BuildError(f"the compiler output has no AST for {path}")
            for top in tree.get("nodes", []):
                for node in walk(top):
                    if isinstance(node.get("id"), int):
                        self._nodes[node["id"]] = node
                        self._owner[node["id"]] = top
                        self._path[node["id"]] = path

    def node(self, node_id: object) -> Node | None:
        return self._nodes.get(node_id) if isinstance(node_id, int) else None

    def owner(self, node_id: object) -> Node | None:
        """The top-level definition (contract, library or file-level item) around a node."""
        return self._owner.get(node_id) if isinstance(node_id, int) else None

    def contract(self, qualified_name: str) -> Node:
        path, _, name = qualified_name.rpartition(":")
        tree = self.unit.sources.get(path, {}).get("ast", {})
        for node in tree.get("nodes", []):
            if node["nodeType"] == "ContractDefinition" and node["name"] == name:
                return dict(node)
        raise BuildError(f"contract {qualified_name} is missing from the AST")

    def linearized(self, contract: Node) -> list[Node]:
        """The contract followed by its bases, most derived first."""
        found = (self.node(i) for i in contract["linearizedBaseContracts"])
        return [node for node in found if node is not None]

    def reachable(self, contract: Node) -> list[Node]:
        """The linearized contracts plus every library and free function they can use."""
        result = {node["id"]: node for node in self.linearized(contract)}
        queue = list(result.values())
        while queue:
            for node in walk(queue.pop()):
                references = [node.get("referencedDeclaration")]
                references += [r.get("declaration") for r in node.get("externalReferences") or []]
                for reference in references:
                    target = self.owner(reference)
                    if target is None or target["id"] in result:
                        continue
                    library = target.get("contractKind") == "library"
                    if library or target["nodeType"] == "FunctionDefinition":
                        result[target["id"]] = target
                        queue.append(target)
        return list(result.values())

    def file(self, path: str) -> bytes:
        """Content of a source file, or nothing if it is missing or outside the project."""
        if path not in self._text:
            file = (self.root / path).resolve()
            inside = file.is_relative_to(self.root.resolve()) and file.is_file()
            self._text[path] = file.read_bytes() if inside else b""
        return self._text[path]

    def _content(self, node: Node) -> tuple[bytes, int, int]:
        """The file a node is in, with the start and the end of the node."""
        path = self._path.get(node.get("id", -1))
        if path is None:
            return b"", 0, 0
        start, length = (int(part) for part in str(node["src"]).split(":")[:2])
        return self.file(path), start, start + length

    def line(self, node: Node) -> int | None:
        text, start, _ = self._content(node)
        return text.count(b"\n", 0, start) + 1 if start < len(text) else None

    def text(self, node: Node) -> str:
        """Source code of a node, without the documentation in front of it."""
        text, start, end = self._content(node)
        return text[start:end].decode("utf-8", "replace")

    def location(self, node: Node) -> Location:
        owner = self.owner(node.get("id")) or node
        is_contract = owner["nodeType"] == "ContractDefinition"
        return Location(
            path=self._path.get(node.get("id", -1), "?"),
            line=self.line(node),
            contract=owner["name"] if is_contract else None,
            version=self.version,
        )
