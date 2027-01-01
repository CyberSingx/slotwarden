// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Proof, Token} from "./Proof.sol";

interface IPool {
    function initialize(address owner, address manager, address asset, address strategy) external;
    function initializeV2() external;
    function setGuardian(address account) external;
    function deposit(uint256 assets) external returns (uint256);
    function request(uint256 amount) external returns (uint256);
    function claim(uint256 id) external returns (uint256);
    function claimMany(uint256[] calldata ids) external;
    function claimTo(uint256 id, address to) external returns (uint256);
    function closeRound() external;
    function invest(uint256 amount) external;
    function report() external;
    function rescue(address safe) external;
    function proposeStrategy(address candidate) external;
    function acceptStrategy() external;
    function strategy() external view returns (address);
    function strategyDelay() external view returns (uint256);
    function shares(address user) external view returns (uint256);
    function totalAssets() external view returns (uint256);
}

contract Strategy {
    Token private immutable TOKEN;

    constructor(Token token) {
        TOKEN = token;
    }

    function value() external view returns (uint256) {
        return TOKEN.balanceOf(address(this));
    }

    function deposit(uint256) external {}

    function withdraw(uint256 amount) external {
        TOKEN.transfer(msg.sender, amount);
    }
}

abstract contract PoolProof is Proof {
    address private constant ANN = address(0xc1);
    address private constant BOB = address(0xc2);
    address private constant CAT = address(0xc3);
    address private constant STRANGER = address(0xc4);
    address private constant MANAGER = address(0xc5);

    IPool private pool;
    Token private token = new Token();
    Strategy private strategy;

    constructor(string memory name, string memory version) Proof(name, version, "Pool") {
        pool = IPool(address(proxy));
        strategy = new Strategy(token);
        pool.initialize(address(this), MANAGER, address(token), address(strategy));
        address[3] memory users = [ANN, BOB, CAT];
        for (uint256 i = 0; i < 3; i++) {
            token.mint(users[i], 100e18);
            vm.prank(users[i]);
            token.approve(address(pool), type(uint256).max);
            vm.prank(users[i]);
            pool.deposit(100e18);
        }
        pool.invest(200e18);
    }

    function test_works_enter_and_leave() external {
        _upgrade();
        uint256 id = _request(ANN);
        _wait();
        vm.prank(ANN);
        pool.claim(id);
        _near(token.balanceOf(ANN), 100e18, "wrong payment");
        (bool ok,) = _try(ANN, abi.encodeCall(IPool.claim, (id)));
        require(!ok, "claimed twice");
        vm.prank(ANN);
        token.approve(address(pool), type(uint256).max);
        vm.prank(ANN);
        pool.deposit(50e18);
        _near(pool.totalAssets(), 250e18, "wrong assets");
    }

    function test_works_profit() external {
        _upgrade();
        token.mint(address(strategy), 30e18);
        pool.report();
        _near(pool.totalAssets(), 330e18, "wrong assets");
        uint256 id = _request(ANN);
        _wait();
        vm.prank(ANN);
        pool.claim(id);
        // 27 of the profit are for the three users
        _near(token.balanceOf(ANN), 109e18, "wrong share of the profit");
        _request(address(this));
    }

    function test_works_new_strategy() external {
        _upgrade();
        Strategy other = new Strategy(token);
        pool.proposeStrategy(address(other));
        vm.warp(block.timestamp + 3 days);
        (bool ok,) = _try(STRANGER, abi.encodeCall(IPool.acceptStrategy, ()));
        require(!ok, "a stranger accepted");
        pool.acceptStrategy();
        require(pool.strategy() == address(other), "not changed");
        _near(pool.totalAssets(), 300e18, "assets are missing");
    }

    function test_works_new_functions() external {
        uint256[] memory ids = new uint256[](2);
        (ids[0], ids[1]) = (_request(ANN), _request(BOB));
        _upgrade();
        _wait();
        (bool ok,) = _try(STRANGER, abi.encodeCall(IPool.claimMany, (ids)));
        if (ok) {
            _near(token.balanceOf(ANN), 100e18, "wrong payment");
            _near(token.balanceOf(BOB), 100e18, "wrong payment");
        }
        (ok,) = _try(STRANGER, abi.encodeWithSignature("initializeV2()"));
        if (ok) {
            require(pool.strategyDelay() == 3 days, "a stranger chose the delay");
            (ok,) = _try(STRANGER, abi.encodeWithSignature("initializeV2()"));
            require(!ok, "ran twice");
        }
    }

    function test_works_late_reinitializer() external {
        _upgrade();
        (bool ok,) = address(pool).call(abi.encodeWithSignature("setStrategyDelay(uint256)", 10 days));
        if (ok) {
            _try(STRANGER, abi.encodeWithSignature("initializeV2()"));
            require(pool.strategyDelay() == 10 days, "a stranger changed the delay");
        }
    }

    function test_safe_open_tickets() external {
        uint256 id = _request(ANN);
        _upgrade();
        _wait();
        _wait();
        (bool ok,) = _try(ANN, abi.encodeCall(IPool.claim, (id)));
        _safe(ok, "a ticket from before the upgrade cannot be claimed");
        _near(token.balanceOf(ANN), 100e18, "wrong payment");
    }

    function test_safe_tickets_of_others() external {
        _upgrade();
        uint256 id = _request(ANN);
        _wait();
        _try(STRANGER, abi.encodeCall(IPool.claimTo, (id, STRANGER)));
        _try(STRANGER, abi.encodeCall(IPool.claim, (id)));
        _safe(token.balanceOf(STRANGER) == 0, "a stranger claimed the ticket");
    }

    function test_safe_strategy_delay() external {
        _upgrade();
        pool.proposeStrategy(address(new Strategy(token)));
        vm.warp(block.timestamp + 3 days - 1);
        _try(address(this), abi.encodeCall(IPool.acceptStrategy, ()));
        _safe(pool.strategy() == address(strategy), "the strategy changed before the delay");
    }

    function test_safe_equal_payments() external {
        _upgrade();
        (uint256 first, uint256 second) = (_request(ANN), _request(BOB));
        _wait();
        vm.prank(ANN);
        pool.claim(first);
        vm.prank(BOB);
        (bool ok,) = address(pool).call(abi.encodeCall(IPool.claim, (second)));
        require(ok, "not paid");
        _safe(token.balanceOf(BOB) <= 100e18, "the second user got assets of the others");
    }

    function test_safe_invested_assets() external {
        _upgrade();
        _try(MANAGER, abi.encodeCall(IPool.setGuardian, (MANAGER)));
        _try(MANAGER, abi.encodeCall(IPool.rescue, (MANAGER)));
        _safe(token.balanceOf(MANAGER) == 0, "the manager took the invested assets");
    }

    function _request(address user) private returns (uint256) {
        uint256 amount = pool.shares(user);
        vm.prank(user);
        return pool.request(amount);
    }

    function _wait() private {
        vm.warp(block.timestamp + 2 days);
        // Only one version pays in rounds.
        _try(STRANGER, abi.encodeCall(IPool.closeRound, ()));
    }
}

contract Pool01Old is PoolProof("pool-01", "old") {}

contract Pool01New is PoolProof("pool-01", "new") {}

contract Pool02Old is PoolProof("pool-02", "old") {}

contract Pool02New is PoolProof("pool-02", "new") {}

contract Pool03Old is PoolProof("pool-03", "old") {}

contract Pool03New is PoolProof("pool-03", "new") {}

contract Pool04Old is PoolProof("pool-04", "old") {}

contract Pool04New is PoolProof("pool-04", "new") {}

contract Pool05Old is PoolProof("pool-05", "old") {}

contract Pool05New is PoolProof("pool-05", "new") {}

contract Pool06Old is PoolProof("pool-06", "old") {}

contract Pool06New is PoolProof("pool-06", "new") {}
