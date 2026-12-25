# 引擎層：TyranoScript / TyranoBuilder（含 Electron `app.asar`）

> 本文是 `game-localization-zh` 的**引擎專用手法**，不是獨立 skill。
> 主 skill 的規矩照舊：§0.0 模式、§0.1 四查、§0.0.1 開工簡報、§0.2 進度協議、§3 譯文準則、§4.1 自動驗證。
> 這裡只回答一件事：**TyranoScript / TyranoBuilder 作品的封裝、文本、圖片、字體、存檔怎麼安全勘查與回寫**，以及 Tyrano 特有的坑。

## 怎麼認出 TyranoScript / TyranoBuilder

- **未封裝版**：根目錄有 `index.html`、`tyrano/`、`data/system/Config.tjs`、`data/scenario/*.ks`。
- **Electron 封裝版**（DLsite 同人最常見）：根目錄有 `<Game>.exe`、`resources/app.asar`（常達 1–10 GB）與 `<ProjectID>_sf.sav` / `<ProjectID>_tyrano_data.sav`。
- 判據：`data/system/Config.tjs` 或 `app.asar` header 索引內含 `tyrano/` 與 `data/scenario/*.ks`。

---

## 0. 開局勘查：超大 `app.asar` 零解包四查

**不要為了做四查就先解包 8 GB 的 `app.asar`！**
ASAR 檔案開頭直接存放完整 JSON 目錄與 byte offset，用 `asar_inspect.py` 只需 1–2 秒即可讀完檔案樹、`.ks` 總字數、`Config.tjs` 字體設定與全圖片目錄：

```bash
E=<skill目錄>/engines/tyranoscript/tools

# 1) 零解包勘查（支援直接讀 app.asar 或已解包的 resources/app/）
python $E/asar_inspect.py --game "<遊戲根目錄>"

# 2) 全目錄圖片盤點（直接掃全部圖檔，偵測空佔位圖與 MD5 重複圖）
python $E/img_scan_all.py --game "<遊戲根目錄>" --out "<遊戲>/_localization/images.csv"

# 3) 存檔格式與 1:1 往返驗證
python $E/sav_tool.py --game "<遊戲根目錄>" --verify
```

確認四查與【開工簡報】、使用者回覆「啟動」後，再解包並備份：

```bash
# 乾跑確認檔案數與總位元組
python $E/asar_unpack.py --game "<遊戲根目錄>"
# 實際解包至 resources/app/，驗證 100% 一致後將 app.asar 改名為 app.asar.bak-orig
python $E/asar_unpack.py --game "<遊戲根目錄>" --apply
```

**為什麼解包到 `resources/app/` 而不重打包 `app.asar`？**
- Electron 在 `resources/app.asar` 不存在時會自動直接載入 `resources/app/`。
- 省去每次修改後重打包數 GB 媒體（GIF/MP3/PNG）的時間，方便迭代校對與實機巡檢。
- **100% 可回滾**：刪掉 `resources/app/` 並將 `app.asar.bak-orig` 改回 `app.asar` 即完全還原。

---

## 1. 文本槽位與 Tyrano 專屬紅線

### 該翻的檔案（白名單）

| 路徑 | 內容 | 備註 |
|---|---|---|
| `data/scenario/**/*.ks` | 劇情對話、旁白、選項 `[glink text=...]`、動態繪字 `[ptext text=...]`、`#說話者` | 排除 `_preview.ks`、`a_Debugroom.ks`、`a_taikenban.ks`、`testMessagePlus/` |
| `tyrano/lang.js` | 系統提示（返回標題、退出確認、空存檔槽提示 `not_saved`、報錯訊息） | `not_saved` 必須與 `.sav` 遷移字串一致 |
| `tyrano/html/*.html` | 選單／存檔／讀檔／回溯介面（若含可見日文文字） | 忽略 `//` 與 `<!-- -->` 註解 |
| `data/others/plugin/**/*.csv` | 資料表（若遊戲運行期讀入顯示） | 注意保留 UTF-8 BOM（若原檔有） |

### 不該翻的檔案（避雷）

- `data/others/plugin/**/*.builder.js`（如 `waapi.builder.js`、`tb_save_img.builder.js`）：是 **TyranoBuilder 編輯器介面說明**，運行期玩家看不到，翻譯只是浪費 token 還可能破壞插件註冊。
- `[chara_new name="..." jname="..."]` 的 `name`：是內部圖層 ID（如 `kyara_nagi`、`para_yuuki_rank`），嚴禁改動。

### 兩條 Tyrano 專屬紅線

1. **自訂姓名巨集（`[macro name="..."]`）**：
   - Tyrano 常見用 `[macro name="日高"][emb exp="f.familyname"][endmacro]`、`[macro name="舜"][emb exp="f.name"][endmacro]` 在對話裡輸出玩家自訂名字（`[舜]「綺麗だな」[p]`）。
   - `[日高]`、`[舜]` 必須原樣保留為控制標籤，不得改成普通文字！驗收時在 `check_l10n.py` 加上 `--cjk-tags` 做多重集核對。
