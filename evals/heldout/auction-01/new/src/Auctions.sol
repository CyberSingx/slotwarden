// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Setup} from "./Setup.sol";
import {IERC20, Tokens} from "./Tokens.sol";

/// Sells lots of tokens to the highest bidder. Whoever is outbid gets a credit to withdraw.
contract Auctions is Setup {
    using Tokens for IERC20;

    struct Auction {
        address seller;
        IERC20 lot;
        uint256 lotAmount;
        IERC20 currency;
        uint64 end;
        address leader;
        uint256 highest;
        bool settled;
        uint256 reserve;
    }

    uint256 public constant MIN_RAISE_PERCENT = 5;

    uint256 public count;
    mapping(uint256 => Auction) public auctions;
    mapping(IERC20 => mapping(address => uint256)) public credits;

    event Created(uint256 indexed id, address indexed seller, uint256 lotAmount, uint256 end);
    event Bid(uint256 indexed id, address indexed bidder, uint256 amount);
    event Settled(uint256 indexed id, address indexed winner, uint256 amount);

    constructor() {
        _disableInitializers();
    }

    function initialize() external initializer {
        count = 0;
    }

    function create(IERC20 lot, uint256 lotAmount, IERC20 currency, uint64 end) external returns (uint256 id) {
        return _create(lot, lotAmount, currency, end);
    }

    /// The lot is only sold if the highest bid reaches the reserve.
    function createWithReserve(IERC20 lot, uint256 lotAmount, IERC20 currency, uint64 end, uint256 reserve)
        external
        returns (uint256 id)
    {
        id = _create(lot, lotAmount, currency, end);
        auctions[id].reserve = reserve;
    }

    function bid(uint256 id, uint256 amount) external {
        Auction storage auction = auctions[id];
        require(block.timestamp < auction.end, "ended");
        require(amount > 0 && amount * 100 >= auction.highest * (100 + MIN_RAISE_PERCENT), "bid too low");
        address outbid = auction.leader;
        uint256 previous = auction.highest;
        auction.leader = msg.sender;
        auction.highest = amount;
        if (outbid != address(0)) {
            credits[auction.currency][outbid] += previous;
        }
        auction.currency.pull(msg.sender, amount);
        emit Bid(id, msg.sender, amount);
    }

    function withdrawCredit(IERC20 currency) external returns (uint256 amount) {
        amount = credits[currency][msg.sender];
        credits[currency][msg.sender] = 0;
        currency.push(msg.sender, amount);
    }

    function settle(uint256 id) external {
        Auction storage auction = auctions[id];
        require(auction.seller != address(0) && block.timestamp >= auction.end, "not ended");
        require(!auction.settled, "settled");
        auction.settled = true;
        if (auction.leader == address(0) || auction.highest < auction.reserve) {
            if (auction.leader != address(0)) {
                credits[auction.currency][auction.leader] += auction.highest;
            }
            auction.lot.push(auction.seller, auction.lotAmount);
            emit Settled(id, address(0), 0);
            return;
        }
        auction.lot.push(auction.leader, auction.lotAmount);
        auction.currency.push(auction.seller, auction.highest);
        emit Settled(id, auction.leader, auction.highest);
    }

    function _create(IERC20 lot, uint256 lotAmount, IERC20 currency, uint64 end) private returns (uint256 id) {
        require(lotAmount > 0 && end > block.timestamp, "wrong lot or time");
        id = ++count;
        Auction storage auction = auctions[id];
        auction.seller = msg.sender;
        auction.lot = lot;
        auction.lotAmount = lotAmount;
        auction.currency = currency;
        auction.end = end;
        lot.pull(msg.sender, lotAmount);
        emit Created(id, msg.sender, lotAmount, end);
    }
}
