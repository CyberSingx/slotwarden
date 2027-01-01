// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

abstract contract Setup {
    uint8 private _version;

    event Initialized(uint8 version);

    modifier initializer() {
        require(_version == 0, "already initialized");
        _version = 1;
        _;
        emit Initialized(1);
    }

    modifier reinitializer(uint8 version) {
        require(_version < version, "already initialized");
        _version = version;
        _;
        emit Initialized(version);
    }

    function _disableInitializers() internal {
        _version = type(uint8).max;
    }
}
