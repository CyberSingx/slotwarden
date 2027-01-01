// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Setup} from "./Setup.sol";
import {IERC20, Tokens} from "./Tokens.sol";

/// Pays a deposit to a recipient, evenly over time.
contract Streams is Setup {
    using Tokens for IERC20;

    struct Stream {
        IERC20 token;
        address sender;
        address recipient;
        uint128 deposit;
        uint128 withdrawn;
        uint64 start;
        uint64 stop;
        bool closed;
    }

    uint256 public count;
    mapping(uint256 => Stream) public streams;
    mapping(address => mapping(address => bool)) public isOperator;

    event Created(uint256 indexed id, address indexed sender, address indexed recipient, uint256 deposit);
    event Withdrawn(uint256 indexed id, address indexed to, uint256 amount);
    event OperatorSet(address indexed account, address indexed operator, bool allowed);
    event Cancelled(uint256 indexed id, uint256 paid, uint256 refunded);

    constructor() {
        _disableInitializers();
    }

    function initialize() external initializer {
        count = 0;
    }

    function create(address recipient, IERC20 token, uint128 deposit, uint64 start, uint64 stop)
        external
        returns (uint256 id)
    {
        require(recipient != address(0) && deposit > 0, "nothing to stream");
        require(start >= block.timestamp && stop > start, "wrong times");
        id = ++count;
        streams[id] = Stream(token, msg.sender, recipient, deposit, 0, start, stop, false);
        token.pull(msg.sender, deposit);
        emit Created(id, msg.sender, recipient, deposit);
    }

    /// Everything that the recipient has earned so far, including what was already withdrawn.
    function earned(uint256 id) public view returns (uint256) {
        Stream storage stream = streams[id];
        if (block.timestamp <= stream.start) return 0;
        if (block.timestamp >= stream.stop) return stream.deposit;
        return uint256(stream.deposit) * (block.timestamp - stream.start) / (stream.stop - stream.start);
    }

    function available(uint256 id) public view returns (uint256) {
        Stream storage stream = streams[id];
        uint256 total = earned(id);
        if (stream.closed || total <= stream.withdrawn) return 0;
        return total - stream.withdrawn;
    }

    function withdraw(uint256 id, uint128 amount) external {
        require(msg.sender == streams[id].recipient, "not the recipient");
        _pay(id, msg.sender, amount);
    }

    /// An operator can act for an account in all of its streams.
    function setOperator(address operator, bool allowed) external {
        isOperator[msg.sender][operator] = allowed;
        emit OperatorSet(msg.sender, operator, allowed);
    }

    function withdrawTo(uint256 id, address to, uint128 amount) external {
        require(_actsFor(streams[id].recipient), "not allowed");
        require(to != address(0), "no recipient");
        _pay(id, to, amount);
    }

    /// The recipient keeps what is earned, and the rest goes back to the sender.
    function cancel(uint256 id) external {
        Stream storage stream = streams[id];
        require(_isParty(stream), "not a party");
        require(!stream.closed, "closed");
        uint256 paid = available(id);
        uint256 refunded = stream.deposit - stream.withdrawn - paid;
        stream.closed = true;
        stream.token.push(stream.recipient, paid);
        stream.token.push(stream.sender, refunded);
        emit Cancelled(id, paid, refunded);
    }

    function _actsFor(address account) private view returns (bool) {
        return msg.sender == account || isOperator[account][msg.sender];
    }

    function _isParty(Stream storage stream) private view returns (bool) {
        return _actsFor(stream.sender) || _actsFor(stream.recipient);
    }

    function _pay(uint256 id, address to, uint128 amount) private {
        require(amount <= available(id), "more than available");
        streams[id].withdrawn += amount;
        streams[id].token.push(to, amount);
        emit Withdrawn(id, to, amount);
    }
}
