// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Setup} from "./Setup.sol";

abstract contract Owned is Setup {
    address public owner;
    address public pendingOwner;
    uint256[48] private __gap;

    event OwnershipOffered(address indexed account);
    event OwnershipTransferred(address indexed previous, address indexed current);

    modifier onlyOwner() {
        require(msg.sender == owner, "not the owner");
        _;
    }

    function transferOwnership(address account) external onlyOwner {
        pendingOwner = account;
        emit OwnershipOffered(account);
    }

    function acceptOwnership() external {
        require(msg.sender == pendingOwner, "not the pending owner");
        delete pendingOwner;
        _setOwner(msg.sender);
    }

    function renounceOwnership() external onlyOwner {
        _setOwner(address(0));
    }

    function _setOwner(address account) internal {
        emit OwnershipTransferred(owner, account);
        owner = account;
    }
}
