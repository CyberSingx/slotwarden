import random

import pytest
from conftest import compile_sources, needs_solc

from slotwarden.errors import BuildError
from slotwarden.models import Severity
from slotwarden.soltree import SourceTree
from slotwarden.storage.compare import (
    _decimal,
    _Scope,
    compare_layouts,
    compare_variables,
    compare_with_proxy,
)
from slotwarden.storage.keccak import erc7201_slot, keccak256
from slotwarden.storage.layout import SLOT, Kind, Type, Variable, read_layout


def layout(folder, source, name="V"):
    unit = compile_sources(folder, {"src/V.sol": source})
    return read_layout(SourceTree(unit, folder), f"src/V.sol:{name}")


def compare(tmp_path, old, new):
    return compare_layouts(layout(tmp_path / "old", old), layout(tmp_path / "new", new))


def contract(body, before=""):
    return f"{before} contract V {{ {body} }}"


BASE = "contract Base {{ uint256 a; {0} }}"
ENUM = "enum K {{ {0} }}"

UNSAFE = {
    "insert first": (contract("uint256 a; address b;"), contract("uint256 x; uint256 a; address b;"), "storage-inserted"),
    "insert packed": (contract("uint128 a; uint64 b;"), contract("uint128 a; uint64 x; uint64 b;"), "storage-inserted"),
    "delete middle": (contract("uint256 a; uint256 b; uint256 c;"), contract("uint256 a; uint256 c;"), "storage-deleted"),
    "delete and reuse": (contract("uint256 a; mapping(address => uint256) b;"), contract("uint256 a; address x;"), "storage-replaced"),
    "reorder": (contract("uint256 a; address b;"), contract("address b; uint256 a;"), "storage-reordered"),
    "reorder packed": (contract("uint128 a; uint128 b;"), contract("uint128 b; uint128 a;"), "storage-reordered"),
    "narrow": (contract("uint256 a;"), contract("uint128 a;"), "storage-retyped"),
    "narrow and fill": (contract("uint256 a;"), contract("uint128 a; uint128 x;"), "storage-inserted"),
    "widen and displace": (contract("uint128 a; uint128 b;"), contract("uint256 a; uint128 b;"), "storage-retyped"),
    "sign change": (contract("uint256 a;"), contract("int256 a;"), "storage-retyped"),
    "mapping to value": (contract("mapping(address => uint256) a;"), contract("uint256 a;"), "storage-retyped"),
    "mapping key": (contract("mapping(address => uint256) a;"), contract("mapping(uint256 => uint256) a;"), "storage-retyped"),
    "mapping value": (contract("mapping(address => uint256) a;"), contract("mapping(address => int256) a;"), "storage-retyped"),
    "array shorter": (contract("uint256[4] a;"), contract("uint256[2] a;"), "storage-retyped"),
    "array element size": (contract("uint128[] a;"), contract("uint256[] a;"), "storage-retyped"),
    "value type": (contract("P a;", "type P is uint128;"), contract("P a;", "type P is int128;"), "storage-retyped"),
    "enum insert": (contract("K a;", ENUM.format("A, B")), contract("K a;", ENUM.format("A, X, B")), "storage-enum-changed"),
    "enum reorder": (contract("K a;", ENUM.format("A, B")), contract("K a;", ENUM.format("B, A")), "storage-enum-changed"),
    "enum remove": (contract("K a;", ENUM.format("A, B")), contract("K a;", ENUM.format("A")), "storage-enum-changed"),
    "enum key": (
        contract("mapping(K => uint256) a;", ENUM.format("A, B")),
        contract("mapping(K => uint256) a;", ENUM.format("B, A")),
        "storage-enum-changed",
    ),
    "struct insert in mapping": (
        contract("struct S { uint256 a; uint256 b; } mapping(address => S) m;"),
        contract("struct S { uint256 x; uint256 a; uint256 b; } mapping(address => S) m;"),
        "storage-inserted",
    ),
    "struct reorder nested": (
        contract("struct T { uint128 a; uint128 b; } struct S { T t; } mapping(uint256 => S[]) m;"),
        contract("struct T { uint128 b; uint128 a; } struct S { T t; } mapping(uint256 => S[]) m;"),
        "storage-reordered",
    ),
    "struct grows in array": (
        contract("struct S { uint256 a; } S[] m;"),
        contract("struct S { uint256 a; uint256 b; } S[] m;"),
        "storage-retyped",
    ),
    "struct grows inline": (
        contract("struct S { uint256 a; } S s; uint256 z;"),
        contract("struct S { uint256 a; uint256 b; } S s; uint256 z;"),
        "storage-retyped",
    ),
    "gap not reduced": (
        contract("uint256 z;", BASE.format("uint256[5] __gap;")).replace("V {", "V is Base {"),
        contract("uint256 z;", BASE.format("uint256 b; uint256[5] __gap;")).replace("V {", "V is Base {"),
        "storage-gap-mismatch",
    ),
    "gap reduced too much": (
        contract("uint256 z;", BASE.format("uint256[5] __gap;")).replace("V {", "V is Base {"),
        contract("uint256 z;", BASE.format("uint256 b; uint256[3] __gap;")).replace("V {", "V is Base {"),
        "storage-gap-mismatch",
    ),
    "gap wrong for packed": (
        contract("uint256 z;", "contract Base { uint128 a; uint256[5] __gap; }").replace("V {", "V is Base {"),
        contract("uint256 z;", "contract Base { uint128 a; uint128 b; uint256[4] __gap; }").replace("V {", "V is Base {"),
        "storage-gap-mismatch",
    ),
    "base grows without gap": (
        contract("uint256 z;", BASE.format("")).replace("V {", "V is Base {"),
        contract("uint256 z;", BASE.format("uint256 b;")).replace("V {", "V is Base {"),
        "storage-inserted",
    ),
    "inheritance order": (
        "contract A { uint256 a; } contract B { address b; } contract V is A, B { uint256 z; }",
        "contract A { uint256 a; } contract B { address b; } contract V is B, A { uint256 z; }",
        "storage-inheritance-order",
    ),
    "new base first": (
        "contract A { uint256 a; } contract V is A { uint256 z; }",
        "contract A { uint256 a; } contract N { uint256 n; } contract V is N, A { uint256 z; }",
        "storage-inserted",
    ),
}  # fmt: skip

