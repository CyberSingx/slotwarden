// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Setup} from "./Setup.sol";

abstract contract Roles is Setup {
    bytes32 public constant GOVERNOR = keccak256("GOVERNOR");
    bytes32 public constant GUARDIAN = keccak256("GUARDIAN");

    mapping(bytes32 => mapping(address => bool)) public hasRole;
    uint256[49] private __gap;

    event RoleSet(bytes32 indexed role, address indexed account, bool granted);

    modifier onlyRole(bytes32 role) {
        _checkRole(role);
        _;
    }

    function setRole(bytes32 role, address account, bool granted) external onlyRole(GOVERNOR) {
        _setRole(role, account, granted);
    }

    function _checkRole(bytes32 role) internal view {
        require(hasRole[role][msg.sender], "missing role");
    }

    function _setRole(bytes32 role, address account, bool granted) internal {
        hasRole[role][account] = granted;
        emit RoleSet(role, account, granted);
    }
}
