// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Access} from "./Access.sol";

interface IStrategy {
    /// Everything that `withdraw` could pay out now.
    function value() external view returns (uint256);
    function deposit(uint256 amount) external;
    function withdraw(uint256 amount) external;
}

abstract contract Strategies is Access {
    uint256 public constant STRATEGY_DELAY = 3 days;

    IStrategy public strategy;
    IStrategy public nextStrategy;
    uint256 public nextStrategyAt;
    uint256[47] private __gap;

    event StrategyProposed(address indexed strategy, uint256 readyAt);
    event StrategyChanged(address indexed strategy);

    /// Users who disagree have the delay to leave.
    function proposeStrategy(IStrategy candidate) external onlyOwner {
        require(address(candidate).code.length > 0, "no strategy");
        nextStrategy = candidate;
        nextStrategyAt = block.timestamp + STRATEGY_DELAY;
        emit StrategyProposed(address(candidate), nextStrategyAt);
    }

    function _takeNextStrategy() internal {
        require(address(nextStrategy) != address(0), "nothing proposed");
        require(block.timestamp >= nextStrategyAt, "too early");
        strategy = nextStrategy;
        delete nextStrategy;
        delete nextStrategyAt;
        emit StrategyChanged(address(strategy));
    }
}
