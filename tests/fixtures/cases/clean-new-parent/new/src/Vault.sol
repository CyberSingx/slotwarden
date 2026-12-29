// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {OwnableUpgradeable} from "@openzeppelin/contracts-upgradeable/access/OwnableUpgradeable.sol";
import {ERC20Upgradeable} from "@openzeppelin/contracts-upgradeable/token/ERC20/ERC20Upgradeable.sol";
import {UUPSUpgradeable} from "@openzeppelin/contracts/proxy/utils/UUPSUpgradeable.sol";

abstract contract Fees {
    uint256 internal feeBps;
    uint256[49] private __gap;
}

abstract contract Limits {
    uint256 internal cap;
    uint256[49] private __gap;
}

contract Vault is OwnableUpgradeable, ERC20Upgradeable, UUPSUpgradeable, Fees, Limits {
    enum State {
        Open,
        Paused
    }

    struct Position {
        uint128 amount;
        uint64 since;
    }

    address public asset;
    uint96 public nonce;
    uint256 public total;
    State public state;
    mapping(address => Position) public positions;

    /// @custom:oz-upgrades-unsafe-allow constructor
    constructor() {
        _disableInitializers();
    }

    function initialize(address owner_, address asset_) external initializer {
        __Ownable_init(owner_);
        __ERC20_init("Vault share", "VS");
        asset = asset_;
        cap = 1_000_000;
        feeBps = 10;
    }

    function record(uint128 amount) external {
        require(state == State.Open && total + amount <= cap, "closed");
        positions[msg.sender] = Position(amount, uint64(block.timestamp));
        total += amount;
        nonce++;
    }

    function initializeV2() external reinitializer(2) {
        __ERC20_init("Vault share", "VS");
    }

    function _authorizeUpgrade(address) internal override onlyOwner {}
}