SAFE = {
    "identical": (contract("uint256 a;"), contract("uint256 a;")),
    "append": (contract("uint256 a;"), contract("uint256 a; address b; bool c;")),
    "append packed": (contract("uint128 a;"), contract("uint128 a; uint64 b;")),
    "gap": (
        contract("uint256 z;", BASE.format("uint256[5] __gap;")).replace("V {", "V is Base {"),
        contract("uint256 z;", BASE.format("uint256 b; address c; uint256[3] __gap;")).replace("V {", "V is Base {"),
    ),
    "enum append": (contract("K a;", ENUM.format("A")), contract("K a;", ENUM.format("A, B"))),
    "struct append in mapping": (
        contract("struct S { uint256 a; } mapping(address => S) m; uint256 z;"),
        contract("struct S { uint256 a; uint256 b; } mapping(address => S) m; uint256 z;"),
    ),
    "array grows at the end": (contract("uint256[2] a;"), contract("uint256[3] a;")),
    "contract to address": ("contract T {} " + contract("T a;"), contract("address a;")),
    "value type to its base": (contract("P a;", "type P is uint128;"), contract("uint128 a;")),
    "recursive struct": (
        contract("struct S { mapping(uint256 => S) s; uint256 a; } S s;"),
        contract("struct S { mapping(uint256 => S) s; uint256 a; } S s; uint256 b;"),
    ),
    "same name in two bases": (
        "contract A { uint256 private x; } contract B { bool private x; } contract V is A, B {}",
        "contract A { uint256 private x; } contract B { bool private x; } contract V is A, B { uint256 y; }",
    ),
    "constants and immutables": (
        contract("uint256 a;"),
        contract("uint256 constant C = 1; uint256 immutable I = 2; uint256 a;"),
    ),
}  # fmt: skip


@needs_solc
@pytest.mark.parametrize("name", UNSAFE)
def test_unsafe_changes_block(tmp_path, name):
    old, new, rule = UNSAFE[name]
    findings = compare(tmp_path, old, new)
    blocking = {f.rule for f in findings if f.blocking}
    assert rule in blocking, findings
    row = next(f for f in findings if f.rule == rule).storage[0]
    assert row.slot and row.consequence and row.old


