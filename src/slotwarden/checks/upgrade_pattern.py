"""Code that can break or hijack an upgradeable contract."""

from __future__ import annotations

from collections.abc import Iterator

from slotwarden.checks.contract import ContractView, call_name, modifier_names
from slotwarden.config import ProxyKind
from slotwarden.models import Evidence, Finding, Severity
from slotwarden.soltree import Node, walk

# The upgrade mechanism itself needs delegatecall. Names can be forged, so these uses are still
# listed, but only for information.
_MACHINERY = {
    *("UUPSUpgradeable", "ERC1967Utils", "ERC1967Upgrade", "ERC1967UpgradeUpgradeable"),
    *("Address", "AddressUpgradeable", "LowLevelCall"),
}
# Modifiers that restrict how or when a function runs, but not who may call it.
_NOT_A_GUARD = {"onlyProxy", "notDelegated", "nonReentrant", "whenNotPaused"}
_UPGRADE_FUNCTIONS = {"upgradeTo", "upgradeToAndCall"}


def _functions(view: ContractView) -> Iterator[tuple[Node, Node]]:
    """Every function that can run in the contract, with the contract or library it is in."""
    for scope in view.tree.reachable(view.node):
        if scope["nodeType"] == "FunctionDefinition":
            yield scope, scope
            continue
        for node in scope["nodes"]:
            if node["nodeType"] == "FunctionDefinition":
                yield scope, node


def _is_machinery(view: ContractView, scope: Node) -> bool:
    path = view.tree.location(scope).path.lower()
    return scope["name"] in _MACHINERY and "openzeppelin" in path


def _is_this(node: Node | None) -> bool:
    """``address(this)``"""
    if not node or node.get("nodeType") != "FunctionCall":
        return False
    arguments = node.get("arguments") or [{}]
    return node.get("kind") == "typeConversion" and arguments[0].get("name") == "this"


def _delegate_targets(function: Node) -> Iterator[tuple[Node, Node | None]]:
    """Each delegatecall in ``function`` with its target, or None if that is unknown."""
    for node in walk(function.get("body")):
        if node["nodeType"] == "YulFunctionCall":
            if node["functionName"]["name"] == "delegatecall":
                yield function, None
        elif node["nodeType"] == "FunctionCall":
            name = call_name(node)
            if name == "delegatecall":
                callee = node["expression"]
                while callee.get("nodeType") == "FunctionCallOptions":
                    callee = callee["expression"]
                yield node, callee.get("expression")
            elif name == "functionDelegateCall":
                arguments = node.get("arguments") or []
                bound = len(arguments) == 1
                yield node, node["expression"].get("expression") if bound else arguments[0]


def check_delegatecall(view: ContractView) -> list[Finding]:
    findings = []
    for scope, function in _functions(view):
        for node, target in _delegate_targets(function):
            if _is_this(target):
                continue
            parameters = {p["id"] for p in function["parameters"]["parameters"]}
            chosen = target is not None and any(
                part.get("referencedDeclaration") in parameters for part in walk(target)
            )
            external = function.get("visibility") in ("public", "external")
            open_ = chosen and external and not function["modifiers"]
            where = f"{scope['name']}.{function['name'] or function['kind']}"
            if _is_machinery(view, scope):
                severity, evidence = Severity.INFO, Evidence.NEEDS_CONFIRMATION
                title = f"{where} uses delegatecall as part of the upgrade mechanism"
            elif open_:
                severity, evidence = Severity.CRITICAL, Evidence.SUPPORTED
                title = f"{where} runs delegatecall on an address chosen by the caller"
            else:
                severity, evidence = Severity.HIGH, Evidence.NEEDS_CONFIRMATION
                title = f"{where} uses delegatecall"
            findings.append(
                view.finding(
                    "delegatecall",
                    title,
                    severity,
                    evidence,
                    "The called code can change all storage of the proxy, and can destroy the "
                    "implementation if it is run there directly.",
                    "Remove it, or allow only fixed and reviewed targets.",
                    node,
                )
            )
    return findings


