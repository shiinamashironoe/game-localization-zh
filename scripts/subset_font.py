# -*- coding: utf-8 -*-
"""Subset a CJK font down to the characters a game actually needs, or verify coverage.

Usage:
  # Recommended: GB2312 + Japanese AVG names/symbols + actual translated chars
  python subset_font.py --font NotoSansSC-VF.ttf --out NotoSansSC-game.ttf \
      --preset gb2312-game --instantiate-wght 400 --chars-from "E:/Game/_localization/batches"

  # Classic GB2312 + extra chars from a game directory
  python subset_font.py --font NotoSansSC-Regular.otf --out NotoSansSC-game.otf \
      --preset gb2312 --chars-from "E:/Game/www/data"

  # Check an existing font against translated text without writing anything
  python subset_font.py --font NotoSansSC-game.ttf --preset none \
      --chars-from "E:/Game/_localization/batches" --check-only

  # Print charset size only
  python subset_font.py --font big.otf --preset gb2312-game --dry-run
"""
import argparse, io, os, sys

ASCII = [chr(c) for c in range(0x20, 0x7F)]
KANA = [chr(c) for c in range(0x3041, 0x3097)] + [chr(c) for c in range(0x3099, 0x3100)]
PUNCT = ([chr(c) for c in range(0x3000, 0x3040)] +
         [chr(c) for c in range(0xFF01, 0xFF61)] +
         list("‐‑‒–—―‘’“”„†‡•…‰′″‹›※·"))

# Common Japanese AVG character-name kanji outside GB2312, game/R18 UI symbols,
# and frequent colloquial Simplified Chinese glyphs that GB2312 misses.
AVG_NAMES_AND_SYMBOLS = list(
    # Japanese AVG / galgame frequent name kanji & variants
    "凪凛凜雫澪栞紬冴紗咲桜柊穂苺昴颯遥楓葵茜柚璃莉織萌椿蓮蒼陽翔悠"
    "奈菜美優結愛花音心月星雪空海風光夢恋姫華彩絢莉瑚湊律澄蛍鈴雛"
    # Colloquial / onomatopoeia SC characters outside GB2312
    "齁窸窣啰哒哟呐嘛嗯咯唔哼咦诶哦噢哇咧呀噗咻啾咕哧啪嗒"
    # Game / R18 / UI symbols (all present in Noto Sans SC)
    "♡♥★☆▲▼△▽◆◇●○◎×÷±♪♫♬☀☁☂☃"
    "…—–～·※「」『』【】（）〔〕《》〈〉①②③④⑤⑥⑦⑧⑨⑩￥¥€£°℃"
    "↑↓←→↖↗↘↙⇒⇔"
)

TEXT_EXTS = (".json", ".jsonl", ".txt", ".csv", ".tsv", ".ks", ".rpy", ".md", ".js")


def gb2312():
    out = set()
    for b1 in range(0xA1, 0xF8):
        for b2 in range(0xA1, 0xFF):
            try:
                ch = bytes([b1, b2]).decode("gb2312")
            except UnicodeDecodeError:
                continue
            out.add(ch)
    return out


def chars_from_path(path):
    out = set()
    files = []
    if os.path.isdir(path):
        for dp, _, fs in os.walk(path):
            files += [os.path.join(dp, f) for f in fs if f.lower().endswith(TEXT_EXTS)]
    else:
        files = [path]
    for p in files:
        try:
            txt = io.open(p, encoding="utf-8-sig", errors="ignore").read()
        except Exception:
            continue
        out.update(txt)
    return out


def check_font_coverage(font_path, chars):
    from fontTools.ttLib import TTFont
    tt = TTFont(font_path, fontNumber=0, lazy=True)
    cmap = tt.getBestCmap() or {}
    has_glyf = "glyf" in tt
    glyf = tt["glyf"] if has_glyf else None
    missing = []
    empty = []
    for ch in sorted(chars):
        if ch in (" ", "\u3000"):
            continue
        cp = ord(ch)
        g = cmap.get(cp)
        if g is None:
            missing.append(ch)
        elif has_glyf:
            try:
                if glyf[g].numberOfContours == 0:
                    empty.append(ch)
            except Exception:
                pass
    print("font     :", font_path)
    print("checked  :", len(chars))
    print("missing  :", len(missing), "".join(missing[:60]))
    print("empty    :", len(empty), "".join(empty[:60]))
    return 1 if (missing or empty) else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--font", required=True, help="輸入字體路徑（.ttf/.otf/.ttc）")
    ap.add_argument("--out", help="輸出裁切字體路徑")
    ap.add_argument("--preset", default="gb2312",
                    choices=["gb2312", "gb2312-game", "none"],
                    help="基礎字集：gb2312 / gb2312-game（含日系人名與遊戲符號）/ none")
    ap.add_argument("--game-extras", action="store_true",
                    help="追加日系 AVG 常見人名漢字、遊戲/R18 符號與常用擬聲口語字")
    ap.add_argument("--chars-from", action="append", default=[],
                    help="從檔案或目錄收集實際出現的字元（可重複指定）")
    ap.add_argument("--instantiate-wght", type=float, default=None,
                    help="若來源為可變字體（VF），先靜態化為指定字重（例：400）以縮減體積")
    ap.add_argument("--check-only", action="store_true",
                    help="只檢查 --font 是否完整覆蓋字集（缺碼或空字形時回傳 exit 1）")
    ap.add_argument("--dry-run", action="store_true", help="只統計字集數量，不寫檔")
    a = ap.parse_args()

    if a.check_only and a.preset == "none" and a.chars_from:
        chars = set()
    else:
        chars = set(ASCII) | set(KANA) | set(PUNCT)
    if a.preset in ("gb2312", "gb2312-game"):
        chars |= gb2312()
    if a.preset == "gb2312-game" or a.game_extras:
        chars |= set(AVG_NAMES_AND_SYMBOLS)
    for p in a.chars_from:
        chars |= chars_from_path(p)
    chars = {c for c in chars if c.strip() or c in (" ", "\u3000")}

    if a.check_only:
        sys.exit(check_font_coverage(a.font, chars))

    print("charset:", len(chars))
    if a.dry_run:
        return
    if not a.out:
        sys.exit("--out is required unless --dry-run or --check-only")

    from fontTools import subset
    opts = subset.Options()
    opts.layout_features = ["*"]
    opts.name_IDs = ["*"]
    opts.name_languages = ["*"]
    opts.notdef_outline = True
    opts.recalc_bounds = True
    opts.drop_tables += ["DSIG"]
    font = subset.load_font(a.font, opts)

    if a.instantiate_wght is not None and "fvar" in font:
        from fontTools.varLib import instancer
        font = instancer.instantiateVariableFont(font, {"wght": a.instantiate_wght}, inplace=True)
        print(f"instantiated variable font at wght={a.instantiate_wght}")

    sub = subset.Subsetter(options=opts)
    sub.populate(unicodes={ord(c) for c in chars})
    sub.subset(font)
    subset.save_font(font, a.out, opts)
    print("written:", a.out, os.path.getsize(a.out), "bytes")


if __name__ == "__main__":
    main()
