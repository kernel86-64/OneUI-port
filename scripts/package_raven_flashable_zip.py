#!/usr/bin/env python3
"""Package final verified Raven One UI 9.5 beta Enforcing images into a LineageOS Recovery flashable ZIP.

Uses lpmake -F -S to generate the exact 1 MiB liblp super header (<5 MiB RAM, 0.05s),
verifies every partition extent via lpdump, and streams the super payload directly into
512 MiB gzip-1 chunks in a single pass with POSIX_FADV_DONTNEED (no 8 GiB temp super.img).
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "out/release-raven-oneui95-beta-v1"
ZIP_PATH = OUT_DIR / "OneUI-9.5-beta-raven-flashable.zip"

SUPER_SIZE = 8531214336
GROUP_SIZE = 8527020032
HEADER_BYTES = 1048576  # 2048 * 512 (first_sector = 2048)
CHUNK_BYTES = 512 * 1024 * 1024  # 512 MiB raw per chunk -> well below 4 GiB ZIP32 limit
BUF_SIZE = 4 * 1024 * 1024

DYNAMIC_PARTITIONS = {
    "system": ROOT / "out/repacked/system-raven-slim-enforcing-v14.img",
    "system_ext": ROOT / "out/repacked/system_ext-raven-shannon-v37.img",
    "product": ROOT / "out/repacked/product-raven-slim-v7.img",
    "vendor": ROOT / "out/vendor/raven-bootstrap-v17.img",
    "vendor_dlkm": ROOT / "inputs/google/raven-CP3A.261005.002.A1/vendor_dlkm.img",
}

BOOT_IMAGES = {
    "vendor_boot": ROOT / "out/boot/raven-vendor_boot-haru86hm-rel6.img",
    "boot": ROOT / "out/boot/raven-boot-haru86hm-rel6.img",
    "dtbo": ROOT / "out/boot/raven-dtbo-haru86hm-rel6.img",
    "vbmeta": ROOT / "out/boot/raven-vbmeta-debug-v1.img",
}


def fadvise_dontneed(fd: int, offset: int = 0, length: int = 0) -> None:
    try:
        os.posix_fadvise(fd, offset, length, os.POSIX_FADV_DONTNEED)
    except OSError:
        pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            block = f.read(BUF_SIZE)
            if not block:
                break
            h.update(block)
        fadvise_dontneed(f.fileno())
    return h.hexdigest()


UPDATE_BINARY = r"""#!/sbin/sh
# One UI 9.5 beta (S947BXXU6ZZKN) + Pixel 6 Pro (raven) Enforcing flashable installer
# Compatible with LineageOS 24.0 Recovery (A/B dynamic partitions)

OUTFD="$2"
ZIPFILE="$3"

ui_print() {
    echo "ui_print $1" > "/proc/self/fd/$OUTFD"
    echo "ui_print" > "/proc/self/fd/$OUTFD"
}

abort() {
    ui_print "ERROR: $1"
    exit 1
}

ui_print "================================================"
ui_print " One UI 9.5 beta (ZZKN) for Pixel 6 Pro (raven) "
ui_print "================================================"

DEV="$(getprop ro.product.device)"
if [ -z "$DEV" ]; then
    DEV="$(getprop ro.build.product)"
fi
if [ "$DEV" != "raven" ]; then
    abort "Device mismatch: expected 'raven', got '$DEV'"
fi

SLOT="$(getprop ro.boot.slot_suffix)"
if [ -z "$SLOT" ]; then
    SLOT="_a"
fi
ui_print "Device: $DEV | Active slot: $SLOT"
if [ "$SLOT" != "_a" ]; then
    abort "Super payload targets slot _a; switch active slot to 'a' in bootloader first."
fi

BYNAME="/dev/block/by-name"
[ -e "$BYNAME/super" ] || abort "Missing $BYNAME/super"

ERRF="/tmp/raven_flash.err"
rm -f "$ERRF"

CHUNKS="__CHUNK_LIST__"
TOTAL_CHUNKS=0
for c in $CHUNKS; do
    TOTAL_CHUNKS=$((TOTAL_CHUNKS + 1))
done

