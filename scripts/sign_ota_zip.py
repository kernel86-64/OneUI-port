#!/usr/bin/env python3
"""Sign a ZIP archive with an Android Recovery whole-file OTA signature (signapk -w format)."""
from __future__ import annotations

import argparse
import hashlib
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path


def sign_whole_file(src: Path, dst: Path, cert: Path, key: Path) -> None:
    size = src.stat().st_size
    if size < 22:
        raise ValueError("ZIP file too small")

    # Read tail to locate EOCD (0x06054b50)
    tail_len = min(size, 65557)
    with src.open("rb") as f:
        f.seek(size - tail_len)
        tail = f.read(tail_len)

    eocd_rel = tail.rfind(b"PK\x05\x06")
    if eocd_rel < 0:
        raise ValueError("ZIP EOCD not found")
    eocd_off = (size - tail_len) + eocd_rel
    old_comment_len = struct.unpack_from("<H", tail, eocd_rel + 20)[0]
    if eocd_off + 22 + old_comment_len != size:
        raise ValueError("Invalid ZIP EOCD comment length")

    # Data to sign = entire ZIP up to (and excluding) the 2-byte EOCD comment_len field
    signed_len = eocd_off + 20

    # Stream-sign via openssl cms -sign -binary -outform DER -noattr -md sha256
    # Because openssl cms reads from stdin/file, we feed exact signed_len bytes via pipe.
    with tempfile.TemporaryDirectory() as td:
        sig_path = Path(td) / "sig.der"
        proc = subprocess.Popen(
            [
                "openssl", "cms", "-sign",
                "-signer", str(cert),
                "-inkey", str(key),
                "-binary", "-outform", "DER",
                "-noattr", "-md", "sha256",
                "-out", str(sig_path),
            ],
            stdin=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert proc.stdin is not None
        remaining = signed_len
        with src.open("rb") as f:
            while remaining > 0:
                chunk = f.read(min(4 * 1024 * 1024, remaining))
                if not chunk:
                    break
                proc.stdin.write(chunk)
                remaining -= len(chunk)
        proc.stdin.close()
        stderr = proc.stderr.read().decode(errors="replace") if proc.stderr else ""
        if proc.wait() != 0:
            raise RuntimeError(f"openssl cms failed: {stderr}")
        sig_der = sig_path.read_bytes()

    comment_len = len(sig_der) + 6
    if comment_len > 65535:
        raise ValueError(f"Signature comment too large: {comment_len}")

    # Whole-file signature footer: [sig_start:u16][0xffff:u16][comment_len:u16]
    footer = struct.pack("<HHH", comment_len, 0xFFFF, comment_len)
    comment = sig_der + footer
    assert len(comment) == comment_len

    if src.resolve() == dst.resolve():
        with dst.open("r+b") as f:
            f.seek(signed_len)
            f.write(struct.pack("<H", comment_len))
            f.write(comment)
            f.truncate()
    else:
        with src.open("rb") as sf, dst.open("wb") as df:
            remaining = signed_len
            while remaining > 0:
                buf = sf.read(min(4 * 1024 * 1024, remaining))
                if not buf:
                    break
                df.write(buf)
                remaining -= len(buf)
            df.write(struct.pack("<H", comment_len))
            df.write(comment)

    print(f"Signed {dst} (signed_len={signed_len}, sig_der={len(sig_der)}, comment_len={comment_len})")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--cert", type=Path, required=True)
    p.add_argument("--key", type=Path, required=True)
    args = p.parse_args()
    sign_whole_file(args.input, args.output, args.cert, args.key)


if __name__ == "__main__":
    main()
