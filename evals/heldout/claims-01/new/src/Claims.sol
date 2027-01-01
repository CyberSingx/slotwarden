// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Setup} from "./Setup.sol";
import {IERC20, Tokens} from "./Tokens.sol";

/// Distributes tokens to the accounts of a list. Only the Merkle root of each list is stored.
contract Claims is Setup {
    using Tokens for IERC20;

    struct Round {
        IERC20 token;
        bytes32 root;
        uint256 remaining;
        uint64 deadline;
    }

    address public owner;
    uint256 public roundCount;
    mapping(uint256 => Round) public rounds;
    mapping(uint256 => mapping(address => bool)) public claimed;

    event Opened(uint256 indexed round, bytes32 root, uint256 total);
    event Claimed(uint256 indexed round, address indexed account, address to, uint256 amount);
    event Closed(uint256 indexed round, uint256 returned);

    modifier onlyOwner() {
        require(msg.sender == owner, "not the owner");
        _;
    }

    constructor() {
        _disableInitializers();
    }

    function initialize(address owner_) external initializer {
        owner = owner_;
    }

    function open(IERC20 token, bytes32 root, uint256 total, uint64 deadline)
        external
        onlyOwner
        returns (uint256 round)
    {
        require(deadline > block.timestamp, "wrong deadline");
        round = ++roundCount;
        rounds[round] = Round(token, root, total, deadline);
        token.pull(msg.sender, total);
        emit Opened(round, root, total);
    }

    function claim(uint256 round, uint256 amount, bytes32[] calldata proof) external {
        _check(round, msg.sender, amount, proof);
        _pay(round, msg.sender, msg.sender, amount);
    }

    function claimMany(uint256[] calldata list, uint256[] calldata amounts, bytes32[][] calldata proofs) external {
        require(list.length == amounts.length && list.length == proofs.length, "different lengths");
        // Nothing is paid unless every claim is valid.
        for (uint256 i = 0; i < list.length; i++) {
            _check(list[i], msg.sender, amounts[i], proofs[i]);
        }
        for (uint256 i = 0; i < list.length; i++) {
            _pay(list[i], msg.sender, msg.sender, amounts[i]);
        }
    }

    /// After the deadline the owner gets back what nobody claimed.
    function close(uint256 round) external onlyOwner {
        require(block.timestamp > rounds[round].deadline, "still open");
        uint256 returned = rounds[round].remaining;
        rounds[round].remaining = 0;
        rounds[round].token.push(owner, returned);
        emit Closed(round, returned);
    }

    function _check(uint256 round, address account, uint256 amount, bytes32[] calldata proof) private view {
        require(block.timestamp <= rounds[round].deadline, "closed");
        require(!claimed[round][account], "already claimed");
        bytes32 node = keccak256(bytes.concat(keccak256(abi.encode(round, account, amount))));
        for (uint256 i = 0; i < proof.length; i++) {
            bytes32 other = proof[i];
            node = node < other ? keccak256(abi.encode(node, other)) : keccak256(abi.encode(other, node));
        }
        require(node == rounds[round].root, "not in the list");
    }

    function _pay(uint256 round, address account, address to, uint256 amount) private {
        claimed[round][account] = true;
        rounds[round].remaining -= amount;
        rounds[round].token.push(to, amount);
        emit Claimed(round, account, to, amount);
    }
}
