// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Setup} from "./Setup.sol";

/// Guardians approve every payment and call of the treasury. After a delay anyone can execute it.
contract Treasury is Setup {
    struct Proposal {
        address target;
        uint256 value;
        bytes data;
        uint64 readyAt;
        uint32 approvals;
        bool executed;
        bool cancelled;
    }

    uint256 public constant DELAY = 2 days;
    uint256 public constant MAX_GUARDIANS = 50;
    uint256 public constant GRACE = 14 days;

    address public proposer;
    uint256 public guardianCount;
    mapping(address => bool) public isGuardian;
    uint256 public proposalCount;
    mapping(uint256 => Proposal) public proposals;
    mapping(uint256 => mapping(address => bool)) public hasApproved;

    event Proposed(uint256 indexed id, address indexed target, uint256 value, bytes data);
    event Approved(uint256 indexed id, address indexed guardian);
    event Queued(uint256 indexed id, uint256 readyAt);
    event Executed(uint256 indexed id);
    event Cancelled(uint256 indexed id);

    modifier onlySelf() {
        require(msg.sender == address(this), "only by proposal");
        _;
    }

    modifier onlyGuardian() {
        require(isGuardian[msg.sender], "not a guardian");
        _;
    }

    constructor() {
        _disableInitializers();
    }

    receive() external payable {}

    function initialize(address proposer_, address[] calldata guardians) external initializer {
        require(guardians.length > 0, "no guardians");
        proposer = proposer_;
        for (uint256 i = 0; i < guardians.length; i++) {
            _addGuardian(guardians[i]);
        }
    }

    /// Approvals that a proposal needs.
    function quorum() public view returns (uint256) {
        return guardianCount / 2 + 1;
    }

    function propose(address target, uint256 value, bytes calldata data) external returns (uint256 id) {
        require(msg.sender == proposer, "not the proposer");
        id = ++proposalCount;
        Proposal storage proposal = proposals[id];
        proposal.target = target;
        proposal.value = value;
        proposal.data = data;
        emit Proposed(id, target, value, data);
    }

    function approve(uint256 id) external onlyGuardian {
        Proposal storage proposal = proposals[id];
        require(id != 0 && id <= proposalCount, "unknown proposal");
        require(!proposal.cancelled && proposal.readyAt == 0, "not open");
        require(!hasApproved[id][msg.sender], "already approved");
        hasApproved[id][msg.sender] = true;
        proposal.approvals += 1;
        emit Approved(id, msg.sender);
        if (proposal.approvals >= quorum()) {
            proposal.readyAt = uint64(block.timestamp + DELAY);
            emit Queued(id, proposal.readyAt);
        }
    }

    function cancel(uint256 id) external onlyGuardian {
        require(!proposals[id].executed, "executed");
        proposals[id].cancelled = true;
        emit Cancelled(id);
    }

    function execute(uint256 id) external {
        Proposal storage proposal = proposals[id];
        require(!proposal.executed && !proposal.cancelled, "not open");
        require(proposal.readyAt != 0 && block.timestamp >= proposal.readyAt, "not ready");
        require(block.timestamp <= proposal.readyAt + GRACE, "expired");
        proposal.executed = true;
        (bool ok,) = proposal.target.call{value: proposal.value}(proposal.data);
        require(ok, "the call failed");
        emit Executed(id);
    }

    /// Replaces an approved proposal that expired by a copy, which has to wait for the delay again.
    function requeue(uint256 id) external returns (uint256 copy) {
        Proposal storage expired = proposals[id];
        require(!expired.executed && !expired.cancelled, "not open");
        require(expired.readyAt != 0 && block.timestamp > expired.readyAt + GRACE, "not expired");
        expired.cancelled = true;
        copy = ++proposalCount;
        Proposal storage proposal = proposals[copy];
        proposal.target = expired.target;
        proposal.value = expired.value;
        proposal.data = expired.data;
        proposal.approvals = expired.approvals;
        proposal.readyAt = uint64(block.timestamp + DELAY);
        emit Proposed(copy, proposal.target, proposal.value, proposal.data);
        emit Queued(copy, proposal.readyAt);
    }

    function setProposer(address account) external onlySelf {
        proposer = account;
    }

    function addGuardian(address account) external onlySelf {
        _addGuardian(account);
    }

    function removeGuardian(address account) external onlySelf {
        require(isGuardian[account] && guardianCount > 1, "cannot remove");
        isGuardian[account] = false;
        guardianCount -= 1;
    }

    function _addGuardian(address account) private {
        require(account != address(0) && !isGuardian[account], "cannot add");
        require(guardianCount < MAX_GUARDIANS, "too many guardians");
        isGuardian[account] = true;
        guardianCount += 1;
    }
}
