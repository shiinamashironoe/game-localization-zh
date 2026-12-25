# -*- coding: utf-8 -*-
"""Font compatibility check for game localization.

Detects which font a game renders with, then checks whether that font can draw
the Chinese characters we plan to use. Reports two different failure modes:

  missing : codepoint absent from the font  -> browser falls back (visible, but
            in a different typeface, so the line looks mixed-weight)
  empty   : codepoint present but the glyph has no outline (0 contours)
            -> browser does NOT fall back, it draws a full-width blank gap
            (this is the "字突然不见" bug)

Supports: RPG Maker MV/MZ, TyranoScript (unpacked or Electron app.asar), Ren'Py, VX Ace.

Usage:
  python font_compat.py --game "E:/Game"
  python font_compat.py --game "E:/Game" --report font_report.md
  python font_compat.py --game "E:/Game" --chars-from "E:/Game/_localization/batches"
  python font_compat.py --game "E:/Game" --charset gb2312 --render
"""
import argparse, io, json, os, re, struct, subprocess, sys, tempfile

GB2312 = None
TEXT_EXTS = (".json", ".jsonl", ".txt", ".csv", ".tsv", ".ks", ".rpy")


def gb2312_chars():
    global GB2312
    if GB2312 is None:
        s = set()
        for b1 in range(0xA1, 0xF8):
            for b2 in range(0xA1, 0xFF):
                try:
                    s.add(bytes([b1, b2]).decode("gb2312"))
                except UnicodeDecodeError:
                    pass
        GB2312 = s
    return GB2312


def _asar_has_tyrano(asar_path):
    try:
        with open(asar_path, "rb") as f:
            _, _, _, str_len = struct.unpack("<IIII", f.read(16))
            hdr = json.loads(f.read(str_len).decode("utf-8"))
        files = hdr.get("files", {})
        return "tyrano" in files or ("data" in files and "system" in files["data"].get("files", {}))
    except Exception:
        return False


def find_engine(game):
    if os.path.exists(os.path.join(game, "www", "js", "rpg_core.js")):
        return "mv", os.path.join(game, "www")
    if os.path.exists(os.path.join(game, "js", "rmmz_core.js")):
        return "mz", game
    # TyranoScript (unpacked at root, unpacked under resources/app, or packed in resources/app.asar)
    for cand in (game, os.path.join(game, "resources", "app")):
        if os.path.exists(os.path.join(cand, "data", "system", "Config.tjs")):
            return "tyrano", cand
    asar = os.path.join(game, "resources", "app.asar")
    if os.path.isfile(asar) and _asar_has_tyrano(asar):
        return "tyrano-asar", asar
    if os.path.exists(os.path.join(game, "game")) and any(
            f.endswith(".rpy") for f in os.listdir(os.path.join(game, "game"))):
        return "renpy", game
    if os.path.isdir(os.path.join(game, "Fonts")):
        return "vxace", game
    return "unknown", game


def parse_gamefont_css(root):
    css = os.path.join(root, "fonts", "gamefont.css")
    if not os.path.exists(css):
        return None, []
    txt = io.open(css, encoding="utf-8-sig", errors="ignore").read()
    urls = re.findall(r'url\(\s*["\']?([^"\')]+)["\']?\s*\)', txt)
    files = []
    for u in urls:
        p = os.path.join(root, "fonts", u)
        files.append(p if os.path.exists(p) else None)
    return css, [f for f in files if f]


def parse_tyrano_fonts(root):
    """Parse TyranoScript font.css (@font-face) and Config.tjs (userFace)."""
    css_p = os.path.join(root, "tyrano", "css", "font.css")
    cfg_p = os.path.join(root, "data", "system", "Config.tjs")
    user_face = None
    if os.path.isfile(cfg_p):
        txt = io.open(cfg_p, encoding="utf-8-sig", errors="ignore").read()
        m = re.search(r"userFace\s*=\s*([^\r\n]+)", txt)
        if m:
            user_face = m.group(1).strip()

    files = []
    if os.path.isfile(css_p):
        txt = io.open(css_p, encoding="utf-8-sig", errors="ignore").read()
        # Strip CSS block comments so commented-out mfrules example is ignored
        clean = re.sub(r"/\*[\s\S]*?\*/", "", txt)
        for u in re.findall(r'url\(\s*["\']?([^"\')?#]+)', clean):
            cand = os.path.normpath(os.path.join(os.path.dirname(css_p), u))
            if os.path.isfile(cand):
                files.append(cand)
    # Also scan data/others for loose font files if font.css didn't link them
    others = os.path.join(root, "data", "others")
    if not files and os.path.isdir(others):
        for fn in os.listdir(others):
            if fn.lower().endswith((".ttf", ".otf", ".woff", ".woff2")):
                files.append(os.path.join(others, fn))
    return css_p if os.path.isfile(css_p) else None, files, user_face


