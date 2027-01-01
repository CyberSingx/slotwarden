// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

abstract contract Queue {
    struct Ticket {
        address user;
        uint256 assets;
        uint256 readyAt;
        uint256 round;
    }

    uint256 public constant WAIT = 2 days;

    mapping(uint256 => Ticket) public tickets;
    uint256 public nextTicket;
    uint256 public queuedAssets;
    /// Tickets are paid in rounds. This many rounds are closed.
    uint256 public closedRounds;
    uint256 public lastClosed;
    mapping(uint256 => bool) public isClosed;
    uint256[44] private __gap;

    event Queued(uint256 indexed id, address indexed user, uint256 assets);
    event Claimed(uint256 indexed id, address indexed user, uint256 assets);
    event RoundClosed(uint256 indexed round);

    /// Anyone can close the current round, but not more often than every two days.
    function closeRound() external {
        require(block.timestamp >= lastClosed + WAIT, "too early");
        lastClosed = block.timestamp;
        closedRounds++;
        isClosed[closedRounds] = true;
        emit RoundClosed(closedRounds);
    }

    function _enqueue(address user, uint256 assets) internal returns (uint256 id) {
        id = nextTicket++;
        tickets[id] = Ticket(user, assets, block.timestamp + WAIT, closedRounds + 1);
        queuedAssets += assets;
        emit Queued(id, user, assets);
    }

    function _dequeue(uint256 id, address user) internal returns (uint256 assets) {
        Ticket memory ticket = tickets[id];
        require(ticket.user == user, "not your ticket");
        require(block.timestamp >= ticket.readyAt, "too early");
        require(isClosed[ticket.round], "round is open");
        delete tickets[id];
        assets = ticket.assets;
        queuedAssets -= assets;
        emit Claimed(id, user, assets);
    }
}
