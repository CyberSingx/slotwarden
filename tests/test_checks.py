import pytest
from conftest import compile_sources, needs_solc

from slotwarden.checks import ContractView, check_initializers, check_upgrade_pattern
from slotwarden.config import ProxyKind
from slotwarden.models import Severity
from slotwarden.soltree import SourceTree

# A small stand-in for OpenZeppelin, so that these tests need no downloads.
LIBRARY = """
abstract contract Initializable {
    uint64 private version; bool private busy;
    modifier initializer() { require(version == 0); version = 1; busy = true; _; busy = false; }
    modifier reinitializer(uint64 v) { require(version < v); version = v; busy = true; _; busy = false; }
    modifier onlyInitializing() { require(busy); _; }
    function _disableInitializers() internal { version = type(uint64).max; }
}
abstract contract Ownable is Initializable {
    address public owner;
    modifier onlyOwner() { require(msg.sender == owner); _; }
    function __Ownable_init(address o) internal onlyInitializing { __Ownable_init_unchained(o); }
    function __Ownable_init_unchained(address o) internal onlyInitializing { owner = o; }
}
abstract contract Pausable is Initializable {
    bool public paused;
    function __Pausable_init() internal onlyInitializing { paused = true; }
}
library Address {
    function functionDelegateCall(address target, bytes memory data) internal { (bool ok,) = target.delegatecall(data); require(ok); }
}
abstract contract UUPSUpgradeable is Initializable {
    function __UUPSUpgradeable_init() internal onlyInitializing {}
    function proxiableUUID() external pure returns (bytes32) { return 0; }
    function upgradeToAndCall(address to, bytes memory data) public payable { _authorizeUpgrade(to); Address.functionDelegateCall(to, data); }
    function _authorizeUpgrade(address) internal virtual;
}
"""
IMPORT = 'import "../lib/openzeppelin/Library.sol";\n'
LOCK = "constructor() { _disableInitializers(); }"
INIT = "function initialize(address o) external initializer { __Ownable_init(o); }"
GUARD = "function _authorizeUpgrade(address) internal override onlyOwner {}"
BASES = "Ownable, UUPSUpgradeable"


def vault(body="", bases=BASES, lock=LOCK, init=INIT, guard=GUARD, before=""):
    return f"{IMPORT}{before} contract V is {bases} {{ {lock} {init} {guard} {body} }}"


OLD = vault("uint256 public total;")


def view(folder, source):
    sources = {"lib/openzeppelin/Library.sol": LIBRARY, "src/V.sol": source}
    unit = compile_sources(folder, sources)
    return ContractView(SourceTree(unit, folder), "src/V.sol:V")


def run(tmp_path, new, old=OLD, kind=ProxyKind.UUPS):
    before, after = view(tmp_path / "old", old), view(tmp_path / "new", new)
    return [*check_initializers(after, before), *check_upgrade_pattern(after, before, kind)]


def serious(findings):
    return {f.rule: f.blocking for f in findings if f.severity.rank <= Severity.MEDIUM.rank}


CLEAN = {
    "unchanged": OLD,
    "new state": vault(
        "uint256 total; uint256 fee; function initializeV2() external reinitializer(2) { fee = 1; }"
    ),
    "new base set up": vault(
        "function initializeV2() external reinitializer(2) { __Pausable_init(); }",
        "Ownable, UUPSUpgradeable, Pausable",
    ),
    "constants": vault("uint256 constant C = 1; uint256 immutable I = 2;"),
    "locked by modifier": vault(lock="constructor() initializer {}"),
    "unchained call": vault(
        init="function initialize(address o) external initializer { __Ownable_init_unchained(o); }"
    ),
    "setup in a helper": vault(
        "function _setup(address o) internal { __Ownable_init(o); }",
        init="function initialize(address o) external initializer { _setup(o); }",
    ),
    "delegatecall to itself": vault(
        "function multicall(bytes[] calldata d) external { for (uint i; i < d.length; i++) Address.functionDelegateCall(address(this), d[i]); }"
    ),
    "guard in the body": vault(
        guard="function _authorizeUpgrade(address) internal view override { require(msg.sender == owner); }"
    ),
    "immutable in constructor": vault(
        "uint256 immutable I;", lock="constructor() { I = 1; _disableInitializers(); }"
    ),
}

