"""Storage layout of a contract: ordinary variables and ERC-7201 namespaces.

Ordinary variables come from solc's ``storageLayout``. solc does not report namespaced structs, so
their layout is computed from the AST with the packing rules of the Solidity documentation.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any

from slotwarden.errors import BuildError
from slotwarden.models import Location
from slotwarden.soltree import Node, SourceTree, documentation, walk
from slotwarden.storage.keccak import erc7201_slot

SLOT = 32
_AST_ID = re.compile(r"\)(\d+)(?:_storage)?$")
_ARRAY_LENGTH = re.compile(r"\$(\d+|dyn)_storage(?:_ptr)?$")
_GAP = re.compile(r"_+gap([_A-Z0-9].*)?")
_NAMESPACE = re.compile(r"@custom:storage-location\s+erc7201:(\S+)")


class Kind(Enum):
    VALUE = auto()
    ADDRESS = auto()
    ENUM = auto()
    BYTES = auto()
    STRUCT = auto()
    ARRAY = auto()
    DYNAMIC_ARRAY = auto()
    MAPPING = auto()


@dataclass(eq=False)
class Type:
    kind: Kind
    label: str
    size: int
    members: list[Variable] = field(default_factory=list)
    values: list[str] = field(default_factory=list)
    key: Type | None = None
    base: Type | None = None
    """Element type of an array, or value type of a mapping."""
    length: int = 0

    @property
    def aligned(self) -> bool:
        """Structs and arrays start a new slot, and so does whatever follows them."""
        return self.kind in (Kind.STRUCT, Kind.ARRAY)


@dataclass(eq=False)
class Variable:
    label: str
    type: Type
    slot: int
    offset: int
    declared_in: str = ""
    location: Location | None = None

    @property
    def start(self) -> int:
        return self.slot * SLOT + self.offset

    @property
    def end(self) -> int:
        return self.start + self.type.size

    @property
    def is_gap(self) -> bool:
        return self.type.kind is Kind.ARRAY and _GAP.fullmatch(self.label) is not None

    def __str__(self) -> str:
        return f"{self.type.label} {self.label}"


@dataclass(eq=False)
class Namespace:
    id: str
    slot: int
    """Where the code reads the struct from, or the ERC-7201 slot if that is not a literal."""
    expected_slot: int
    struct: Type
    location: Location


@dataclass(eq=False)
class Layout:
    contract: str
    variables: list[Variable]
    namespaces: list[Namespace]


def _slots(size: int) -> int:
    return -(-size // SLOT)


def array_size(base: Type, length: int) -> int:
    if base.size > SLOT // 2 or base.aligned:
        return _slots(base.size) * length * SLOT
    return _slots_for_packed(length, SLOT // base.size) * SLOT


def _slots_for_packed(length: int, per_slot: int) -> int:
    return -(-length // per_slot)


def _elementary(name: str) -> Type:
    if name.startswith("address"):
        return Type(Kind.ADDRESS, "address", 20)
    if name in ("bytes", "string"):
        return Type(Kind.BYTES, name, SLOT)
    if name == "bool":
        return Type(Kind.VALUE, name, 1)
    name = {"uint": "uint256", "int": "int256", "byte": "bytes1"}.get(name, name)
    match = re.fullmatch(r"(u?int|bytes)(\d+)", name)
    if match is None:
        raise BuildError(f"unsupported storage type: {name}")
    width = int(match.group(2))
    return Type(Kind.VALUE, name, width if match.group(1) == "bytes" else width // 8)


class _AstTypes:
    """Types built from AST nodes."""

    def __init__(self, tree: SourceTree) -> None:
        self._tree = tree
        self._structs: dict[int, Type] = {}

    def of(self, node: Node) -> Type:
        kind = node["nodeType"]
        if kind == "ElementaryTypeName":
            return _elementary(node["name"])
        if kind == "Mapping":
            key, value = self.of(node["keyType"]), self.of(node["valueType"])
            label = f"mapping({key.label} => {value.label})"
            return Type(Kind.MAPPING, label, SLOT, key=key, base=value)
        if kind == "ArrayTypeName":
            base = self.of(node["baseType"])
            match = _ARRAY_LENGTH.search(node["typeDescriptions"]["typeIdentifier"])
            if match is None:
                raise BuildError("cannot read an array length from the AST")
            if match.group(1) == "dyn":
                return Type(Kind.DYNAMIC_ARRAY, f"{base.label}[]", SLOT, base=base)
            length = int(match.group(1))
            size = array_size(base, length)
            return Type(Kind.ARRAY, f"{base.label}[{length}]", size, base=base, length=length)
        if kind == "FunctionTypeName":
            size = 24 if node["visibility"] == "external" else 8
            return Type(Kind.VALUE, node["typeDescriptions"]["typeString"], size)
        if kind == "UserDefinedTypeName":
            return self.declared(node["referencedDeclaration"])
        raise BuildError(f"unsupported type in storage: {kind}")

    def declared(self, node_id: int) -> Type:
        node = self._tree.node(node_id)
        if node is None:
            raise BuildError("the AST refers to an unknown type")
        kind = node["nodeType"]
        if kind == "ContractDefinition":
            return Type(Kind.ADDRESS, node["name"], 20)
        if kind == "EnumDefinition":
            values = [member["name"] for member in node["members"]]
            return Type(Kind.ENUM, f"enum {node['canonicalName']}", 1, values=values)
        if kind == "UserDefinedValueTypeDefinition":
            return self.of(node["underlyingType"])
        if kind == "StructDefinition":
            return self.struct(node)
        raise BuildError(f"unsupported type in storage: {kind}")

    def struct(self, node: Node) -> Type:
        if node["id"] in self._structs:
            return self._structs[node["id"]]
        result = Type(Kind.STRUCT, f"struct {node['canonicalName']}", 0)
        # Registered before its members, because a struct may contain a mapping to itself.
        self._structs[node["id"]] = result
        position = 0
        for member in node["members"]:
            type_ = self.of(member["typeName"])
            room = SLOT - position % SLOT
            if type_.aligned or (room != SLOT and type_.size > room):
                position = _slots(position) * SLOT
            result.members.append(
                Variable(
                    member["name"],
                    type_,
                    position // SLOT,
                    position % SLOT,
                    location=self._tree.location(member),
                )
            )
            position += type_.size
            if type_.aligned:
                position = _slots(position) * SLOT
        result.size = max(_slots(position), 1) * SLOT
        return result


class _SolcTypes:
    """Types built from the ``types`` table of solc's ``storageLayout``."""

    def __init__(self, table: dict[str, Any], tree: SourceTree) -> None:
        self._table = table
        self._tree = tree
        self._ast = _AstTypes(tree)
        self._cache: dict[str, Type] = {}

    def of(self, type_id: str) -> Type:
        if type_id not in self._cache:
            self._build(type_id)
        return self._cache[type_id]

    def _build(self, type_id: str) -> None:
        entry = self._table[type_id]
        label, size = entry["label"], int(entry["numberOfBytes"])
        head = type_id.partition("(")[0]
        if "members" in entry:
            result = Type(Kind.STRUCT, label, size)
            self._cache[type_id] = result
            result.members = [self.variable(member) for member in entry["members"]]
            return
        if entry["encoding"] == "mapping":
            result = Type(Kind.MAPPING, label, size)
            self._cache[type_id] = result
            result.key, result.base = self.of(entry["key"]), self.of(entry["value"])
            return
        if entry["encoding"] == "dynamic_array":
            result = Type(Kind.DYNAMIC_ARRAY, label, size)
            self._cache[type_id] = result
            result.base = self.of(entry["base"])
            return
        if "base" in entry:
            match = re.search(r"\[(\d+)\]$", label)
            length = int(match.group(1)) if match else 0
            result = Type(Kind.ARRAY, label, size, base=self.of(entry["base"]), length=length)
        elif entry["encoding"] == "bytes":
            result = Type(Kind.BYTES, label, size)
        elif head in ("t_enum", "t_userDefinedValueType"):
            match = _AST_ID.search(type_id)
            if match is None:
                raise BuildError(f"unexpected type id: {type_id}")
            declared = self._ast.declared(int(match.group(1)))
            result = Type(declared.kind, label, size, values=declared.values)
            if head == "t_userDefinedValueType":
                result = Type(declared.kind, declared.label, size)
        elif head in ("t_address", "t_address_payable", "t_contract"):
            result = Type(Kind.ADDRESS, label, size)
        else:
            result = Type(Kind.VALUE, label, size)
        self._cache[type_id] = result

    def variable(self, entry: dict[str, Any]) -> Variable:
        node = self._tree.node(entry["astId"])
        owner = self._tree.owner(entry["astId"])
        return Variable(
            entry["label"],
            self.of(entry["type"]),
            int(entry["slot"]),
            int(entry["offset"]),
            declared_in=owner.get("name", "") if owner else "",
            location=self._tree.location(node) if node else None,
        )


