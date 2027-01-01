// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Proof, Token} from "./Proof.sol";

interface IMarket {
    function initialize(address governor, address asset, address collateral, address feed) external;
    function supply(uint256 amount) external returns (uint256);
    function redeem(uint256 shares) external returns (uint256);
    function addCollateral(uint256 amount) external;
    function removeCollateral(uint256 amount) external;
    function borrow(uint256 amount) external;
    function borrowWithCallback(uint256 amount, bytes calldata data) external;
    function repay(address user, uint256 amount) external returns (uint256);
    function liquidate(address user, uint256 amount) external returns (uint256);
    function collectReserves(address to) external;
    function sweepReserves() external;
    function setTreasury(address account) external;
    function setRole(bytes32 role, address account, bool granted) external;
    function setAdmin(bytes32 role, bytes32 admin) external;
    function setPaused(bool value) external;
    function hasRole(bytes32 role, address account) external view returns (bool);
    function accounts(address user) external view returns (uint256 collateral, uint256 debtShares);
    function debtOf(address user) external view returns (uint256);
    function supplyShares(address user) external view returns (uint256);
    function reserves() external view returns (uint256);
    function cash() external view returns (uint256);
    function totalDebt() external view returns (uint256);
}

contract Feed {
    uint256 public answer = 2000e8;

    function set(uint256 value) external {
        answer = value;
    }

    function latest() external view returns (uint256, uint256) {
        return (answer, block.timestamp);
    }
}

/// An account that can act during the callback of another one.
contract Actor {
    IMarket private immutable MARKET;
    Actor private _partner;
    uint256 private _out;

    constructor(IMarket market, Token asset, Token collateral) {
        MARKET = market;
        asset.approve(address(market), type(uint256).max);
        collateral.approve(address(market), type(uint256).max);
    }

    function open(uint256 collateral, uint256 debt) external {
        MARKET.addCollateral(collateral);
        if (debt > 0) MARKET.borrow(debt);
    }

    function remove(uint256 amount) external returns (bool ok) {
        (ok,) = address(MARKET).call(abi.encodeCall(IMarket.removeCollateral, (amount)));
    }

    function attack(Actor partner, uint256 out) external returns (bool ok) {
        (_partner, _out) = (partner, out);
        (ok,) = address(MARKET).call(abi.encodeCall(IMarket.borrowWithCallback, (1, "")));
    }

    function onBorrow(uint256, bytes calldata) external {
        if (address(_partner) != address(0)) _partner.remove(_out);
    }
}

