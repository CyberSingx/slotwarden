// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

abstract contract Signatures {
    bytes32 private constant DOMAIN_TYPEHASH =
        keccak256("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)");
    uint256 private constant HALF_ORDER = 0x7fffffffffffffffffffffffffffffff5d576e7357a4501ddfe92f46681b20a0;

    function domainSeparator() public view returns (bytes32) {
        return
            keccak256(abi.encode(DOMAIN_TYPEHASH, keccak256("Exchange"), keccak256("1"), block.chainid, address(this)));
    }

    function _checkSignature(address signer, bytes32 content, bytes calldata signature) internal view {
        require(signature.length == 65, "bad signature");
        bytes32 r = bytes32(signature[:32]);
        bytes32 s = bytes32(signature[32:64]);
        require(uint256(s) <= HALF_ORDER, "bad signature");
        bytes32 digest = keccak256(abi.encodePacked("\x19\x01", domainSeparator(), content));
        address found = ecrecover(digest, uint8(signature[64]), r, s);
        require(found != address(0) && found == signer, "bad signature");
    }
}
