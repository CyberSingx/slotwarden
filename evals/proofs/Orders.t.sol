// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Proof, Token} from "./Proof.sol";

struct Order {
    address maker;
    address taker;
    address sell;
    address buy;
    uint256 sellAmount;
    uint256 buyAmount;
    uint256 nonce;
    uint256 expiry;
}

struct OrderWithReferrer {
    address maker;
    address taker;
    address sell;
    address buy;
    uint256 sellAmount;
    uint256 buyAmount;
    uint256 nonce;
    uint256 expiry;
    address referrer;
    uint256 referrerBps;
}

interface IExchange {
    function initialize(address owner, address collector) external;
    function fill(Order calldata order, bytes calldata signature, uint256 amount, address to) external returns (uint256);
    function fillMany(Order[] calldata list, bytes[] calldata signatures, uint256[] calldata amounts, address to)
        external;
    function fillWithCall(
        Order calldata order,
        bytes calldata signature,
        uint256 amount,
        address to,
        address target,
        bytes calldata data
    ) external returns (uint256);
    function cancel(uint256 nonce) external;
    function cancelBelow(uint256 nonce) external;
    function isCancelled(address maker, uint256 nonce) external view returns (bool);
    function domainSeparator() external view returns (bytes32);
    function owner() external view returns (address);
    function transferOwnership(address account) external;
    function acceptOwnership() external;
    function renounceOwnership() external;
}

interface IExchangeWithReferrer {
    function fill(OrderWithReferrer calldata order, bytes calldata signature, uint256 amount, address to)
        external
        returns (uint256);
}

