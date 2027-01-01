// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Wad} from "./Wad.sol";

abstract contract Interest {
    uint256 public constant YEAR = 365 days;
    uint256 public constant BASE_RATE = 0.02e18;
    uint256 public constant SLOPE = 0.2e18;

    uint256 public totalDebt;
    uint256 public totalDebtShares;
    uint256 public cash;
    uint256 public reserves;
    uint256 public reserveFactor;
    uint256 public lastAccrual;
    uint256[44] private __gap;

    event Accrued(uint256 interest, uint256 toReserves);

    /// Interest is charged before the function runs.
    modifier accrues() {
        accrue();
        _;
    }

    function accrue() public {
        uint256 elapsed = block.timestamp - lastAccrual;
        if (elapsed == 0) return;
        lastAccrual = block.timestamp;
        uint256 interest = Wad.mulUp(totalDebt, borrowRate() * elapsed, YEAR * Wad.ONE);
        uint256 toReserves = Wad.mulDown(interest, reserveFactor, Wad.ONE);
        totalDebt += interest;
        reserves += toReserves;
        emit Accrued(interest, toReserves);
    }

    /// Yearly rate with 18 decimals.
    function borrowRate() public view returns (uint256) {
        return BASE_RATE + Wad.mulDown(SLOPE, utilization(), Wad.ONE);
    }

    /// The part of the assets that is lent, with 18 decimals.
    function utilization() public view returns (uint256) {
        uint256 total = cash + totalDebt;
        return total == 0 ? 0 : Wad.mulDown(totalDebt, Wad.ONE, total);
    }

    function totalAssets() public view returns (uint256) {
        return cash + totalDebt - reserves;
    }

    function _addDebt(uint256 amount) internal returns (uint256 shares) {
        shares = totalDebtShares == 0 ? amount : Wad.mulUp(amount, totalDebtShares, totalDebt);
        totalDebtShares += shares;
        totalDebt += amount;
    }

    function _removeDebt(uint256 amount, uint256 shares) internal {
        totalDebtShares -= shares;
        totalDebt -= amount;
    }
}