def check_selfdestruct(view: ContractView) -> list[Finding]:
    findings = []
    for scope, function in _functions(view):
        for node in walk(function.get("body")):
            solidity = node["nodeType"] == "FunctionCall" and call_name(node) == "selfdestruct"
            yul = (
                node["nodeType"] == "YulFunctionCall"
                and node["functionName"]["name"] == "selfdestruct"
            )
            if solidity or yul:
                findings.append(
                    view.finding(
                        "selfdestruct",
                        f"{scope['name']}.{function['name'] or function['kind']} uses selfdestruct",
                        Severity.HIGH,
                        Evidence.SUPPORTED,
                        "On chains without EIP-6780 it can delete the implementation or the proxy. "
                        "Elsewhere it still sends away the whole balance.",
                        "Remove selfdestruct.",
                        function,
                    )
                )
    return findings


def _calls_or_checks(view: ContractView, function: Node) -> bool:
    """Whether the function restricts its caller in any way: a modifier, a check or a call."""
    if set(modifier_names(function)) - _NOT_A_GUARD:
        return True
    nodes = list(walk(function.get("body")))
    events = {id(node["eventCall"]) for node in nodes if node["nodeType"] == "EmitStatement"}
    kinds = {"FunctionCall", "IfStatement", "RevertStatement"}
    return any(node["nodeType"] in kinds and id(node) not in events for node in nodes)


def check_uups(new: ContractView, old: ContractView) -> list[Finding]:
    exposed = [
        f
        for f in new.functions
        if f["name"] in _UPGRADE_FUNCTIONS and f["visibility"] in ("public", "external")
    ]
    if not exposed:
        return [
            new.finding(
                "uups-upgrade-function-missing",
                f"{new.name} has no upgrade function",
                Severity.CRITICAL,
                Evidence.PROVEN,
                "A UUPS proxy has no upgrade function of its own. After this upgrade it can never "
                "be upgraded again.",
                "Inherit UUPSUpgradeable in the new version.",
            )
        ]
    findings = []
    if not any(f["name"] == "proxiableUUID" for f in new.functions):
        findings.append(
            new.finding(
                "uups-proxiable-uuid-missing",
                f"{new.name} has no proxiableUUID()",
                Severity.HIGH,
                Evidence.SUPPORTED,
                "OpenZeppelin proxies refuse an implementation without it, so the upgrade fails.",
                "Inherit UUPSUpgradeable in the new version.",
            )
        )
    # Without the OpenZeppelin hook, the upgrade function has to protect itself.
    guard = new.resolve("_authorizeUpgrade") or exposed[0]
    if not _calls_or_checks(new, guard):
        findings.append(
            new.finding(
                "uups-upgrade-not-protected",
                f"{guard['name']} lets anyone upgrade the proxy",
                Severity.CRITICAL,
                Evidence.PROVEN,
                "Anyone can replace the implementation and take everything the proxy controls.",
                "Restrict it, for example with onlyOwner or onlyRole.",
                guard,
            )
        )
    before = old.resolve("_authorizeUpgrade")
    if before is not None and guard["modifiers"]:
        was, now = modifier_names(before), modifier_names(guard)
        if sorted(was) != sorted(now):
            findings.append(
                new.finding(
                    "uups-upgrade-guard-changed",
                    "A different rule decides who can upgrade",
                    Severity.MEDIUM,
                    Evidence.NEEDS_CONFIRMATION,
                    f"The old version used {', '.join(was) or 'no modifier'}, the new one uses "
                    f"{', '.join(now)}.",
                    "Confirm the change, and that the new role is granted in the same upgrade.",
                    guard,
                )
            )
    return findings


def check_upgrade_pattern(new: ContractView, old: ContractView, kind: ProxyKind) -> list[Finding]:
    findings = [*check_delegatecall(new), *check_selfdestruct(new)]
    if kind is ProxyKind.UUPS:
        findings += check_uups(new, old)
    return findings