PROBLEMS = {
    "initial value": (vault("uint256 public total = 5;"), "state-variable-initial-value", True),
    "constructor writes": (
        vault(
            "uint256 total; mapping(uint256 => uint256) m;",
            lock="constructor() { total = 1; m[1]++; _disableInitializers(); }",
        ),
        "constructor-writes-state",
        True,
    ),
    "not locked": (vault(lock=""), "implementation-not-locked", False),
    "unprotected initializer": (
        f"{IMPORT} contract V is {BASES} {{ {LOCK} {GUARD} function initialize(address o) external {{ owner = o; }} }}",
        "initializer-not-protected",
        False,
    ),
    "new base not called": (
        vault(bases="Ownable, UUPSUpgradeable, Pausable"),
        "parent-initializer-not-called",
        True,
    ),
    "new base only in initialize": (
        vault(
            bases="Ownable, UUPSUpgradeable, Pausable",
            init="function initialize(address o) external initializer { __Ownable_init(o); __Pausable_init(); }",
        ),
        "new-parent-not-reinitialized",
        True,
    ),
    "same version again": (
        vault("function initializeV2() external reinitializer(1) {}"),
        "reinitializer-version-too-low",
        True,
    ),
    "constant version": (
        vault("uint64 constant W = 1; function initializeV2() external reinitializer(W) {}"),
        "reinitializer-version-too-low",
        True,
    ),
    "repeated version": (
        vault(
            "function a() external reinitializer(2) {} function b() external reinitializer(2) {}"
        ),
        "reinitializer-version-repeated",
        True,
    ),
    "computed version": (
        vault("function a() external reinitializer(1 + 1) {}"),
        "reinitializer-version-unknown",
        False,
    ),
    "selfdestruct": (
        vault("function end() external onlyOwner { selfdestruct(payable(owner)); }"),
        "selfdestruct",
        True,
    ),
    "selfdestruct in assembly": (
        vault("function end() external onlyOwner { assembly { selfdestruct(0) } }"),
        "selfdestruct",
        True,
    ),
    "open delegatecall": (
        vault("function run(address t, bytes calldata d) external { t.delegatecall(d); }"),
        "delegatecall",
        True,
    ),
    "open library delegatecall": (
        vault(
            "function run(address t, bytes calldata d) external { Address.functionDelegateCall(t, d); }"
        ),
        "delegatecall",
        True,
    ),
    "guarded delegatecall": (
        vault(
            "function run(address t, bytes calldata d) external onlyOwner { t.delegatecall{gas: 9}(d); }"
        ),
        "delegatecall",
        False,
    ),
    "delegatecall in a library": (
        vault(
            "function run() external { L.go(); }",
            before="library L { function go() internal { assembly { pop(delegatecall(gas(), 1, 0, 0, 0, 0)) } } }",
        ),
        "delegatecall",
        False,
    ),
    "open upgrade": (
        vault(guard="function _authorizeUpgrade(address) internal override {}"),
        "uups-upgrade-not-protected",
        True,
    ),
    "open upgrade with an event": (
        vault(
            "event E();",
            guard="function _authorizeUpgrade(address) internal override { emit E(); }",
        ),
        "uups-upgrade-not-protected",
        True,
    ),
    "upgrade function lost": (
        vault(bases="Ownable", guard=""),
        "uups-upgrade-function-missing",
        True,
    ),
    "guard changed": (
        vault(
            "modifier anyRole() { _; }",
            guard="function _authorizeUpgrade(address) internal override anyRole {}",
        ),
        "uups-upgrade-guard-changed",
        False,
    ),
}


@needs_solc
@pytest.mark.parametrize("name", CLEAN)
def test_clean_versions(tmp_path, name):
    findings = run(tmp_path, CLEAN[name])
    assert serious(findings) == {}, findings


@needs_solc
@pytest.mark.parametrize("name", PROBLEMS)
def test_problems_are_found(tmp_path, name):
    source, rule, blocking = PROBLEMS[name]
    findings = run(tmp_path, source)
    assert serious(findings).get(rule) is blocking, findings
    assert all(f.location.line for f in findings if f.rule == rule)


@needs_solc
def test_low_version_after_a_second_upgrade(tmp_path):
    old = vault("function a() external reinitializer(3) {}")
    new = vault(
        "function a() external reinitializer(3) {} function b() external reinitializer(2) {}"
    )
    assert serious(run(tmp_path, new, old)) == {"reinitializer-version-too-low": True}


@needs_solc
def test_no_initializer(tmp_path):
    plain = "contract V { uint256 a; function set(uint256 x) external { a = x; } }"
    result = run(tmp_path / "1", plain, plain, ProxyKind.TRANSPARENT)
    assert serious(result) == {"initializer-missing": False}
    empty = "contract V { function f() external pure returns (uint256) { return 1; } }"
    assert run(tmp_path / "2", empty, empty, ProxyKind.TRANSPARENT) == []


@needs_solc
def test_transparent_proxies_need_no_upgrade_function(tmp_path):
    source = vault(bases="Ownable", guard="")
    assert serious(run(tmp_path, source, source, ProxyKind.TRANSPARENT)) == {}


@needs_solc
def test_dropped_parent_call_is_only_a_note(tmp_path):
    new = vault(init="function initialize(address o) external initializer { owner = o; }")
    findings = [f for f in run(tmp_path, new) if f.rule == "parent-initializer-not-called"]
    assert [f.severity for f in findings] == [Severity.LOW]


@needs_solc
@pytest.mark.parametrize("call", ["", "__Votes_init();"])
def test_upgradeable_suffix_is_not_part_of_the_initializer_name(tmp_path, call):
    base = "abstract contract VotesUpgradeable is Initializable { uint256 v; function __Votes_init() internal onlyInitializing { v = 1; } }"
    body = f"function initializeV2() external reinitializer(2) {{ {call} }}"
    findings = run(tmp_path, vault(body, "Ownable, UUPSUpgradeable, VotesUpgradeable", before=base))
    assert ("parent-initializer-not-called" in serious(findings)) is not call.startswith("__")


@needs_solc
def test_forged_library_name_is_not_trusted(tmp_path):
    forged = vault(
        "function run() external { LowLevelCall.go(owner); }",
        before="library LowLevelCall { function go(address t) internal { t.delegatecall(''); } }",
    )
    assert "delegatecall" in serious(run(tmp_path, forged))