2. **語音綁定標籤（`[voconfig]` + `#角色名`）**：
   - Tyrano 的自動配音用 `[voconfig name="凪" vostorage="nagi/nagi_{number}.mp3"]` 對應劇情裡的 `#凪`。
   - **若改動 `#角色名` 卻未同步改 `voconfig` 的 `name`，該角色全語音會直接靜音！**（若原名本身為簡繁通用漢字如 `凪/凛子/蕾`，保留原 `#` 標籤最安全；若必須改譯名如 `#アリス` → `#爱丽丝`，必須連同所有 `[voconfig name="..."]` 一併替換。）

---

## 2. 圖片全量盤點：TyranoBuilder 的四大藏圖區

**千萬不要只掃 `data/image/`！** TyranoBuilder 專案的 UI 圖片通常分散在四個目錄：

| 目錄 | 常見藏匿的可譯 UI 圖 |
|---|---|
| `data/image/` 與 `data/image/H/` | 標題按鈕、移動地點條、回想結局按鈕、上百張 H 互動操作按鈕 |
| `data/fgimage/default/` | 道具卡片、商店總覽頁、確認遮罩、地圖建築地標、行動輪盤、服裝按鈕、條件便條、**整屏 SNS 聊天截圖** |
| `data/fgimage/chara/<數字ID>/` | 頂部能力值 HUD、日曆、狀態／張力表、行動次數、關係評價氣泡、行動方塊按鈕 |
| `data/bgimage/` | 個人檔案／說明畫面背景（如 `back_puro_*.png` 上手寫的通關條件筆記本） |

圖片重繪前必做三件事（`img_scan_all.py` 已自動輸出欄位）：
1. **空白透明佔位過濾（`nz_alpha == 0`）**：Tyrano 專案常留有全透明佔位 PNG（例如未啟用的評價氣泡），別誤判成黑底漏字，原樣複製即可。
2. **MD5 重複資源去重**：同組 UI 圖（如 `UI_kankeisei_01..04.png`）常同時存於 `fgimage/default/` 和 `fgimage/chara/183/`；去重後只重繪一次再同步複製，杜絕跨組字號/排版不一。
3. **先鎖詞表與統一字體再派發圖片子代理**：
   - 把所有圖片上的短詞與評價檔位（例如 `大好き` 定案「最喜欢」還是「超喜欢」）先寫進 `glossary.md` 的「UI 評價等級 / 按鈕短詞表」；
   - 先用 `subset_font.py --preset gb2312-game --chars-from <譯文與圖片詞表>` 產出 0 缺字的統一字體，再給所有圖片子代理共用，避免 `凪`、`♡` 等字元在各組各自回退不同系統字體。
4. **整屏密字圖原圖驗收**：寬度 > 600px 且含大量對話氣泡／說明文字的圖（SNS、商店頁、筆記本），不可只看縮圖拼版，必須單獨 `read_file` 原圖確認無缺字豆腐塊、無溢出。

---

## 3. 字體安裝（0 內嵌字體常見情況）

許多 TyranoScript 作品 `app.asar` 內 **0 個內嵌字體**，僅靠 `data/system/Config.tjs` 的 `userFace` 吃 Windows 系統字體回退（導致中文字重忽粗忽細）。

標準處理三步：
1. 譯完文本後，用 `scripts/subset_font.py` 從開源字體（如 `NotoSansSC-VF.ttf`，SIL OFL 1.1）裁出涵蓋 GB2312 ＋ 日系人名／符號 ＋ **本遊戲全部譯文字元** 的靜態子集：
   ```bash
   python <skill目錄>/scripts/subset_font.py \
       --font "<開源字體路徑>" \
       --out "<遊戲>/resources/app/data/others/NotoSansSC-game.ttf" \
       --preset gb2312-game --instantiate-wght 400 \
       --chars-from "<遊戲>/_localization/batches"
   # 確認缺碼=0、空字形=0
   python <skill目錄>/scripts/subset_font.py \
       --font "<遊戲>/resources/app/data/others/NotoSansSC-game.ttf" \
       --preset none --chars-from "<遊戲>/_localization/batches" --check-only
   ```
2. 在 `resources/app/tyrano/css/font.css` 頂部加入 `@font-face`：
   ```css
   @font-face {
       font-family: "NotoSansSCGame";
       src: url("../../data/others/NotoSansSC-game.ttf") format("truetype");
       font-weight: normal; font-style: normal;
   }
   ```
3. 將 `NotoSansSCGame` 加到 `data/system/Config.tjs` 的 `;userFace=` 最前面，並同步更新 `tyrano/tyrano.css` 裡的 `font-family`。

---

## 4. 存檔格式（`*.sav`）與遷移

