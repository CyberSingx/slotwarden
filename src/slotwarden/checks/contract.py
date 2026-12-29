"""What the checks need to know about one contract."""

from __future__ import annotations

from collections.abc import Iterable
from functools import cached_property

from slotwarden.models import Evidence, Finding, Severity
from slotwarden.soltree import Node, SourceTree, walk

LOCK_CALLS = {"_disableInitializers"}


def modifier_names(function: Node) -> list[str]:
    return [str(m["modifierName"]["name"]).rpartition(".")[2] for m in function["modifiers"]]


def call_name(call: Node) -> str:
    """Name of the called function, without the object or contract in front of it."""
    callee = call.get("expression") or {}
    while callee.get("nodeType") == "FunctionCallOptions":
        callee = callee.get("expression") or {}
    return str(callee.get("memberName") or callee.get("name") or "")


class ContractView:
    def __init__(self, tree: SourceTree, qualified_name: str) -> None:
        self.tree = tree
        self.qualified_name = qualified_name
        self.node = tree.contract(qualified_name)
        self.lineage = tree.linearized(self.node)

    @property
    def name(self) -> str:
        return str(self.node["name"])

    @cached_property
    def functions(self) -> list[Node]:
        """Every function in the inheritance chain, most derived first."""
        return [
            node
            for contract in self.lineage
            for node in contract["nodes"]
            if node["nodeType"] == "FunctionDefinition"
        ]

    @cached_property
    def constructors(self) -> list[Node]:
        return [f for f in self.functions if f["kind"] == "constructor"]

    @cached_property
    def variables(self) -> list[Node]:
        return [
            node
            for contract in self.lineage
            for node in contract["nodes"]
            if node["nodeType"] == "VariableDeclaration"
        ]

    def resolve(self, name: str) -> Node | None:
        """The implementation that a call by name reaches, after overrides."""
        return next((f for f in self.functions if f["name"] == name and f.get("body")), None)

    def called_from(self, functions: Iterable[Node]) -> set[int]:
        """Ids of all functions that run when one of ``functions`` runs, including itself.

        Virtual calls are followed to the most derived override as well as to the referenced
        function, so the result can be too large but not too small.
        """
        seen: set[int] = set()
        queue = list(functions)
        while queue:
            function = queue.pop()
            if function["id"] in seen:
                continue
            seen.add(function["id"])
            for node in walk([function.get("body"), function.get("modifiers")]):
                target = self.tree.node(node.get("referencedDeclaration"))
                if target is None:
                    continue
                if target["nodeType"] == "ModifierDefinition":
                    queue.append({**target, "modifiers": []})
                if target["nodeType"] == "FunctionDefinition":
                    queue.append(target)
                    override = self.resolve(target["name"]) if target["name"] else None
                    if override and _same_parameters(override, target):
                        queue.append(override)
        return seen

    def finding(
        self,
        rule: str,
        title: str,
        severity: Severity,
        evidence: Evidence,
        impact: str,
        recommendation: str,
        node: Node | None = None,
    ) -> Finding:
        return Finding(
            rule=rule,
            title=title,
            severity=severity,
            evidence=evidence,
            impact=impact,
            recommendation=recommendation,
            location=self.tree.location(node or self.node),
        )


def _same_parameters(first: Node, second: Node) -> bool:
    def types(function: Node) -> list[str]:
        parameters = function["parameters"]["parameters"]
        return [p["typeDescriptions"]["typeString"] for p in parameters]

    return types(first) == types(second)
