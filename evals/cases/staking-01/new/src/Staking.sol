// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Owned} from "./Owned.sol";

interface IERC20 {
    function transfer(address to, uint256 amount) external returns (bool);
    function transferFrom(address from, address to, uint256 amount) external returns (bool);
}

contract Staking is Owned {
    struct Position {
        uint256 amount;
        uint256 rewards;
        uint64 updatedAt;
        uint64 unlocksAt;
    }

    uint256 public constant LOCK = 7 days;
    uint256 public constant PRECISION = 1e18;

    IERC20 public token;
    uint256 public dailyRate;
    mapping(address => Position) public positions;
    uint256 public totalStaked;

    event Staked(address indexed user, uint256 amount);
    event Unstaked(address indexed user, uint256 amount);
    event Claimed(address indexed user, uint256 amount);

    constructor() {
        _disableInitializers();
    }

    function initialize(address owner_, IERC20 token_, uint256 dailyRate_) external initializer {
        owner = owner_;
        token = token_;
        dailyRate = dailyRate_;
    }

    function stake(uint256 amount) external {
        Position storage position = _settle(msg.sender);
        position.amount += amount;
        position.unlocksAt = uint64(block.timestamp + LOCK);
        totalStaked += amount;
        require(token.transferFrom(msg.sender, address(this), amount), "transfer failed");
        emit Staked(msg.sender, amount);
    }

    function stakeFrom(address payer, uint256 amount) external {
        Position storage position = _settle(msg.sender);
        position.amount += amount;
        position.unlocksAt = uint64(block.timestamp + LOCK);
        totalStaked += amount;
        require(token.transferFrom(payer, address(this), amount), "transfer failed");
        emit Staked(msg.sender, amount);
    }

    function unstake(uint256 amount) external {
        Position storage position = _settle(msg.sender);
        require(block.timestamp >= position.unlocksAt, "locked");
        position.amount -= amount;
        totalStaked -= amount;
        require(token.transfer(msg.sender, amount), "transfer failed");
        emit Unstaked(msg.sender, amount);
    }

    function claim() external {
        Position storage position = _settle(msg.sender);
        uint256 rewards = position.rewards;
        position.rewards = 0;
        require(token.transfer(msg.sender, rewards), "transfer failed");
        emit Claimed(msg.sender, rewards);
    }

    function pending(address user) public view returns (uint256) {
        Position storage position = positions[user];
        uint256 elapsed = block.timestamp - position.updatedAt;
        return position.rewards + (position.amount * dailyRate * elapsed) / 1 days / PRECISION;
    }

    function setDailyRate(uint256 rate) external onlyOwner {
        require(rate <= PRECISION / 100, "rate too high");
        dailyRate = rate;
    }

    function _settle(address user) internal returns (Position storage position) {
        position = positions[user];
        position.rewards = pending(user);
        position.updatedAt = uint64(block.timestamp);
    }
}
