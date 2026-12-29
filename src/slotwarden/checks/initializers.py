"""Constructors, initial values and initializer functions.

A constructor and initial values run in the context of the implementation, so a proxy never sees
what they store. Initializers replace them, and each version of a proxy runs only once.
"""

from __future__ import annotations

from collections.abc import Iterable

from slotwarden.checks.contract import LOCK_CALLS, ContractView, call_name, modifier_names
from slotwarden.models import Evidence, Finding, Severity
from slotwarden.soltree import Node, walk

_PROVEN, _SUPPORTED = Evidence.PROVEN, Evidence.SUPPORTED
_UNSURE = Evidence.NEEDS_CONFIRMATION


def _entry_points(view: ContractView, modifier: str) -> list[Node]:
    """Functions with the modifier that an external caller reaches, without overridden ones."""
    seen: set[str] = set()
    result = []
    for function in view.functions:
        callable_ = function["visibility"] in ("public", "external")
        if function["kind"] != "function" or not callable_:
            continue
        signature = str(function.get("functionSelector") or function["id"])
        if signature not in seen and modifier in modifier_names(function):
            result.append(function)
        seen.add(signature)
    return result


def _reinitializer_version(view: ContractView, function: Node) -> int | None:
    for modifier in function["modifiers"]:
        if str(modifier["modifierName"]["name"]).endswith("reinitializer"):
            arguments = modifier.get("arguments") or [{}]
            constant = view.tree.node(arguments[0].get("referencedDeclaration")) or {}
            literal = constant.get("value") if constant.get("constant") else arguments[0]
            value = str((literal or {}).get("value") or "")
            return int(value) if value.isdigit() else None
    return None


def check_state_setup(view: ContractView) -> list[Finding]:
    findings = []
    for variable in view.variables:
        fixed = variable.get("constant") or variable.get("mutability") in ("constant", "immutable")
        if fixed or variable.get("mutability") == "transient" or not variable.get("value"):
            continue
        findings.append(
            view.finding(
                "state-variable-initial-value",
                f"{variable['name']} has an initial value that the proxy never gets",
                Severity.HIGH,
                _PROVEN,
                "The value is written to the storage of the implementation. Behind the proxy the "
                "variable keeps its old value, or zero.",
                "Make it constant, or set it in an initializer.",
                variable,
            )
        )
    for constructor in view.constructors:
        written = sorted(_state_writes(view, constructor))
        if written:
            findings.append(
                view.finding(
                    "constructor-writes-state",
                    f"The constructor sets {', '.join(written)}, which the proxy never gets",
                    Severity.HIGH,
                    _PROVEN,
                    "The constructor writes to the storage of the implementation, not of the "
                    "proxy.",
                    "Move this to an initializer. Keep only _disableInitializers() here.",
                    constructor,
                )
            )
    return findings


def _state_writes(view: ContractView, function: Node) -> set[str]:
    """State variables that ``function`` assigns itself."""
    names = set()
    for node in walk(function.get("body")):
        if node["nodeType"] == "Assignment":
            target = node["leftHandSide"]
        elif node["nodeType"] == "UnaryOperation" and node["operator"] in ("++", "--", "delete"):
            target = node["subExpression"]
        elif node["nodeType"] == "FunctionCall" and call_name(node) == "push":
            target = node["expression"]
        else:
            continue
        for part in target.get("components") or [target]:
            while part and part.get("nodeType") in ("IndexAccess", "MemberAccess"):
                part = part.get("baseExpression") or part.get("expression")
            variable = view.tree.node((part or {}).get("referencedDeclaration")) or {}
            if variable.get("stateVariable") and variable.get("mutability") == "mutable":
                names.add(str(variable["name"]))
    return names


def _is_locked(view: ContractView) -> bool:
    if any("initializer" in modifier_names(c) for c in view.constructors):
        return True
    return any(
        node["nodeType"] == "FunctionCall" and call_name(node) in LOCK_CALLS
        for constructor in view.constructors
        for node in walk(constructor.get("body"))
    )


def check_lock(view: ContractView) -> list[Finding]:
    entries = _entry_points(view, "initializer") + _entry_points(view, "reinitializer")
    if not entries or _is_locked(view):
        return []
    return [
        view.finding(
            "implementation-not-locked",
            f"Anyone can initialise the {view.name} implementation itself",
            Severity.MEDIUM,
            _SUPPORTED,
            "An attacker can become owner of the implementation contract. That is harmful if it "
            "can then run delegatecall or selfdestruct, or if users mistake it for the proxy.",
            "Call _disableInitializers() in the constructor.",
            entries[0],
        )
    ]


def _initializer_name(base: str) -> str:
    """``OwnableUpgradeable`` is set up by ``__Ownable_init``."""
    return f"__{base.removesuffix('Upgradeable')}_init"


def _parent_initializers(view: ContractView) -> dict[str, list[Node]]:
    """Base contract name -> its non-empty ``__Base_init`` functions."""
    result: dict[str, list[Node]] = {}
    for contract in view.lineage[1:]:
        names = {
            name + suffix
            for name in (_initializer_name(contract["name"]), f"__{contract['name']}_init")
            for suffix in ("", "_unchained")
        }
        found = [
            node
            for node in contract["nodes"]
            if node["nodeType"] == "FunctionDefinition"
            and node["name"] in names
            and (node.get("body") or {}).get("statements")
        ]
        if found:
            result[contract["name"]] = found
    return result


def _own_initializer(functions: Iterable[Node]) -> list[Node]:
    """Prefer ``_unchained``, which holds the base's own setup and is reached either way."""
    items = list(functions)
    return [f for f in items if f["name"].endswith("_unchained")] or items


