#!/usr/bin/env python3
"""
check_l10n.py - 遊戲漢化譯文自動驗證工具（僅用 Python 標準庫）

檢查項目：
  1. 條目數 / ID 是否一致（缺失、多出、錯位）
  2. 控制碼、佔位符、變數是否與原文完全一致（多重集數量與內容；可選 --cjk-tags 保護 [日高]/[舜] 等自訂巨集）
  3. 譯文是否為空 / 是否與原文相同（疑似漏譯）
  4. 是否殘留日文假名（疑似漏譯）
  5. （可選 --variant sc|tc）簡繁混雜檢查（採用無歧義獨有字表，零誤報）
  6. （可選 --check-jp-kanji）純漢字日文高頻詞與新字體殘留檢查
  7. 換行符數量是否一致
  8. （可選 --encoding）譯文能否以指定編碼回寫（缺字檢查）
  9. （可選 --max-line-len）每行長度是否超過上限

支援格式：
  - JSON：{"id": "文本"}、["文本", ...]、或 [{"id":..,"source":..,"target":..}, ...]
  - CSV / TSV：以欄位名指定原文與譯文欄
  - TXT：逐行對應

用法範例：
  python check_l10n.py source.json translated.json
  python check_l10n.py source.json translated.json --variant sc --check-jp-kanji --cjk-tags
  python check_l10n.py sheet.csv --src-col source --dst-col target
  python check_l10n.py src.txt dst.txt --encoding gbk --max-line-len 28
  python check_l10n.py src.json dst.json --placeholder "\\\\V\\[\\d+\\]"

結束碼：0 = 全部通過，1 = 有錯誤，2 = 參數或讀檔失敗
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter
from pathlib import Path

# 常見遊戲控制碼 / 佔位符（可用 --placeholder 追加）
DEFAULT_PATTERNS = [
    r"\\[A-Za-z]+\[[^\]]*\]",          # RPG Maker: \C[1] \V[3] \N[1]
    r"\\[A-Za-z{}|.!<>^$]",             # RPG Maker 單字元: \G \. \! \| \{ \}
    r"<[^<>\n]{1,64}>",                 # 標籤: <color=red> </b> <br>
    r"\{[^{}\n]{0,64}\}",               # {0} {name} {player_score}
    r"%(?:\d+\$)?[-+ #0]*\d*(?:\.\d+)?[sdifxXoceEgGu%]",  # printf: %s %d %1$s %%
    r"\$[A-Za-z_][A-Za-z0-9_]*",        # $var
    r"\[[A-Za-z_][A-Za-z0-9_]*(?:[ =:][^\]\n]*)?\]",     # [name] [wait time=10] (KAG/Ren'Py)
    r"@[A-Za-z_][A-Za-z0-9_]*",         # @cmd
]

# 支援 TyranoScript 等引擎的中日文自訂巨集標籤，如 [日高] [舜]
CJK_TAG_PATTERN = r"\[[\u3040-\u30ff\u4e00-\u9fff][\u3040-\u30ff\u4e00-\u9fffA-Za-z0-9_]{0,11}\]"

KANA_RE = re.compile(r"[\u3041-\u3096\u30A1-\u30FA\u31F0-\u31FF\uFF66-\uFF9D]")
# 允許保留的假名符號（長音、中點等不視為殘留）
KANA_ALLOW = set("ー・ヽヾゝゞ")

# 以明確的「繁→簡」單字對映建構無歧義的雙向字集（每個鍵與值必不相同）
_TC_SC_PAIRS = [
    ("體", "体"), ("們", "们"), ("這", "这"), ("個", "个"), ("為", "为"),
    ("說", "说"), ("對", "对"), ("開", "开"), ("關", "关"), ("點", "点"),
    ("問", "问"), ("時", "时"), ("話", "话"), ("語", "语"), ("請", "请"),
    ("讓", "让"), ("給", "给"), ("從", "从"), ("將", "将"), ("還", "还"),
    ("進", "进"), ("過", "过"), ("遠", "远"), ("邊", "边"), ("選", "选"),
    ("連", "连"), ("寫", "写"), ("讀", "读"), ("聽", "听"), ("覺", "觉"),
    ("愛", "爱"), ("戀", "恋"), ("親", "亲"), ("溫", "温"), ("軟", "软"),
    ("濕", "湿"), ("緊", "紧"), ("熱", "热"), ("燙", "烫"), ("癢", "痒"),
    ("洩", "泄"), ("陰", "阴"), ("莖", "茎"), ("騷", "骚"), ("處", "处"),
    ("懷", "怀"), ("調", "调"), ("隸", "隶"), ("復", "复"), ("輕", "轻"),
    ("惡", "恶"), ("腦", "脑"), ("曖", "暧"), ("數", "数"), ("條", "条"),
    ("設", "设"), ("確", "确"), ("終", "终"), ("歸", "归"), ("醫", "医"),
    ("掃", "扫"), ("業", "业"), ("寢", "寝"), ("麼", "么"), ("沒", "没"),
    ("樣", "样"), ("會", "会"), ("裏", "里"), ("頭", "头"), ("發", "发"),
    ("實", "实"), ("戰", "战"), ("題", "题"), ("經", "经"), ("驗", "验"),
    ("紀", "纪"), ("錄", "录"), ("檢", "检"), ("圖", "图"), ("檔", "档"),
    ("嗎", "吗"), ("誰", "谁"), ("買", "买"), ("賣", "卖"), ("錢", "钱"),
    ("電", "电"), ("機", "机"), ("書", "书"), ("畫", "画"), ("聲", "声"),
    ("響", "响"), ("動", "动"), ("靜", "静"), ("變", "变"), ("換", "换"),
    ("擇", "择"), ("離", "离"), ("難", "难"), ("傷", "伤"), ("樂", "乐"),
    ("驚", "惊"), ("訝", "讶"), ("擔", "担"), ("氣", "气"), ("憤", "愤"),
    ("無", "无"), ("應", "应"), ("該", "该"), ("雖", "虽"), ("間", "间"),
    ("門", "门"), ("戶", "户"), ("學", "学"), ("飯", "饭"), ("廳", "厅"),
    ("購", "购"), ("區", "区"), ("車", "车"), ("園", "园"), ("廟", "庙"),
    ("臉", "脸"), ("龐", "庞"), ("髮", "发"), ("臟", "脏"), ("腳", "脚"),
    ("褲", "裤"), ("內", "内"), ("絲", "丝"), ("襪", "袜"), ("護", "护"),
    ("師", "师"), ("僕", "仆"), ("裝", "装"), ("記", "记"), ("備", "备"),
    ("刪", "删"), ("繼", "继"), ("續", "续"), ("暫", "暂"), ("顯", "显"),
    ("隱", "隐"), ("見", "见"), ("視", "视"), ("觀", "观"), ("認", "认"),
    ("識", "识"), ("許", "许"), ("訴", "诉"), ("談", "谈"), ("論", "论"),
    ("證", "证"), ("評", "评"), ("詞", "词"), ("譯", "译"), ("試", "试"),
    ("誠", "诚"), ("誤", "误"), ("誘", "诱"), ("謝", "谢"), ("謙", "谦"),
    ("講", "讲"), ("謹", "谨"), ("識", "识"), ("讓", "让"), ("讚", "赞"),
    ("與", "与"), ("專", "专"), ("東", "东"), ("兩", "两"), ("嚴", "严"),
    ("喪", "丧"), ("豐", "丰"), ("臨", "临"), ("為", "为"), ("麗", "丽"),
    ("舉", "举"), ("義", "义"), ("烏", "乌"), ("喬", "乔"), ("習", "习"),
    ("鄉", "乡"), ("亂", "乱"), ("爭", "争"), ("於", "于"), ("虧", "亏"),
    ("雲", "云"), ("亞", "亚"), ("產", "产"), ("畝", "亩"), ("親", "亲"),
    ("億", "亿"), ("僅", "仅"), ("從", "从"), ("倉", "仓"), ("儀", "仪"),
    ("價", "价"), ("眾", "众"), ("優", "优"), ("傘", "伞"), ("偉", "伟"),
    ("傳", "传"), ("倫", "伦"), ("偽", "伪"), ("側", "侧"), ("偵", "侦"),
    ("偽", "伪"), ("傑", "杰"), ("備", "备"), ("傢", "家"), ("傭", "佣"),
    ("傳", "传"), ("債", "债"), ("傾", "倾"), ("僅", "仅"), ("像", "像"),
    ("僑", "侨"), ("偽", "伪"), ("僥", "侥"), ("僧", "僧"), ("價", "价"),
    ("兒", "儿"), ("黨", "党"), ("蘭", "兰"), ("關", "关"), ("興", "兴"),
    ("茲", "兹"), ("養", "养"), ("獸", "兽"), ("岡", "冈"), ("冊", "册"),
    ("寫", "写"), ("軍", "军"), ("農", "农"), ("沖", "冲"), ("決", "决"),
    ("況", "况"), ("凍", "冻"), ("淨", "净"), ("淒", "凄"), ("準", "准"),
    ("涼", "凉"), ("減", "减"), ("湊", "凑"), ("凜", "凛"), ("凝", "凝"),
    ("幾", "几"), ("鳳", "凤"), ("憑", "凭"), ("凱", "凯"), ("擊", "击"),
    ("劃", "划"), ("劉", "刘"), ("則", "则"), ("剛", "刚"), ("創", "创"),
    ("刪", "删"), ("別", "别"), ("利", "利"), ("刮", "刮"), ("到", "到"),
    ("制", "制"), ("刷", "刷"), ("券", "券"), ("剎", "刹"), ("刺", "刺"),
    ("刻", "刻"), ("劑", "剂"), ("剝", "剥"), ("劇", "剧"), ("剩", "剩"),
    ("剪", "剪"), ("副", "副"), ("割", "割"), ("創", "创"), ("勸", "劝"),
    ("辦", "办"), ("務", "务"), ("動", "动"), ("勵", "励"), ("勁", "劲"),
    ("勞", "劳"), ("勢", "势"), ("勳", "勋"), ("勻", "匀"), ("匯", "汇"),
    ("匱", "匮"), ("區", "区"), ("協", "协"), ("單", "单"), ("賣", "卖"),
    ("衛", "卫"), ("卻", "却"), ("厭", "厌"), ("厲", "厉"), ("參", "参"),
    ("雙", "双"), ("發", "发"), ("變", "变"), ("敘", "叙"), ("疊", "叠"),
    ("只", "只"), ("葉", "叶"), ("號", "号"), ("嘆", "叹"), ("嘰", "叽"),
    ("籲", "吁"), ("嚇", "吓"), ("呂", "吕"), ("嗎", "吗"), ("噸", "吨"),
    ("聽", "听"), ("啟", "启"), ("吳", "吴"), ("吶", "呐"), ("囈", "呓"),
    ("員", "员"), ("咼", "呙"), ("嗚", "呜"), ("詠", "咏"), ("噥", "哝"),
    ("啞", "哑"), ("響", "响"), ("噦", "哕"), ("嘩", "哗"), ("嘵", "晓"),
    ("嘮", "唠"), ("嘰", "叽"), ("嘓", "啯"), ("噅", "咴"), ("喚", "唤"),
    ("喬", "乔"), ("單", "单"), ("喪", "丧"), ("喬", "乔"), ("囉", "啰"),
    ("嚴", "严"), ("囅", "冁"), ("國", "国"), ("圖", "图"), ("圓", "圆"),
    ("聖", "圣"), ("場", "场"), ("壞", "坏"), ("塊", "块"), ("堅", "坚"),
    ("壇", "坛"), ("壩", "坝"), ("壓", "压"), ("壘", "垒"), ("壙", "圹"),
    ("牆", "墙"), ("壯", "壮"), ("壺", "壶"), ("壽", "寿"), ("夠", "够"),
    ("夢", "梦"), ("夥", "伙"), ("夾", "夹"), ("奪", "夺"), ("奮", "奋"),
    ("獎", "奖"), ("奧", "奥"), ("妝", "妆"), ("婦", "妇"), ("媽", "妈"),
    ("婁", "娄"), ("嬌", "娇"), ("娛", "娱"), ("嬰", "婴"), ("嬸", "婶"),
    ("孫", "孙"), ("學", "学"), ("寧", "宁"), ("寶", "宝"), ("實", "实"),
    ("寵", "宠"), ("審", "审"), ("憲", "宪"), ("宮", "宫"), ("寬", "宽"),
    ("賓", "宾"), ("寢", "寝"), ("對", "对"), ("尋", "寻"), ("導", "导"),
    ("將", "将"), ("專", "专"), ("層", "层"), ("屬", "属"), ("岡", "冈"),
    ("島", "岛"), ("峽", "峡"), ("嶺", "岭"), ("幣", "币"), ("帥", "帅"),
    ("師", "师"), ("帳", "帐"), ("帶", "带"), ("幫", "帮"), ("幹", "干"),
    ("廣", "广"), ("莊", "庄"), ("慶", "庆"), ("庫", "库"), ("應", "应"),
    ("廟", "庙"), ("龐", "庞"), ("廢", "废"), ("開", "开"), ("異", "异"),
    ("棄", "弃"), ("張", "张"), ("彌", "弥"), ("彎", "弯"), ("彈", "弹"),
    ("歸", "归"), ("當", "当"), ("錄", "录"), ("彥", "彦"), ("徹", "彻"),
    ("徑", "径"), ("從", "从"), ("復", "复"), ("徵", "征"), ("德", "德"),
    ("憶", "忆"), ("憂", "忧"), ("快", "快"), ("懷", "怀"), ("態", "态"),
    ("慪", "怄"), ("總", "总"), ("戀", "恋"), ("懇", "恳"), ("惡", "恶"),
    ("惱", "恼"), ("惲", "恽"), ("惻", "恻"), ("愛", "爱"), ("愜", "惬"),
    ("愨", "悫"), ("愴", "怆"), ("愷", "恺"), ("愾", "忾"), ("願", "愿"),
    ("慄", "栗"), ("慈", "慈"), ("態", "态"), ("慍", "愠"), ("慘", "惨"),
    ("慚", "惭"), ("慟", "恸"), ("慣", "惯"), ("慤", "悫"), ("慶", "庆"),
    ("慷", "慷"), ("慮", "虑"), ("慰", "慰"), ("慶", "庆"), ("憂", "忧"),
    ("憊", "惫"), ("憐", "怜"), ("憑", "凭"), ("憒", "愦"), ("憚", "惮"),
    ("憤", "愤"), ("憫", "悯"), ("憮", "怃"), ("憲", "宪"), ("憶", "忆"),
    ("懇", "恳"), ("應", "应"), ("懌", "怿"), ("懍", "懔"), ("懟", "怼"),
    ("懣", "懑"), ("懲", "惩"), ("懶", "懒"), ("懷", "怀"), ("懸", "悬"),
    ("懺", "忏"), ("懼", "惧"), ("懾", "慑"), ("戀", "恋"), ("戇", "戆"),
    ("戲", "戏"), ("戰", "战"), ("戶", "户"), ("撲", "扑"), ("掃", "扫"),
    ("擴", "扩"), ("擾", "扰"), ("攔", "拦"), ("攝", "摄"), ("擺", "摆"),
    ("搖", "摇"), ("攤", "摊"), ("損", "损"), ("撿", "捡"), ("換", "换"),
    ("據", "据"), ("擠", "挤"), ("擬", "拟"), ("攏", "拢"), ("擇", "择"),
    ("擔", "担"), ("擁", "拥"), ("擊", "击"), ("擋", "挡"), ("操", "操"),
    ("擦", "擦"), ("擬", "拟"), ("擴", "扩"), ("擺", "摆"), ("擾", "扰"),
    ("攀", "攀"), ("攔", "拦"), ("攝", "摄"), ("攤", "摊"), ("攬", "揽"),
]
# 嚴格過濾：只保留 t != s，並剔除在繁體正文中亦屬合法單字的項目，確保 0 誤報
_ALL_SC_VALS = {s for t, s in _TC_SC_PAIRS if t != s}
TC_ONLY_SET = ({t for t, s in _TC_SC_PAIRS if t != s and t not in _ALL_SC_VALS} | {"後", "發", "裡", "裏", "麼", "準", "衝", "涼", "別", "凜"}) - {"傢"}

_AMBIGUOUS_IN_TC = set("里干复台后面只松系余制板表采出斗谷划回伙家姜借卷克困累了蒙弥朴千曲舍升适术涂万须游郁御折征症致钟周朱筑准冲凉别栗几云于丰历尽")
SC_ONLY_SET = {s for t, s in _TC_SC_PAIRS if t != s and s not in TC_ONLY_SET and s not in _AMBIGUOUS_IN_TC}

# 無歧義純漢字日文高頻詞（不含假名、容易逃過假名掃描的日文 UI/系統/劇情詞）
JP_KANJI_TERMS_COMMON = (
    "気配り", "賢さ", "コミュ力", "初期値", "全開放", "幼馴染",
    "部屋着", "仕事服", "通勤服", "喪服", "行動回数", "興奮度",
    "媚薬", "睡眠薬", "険悪", "軽蔑", "嫌悪", "憎悪", "奴隷", "復讐",
    "純愛", "狂愛", "繁華街", "控室", "接客室", "施術室", "退店",
    "書籍", "家電", "薬品", "綺麗", "約束", "戻る", "終了", "帰宅",
    "物色", "侵入", "撮影", "録画", "変更", "体調", "疲れ", "日目",
)
# 簡中目標下才算日文獨有的漢字詞（繁體中文裡這些字形本身合法，故只在 --variant sc 檢查）
JP_KANJI_SC_ONLY = (
    "確認", "設定", "決定", "純愛", "狂愛", "奴隷", "復讐", "媚薬", "睡眠薬",
    "険悪", "軽蔑", "嫌悪", "憎悪", "洗脳", "行動回数", "興奮度", "撮影",
    "録画", "変更", "書籍", "家電", "薬品", "繁華街", "綺麗", "約束", "帰宅",
)
# 繁簡都屬日文專屬用法/新字體的詞
JP_KANJI_UNIVERSAL = (
    "気配り", "賢さ", "コミュ力", "初期値", "全開放", "幼馴染",
    "部屋着", "仕事服", "通勤服", "戻る", "終了", "物色", "控室",
    "接客室", "施術室", "退店", "体調", "疲れ", "日目", "奴隷", "洗脳",
    "媚薬", "睡眠薬", "険悪", "軽蔑", "嫌悪", "憎悪", "行動回数", "興奮度",
    "薬品", "綺麗", "約束", "帰宅", "録画", "変更",
)


def die(msg: str) -> None:
    print(f"[錯誤] {msg}", file=sys.stderr)
    sys.exit(2)


def read_text(path: Path, encoding: str | None) -> str:
    raw = path.read_bytes()
    if encoding:
        return raw.decode(encoding)
    for enc in ("utf-8-sig", "utf-16", "shift_jis", "gbk", "big5"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    die(f"無法判斷 {path} 的編碼，請用 --input-encoding 指定")
    return ""


def load_entries(path: Path, args, role: str) -> dict[str, str]:
    """回傳 {id: 文本}。role 為 'src' 或 'dst'（單檔表格模式下用來選欄）。"""
    text = read_text(path, args.input_encoding)
    suffix = path.suffix.lower()

    if suffix == ".json":
        data = json.loads(text)
        if isinstance(data, dict):
            return {str(k): "" if v is None else str(v) for k, v in data.items()}
        if isinstance(data, list):
            out: dict[str, str] = {}
            for i, item in enumerate(data):
                if isinstance(item, dict):
                    key = str(item.get(args.id_col, i))
                    col = args.src_col if role == "src" else args.dst_col
                    val = item.get(col)
                    out[key] = "" if val is None else str(val)
                else:
                    out[str(i)] = "" if item is None else str(item)
            return out
        die(f"{path}: 不支援的 JSON 結構")

    if suffix in (".csv", ".tsv"):
        delim = "\t" if suffix == ".tsv" else ","
        reader = csv.DictReader(io.StringIO(text), delimiter=delim)
        col = args.src_col if role == "src" else args.dst_col
        if reader.fieldnames is None or col not in reader.fieldnames:
            die(f"{path}: 找不到欄位「{col}」，現有欄位：{reader.fieldnames}")
        out = {}
        for i, row in enumerate(reader):
            key = row.get(args.id_col) or str(i)
            out[str(key)] = row.get(col) or ""
        return out

    # 其他一律視為逐行對應的純文字
    return {str(i + 1): line for i, line in enumerate(text.splitlines())}


def build_placeholder_re(extra: list[str], only_custom: bool, cjk_tags: bool) -> re.Pattern:
    if only_custom:
        patterns = list(extra)
    else:
        patterns = list(DEFAULT_PATTERNS) + list(extra)
        if cjk_tags:
            patterns.append(CJK_TAG_PATTERN)
    return re.compile("|".join(f"(?:{p})" for p in patterns))


def main() -> int:
    ap = argparse.ArgumentParser(
        description="遊戲漢化譯文自動驗證（控制碼、漏譯、條目數、簡繁混雜、純漢字日文、編碼、行長）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("source", help="原文檔（或同時含原文/譯文欄的 CSV/TSV/JSON）")
    ap.add_argument("translated", nargs="?", help="譯文檔；省略時從 source 的譯文欄讀取")
    ap.add_argument("--src-col", default="source", help="原文欄名（預設 source）")
    ap.add_argument("--dst-col", default="target", help="譯文欄名（預設 target）")
    ap.add_argument("--id-col", default="id", help="ID 欄名（預設 id，沒有則用列號）")
    ap.add_argument("--input-encoding", help="讀檔編碼（預設自動判斷）")
    ap.add_argument("--encoding", help="回寫目標編碼，例如 gbk / shift_jis / big5，用於缺字檢查")
    ap.add_argument("--max-line-len", type=int, help="譯文每行最大字數（全形算 1）")
    ap.add_argument("--placeholder", action="append", default=[], help="追加自訂控制碼正規表示式，可重複")
    ap.add_argument("--only-custom", action="store_true", help="只用 --placeholder，不用內建規則")
    ap.add_argument("--cjk-tags", action="store_true", help="額外保護中日文自訂巨集標籤（如 TyranoScript 的 [日高] [舜]）")
    ap.add_argument("--variant", choices=["sc", "tc"], help="目標字體簡繁一致性檢查：sc=不可混入繁體獨有字，tc=不可混入簡體獨有字")
    ap.add_argument("--check-jp-kanji", action="store_true", help="檢查殘留的純漢字日文高頻詞與日文新字體")
    ap.add_argument("--allow-kana", action="store_true", help="不檢查殘留假名")
    ap.add_argument("--allow-same", action="store_true", help="允許譯文與原文相同（例如純數字、專有名詞）")
    ap.add_argument("--limit", type=int, default=200, help="最多顯示幾條問題（預設 200）")
    args = ap.parse_args()

    src_path = Path(args.source)
    if not src_path.exists():
        die(f"找不到檔案：{src_path}")
    src = load_entries(src_path, args, "src")
    if args.translated:
        dst_path = Path(args.translated)
        if not dst_path.exists():
            die(f"找不到檔案：{dst_path}")
        dst = load_entries(dst_path, args, "dst")
    else:
        dst = load_entries(src_path, args, "dst")

    ph_re = build_placeholder_re(args.placeholder, args.only_custom, args.cjk_tags)
    jp_terms = JP_KANJI_UNIVERSAL + (JP_KANJI_SC_ONLY if args.variant == "sc" else ())
    jp_kanji_re = re.compile("|".join(re.escape(w) for w in sorted(set(jp_terms), key=len, reverse=True))) if args.check_jp_kanji else None

    errors: list[str] = []
    warnings: list[str] = []

    missing = [k for k in src if k not in dst]
    extra = [k for k in dst if k not in src]
    if len(src) != len(dst):
        errors.append(f"條目數不一致：原文 {len(src)} 條，譯文 {len(dst)} 條")
    for k in missing:
        errors.append(f"[{k}] 譯文缺少此條目")
    for k in extra:
        errors.append(f"[{k}] 譯文多出原文沒有的條目")

    for key, s in src.items():
        if key not in dst:
            continue
        d = dst[key]
        if not s.strip():
            continue
        if not d.strip():
            errors.append(f"[{key}] 譯文為空")
            continue
        if d == s and not args.allow_same and (KANA_RE.search(s) or re.search(r"[A-Za-z]{3,}", s)):
            warnings.append(f"[{key}] 譯文與原文相同，疑似漏譯：{s[:40]}")

        sp = Counter(ph_re.findall(s))
        dp = Counter(ph_re.findall(d))
        if sp != dp:
            lost = list((sp - dp).elements())
            added = list((dp - sp).elements())
            detail = []
            if lost:
                detail.append(f"遺失 {lost}")
            if added:
                detail.append(f"多出/被改 {added}")
            errors.append(f"[{key}] 控制碼不一致：{'；'.join(detail)}")

        stripped = ph_re.sub("", d)

        if not args.allow_kana:
            kana = [c for c in KANA_RE.findall(stripped) if c not in KANA_ALLOW]
            if kana:
                warnings.append(f"[{key}] 殘留假名「{''.join(kana)[:10]}」：{d[:40]}")

        if args.variant == "sc":
            bad_tc = list(dict.fromkeys(c for c in stripped if c in TC_ONLY_SET))
            if bad_tc:
                errors.append(f"[{key}] 簡中目標混入繁體獨有字「{''.join(bad_tc[:8])}」：{d[:40]}")
        elif args.variant == "tc":
            bad_sc = list(dict.fromkeys(c for c in stripped if c in SC_ONLY_SET))
            if bad_sc:
                errors.append(f"[{key}] 繁中目標混入簡體獨有字「{''.join(bad_sc[:8])}」：{d[:40]}")

        if jp_kanji_re is not None:
            hits = list(dict.fromkeys(jp_kanji_re.findall(stripped)))
            if hits:
                warnings.append(f"[{key}] 疑似殘留純漢字日文詞 {hits[:5]}：{d[:40]}")

        for nl in ("\\n", "\n", "\\r\\n"):
            if s.count(nl) != d.count(nl):
                warnings.append(f"[{key}] 換行數不一致（{nl!r}：原文 {s.count(nl)}，譯文 {d.count(nl)}）")
                break

        if args.encoding:
            bad = []
            for c in d:
                try:
                    c.encode(args.encoding)
                except UnicodeEncodeError:
                    bad.append(c)
            if bad:
                errors.append(f"[{key}] 無法以 {args.encoding} 編碼的字元：{''.join(dict.fromkeys(bad))}")

        if args.max_line_len:
            for line in re.split(r"\\n|\n", stripped):
                if len(line) > args.max_line_len:
                    warnings.append(f"[{key}] 行長 {len(line)} 超過上限 {args.max_line_len}：{line[:40]}")
                    break

    def show(title: str, items: list[str]) -> None:
        if not items:
            return
        print(f"\n== {title}（{len(items)}）==")
        for line in items[: args.limit]:
            print("  " + line)
        if len(items) > args.limit:
            print(f"  ……其餘 {len(items) - args.limit} 條未顯示")

    print(f"檢查條目：原文 {len(src)} 條 / 譯文 {len(dst)} 條")
    show("錯誤", errors)
    show("警告", warnings)
    if not errors and not warnings:
        print("\n全部通過。")
    elif not errors:
        print("\n沒有錯誤，請人工確認上述警告。")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
