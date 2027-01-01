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

    event Created(uint256 indexed id, address indexed sender, address indexed recipient, uint256 deposit);
    event Withdrawn(uint256 indexed id, address indexed to, uint256 amount);
    event Extended(uint256 indexed id, uint256 deposit, uint256 stop);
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

    /// The sender can give a stream more time.
    function extend(uint256 id, uint64 stop) external {
        Stream storage stream = streams[id];
        require(msg.sender == stream.sender, "not the sender");
        require(!stream.closed && block.timestamp < stream.stop, "ended");
        require(stop > stream.stop, "not later");
        stream.stop = stop;
        emit Extended(id, stream.deposit, stop);
    }

    /// The recipient keeps what is earned, and the rest goes back to the sender.
    function cancel(uint256 id) external {
        Stream storage stream = streams[id];
        require(msg.sender == stream.sender || msg.sender == stream.recipient, "not a party");
        require(!stream.closed, "closed");
        uint256 paid = available(id);
        uint256 refunded = stream.deposit - stream.withdrawn - paid;
        stream.closed = true;
        stream.token.push(stream.recipient, paid);
        stream.token.push(stream.sender, refunded);
        emit Cancelled(id, paid, refunded);
    }

    function _pay(uint256 id, address to, uint128 amount) private {
        require(amount <= available(id), "more than available");
        streams[id].withdrawn += amount;
        streams[id].token.push(to, amount);
        emit Withdrawn(id, to, amount);
    }
}