ui_print "Flashing super partition ($TOTAL_CHUNKS chunks)..."
IDX=0
SEEK_BLKS=0
for c in $CHUNKS; do
    IDX=$((IDX + 1))
    ui_print "  [$IDX/$TOTAL_CHUNKS] $c..."
    rm -f "$ERRF"
    (
        unzip -p "$ZIPFILE" "images/$c" || { echo "unzip:$c" > "$ERRF"; exit 1; }
    ) | (
        gunzip -c || { echo "gunzip:$c" > "$ERRF"; exit 1; }
    ) | dd of="$BYNAME/super" bs=4194304 seek="$SEEK_BLKS" conv=notrunc || abort "dd failed on $c"
    if [ -f "$ERRF" ]; then
        REASON="$(cat "$ERRF")"
        rm -f "$ERRF"
        abort "Corrupted ZIP or read error ($REASON). Verify SHA256SUMS.txt before sideloading!"
    fi
    # Each non-final chunk is exactly 512 MiB = 128 * 4 MiB blocks
    SEEK_BLKS=$((SEEK_BLKS + 128))
done

for part in vendor_boot boot dtbo vbmeta; do
    TARGET="$BYNAME/${part}${SLOT}"
    [ -e "$TARGET" ] || abort "Missing $TARGET"
    ui_print "Flashing ${part}${SLOT}..."
    rm -f "$ERRF"
    (
        unzip -p "$ZIPFILE" "images/${part}.img" || { echo "unzip:${part}.img" > "$ERRF"; exit 1; }
    ) | dd of="$TARGET" bs=1048576 || abort "dd failed on ${part}${SLOT}"
    if [ -f "$ERRF" ]; then
        REASON="$(cat "$ERRF")"
        rm -f "$ERRF"
        abort "Corrupted ZIP or read error ($REASON). Verify SHA256SUMS.txt before sideloading!"
    fi
done

