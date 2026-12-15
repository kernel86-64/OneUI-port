#!/usr/bin/env python3
"""Audit ELF architecture, DT_NEEDED dependencies, TEXTREL, and dynamic symbols in an Android sysroot."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections import deque
from dataclasses import dataclass, field

ELF_MAGIC = b"\x7fELF"
ENV_C = {**os.environ, "LC_ALL": "C"}

STANDARD_LIB_DIRS = (
    "system/lib",
    "system/vendor/lib",
    "system/lib/vndk-28",
    "system/lib/vndk-sp-28",
    "system/vendor/lib/hw",
    "system/lib/hw",
    "system/lib/egl",
    "system/vendor/lib/egl",
)

NEEDED_RE = re.compile(r"\(NEEDED\)\s+Shared library:\s+\[([^\]]+)\]")
RPATH_RE = re.compile(r"\((?:RPATH|RUNPATH)\)\s+Library r(?:un)?path:\s+\[([^\]]+)\]")
SYMTAB_LINE_RE = re.compile(
    r"^\s*\d+:\s+[0-9a-fA-F]+\s+\d+\s+\S+\s+(GLOBAL|WEAK|LOCAL)\s+\S+\s+(\S+)\s+(\S.*)$"
)


@dataclass
class ElfInfo:
    """Parsed ELF header and dynamic section metadata."""

    path: str
    elf_class: str = ""
    machine: str = ""
    elf_type: str = ""
    needed: list[str] = field(default_factory=list)
    rpaths: list[str] = field(default_factory=list)
    has_textrel: bool = False
    is_dynamic: bool = True


def detect_sysroot_base(sysroot_dir: str) -> str:
    """Normalize sysroot path so relative 'system/...' paths resolve cleanly."""
    sysroot_abs = os.path.abspath(sysroot_dir)
    if os.path.isdir(os.path.join(sysroot_abs, "system")):
        return sysroot_abs
    if os.path.isdir(os.path.join(sysroot_abs, "lib")):
        parent = os.path.dirname(sysroot_abs)
        if os.path.basename(sysroot_abs) == "system":
            return parent
    return sysroot_abs


def resolve_sysroot_path(base_dir: str, rel_or_abs: str) -> str:
    """Resolve a path inside the sysroot (handling both 'system/...' and direct sysroot paths)."""
    if os.path.exists(rel_or_abs):
        return os.path.abspath(rel_or_abs)
    cleaned = rel_or_abs.lstrip("/")
    candidate = os.path.join(base_dir, cleaned)
    if os.path.exists(candidate):
        return candidate
    if not cleaned.startswith("system/"):
        candidate_sys = os.path.join(base_dir, "system", cleaned)
        if os.path.exists(candidate_sys):
            return candidate_sys
    return candidate


def is_elf_file(path: str) -> bool:
    """Return True if path is a regular file starting with the ELF magic bytes."""
    if not os.path.isfile(path):
        return False
    try:
        with open(path, "rb") as f:
            return f.read(4) == ELF_MAGIC
    except OSError:
        return False


def run_readelf(args: list[str], path: str) -> str:
    """Invoke readelf with LC_ALL=C and return stdout."""
    proc = subprocess.run(
        ["readelf", *args, path],
        env=ENV_C,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
    )
    if proc.returncode != 0 and not proc.stdout:
        raise RuntimeError(f"readelf {' '.join(args)} failed on {path}: {proc.stderr.strip()}")
    return proc.stdout


def parse_elf_metadata(path: str) -> ElfInfo:
    """Parse ELF header and dynamic section via a single readelf -h -d call."""
    out = run_readelf(["-h", "-d"], path)
    info = ElfInfo(path=path)

    if "There is no dynamic section in this file." in out:
        info.is_dynamic = False

    for line in out.splitlines():
        stripped = line.strip()
        if stripped.startswith("Class:"):
            info.elf_class = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Machine:"):
            info.machine = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Type:"):
            info.elf_type = stripped.split(":", 1)[1].strip()
        elif "(NEEDED)" in line:
            match = NEEDED_RE.search(line)
            if match:
                info.needed.append(match.group(1))
        elif "(RPATH)" in line or "(RUNPATH)" in line:
            match = RPATH_RE.search(line)
            if match:
                info.rpaths.extend(p for p in match.group(1).split(":") if p)
        elif "(TEXTREL)" in line:
            info.has_textrel = True
        elif "(FLAGS)" in line and "TEXTREL" in line:
            info.has_textrel = True

    return info


def build_lib_index(base_dir: str) -> dict[str, list[str]]:
    """Index shared libraries present in standard Android 9 sysroot search directories."""
    index: dict[str, list[str]] = {}
    has_system_subdir = os.path.isdir(os.path.join(base_dir, "system"))

    search_dirs: list[str] = []
    for rel in STANDARD_LIB_DIRS:
        candidate = os.path.join(base_dir, rel)
        if not os.path.isdir(candidate) and not has_system_subdir and rel.startswith("system/"):
            candidate = os.path.join(base_dir, rel[len("system/") :])
        if os.path.isdir(candidate):
            search_dirs.append(candidate)

    for lib_dir in search_dirs:
        try:
            entries = sorted(os.listdir(lib_dir))
        except OSError:
            continue
        for name in entries:
            full = os.path.join(lib_dir, name)
            if os.path.isfile(full):
                index.setdefault(name, []).append(full)
    return index


def find_needed_library(
    lib_name: str,
    requester_path: str,
    rpaths: list[str],
    base_dir: str,
    lib_index: dict[str, list[str]],
) -> str | None:
    """Resolve a DT_NEEDED library name inside the sysroot."""
    req_dir = os.path.dirname(requester_path)
    for rpath in rpaths:
        expanded = rpath.replace("$ORIGIN", req_dir).replace("${ORIGIN}", req_dir)
        if expanded.startswith("/"):
            cand = resolve_sysroot_path(base_dir, expanded.lstrip("/"))
            cand = os.path.join(cand, lib_name)
        else:
            cand = os.path.join(expanded, lib_name)
        if os.path.isfile(cand):
            return os.path.realpath(cand)

    # Prefer vendor libs when requested by a vendor binary, otherwise system libs first.
    candidates = lib_index.get(lib_name, [])
    if not candidates:
        return None

    in_vendor = "/vendor/" in requester_path.replace("\\", "/")
    for cand in candidates:
        cand_is_vendor = "/vendor/" in cand.replace("\\", "/")
        if in_vendor == cand_is_vendor:
            return os.path.realpath(cand)
    return os.path.realpath(candidates[0])


def iter_elf_files(root_or_file: str) -> list[str]:
    """Collect regular ELF files under a file or directory tree (following no dir symlinks)."""
    if os.path.isfile(root_or_file):
        return [root_or_file] if is_elf_file(root_or_file) else []

    results: list[str] = []
    for dirpath, _dirnames, filenames in os.walk(root_or_file, followlinks=False):
        for fname in sorted(filenames):
            fpath = os.path.join(dirpath, fname)
            if os.path.islink(fpath):
                continue
            if is_elf_file(fpath):
                results.append(fpath)
    return results


def parse_dynsyms(path: str) -> tuple[list[tuple[str, str]], set[str]]:
    """Return (undefined [(bind, sym)], defined {sym}) from .dynsym."""
    out = run_readelf(["-sW", "--dyn-syms"], path)
    undefined: list[tuple[str, str]] = []
    defined: set[str] = set()

    for line in out.splitlines():
        match = SYMTAB_LINE_RE.match(line)
        if not match:
            continue
        bind, ndx, raw_name = match.group(1), match.group(2), match.group(3).strip()
        # Strip trailing version metadata such as "foo@LIBC (2)" -> "foo"
        sym_name = raw_name.split(" ", 1)[0].split("@", 1)[0]
        if not sym_name:
            continue
        if ndx == "UND":
            undefined.append((bind, sym_name))
        else:
            defined.add(sym_name)

    return undefined, defined


def audit_tree(base_dir: str, scan_root: str, lib_index: dict[str, list[str]]) -> int:
    """Audit ELF architecture, DT_NEEDED resolution, and TEXTREL across scan_root."""
    elf_files = iter_elf_files(scan_root)
    if not elf_files:
        print(f"No ELF files found under: {scan_root}")
        return 0

    non_arm32: list[tuple[str, str]] = []
    missing_deps: list[tuple[str, list[str]]] = []
    textrel_files: list[str] = []

    for fpath in elf_files:
        rel_path = os.path.relpath(fpath, base_dir)
        try:
            info = parse_elf_metadata(fpath)
        except RuntimeError as exc:
            print(f"[WARN] {rel_path}: {exc}", file=sys.stderr)
            continue

        if info.elf_class != "ELF32" or info.machine != "ARM":
            non_arm32.append((rel_path, f"{info.elf_class} / {info.machine}"))

        if info.has_textrel:
            textrel_files.append(rel_path)

        unresolved = []
        for lib in info.needed:
            if find_needed_library(lib, fpath, info.rpaths, base_dir, lib_index) is None:
                unresolved.append(lib)
        if unresolved:
            missing_deps.append((rel_path, unresolved))

    print(f"Sysroot base:    {base_dir}")
    print(f"Scanned target:  {scan_root}")
    print(f"ELF files found: {len(elf_files)}")

    print(f"\n[Non-ARM32 ELF binaries] ({len(non_arm32)})")
    for rel_path, arch in non_arm32:
        print(f"  ! {rel_path}: {arch}")

    print(f"\n[Missing DT_NEEDED libraries] ({len(missing_deps)} files affected)")
    for rel_path, libs in missing_deps:
        print(f"  ! {rel_path} -> missing: {', '.join(libs)}")

    print(f"\n[TEXTREL binaries/libraries] ({len(textrel_files)})")
    for rel_path in textrel_files:
        print(f"  * {rel_path}")

    return 1 if (non_arm32 or missing_deps) else 0


def check_symbols(base_dir: str, elf_path: str, lib_index: dict[str, list[str]]) -> int:
    """Resolve UND dynamic symbols of elf_path across its transitive DT_NEEDED closure."""
    target = resolve_sysroot_path(base_dir, elf_path)
    if not is_elf_file(target):
        print(f"Error: target is not a valid ELF file: {target}", file=sys.stderr)
        return 1

    target_info = parse_elf_metadata(target)
    target_und, target_def = parse_dynsyms(target)

    queue: deque[tuple[str, list[str], str]] = deque(
        (lib, target_info.rpaths, target) for lib in target_info.needed
    )
    visited_libs: dict[str, str] = {}
    missing_libs: list[str] = []
    exported_syms: set[str] = set(target_def)

    while queue:
        lib_name, rpaths, requester = queue.popleft()
        if lib_name in visited_libs:
            continue
        resolved = find_needed_library(lib_name, requester, rpaths, base_dir, lib_index)
        if resolved is None:
            visited_libs[lib_name] = ""
            missing_libs.append(lib_name)
            continue
        visited_libs[lib_name] = resolved
        try:
            lib_info = parse_elf_metadata(resolved)
            _und, lib_def = parse_dynsyms(resolved)
            exported_syms.update(lib_def)
            for next_lib in lib_info.needed:
                if next_lib not in visited_libs:
                    queue.append((next_lib, lib_info.rpaths, resolved))
        except RuntimeError as exc:
            print(f"[WARN] {resolved}: {exc}", file=sys.stderr)

    missing_global: list[str] = []
    missing_weak: list[str] = []
    for bind, sym in target_und:
        if sym in exported_syms:
            continue
        if bind == "WEAK":
            missing_weak.append(sym)
        else:
            missing_global.append(sym)

    missing_global = sorted(set(missing_global))
    missing_weak = sorted(set(missing_weak))

    print(f"Target ELF:       {target} ({target_info.elf_class} / {target_info.machine})")
    print(f"TEXTREL:          {'YES' if target_info.has_textrel else 'no'}")
    print(f"Direct DT_NEEDED: {len(target_info.needed)} ({', '.join(target_info.needed) or 'none'})")
    print(f"Closure libs:     {sum(1 for v in visited_libs.values() if v)} resolved, {len(missing_libs)} missing")

    if missing_libs:
        print("\n[Missing DT_NEEDED libraries in closure]")
        for lib in missing_libs:
            print(f"  ! {lib}")

    print(f"\n[Missing GLOBAL UND symbols] ({len(missing_global)})")
    for sym in missing_global:
        print(f"  ! {sym}")

    if missing_weak:
        print(f"\n[Missing WEAK UND symbols (informational)] ({len(missing_weak)})")
        for sym in missing_weak[:25]:
            print(f"  ? {sym}")
        if len(missing_weak) > 25:
            print(f"  ... and {len(missing_weak) - 25} more")

    return 1 if (missing_libs or missing_global) else 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Audit ELF architecture, DT_NEEDED deps, TEXTREL, and symbols in an Android sysroot."
    )
    parser.add_argument("sysroot_dir", help="Path to rootfs (containing system/) or system/ directory")
    parser.add_argument(
        "--target",
        help="Optional subdirectory or file inside sysroot to restrict the ELF audit",
    )
    parser.add_argument(
        "--check-symbols",
        metavar="ELF_PATH",
        help="Resolve UND dynamic symbols for a specific ELF against its DT_NEEDED closure",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if not os.path.isdir(args.sysroot_dir):
        print(f"Error: sysroot directory not found: {args.sysroot_dir}", file=sys.stderr)
        return 1

    base_dir = detect_sysroot_base(args.sysroot_dir)
    lib_index = build_lib_index(base_dir)

    if args.check_symbols:
        return check_symbols(base_dir, args.check_symbols, lib_index)

    scan_root = resolve_sysroot_path(base_dir, args.target) if args.target else os.path.abspath(args.sysroot_dir)
    if not os.path.exists(scan_root):
        print(f"Error: target path not found: {scan_root}", file=sys.stderr)
        return 1

    return audit_tree(base_dir, scan_root, lib_index)


if __name__ == "__main__":
    raise SystemExit(main())
