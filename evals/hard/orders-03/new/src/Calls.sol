// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Order} from "./OrderLib.sol";

library Calls {
    /// Lets the taker use the sold tokens before the payment, for example in another market.
    function run(Order calldata order, address target, bytes calldata data) internal {
        require(target != address(order.sell) && target != address(order.buy), "bad target");
        require(target != address(this) && target.code.length > 0, "bad target");
        (bool ok,) = target.call(data);
        require(ok, "call failed");
    }
}
