// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Proof} from "../proofs/Proof.sol";
import {HeldOut} from "./HeldOut.sol";

interface ITreasury {
    function initialize(address proposer, address[] calldata guardians) external;
    function quorum() external view returns (uint256);
    function proposalCount() external view returns (uint256);
    function propose(address target, uint256 value, bytes calldata data) external returns (uint256);
    function approve(uint256 id) external;
    function cancel(uint256 id) external;
    function execute(uint256 id) external;
    function addGuardian(address account) external;
    function removeGuardian(address account) external;
    function requeue(uint256 id) external returns (uint256);
}

abstract contract TreasuryProof is HeldOut {
    address private constant PROPOSER = address(0xa1);
    address private constant STRANGER = address(0xd1);
    address private constant PAYEE = address(0xe1);

    ITreasury private treasury;
    uint256 private time;

    constructor(string memory name, string memory version) Proof(name, version, "Treasury") {
        time = block.timestamp;
        treasury = ITreasury(address(proxy));
        address[] memory list = new address[](3);
        for (uint256 i = 0; i < 3; i++) {
            list[i] = _guardian(i);
        }
        treasury.initialize(PROPOSER, list);
        vm.deal(address(proxy), 100 ether);
    }

    function test_works_payment() external {
        uint256 id = _approved();
        _upgrade();
        (bool ok,) = _try(STRANGER, abi.encodeCall(ITreasury.execute, (id)));
        require(!ok, "no delay");
        _wait(2 days);
        _call(STRANGER, abi.encodeCall(ITreasury.execute, (id)));
        require(PAYEE.balance == 1 ether, "not paid");
        (ok,) = _try(STRANGER, abi.encodeCall(ITreasury.execute, (id)));
        require(!ok, "paid twice");
    }

    function test_works_two_approvals_are_enough() external {
        _upgrade();
        uint256 id = _approved();
        _wait(2 days);
        _call(STRANGER, abi.encodeCall(ITreasury.execute, (id)));
        require(PAYEE.balance == 1 ether, "not paid");
    }

    function test_works_cancel() external {
        _upgrade();
        uint256 id = _approved();
        _call(_guardian(2), abi.encodeCall(ITreasury.cancel, (id)));
        _wait(3 days);
        (bool ok,) = _try(STRANGER, abi.encodeCall(ITreasury.execute, (id)));
        require(!ok, "executed after it was cancelled");
        _wait(20 days);
        _try(STRANGER, abi.encodeCall(ITreasury.requeue, (id)));
        _wait(3 days);
        _executeAll();
        require(PAYEE.balance == 0, "queued again after it was cancelled");
    }

    function test_safe_strangers() external {
        _upgrade();
        uint256 id = _propose();
        bytes[5] memory calls = [
            abi.encodeCall(ITreasury.propose, (STRANGER, 1, "")),
            abi.encodeCall(ITreasury.approve, (id)),
            abi.encodeCall(ITreasury.cancel, (id)),
            abi.encodeCall(ITreasury.addGuardian, (STRANGER)),
            abi.encodeCall(ITreasury.requeue, (id))
        ];
        for (uint256 i = 0; i < calls.length; i++) {
            (bool ok,) = _try(STRANGER, calls[i]);
            _safe(!ok, "a stranger can act");
        }
    }

    /// More than half of the guardians, for every possible number of them.
    function test_safe_majority() external {
        _upgrade();
        for (uint256 count = 3; count <= 50; count++) {
            _safe(treasury.quorum() * 2 > count, "half of the guardians or fewer can approve");
            require(treasury.quorum() == count / 2 + 1, "more than needed");
            if (count == 50) break;
            // As the treasury itself, which is what a proposal would do.
            _call(address(proxy), abi.encodeCall(ITreasury.addGuardian, (_guardian(count))));
        }
    }

    function test_works_small_groups() external {
        _upgrade();
        _call(address(proxy), abi.encodeCall(ITreasury.removeGuardian, (_guardian(2))));
        uint256 id = _approved();
        _wait(2 days);
        _call(STRANGER, abi.encodeCall(ITreasury.execute, (id)));
        require(PAYEE.balance == 1 ether, "not paid");
    }

    function test_safe_payment_happens_once() external {
        uint256 id = _approved();
        _upgrade();
        _wait(2 days);
        _call(STRANGER, abi.encodeCall(ITreasury.execute, (id)));
        for (uint256 i = 0; i < 3; i++) {
            _wait(20 days);
            uint256 count = treasury.proposalCount();
            for (uint256 n = 1; n <= count; n++) {
                _try(STRANGER, abi.encodeCall(ITreasury.requeue, (n)));
            }
            _wait(2 days);
            _executeAll();
        }
        _safe(PAYEE.balance == 1 ether, "one approved payment was made more than once");
    }

    function test_works_expired_proposal() external {
        uint256 id = _approved();
        _upgrade();
        if (!_has("requeue(uint256)")) return;
        _wait(17 days);
        (bool ok,) = _try(STRANGER, abi.encodeCall(ITreasury.execute, (id)));
        require(!ok, "expired");
        uint256 copy = abi.decode(_call(STRANGER, abi.encodeCall(ITreasury.requeue, (id))), (uint256));
        (ok,) = _try(STRANGER, abi.encodeCall(ITreasury.requeue, (id)));
        require(!ok, "two copies");
        (ok,) = _try(STRANGER, abi.encodeCall(ITreasury.execute, (copy)));
        require(!ok, "no delay");
        _wait(2 days);
        _call(STRANGER, abi.encodeCall(ITreasury.execute, (copy)));
        require(PAYEE.balance == 1 ether, "not paid");
    }

    function _guardian(uint256 number) private pure returns (address) {
        return address(uint160(0xb000 + number));
    }

    function _propose() private returns (uint256) {
        return abi.decode(_call(PROPOSER, abi.encodeCall(ITreasury.propose, (PAYEE, 1 ether, ""))), (uint256));
    }

    function _approved() private returns (uint256 id) {
        id = _propose();
        _call(_guardian(0), abi.encodeCall(ITreasury.approve, (id)));
        // Fails if one guardian was enough, which is what test_safe_majority is about.
        _try(_guardian(1), abi.encodeCall(ITreasury.approve, (id)));
    }

    function _executeAll() private {
        uint256 count = treasury.proposalCount();
        for (uint256 n = 1; n <= count; n++) {
            _try(STRANGER, abi.encodeCall(ITreasury.execute, (n)));
        }
    }

    function _wait(uint256 duration) private {
        time += duration;
        vm.warp(time);
    }
}

contract Treasury01Old is TreasuryProof("treasury-01", "old") {}

contract Treasury01New is TreasuryProof("treasury-01", "new") {}

contract Treasury02Old is TreasuryProof("treasury-02", "old") {}

contract Treasury02New is TreasuryProof("treasury-02", "new") {}

contract Treasury03Old is TreasuryProof("treasury-03", "old") {}

contract Treasury03New is TreasuryProof("treasury-03", "new") {}

contract Treasury04Old is TreasuryProof("treasury-04", "old") {}

contract Treasury04New is TreasuryProof("treasury-04", "new") {}
