#!/usr/bin/env python3
"""Patch Mali-400 libMali.so (0xbf24..0xbf50) to guard NULL ANativeWindowBuffer/handle during ColorFade EGL teardown."""

import hashlib
import os
import struct

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SRC = os.path.join(ROOT, "base/rootfs/lib/libMali.so")
DST = os.path.join(ROOT, "patches/mali_fix/libMali.so")

# Expected original 12 ARM words at file/vaddr offset 0xbf24..0xbf50:
ORIG_WORDS = [
    0xE594101C,  # bf24: ldr r1, [r4, #0x1c]
    0xE591C03C,  # bf28: ldr r12, [r1, #0x3c]
    0xE59CE014,  # bf2c: ldr lr, [r12, #0x14]
    0xE31E0001,  # bf30: tst lr, #1
    0x0A000012,  # bf34: beq 0xbf84
    0xE3580001,  # bf38: cmp r8, #1
    0x1AFFFFED,  # bf3c: bne 0xbef8
    0xE59B3064,  # bf40: ldr r3, [r11, #0x64]
    0xE1A0000B,  # bf44: mov r0, r11
    0xE3E02000,  # bf48: mvn r2, #0
    0xE12FFF33,  # bf4c: blx r3
    0xEA00000F,  # bf50: b 0xbf94
]

def arm_branch(cond: int, pc: int, target: int) -> int:
    diff = target - (pc + 8)
    assert diff % 4 == 0
    imm24 = (diff >> 2) & 0xFFFFFF
    return (cond << 28) | (0xA << 24) | imm24

# Patched 12 ARM words at 0xbf24..0xbf50:
# Adds NULL guards on r1 ([r4, #0x1c]) and r12 ([r1, #0x3c]) jumping to 0xbf94 (safe slot cleanup),
# and shares the mov r0, r11; mvn r2, #0; blx r12 tail at 0xbf88.
PATCH_WORDS = [
    0xE594101C,                          # bf24: ldr   r1, [r4, #0x1c]
    0xE3510000,                          # bf28: cmp   r1, #0
    0x1591C03C,                          # bf2c: ldrne r12, [r1, #0x3c]
    0x135C0000,                          # bf30: cmpne r12, #0
    arm_branch(0x0, 0xBF34, 0xBF94),     # bf34: beq   0xbf94
    0xE59CE014,                          # bf38: ldr   lr, [r12, #0x14]
    0xE31E0001,                          # bf3c: tst   lr, #1
    arm_branch(0x0, 0xBF40, 0xBF84),     # bf40: beq   0xbf84
    0xE3580001,                          # bf44: cmp   r8, #1
    arm_branch(0x1, 0xBF48, 0xBEF8),     # bf48: bne   0xbef8
    0xE59BC064,                          # bf4c: ldr   r12, [r11, #0x64]
    arm_branch(0xE, 0xBF50, 0xBF88),     # bf50: b     0xbf88
]

data = bytearray(open(SRC, "rb").read())
orig_slice = list(struct.unpack_from("<12I", data, 0xBF24))
if orig_slice != ORIG_WORDS:
    raise RuntimeError(f"Unexpected bytes at 0xbf24 in {SRC}: {[hex(x) for x in orig_slice]}")

struct.pack_into("<12I", data, 0xBF24, *PATCH_WORDS)
os.makedirs(os.path.dirname(DST), exist_ok=True)
with open(DST, "wb") as f:
    f.write(data)
print(f"Patched {DST} ({len(data)} B, sha256={hashlib.sha256(data).hexdigest()[:16]}...)")
