// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

abstract contract LegacyInitializable {
    bool private initialized;
    bool private initializing;

    modifier initializer() {
        require(initializing || !initialized, "already initialized");
        bool first = !initializing;
        if (first) {
            initializing = true;
            initialized = true;
        }
        _;
        if (first) initializing = false;
    }
}

contract Registry is LegacyInitializable {
    address public guardian;
    mapping(address => uint256) public stakes;
    uint256 public totalStake;

    constructor() initializer {}

    function initialize(address guardian_) external initializer {
        guardian = guardian_;
    }

    function stake(uint256 amount) external {
        stakes[msg.sender] += amount;
    }
}