@needs_solc
@pytest.mark.parametrize("name", SAFE)
def test_safe_changes_do_not_block(tmp_path, name):
    findings = compare(tmp_path, *SAFE[name])
    assert [f for f in findings if f.severity.rank <= Severity.MEDIUM.rank] == []


@needs_solc
@pytest.mark.parametrize(
    ("old", "new", "rule"),
    [
        (contract("uint256 a;"), contract("uint256 b;"), "storage-renamed"),
        (contract("uint256 a; uint256 b;"), contract("uint256 a;"), "storage-deleted"),
        (contract("uint128 a;"), contract("uint256 a;"), "storage-retyped"),
        (contract("K a;", ENUM.format("A, B")), contract("K a;", ENUM.format("A, C")), "storage-enum-changed"),
    ],
)  # fmt: skip
def test_unclear_changes_need_confirmation(tmp_path, old, new, rule):
    findings = compare(tmp_path, old, new)
    assert [f.rule for f in findings] == [rule]
    assert findings[0].needs_confirmation


@needs_solc
def test_displacement_lists_every_variable_once(tmp_path):
    old = contract("uint256 a; uint256 b; uint256 c;")
    new = contract("uint256 x; uint256 a; uint256 b; uint256 c;")
    (finding,) = compare(tmp_path, old, new)
    assert [(r.slot, r.old, r.new) for r in finding.storage] == [
        ("0", "uint256 a", "uint256 x"),
        ("1", "uint256 b", "uint256 a"),
        ("2", "uint256 c", "uint256 b"),
    ]
    assert finding.location.line == 3


NAMESPACED = """
contract V {{
    /// @custom:storage-location erc7201:{id}
    struct Main {{ {members} }}
    bytes32 private constant LOCATION = {slot};
    function _main() private pure returns (Main storage $) {{ assembly {{ $.slot := LOCATION }} }}
    function f() external view returns (uint256) {{ return _main().a; }}
}}
"""


def namespaced(members, id="demo.main", slot=None):
    location = f"0x{erc7201_slot(id) if slot is None else slot:064x}"
    return NAMESPACED.format(members=members, id=id, slot=location)


@needs_solc
@pytest.mark.parametrize(
    ("new", "rules"),
    [
        (namespaced("uint256 a; bool b;"), ["storage-appended"]),
        (namespaced("bool b; uint256 a;"), ["storage-inserted"]),
        (namespaced("uint256 a;", id="demo.other"), ["storage-namespace-deleted"]),
        (
            namespaced("uint256 a;", slot=0x1200),
            ["storage-namespace-moved", "storage-namespace-location"],
        ),
    ],
)
def test_namespaces(tmp_path, new, rules):
    findings = compare(tmp_path, namespaced("uint256 a;"), new)
    assert [f.rule for f in findings] == rules
    if rules == ["storage-inserted"]:
        assert findings[0].storage[0].slot == f"0x{erc7201_slot('demo.main'):064x}"


@needs_solc
def test_two_structs_in_one_namespace(tmp_path):
    source = """contract V {
        /// @custom:storage-location erc7201:x
        struct A { uint256 a; }
        /// @custom:storage-location erc7201:x
        struct B { uint256 b; }
    }"""
    assert "storage-namespace-collision" in [f.rule for f in compare(tmp_path, source, source)]


@needs_solc
def test_computed_struct_layout_matches_solc(tmp_path):
    source = """
    type P is uint96;
    contract V {
        enum K { A, B }
        struct Inner { uint8 a; address b; uint128[3] c; bool d; }
        /// @custom:storage-location erc7201:x
        struct Main {
            bool a; P b; K c; address d; Inner e; bytes3 f; uint64[5] g; uint40[7][2] h; string i;
            uint8 j; mapping(address => Inner) k; Inner[] l; V m; function() external n; int8 o;
            address[3] p; uint16 q; function() internal r; bytes32 s; Inner[2] t; uint8 u;
        }
        Main main;
    }"""
    result = layout(tmp_path, source)

    def flat(type_, depth=0):
        inner = [flat(m.type, depth + 1) for m in type_.members] if depth < 3 else []
        places = [(m.label, m.slot, m.offset) for m in type_.members]
        return type_.kind, type_.size, places, inner

    assert flat(result.namespaces[0].struct) == flat(result.variables[0].type)


