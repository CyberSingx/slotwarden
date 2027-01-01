// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

abstract contract Queue {
    struct Ticket {
        address user;
        uint256 assets;
        uint256 readyAt;
    }

    uint256 public constant WAIT = 2 days;

    mapping(uint256 => Ticket) public tickets;
    uint256 public nextTicket;
    uint256 public queuedAssets;
    uint256[47] private __gap;

    event Queued(uint256 indexed id, address indexed user, uint256 assets);
    event Claimed(uint256 indexed id, address indexed user, uint256 assets);

    function _enqueue(address user, uint256 assets) internal returns (uint256 id) {
        id = nextTicket++;
        tickets[id] = Ticket(user, assets, block.timestamp + WAIT);
        queuedAssets += assets;
        emit Queued(id, user, assets);
    }

    function _dequeue(uint256 id) internal returns (address user, uint256 assets) {
        Ticket memory ticket = tickets[id];
        user = ticket.user;
        require(user != address(0), "no ticket");
        require(block.timestamp >= ticket.readyAt, "too early");
        delete tickets[id];
        assets = ticket.assets;
        queuedAssets -= assets;
        emit Claimed(id, user, assets);
    }
}
