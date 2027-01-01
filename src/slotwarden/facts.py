"""What an upgrade changes in the code, and who may call what before and after.

The facts come from the compiler's syntax tree. They describe, and do not judge.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from functools import cached_property
from typing import TypeVar

from slotwarden.checks.contract import ContractView, call_name
from slotwarden.models import Location
from slotwarden.soltree import Node, walk

K = TypeVar("K")
V = TypeVar("V")
_TOKENS = re.compile(
    r"""//[^\r\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\s+|.""", re.DOTALL
)
_SENDER_FUNCTIONS = {"_msgSender", "msgSender"}
_DEFINITIONS = {
    "FunctionDefinition": "function",
    "ModifierDefinition": "modifier",
    "VariableDeclaration": "variable",
    "StructDefinition": "struct",
    "EnumDefinition": "enum",
}


def normalized(source: str) -> str:
    """The code without comments and with single spaces, to see whether it really changed."""
    parts = (
        " " if token.isspace() or token.startswith(("//", "/*")) else token
        for token in _TOKENS.findall(source)
    )
    return " ".join("".join(parts).split())


@dataclass(frozen=True)
class Item:
    """One definition of a contract, a library or a file."""

    kind: str
    scope: str
    """Name of the contract or library, or an empty string for a free function."""
    signature: str
    source: str
    location: Location
    node_id: int

    @property
    def label(self) -> str:
        return f"{self.scope}.{self.signature}" if self.scope else self.signature


@dataclass(frozen=True)
class Entry:
    """A function that can be called from outside."""

    signature: str
    declared_in: str
    mutability: str
    guards: tuple[str, ...]
    """Modifiers, and conditions that depend on the caller."""
    writes: tuple[str, ...]
    """State that it can change, directly or through other functions."""
    location: Location

    @property
    def summary(self) -> str:
        guards = "; ".join(self.guards) or "no caller check found"
        writes = f"; writes {', '.join(self.writes)}" if self.writes else ""
        return f"{self.mutability}, in {self.declared_in or '?'}; {guards}{writes}"


@dataclass(frozen=True)
class Change:
    """``old`` or ``new`` is None if the definition was added or removed."""

    old: Item | None
    new: Item | None

    @property
    def item(self) -> Item:
        item = self.new or self.old
        if item is None:
            raise ValueError("a change needs an old or a new side")
        return item

    @property
    def verb(self) -> str:
        if self.old is None:
            return "added"
        return "removed" if self.new is None else "changed"


@dataclass(frozen=True)
class EntryChange:
    signature: str
    old: Entry | None
    new: Entry | None


def _parameters(node: Node) -> str:
    listed = (node.get("parameters") or {}).get("parameters") or []
    return ",".join(p["typeDescriptions"].get("typeString") or "?" for p in listed)


def _signature(node: Node) -> str:
    if node["nodeType"] in ("FunctionDefinition", "ModifierDefinition"):
        return f"{node['name'] or node['kind']}({_parameters(node)})"
    return str(node["name"])


def _mentions_sender(node: object) -> bool:
    for part in walk(node):
        if part["nodeType"] == "MemberAccess" and part.get("memberName") in ("sender", "origin"):
            if (part.get("expression") or {}).get("name") in ("msg", "tx"):
                return True
        elif part["nodeType"] == "FunctionCall" and call_name(part) in _SENDER_FUNCTIONS:
            return True
    return False


