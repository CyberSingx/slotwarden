// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Setup} from "./Setup.sol";

abstract contract Roles is Setup {
    bytes32 public constant GOVERNOR = keccak256("GOVERNOR");
    bytes32 public constant GUARDIAN = keccak256("GUARDIAN");
    /// Everyone has this role.
    bytes32 public constant ANYONE = bytes32(0);

    mapping(bytes32 => mapping(address => bool)) public hasRole;
    /// Who can give and take a role.
    mapping(bytes32 => bytes32) public adminOf;
    uint256[48] private __gap;

    event RoleSet(bytes32 indexed role, address indexed account, bool granted);
    event AdminSet(bytes32 indexed role, bytes32 indexed admin);

    modifier onlyRole(bytes32 role) {
        _checkRole(role);
        _;
    }

    function setRole(bytes32 role, address account, bool granted) external onlyRole(adminOf[role]) {
        _setRole(role, account, granted);
    }

    function setAdmin(bytes32 role, bytes32 admin) external onlyRole(GOVERNOR) {
        _setAdmin(role, admin);
    }

    function _checkRole(bytes32 role) internal view {
        require(role == ANYONE || hasRole[role][msg.sender], "missing role");
    }

    function _setAdmin(bytes32 role, bytes32 admin) internal {
        adminOf[role] = admin;
        emit AdminSet(role, admin);
    }

    function _setRole(bytes32 role, address account, bool granted) internal {
        hasRole[role][account] = granted;
        emit RoleSet(role, account, granted);
    }
}
