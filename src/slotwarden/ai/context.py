"""Choose the code for the first message to the model, within a token budget."""

from __future__ import annotations

import secrets
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from slotwarden.facts import Change, CodeFacts, Entry, Item, UpgradeFacts

_DEPENDENCY_FOLDERS = ("lib", "node_modules")
_NEIGHBOUR_STEPS = 2
_MAX_NAMES = 60


def estimate_tokens(text: str) -> int:
    """Code has about three to four bytes per token. This rounds up."""
    return len(text.encode()) // 3 + 1


@dataclass(frozen=True)
class Fence:
    """Marks text from the audited project. The random part keeps that text from closing it."""

    nonce: str

    @classmethod
    def create(cls) -> Fence:
        return cls(secrets.token_hex(8))

    def wrap(self, text: str) -> str:
        return f"<untrusted {self.nonce}>\n{text}\n</untrusted {self.nonce}>"


def numbered(source: str, first_line: int) -> str:
    # Not splitlines(), which also breaks at characters that the compiler does not count.
    return "\n".join(
        f"{number:>5}  {line}" for number, line in enumerate(source.split("\n"), first_line)
    )


@dataclass(frozen=True)
class Context:
    facts: str
    code: str
    left_out: str
    """What the model was not shown, for the model and for the report."""
    omitted: tuple[str, ...]


@dataclass(frozen=True)
class _Block:
    label: str
    text: str


def _listed(names: Iterable[str]) -> str:
    listed = list(names)
    more = f" and {len(listed) - _MAX_NAMES} more" if len(listed) > _MAX_NAMES else ""
    return ", ".join(listed[:_MAX_NAMES]) + more


class ContextBuilder:
    def __init__(self, facts: UpgradeFacts, dependency_folders: Iterable[str] = ()) -> None:
        self.facts = facts
        self.folders = (*_DEPENDENCY_FOLDERS, *dependency_folders)

    def _is_dependency(self, item: Item) -> bool:
        return any(item.location.path.startswith(f"{folder}/") for folder in self.folders)

    def _order(self, change: Change) -> tuple[bool, bool]:
        item = change.item
        return self._is_dependency(item), item.kind not in ("function", "modifier")

    def build(self, max_tokens: int, fence: Fence) -> Context:
        facts = self._facts_text(max_tokens // 3)
        left = max_tokens - estimate_tokens(facts)
        chosen, omitted = [], []
        for block in self._blocks():
            size = estimate_tokens(block.text)
            if size <= left:
                chosen.append(block.text)
                left -= size
            else:
                omitted.append(block.label)
        notes = []
        if omitted:
            notes.append(f"Too long for this message: {_listed(omitted)}.")
        if self.facts.other_files:
            files = _listed(self.facts.other_files)
            notes.append(f"Changed files that the contract does not use directly: {files}.")
        left_out = " ".join(notes)
        return Context(
            facts=fence.wrap(facts),
            code=fence.wrap("\n\n".join(chosen) or "No code of the contract changed."),
            left_out=fence.wrap(left_out) if left_out else "Nothing that is related to a change.",
            omitted=tuple(omitted),
        )

    # The list of changes

    def _facts_text(self, max_tokens: int) -> str:
        old_bases, new_bases = self.facts.bases
        sections = [("Definitions", [self._change_line(c) for c in self._changes()])]
        if old_bases[1:] != new_bases[1:]:
            line = f"- old: {', '.join(old_bases)}\n- new: {', '.join(new_bases)}"
            sections.append(("Inheritance", [line]))
        entries = []
        for change in self.facts.entries:
            entries += [f"- {change.signature}", f"  - old: {self._entry(change.old)}"]
            entries.append(f"  - new: {self._entry(change.new)}")
        sections.append(("External functions that are new, gone, or have other checks", entries))
        same = {c.signature for c in self.facts.entries}
        others = [
            f"- {signature}: {self._entry(entry)}"
            for signature, entry in self.facts.new.entries.items()
            if signature not in same and entry.mutability not in ("view", "pure")
        ]
        sections.append(("Other external functions that can change state", others))
        lines: list[str] = []
        left = max_tokens
        for title, content in sections:
            lines += ["", f"## {title}", ""] if lines else [f"## {title}", ""]
            for index, line in enumerate(content or ["None."]):
                left -= estimate_tokens(line)
                if left < 0:
                    lines.append(f"({len(content) - index} more lines do not fit here.)")
                    break
                lines.append(line)
        return "\n".join(lines)

    def _changes(self) -> list[Change]:
        return sorted(self.facts.changes, key=self._order)

    def _change_line(self, change: Change) -> str:
        where = change.item.location
        origin = ""
        if change.old and change.new and change.old.scope != change.new.scope:
            origin = f", was in {change.old.scope or 'no contract'}"
        side = " (old version)" if change.new is None else ""
        item = change.item
        place = f"{where.path}:{where.line}{side}"
        return f"- {change.verb} {item.kind} {item.label}{origin}, {place}"

    @staticmethod
    def _entry(entry: Entry | None) -> str:
        return entry.summary if entry else "does not exist"

    # The code

    def _blocks(self) -> Iterator[_Block]:
        """Most important first: changes, then what surrounds them, then other entry points."""
        facts = self.facts
        shown = {c.new.node_id for c in facts.changes if c.new}
        start = set(shown)
        for change in self._changes():
            yield self._change_block(change)
        for entry_change in facts.entries:
            found = self._function(facts.new, entry_change.new)
            if found is not None:
                start.add(found.node_id)
        for item in self._neighbours(facts.new, start):
            if item.node_id not in shown:
                shown.add(item.node_id)
                yield self._item_block(item, "unchanged")
        for entry in facts.new.entries.values():
            found = self._function(facts.new, entry)
            if found is not None and found.node_id not in shown:
                shown.add(found.node_id)
                yield self._item_block(found, "unchanged")

    @staticmethod
    def _function(side: CodeFacts, entry: Entry | None) -> Item | None:
        if entry is None:
            return None
        return side.items.get(("function", entry.declared_in, entry.signature))

    def _neighbours(self, side: CodeFacts, start: set[int]) -> Iterator[Item]:
        """The start itself, then callers, callees and state, closest first."""
        uses = side.uses
        used_by: dict[int, set[int]] = {}
        for user, targets in uses.items():
            for target in targets:
                used_by.setdefault(target, set()).add(user)
        level, seen = set(start), set(start)
        for step in range(_NEIGHBOUR_STEPS + 1):
            items = [side.by_id[i] for i in level if i in side.by_id]
            yield from sorted(items, key=lambda i: (self._is_dependency(i), i.kind, i.label))
            if step < _NEIGHBOUR_STEPS:
                level = {n for i in level for n in uses.get(i, set()) | used_by.get(i, set())}
                level -= seen
                seen |= level

    def _change_block(self, change: Change) -> _Block:
        item = change.item
        label = f"{change.verb} {item.kind} {item.label}"
        parts = [f"### {label}"]
        for name, side in (("old", change.old), ("new", change.new)):
            if side is not None:
                parts.append(self._source(side, name))
        return _Block(label, "\n".join(parts))

    def _item_block(self, item: Item, verb: str) -> _Block:
        label = f"{verb} {item.kind} {item.label}"
        return _Block(label, f"### {label}\n{self._source(item, 'new')}")

    @staticmethod
    def _source(item: Item, version: str) -> str:
        where = item.location
        return f"{version}: {where.path}\n{numbered(item.source, where.line or 1)}"