def check_parents(new: ContractView, old: ContractView) -> list[Finding]:
    initial = _entry_points(new, "initializer")
    again = _entry_points(new, "reinitializer")
    if not initial and not again:
        return []
    from_initial, from_again = new.called_from(initial), new.called_from(again)
    old_bases = {contract["name"] for contract in old.lineage}
    findings = []
    for base, functions in _parent_initializers(new).items():
        ids = {f["id"] for f in _own_initializer(functions)}
        is_new, setup = base not in old_bases, _initializer_name(base)
        if ids & from_again or (ids & from_initial and not is_new):
            continue
        if is_new and ids & from_initial:
            findings.append(
                new.finding(
                    "new-parent-not-reinitialized",
                    f"New base contract {base} is only set up by initialize()",
                    Severity.HIGH,
                    _SUPPORTED,
                    "A deployed proxy has already run initialize() and cannot run it again, so "
                    f"{base} stays without its initial state after the upgrade.",
                    f"Call {setup} in a reinitializer that runs with the upgrade.",
                    functions[0],
                )
            )
        elif is_new:
            findings.append(
                new.finding(
                    "parent-initializer-not-called",
                    f"No initializer calls {setup}",
                    Severity.HIGH,
                    _SUPPORTED,
                    f"The state of {base}, such as an owner or a role, is never set.",
                    f"Call {setup} in a reinitializer that runs with the upgrade.",
                    functions[0],
                )
            )
        else:
            called_before = _called_in(old, base)
            findings.append(
                new.finding(
                    "parent-initializer-not-called",
                    f"No initializer calls {setup}",
                    Severity.LOW if called_before else Severity.HIGH,
                    _UNSURE if called_before else _SUPPORTED,
                    "The deployed proxy already ran it in the old version, but a new deployment "
                    "would miss it."
                    if called_before
                    else f"The state of {base}, such as an owner or a role, is never set.",
                    f"Call {setup} in the initializer.",
                    functions[0],
                )
            )
    return findings


def _called_in(view: ContractView, base: str) -> bool:
    functions = _parent_initializers(view).get(base, [])
    entries = _entry_points(view, "initializer") + _entry_points(view, "reinitializer")
    ids = {f["id"] for f in _own_initializer(functions)}
    return bool(ids & view.called_from(entries))


def check_presence(new: ContractView, old: ContractView) -> list[Finding]:
    def entries(view: ContractView) -> list[Node]:
        return _entry_points(view, "initializer") + _entry_points(view, "reinitializer")

    has_state = any(v.get("mutability") == "mutable" for v in new.variables)
    if entries(new) or not (has_state or _parent_initializers(new)):
        return []
    unprotected = [
        f
        for f in new.functions
        if f["visibility"] in ("public", "external") and f["name"].lower().startswith("init")
    ]
    if unprotected:
        return [
            new.finding(
                "initializer-not-protected",
                f"{unprotected[0]['name']}() can be called more than once",
                Severity.HIGH,
                _UNSURE,
                "Without the initializer modifier anyone may be able to run it again and take "
                "over the contract.",
                "Add the initializer modifier, or another guard that only lets it run once.",
                unprotected[0],
            )
        ]
    was_there = bool(entries(old))
    return [
        new.finding(
            "initializer-missing",
            f"{new.name} has no initializer",
            Severity.LOW if was_there else Severity.MEDIUM,
            _UNSURE,
            "Deployed proxies keep their state, but a new deployment cannot be set up."
            if was_there
            else "The contract has state, and nothing sets its initial values behind a proxy.",
            "Add an initializer function.",
        )
    ]


def check_versions(new: ContractView, old: ContractView) -> list[Finding]:
    old_functions = _entry_points(old, "reinitializer")
    old_versions = {f["name"]: _reinitializer_version(old, f) for f in old_functions}
    used = max([1, *(v for v in old_versions.values() if v)])
    findings = []
    fresh: dict[int, str] = {}
    for function in _entry_points(new, "reinitializer"):
        name, version = function["name"], _reinitializer_version(new, function)
        if version is not None and old_versions.get(name) == version:
            continue
        if version is None:
            findings.append(
                new.finding(
                    "reinitializer-version-unknown",
                    f"The reinitializer version of {name}() is not a plain number",
                    Severity.MEDIUM,
                    _UNSURE,
                    f"It must be greater than {used}, the highest version used so far.",
                    "Confirm the value, or use a number or a constant.",
                    function,
                )
            )
        elif version <= used:
            findings.append(
                new.finding(
                    "reinitializer-version-too-low",
                    f"{name}() uses reinitializer({version}), but version {used} is already used",
                    Severity.HIGH,
                    _SUPPORTED,
                    "The call reverts on every proxy that ran the earlier version, so the new "
                    "state is never set.",
                    f"Use reinitializer({used + 1}).",
                    function,
                )
            )
        elif version in fresh:
            findings.append(
                new.finding(
                    "reinitializer-version-repeated",
                    f"{fresh[version]}() and {name}() both use reinitializer({version})",
                    Severity.HIGH,
                    _SUPPORTED,
                    "Only one of them can ever run.",
                    "Combine them, or give them consecutive versions.",
                    function,
                )
            )
        else:
            fresh[version] = name
            findings.append(
                new.finding(
                    "reinitializer-must-run",
                    f"{name}() has to be called together with the upgrade",
                    Severity.INFO,
                    _UNSURE,
                    "Between the upgrade and this call anyone may be able to call it first.",
                    "Pass the call to upgradeToAndCall, so both happen in one transaction.",
                    function,
                )
            )
    return findings


def check_initializers(new: ContractView, old: ContractView) -> list[Finding]:
    return [
        *check_state_setup(new),
        *check_lock(new),
        *check_presence(new, old),
        *check_parents(new, old),
        *check_versions(new, old),
    ]