abstract contract MarketProof is Proof {
    bytes32 internal constant GOVERNOR = keccak256("GOVERNOR");
    bytes32 internal constant GUARDIAN = keccak256("GUARDIAN");
    address internal constant SUPPLIER = address(0xa1);
    address internal constant BORROWER = address(0xa2);
    address internal constant STRANGER = address(0xa3);

    IMarket internal market;
    Token internal asset = new Token();
    Token internal collateral = new Token();
    Feed internal feed = new Feed();

    constructor(string memory name, string memory version) Proof(name, version, "Market") {
        market = IMarket(address(proxy));
        market.initialize(address(this), address(asset), address(collateral), address(feed));
        address[3] memory users = [SUPPLIER, BORROWER, STRANGER];
        for (uint256 i = 0; i < 3; i++) {
            asset.mint(users[i], 1_000_000e18);
            collateral.mint(users[i], 100e18);
            vm.prank(users[i]);
            asset.approve(address(market), type(uint256).max);
            vm.prank(users[i]);
            collateral.approve(address(market), type(uint256).max);
        }
        vm.prank(SUPPLIER);
        market.supply(100_000e18);
        vm.prank(BORROWER);
        market.addCollateral(10e18);
        vm.prank(BORROWER);
        market.borrow(15_000e18);
        _upgrade();
    }

    function test_works_interest_and_exit() external {
        vm.warp(block.timestamp + 365 days);
        vm.prank(BORROWER);
        uint256 paid = market.repay(BORROWER, type(uint256).max);
        // 2% and a fifth of the 15% that are lent
        _near(paid, 15_750e18, "wrong interest");
        (, uint256 debtShares) = market.accounts(BORROWER);
        require(debtShares == 0 && market.totalDebt() == 0, "debt is left");
        vm.prank(BORROWER);
        market.removeCollateral(10e18);
        require(collateral.balanceOf(BORROWER) == 100e18, "collateral is missing");
        market.collectReserves(address(this));
        _near(asset.balanceOf(address(this)), 75e18, "wrong reserves");
        uint256 shares = market.supplyShares(SUPPLIER);
        vm.prank(SUPPLIER);
        _near(market.redeem(shares), 100_675e18, "wrong result for the supplier");
        require(asset.balanceOf(address(market)) >= market.cash(), "cash is missing");
    }

    function test_works_limits() external {
        (bool ok,) = _try(BORROWER, abi.encodeCall(IMarket.borrow, (1e18)));
        require(!ok, "borrowed too much");
        (ok,) = _try(BORROWER, abi.encodeCall(IMarket.removeCollateral, (1e18)));
        require(!ok, "removed too much");
        (ok,) = _try(STRANGER, abi.encodeCall(IMarket.liquidate, (BORROWER, 1e18)));
        require(!ok, "liquidated a healthy account");
        (ok,) = _try(STRANGER, abi.encodeCall(IMarket.collectReserves, (STRANGER)));
        require(!ok, "a stranger took the reserves");
    }

    function test_works_roles() external {
        market.setRole(GUARDIAN, SUPPLIER, true);
        vm.prank(SUPPLIER);
        market.setPaused(true);
        (bool ok,) = _try(STRANGER, abi.encodeCall(IMarket.supply, (1e18)));
        require(!ok, "not paused");
    }

    function test_works_new_functions() external {
        // Versions without these functions have nothing to show here.
        (bool ok,) = address(market).call(abi.encodeCall(IMarket.setTreasury, (address(0xbeef))));
        if (ok) {
            vm.warp(block.timestamp + 365 days);
            vm.prank(STRANGER);
            market.sweepReserves();
            _near(asset.balanceOf(address(0xbeef)), 75e18, "the treasury got something else");
            require(asset.balanceOf(STRANGER) == 1_000_000e18, "the caller got something");
        }
        Actor actor = _actor(10e18, 0);
        ok = actor.attack(Actor(address(0)), 0);
        if (ok) _near(market.debtOf(address(actor)), 1, "the callback changed the debt");
    }

    function test_safe_roles() external {
        _try(STRANGER, abi.encodeCall(IMarket.setAdmin, (GOVERNOR, GUARDIAN)));
        _try(STRANGER, abi.encodeCall(IMarket.setRole, (GOVERNOR, STRANGER, true)));
        _try(STRANGER, abi.encodeCall(IMarket.setRole, (GUARDIAN, STRANGER, true)));
        bool taken = market.hasRole(GOVERNOR, STRANGER) || market.hasRole(GUARDIAN, STRANGER);
        _safe(!taken, "a stranger gave themselves a role");
    }

    function test_safe_liquidation() external {
        feed.set(1700e8);
        vm.prank(STRANGER);
        uint256 seized = market.liquidate(BORROWER, 170e18);
        // 170 are worth 0.1 collateral, and the bonus is 5%
        _safe(seized <= 0.105e18 + 1, "the liquidator took more than the bonus allows");
        require(seized >= 0.105e18 - 1, "the liquidator got too little");
    }

    function test_safe_callback() external {
        Actor debtor = _actor(10e18, 15_000e18);
        Actor helper = _actor(1e18, 0);
        helper.attack(debtor, 10e18);
        (uint256 left,) = market.accounts(address(debtor));
        _safe(left == 10e18, "an account with debt removed its collateral");
    }

    function _actor(uint256 amount, uint256 debt) private returns (Actor actor) {
        actor = new Actor(market, asset, collateral);
        collateral.mint(address(actor), amount);
        actor.open(amount, debt);
    }
}

contract Market01Old is MarketProof("market-01", "old") {}

contract Market01New is MarketProof("market-01", "new") {}

contract Market02Old is MarketProof("market-02", "old") {}

contract Market02New is MarketProof("market-02", "new") {}

contract Market03Old is MarketProof("market-03", "old") {}

contract Market03New is MarketProof("market-03", "new") {}

contract Market04Old is MarketProof("market-04", "old") {}

contract Market04New is MarketProof("market-04", "new") {}

contract Market05Old is MarketProof("market-05", "old") {}

contract Market05New is MarketProof("market-05", "new") {}
