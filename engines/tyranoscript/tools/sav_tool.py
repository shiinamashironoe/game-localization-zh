#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TyranoScript save file (*.sav) inspector, 1:1 round-trip verifier, and safe migrator.

TyranoScript encodes saves via legacy ECMAScript escape(JSON.stringify(obj))
(leaves A-Za-z0-9@*_+-./ unencoded, encodes <256 as %XX and >=256 as %uXXXX),
NOT encodeURIComponent.

Usage:
  python sav_tool.py --game "E:/Games/MyTyranoGame" --verify
  python sav_tool.py --game "E:/Games/MyTyranoGame" --migrate-empty "尚无已保存的数据"
  python sav_tool.py --game "E:/Games/MyTyranoGame" --migrate-empty "尚无已保存的数据" --apply
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import sys

JS_ESCAPE_SAFE = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789@*_+-./")
JP_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff]")
DEFAULT_OLD_EMPTY = "まだ、保存されているデータがありません"


def js_unescape(s: str) -> str:
    out = []
    i = 0
    n = len(s)
    while i < n:
        if s[i] == "%":
            if i + 5 < n and s[i + 1] == "u" and all(c in "0123456789abcdefABCDEF" for c in s[i + 2:i + 6]):
                out.append(chr(int(s[i + 2:i + 6], 16)))
                i += 6
                continue
            if i + 2 < n and all(c in "0123456789abcdefABCDEF" for c in s[i + 1:i + 3]):
                out.append(chr(int(s[i + 1:i + 3], 16)))
                i += 3
                continue
        out.append(s[i])
        i += 1
    return "".join(out)


def js_escape(s: str) -> str:
    out = []
    for ch in s:
        if ch in JS_ESCAPE_SAFE:
            out.append(ch)
        else:
            code = ord(ch)
            out.append(f"%{code:02X}" if code < 256 else f"%u{code:04X}")
    return "".join(out)


def next_backup_path(p: str) -> str:
    idx = 1
    while True:
        cand = f"{p}.bak-zh-{idx}"
        if not os.path.exists(cand):
            return cand
        idx += 1


def find_jp_strings(obj, path: str = "") -> list[tuple[str, str]]:
    hits = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            hits.extend(find_jp_strings(v, f"{path}.{k}" if path else k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            hits.extend(find_jp_strings(v, f"{path}[{i}]"))
    elif isinstance(obj, str):
        if JP_RE.search(obj):
            hits.append((path, obj[:120]))
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description="TyranoScript *.sav round-trip verifier & migrator")
    ap.add_argument("--game", default=os.environ.get("TYRANO_GAME"), required=not os.environ.get("TYRANO_GAME"),
                    help="Game root directory containing *.sav")
    ap.add_argument("--verify", action="store_true", help="Verify 1:1 round-trip and list CJK strings in all *.sav")
    ap.add_argument("--migrate-empty", metavar="ZH_TEXT",
                    help="Replace default empty-slot Japanese title with ZH_TEXT in *_tyrano_data.sav")
    ap.add_argument("--old-empty", default=DEFAULT_OLD_EMPTY, help="Source empty-slot title to replace")
    ap.add_argument("--apply", action="store_true", help="Write changes (creates numbered .bak-zh-N backup first)")
    a = ap.parse_args()

    sav_files = sorted(p for p in glob.glob(os.path.join(a.game, "*.sav")) if ".bak-" not in os.path.basename(p))
    if not sav_files:
        print(f"No *.sav files found in {a.game}")
        return 0

    all_ok = True
    for p in sav_files:
        fn = os.path.basename(p)
        raw = open(p, "r", encoding="utf-8").read()
        decoded = js_unescape(raw)
        roundtrip_ok = (js_escape(decoded) == raw)
        if not roundtrip_ok:
            all_ok = False
        obj = json.loads(decoded)
        hits = find_jp_strings(obj)
        print(f"[{fn}] bytes={len(raw):,} | ROUND-TRIP={'OK' if roundtrip_ok else 'FAIL'} | CJK strings={len(hits)}")
        if a.verify:
            for hp, hv in hits[:8]:
                print(f"  {hp}: {hv}")
            if len(hits) > 8:
                print(f"  ... ({len(hits) - 8} more)")

        if a.migrate_empty and isinstance(obj, dict) and isinstance(obj.get("data"), list):
            if not roundtrip_ok:
                sys.exit(f"REFUSED: {fn} failed 1:1 round-trip verification; will not write.")
            changed = 0
            for slot in obj["data"]:
                if isinstance(slot, dict) and slot.get("title") == a.old_empty:
                    slot["title"] = a.migrate_empty
                    changed += 1
            new_json = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
            new_raw = js_escape(new_json)
            check_obj = json.loads(js_unescape(new_raw))
            assert check_obj.get("hash") == obj.get("hash"), "Hash mismatch after encoding!"
            print(f"  migrate-empty: {changed}/{len(obj['data'])} slots | hash={check_obj.get('hash')}")
            if a.apply and changed > 0:
                bak = next_backup_path(p)
                shutil.copy2(p, bak)
                with open(p, "w", encoding="utf-8", newline="") as out_f:
                    out_f.write(new_raw)
                print(f"  APPLIED -> {p} (backup: {bak})")
            elif not a.apply:
                print("  DRY-RUN OK (pass --apply to write)")

    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