def _literal_slot(tree: SourceTree, struct: Node, scope: Iterable[Node]) -> int | None:
    """Find the constant that the accessor of a namespaced struct assigns to ``$.slot``."""
    for function in scope:
        if function["nodeType"] != "FunctionDefinition":
            continue
        returned = [
            parameter.get("typeName", {}).get("referencedDeclaration")
            for parameter in function["returnParameters"]["parameters"]
        ]
        if struct["id"] not in returned:
            continue
        for node in walk(function.get("body")):
            references = [node.get("referencedDeclaration")]
            references += [r.get("declaration") for r in node.get("externalReferences") or []]
            for reference in references:
                constant = tree.node(reference) or {}
                value = constant.get("value") if constant.get("constant") else None
                if isinstance(value, dict) and value.get("nodeType") == "Literal":
                    text = str(value.get("value"))
                    if re.fullmatch(r"0x[0-9a-fA-F]{1,64}", text):
                        return int(text, 16)
    return None


def _namespaces(tree: SourceTree, contract: Node) -> list[Namespace]:
    types = _AstTypes(tree)
    scopes = tree.reachable(contract)
    functions = [node for scope in scopes for node in walk(scope)]
    result = []
    for node in functions:
        if node["nodeType"] != "StructDefinition":
            continue
        match = _NAMESPACE.search(documentation(node))
        if match is None:
            continue
        expected = erc7201_slot(match.group(1))
        actual = _literal_slot(tree, node, functions)
        slot = expected if actual is None else actual
        result.append(
            Namespace(match.group(1), slot, expected, types.struct(node), tree.location(node))
        )
    return result


def read_layout(tree: SourceTree, qualified_name: str) -> Layout:
    path, _, name = qualified_name.rpartition(":")
    contract = tree.contract(qualified_name)
    # forge leaves the field out when a contract has no ordinary variables.
    raw = tree.unit.contracts[path][name].get("storageLayout") or {}
    types = _SolcTypes(raw.get("types") or {}, tree)
    variables = [types.variable(entry) for entry in raw.get("storage") or []]
    declared = _count_stored(tree, contract)
    if len(variables) != declared:
        raise BuildError(
            f"the storage layout of {qualified_name} is incomplete: "
            f"{declared} variables declared, {len(variables)} in the compiler output"
        )
    return Layout(qualified_name, variables, _namespaces(tree, contract))


def _count_stored(tree: SourceTree, contract: Node) -> int:
    return sum(
        node["nodeType"] == "VariableDeclaration"
        and node.get("mutability", "mutable") == "mutable"
        and node.get("storageLocation") != "transient"
        for base in tree.linearized(contract)
        for node in base["nodes"]
    )
