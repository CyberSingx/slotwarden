// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {IERC20} from "./Tokens.sol";

/// The maker sells `sellAmount` for `buyAmount`. Without a taker, anyone can fill the order.
struct Order {
    address maker;
    address taker;
    IERC20 sell;
    IERC20 buy;
    uint256 sellAmount;
    uint256 buyAmount;
    uint256 nonce;
    uint256 expiry;
    address referrer;
    uint256 referrerBps;
}

library OrderLib {
    bytes32 internal constant ORDER_TYPEHASH = keccak256(
        "Order(address maker,address taker,address sell,address buy,uint256 sellAmount,uint256 buyAmount,uint256 nonce,uint256 expiry)"
    );

    function hash(Order calldata order) internal pure returns (bytes32) {
        return keccak256(
            abi.encode(
                ORDER_TYPEHASH,
                order.maker,
                order.taker,
                order.sell,
                order.buy,
                order.sellAmount,
                order.buyAmount,
                order.nonce,
                order.expiry
            )
        );
    }

    /// Rounds up, so that small parts are not cheaper.
    function price(Order calldata order, uint256 amount) internal pure returns (uint256) {
        return (amount * order.buyAmount + order.sellAmount - 1) / order.sellAmount;
    }
}
