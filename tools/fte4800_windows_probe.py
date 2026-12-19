#!/usr/bin/env python3
"""Compare FT9368 application-mode wake and SPI framing on real hardware.

Uses the existing raw-transfer ioctl, so the first experiment needs no
new kernel module. Stop fprintd before running. No firmware writes,
biometric capture, or changes to authentication are performed.
"""
from __future__ import annotations

import argparse
import fcntl
import os
import struct
import sys
import time
from pathlib import Path

if __package__:
    from .fte4800_selftest import (
        CHIP_ID, DEV, INFO_BYTES, READ_INFO_REQUEST, parse_info, reset_sensor,
    )
else:
    from fte4800_selftest import (
        CHIP_ID, DEV, INFO_BYTES, READ_INFO_REQUEST, parse_info, reset_sensor,
    )

IOCTL_RAW_XFER = 0x80A0
RAW_MAX_STEPS = 16
RAW_BUF = 16384
RAW_TX_OFFSET = 16 + RAW_MAX_STEPS * 8
RAW_RX_OFFSET = RAW_TX_OFFSET + RAW_BUF
RAW_SIZE = RAW_RX_OFFSET + RAW_BUF
KEEP_MODE = 0xFFFFFFFF
NOTX = 0x01
NORX = 0x02
WAKE_FRAME = bytes.fromhex("ff 00 00 00")
WAKE_DELAY = 0.005


def raw_transfer(fd: int, steps: list[tuple[bytes, int]], speed: int = 0) -> bytes:
    """Run a single SPI message; return the RX region at the wire offsets."""
    total = sum(len(tx) for tx, _ in steps)
    if not 1 <= len(steps) <= RAW_MAX_STEPS or not 1 <= total <= RAW_BUF:
        raise ValueError("invalid raw SPI message size")
    if not 0 <= speed <= 1_000_000:
        raise ValueError("speed must be 0 (unchanged) or at most 1 MHz")
    request = bytearray(RAW_SIZE)
    struct.pack_into("=IIII", request, 0, len(steps), KEEP_MODE, speed, 0)
    offset = 0
    for i, (tx, flags) in enumerate(steps):
        if not tx or flags not in (0, NOTX, NORX):
            raise ValueError("invalid raw SPI step")
        # No cs_change: both phases of the split read are in one message.
        struct.pack_into("=IHBB", request, 16 + i * 8, len(tx), 0, 0, flags)
        request[RAW_TX_OFFSET + offset:RAW_TX_OFFSET + offset + len(tx)] = tx
        offset += len(tx)
    fcntl.ioctl(fd, IOCTL_RAW_XFER, request, True)
    return bytes(request[RAW_RX_OFFSET:RAW_RX_OFFSET + total])


def read_info(fd: int, duplex: bool, speed: int) -> bytes:
    padding = bytes(INFO_BYTES)
    if duplex:
        steps = [(READ_INFO_REQUEST + padding, 0)]
    else:
        steps = [(READ_INFO_REQUEST, NORX), (padding, NOTX)]
    rx = raw_transfer(fd, steps, speed)
    return rx[len(READ_INFO_REQUEST):]


def probe_profile(fd: int, wake: bool, duplex: bool, speed: int) -> bool:
    reset_sensor(fd)
    if wake:
        wake_rx = raw_transfer(fd, [(WAKE_FRAME, 0)], speed)
        print(f"  wake RX: {wake_rx.hex(' ')}", flush=True)
        time.sleep(WAKE_DELAY)

    # First response after reset may contain residue; log all attempts.
    for attempt in range(1, 7):
        info = read_info(fd, duplex, speed)
        chip_id = parse_info(info)["chip_id"]
        print(f"  read {attempt}: chip_id=0x{chip_id:04x} RX={info.hex(' ')}",
              flush=True)
        if chip_id == CHIP_ID:
            return True
        if attempt != 6:
            time.sleep(0.05)
    return False


PROFILES = (
    ("baseline", False, False),
    ("full-duplex-only", False, True),
    ("wake-only", True, False),
    ("windows-wake+full-duplex", True, True),
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default=DEV)
    parser.add_argument("--speed", type=int, default=0,
                        help="SPI Hz (0 = current speed; max 1000000)")
    args = parser.parse_args()
    if not 0 <= args.speed <= 1_000_000:
        parser.error("--speed must be in 0..1000000")
    # A module with automatic wake enabled would invalidate the no-wake
    # control cases. Old modules do not have this parameter.
    param = Path("/sys/module/focal_spi/parameters/windows_wake")
    if param.exists() and param.read_text().strip().lower() in ("y", "1"):
        print("Disable windows_wake before comparing profiles.", file=sys.stderr)
        return 2
    print("FT9368 identity probe (stop fprintd before running).", flush=True)
    results = []
    try:
        fd = os.open(args.device, os.O_RDWR | os.O_CLOEXEC)
        try:
            for name, wake, duplex in PROFILES:
                print(f"{name}:", flush=True)
                ok = probe_profile(fd, wake, duplex, args.speed)
                results.append((name, ok))
                print(f"  {'PASS' if ok else 'FAIL'}", flush=True)
        finally:
            os.close(fd)
    except OSError as exc:
        print(f"SPI I/O failed: {exc} (raw ioctl requires focal_spi)",
              file=sys.stderr)
        return 2
    passed = [name for name, ok in results if ok]
    print("RESULT: " + (", ".join(passed) if passed else "no physical FT9368 ID"),
          flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
