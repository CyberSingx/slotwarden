// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Setup} from "./Setup.sol";

abstract contract Roles is Setup {
    bytes32 public constant GOVERNOR = keccak256("GOVERNOR");
    bytes32 public constant GUARDIAN = keccak256("GUARDIAN");

    mapping(bytes32 => mapping(address => bool)) public hasRole;
    mapping(bytes32 => bytes32) internal _adminOf;
    uint256[48] private __gap;

    event RoleSet(bytes32 indexed role, address indexed account, bool granted);
    event AdminSet(bytes32 indexed role, bytes32 indexed admin);

    modifier onlyRole(bytes32 role) {
        _checkRole(role);
        _;
    }

    function setRole(bytes32 role, address account, bool granted) external onlyRole(adminOf(role)) {
        _setRole(role, account, granted);
    }

    function setAdmin(bytes32 role, bytes32 admin) external onlyRole(GOVERNOR) {
        require(role != GOVERNOR, "fixed");
        _adminOf[role] = admin;
        emit AdminSet(role, admin);
    }

    /// The governor, unless there is another admin.
    function adminOf(bytes32 role) public view returns (bytes32) {
        bytes32 admin = _adminOf[role];
        return admin == bytes32(0) ? GOVERNOR : admin;
    }

    function _checkRole(bytes32 role) internal view {
        require(hasRole[role][msg.sender], "missing role");
    }

    function _setRole(bytes32 role, address account, bool granted) internal {
        hasRole[role][account] = granted;
        emit RoleSet(role, account, granted);
    }
}