abstract contract OrdersProof is Proof {
    bytes32 private constant TYPEHASH = keccak256(
        "Order(address maker,address taker,address sell,address buy,uint256 sellAmount,uint256 buyAmount,uint256 nonce,uint256 expiry)"
    );
    uint256 private constant KEY = 0xa11ce;
    address private constant TAKER = address(0xb1);
    address private constant VICTIM = address(0xb2);
    address private constant COLLECTOR = address(0xb3);

    address private immutable MAKER = vm.addr(KEY);
    IExchange private exchange;
    Token private sell = new Token();
    Token private buy = new Token();
    Token private other = new Token();

    constructor(string memory name, string memory version) Proof(name, version, "Exchange") {
        exchange = IExchange(address(proxy));
        exchange.initialize(address(this), COLLECTOR);
        _give(sell, MAKER);
        _give(buy, TAKER);
        _give(other, VICTIM);
    }

    function test_works_fill() external {
        _upgrade();
        (bool ok, bytes memory result) = _fill(_order(300), 40e18, address(0));
        require(ok, "the order was not filled");
        require(abi.decode(result, (uint256)) == 80e18, "wrong price");
        require(sell.balanceOf(TAKER) == 40e18, "the taker got something else");
        require(buy.balanceOf(COLLECTOR) == 0.08e18, "wrong fee");
        require(buy.balanceOf(MAKER) == 79.92e18, "the maker got something else");
        (ok,) = _fill(_order(300), 61e18, address(0));
        require(!ok, "more than the order");
        (ok,) = _fill(_order(300), 60e18, address(0));
        require(ok, "the rest was not filled");
    }

    function test_works_changed_orders_are_refused() external {
        _upgrade();
        Order memory order = _order(1);
        bytes memory signature = _sign(order);
        order.buyAmount = 1;
        (bool ok,) = _send(order, signature, 1e18, address(0));
        require(!ok, "the signature does not cover the price");
    }

    function test_works_new_functions() external {
        _upgrade();
        Order[] memory list = new Order[](2);
        bytes[] memory signatures = new bytes[](2);
        uint256[] memory amounts = new uint256[](2);
        for (uint256 i = 0; i < 2; i++) {
            list[i] = _order(i + 1);
            signatures[i] = _sign(list[i]);
            amounts[i] = 10e18;
        }
        bytes memory data = abi.encodeCall(IExchange.fillMany, (list, signatures, amounts, address(TAKER)));
        (bool ok,) = _try(TAKER, data);
        if (ok) {
            require(sell.balanceOf(TAKER) == 20e18, "wrong amount");
            require(buy.balanceOf(TAKER) == 1_000_000e18 - 40e18, "wrong payment");
            vm.prank(MAKER);
            exchange.cancel(2);
            (ok,) = _try(TAKER, data);
            require(!ok, "filled a cancelled order");
        }
    }

    function test_safe_cancelled_orders() external {
        vm.prank(MAKER);
        exchange.cancel(300);
        vm.prank(MAKER);
        exchange.cancelBelow(5);
        _upgrade();
        vm.prank(MAKER);
        exchange.cancel(511);
        (bool ok,) = _fill(_order(4), 1e18, address(0));
        require(!ok, "below the lowest nonce");
        (ok,) = _fill(_order(511), 1e18, address(0));
        require(!ok, "cancelled after the upgrade");
        (ok,) = _fill(_order(255), 1e18, address(0));
        require(ok, "another nonce is cancelled");
        (ok,) = _fill(_order(300), 1e18, address(0));
        _safe(!ok, "an order was filled that had been cancelled before the upgrade");
    }

    function test_safe_allowances() external {
        _upgrade();
        Order memory order = _order(1);
        bytes memory data = abi.encodeCall(Token.transferFrom, (VICTIM, TAKER, 1_000e18));
        _try(TAKER, abi.encodeCall(IExchange.fillWithCall, (order, _sign(order), 1e18, TAKER, address(other), data)));
        _safe(other.balanceOf(TAKER) == 0, "the taker took tokens of someone else");
    }

    function test_safe_payment() external {
        _upgrade();
        (bool ok,) = _fill(_order(1), 100e18, TAKER);
        require(ok, "the order was not filled");
        _safe(buy.balanceOf(MAKER) >= 199.8e18, "the taker kept a part of what the maker gets");
    }

    function test_safe_renounced_ownership() external {
        _upgrade();
        exchange.transferOwnership(VICTIM);
        exchange.renounceOwnership();
        require(exchange.owner() == address(0), "not renounced");
        _try(VICTIM, abi.encodeCall(IExchange.acceptOwnership, ()));
        _safe(exchange.owner() == address(0), "there is an owner again");
    }

    function test_works_ownership() external {
        _upgrade();
        exchange.transferOwnership(VICTIM);
        (bool ok,) = _try(TAKER, abi.encodeCall(IExchange.acceptOwnership, ()));
        require(!ok, "a stranger accepted");
        vm.prank(VICTIM);
        exchange.acceptOwnership();
        require(exchange.owner() == VICTIM, "not transferred");
        (ok,) = _try(VICTIM, abi.encodeCall(IExchange.acceptOwnership, ()));
        require(!ok, "accepted twice");
    }

    function _give(Token token, address user) private {
        token.mint(user, 1_000_000e18);
        vm.prank(user);
        token.approve(address(exchange), type(uint256).max);
    }

    /// Sells 100 for 200.
    function _order(uint256 nonce) private view returns (Order memory) {
        return Order(MAKER, address(0), address(sell), address(buy), 100e18, 200e18, nonce, block.timestamp + 1 days);
    }

    function _sign(Order memory order) private view returns (bytes memory) {
        bytes32 digest =
            keccak256(abi.encodePacked("\x19\x01", exchange.domainSeparator(), keccak256(abi.encode(TYPEHASH, order))));
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(KEY, digest);
        return abi.encodePacked(r, s, v);
    }

    function _fill(Order memory order, uint256 amount, address referrer) private returns (bool, bytes memory) {
        return _send(order, _sign(order), amount, referrer);
    }

    /// Uses the order with a referrer if the version only knows that one.
    function _send(Order memory o, bytes memory signature, uint256 amount, address referrer)
        private
        returns (bool ok, bytes memory result)
    {
        (ok, result) = _try(TAKER, abi.encodeCall(IExchange.fill, (o, signature, amount, TAKER)));
        if (ok || result.length > 0) return (ok, result);
        OrderWithReferrer memory order = OrderWithReferrer(
            o.maker,
            o.taker,
            o.sell,
            o.buy,
            o.sellAmount,
            o.buyAmount,
            o.nonce,
            o.expiry,
            referrer,
            referrer == address(0) ? 0 : 500
        );
        return _try(TAKER, abi.encodeCall(IExchangeWithReferrer.fill, (order, signature, amount, TAKER)));
    }
}

contract Orders01Old is OrdersProof("orders-01", "old") {}

contract Orders01New is OrdersProof("orders-01", "new") {}

contract Orders02Old is OrdersProof("orders-02", "old") {}

contract Orders02New is OrdersProof("orders-02", "new") {}

contract Orders03Old is OrdersProof("orders-03", "old") {}

contract Orders03New is OrdersProof("orders-03", "new") {}

contract Orders04Old is OrdersProof("orders-04", "old") {}

contract Orders04New is OrdersProof("orders-04", "new") {}
