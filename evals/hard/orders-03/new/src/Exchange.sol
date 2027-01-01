// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Calls} from "./Calls.sol";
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
    event PauseChanged(bool paused);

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
        bytes32 id;
        (id, paid) = _open(order, signature, amount);
        _pay(order, paid);
        order.sell.move(order.maker, to, amount);
        emit Filled(id, order.maker, msg.sender, amount, paid);
    }

    /// Like `fill`, but the taker gets the tokens first and pays after a call.
    function fillWithCall(
        Order calldata order,
        bytes calldata signature,
        uint256 amount,
        address to,
        address target,
        bytes calldata data
    ) external nonReentrant returns (uint256 paid) {
        bytes32 id;
        (id, paid) = _open(order, signature, amount);
        order.sell.move(order.maker, to, amount);
        Calls.run(order, target, data);
        _pay(order, paid);
        emit Filled(id, order.maker, msg.sender, amount, paid);
    }

    function _open(Order calldata order, bytes calldata signature, uint256 amount)
        private
        returns (bytes32 id, uint256 paid)
    {
        require(!paused, "paused");
        require(block.timestamp <= order.expiry, "expired");
        require(order.taker == address(0) || order.taker == msg.sender, "not the taker");
        require(!isCancelled(order.maker, order.nonce), "cancelled");
        id = OrderLib.hash(order);
        _checkSignature(order.maker, id, signature);
        require(amount > 0 && filled[id] + amount <= order.sellAmount, "too much");
        filled[id] += amount;
        paid = OrderLib.price(order, amount);
    }

    function _pay(Order calldata order, uint256 paid) private {
        uint256 fee = (paid * feeBps) / BASIS_POINTS;
        order.buy.move(msg.sender, order.maker, paid - fee);
        order.buy.move(msg.sender, feeCollector, fee);
    }

    function remaining(Order calldata order) external view returns (uint256) {
        if (block.timestamp > order.expiry || isCancelled(order.maker, order.nonce)) return 0;
        return order.sellAmount - filled[OrderLib.hash(order)];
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
        emit PauseChanged(value);
    }
}
