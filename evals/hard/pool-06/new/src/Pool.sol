// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Queue} from "./Queue.sol";
import {IStrategy, Strategies} from "./Strategies.sol";
import {IERC20, Tokens} from "./Tokens.sol";

/// Users share the result of one strategy. Leaving takes two steps: request, then claim.
contract Pool is Strategies, Queue {
    using Tokens for IERC20;

    uint256 public constant BASIS_POINTS = 10_000;
    uint256 public constant MAX_FEE = 2_000;
    uint256 internal constant VIRTUAL_SHARES = 1e6;

    IERC20 public asset;
    mapping(address => uint256) public shares;
    uint256 public totalShares;
    /// Tokens in this contract that belong to the holders of shares.
    uint256 public idle;
    /// The value of the strategy at the last report.
    uint256 public invested;
    uint256 public feeBps;
    bool public paused;
    bool internal _entered;

    event Deposited(address indexed user, uint256 assets, uint256 minted);
    event Requested(address indexed user, uint256 assets, uint256 burned);
    event FeeChanged(uint256 feeBps);
    event PauseChanged(bool paused);
    event Rescued(address indexed safe, uint256 amount);
    event Reported(uint256 value, uint256 profit, uint256 loss, uint256 feeShares);

    modifier nonReentrant() {
        require(!_entered, "reentered");
        _entered = true;
        _;
        _entered = false;
    }

    constructor() {
        _disableInitializers();
    }

    function initialize(address owner_, address manager_, IERC20 asset_, IStrategy strategy_) external initializer {
        owner = owner_;
        manager = manager_;
        asset = asset_;
        strategy = strategy_;
        feeBps = 1_000;
    }

    // Users

    function deposit(uint256 assets) external nonReentrant returns (uint256 minted) {
        require(!paused, "paused");
        minted = convertToShares(assets);
        require(minted > 0, "nothing to mint");
        shares[msg.sender] += minted;
        totalShares += minted;
        idle += assets;
        asset.pull(msg.sender, assets);
        emit Deposited(msg.sender, assets, minted);
    }

    function request(uint256 amount) external nonReentrant returns (uint256 id) {
        uint256 assets = convertToAssets(amount);
        require(assets > 0, "nothing to pay");
        shares[msg.sender] -= amount;
        totalShares -= amount;
        _free(assets);
        idle -= assets;
        id = _enqueue(msg.sender, assets);
        emit Requested(msg.sender, assets, amount);
    }

    function claim(uint256 id) external nonReentrant returns (uint256 assets) {
        assets = _dequeue(id, msg.sender);
        asset.push(msg.sender, assets);
    }

    function totalAssets() public view returns (uint256) {
        return idle + invested;
    }

    function convertToAssets(uint256 amount) public view returns (uint256) {
        return (amount * (totalAssets() + 1)) / (totalShares + VIRTUAL_SHARES);
    }

    function convertToShares(uint256 assets) public view returns (uint256) {
        return (assets * (totalShares + VIRTUAL_SHARES)) / (totalAssets() + 1);
    }

    function balanceOfAssets(address user) external view returns (uint256) {
        return convertToAssets(shares[user]);
    }

    // Management

    function invest(uint256 amount) external onlyManager nonReentrant {
        idle -= amount;
        invested += amount;
        asset.push(address(strategy), amount);
        strategy.deposit(amount);
    }

    function report() external onlyManager nonReentrant {
        uint256 value = strategy.value();
        uint256 profit = value > invested ? value - invested : 0;
        uint256 loss = value < invested ? invested - value : 0;
        uint256 fee = (profit * feeBps) / BASIS_POINTS;
        uint256 feeShares = (fee * (totalShares + VIRTUAL_SHARES)) / (idle + value - fee + 1);
        invested = value;
        shares[owner] += feeShares;
        totalShares += feeShares;
        emit Reported(value, profit, loss, feeShares);
    }

    function acceptStrategy() external onlyOwner nonReentrant {
        if (invested > 0) _withdraw(invested);
        _takeNextStrategy();
    }

    /// Takes everything out of the strategy when it is in danger.
    function rescue(address safe) external onlyGuardian nonReentrant {
        uint256 amount = invested;
        paused = true;
        _withdraw(amount);
        idle -= amount;
        asset.push(safe, amount);
        emit Rescued(safe, amount);
    }

    function setFee(uint256 newFee) external onlyOwner {
        require(newFee <= MAX_FEE, "fee too high");
        feeBps = newFee;
        emit FeeChanged(newFee);
    }

    function setPaused(bool value) external onlyManager {
        paused = value;
        emit PauseChanged(value);
    }

    function _free(uint256 needed) private {
        if (needed > idle) _withdraw(needed - idle);
    }

    function _withdraw(uint256 amount) private {
        uint256 before = asset.balanceOf(address(this));
        strategy.withdraw(amount);
        require(asset.balanceOf(address(this)) >= before + amount, "strategy did not pay");
        invested -= amount;
        idle += amount;
    }
}
