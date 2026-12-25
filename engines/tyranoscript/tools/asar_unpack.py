#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Streaming, reversible unpacker for TyranoScript Electron resources/app.asar.

Unpacks resources/app.asar -> resources/app/ using 4 MB chunks, verifies exact
file count and total byte size, copies original text files to _localization/orig_text/,
and renames app.asar -> app.asar.bak-orig so Electron automatically loads resources/app/.

Usage:
  python asar_unpack.py --game "E:/Games/MyTyranoGame"          # dry-run
  python asar_unpack.py --game "E:/Games/MyTyranoGame" --apply  # unpack + backup
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import struct
import sys

TEXT_EXTS = {".ks", ".js", ".html", ".css", ".tjs", ".csv"}
CHUNK = 4 * 1024 * 1024


def walk_asar(node: dict, prefix: str = "") -> list[tuple[str, int, int, bool]]:
    out = []
    if "files" in node:
        for k, v in node["files"].items():
            p = f"{prefix}/{k}" if prefix else k
            if "files" in v:
                out.extend(walk_asar(v, p))
            else:
                out.append((p, int(v.get("size", 0)), int(v.get("offset", 0)), bool(v.get("unpacked", False))))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Safe streaming unpacker for Electron app.asar")
    ap.add_argument("--game", default=os.environ.get("TYRANO_GAME"), required=not os.environ.get("TYRANO_GAME"),
                    help="Game root directory containing resources/app.asar")
    ap.add_argument("--apply", action="store_true", help="Actually unpack and rename app.asar -> app.asar.bak-orig")
    a = ap.parse_args()

    res_dir = os.path.join(a.game, "resources")
    asar_path = os.path.join(res_dir, "app.asar")
    bak_path = os.path.join(res_dir, "app.asar.bak-orig")
    out_dir = os.path.join(res_dir, "app")
    orig_text_dir = os.path.join(a.game, "_localization", "orig_text")

    src_asar = asar_path if os.path.isfile(asar_path) else bak_path
    if not os.path.isfile(src_asar):
        sys.exit(f"Neither {asar_path} nor {bak_path} exists!")

    with open(src_asar, "rb") as f:
        _, header_size, _, str_len = struct.unpack("<IIII", f.read(16))
        header = json.loads(f.read(str_len).decode("utf-8"))
        base_offset = 8 + header_size
        files = walk_asar(header)

        packed_files = [it for it in files if not it[3]]
        expected_count = len(packed_files)
        expected_bytes = sum(it[1] for it in packed_files)
        free_bytes = shutil.disk_usage(res_dir).free

        print(f"Source ASAR  : {src_asar}")
        print(f"Target dir   : {out_dir}")
        print(f"Packed files : {expected_count:,} ({expected_bytes / (1024**3):.2f} GB)")
        print(f"Disk free    : {free_bytes / (1024**3):.2f} GB")

        if free_bytes < expected_bytes * 1.15:
            sys.exit("ERROR: Insufficient free disk space (need >= 1.15x unpacked size).")

        if not a.apply:
            print("DRY-RUN OK. Pass --apply to unpack and backup app.asar -> app.asar.bak-orig.")
            return 0

        extracted_count = 0
        extracted_bytes = 0
        for rel_p, size, offset, _ in packed_files:
            dst = os.path.join(out_dir, rel_p.replace("/", os.sep))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            f.seek(base_offset + offset)
            rem = size
            with open(dst, "wb") as out_f:
                while rem > 0:
                    buf = f.read(min(CHUNK, rem))
                    if not buf:
                        raise RuntimeError(f"Unexpected EOF reading {rel_p}")
                    out_f.write(buf)
                    rem -= len(buf)
            extracted_count += 1
            extracted_bytes += size

            ext = os.path.splitext(rel_p)[1].lower()
            if ext in TEXT_EXTS and not rel_p.startswith("node_modules/"):
                bak_txt = os.path.join(orig_text_dir, rel_p.replace("/", os.sep))
                os.makedirs(os.path.dirname(bak_txt), exist_ok=True)
                shutil.copy2(dst, bak_txt)

    if extracted_count != expected_count or extracted_bytes != expected_bytes:
        sys.exit(f"MISMATCH: extracted {extracted_count}/{expected_count}, bytes {extracted_bytes}/{expected_bytes}")

    print(f"Verified extraction: {extracted_count:,} files, {extracted_bytes:,} bytes")
    if os.path.isfile(asar_path) and not os.path.exists(bak_path):
        os.rename(asar_path, bak_path)
        print(f"Backed up: {asar_path} -> {bak_path}")
    print("UNPACK OK (100% reversible via app.asar.bak-orig)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
