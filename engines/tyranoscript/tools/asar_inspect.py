#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Zero-unpack inspector for TyranoScript Electron app.asar (or unpacked resources/app).

Usage:
  python asar_inspect.py --game "E:/Games/MyTyranoGame"
  python asar_inspect.py --asar "E:/Games/MyTyranoGame/resources/app.asar"
"""
from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
from collections import Counter

JP_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]")
TAG_RE = re.compile(r"\[[^\]]*\]")
UNUSED_KS = {"_preview.ks", "a_Debugroom.ks", "a_taikenban.ks"}


def walk_asar(node: dict, prefix: str = "") -> list[tuple[str, int, int]]:
    out = []
    if "files" in node:
        for k, v in node["files"].items():
            p = f"{prefix}/{k}" if prefix else k
            if "files" in v:
                out.extend(walk_asar(v, p))
            else:
                out.append((p, int(v.get("size", 0)), int(v.get("offset", 0))))
    return out


def inspect_asar(asar_path: str) -> None:
    print(f"Target ASAR: {asar_path} ({os.path.getsize(asar_path):,} bytes)")
    with open(asar_path, "rb") as f:
        _, header_size, _, str_len = struct.unpack("<IIII", f.read(16))
        header = json.loads(f.read(str_len).decode("utf-8"))
        base_offset = 8 + header_size
        all_files = walk_asar(header)

        def read_entry(offset: int, size: int) -> bytes:
            f.seek(base_offset + offset)
            return f.read(size)

        summarize(all_files, read_entry)


def inspect_dir(app_dir: str) -> None:
    print(f"Target unpacked dir: {app_dir}")
    all_files = []
    for root, _, files in os.walk(app_dir):
        for fn in files:
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, app_dir).replace("\\", "/")
            all_files.append((rel, os.path.getsize(full), 0))

    def read_entry(rel_path: str) -> bytes:
        with open(os.path.join(app_dir, rel_path.replace("/", os.sep)), "rb") as f:
            return f.read()

    summarize_dir(all_files, read_entry)


def _analyze_contents(all_files, reader_fn):
    exts = Counter(p.rsplit(".", 1)[-1].lower() if "." in p else "(none)" for p, _, _ in all_files)
    top_dirs = Counter(p.split("/")[0] for p, _, _ in all_files)
    fonts = [p for p, _, _ in all_files if p.lower().endswith((".ttf", ".otf", ".woff", ".woff2", ".ttc"))]
    ks_files = [(p, s, o) for p, s, o in all_files if p.endswith(".ks") and not p.startswith("node_modules/")]
    img_dirs = Counter(
        "/".join(p.split("/")[:3])
        for p, _, _ in all_files
        if p.lower().endswith((".png", ".jpg", ".jpeg", ".gif")) and not p.startswith("node_modules/")
    )

    print(f"Total files: {len(all_files):,} | Total payload: {sum(s for _, s, _ in all_files):,} bytes")
    print("Top entries:", top_dirs.most_common(12))
    print("Extensions :", exts.most_common(15))
    print(f"Embedded fonts ({len(fonts)}): {fonts[:10]}")

    # Inspect Config.tjs userFace & patch_apply_auto
    for p, s, o in all_files:
        if p == "data/system/Config.tjs":
            txt = reader_fn(p, o, s).decode("utf-8", errors="replace")
            for line in txt.splitlines():
                if any(k in line for k in ("System.title", "projectID", "userFace", "scWidth", "scHeight", "patch_apply_auto")):
                    print("  Config.tjs:", line.strip())
            break

    # Count active KS dialogue lines & JP chars + detect custom [macro] & [voconfig]
    total_lines = 0
    total_chars = 0
    macros = []
    voconfigs = []
    for p, s, o in ks_files:
        bn = p.rsplit("/", 1)[-1]
        if bn in UNUSED_KS or "testMessagePlus" in p:
            continue
        txt = reader_fn(p, o, s).decode("utf-8", errors="replace")
        for m in re.finditer(r'\[macro\s+name\s*=\s*["\']?([^"\'\s\]]+)', txt):
            if JP_RE.search(m.group(1)):
                macros.append((p, m.group(1)))
        for m in re.finditer(r'\[voconfig\s+[^\]]*name\s*=\s*["\']?([^"\'\s\]]+)', txt):
            voconfigs.append((p, m.group(1)))
        for line in txt.splitlines():
            ls = line.strip()
            if not ls or ls.startswith((";", "*", "@", "#")):
                continue
            stripped = TAG_RE.sub("", ls).strip()
            if stripped and JP_RE.search(stripped):
                total_lines += 1
                total_chars += len(stripped)

    print(f"KS files: {len(ks_files)} | Approx active visible JP lines: {total_lines:,} | chars: {total_chars:,}")
    if macros:
        print(f"CJK [macro] tags (MUST preserve as control codes): {sorted(set(m[1] for m in macros))[:20]}")
    if voconfigs:
        print(f"[voconfig] voice-bound speaker names (DO NOT rename blindly): {sorted(set(v[1] for v in voconfigs))[:20]}")
    print("Image directories (top 20):")
    for d, cnt in img_dirs.most_common(20):
        print(f"  {d}: {cnt}")


def summarize(all_files, read_entry):
    _analyze_contents(all_files, lambda p, o, s: read_entry(o, s))


def summarize_dir(all_files, read_entry):
    _analyze_contents(all_files, lambda p, o, s: read_entry(p))


def main() -> int:
    ap = argparse.ArgumentParser(description="Zero-unpack TyranoScript Electron app.asar inspector")
    ap.add_argument("--game", default=os.environ.get("TYRANO_GAME"), help="Game root directory")
    ap.add_argument("--asar", help="Direct path to app.asar (or app.asar.bak-orig)")
    a = ap.parse_args()

    if a.asar:
        if not os.path.isfile(a.asar):
            sys.exit(f"ASAR not found: {a.asar}")
        inspect_asar(a.asar)
        return 0

    if not a.game:
        sys.exit("Pass --game <dir> (or set TYRANO_GAME) or --asar <file>")

    asar = os.path.join(a.game, "resources", "app.asar")
    app_dir = os.path.join(a.game, "resources", "app")
    if os.path.isfile(asar):
        inspect_asar(asar)
    elif os.path.isdir(app_dir) and os.path.exists(os.path.join(app_dir, "data", "system", "Config.tjs")):
        inspect_dir(app_dir)
    elif os.path.exists(os.path.join(a.game, "data", "system", "Config.tjs")):
        inspect_dir(a.game)
    else:
        sys.exit(f"Could not find TyranoScript app.asar or Config.tjs under: {a.game}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
