// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Roles} from "./Roles.sol";

interface IPriceFeed {
    /// The value of one whole collateral token in the borrowed asset, with 8 decimals.
    function latest() external view returns (uint256 answer, uint256 updatedAt);
}

abstract contract Pricing is Roles {
    uint256 public constant MAX_AGE = 2 hours;
    uint256 internal constant PRICE_ONE = 1e8;

    IPriceFeed public feed;
    uint256[49] private __gap;

    event FeedChanged(address indexed feed);

    function setFeed(IPriceFeed newFeed) external onlyRole(GOVERNOR) {
        _setFeed(newFeed);
    }

    /// The price with the decimals of the feed.
    function _price() internal view returns (uint256) {
        (uint256 answer, uint256 updatedAt) = feed.latest();
        require(answer > 0, "no price");
        require(updatedAt + MAX_AGE >= block.timestamp, "old price");
        return answer;
    }

    /// The value of some collateral in the borrowed asset.
    function _valueOf(uint256 amount) internal view returns (uint256) {
        return (amount * _price()) / PRICE_ONE;
    }

    function _setFeed(IPriceFeed newFeed) internal {
        require(address(newFeed).code.length > 0, "no feed");
        feed = newFeed;
        emit FeedChanged(address(newFeed));
    }
}