@needs_solc
def test_proxy_collision_like_audius(tmp_path):
    proxy = layout(tmp_path / "p", "contract P { address private proxyAdmin; }", "P")
    implementation = layout(
        tmp_path / "i", contract("bool initialized; bool initializing; uint256 x;")
    )
    (finding,) = compare_with_proxy(proxy, implementation)
    assert (finding.rule, finding.blocking) == ("proxy-storage-collision", True)
    assert [row.offset for row in finding.storage] == [0, 1]


@needs_solc
def test_shared_or_separate_proxy_storage(tmp_path):
    same = "contract {} {{ address admin; {} }}"
    proxy = layout(tmp_path / "p", same.format("P", ""), "P")
    shared = compare_with_proxy(proxy, layout(tmp_path / "a", same.format("V", "uint256 x;")))
    assert [(f.rule, f.blocking) for f in shared] == [("proxy-storage-shared", False)]
    empty = layout(tmp_path / "b", "contract P { uint256 constant C = 1; }", "P")
    assert compare_with_proxy(empty, layout(tmp_path / "c", contract("uint256 a;"))) == []


@needs_solc
def test_missing_compiler_layout(tmp_path):
    """forge omits an empty layout, but a layout that should not be empty is an error."""

    def read(folder, source):
        unit = compile_sources(folder, {"src/V.sol": source})
        del unit.contracts["src/V.sol"]["V"]["storageLayout"]
        return read_layout(SourceTree(unit, folder), "src/V.sol:V")

    fixed = "uint256 constant C = 1; uint256 immutable I = 2;"
    assert read(tmp_path / "a", contract(fixed)).variables == []
    with pytest.raises(BuildError, match="1 variables declared, 0 in"):
        read(tmp_path / "b", contract("uint256 a;"))


def test_keccak_matches_known_values():
    empty = "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"
    assert keccak256(b"").hex() == empty
    ownable = 0x9016D09D72D40FDAE2FD8CEAC6B6234C7706214FD39C1CD1E609A0528C199300
    assert erc7201_slot("openzeppelin.storage.Ownable") == ownable


TYPES = [("uint256", 32), ("uint128", 16), ("address", 20), ("bool", 1), ("uint64", 8)]


def place(items):
    result, position = [], 0
    for label, (name, size) in items:
        if position % SLOT + size > SLOT:
            position += SLOT - position % SLOT
        kind = Kind.ADDRESS if name == "address" else Kind.VALUE
        result.append(
            Variable(label, Type(kind, name, size), position // SLOT, position % SLOT, "V")
        )
        position += size
    return result


@pytest.mark.parametrize("seed", range(20))
def test_random_edits_agree_with_a_simple_oracle(seed):
    """Safe exactly when every old variable keeps its name, type and position."""
    rng = random.Random(seed)
    for _ in range(300):
        old = [(f"v{i}", rng.choice(TYPES)) for i in range(rng.randint(1, 8))]
        new = list(old)
        for number in range(rng.randint(0, 3)):
            index = rng.randrange(len(new) + 1)
            edit = rng.choice(["append", "insert", "delete", "swap", "retype"])
            if edit == "append":
                new.append((f"n{number}", rng.choice(TYPES)))
            elif edit == "insert":
                new.insert(index, (f"n{number}", rng.choice(TYPES)))
            elif index < len(new):
                if edit == "delete":
                    del new[index]
                elif edit == "swap":
                    new[index], new[0] = new[0], new[index]
                else:
                    new[index] = (new[index][0], rng.choice(TYPES))
        before, after = place(old), place(new)
        kept = {(v.label, v.type.label, v.start) for v in after}
        safe = all((v.label, v.type.label, v.start) in kept for v in before)
        findings = compare_variables(before, after, _Scope("", _decimal, None))
        reported = any(f.severity.rank <= Severity.MEDIUM.rank for f in findings)
        assert reported is not safe, (old, new, findings)
        moved = {v.label: v.start for v in before}
        displaced = [v for v in after if v.label in moved and moved[v.label] != v.start]
        if displaced:
            assert any(f.blocking for f in findings), (old, new, findings)
