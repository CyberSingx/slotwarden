// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Proof} from "../proofs/Proof.sol";

abstract contract HeldOut is Proof {
    // keccak256("eip1967.proxy.implementation") - 1
    bytes32 private constant SLOT = 0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc;

    function _set() internal pure override returns (string memory) {
        return "heldout";
    }

    /// Whether the version that is installed now has a function. Not every case has every function.
    function _has(string memory signature) internal view returns (bool) {
        bytes4 selector = bytes4(keccak256(bytes(signature)));
        address code = address(uint160(uint256(vm.load(address(proxy), SLOT))));
        bytes memory text = code.code;
        for (uint256 i = 0; i + 5 <= text.length; i++) {
            // PUSH4 with the selector, as in the dispatcher of the contract.
            if (text[i] != 0x63) continue;
            if (
                text[i + 1] == selector[0] && text[i + 2] == selector[1] && text[i + 3] == selector[2]
                    && text[i + 4] == selector[3]
            ) return true;
        }
        return false;
    }

    function _call(address from, bytes memory data) internal returns (bytes memory) {
        (bool ok, bytes memory result) = _try(from, data);
        require(ok, "the call failed");
        return result;
    }
}
