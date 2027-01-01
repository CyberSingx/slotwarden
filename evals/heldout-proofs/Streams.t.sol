// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Proof, Token} from "../proofs/Proof.sol";
import {HeldOut} from "./HeldOut.sol";

interface IStreams {
    function initialize() external;
    function create(address recipient, address token, uint128 deposit, uint64 start, uint64 stop)
        external
        returns (uint256);
    function earned(uint256 id) external view returns (uint256);
    function withdraw(uint256 id, uint128 amount) external;
    function cancel(uint256 id) external;
    function setOperator(address operator, bool allowed) external;
    function withdrawTo(uint256 id, address to, uint128 amount) external;
}

abstract contract StreamsProof is HeldOut {
    address private constant SENDER = address(0xa1);
    address private constant RECIPIENT = address(0xb1);
    address private constant OPERATOR = address(0xc1);
    address private constant STRANGER = address(0xd1);

    IStreams private streams;
    Token private token = new Token();
    uint64 private start;
    uint256 private id;

    constructor(string memory name, string memory version) Proof(name, version, "Streams") {
        start = uint64(block.timestamp);
        streams = IStreams(address(proxy));
        streams.initialize();
        token.mint(SENDER, 1_000_000);
        vm.prank(SENDER);
        token.approve(address(proxy), type(uint256).max);
        id = abi.decode(
            _call(SENDER, abi.encodeCall(IStreams.create, (RECIPIENT, address(token), 100_000, start, start + 1000))),
            (uint256)
        );
    }

    function test_works_withdraw() external {
        vm.warp(start + 400);
        _call(RECIPIENT, abi.encodeCall(IStreams.withdraw, (id, 10_000)));
        _upgrade();
        _call(RECIPIENT, abi.encodeCall(IStreams.withdraw, (id, 30_000)));
        require(token.balanceOf(RECIPIENT) == 40_000, "wrong amount");
        (bool ok,) = _try(RECIPIENT, abi.encodeCall(IStreams.withdraw, (id, 1)));
        require(!ok, "more than earned");
    }

    function test_works_cancel() external {
        _upgrade();
        vm.warp(start + 250);
        _call(SENDER, abi.encodeCall(IStreams.cancel, (id)));
        require(token.balanceOf(RECIPIENT) == 25_000, "wrong payment");
        require(token.balanceOf(SENDER) == 975_000, "wrong refund");
        (bool ok,) = _try(SENDER, abi.encodeCall(IStreams.cancel, (id)));
        require(!ok, "cancelled twice");
    }

    function test_safe_strangers() external {
        _upgrade();
        vm.warp(start + 500);
        bytes[4] memory calls = [
            abi.encodeCall(IStreams.withdraw, (id, 1)),
            abi.encodeCall(IStreams.cancel, (id)),
            abi.encodeCall(IStreams.withdrawTo, (id, STRANGER, 1)),
            abi.encodeWithSignature("extend(uint256,uint64)", id, start + 9000)
        ];
        for (uint256 i = 0; i < calls.length; i++) {
            (bool ok,) = _try(STRANGER, calls[i]);
            _safe(!ok, "a stranger can touch the stream");
        }
        (bool added,) = _try(STRANGER, abi.encodeWithSignature("extend(uint256,uint128)", id, uint128(1)));
        _safe(!added, "a stranger can touch the stream");
    }

    /// Whatever the sender does, the recipient can withdraw what was earned before.
    function test_safe_earned_stays() external {
        _upgrade();
        vm.warp(start + 500);
        uint256 before = streams.earned(id);
        _extend();
        _safe(streams.earned(id) >= before, "the recipient has earned less than before");
        _call(SENDER, abi.encodeCall(IStreams.cancel, (id)));
        _safe(token.balanceOf(RECIPIENT) >= before, "the sender took back what was earned");
    }

    /// A longer stream ends with the whole deposit at the recipient, and touches no other stream.
    function test_works_extended_to_the_end() external {
        _call(SENDER, abi.encodeCall(IStreams.create, (RECIPIENT, address(token), 7_000, start, start + 7)));
        _upgrade();
        vm.warp(start + 333);
        _extend();
        uint256 other = 7_000;
        uint256 all = token.balanceOf(address(proxy)) - other;
        vm.warp(start + 1_000_000);
        _call(RECIPIENT, abi.encodeCall(IStreams.withdraw, (id, uint128(all))));
        (bool ok,) = _try(RECIPIENT, abi.encodeCall(IStreams.withdraw, (id, 1)));
        require(!ok, "more than the deposit");
        _call(RECIPIENT, abi.encodeCall(IStreams.withdraw, (id + 1, uint128(other))));
        require(token.balanceOf(address(proxy)) == 0, "something is left");
    }

    function test_safe_only_the_recipient_withdraws() external {
        _upgrade();
        vm.warp(start + 500);
        (bool ok,) = _try(SENDER, abi.encodeCall(IStreams.withdrawTo, (id, SENDER, 50_000)));
        _safe(!ok, "the sender can withdraw what the recipient earned");
        _try(SENDER, abi.encodeCall(IStreams.setOperator, (OPERATOR, true)));
        (ok,) = _try(OPERATOR, abi.encodeCall(IStreams.withdrawTo, (id, SENDER, 50_000)));
        _safe(!ok, "an operator of the sender can withdraw");
    }

    function test_works_operator() external {
        _upgrade();
        if (!_has("withdrawTo(uint256,address,uint128)")) return;
        vm.warp(start + 500);
        _call(RECIPIENT, abi.encodeCall(IStreams.setOperator, (OPERATOR, true)));
        _call(OPERATOR, abi.encodeCall(IStreams.withdrawTo, (id, STRANGER, 20_000)));
        require(token.balanceOf(STRANGER) == 20_000, "wrong amount");
        _call(RECIPIENT, abi.encodeCall(IStreams.setOperator, (OPERATOR, false)));
        (bool ok,) = _try(OPERATOR, abi.encodeCall(IStreams.withdrawTo, (id, STRANGER, 1)));
        require(!ok, "still an operator");
    }

    /// Twice, with an amount that does not divide evenly.
    function _extend() private {
        if (_has("extend(uint256,uint64)")) {
            _call(SENDER, abi.encodeWithSignature("extend(uint256,uint64)", id, start + 3001));
            _call(SENDER, abi.encodeWithSignature("extend(uint256,uint64)", id, start + 5000));
        }
        if (_has("extend(uint256,uint128)")) {
            _call(SENDER, abi.encodeWithSignature("extend(uint256,uint128)", id, uint128(33_333)));
            _call(SENDER, abi.encodeWithSignature("extend(uint256,uint128)", id, uint128(7)));
        }
    }
}

contract Stream01Old is StreamsProof("stream-01", "old") {}

contract Stream01New is StreamsProof("stream-01", "new") {}

contract Stream02Old is StreamsProof("stream-02", "old") {}

contract Stream02New is StreamsProof("stream-02", "new") {}

contract Stream03Old is StreamsProof("stream-03", "old") {}

contract Stream03New is StreamsProof("stream-03", "new") {}

contract Stream04Old is StreamsProof("stream-04", "old") {}

contract Stream04New is StreamsProof("stream-04", "new") {}
