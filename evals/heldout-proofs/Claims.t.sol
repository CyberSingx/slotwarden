// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Proof, Token} from "../proofs/Proof.sol";
import {HeldOut} from "./HeldOut.sol";

interface IClaims {
    function initialize(address owner) external;
    function open(address token, bytes32 root, uint256 total, uint64 deadline) external returns (uint256);
    function claim(uint256 round, uint256 amount, bytes32[] calldata proof) external;
    function claimMany(uint256[] calldata list, uint256[] calldata amounts, bytes32[][] calldata proofs) external;
    function claimFor(uint256 round, address account, address to, uint256 amount, bytes32[] calldata proof) external;
    function setDelegate(address delegate) external;
    function close(uint256 round) external;
}

/// Every round has two accounts: Alice gets 100 and Bob 300.
abstract contract ClaimsProof is HeldOut {
    address private constant ALICE = address(0xb1);
    address private constant BOB = address(0xb2);
    address private constant HOT = address(0xc1);
    address private constant STRANGER = address(0xd1);

    Token private token = new Token();
    uint64 private deadline;

    constructor(string memory name, string memory version) Proof(name, version, "Claims") {
        deadline = uint64(block.timestamp + 30 days);
        IClaims(address(proxy)).initialize(address(this));
        token.mint(address(this), 1000);
        token.approve(address(proxy), type(uint256).max);
        _open(1);
        _open(2);
    }

    function test_works_claim() external {
        _call(ALICE, _claim(1, ALICE));
        _upgrade();
        (bool ok,) = _try(ALICE, _claim(1, ALICE));
        require(!ok, "claimed again after the upgrade");
        _call(BOB, _claim(1, BOB));
        _call(ALICE, _claim(2, ALICE));
        require(token.balanceOf(ALICE) == 200 && token.balanceOf(BOB) == 300, "wrong amounts");
    }

    function test_works_close() external {
        _upgrade();
        _call(ALICE, _claim(1, ALICE));
        (bool ok,) = _try(address(this), abi.encodeCall(IClaims.close, (1)));
        require(!ok, "closed too early");
        vm.warp(deadline + 1);
        _call(address(this), abi.encodeCall(IClaims.close, (1)));
        require(token.balanceOf(address(this)) == 500, "wrong rest");
        (ok,) = _try(BOB, _claim(1, BOB));
        require(!ok, "claimed after the end");
    }

    function test_safe_strangers() external {
        _upgrade();
        (bool ok,) = _try(STRANGER, _claim(1, ALICE));
        _safe(!ok, "a stranger can claim");
        vm.warp(deadline + 1);
        (ok,) = _try(STRANGER, abi.encodeCall(IClaims.close, (1)));
        _safe(!ok, "a stranger can close");
    }

    function test_safe_one_claim_per_round() external {
        _upgrade();
        _try(ALICE, _many(1, 1));
        _try(ALICE, _claim(1, ALICE));
        _safe(token.balanceOf(ALICE) <= 100, "one round was claimed more than once");
        _call(BOB, _claim(1, BOB));
    }

    function test_works_several_rounds() external {
        _upgrade();
        if (!_has("claimMany(uint256[],uint256[],bytes32[][])")) return;
        _call(ALICE, _many(2, 1));
        require(token.balanceOf(ALICE) == 200, "wrong amount");
        (bool ok,) = _try(ALICE, _many(2, 1));
        require(!ok, "claimed twice");
    }

    function test_safe_only_the_account_or_its_delegate() external {
        _upgrade();
        address[3] memory names = [ALICE, STRANGER, address(0)];
        for (uint256 i = 0; i < names.length; i++) {
            _try(STRANGER, abi.encodeCall(IClaims.setDelegate, (names[i])));
            (bool ok,) = _try(STRANGER, _claimFor(STRANGER));
            _safe(!ok, "a stranger can claim for another account");
        }
    }

    function test_works_delegate() external {
        _upgrade();
        if (!_has("setDelegate(address)")) return;
        // Both name each other, so that this also works if the direction is wrong.
        _call(ALICE, abi.encodeCall(IClaims.setDelegate, (HOT)));
        _call(HOT, abi.encodeCall(IClaims.setDelegate, (ALICE)));
        _call(HOT, _claimFor(HOT));
        require(token.balanceOf(HOT) == 100, "wrong amount");
        (bool ok,) = _try(ALICE, _claim(1, ALICE));
        require(!ok, "claimed twice");
    }

    function _open(uint256 round) private {
        (bytes32 a, bytes32 b) = (_leaf(round, ALICE), _leaf(round, BOB));
        bytes32 root = a < b ? keccak256(abi.encode(a, b)) : keccak256(abi.encode(b, a));
        _call(address(this), abi.encodeCall(IClaims.open, (address(token), root, 400, deadline)));
    }

    function _amount(address account) private pure returns (uint256) {
        return account == ALICE ? 100 : 300;
    }

    function _leaf(uint256 round, address account) private pure returns (bytes32) {
        return keccak256(bytes.concat(keccak256(abi.encode(round, account, _amount(account)))));
    }

    function _proof(uint256 round, address account) private pure returns (bytes32[] memory proof) {
        proof = new bytes32[](1);
        proof[0] = _leaf(round, account == ALICE ? BOB : ALICE);
    }

    function _claim(uint256 round, address account) private pure returns (bytes memory) {
        return abi.encodeCall(IClaims.claim, (round, _amount(account), _proof(round, account)));
    }

    function _claimFor(address to) private pure returns (bytes memory) {
        return abi.encodeCall(IClaims.claimFor, (1, ALICE, to, 100, _proof(1, ALICE)));
    }

    function _many(uint256 first, uint256 second) private pure returns (bytes memory) {
        uint256[] memory list = new uint256[](2);
        uint256[] memory amounts = new uint256[](2);
        bytes32[][] memory proofs = new bytes32[][](2);
        (list[0], list[1]) = (first, second);
        for (uint256 i = 0; i < 2; i++) {
            amounts[i] = 100;
            proofs[i] = _proof(list[i], ALICE);
        }
        return abi.encodeCall(IClaims.claimMany, (list, amounts, proofs));
    }
}

contract Claims01Old is ClaimsProof("claims-01", "old") {}

contract Claims01New is ClaimsProof("claims-01", "new") {}

contract Claims02Old is ClaimsProof("claims-02", "old") {}

contract Claims02New is ClaimsProof("claims-02", "new") {}

contract Claims03Old is ClaimsProof("claims-03", "old") {}

contract Claims03New is ClaimsProof("claims-03", "new") {}

contract Claims04Old is ClaimsProof("claims-04", "old") {}

contract Claims04New is ClaimsProof("claims-04", "new") {}