rm -f "$ERRF"
sync
ui_print "Done! If installing cleanly over another ROM, Format Data before rebooting."
exit 0
"""


def build_super_header_and_extents(tmp: Path) -> tuple[bytes, list[tuple[str, int, int]]]:
    """Generate the exact 1 MiB super metadata header via lpmake -F -S and parse lpdump extents."""
    sp = tmp / "super_meta.simg"
    cmd = [
        "/usr/bin/lpmake",
        "-F",
        "-S",
        "--metadata-size", "65536",
        "--super-name", "super",
        "--metadata-slots", "2",
        "--device", f"super:{SUPER_SIZE}",
        "--group", f"google_dynamic_partitions_a:{GROUP_SIZE}",
        "--group", f"google_dynamic_partitions_b:{GROUP_SIZE}",
    ]
    for name, path in DYNAMIC_PARTITIONS.items():
        sz = path.stat().st_size
        cmd += [
            "--partition", f"{name}_a:readonly:{sz}:google_dynamic_partitions_a",
            "--partition", f"{name}_b:readonly:0:google_dynamic_partitions_b",
        ]
    cmd += ["--output", str(sp)]
    subprocess.run(cmd, check=True)

    raw = sp.read_bytes()
    sp.unlink()
    magic, _maj, _minv, fhdr_sz, chdr_sz, blk_sz, total_blks, total_chunks, _csum = struct.unpack_from(
        "<IHHHHIIII", raw, 0
    )
    assert magic == 0xED26FF3A, f"Invalid sparse magic: {magic:#x}"
    assert total_blks * blk_sz == SUPER_SIZE, f"Sparse size mismatch: {total_blks * blk_sz} != {SUPER_SIZE}"

    hdr_buf = bytearray(HEADER_BYTES)
    pos = fhdr_sz
    out_blk = 0
    for _ in range(total_chunks):
        ctype, _res, chunk_blks, total_sz = struct.unpack_from("<HHII", raw, pos)
        data = raw[pos + chdr_sz : pos + total_sz]
        out_off = out_blk * blk_sz
        if ctype in (0xCAC1, 0xCAC2):
            assert out_off + chunk_blks * blk_sz <= HEADER_BYTES, (
                f"Unexpected non-empty metadata chunk beyond 1 MiB: off={out_off} blks={chunk_blks}"
            )
            if ctype == 0xCAC1:
                hdr_buf[out_off : out_off + len(data)] = data
            else:
                fill = data[:4] * (blk_sz // 4)
                for b in range(chunk_blks):
                    off = out_off + b * blk_sz
                    hdr_buf[off : off + blk_sz] = fill
        elif ctype != 0xCAC3:
            raise ValueError(f"Unsupported sparse chunk type: {ctype:#x}")
        out_blk += chunk_blks
        pos += total_sz

    hdr_file = tmp / "super_1mb.bin"
    hdr_file.write_bytes(hdr_buf)
    dump = subprocess.check_output(["/usr/bin/lpdump", str(hdr_file)], text=True)
    hdr_file.unlink()

    extents: list[tuple[str, int, int]] = []
    for m in re.finditer(r"^super:\s+(\d+)\s+\.\.\s+(\d+):\s+(\S+)_a\s+\((\d+)\s+sectors\)$", dump, re.M):
        start_sec, end_sec, name, count_sec = int(m.group(1)), int(m.group(2)), m.group(3), int(m.group(4))
        assert end_sec - start_sec == count_sec
        assert name in DYNAMIC_PARTITIONS, f"Unexpected partition in lpdump: {name}"
        assert count_sec * 512 == DYNAMIC_PARTITIONS[name].stat().st_size, f"Size mismatch for {name}"
        extents.append((name, start_sec * 512, end_sec * 512))
    assert {e[0] for e in extents} == set(DYNAMIC_PARTITIONS.keys()), f"Missing extents: {extents}"
    extents.sort(key=lambda e: e[1])
    assert extents[0][1] == HEADER_BYTES, f"First extent must start at {HEADER_BYTES}, got {extents[0][1]}"
    return bytes(hdr_buf), extents


class ChunkedGzipWriter:
    """Streams raw super bytes directly into 512 MiB gzip-1 chunks with low RAM and page-cache eviction."""

    def __init__(self, chunks_dir: Path) -> None:
        self.chunks_dir = chunks_dir
        self.super_hash = hashlib.sha256()
        self.total_bytes = 0
        self.idx = 0
        self.chunk_remaining = 0
        self.chunk_raw = 0
        self.cur_path: Path | None = None
        self.cur_raw_fh = None
        self.cur_gz: gzip.GzipFile | None = None
        self.chunks: list[dict] = []

    def _open_next(self) -> None:
        cname = f"super.part{self.idx:02d}.gz"
        self.cur_path = self.chunks_dir / cname
        self.cur_raw_fh = self.cur_path.open("wb")
        self.cur_gz = gzip.GzipFile(filename="", mode="wb", compresslevel=1, fileobj=self.cur_raw_fh)
        self.chunk_remaining = CHUNK_BYTES
        self.chunk_raw = 0

    def _close_cur(self) -> None:
        if self.cur_gz is None or self.cur_raw_fh is None or self.cur_path is None:
            return
        self.cur_gz.close()
        self.cur_raw_fh.flush()
        fadvise_dontneed(self.cur_raw_fh.fileno())
        self.cur_raw_fh.close()
        gz_sz = self.cur_path.stat().st_size
        gz_sha = sha256_file(self.cur_path)
        self.chunks.append({
            "name": self.cur_path.name,
            "raw_bytes": self.chunk_raw,
            "gz_bytes": gz_sz,
            "gz_sha256": gz_sha,
        })
        print(f"  {self.cur_path.name}: raw={self.chunk_raw} -> gz={gz_sz}", flush=True)
        self.idx += 1
        self.cur_gz = None
        self.cur_raw_fh = None
        self.cur_path = None

    def write(self, data: bytes) -> None:
        mv = memoryview(data)
        off = 0
        n = len(data)
        while off < n:
            if self.cur_gz is None:
                self._open_next()
            take = min(n - off, self.chunk_remaining)
            piece = mv[off : off + take]
            self.cur_gz.write(piece)
            self.super_hash.update(piece)
            self.chunk_raw += take
            self.chunk_remaining -= take
            self.total_bytes += take
            off += take
            if self.chunk_remaining == 0:
                self._close_cur()

    def write_zeros(self, count: int) -> None:
        zero_buf = bytes(min(BUF_SIZE, count)) if count > 0 else b""
        rem = count
        while rem > 0:
            take = min(rem, len(zero_buf))
            self.write(zero_buf[:take])
            rem -= take

    def close(self) -> None:
        self._close_cur()


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, path in {**DYNAMIC_PARTITIONS, **BOOT_IMAGES}.items():
        if not path.is_file():
            raise FileNotFoundError(f"Missing required image {name}: {path}")

    total_dyn = sum(p.stat().st_size for p in DYNAMIC_PARTITIONS.values())
    assert total_dyn <= GROUP_SIZE, f"Dynamic partitions ({total_dyn}) exceed group size ({GROUP_SIZE})"

    manifest: dict = {
        "target_device": "raven",
        "slot": "a",
        "super_size": SUPER_SIZE,
        "group_size": GROUP_SIZE,
        "dynamic_total_bytes": total_dyn,
        "group_free_bytes": GROUP_SIZE - total_dyn,
        "dynamic_partitions": {},
        "boot_images": {},
        "super_chunks": [],
    }

    with tempfile.TemporaryDirectory(prefix=".raven-zip-", dir=ROOT / "work") as td:
        tmp = Path(td)
        print("Building 1 MiB super metadata header via lpmake -F -S...", flush=True)
        hdr_bytes, extents = build_super_header_and_extents(tmp)

        chunks_dir = tmp / "chunks"
        chunks_dir.mkdir()
        writer = ChunkedGzipWriter(chunks_dir)
        print("Streaming super layout directly into 512 MiB gzip-1 chunks...", flush=True)
        writer.write(hdr_bytes)
        cur_off = len(hdr_bytes)

        for name, start_off, end_off in extents:
            assert start_off >= cur_off, f"Overlapping extent for {name}: {start_off} < {cur_off}"
            if start_off > cur_off:
                writer.write_zeros(start_off - cur_off)
                cur_off = start_off
            path = DYNAMIC_PARTITIONS[name]
            phash = hashlib.sha256()
            written = 0
            with path.open("rb") as pf:
                fd = pf.fileno()
                while True:
                    buf = pf.read(BUF_SIZE)
                    if not buf:
                        break
                    phash.update(buf)
                    writer.write(buf)
                    written += len(buf)
                    if written % (32 * 1024 * 1024) == 0:
                        fadvise_dontneed(fd, 0, written)
                fadvise_dontneed(fd)
            assert written == end_off - start_off
            cur_off = end_off
            manifest["dynamic_partitions"][name] = {
                "source": str(path),
                "bytes": written,
                "sha256": phash.hexdigest(),
                "super_offset": start_off,
            }

        writer.close()
        manifest["super_chunks"] = writer.chunks
        manifest["super_raw_bytes"] = writer.total_bytes
        manifest["super_raw_sha256"] = writer.super_hash.hexdigest()

        for name, path in BOOT_IMAGES.items():
            manifest["boot_images"][name] = {
                "source": str(path),
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }

        chunk_names = [c["name"] for c in writer.chunks]
        updater_bin = UPDATE_BINARY.replace("__CHUNK_LIST__", " ".join(chunk_names)).encode("utf-8")

        staged_zip = tmp / "release.zip"
        print(f"Writing {ZIP_PATH.name}...", flush=True)
        with zipfile.ZipFile(staged_zip, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
            zi_bin = zipfile.ZipInfo("META-INF/com/google/android/update-binary")
            zi_bin.external_attr = 0o100755 << 16
            zf.writestr(zi_bin, updater_bin)
            zf.writestr("META-INF/com/google/android/updater-script", "# Dummy updater-script (logic in update-binary)\n")
            zf.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
            for name, path in BOOT_IMAGES.items():
                zf.write(path, f"images/{name}.img")
            for cname in chunk_names:
                cpath = chunks_dir / cname
                zf.write(cpath, f"images/{cname}")
                cpath.unlink()  # free chunk space as we go

        with staged_zip.open("rb") as sf:
            os.fsync(sf.fileno())
            fadvise_dontneed(sf.fileno())
        if ZIP_PATH.exists():
            ZIP_PATH.unlink()
        shutil.move(str(staged_zip), str(ZIP_PATH))

    zip_sha = sha256_file(ZIP_PATH)
    manifest["zip_path"] = str(ZIP_PATH)
    manifest["zip_bytes"] = ZIP_PATH.stat().st_size
    manifest["zip_sha256"] = zip_sha
    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (OUT_DIR / "SHA256SUMS.txt").write_text(f"{zip_sha}  {ZIP_PATH.name}\n")
    print(f"DONE: {ZIP_PATH} ({manifest['zip_bytes']} bytes, sha256={zip_sha})", flush=True)


if __name__ == "__main__":
    main()
