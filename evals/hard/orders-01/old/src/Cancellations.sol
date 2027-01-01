// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

abstract contract Cancellations {
    mapping(address => mapping(uint256 => bool)) internal _cancelled;
    mapping(address => uint256) public minNonce;
    uint256[48] private __gap;

    event Cancelled(address indexed maker, uint256 nonce);
    event CancelledBelow(address indexed maker, uint256 nonce);

    function cancel(uint256 nonce) external {
        _cancelled[msg.sender][nonce] = true;
        emit Cancelled(msg.sender, nonce);
    }

    function cancelBelow(uint256 nonce) external {
        require(nonce > minNonce[msg.sender], "not higher");
        minNonce[msg.sender] = nonce;
        emit CancelledBelow(msg.sender, nonce);
    }

    function isCancelled(address maker, uint256 nonce) public view returns (bool) {
        return nonce < minNonce[maker] || _cancelled[maker][nonce];
    }
}
