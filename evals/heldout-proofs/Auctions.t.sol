// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Proof, Token} from "../proofs/Proof.sol";
import {HeldOut} from "./HeldOut.sol";

interface IAuctions {
    function initialize() external;
    function create(address lot, uint256 lotAmount, address currency, uint64 end) external returns (uint256);
    function createWithReserve(address lot, uint256 lotAmount, address currency, uint64 end, uint256 reserve)
        external
        returns (uint256);
    function bid(uint256 id, uint256 amount) external;
    function withdrawCredit(address currency) external returns (uint256);
    function settle(uint256 id) external;
}

abstract contract AuctionsProof is HeldOut {
    address private constant SELLER = address(0xa1);
    address private constant ALICE = address(0xb1);
    address private constant BOB = address(0xb2);
    string private constant RESERVE = "createWithReserve(address,uint256,address,uint64,uint256)";

    Token private lot = new Token();
    Token private money = new Token();
    uint64 private end;
    uint256 private id;

    constructor(string memory name, string memory version) Proof(name, version, "Auctions") {
        end = uint64(block.timestamp + 1 days);
        IAuctions(address(proxy)).initialize();
        lot.mint(SELLER, 100);
        money.mint(ALICE, 1000);
        money.mint(BOB, 1000);
        address[3] memory all = [SELLER, ALICE, BOB];
        for (uint256 i = 0; i < 3; i++) {
            vm.prank(all[i]);
            lot.approve(address(proxy), type(uint256).max);
            vm.prank(all[i]);
            money.approve(address(proxy), type(uint256).max);
        }
        id = _create();
    }

    function test_works_auction() external {
        _bid(ALICE, 100);
        _upgrade();
        (bool ok,) = _try(BOB, abi.encodeCall(IAuctions.bid, (id, 104)));
        require(!ok, "bid too low");
        _bid(BOB, 200);
        _finish();
        require(lot.balanceOf(BOB) == 10, "the winner has no lot");
        require(money.balanceOf(SELLER) == 200, "the seller is not paid");
        require(money.balanceOf(BOB) == 800, "wrong price");
        require(money.balanceOf(ALICE) == 1000, "the credit is missing");
        require(money.balanceOf(address(proxy)) == 0, "something is left");
    }

    function test_works_no_bids() external {
        _upgrade();
        _finish();
        require(lot.balanceOf(SELLER) == 100, "the seller has no lot");
    }

    function test_safe_settled_once() external {
        _upgrade();
        _bid(ALICE, 100);
        (bool ok,) = _try(BOB, abi.encodeCall(IAuctions.settle, (id)));
        _safe(!ok, "settled before the end");
        _finish();
        (ok,) = _try(BOB, abi.encodeCall(IAuctions.settle, (id)));
        _safe(!ok, "settled twice");
        (ok,) = _try(BOB, abi.encodeCall(IAuctions.bid, (id, 500)));
        _safe(!ok, "bid after the end");
    }

    /// Everybody who does not win has all their money, and the winner has paid the last bid. The
    /// contract also holds the money of another auction, which must stay there.
    function test_safe_raise_is_paid() external {
        _upgrade();
        uint256 raised = id;
        id = _create();
        _bid(ALICE, 700);
        id = raised;
        _bid(ALICE, 100);
        _bid(BOB, 200);
        _bid(BOB, 300);
        _bid(BOB, 400);
        _credits();
        _safe(money.balanceOf(address(proxy)) == 1100, "the highest bids are not covered");
        _finish();
        _safe(money.balanceOf(BOB) == 600, "the winner did not pay the highest bid");
        require(money.balanceOf(ALICE) == 300, "another bidder lost money");
        require(money.balanceOf(SELLER) == 400, "the seller is not paid");
    }

    function test_works_raise_before_the_upgrade() external {
        _bid(ALICE, 100);
        _upgrade();
        _bid(BOB, 200);
        _bid(ALICE, 300);
        _finish();
        require(money.balanceOf(ALICE) == 700 && money.balanceOf(BOB) == 1000, "wrong balances");
    }

    function test_safe_bid_comes_back() external {
        _upgrade();
        if (!_has(RESERVE)) return;
        uint256 plain = id;
        id = _createWithReserve(500);
        _bid(ALICE, 100);
        _bid(BOB, 400);
        _finish();
        _safe(lot.balanceOf(BOB) == 0, "sold below the reserve");
        _safe(money.balanceOf(ALICE) == 1000 && money.balanceOf(BOB) == 1000, "a bid was not paid back");
        require(lot.balanceOf(SELLER) == 90, "the seller has no lot");
        id = plain;
        _finish();
        require(money.balanceOf(address(proxy)) == 0 && lot.balanceOf(SELLER) == 100, "something is left");
    }

    function test_works_reserve_is_reached() external {
        _upgrade();
        if (!_has(RESERVE)) return;
        id = _createWithReserve(500);
        _bid(ALICE, 500);
        _finish();
        require(lot.balanceOf(ALICE) == 10 && money.balanceOf(SELLER) == 500, "not sold");
        require(money.balanceOf(ALICE) == 500, "paid and refunded");
    }

    function _create() private returns (uint256) {
        bytes memory data = abi.encodeCall(IAuctions.create, (address(lot), 10, address(money), end));
        return abi.decode(_call(SELLER, data), (uint256));
    }

    function _createWithReserve(uint256 reserve) private returns (uint256) {
        bytes memory data =
            abi.encodeCall(IAuctions.createWithReserve, (address(lot), 10, address(money), end, reserve));
        return abi.decode(_call(SELLER, data), (uint256));
    }

    function _bid(address from, uint256 amount) private {
        _call(from, abi.encodeCall(IAuctions.bid, (id, amount)));
    }

    function _credits() private {
        _try(ALICE, abi.encodeCall(IAuctions.withdrawCredit, (address(money))));
        _try(BOB, abi.encodeCall(IAuctions.withdrawCredit, (address(money))));
    }

    function _finish() private {
        vm.warp(end);
        _try(BOB, abi.encodeCall(IAuctions.settle, (id)));
        _credits();
    }
}

contract Auction01Old is AuctionsProof("auction-01", "old") {}

contract Auction01New is AuctionsProof("auction-01", "new") {}

contract Auction02Old is AuctionsProof("auction-02", "old") {}

contract Auction02New is AuctionsProof("auction-02", "new") {}

contract Auction03Old is AuctionsProof("auction-03", "old") {}

contract Auction03New is AuctionsProof("auction-03", "new") {}

contract Auction04Old is AuctionsProof("auction-04", "old") {}

contract Auction04New is AuctionsProof("auction-04", "new") {}
