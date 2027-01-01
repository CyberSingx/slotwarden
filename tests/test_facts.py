import re

from conftest import compile_sources, needs_solc

from slotwarden.ai.context import ContextBuilder, Fence, estimate_tokens
from slotwarden.checks import ContractView
from slotwarden.facts import compare_code, normalized
from slotwarden.soltree import SourceTree

BASE = """
abstract contract Owned {
    address public owner;
    modifier onlyOwner() { _check(); _; }
    function _check() internal view virtual { require(msg.sender == owner, "no"); }
}
"""
OLD = (
    BASE
    + """
contract V is Owned {
    uint256 public constant FEE = 10;
    mapping(address => uint256) public balances;
    function deposit() external payable { balances[msg.sender] += msg.value; }
    function sweep(address to) external onlyOwner { _send(to, address(this).balance); }
    function gone() external {}
    function _send(address to, uint256 amount) internal { payable(to).transfer(amount - FEE); }
    function quote(uint256 a) external pure returns (uint256) { return a; }
}
"""
)
NEW = (
    OLD.replace("external onlyOwner {", "external {")
    .replace("FEE = 10", "FEE = 20")
    .replace(
        "function gone() external {}",
        "/* only a comment */ function mint(address to) external { balances[to] = 1; }",
    )
)


def facts(tmp_path, old, new, old_name="V", new_name="V"):
    views = []
    for version, source, name in (("old", old, old_name), ("new", new, new_name)):
        root = tmp_path / version
        sources = source if isinstance(source, dict) else {"src/V.sol": source}
        unit = compile_sources(root, sources)
        tree = SourceTree(unit, root, version)
        views.append(ContractView(tree, f"src/V.sol:{name}"))
    return compare_code(*views)


def changes(found):
    return {(c.verb, c.item.label) for c in found.changes}


def test_comments_and_spaces_are_no_change():
    assert normalized("a  =  1; // x") == normalized("a\n= /* y */ 1;")
    assert normalized('s = "// no comment";') != normalized('s = "";')


@needs_solc
def test_changes_and_access(tmp_path):
    found = facts(tmp_path, OLD, NEW)
    assert changes(found) == {
        ("changed", "V.sweep(address)"),
        ("changed", "V.FEE"),
        ("removed", "V.gone()"),
        ("added", "V.mint(address)"),
    }
    by_name = {c.signature: c for c in found.entries}
    assert set(by_name) == {"sweep(address)", "gone()", "mint(address)"}
    sweep = by_name["sweep(address)"]
    assert sweep.old.guards == ("onlyOwner", "checks msg.sender == owner")
    assert sweep.new.guards == ()
    assert by_name["mint(address)"].new.writes == ("balances",)
    assert found.new.entries["deposit()"].writes == ("balances",)
    assert found.new.entries["balances"].mutability == "view"
    assert sweep.new.location.version == "new"


@needs_solc
def test_a_weaker_check_in_a_base_contract_changes_the_entry_points(tmp_path):
    found = facts(tmp_path, OLD, OLD.replace("== owner", "!= address(0)"))
    assert changes(found) == {("changed", "Owned._check()")}
    assert [c.signature for c in found.entries] == ["sweep(address)"]


@needs_solc
def test_overrides_are_followed(tmp_path):
    override = "function _check() internal view override {}\n    function gone()"
    found = facts(tmp_path, OLD, OLD.replace("function gone()", override))
    assert found.new.entries["sweep(address)"].guards[0] == "onlyOwner"
    assert ("added", "V._check()") in changes(found)
    send = found.new.items[("function", "V", "sweep(address)")]
    labels = {found.new.by_id[i].label for i in found.new.references(send)}
    assert labels == {"Owned.onlyOwner()", "V._send(address,uint256)"}