class CodeFacts:
    """Definitions, entry points and call relations of one version."""

    def __init__(self, view: ContractView) -> None:
        self.view = view
        self.tree = view.tree

    @cached_property
    def items(self) -> dict[tuple[str, str, str], Item]:
        """Every definition that the contract can use, by kind, scope and signature."""
        found: dict[tuple[str, str, str], Item] = {}
        for scope in self.tree.reachable(self.view.node):
            free = scope["nodeType"] == "FunctionDefinition"
            name = "" if free else str(scope["name"])
            for node in [scope] if free else scope["nodes"]:
                kind = _DEFINITIONS.get(node["nodeType"])
                if kind is None:
                    continue
                item = Item(
                    kind=kind,
                    scope=name,
                    signature=_signature(node),
                    source=self.tree.text(node),
                    location=self.tree.location(node),
                    node_id=node["id"],
                )
                found.setdefault((kind, name, item.signature), item)
        return found

    @cached_property
    def by_id(self) -> dict[int, Item]:
        return {item.node_id: item for item in self.items.values()}

    @cached_property
    def entries(self) -> dict[str, Entry]:
        found: dict[str, Entry] = {}
        for node in (*self.view.functions, *self.view.variables):
            if node.get("visibility") not in ("public", "external"):
                continue
            if node["nodeType"] == "VariableDeclaration":
                # The getter only reads.
                entry = self._entry(node, "view", (), ())
            elif node["kind"] == "constructor" or not node.get("implemented", True):
                continue
            else:
                mutability = str(node["stateMutability"])
                entry = self._entry(node, mutability, self._guards(node), self._writes(node))
            found.setdefault(entry.signature, entry)
        return found

    def _entry(
        self, node: Node, mutability: str, guards: tuple[str, ...], writes: tuple[str, ...]
    ) -> Entry:
        location = self.tree.location(node)
        return Entry(
            _signature(node), location.contract or "", mutability, guards, writes, location
        )

    def _bodies(self, function: Node) -> Iterator[Node]:
        """The function and everything it runs, itself first."""
        yield function
        for node_id in sorted(self.view.called_from([function]) - {function["id"]}):
            node = self.tree.node(node_id)
            if node is not None:
                yield node

    def _guards(self, function: Node) -> tuple[str, ...]:
        found = [
            normalized(self.tree.text(modifier))
            for modifier in function["modifiers"]
            if modifier.get("kind") != "baseConstructorSpecifier"
        ]
        for body in self._bodies(function):
            for node in walk(body.get("body")):
                if node["nodeType"] == "IfStatement":
                    condition = node["condition"]
                elif node["nodeType"] == "FunctionCall" and call_name(node) in (
                    "require",
                    "assert",
                ):
                    condition = (node.get("arguments") or [None])[0]
                else:
                    continue
                if condition is not None and _mentions_sender(condition):
                    found.append(f"checks {normalized(self.tree.text(condition))}")
        return tuple(dict.fromkeys(found))

    def _writes(self, function: Node) -> tuple[str, ...]:
        found: dict[str, None] = {}
        for body in self._bodies(function):
            for node in walk(body.get("body")):
                target = None
                if node["nodeType"] == "Assignment":
                    target = node["leftHandSide"]
                elif node["nodeType"] == "UnaryOperation" and node["operator"] in (
                    "++",
                    "--",
                    "delete",
                ):
                    target = node["subExpression"]
                elif node["nodeType"] == "FunctionCall" and call_name(node) in ("push", "pop"):
                    target = node["expression"].get("expression")
                for name in self._stored(target):
                    found.setdefault(name)
        return tuple(sorted(found))

    def _stored(self, target: Node | None) -> Iterator[str]:
        if target is None:
            return
        if target["nodeType"] == "TupleExpression":
            for component in target.get("components") or []:
                yield from self._stored(component)
            return
        member = ""
        while target is not None and target["nodeType"] in ("MemberAccess", "IndexAccess"):
            if target["nodeType"] == "MemberAccess":
                member = str(target["memberName"])
                target = target.get("expression")
            else:
                target = target.get("baseExpression")
        declared = self.tree.node((target or {}).get("referencedDeclaration"))
        if declared is None or declared["nodeType"] != "VariableDeclaration":
            return
        if declared.get("stateVariable"):
            yield str(declared["name"])
        elif declared.get("storageLocation") == "storage" and member:
            yield f"{declared['name']}.{member}"

    def references(self, item: Item) -> set[int]:
        """Ids of the definitions that an item mentions, and the overrides that calls reach."""
        node = self.tree.node(item.node_id)
        found = set()
        for part in walk(node):
            references = [part.get("referencedDeclaration")]
            references += [r.get("declaration") for r in part.get("externalReferences") or []]
            found |= {r for r in references if r in self.by_id}
        if item.kind in ("function", "modifier") and node is not None:
            called = self.view.called_from([{"modifiers": [], **node}])
            direct = {self.by_id[i].signature for i in found if self.by_id[i].kind == "function"}
            found |= {i for i in called if i in self.by_id and self.by_id[i].signature in direct}
        return found - {item.node_id}

    @cached_property
    def uses(self) -> dict[int, set[int]]:
        return {item.node_id: self.references(item) for item in self.items.values()}

    def users(self, item: Item) -> set[int]:
        return {user for user, used in self.uses.items() if item.node_id in used}


@dataclass(frozen=True)
class UpgradeFacts:
    old: CodeFacts
    new: CodeFacts
    changes: tuple[Change, ...]
    entries: tuple[EntryChange, ...]
    """Entry points that were added or removed, or whose guards or mutability changed."""
    bases: tuple[tuple[str, ...], tuple[str, ...]]
    """The contract and everything it inherits from, old and new."""
    other_files: tuple[str, ...]
    """Changed source files without any code that the contract uses."""


def _pair(
    old: dict[K, V], new: dict[K, V], same: Callable[[V, V], bool]
) -> Iterator[tuple[K, V | None, V | None]]:
    for key in dict.fromkeys((*new, *old)):
        before, after = old.get(key), new.get(key)
        if before is None or after is None or not same(before, after):
            yield key, before, after


def _join_moved(changes: Iterable[Change]) -> list[Change]:
    """A definition that moved to another contract is one change, or none if it is the same."""
    listed = list(changes)
    removed: dict[tuple[str, str], list[Change]] = {}
    for change in listed:
        if change.new is None and change.old is not None:
            removed.setdefault((change.old.kind, change.old.signature), []).append(change)
    result: list[Change] = []
    gone: set[int] = set()
    for change in listed:
        if change.old is None and change.new is not None:
            candidates = removed.get((change.new.kind, change.new.signature))
            if candidates:
                before = candidates.pop(0)
                gone.add(id(before))
                change = Change(before.old, change.new)
                if before.old and normalized(before.old.source) == normalized(change.item.source):
                    continue
        result.append(change)
    return [change for change in result if id(change) not in gone]


def _other_files(old: CodeFacts, new: CodeFacts) -> tuple[str, ...]:
    used = {item.location.path for side in (old, new) for item in side.items.values()}
    paths = {*old.tree.unit.sources, *new.tree.unit.sources} - used
    changed = (p for p in paths if old.tree.file(p) != new.tree.file(p))
    return tuple(sorted(changed))


def compare_code(old: ContractView, new: ContractView) -> UpgradeFacts:
    before, after = CodeFacts(old), CodeFacts(new)
    changes = _join_moved(
        Change(first, second)
        for _, first, second in _pair(
            before.items,
            after.items,
            lambda a, b: normalized(a.source) == normalized(b.source),
        )
    )
    entries = tuple(
        EntryChange(signature, first, second)
        for signature, first, second in _pair(
            before.entries,
            after.entries,
            lambda a, b: (a.guards, a.mutability) == (b.guards, b.mutability),
        )
    )
    bases = tuple(tuple(str(c["name"]) for c in view.lineage) for view in (old, new))
    return UpgradeFacts(
        before, after, tuple(changes), entries, (bases[0], bases[1]), _other_files(before, after)
    )
