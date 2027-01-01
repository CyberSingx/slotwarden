// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

library Wad {
    uint256 internal constant ONE = 1e18;

    function mulDown(uint256 a, uint256 b, uint256 c) internal pure returns (uint256) {
        return (a * b) / c;
    }

    function mulUp(uint256 a, uint256 b, uint256 c) internal pure returns (uint256) {
        uint256 product = a * b;
        return product == 0 ? 0 : (product - 1) / c + 1;
    }
}