def parse_renpy_font(root):
    for fn in ("gui.rpy", "options.rpy", "screens.rpy"):
        p = os.path.join(root, "game", fn)
        if not os.path.exists(p):
            continue
        for line in io.open(p, encoding="utf-8-sig", errors="ignore"):
            m = re.match(r"\s*define\s+gui\.(?:text_font|name_text_font|interface_text_font)\s*=\s*[\"']([^\"']+)[\"']", line)
            if m:
                f = m.group(1)
                f = f.replace("fonts/", "")
                cand = os.path.join(root, "game", f)
                if os.path.exists(cand):
                    return cand
    return None


def collect_chars(root, extra_paths, include_gb2312=True):
    chars = set(gb2312_chars()) if include_gb2312 else set()
    for base in (os.path.join(root, "www", "data"), os.path.join(root, "data")):
        if not os.path.isdir(base):
            continue
        for fn in os.listdir(base):
            if not fn.endswith(".json"):
                continue
            try:
                txt = io.open(os.path.join(base, fn), encoding="utf-8-sig", errors="ignore").read()
            except Exception:
                continue
            chars.update(txt)
    for p in extra_paths:
        if not p or not os.path.exists(p):
            continue
        if os.path.isdir(p):
            for dp, _, fs in os.walk(p):
                for fn in fs:
                    if fn.lower().endswith(TEXT_EXTS):
                        try:
                            chars.update(io.open(os.path.join(dp, fn), encoding="utf-8-sig", errors="ignore").read())
                        except Exception:
                            pass
        else:
            try:
                chars.update(io.open(p, encoding="utf-8-sig", errors="ignore").read())
            except Exception:
                pass
    chars.update(chr(c) for c in range(0x3041, 0x3097))     # hiragana (skip unassigned 0x3040, 0x3097-3098)
    chars.update(chr(c) for c in range(0x3099, 0x3100))     # katakana & marks
    chars.update(chr(c) for c in range(0x20, 0x7F))
    chars.update(chr(c) for c in range(0x3000, 0x3040))
    return {c for c in chars if c.strip() or c in (" ", "\u3000")}


def check_font(path, chars):
    from fontTools.ttLib import TTFont
    f = TTFont(path, fontNumber=0, lazy=True)
    cmap = f.getBestCmap() or {}
    has_glyf = "glyf" in f
    glyf = f["glyf"] if has_glyf else None
    missing, empty, ok = [], [], 0
    for ch in chars:
        if ch in (" ", "\u3000"):
            continue
        cp = ord(ch)
        g = cmap.get(cp)
        if g is None:
            missing.append(ch)
            continue
        if has_glyf:
            try:
                if glyf[g].numberOfContours == 0:
                    empty.append(ch)
                    continue
            except Exception:
                pass
        ok += 1
    return {"path": path, "glyf": has_glyf, "missing": missing, "empty": empty, "ok": ok,
            "cmap_size": len(cmap), "name": font_name(f)}


def font_name(f):
    try:
        for rec in f["name"].names:
            if rec.nameID == 4:
                return rec.toUnicode()
    except Exception:
        pass
    return "?"


def find_chrome():
    for p in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
              r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
              r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"):
        if os.path.exists(p):
            return p
    return None


