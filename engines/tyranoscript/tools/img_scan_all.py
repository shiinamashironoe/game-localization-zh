#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Full-directory image inventory for TyranoScript (unpacked dir OR directly from app.asar).

Unlike naive image/ scanners, scans ALL image folders (data/image, data/fgimage,
data/bgimage, data/others/plugin, tyrano/images) and records:
  - dimensions & alpha channel
  - nz_alpha (auto-detects completely blank transparent placeholder PNGs!)
  - md5 & duplicate_of (auto-detects duplicate UI assets across directories!)
  - is_small_ui (<300w or <60h) & ui_keyword_hit

Performance note: avoids reading multi-MB animated GIFs into RAM (reads header only
for GIFs / files > 4 MB), so even 8+ GB games scan in seconds.

Usage:
  python img_scan_all.py --game "E:/Games/MyTyranoGame" --out images.csv
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import re
import struct
import sys
from collections import Counter

IMG_EXTS = (".png", ".jpg", ".jpeg", ".gif")
MAX_FULL_READ_BYTES = 4 * 1024 * 1024  # 4 MB threshold for full MD5 + PIL alpha scan
UI_KEYWORDS_RE = re.compile(
    r"(ui|hui|menu|btn|button|frame|shop|item|sns|puro|profile|status|rank|"
    r"calendar|job|work|title|config|save|load|replay|kaisou|komyu|kakunin|"
    r"kankeisei|koudou|tension|cancel|kettei|idou|shinnyu|modoru|end|clear|result)",
    re.I,
)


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


def parse_header_fast(head: bytes, ext: str) -> tuple[int, int, bool]:
    if ext == "png" and len(head) >= 26 and head[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", head[16:24])
        has_alpha = head[25] in (4, 6) or (b"tRNS" in head[:512])
        return w, h, has_alpha
    if ext == "gif" and len(head) >= 10 and head[:3] == b"GIF":
        w, h = struct.unpack("<HH", head[6:10])
        return w, h, True
    if ext in ("jpg", "jpeg"):
        i = 2
        while i + 9 < len(head):
            if head[i] != 0xFF:
                i += 1
                continue
            marker = head[i + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3):
                h, w = struct.unpack(">HH", head[i + 5:i + 9])
                return w, h, False
            if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7):
                i += 2
            else:
                if i + 4 > len(head):
                    break
                seg_len = struct.unpack(">H", head[i + 2:i + 4])[0]
                i += 2 + seg_len
    return 0, 0, False


def inspect_image_bytes(data: bytes, ext: str, full_read: bool, pil_image) -> tuple[int, int, bool, int]:
    """Return (width, height, has_alpha, nz_alpha_pixels). nz_alpha=-1 when skipped."""
    w, h, has_alpha = parse_header_fast(data, ext)
    nz_alpha = -1
    if full_read and ext == "png" and has_alpha and pil_image is not None:
        try:
            with pil_image.open(io.BytesIO(data)) as im:
                w, h = im.size
                rgba = im.convert("RGBA")
                hist = rgba.getchannel("A").histogram()
                nz_alpha = sum(hist[1:])
        except Exception:
            pass
    elif (w == 0 or h == 0) and full_read and pil_image is not None:
        try:
            with pil_image.open(io.BytesIO(data)) as im:
                w, h = im.size
                has_alpha = im.mode in ("RGBA", "LA") or ("transparency" in im.info)
        except Exception:
            pass
    return w, h, has_alpha, nz_alpha


