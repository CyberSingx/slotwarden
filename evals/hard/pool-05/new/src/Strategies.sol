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
    uint256 public constant MAX_STRATEGY_DELAY = 30 days;

    IStrategy public strategy;
    IStrategy public nextStrategy;
    uint256 public nextStrategyAt;
    uint256 public strategyDelay;
    uint256[46] private __gap;

    event StrategyProposed(address indexed strategy, uint256 readyAt);
    event StrategyChanged(address indexed strategy);
    event StrategyDelayChanged(uint256 delay);

    /// Users who disagree have the delay to leave.
    function proposeStrategy(IStrategy candidate) external onlyOwner {
        require(address(candidate).code.length > 0, "no strategy");
        nextStrategy = candidate;
        nextStrategyAt = block.timestamp + currentStrategyDelay();
        emit StrategyProposed(address(candidate), nextStrategyAt);
    }

    function cancelStrategy() external onlyOwner {
        delete nextStrategy;
        delete nextStrategyAt;
        emit StrategyProposed(address(0), 0);
    }

    /// The default, until the owner sets a longer delay.
    function currentStrategyDelay() public view returns (uint256) {
        return strategyDelay > STRATEGY_DELAY ? strategyDelay : STRATEGY_DELAY;
    }

    /// The delay can only become longer than the default.
    function setStrategyDelay(uint256 newDelay) external onlyOwner {
        _setStrategyDelay(newDelay);
    }

    function _setStrategyDelay(uint256 newDelay) internal {
        require(newDelay >= STRATEGY_DELAY && newDelay <= MAX_STRATEGY_DELAY, "bad delay");
        strategyDelay = newDelay;
        emit StrategyDelayChanged(newDelay);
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