def render_check(font_path, chars, limit=300):
    """Render chars with headless Chromium and report which produce zero ink."""
    chrome = find_chrome()
    if not chrome:
        return None
    chars = chars[:limit]
    html = """<!DOCTYPE html><meta charset="utf-8">
<style>@font-face{font-family:TF;src:url("file:///%s");}</style>
<pre id="r">pending</pre><script>
const chars = %s;
const c = document.createElement('canvas'); c.width = 96; c.height = 96;
const x = c.getContext('2d', {willReadFrequently:true});
const blank = [];
for (const ch of chars) {
  x.clearRect(0,0,96,96); x.fillStyle='#000'; x.font='64px TF'; x.textBaseline='top';
  x.fillText(ch, 4, 4);
  const d = x.getImageData(0,0,96,96).data; let ink = 0;
  for (let i=3;i<d.length;i+=4) if (d[i] > 8) ink++;
  if (ink === 0) blank.push(ch);
}
document.getElementById('r').textContent = JSON.stringify(blank);
</script>""" % (font_path.replace("\\", "/").lstrip("/"), json.dumps(chars, ensure_ascii=False))
    with tempfile.TemporaryDirectory() as td:
        hp = os.path.join(td, "t.html")
        io.open(hp, "w", encoding="utf-8").write(html)
        try:
            out = subprocess.run([chrome, "--headless=new", "--disable-gpu",
                                  "--allow-file-access-from-files", "--virtual-time-budget=8000",
                                  "--dump-dom", "file:///" + hp.replace("\\", "/")],
                                 capture_output=True, text=True, timeout=90).stdout
        except Exception as e:
            return {"error": str(e)}
    m = re.search(r'<pre id="r">(.*?)</pre>', out, re.S)
    if not m:
        return {"error": "no output"}
    try:
        return {"blank": json.loads(m.group(1))}
    except Exception:
        return {"error": m.group(1)[:100]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", required=True)
    ap.add_argument("--report")
    ap.add_argument("--charset", default="auto")
    ap.add_argument("--chars", default=None, help="extra text file to include")
    ap.add_argument("--chars-from", action="append", default=[], help="extra file or directory of translated texts to check")
    ap.add_argument("--render", action="store_true", help="confirm blanks with headless Chromium")
    a = ap.parse_args()

    engine, root = find_engine(a.game)
    print("engine:", engine, "root:", root)

    fonts = []
    css = None
    user_face = None
    if engine in ("mv", "mz"):
        css, fonts = parse_gamefont_css(root)
        print("css:", css)
    elif engine == "tyrano":
        css, fonts, user_face = parse_tyrano_fonts(root)
        print("css:", css, "| userFace:", user_face)
    elif engine == "tyrano-asar":
        print("TyranoScript packed in app.asar; use engines/tyranoscript/tools/asar_inspect.py for zero-unpack font inspection.")
        if a.report:
            io.open(a.report, "w", encoding="utf-8").write(
                "# 字体兼容性体检 Font compatibility\n\n- 引擎：`tyrano-asar`（封裝於 `resources/app.asar`）\n"
                "- 建議使用 `engines/tyranoscript/tools/asar_inspect.py` 檢視內嵌字體與 `Config.tjs` `userFace`。\n")
        return
    elif engine == "renpy":
        f = parse_renpy_font(a.game)
        fonts = [f] if f else []
    elif engine == "vxace":
        d = os.path.join(a.game, "Fonts")
        fonts = [os.path.join(d, x) for x in os.listdir(d) if x.lower().endswith((".ttf", ".otf", ".ttc"))]
    else:
        for d in (os.path.join(root, "fonts"), os.path.join(a.game, "fonts")):
            if os.path.isdir(d):
                fonts += [os.path.join(d, x) for x in os.listdir(d) if x.lower().endswith((".ttf", ".otf"))]

    if not fonts:
        msg = "no embedded font file detected (relies on system font fallback)"
        print(msg)
        if engine == "tyrano":
            print("  Tyrano userFace:", user_face)
            print("  建議：用 subset_font.py --preset gb2312-game 建立字體至 data/others/ 並寫入 tyrano/css/font.css 與 Config.tjs。")
            if a.report:
                io.open(a.report, "w", encoding="utf-8").write(
                    f"# 字体兼容性体检 Font compatibility\n\n- 引擎：tyrano\n- 內嵌字體：0 個（依賴系統字體回退）\n"
                    f"- `Config.tjs` userFace：`{user_face}`\n"
                    f"- 建議：開工後以 `subset_font.py --preset gb2312-game --chars-from <譯文目錄>` 製作 0 缺字開源子集字體並掛載。\n")
            return
        sys.exit("no font file detected; inspect the engine manually")

    extra = ([a.chars] if a.chars else []) + list(a.chars_from)
    chars = collect_chars(a.game, extra, include_gb2312=(a.charset != "only-extra"))
    print("target charset:", len(chars))

    lines = ["# 字体兼容性体检 Font compatibility", "",
             "| 项目 | 值 |", "|---|---|",
             "| 引擎 | %s |" % engine,
             "| 字体链 | %s |" % (css or "-"),
             "| 目标字符数 | %d |" % len(chars), ""]
    if user_face:
        lines.insert(6, "| Config.tjs userFace | `%s` |" % user_face)

    for fp in fonts:
        r = check_font(fp, chars)
        print("\nfont:", os.path.basename(fp), "|", r["name"], "| cmap", r["cmap_size"],
              "| glyf", r["glyf"])
        print("  ok %d | missing %d | empty %d" % (r["ok"], len(r["missing"]), len(r["empty"])))
        if r["missing"]:
            print("  missing sample:", "".join(r["missing"][:40]))
        if r["empty"]:
            print("  EMPTY sample  :", "".join(r["empty"][:40]))
        if a.render and r["empty"]:
            rc = render_check(fp, r["empty"])
            if rc and "blank" in rc:
                print("  render-confirmed blanks:", "".join(rc["blank"][:40]))
                r["render_blank"] = rc["blank"]
            else:
                print("  render check skipped/failed:", rc)
        lines += ["## %s (%s)" % (os.path.basename(fp), r["name"]), "",
                  "- cmap: %d, glyf: %s" % (r["cmap_size"], r["glyf"]),
                  "- 正常: %d" % r["ok"],
                  "- 缺码位（会回退系统字体，字重会不一致）: %d %s" % (len(r["missing"]), "".join(r["missing"][:60])),
                  "- 空字形（空白、占一格，必须修）: %d %s" % (len(r["empty"]), "".join(r["empty"][:60])),
                  ""]
        if r["empty"]:
            lines.append("> 结论：**必须换字体或补字**，否则这些字在游戏里是空白。")
            lines.append("")
        elif r["missing"]:
            lines.append("> 提示：存在缺码位（如日系人名「凪」或符号「♡」），建议用 `subset_font.py --preset gb2312-game --chars-from <译文目录>` 重新裁切至 0 缺码。")
            lines.append("")

    if a.report:
        io.open(a.report, "w", encoding="utf-8").write("\n".join(lines))
        print("\nreport ->", a.report)


if __name__ == "__main__":
    main()
