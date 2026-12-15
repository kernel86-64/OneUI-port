#!/usr/bin/env python3
"""Convert Android block-based OTA transfer.list + .new.dat into a raw ext4 image."""

from __future__ import annotations

import argparse
import os
import sys

BLOCK_SIZE = 4096


def rangeset(src: str) -> list[tuple[int, int]]:
    """Parse an Android OTA RangeSet string ('count,b1,e1,...') into (begin, end) pairs."""
    parts = [int(x) for x in src.split(",")]
    count = parts[0]
    if count == 0:
        return []
    if len(parts) != count + 1 or count % 2 != 0:
        raise ValueError(f"Invalid RangeSet: {src!r}")
    return [(parts[i], parts[i + 1]) for i in range(1, len(parts), 2)]


def parse_transfer_list(path: str) -> tuple[int, int, list[tuple[str, list[str]]]]:
    """Parse transfer.list header and command list for versions 1 through 4."""
    with open(path, "r", encoding="utf-8") as f:
        lines = [line.strip() for line in f if line.strip()]

    if len(lines) < 2:
        raise ValueError(f"Truncated transfer.list: {path}")

    version = int(lines[0])
    new_blocks = int(lines[1])

    if version == 1:
        cmd_lines = lines[2:]
    elif version in (2, 3, 4):
        if len(lines) < 4:
            raise ValueError(f"Truncated v{version} transfer.list: {path}")
        # lines[2] = simultaneous stash entries, lines[3] = max stash blocks
        cmd_lines = lines[4:]
    else:
        raise ValueError(f"Unsupported transfer.list version: {version}")

    commands: list[tuple[str, list[str]]] = []
    for line in cmd_lines:
        parts = line.split()
        commands.append((parts[0], parts[1:]))
    return version, new_blocks, commands


def convert_sdat_to_img(transfer_list_path: str, new_dat_path: str, output_img_path: str) -> int:
    """Apply transfer.list commands and write raw filesystem image to output_img_path."""
    version, _new_blocks, commands = parse_transfer_list(transfer_list_path)
    max_block = 0
    stashes: dict[str, bytes] = {}

    # Compute total image size from all referenced block ranges first.
    for cmd, args in commands:
        if cmd in ("new", "zero", "erase"):
            for _b, e in rangeset(args[0]):
                if e > max_block:
                    max_block = e
        elif cmd == "stash":
            for _b, e in rangeset(args[1]):
                if e > max_block:
                    max_block = e
        elif cmd == "move":
            # Version 1: move <src> <dst>; v2+: move <hash> <dst> <src> (or hash lookup)
            for arg in args[1:]:
                if "," in arg:
                    for _b, e in rangeset(arg):
                        if e > max_block:
                            max_block = e

    out_dir = os.path.dirname(os.path.abspath(output_img_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    with open(new_dat_path, "rb") as new_dat, open(output_img_path, "wb+") as out:
        if max_block > 0:
            out.truncate(max_block * BLOCK_SIZE)

        for cmd, args in commands:
            if cmd == "new":
                for begin, end in rangeset(args[0]):
                    blocks = end - begin
                    size = blocks * BLOCK_SIZE
                    data = new_dat.read(size)
                    if len(data) != size:
                        raise EOFError(
                            f"Unexpected EOF in {new_dat_path}: expected {size} bytes, got {len(data)}"
                        )
                    out.seek(begin * BLOCK_SIZE)
                    out.write(data)
            elif cmd in ("zero", "erase"):
                # Freshly truncated file is already zero-filled; explicitly zero ranges
                # in case an earlier command wrote to any overlapping blocks.
                zero_block = b"\x00" * BLOCK_SIZE
                for begin, end in rangeset(args[0]):
                    out.seek(begin * BLOCK_SIZE)
                    for _ in range(end - begin):
                        out.write(zero_block)
            elif cmd == "stash":
                stash_id, src_spec = args[0], args[1]
                buf = bytearray()
                for begin, end in rangeset(src_spec):
                    out.seek(begin * BLOCK_SIZE)
                    buf.extend(out.read((end - begin) * BLOCK_SIZE))
                stashes[stash_id] = bytes(buf)
            elif cmd == "free":
                stashes.pop(args[0], None)
            elif cmd == "move":
                if version == 1:
                    src_data = bytearray()
                    for begin, end in rangeset(args[0]):
                        out.seek(begin * BLOCK_SIZE)
                        src_data.extend(out.read((end - begin) * BLOCK_SIZE))
                    dst_ranges = rangeset(args[1])
                else:
                    stash_id = args[0]
                    if stash_id in stashes:
                        src_data = bytearray(stashes[stash_id])
                    elif len(args) >= 3:
                        src_data = bytearray()
                        for begin, end in rangeset(args[2]):
                            out.seek(begin * BLOCK_SIZE)
                            src_data.extend(out.read((end - begin) * BLOCK_SIZE))
                    else:
                        raise KeyError(f"Missing stash {stash_id} for move command")
                    dst_ranges = rangeset(args[1])
                pos = 0
                for begin, end in dst_ranges:
                    size = (end - begin) * BLOCK_SIZE
                    out.seek(begin * BLOCK_SIZE)
                    out.write(src_data[pos : pos + size])
                    pos += size
            else:
                raise ValueError(f"Unsupported transfer.list command: {cmd}")

    print(
        f"Converted {new_dat_path} (transfer.list v{version}, {max_block} blocks = "
        f"{max_block * BLOCK_SIZE / (1024 * 1024):.2f} MiB) -> {output_img_path}"
    )
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Convert Android transfer.list + .new.dat into a raw ext4 image."
    )
    parser.add_argument("transfer_list", help="Path to system.transfer.list")
    parser.add_argument("new_dat", help="Path to system.new.dat")
    parser.add_argument("output_img", help="Path to output raw system.img")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    return convert_sdat_to_img(args.transfer_list, args.new_dat, args.output_img)


if __name__ == "__main__":
    raise SystemExit(main())
