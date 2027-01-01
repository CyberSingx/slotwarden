// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Setup} from "./Setup.sol";

abstract contract Access is Setup {
    address public owner;
    address public pendingOwner;
    address public manager;
    uint256[47] private __gap;

    event OwnershipOffered(address indexed account);
    event OwnershipTransferred(address indexed previous, address indexed current);
    event ManagerChanged(address indexed manager);

    modifier onlyOwner() {
        require(msg.sender == owner, "not the owner");
        _;
    }

    modifier onlyManager() {
        require(msg.sender == manager || msg.sender == owner, "not the manager");
        _;
    }

    function transferOwnership(address account) external onlyOwner {
        pendingOwner = account;
        emit OwnershipOffered(account);
    }

    function acceptOwnership() external {
        require(msg.sender == pendingOwner, "not the pending owner");
        delete pendingOwner;
        emit OwnershipTransferred(owner, msg.sender);
        owner = msg.sender;
    }

    function setManager(address account) external onlyOwner {
        manager = account;
        emit ManagerChanged(account);
    }
}