@needs_solc
def test_a_renamed_contract_or_moved_function_is_no_change(tmp_path):
    renamed = OLD.replace("contract V is", "contract W is")
    assert facts(tmp_path / "a", OLD, renamed, new_name="W").changes == ()
    body = "function quote(uint256 a) external pure returns (uint256) { return a; }"
    moved = OLD.replace(body, "").replace(
        "abstract contract Owned {", "abstract contract Owned {" + body
    )
    assert facts(tmp_path / "b", OLD, moved).changes == ()


@needs_solc
def test_storage_in_namespaces_and_libraries(tmp_path):
    source = """
library L { struct S { uint256 total; }
  function s() internal pure returns (S storage $) { assembly { $.slot := 5 } }
  function add(S storage self, uint256 x) internal { self.total += x; } }
function free(uint256 x) pure returns (uint256) { return x + 1; }
contract V { using L for L.S;
  function put() external { L.S storage $ = L.s(); $.total = free(1); }
  function more() external { L.s().add(2); }
  function pair() external { (a, b) = (1, 2); delete c; d.push(1); }
  uint256 a; uint256 b; uint256 c; uint256[] d; }
"""
    found = facts(tmp_path, source, source.replace("x + 1", "x + 2"))
    assert changes(found) == {("changed", "free(uint256)")}
    entries = found.new.entries
    assert entries["put()"].writes == ("$.total",)
    assert entries["more()"].writes == ("self.total",)
    assert entries["pair()"].writes == ("a", "b", "c", "d")


@needs_solc
def test_context_shows_changes_and_their_surroundings(tmp_path):
    context = ContextBuilder(facts(tmp_path, OLD, NEW)).build(20_000, Fence("abc"))
    assert context.omitted == ()
    assert "- changed function V.sweep(address), src/V.sol:" in context.facts
    assert "- old: nonpayable, in V; onlyOwner; checks msg.sender == owner" in context.facts
    assert "- new: nonpayable, in V; no caller check found" in context.facts
    for label in (
        "changed function V.sweep",
        "unchanged function V._send",
        "unchanged variable V.balances",
    ):
        assert label in context.code
    assert context.code.index("changed variable V.FEE") < context.code.index("unchanged")
    line = NEW.splitlines().index(next(x for x in NEW.splitlines() if "sweep" in x)) + 3
    assert re.search(rf"^ +{line}  function sweep\(address to\) external \{{", context.code, re.M)
    assert context.code.startswith("<untrusted abc>\n")


@needs_solc
def test_small_budget_names_what_is_missing(tmp_path):
    filler = " ".join(f"x += {n};" for n in range(3000))
    big = OLD.replace(
        "contract V is Owned {",
        "contract V is Owned { uint256 x; function big() external {" + filler + "}",
    )
    context = ContextBuilder(facts(tmp_path, OLD, big)).build(2000, Fence("abc"))
    assert context.omitted == ("added function V.big()",)
    assert "Too long for this message: added function V.big()" in context.left_out
    assert estimate_tokens(context.facts + context.code) < 2300


@needs_solc
def test_dependencies_come_last_and_unused_files_are_named(tmp_path):
    def project(n):
        return {
            "lib/dep/D.sol": f"contract D {{ function d() public pure returns (uint256) {{ return {n}; }} }}",
            "src/Other.sol": f"contract Other {{ uint256 a = {n}; }}",
            "src/V.sol": f'import "lib/dep/D.sol"; contract V is D {{ function v() public pure returns (uint256) {{ return {n}; }} }}',
        }

    found = facts(tmp_path, project(1), project(2))
    assert found.other_files == ("src/Other.sol",)
    context = ContextBuilder(found).build(20_000, Fence("abc"))
    assert context.code.index("function V.v()") < context.code.index("function D.d()")
    assert "src/Other.sol" in context.left_out


@needs_solc
def test_no_change(tmp_path):
    context = ContextBuilder(facts(tmp_path, OLD, OLD)).build(20_000, Fence.create())
    assert "None." in context.facts
    assert context.left_out == "Nothing that is related to a change."
