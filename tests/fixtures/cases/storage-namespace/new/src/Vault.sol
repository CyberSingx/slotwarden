// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {OwnableUpgradeable} from "@openzeppelin/contracts-upgradeable/access/OwnableUpgradeable.sol";
import {UUPSUpgradeable} from "@openzeppelin/contracts/proxy/utils/UUPSUpgradeable.sol";

contract Vault is OwnableUpgradeable, UUPSUpgradeable {
    /// @custom:storage-location erc7201:slotwarden.test.vault
    struct VaultStorage {
        uint256 deposits;
        address asset;
        uint256 total;
    }

    // keccak256(abi.encode(uint256(keccak256("slotwarden.test.vault")) - 1)) & ~bytes32(uint256(0xff))
    bytes32 private constant VAULT_STORAGE = 0x24b5bf3a4b547cca98e9f7a8f93d01c65f617f546ca95b64a147f7bfa4981e00;

    /// @custom:oz-upgrades-unsafe-allow constructor
    constructor() {
        _disableInitializers();
    }

    function initialize(address owner_, address asset_) external initializer {
        __Ownable_init(owner_);
        _vault().asset = asset_;
    }

    function record(uint256 amount) external {
        _vault().total += amount;
    }

    function _vault() private pure returns (VaultStorage storage $) {
        assembly {
            $.slot := VAULT_STORAGE
        }
    }

    function _authorizeUpgrade(address) internal override onlyOwner {}
}
