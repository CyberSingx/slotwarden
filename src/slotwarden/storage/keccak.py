"""Keccak-256 as used by Ethereum. ``hashlib.sha3_256`` pads differently, so it cannot be used."""

from __future__ import annotations

_MASK = (1 << 64) - 1
_RATE = 136


def _constants() -> list[int]:
    constants, state = [], 1
    for _ in range(24):
        value = 0
        for bit in range(7):
            if state & 1:
                value |= 1 << ((1 << bit) - 1)
            state = (state << 1) ^ (0x171 if state & 0x80 else 0)
        constants.append(value)
    return constants


_ROUND_CONSTANTS = _constants()


def _rotate(value: int, count: int) -> int:
    count %= 64
    return ((value << count) | (value >> (64 - count))) & _MASK


def _permute(lanes: list[list[int]]) -> None:
    for constant in _ROUND_CONSTANTS:
        parity = [a ^ b ^ c ^ d ^ e for a, b, c, d, e in lanes]
        for x in range(5):
            mix = parity[x - 1] ^ _rotate(parity[(x + 1) % 5], 1)
            for y in range(5):
                lanes[x][y] ^= mix
        x, y, moving = 1, 0, lanes[1][0]
        for step in range(24):
            x, y = y, (2 * x + 3 * y) % 5
            moving, lanes[x][y] = lanes[x][y], _rotate(moving, (step + 1) * (step + 2) // 2)
        for y in range(5):
            row = [lanes[x][y] for x in range(5)]
            for x in range(5):
                lanes[x][y] = row[x] ^ (~row[(x + 1) % 5] & _MASK & row[(x + 2) % 5])
        lanes[0][0] ^= constant


def keccak256(data: bytes) -> bytes:
    padding = bytearray(_RATE - len(data) % _RATE)
    padding[0] |= 0x01
    padding[-1] |= 0x80
    message = data + bytes(padding)
    lanes = [[0] * 5 for _ in range(5)]
    for block in range(0, len(message), _RATE):
        for index in range(_RATE // 8):
            start = block + index * 8
            word = int.from_bytes(message[start : start + 8], "little")
            lanes[index % 5][index // 5] ^= word
        _permute(lanes)
    return b"".join(lanes[i % 5][i // 5].to_bytes(8, "little") for i in range(4))


def erc7201_slot(namespace: str) -> int:
    """``keccak256(abi.encode(uint256(keccak256(id)) - 1)) & ~bytes32(uint256(0xff))``"""
    inner = (int.from_bytes(keccak256(namespace.encode())) - 1) % 2**256
    return int.from_bytes(keccak256(inner.to_bytes(32))) & ~0xFF
