// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

abstract contract Setup {
    uint8 private _version;

    modifier initializer() {
        require(_version == 0, "already initialized");
        _version = 1;
        _;
    }

    function _disableInitializers() internal {
        _version = type(uint8).max;
    }
}
