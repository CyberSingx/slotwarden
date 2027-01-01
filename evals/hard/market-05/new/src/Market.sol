// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Interest} from "./Interest.sol";
import {IPriceFeed, Pricing} from "./Pricing.sol";
import {IERC20, Tokens} from "./Tokens.sol";
import {Wad} from "./Wad.sol";

interface IBorrower {
    function onBorrow(uint256 amount, bytes calldata data) external;
}

/// Suppliers lend one asset. Borrowers lock one collateral token. Both tokens have 18 decimals.
contract Market is Pricing, Interest {
    using Tokens for IERC20;

    struct Account {
        uint256 collateral;
        uint256 debtShares;
    }

    uint256 public constant BORROW_LIMIT = 0.75e18;
    uint256 public constant LIQUIDATION_LIMIT = 0.85e18;
    uint256 public constant BONUS = 1.05e18;
    uint256 public constant MAX_RESERVE_FACTOR = 0.3e18;
    uint256 internal constant VIRTUAL_SHARES = 1e6;

    IERC20 public asset;
    IERC20 public collateral;
    mapping(address => Account) public accounts;
    mapping(address => uint256) public supplyShares;
    uint256 public totalSupplyShares;
    bool public paused;
    bool private _entered;

    event Supplied(address indexed user, uint256 amount, uint256 shares);
    event Redeemed(address indexed user, uint256 amount, uint256 shares);
    event CollateralAdded(address indexed user, uint256 amount);
    event CollateralRemoved(address indexed user, uint256 amount);
    event Borrowed(address indexed user, uint256 amount);
    event Repaid(address indexed user, address indexed payer, uint256 amount);
    event Liquidated(address indexed user, address indexed by, uint256 repaid, uint256 seized);
    event ReservesCollected(address indexed to, uint256 amount);
    event ReserveFactorChanged(uint256 factor);
    event PauseChanged(bool paused);

    modifier nonReentrant() {
        require(!_entered, "reentered");
        _entered = true;
        _;
        _entered = false;
    }

    modifier whenNotPaused() {
        require(!paused, "paused");
        _;
    }

    constructor() {
        _disableInitializers();
    }

    function initialize(address governor, IERC20 asset_, IERC20 collateral_, IPriceFeed feed_) external initializer {
        _setRole(GOVERNOR, governor, true);
        _setFeed(feed_);
        asset = asset_;
        collateral = collateral_;
        reserveFactor = 0.1e18;
        lastAccrual = block.timestamp;
    }

    // Suppliers

    function supply(uint256 amount) external nonReentrant whenNotPaused returns (uint256 shares) {
        accrue();
        shares = Wad.mulDown(amount, totalSupplyShares + VIRTUAL_SHARES, totalAssets() + 1);
        require(shares > 0, "nothing to mint");
        supplyShares[msg.sender] += shares;
        totalSupplyShares += shares;
        cash += amount;
        asset.pull(msg.sender, amount);
        emit Supplied(msg.sender, amount, shares);
    }

    function redeem(uint256 shares) external nonReentrant returns (uint256 amount) {
        accrue();
        amount = Wad.mulDown(shares, totalAssets() + 1, totalSupplyShares + VIRTUAL_SHARES);
        supplyShares[msg.sender] -= shares;
        totalSupplyShares -= shares;
        cash -= amount;
        asset.push(msg.sender, amount);
        emit Redeemed(msg.sender, amount, shares);
    }

    // Borrowers

    function addCollateral(uint256 amount) external whenNotPaused {
        accounts[msg.sender].collateral += amount;
        collateral.pull(msg.sender, amount);
        emit CollateralAdded(msg.sender, amount);
    }

    function removeCollateral(uint256 amount) external {
        accrue();
        accounts[msg.sender].collateral -= amount;
        // During a callback the limit is checked at the end.
        if (!_entered) require(_isWithin(msg.sender, BORROW_LIMIT), "too much debt");
        collateral.push(msg.sender, amount);
        emit CollateralRemoved(msg.sender, amount);
    }

    function borrow(uint256 amount) external nonReentrant whenNotPaused {
        accrue();
        accounts[msg.sender].debtShares += _addDebt(amount);
        cash -= amount;
        require(_isWithin(msg.sender, BORROW_LIMIT), "too much debt");
        asset.push(msg.sender, amount);
        emit Borrowed(msg.sender, amount);
    }

    /// Pays first and calls the borrower, who can then add the collateral.
    function borrowWithCallback(uint256 amount, bytes calldata data) external nonReentrant whenNotPaused {
        accrue();
        accounts[msg.sender].debtShares += _addDebt(amount);
        cash -= amount;
        asset.push(msg.sender, amount);
        IBorrower(msg.sender).onBorrow(amount, data);
        require(_isWithin(msg.sender, BORROW_LIMIT), "too much debt");
        emit Borrowed(msg.sender, amount);
    }

    function repay(address user, uint256 amount) external nonReentrant returns (uint256 paid) {
        accrue();
        paid = _repay(user, amount);
        emit Repaid(user, msg.sender, paid);
    }

    function liquidate(address user, uint256 amount) external nonReentrant returns (uint256 seized) {
        accrue();
        require(!_isWithin(user, LIQUIDATION_LIMIT), "account is healthy");
        uint256 repaid = _repay(user, amount);
        seized = _seizable(user, repaid);
        accounts[user].collateral -= seized;
        collateral.push(msg.sender, seized);
        emit Liquidated(user, msg.sender, repaid, seized);
    }

    function debtOf(address user) public view returns (uint256) {
        uint256 shares = accounts[user].debtShares;
        return shares == 0 ? 0 : Wad.mulUp(shares, totalDebt, totalDebtShares);
    }

    /// What the shares of a supplier are worth at the last accrual.
    function suppliedBy(address user) external view returns (uint256) {
        return Wad.mulDown(supplyShares[user], totalAssets() + 1, totalSupplyShares + VIRTUAL_SHARES);
    }

    // Administration

    function setReserveFactor(uint256 newFactor) external onlyRole(GOVERNOR) {
        require(newFactor <= MAX_RESERVE_FACTOR, "factor too high");
        accrue();
        reserveFactor = newFactor;
        emit ReserveFactorChanged(newFactor);
    }

    function collectReserves(address to) external onlyRole(GOVERNOR) nonReentrant {
        accrue();
        uint256 amount = reserves < cash ? reserves : cash;
        reserves -= amount;
        cash -= amount;
        asset.push(to, amount);
        emit ReservesCollected(to, amount);
    }

    function setPaused(bool value) external onlyRole(GUARDIAN) {
        paused = value;
        emit PauseChanged(value);
    }

    function _repay(address user, uint256 amount) private returns (uint256 paid) {
        uint256 debt = debtOf(user);
        paid = amount < debt ? amount : debt;
        require(paid > 0, "nothing to repay");
        uint256 shares = accounts[user].debtShares;
        if (paid < debt) shares = Wad.mulDown(paid, totalDebtShares, totalDebt);
        _removeDebt(paid, shares);
        accounts[user].debtShares -= shares;
        cash += paid;
        asset.pull(msg.sender, paid);
    }

    function _seizable(address user, uint256 repaid) private view returns (uint256) {
        uint256 amount = Wad.mulDown(repaid, BONUS, _price());
        uint256 available = accounts[user].collateral;
        return amount < available ? amount : available;
    }

    function _isWithin(address user, uint256 limit) private view returns (bool) {
        uint256 debt = debtOf(user);
        if (debt == 0) return true;
        uint256 value = Wad.mulDown(accounts[user].collateral, _price(), Wad.ONE);
        return debt <= Wad.mulDown(value, limit, Wad.ONE);
    }
}
