// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Cancellations} from "./Cancellations.sol";
import {Order, OrderLib} from "./OrderLib.sol";
import {Owned} from "./Owned.sol";
import {Signatures} from "./Signatures.sol";
import {IERC20, Tokens} from "./Tokens.sol";

/// Settles signed orders. Makers and takers approve this contract for the tokens they give.
contract Exchange is Owned, Signatures, Cancellations {
    using Tokens for IERC20;

    uint256 public constant BASIS_POINTS = 10_000;
    uint256 public constant MAX_FEE = 100;

    mapping(bytes32 => uint256) public filled;
    address public feeCollector;
    uint256 public feeBps;
    bool public paused;
    bool internal _entered;

    event Filled(bytes32 indexed id, address indexed maker, address indexed taker, uint256 sold, uint256 paid);
    event FeeChanged(uint256 feeBps, address collector);

    modifier nonReentrant() {
        require(!_entered, "reentered");
        _entered = true;
        _;
        _entered = false;
    }

    constructor() {
        _disableInitializers();
    }

    function initialize(address owner_, address collector) external initializer {
        _setOwner(owner_);
        feeCollector = collector;
        feeBps = 10;
    }

    /// Buys `amount` of the token that the maker sells.
    function fill(Order calldata order, bytes calldata signature, uint256 amount, address to)
        external
        nonReentrant
        returns (uint256 paid)
    {
        require(!paused, "paused");
        require(block.timestamp <= order.expiry, "expired");
        require(order.taker == address(0) || order.taker == msg.sender, "not the taker");
        require(!isCancelled(order.maker, order.nonce), "cancelled");
        bytes32 id = OrderLib.hash(order);
        _checkSignature(order.maker, id, signature);
        require(amount > 0 && filled[id] + amount <= order.sellAmount, "too much");
        filled[id] += amount;
        paid = _priceOf(order, amount);
        uint256 fee = (paid * feeBps) / BASIS_POINTS;
        order.buy.move(msg.sender, order.maker, paid - fee);
        order.buy.move(msg.sender, feeCollector, fee);
        order.sell.move(order.maker, to, amount);
        emit Filled(id, order.maker, msg.sender, amount, paid);
    }

    function setFee(uint256 newFee, address collector) external onlyOwner {
        require(newFee <= MAX_FEE, "fee too high");
        require(collector != address(0), "no collector");
        feeBps = newFee;
        feeCollector = collector;
        emit FeeChanged(newFee, collector);
    }

    function setPaused(bool value) external onlyOwner {
        paused = value;
    }

    /// Rounds up, so that small parts are not cheaper.
    function _priceOf(Order calldata order, uint256 amount) private pure returns (uint256) {
        return (amount * order.buyAmount + order.sellAmount - 1) / order.sellAmount;
    }
}
