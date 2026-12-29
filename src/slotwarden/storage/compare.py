"""Compare two storage layouts and explain what an upgrade does to existing data.

Variables are matched by declaring contract and name, then by position for renames. A position is a
byte offset, so packed variables need no special case. When variables moved, the difference between
their old and new positions is constant until something changes in between; each such change is
reported once, together with every variable it displaces.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from slotwarden.models import Evidence, Finding, Location, Severity, StorageChange
from slotwarden.storage.layout import SLOT, Kind, Layout, Namespace, Type, Variable

SlotName = Callable[[int], str]
Pair = tuple[Variable, Variable]

_APPEND = "Add new variables after all existing ones, or take them out of a storage gap."
_KEEP = "Keep the old variable in place, even if it is unused, and add new ones at the end."


@dataclass(frozen=True)
class _Scope:
    """Where a list of variables lives: the contract, a namespace, or a struct inside them."""

    prefix: str
    slot: SlotName
    location: Location | None
    element: bool = False
    """The enclosing value is an array element, so its size must not change."""


def _named(scope: _Scope, variable: Variable) -> str:
    return f"{scope.prefix}{variable.label}"


def _occupant(position: int, variables: Sequence[Variable]) -> Variable | None:
    return next((v for v in variables if v.start <= position < v.end), None)


def _overlaps(first: Variable, second: Variable) -> bool:
    return first.start < second.end and second.start < first.end


def _change(scope: _Scope, old: Variable, new: Sequence[Variable], text: str) -> StorageChange:
    occupant = _occupant(old.start, new)
    return StorageChange(
        slot=scope.slot(old.slot),
        offset=old.offset,
        old=str(old),
        new=str(occupant) if occupant else None,
        consequence=text,
    )


def _finding(
    rule: str,
    title: str,
    severity: Severity,
    evidence: Evidence,
    impact: str,
    recommendation: str,
    changes: Sequence[StorageChange],
    location: Location | None,
) -> Finding:
    return Finding(
        rule=rule,
        title=title,
        severity=severity,
        evidence=evidence,
        impact=impact,
        recommendation=recommendation,
        storage=tuple(changes),
        location=location,
    )


def _is_uint(type_: Type) -> bool:
    return type_.kind is Kind.VALUE and type_.label.startswith("uint")


class _Comparison:
    """One list of old variables against one list of new ones."""

    def __init__(
        self,
        old: Sequence[Variable],
        new: Sequence[Variable],
        scope: _Scope,
        active: frozenset[tuple[int, int]],
    ) -> None:
        self.scope = scope
        self.active = active
        self.all_old, self.all_new = list(old), list(new)
        self.old = [v for v in old if not v.is_gap]
        self.new = [v for v in new if not v.is_gap]
        self.findings: list[Finding] = []
        self.pairs: list[Pair] = self._match()
        self.added = [v for v in self.new if v not in [n for _, n in self.pairs]]
        self.removed = [v for v in self.old if v not in [o for o, _ in self.pairs]]
        self.renamed = self._match_renames()

    def _match(self) -> list[Pair]:
        pairs: list[Pair] = []
        free = list(self.new)
        pending = []
        for old in self.old:
            same = [n for n in free if (n.declared_in, n.label) == (old.declared_in, old.label)]
            if same:
                pairs.append((old, same[0]))
                free.remove(same[0])
            else:
                pending.append(old)
        # The declaring contract may have been renamed, for example from VaultV1 to VaultV2.
        for old in pending:
            same = [n for n in free if n.label == old.label]
            if len(same) == 1 and sum(o.label == old.label for o in pending) == 1:
                pairs.append((old, same[0]))
                free.remove(same[0])
        return sorted(pairs, key=lambda pair: pair[0].start)

    def _match_renames(self) -> list[Pair]:
        pairs = []
        for old in list(self.removed):
            new = next((n for n in self.added if n.start == old.start), None)
            if new and not compare_types(old, new, self.scope, self.active):
                pairs.append((old, new))
                self.removed.remove(old)
                self.added.remove(new)
        return pairs

    def run(self) -> list[Finding]:
        for old, new in self.pairs:
            self.findings += compare_types(old, new, self.scope, self.active)
        self._renames()
        explained = self._moves()
        self._removals(explained)
        self._insertions(explained)
        self._gaps()
        self._appended()
        return self.findings

    def _renames(self) -> None:
        for old, new in self.renamed:
            self.findings.append(
                _finding(
                    "storage-renamed",
                    f"{_named(self.scope, old)} became {new.label} in the same position",
                    Severity.MEDIUM,
                    Evidence.NEEDS_CONFIRMATION,
                    f"{new.label} starts with the value stored in {old.label}. That is right for a "
                    "rename and wrong for a new variable.",
                    "Confirm that this is only a rename. Otherwise keep the old variable and add "
                    "the new one at the end.",
                    [_change(self.scope, old, self.all_new, f"{new.label} keeps the old value")],
                    new.location,
                )
            )

    def _moves(self) -> set[Variable]:
        """Report displaced variables. Returns the variables whose change this explains."""
        moved = [(o, n) for o, n in self.pairs if o.start != n.start]
        if not moved:
            return set()
        order = [new.start for _, new in self.pairs]
        if order != sorted(order):
            self._reordered(moved)
            return {o for o, _ in moved}
        explained: set[Variable] = set()
        previous: Pair | None = None
        run: list[Pair] = []
        for pair in self.pairs:
            delta = pair[1].start - pair[0].start
            before = previous[1].start - previous[0].start if previous else 0
            if delta != before:
                explained |= self._shifted(run)
                run = []
            if delta:
                run.append(pair)
            previous = pair
        explained |= self._shifted(run)
        return explained

    def _move_changes(self, moved: Sequence[Pair]) -> list[StorageChange]:
        rows = []
        for old, new in moved:
            occupant = _occupant(old.start, self.all_new)
            reader = f"{occupant.label} reads its old data; " if occupant else ""
            where = f"slot {self.scope.slot(new.slot)} offset {new.offset}"
            text = f"{reader}{old.label} is now read from {where}"
            rows.append(_change(self.scope, old, self.all_new, text))
        return rows

    def _reordered(self, moved: Sequence[Pair]) -> None:
        def owners(variables: Sequence[Variable]) -> list[str]:
            return list(dict.fromkeys(v.declared_in for v in variables if v.declared_in))

        before = owners([o for o, _ in self.pairs])
        after = owners([n for _, n in sorted(self.pairs, key=lambda pair: pair[1].start)])
        inheritance = before != after and sorted(before) == sorted(after)
        if inheritance:
            rule, what = "storage-inheritance-order", "Base contracts changed order"
            fix = "Restore the old inheritance order and add new base contracts last."
        else:
            rule, what = "storage-reordered", "Existing variables changed order"
            fix = "Restore the old declaration order."
        prefix = f"{what} in {self.scope.prefix.rstrip('.')}" if self.scope.prefix else what
        self.findings.append(
            _finding(
                rule,
                prefix,
                Severity.CRITICAL,
                Evidence.PROVEN,
                "After the upgrade these variables read each other's stored values.",
                fix,
                self._move_changes(moved),
                moved[0][1].location,
            )
        )

    def _shifted(self, run: Sequence[Pair]) -> set[Variable]:
        """Report variables that moved by the same distance, and find out why."""
        if not run:
            return set()
        first_old, first_new = run[0]
        index = self.pairs.index(run[0])
        previous = self.pairs[index - 1] if index else None
        low_old = previous[0].start if previous else -1
        low_new = previous[1].start if previous else -1
        added = [v for v in self.added if low_new < v.start < first_new.start]
        removed = [v for v in self.removed if low_old < v.start < first_old.start]
        old_gaps = [v for v in self.all_old if v.is_gap and low_old < v.start < first_old.start]
        new_gaps = [v for v in self.all_new if v.is_gap and low_new < v.start < first_new.start]
        resized = previous and previous[0].type.size != previous[1].type.size
        gap_changed = [(g.label, g.type.size) for g in old_gaps] != [
            (g.label, g.type.size) for g in new_gaps
        ]
        names = ", ".join(v.label for v in added or removed)
        gap_owners = {g.declared_in for g in old_gaps}
        if old_gaps and (gap_changed or any(v.declared_in in gap_owners for v in added)):
            rule = "storage-gap-mismatch"
            title = "Storage gap does not match the variables added next to it"
            fix = "Shrink the gap by exactly the number of slots that the new variables use."
        elif added:
            rule, title = "storage-inserted", f"{names} inserted before existing variables"
            owners = {v.declared_in for v in self.all_old}
            if self.scope.prefix == "" and not {v.declared_in for v in added} & owners:
                bases = ", ".join(sorted({v.declared_in for v in added}))
                title = f"New base contract {bases} adds {names} before existing variables"
            fix = _APPEND
        elif removed:
            rule, title, fix = "storage-deleted", f"{names} removed before other variables", _KEEP
        elif resized and previous:
            rule = "storage-retyped"
            title = f"{_named(self.scope, previous[1])} changed size and displaces what follows"
            fix = "Keep the old type, and add a new variable at the end for the new one."
        else:
            rule, title = "storage-moved", "Existing variables moved"
            fix = "Restore the old positions."
        if self.scope.prefix:
            title += f" in {self.scope.prefix.rstrip('.')}"
        cause = (added or [first_new])[0]
        self.findings.append(
            _finding(
                rule,
                title,
                Severity.CRITICAL,
                Evidence.PROVEN,
                f"{len(run)} existing variable(s) are read from the wrong position after the "
                "upgrade, so their stored values are lost or misread.",
                fix,
                self._move_changes(run),
                cause.location,
            )
        )
        return {o for o, _ in run} | set(added) | set(removed)

    def _removals(self, explained: set[Variable]) -> None:
        for old in self.removed:
            if old in explained:
                continue
            readers = [v for v in self.new if _overlaps(v, old)]
            if not readers:
                self.findings.append(
                    _finding(
                        "storage-deleted",
                        f"{_named(self.scope, old)} was removed",
                        Severity.MEDIUM,
                        Evidence.PROVEN,
                        "Its value stays in storage without a name. A variable added there in a "
                        "later upgrade would start with that value.",
                        _KEEP,
                        [_change(self.scope, old, self.all_new, "the old value is abandoned")],
                        self.scope.location,
                    )
                )
                continue
            names = ", ".join(v.label for v in readers)
            self.findings.append(
                _finding(
                    "storage-replaced",
                    f"{_named(self.scope, old)} was replaced by {names}",
                    Severity.CRITICAL,
                    Evidence.PROVEN,
                    f"{names} reads the bytes that {old.label} left behind.",
                    _KEEP,
                    [_change(self.scope, old, self.all_new, f"{names} reads the old value")],
                    readers[0].location,
                )
            )
            explained.update(readers)

    def _insertions(self, explained: set[Variable]) -> None:
        """New variables on top of old data whose owner did not move, such as a narrowed one."""
        for new in self.added:
            victims = [v for v in self.old if _overlaps(v, new)]
            if new in explained or not victims or any(v in explained for v in victims):
                continue
            names = ", ".join(v.label for v in victims)
            rows = [
                _change(self.scope, v, self.all_new, f"{new.label} reads part of it")
                for v in victims
            ]
            self.findings.append(
                _finding(
                    "storage-inserted",
                    f"{_named(self.scope, new)} overlaps the old data of {names}",
                    Severity.CRITICAL,
                    Evidence.PROVEN,
                    f"{new.label} starts with bytes that were written as {names}.",
                    _APPEND,
                    rows,
                    new.location,
                )
            )

    def _gaps(self) -> None:
        """A gap whose end moved without displacing anything only matters to later upgrades."""
        for old in (v for v in self.all_old if v.is_gap):
            key = (old.declared_in, old.label)
            same = [v for v in self.all_new if v.is_gap and (v.declared_in, v.label) == key]
            followed = any(o.start >= old.end for o in self.old)
            if len(same) != 1 or followed or same[0].end == old.end:
                continue
            new = same[0]
            self.findings.append(
                _finding(
                    "storage-gap-resized",
                    f"{_named(self.scope, old)} no longer ends at the same slot",
                    Severity.LOW,
                    Evidence.PROVEN,
                    "Nothing is displaced now, but the space reserved by "
                    f"{old.declared_in or 'this struct'} changed.",
                    "Shrink a gap by exactly the number of slots that were taken from it.",
                    [_change(self.scope, old, self.all_new, f"the gap is now {new.type.label}")],
                    new.location,
                )
            )

    def _appended(self) -> None:
        clean = [v for v in self.added if not any(_overlaps(v, o) for o in self.old)]
        if not clean or self.findings:
            return
        gaps = [v for v in self.all_old if v.is_gap]
        rows = []
        for new in clean:
            gap = next((g for g in gaps if _overlaps(g, new)), None)
            rows.append(
                StorageChange(
                    slot=self.scope.slot(new.slot),
                    offset=new.offset,
                    old=str(gap) if gap else None,
                    new=str(new),
                    consequence="taken from the storage gap" if gap else "unused before",
                )
            )
        where = self.scope.prefix.rstrip(".")
        self.findings.append(
            _finding(
                "storage-appended",
                f"New variables in unused storage{f' of {where}' if where else ''}: "
                + ", ".join(v.label for v in clean),
                Severity.INFO,
                Evidence.PROVEN,
                "No existing value is affected.",
                "Initialise the new variables during the upgrade if they must not be zero.",
                rows,
                clean[0].location,
            )
        )


def compare_variables(
    old: Sequence[Variable],
    new: Sequence[Variable],
    scope: _Scope,
    active: frozenset[tuple[int, int]] = frozenset(),
) -> list[Finding]:
    return _Comparison(old, new, scope, active).run()


def _retyped(
    old: Variable,
    new: Variable,
    scope: _Scope,
    severity: Severity,
    evidence: Evidence,
    impact: str,
    rule: str = "storage-retyped",
) -> Finding:
    row = StorageChange(
        slot=scope.slot(old.slot),
        offset=old.offset,
        old=str(old),
        new=str(new),
        consequence=impact,
    )
    what = "values changed" if rule == "storage-enum-changed" else "changed type"
    return _finding(
        rule,
        f"{_named(scope, old)} {what}",
        severity,
        evidence,
        impact,
        "Keep the old type, and add a new variable at the end for the new one."
        if rule == "storage-retyped"
        else "Only add enum values at the end.",
        [row],
        new.location or scope.location,
    )


def _element_scope(scope: _Scope, variable: Variable, element: bool) -> _Scope:
    path = f"{scope.prefix}{variable.label}[]"

    def slot(number: int) -> str:
        return f"{path} + {number}"

    return _Scope(scope.prefix, slot, scope.location, element)


def compare_types(
    old: Variable, new: Variable, scope: _Scope, active: frozenset[tuple[int, int]]
) -> list[Finding]:
    """Check that bytes written as the type of ``old`` still mean the same for ``new``."""
    before, after = old.type, new.type
    pair = (id(before), id(after))
    if pair in active:
        return []
    active = active | {pair}

    if scope.element and before.size != after.size:
        text = "The array element size changed, so every element after the first is misplaced."
        return [_retyped(old, new, scope, Severity.CRITICAL, Evidence.PROVEN, text)]

    if before.kind is not after.kind:
        return [_kind_changed(old, new, scope)]

    if before.kind is Kind.STRUCT:
        inner = _Scope(
            f"{scope.prefix}{old.label}.",
            lambda number: scope.slot(old.slot + number),
            new.location or scope.location,
        )
        return compare_variables(before.members, after.members, inner, active)

    if before.kind is Kind.ENUM:
        return _enum_changed(old, new, scope)

    if before.kind in (Kind.ARRAY, Kind.DYNAMIC_ARRAY, Kind.MAPPING):
        return _container_changed(old, new, scope, active)

    if before.kind is Kind.BYTES and before.label != after.label:
        text = "bytes and string are stored the same way, but the content may not be valid text."
        return [_retyped(old, new, scope, Severity.MEDIUM, Evidence.NEEDS_CONFIRMATION, text)]

    if before.kind is Kind.VALUE and before.label != after.label:
        return [_value_changed(old, new, scope)]
    return []


def _kind_changed(old: Variable, new: Variable, scope: _Scope) -> Finding:
    simple = {Kind.VALUE, Kind.ADDRESS, Kind.ENUM}
    same_bytes = old.type.size == new.type.size
    if same_bytes and {old.type.kind, new.type.kind} <= simple:
        text = "The stored bytes are kept but get a different meaning."
        severity = (
            Severity.HIGH if Kind.ADDRESS in (old.type.kind, new.type.kind) else (Severity.MEDIUM)
        )
        compatible = {old.type.label, new.type.label} & {"uint160", "bytes20", "uint8"}
        evidence = Evidence.NEEDS_CONFIRMATION if compatible else Evidence.SUPPORTED
        return _retyped(old, new, scope, severity, evidence, text)
    text = "Values written with the old type cannot be read with the new one."
    return _retyped(old, new, scope, Severity.CRITICAL, Evidence.PROVEN, text)


def _value_changed(old: Variable, new: Variable, scope: _Scope) -> Finding:
    before, after = old.type, new.type
    if after.size < before.size:
        text = "Existing values are cut off to the smaller type."
        return _retyped(old, new, scope, Severity.HIGH, Evidence.PROVEN, text)
    if after.size > before.size:
        if _is_uint(before) and _is_uint(after):
            text = "Existing values are kept only if the added bytes were never written."
            return _retyped(old, new, scope, Severity.MEDIUM, Evidence.NEEDS_CONFIRMATION, text)
        text = "Existing values change when they are read with the larger type."
        return _retyped(old, new, scope, Severity.HIGH, Evidence.PROVEN, text)
    text = "The stored bytes are kept but get a different meaning."
    return _retyped(old, new, scope, Severity.HIGH, Evidence.SUPPORTED, text)


def _enum_changed(old: Variable, new: Variable, scope: _Scope) -> list[Finding]:
    before, after = old.type.values, new.type.values
    if after[: len(before)] == before:
        return []
    rule = "storage-enum-changed"
    if len(before) == len(after) and set(before) != set(after):
        same = [name for name in before if name in after]
        kept_in_place = all(before.index(name) == after.index(name) for name in same)
        if kept_in_place:
            text = "Enum values were renamed. Stored numbers now have the new names."
            return [
                _retyped(old, new, scope, Severity.MEDIUM, Evidence.NEEDS_CONFIRMATION, text, rule)
            ]
    if before[: len(after)] == after:
        text = "Enum values were removed. Reading a stored removed value reverts."
    else:
        text = "Stored numbers now stand for different enum values."
    return [_retyped(old, new, scope, Severity.HIGH, Evidence.PROVEN, text, rule)]


def _container_changed(
    old: Variable, new: Variable, scope: _Scope, active: frozenset[tuple[int, int]]
) -> list[Finding]:
    before, after = old.type, new.type
    if before.base is None or after.base is None:
        return []
    findings: list[Finding] = []
    if before.key and after.key:
        address = before.key.kind is after.key.kind is Kind.ADDRESS
        changed = before.key.label != after.key.label or before.key.values != after.key.values
        if changed and not address and before.key.kind is not Kind.ENUM:
            text = "Existing entries are looked up with a different key type and may not be found."
            findings.append(_retyped(old, new, scope, Severity.HIGH, Evidence.SUPPORTED, text))
        elif before.key.kind is Kind.ENUM:
            old_key = Variable(old.label, before.key, old.slot, old.offset)
            new_key = Variable(new.label, after.key, new.slot, new.offset, location=new.location)
            findings += compare_types(old_key, new_key, scope, active)
    if after.length < before.length:
        text = "The array is shorter, so its last elements can no longer be reached."
        findings.append(_retyped(old, new, scope, Severity.HIGH, Evidence.PROVEN, text))
    is_array = before.kind is not Kind.MAPPING
    inner = _element_scope(scope, old, element=is_array)
    label = f"{old.label}[]"
    findings += compare_types(
        Variable(label, before.base, 0, 0),
        Variable(label, after.base, 0, 0, location=new.location),
        inner,
        active,
    )
    return findings


def _decimal(slot: int) -> str:
    return str(slot)


def _namespace_scope(namespace: Namespace) -> _Scope:
    def slot(number: int) -> str:
        return f"0x{namespace.slot + number:064x}"

    return _Scope(f"{namespace.id}:", slot, namespace.location)


def _compare_namespaces(old: Layout, new: Layout) -> list[Finding]:
    findings: list[Finding] = []
    after = {namespace.id: namespace for namespace in new.namespaces}
    for before in old.namespaces:
        now = after.get(before.id)
        moved = now is not None and now.slot != before.slot
        if now is None or moved:
            target = f"0x{now.slot:064x}" if now else "nowhere"
            findings.append(
                _finding(
                    "storage-namespace-moved" if moved else "storage-namespace-deleted",
                    f"Namespace {before.id} " + ("moved" if moved else "was removed or renamed"),
                    Severity.CRITICAL,
                    Evidence.PROVEN if moved else Evidence.SUPPORTED,
                    "Everything stored in this namespace is out of reach after the upgrade.",
                    "Keep the namespace id and its storage location.",
                    [
                        StorageChange(
                            slot=f"0x{before.slot:064x}",
                            offset=0,
                            old=before.struct.label,
                            new=None,
                            consequence=f"now read from {target}",
                        )
                    ],
                    now.location if now else before.location,
                )
            )
        if now is not None:
            findings += compare_variables(
                before.struct.members, now.struct.members, _namespace_scope(now)
            )
    return findings


def check_namespaces(layout: Layout) -> list[Finding]:
    """Problems of one version: wrong locations, and two structs in the same place."""
    findings: list[Finding] = []
    seen: dict[int, Namespace] = {}
    for namespace in layout.namespaces:
        if namespace.slot != namespace.expected_slot:
            findings.append(
                _finding(
                    "storage-namespace-location",
                    f"Namespace {namespace.id} is not stored where its id says",
                    Severity.MEDIUM,
                    Evidence.PROVEN,
                    f"The code uses slot 0x{namespace.slot:064x}, but ERC-7201 defines "
                    f"0x{namespace.expected_slot:064x} for this id. Tools that trust the "
                    "annotation look in the wrong place, and the slot may collide.",
                    "For a new namespace use the ERC-7201 location. For a deployed one keep the "
                    "location and correct the annotation.",
                    [],
                    namespace.location,
                )
            )
        other = seen.setdefault(namespace.slot, namespace)
        if other is not namespace:
            findings.append(
                _finding(
                    "storage-namespace-collision",
                    f"{other.struct.label} and {namespace.struct.label} share one namespace",
                    Severity.CRITICAL,
                    Evidence.PROVEN,
                    "Writing one struct overwrites the other.",
                    "Give each struct its own namespace id and location.",
                    [],
                    namespace.location,
                )
            )
    return findings


def compare_layouts(old: Layout, new: Layout) -> list[Finding]:
    scope = _Scope("", _decimal, None)
    findings = compare_variables(old.variables, new.variables, scope)
    return findings + _compare_namespaces(old, new) + check_namespaces(new)


def compare_with_proxy(proxy: Layout, implementation: Layout) -> list[Finding]:
    """Find implementation variables on top of variables that a custom proxy declares itself."""
    collisions: list[StorageChange] = []
    shared: list[StorageChange] = []
    scope = _Scope("", _decimal, None)
    for mine in (v for v in proxy.variables if not v.is_gap):
        for theirs in (v for v in implementation.variables if not v.is_gap):
            if not _overlaps(mine, theirs):
                continue
            same = (mine.label, mine.start) == (theirs.label, theirs.start)
            same = same and not compare_types(mine, theirs, scope, frozenset())
            position = max(mine.start, theirs.start)
            row = StorageChange(
                slot=str(position // SLOT),
                offset=position % SLOT,
                old=f"proxy: {mine}",
                new=f"implementation: {theirs}",
                consequence="shared on purpose?" if same else "each one overwrites the other",
            )
            (shared if same else collisions).append(row)
    findings = []
    if collisions:
        findings.append(
            _finding(
                "proxy-storage-collision",
                f"{proxy.contract} and the implementation use the same storage",
                Severity.CRITICAL,
                Evidence.PROVEN,
                "The proxy and the implementation run on one storage. A write by one changes the "
                "other, which can reset an initializer flag or replace the proxy admin.",
                "Store the proxy's own variables in ERC-1967 slots.",
                collisions,
                implementation.variables[0].location,
            )
        )
    if shared:
        findings.append(
            _finding(
                "proxy-storage-shared",
                f"{proxy.contract} and the implementation declare the same variables",
                Severity.MEDIUM,
                Evidence.NEEDS_CONFIRMATION,
                "Names, types and positions match, so this looks like a deliberately shared "
                "layout. It breaks as soon as one side changes.",
                "Confirm that the shared layout is intended.",
                shared,
                implementation.variables[0].location,
            )
        )
    return findings
