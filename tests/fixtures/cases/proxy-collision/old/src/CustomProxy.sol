// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// Keeps its admin in ordinary storage, like the proxy in the 2022 Audius incident.
contract CustomProxy {
    address private proxyAdmin;
    bytes32 private constant IMPLEMENTATION =
        0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc;

    constructor(address implementation, address admin) {
        proxyAdmin = admin;
        assembly {
            sstore(IMPLEMENTATION, implementation)
        }
    }

    function upgradeTo(address implementation) external {
        require(msg.sender == proxyAdmin, "not admin");
        assembly {
            sstore(IMPLEMENTATION, implementation)
        }
    }

    fallback() external payable {
        assembly {
            calldatacopy(0, 0, calldatasize())
            let ok := delegatecall(gas(), sload(IMPLEMENTATION), 0, calldatasize(), 0, 0)
            returndatacopy(0, 0, returndatasize())
            switch ok
            case 0 { revert(0, returndatasize()) }
            default { return(0, returndatasize()) }
        }
    }
}
