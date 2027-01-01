// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

interface Vm {
    function prank(address sender) external;
    function warp(uint256 time) external;
    function sign(uint256 key, bytes32 digest) external pure returns (uint8 v, bytes32 r, bytes32 s);
    function addr(uint256 key) external pure returns (address);
    function load(address target, bytes32 slot) external view returns (bytes32);
    function deal(address account, uint256 balance) external;
    function getCode(string calldata artifact) external view returns (bytes memory);
}

contract Proxy {
    // keccak256("eip1967.proxy.implementation") - 1
    bytes32 private constant SLOT = 0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc;
    address private immutable ADMIN = msg.sender;

    constructor(address code) {
        _set(code);
    }

    function upgradeTo(address code) external {
        require(msg.sender == ADMIN, "not the admin");
        _set(code);
    }

    function _set(address code) private {
        assembly {
            sstore(SLOT, code)
        }
    }

    fallback() external payable {
        assembly {
            calldatacopy(0, 0, calldatasize())
            let ok := delegatecall(gas(), sload(SLOT), 0, calldatasize(), 0, 0)
            returndatacopy(0, 0, returndatasize())
            switch ok
            case 0 { revert(0, returndatasize()) }
            default { return(0, returndatasize()) }
        }
    }
}

contract Token {
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    function mint(address to, uint256 amount) external {
        balanceOf[to] += amount;
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        return true;
    }

    function transfer(address to, uint256 amount) external returns (bool) {
        balanceOf[msg.sender] -= amount;
        balanceOf[to] += amount;
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        allowance[from][msg.sender] -= amount;
        balanceOf[from] -= amount;
        balanceOf[to] += amount;
        return true;
    }
}

/// Runs a scenario twice: the proxy always starts with the old version of a case, and `_upgrade`
/// installs the old version again or the new one. A test that starts with `test_safe` states what
/// must hold for every version. It fails in the new version if that version has the problem.
abstract contract Proof {
    Vm internal constant vm = Vm(address(uint160(uint256(keccak256("hevm cheat code")))));

    string internal folder;
    string internal version;
    string internal source;
    Proxy internal proxy;

    constructor(string memory name, string memory version_, string memory contract_) {
        folder = string.concat(_set(), "/", name, "/");
        version = version_;
        source = string.concat("/src/", contract_, ".sol:", contract_);
        vm.warp(1_800_000_000);
        proxy = new Proxy(_create("old"));
    }

    /// The folder with the cases.
    function _set() internal pure virtual returns (string memory) {
        return "hard";
    }

    function _upgrade() internal {
        proxy.upgradeTo(_create(version));
    }

    function _create(string memory which) private returns (address made) {
        bytes memory code = vm.getCode(string.concat(folder, which, source));
        assembly {
            made := create(0, add(code, 32), mload(code))
        }
        require(made != address(0), "no contract");
    }

    /// A call that may fail, for example because a version does not have the function.
    function _try(address from, bytes memory data) internal returns (bool ok, bytes memory result) {
        vm.prank(from);
        return address(proxy).call(data);
    }

    function _safe(bool condition, string memory problem) internal pure {
        require(condition, string.concat("UNSAFE: ", problem));
    }

    function _near(uint256 a, uint256 b, string memory what) internal pure {
        uint256 difference = a > b ? a - b : b - a;
        require(difference <= b / 1e6 + 2, what);
    }
}
