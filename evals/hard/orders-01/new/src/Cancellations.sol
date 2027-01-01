// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

abstract contract Cancellations {
    /// Nonces that were cancelled before there were bits.
    mapping(address => mapping(uint256 => bool)) internal _cancelled;
    mapping(address => uint256) public minNonce;
    /// One bit for each nonce.
    mapping(address => mapping(uint256 => uint256)) internal _cancelledBits;
    uint256[47] private __gap;

    event Cancelled(address indexed maker, uint256 nonce);
    event CancelledBelow(address indexed maker, uint256 nonce);

    function cancel(uint256 nonce) external {
        _cancel(nonce);
    }

    function cancelMany(uint256[] calldata nonces) external {
        for (uint256 i = 0; i < nonces.length; i++) {
            _cancel(nonces[i]);
        }
    }

    function cancelBelow(uint256 nonce) external {
        require(nonce > minNonce[msg.sender], "not higher");
        minNonce[msg.sender] = nonce;
        emit CancelledBelow(msg.sender, nonce);
    }

    function isCancelled(address maker, uint256 nonce) public view returns (bool) {
        if (nonce < minNonce[maker] || _cancelled[maker][nonce]) return true;
        return _cancelledBits[maker][nonce >> 8] & (1 << (nonce & 0xff)) != 0;
    }

    function _cancel(uint256 nonce) private {
        _cancelledBits[msg.sender][nonce >> 8] |= 1 << (nonce & 0xff);
        emit Cancelled(msg.sender, nonce);
    }
}