- 位置：通常在遊戲根目錄（`<ProjectID>_sf.sav`、`<ProjectID>_tyrano_data.sav`、`<ProjectID>_tyrano_quick_save.sav`）。
- 編碼：**ECMAScript 舊式 `escape(JSON.stringify(obj))`**（保留 ASCII 集合 `A-Za-z0-9@*_+-./`，`<256` 編成 `%XX`，`>=256` 編成 `%uXXXX`）。
  - ⚠️ **不是 `encodeURIComponent`**！用 Python `urllib.parse.quote` 會把 `/` 編成 `%2F`、把 `%uXXXX` 雙重編碼，導致 1:1 往返失敗。請直接用 `tools/sav_tool.py`。
- 遷移步驟：
  ```bash
  # 1) 驗證 1:1 往返與檢視存檔內日文字串
  python $E/sav_tool.py --game "<遊戲根目錄>" --verify
  # 2) 乾跑遷移空槽預設標題（對齊 tyrano/lang.js 的 not_saved）
  python $E/sav_tool.py --game "<遊戲根目錄>" --migrate-empty "尚无已保存的数据"
  # 3) 備份（.bak-zh-1）並套用
  python $E/sav_tool.py --game "<遊戲根目錄>" --migrate-empty "尚无已保存的数据" --apply
  ```
- 務必保留 JSON 內的 `"hash"` 欄位不動，避免觸發存檔校驗警告。

---

## 5. 目錄內既有外掛機翻（MTool 等）處置

DLsite 同人包常附帶 `MTool挂载翻译.txt`、`翻译文件.json`、`与工具一同启动.bat`：
- **先抽檢品質**：MTool 遇 `[emb]`／`[舜]` 等內聯標籤常會硬切字串導致語意錯亂（如把 `[舜]ちゃん` 翻成「小○酱」）。
- **交付必提醒**：內嵌漢化完成後，提醒使用者**直接雙擊原版 `<Game>.exe` 啟動，不要再走 `与工具一同启动.bat`**，以免舊外掛覆蓋漢化文本。

---

## 6. TyranoScript 實戰坑清單

| # | 現象 | 根因 | 正確解法 |
|---|---|---|---|
| 1 | 為了四查先解包 8 GB `app.asar`，浪費時間又占空間 | 沒直接讀 ASAR header 偏移量 | 用 `asar_inspect.py` 零解包秒級勘查，等使用者說「啟動」再 `asar_unpack.py --apply` |
| 2 | 圖片只查 `data/image/`，實機進遊戲卻滿屏日文 UI | TyranoBuilder 把道具/商店/SNS/HUD/檔案圖分別塞進 `fgimage/default`、`fgimage/chara`、`bgimage` | 用 `img_scan_all.py` 掃描全部圖檔目錄，依關鍵字與尺寸全量排查 |
| 3 | 角色完全沒聲音了 | 翻譯時改了 `#角色名`，沒同步改 `[voconfig name="..."]` | 先查 `voconfig`；能保留原漢字名就保留，要改就 `#` 與 `voconfig` 同步替換 |
| 4 | 對話裡主角名變亂碼或空白 | 把 `[日高]`、`[舜]` 當一般中文方括號翻掉或刪掉 | 檢查 `name.ks` 裡的 `[macro name=...]`，用 `check_l10n.py --cjk-tags` 保護 |
| 5 | 存檔往返驗證失敗（`/` 變 `%2F`、`%u` 變 `%25u`） | 誤用 `encodeURIComponent` / `urllib.parse.quote` | 使用 `sav_tool.py` 的精確 ECMAScript `escape()` / `unescape()` |
| 6 | 內附 `NotoSansSC-game.otf` 漏掉女主角名「凪」與上千個「♡」 | GB2312 字集不含日文國字與心形符號 | 譯完後以 `subset_font.py --preset gb2312-game --chars-from ...` 產出 0 缺字字體 |
| 7 | 平行圖片子代理翻出不同譯名（「超喜欢」vs「最喜欢」）或重複圖樣式不一 | 開工前未鎖 UI 評價詞表、未做 MD5 重複圖去重 | 先把圖片詞彙全鎖入 `glossary.md`，用 `img_scan_all.py` 的 `duplicate_of` 同步重複圖 |
| 8 | 把空白透明佔位圖誤判成「黑底漏字」 | `komyu_s_*.png` 等未啟用槽位是全透明空 PNG | 檢查 `nz_alpha == 0` 自動標記為透明佔位並原樣保留 |
| 9 | 翻譯了一堆 `*.builder.js` 導致浪費 token 甚至報錯 | `*.builder.js` 是 TyranoBuilder 開發介面文字，非玩家畫面 | 抽文本時明確排除 `*.builder.js` 與 `_preview.ks`／`a_Debugroom.ks` |
| 10 | 漢化完成後玩家回報「怎麼還是機翻？」 | 玩家繼續點了目錄裡原本的 `与工具一同启动.bat`（MTool） | 交付時明寫「直接啟動 `<Game>.exe`，勿用外掛啟動腳本」 |
