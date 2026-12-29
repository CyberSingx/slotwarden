// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Initializable} from "@openzeppelin/contracts-upgradeable/proxy/utils/Initializable.sol";

contract Registry is Initializable {
    address public guardian;
    mapping(address => uint256) public stakes;
    uint256 public totalStake;

    /// @custom:oz-upgrades-unsafe-allow constructor
    constructor() {
        _disableInitializers();
    }

    function initialize(address guardian_) external initializer {
        guardian = guardian_;
    }

    function stake(uint256 amount) external {
        stakes[msg.sender] += amount;
    }
}
