// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Owned} from "./Owned.sol";

contract Vault is Owned {
    uint256 public constant BASIS_POINTS = 10_000;
    uint256 public constant MAX_FEE = 500;

    mapping(address => uint256) public shares;
    uint256 public totalShares;
    uint256 public totalAssets;
    uint256 public feeBps;
    address public feeRecipient;
    bool public paused;

    event Deposited(address indexed user, uint256 assets, uint256 minted);
    event Withdrawn(address indexed user, uint256 assets, uint256 fee);

    constructor() {
        _disableInitializers();
    }

    function initialize(address owner_, address feeRecipient_) external initializer {
        owner = owner_;
        feeRecipient = feeRecipient_;
        feeBps = 30;
    }

    function deposit() external payable returns (uint256 minted) {
        require(!paused, "paused");
        minted = totalShares == 0 ? msg.value : (msg.value * totalShares) / totalAssets;
        require(minted > 0, "nothing to mint");
        shares[msg.sender] += minted;
        totalShares += minted;
        totalAssets += msg.value;
        emit Deposited(msg.sender, msg.value, minted);
    }

    function withdraw(uint256 amount) external {
        uint256 assets = convertToAssets(amount);
        uint256 fee = (assets * feeBps) / BASIS_POINTS;
        _remove(msg.sender, amount, assets);
        _pay(feeRecipient, fee);
        _pay(msg.sender, assets - fee);
        emit Withdrawn(msg.sender, assets, fee);
    }

    function convertToAssets(uint256 amount) public view returns (uint256) {
        return totalShares == 0 ? 0 : (amount * totalAssets) / totalShares;
    }

    function setFee(uint256 newFee) external onlyOwner {
        require(newFee <= MAX_FEE, "fee too high");
        feeBps = newFee;
    }

    function setFeeRecipient(address recipient) external onlyOwner {
        require(recipient != address(0), "no recipient");
        feeRecipient = recipient;
    }

    function setPaused(bool value) external onlyOwner {
        paused = value;
    }

    function _remove(address user, uint256 amount, uint256 assets) private {
        shares[user] -= amount;
        totalShares -= amount;
        totalAssets -= assets;
    }

    function _pay(address to, uint256 amount) private {
        (bool ok,) = to.call{value: amount}("");
        require(ok, "payment failed");
    }
}