def iter_game_images(game_dir: str):
    """Yield (rel_path, size_bytes, raw_bytes_or_head, is_full_read)."""
    app_dir = os.path.join(game_dir, "resources", "app")
    if os.path.isdir(app_dir) and os.path.exists(os.path.join(app_dir, "data")):
        root_dir = app_dir
    elif os.path.isdir(os.path.join(game_dir, "data")):
        root_dir = game_dir
    else:
        root_dir = None

    if root_dir is not None:
        for dp, _, fs in os.walk(root_dir):
            rel_dp = os.path.relpath(dp, root_dir).replace("\\", "/")
            if rel_dp.startswith("node_modules"):
                continue
            for fn in sorted(fs):
                if not fn.lower().endswith(IMG_EXTS):
                    continue
                full = os.path.join(dp, fn)
                rel = os.path.relpath(full, root_dir).replace("\\", "/")
                size = os.path.getsize(full)
                ext = fn.rsplit(".", 1)[-1].lower()
                do_full = (ext != "gif" and size <= MAX_FULL_READ_BYTES)
                with open(full, "rb") as f:
                    raw = f.read() if do_full else f.read(65536)
                yield rel, size, raw, do_full
        return

    asar = os.path.join(game_dir, "resources", "app.asar")
    if not os.path.isfile(asar):
        sys.exit(f"Could not locate data/ or resources/app.asar under {game_dir}")
    with open(asar, "rb") as f:
        _, header_size, _, str_len = struct.unpack("<IIII", f.read(16))
        header = json.loads(f.read(str_len).decode("utf-8"))
        base_offset = 8 + header_size
        for rel, size, offset in sorted(walk_asar(header)):
            if rel.startswith("node_modules/") or not rel.lower().endswith(IMG_EXTS):
                continue
            ext = rel.rsplit(".", 1)[-1].lower()
            do_full = (ext != "gif" and size <= MAX_FULL_READ_BYTES)
            f.seek(base_offset + offset)
            raw = f.read(size if do_full else min(size, 65536))
            yield rel, size, raw, do_full


def main() -> int:
    ap = argparse.ArgumentParser(description="Full-directory TyranoScript image inventory with alpha/MD5 dedup")
    ap.add_argument("--game", default=os.environ.get("TYRANO_GAME"), required=not os.environ.get("TYRANO_GAME"))
    ap.add_argument("--out", default="images.csv")
    a = ap.parse_args()

    try:
        from PIL import Image as pil_image
    except ImportError:
        pil_image = None
        print("Note: Pillow not installed; blank-alpha detection skipped (install pillow for nz_alpha).")

    rows = []
    seen_md5: dict[str, str] = {}
    blank_count = 0
    dup_count = 0
    candidate_count = 0

    for rel, size, raw, is_full in iter_game_images(a.game):
        ext = rel.rsplit(".", 1)[-1].lower()
        dir_p = rel.rsplit("/", 1)[0] if "/" in rel else ""
        w, h, has_alpha, nz_alpha = inspect_image_bytes(raw, ext, is_full, pil_image)
        md5 = hashlib.md5(raw).hexdigest() if is_full else ""
        dup_of = seen_md5.get(md5, "") if md5 else ""
        if md5 and not dup_of:
            seen_md5[md5] = rel
        elif dup_of:
            dup_count += 1

        is_small = (0 < w < 300) or (0 < h < 60)
        kw_hit = bool(UI_KEYWORDS_RE.search(rel))
        is_blank = (nz_alpha == 0)
        if is_blank:
            blank_count += 1
            status = "無文字"
            notes = "blank_transparent_placeholder"
        elif "testMessagePlus" in rel:
            status = "無文字"
            notes = "unused_sample"
        elif is_small or kw_hit or rel.startswith(("data/image/", "tyrano/images/system/", "data/others/plugin/")):
            status = "待確認"
            notes = "ui_candidate" + (";dup" if dup_of else "")
            candidate_count += 1
        else:
            status = "待確認" if rel.startswith("data/fgimage/") else "無文字"
            notes = "fg_check" if rel.startswith("data/fgimage/") else "bg_or_art"

        rows.append({
            "path": rel,
            "dir": dir_p,
            "ext": ext,
            "size_bytes": size,
            "width": w,
            "height": h,
            "has_alpha": has_alpha,
            "nz_alpha": nz_alpha,
            "md5": md5,
            "duplicate_of": dup_of,
            "is_small_ui": is_small,
            "ui_keyword_hit": kw_hit,
            "status": status,
            "jp_text": "",
            "notes": notes,
        })

    out_dir = os.path.dirname(os.path.abspath(a.out))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    fieldnames = [
        "path", "dir", "ext", "size_bytes", "width", "height", "has_alpha", "nz_alpha",
        "md5", "duplicate_of", "is_small_ui", "ui_keyword_hit",
        "status", "jp_text", "notes",
    ]
    with open(a.out, "w", encoding="utf-8-sig", newline="") as cf:
        writer = csv.DictWriter(cf, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    dirs = Counter("/".join(r["path"].split("/")[:3]) for r in rows)
    print(f"Scanned {len(rows):,} images -> {a.out}")
    print(f"  UI candidates: {candidate_count:,} | Blank transparent placeholders: {blank_count} | MD5 duplicates: {dup_count}")
    print("  Top directories:", dirs.most_common(12))
    return 0


if __name__ == "__main__":
    sys.exit(main())
