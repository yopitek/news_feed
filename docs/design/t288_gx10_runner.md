# T-288 設計：GX10 本機跑日報（D2）與 data 分支（D4）

- 狀態：**設計，等 Benny 同意後才實作**（T-288 gx10_prompt_v2 第 3 部分）
- 作者：GX10 Claude Code，2026-11-29
- 依據：`news_suggestions.md`（sha256 3aa39e4a…07ed）P0-1、P1-6、P3-3；Benny 決定 D2（日報改在 GX10 跑）、D4（生成資料移到 data 分支）

## 0. 現況（2026-11-29 實測）

| 項目 | 現況 |
|---|---|
| 日報 | GitHub Actions `daily_digest.yml`，cron `0 0 * * *`（08:00 台北），近 20 天實際 12:01～15:57 才上線；11-28 一次 1,088 秒、246 篇 |
| 原始資料 | `fetch_raw.yml` 一天 3 次（02:23／04:43／06:23），加 GX10 `news_feed_kick.timer`（05:30、06:30）補跑 |
| 社群快照 | Mac `tools/daily_social_sync.sh`（launchd 07:30）推 `data/ptt_latest.json`、`data/dcard_latest.json`；Dcard 自 10/30 起沒更新 |
| Pages | legacy 模式，來源 `main` 分支根目錄（`gh api repos/yopitek/news_feed/pages` → `build_type: legacy, source: main /`） |
| main 的寫入者 | digest、fetch_raw×3、Mac social sync，每天約 5 個 bot commit，fetch_raw 需要「push 重試 4 次」 |
| 下游讀者 | **Muse T-271** 讀 `https://yopitek.github.io/news_feed/docs/feed_raw.json`；GX10 `~/bin/news_feed_kick.sh` 讀同一個網址；`sync-to-blog.yml` 在日報完成後把 `index.html`、`docs/*`、`output/*` 複製到 personal_blogv1 |
| Telegram | **GX10 目前沒有在跑的 Telegram bridge**：Hermes 已於 2026-11-28 移除，`~/Project/telegram-llm-bot` 沒有服務在跑 |

## 1. D2：GX10 本機跑日報

### 1.1 排程與執行
- user systemd unit `news_feed_digest.service` + `news_feed_digest.timer`：`OnCalendar=*-*-* 06:30:00 Asia/Taipei`、`Persistent=true`。
- 執行內容：在 GX10 上的 news_feed 工作目錄（專用 clone，例如 `~/srv/news_feed`）
  1. `git fetch` 並 checkout `main`（取程式）；
  2. 先等 06:23 的 fetch_raw 跑完（讀 data 分支的 `docs/feed_raw.json`，`generated_at` 是今天才繼續；最多等 20 分鐘，逾時用最新一份並在 run_summary 標註）；
  3. `python -m src.main`（uv venv，不裝到系統）；
  4. 把產出（見 §2.1）推到 `data` 分支（GitHub App 或 deploy key，見 §4 決定 3）。
- 用 `flock` 防止同時跑兩次；同一天成功後寫 `~/.local/state/news_feed_digest/done-<日期>`，同日不再跑。

### 1.2 摘要：先用本機 vLLM
- 新增 `LocalVLLMSummarizer(BaseSummarizer)`，排在 `get_summarizer_chain()` 第一位，只在設定 `LOCAL_LLM_BASE_URL` 時啟用（CI 沒有這個變數，行為不變）：
  - `LOCAL_LLM_BASE_URL=http://127.0.0.1:8000/v1`、`LOCAL_LLM_MODEL=qwen3.8-flash-next`、`LOCAL_LLM_API_KEY` 從 GX10 環境變數讀（不進 repo）。
  - 請求加 `chat_template_kwargs: {"enable_thinking": false}`，避免思考模式把 `max_tokens` 用完。
- 失敗（逾時、HTTP 錯誤、空回應）就照現有 `FallbackSummarizer` 依序退回 NVIDIA → Zeabur → Gemini → SiliconFlow → DeepSeek。
- 併發：最多 3 個請求同時送（`LOCAL_LLM_CONCURRENCY=3`），保留 vLLM 的空間給其他服務。

### 1.3 耗時估算（實測 + 推論）
2026-11-29 上午在 GX10 實測 `qwen3.8-flash-next`（thinking 關閉、`max_tokens` 800、200 字摘要）：

| 情況 | 實測 |
|---|---|
| 1 篇，循序 | 3.5 秒，71 tokens |
| 4 篇同時 | 牆鐘 9.2 秒（每篇 6.6～9.2 秒），83～115 tokens |

- 實測樣本是 `feed_raw.json` 的短描述（平均 45 字），**實際文章輸入較長**，所以下面是下限估計。
- 246 篇：循序約 14 分鐘；3 併發約 10 分鐘（推論：每批 3 篇約 7～9 秒 × 82 批）。現在 GitHub 上是 18 分鐘。
- 輸入變長時 prefill 會增加，保守估 15～25 分鐘；06:30 開始，07:00 前完成仍有餘裕。實作後第一週記錄實際耗時。

### 1.4 對 vLLM 其他服務的影響
- 同時使用 vLLM 的：OpenBot qwen-researcher（每 3 分鐘心跳）、premarket 報告相關流程、互動使用。
- 06:30～07:00 是低用量時段；3 併發時 vLLM 會把請求和心跳一起排批次，心跳延遲預估增加數秒（推論，未實測）。
- 保護：摘要請求逾時 60 秒；整段 vLLM 錯誤率超過 20% 就整批改走雲端提供者鏈，不硬撐。

### 1.5 PTT／Dcard 改在 GX10 收集
- PTT：GX10 是辦公室網路（台灣 IP），`tools/collect_ptt.py` 直接跑；在日報前 06:10 跑一次。
- Dcard：視 T-288 第 2 部分實測結果。2026-11-29 實測 M1（requests，`service/api/v2` 與 `_api`）、M2（curl_cffi chrome）在 GX10 都是 403；M3（Patchright）結果待補。沒有可用方法前，Dcard 分頁維持 PR A 的「過期隱藏」。
- Mac 的 launchd（`com.benny.social-sync.plist`）等 GX10 收集穩定一週後，由 Benny 在 Mac 上停用；本設計不動 Mac。

### 1.6 GitHub Actions 保留為備援
- `daily_digest.yml` cron 改為 `37 22 * * *`（06:37 台北）。
- 第一個 step：讀 `data` 分支的 `docs/run_summary.json`，`run_date` 是今天（台北）就印 `GX10 already published` 並結束（不呼叫摘要 API）。
- 只有 GX10 沒跑出來時，GitHub 才會跑完整流程（含雲端摘要）。
- 取代已關閉的 PR #6（cron `37 21` + 07:15 guard）：GX10 本機跑之後，不需要再從 GX10 觸發 GitHub。

### 1.7 失敗通知
- prompt 指定「GX10 現有的 Telegram bridge」，但目前沒有在跑的 bridge（§0）。替代方案見 §4 決定 1。
- 通知內容：日期、失敗步驟、`run_summary.json` 的狀態欄；不含 log 原文、token。
- 觸發：GX10 執行失敗；或 08:00 時 data 分支的 `run_date` 仍不是今天（GitHub 備援也沒跑出來）。

## 2. D4：data 分支

### 2.1 移過去的檔案
| 現在（main） | data 分支（同路徑） |
|---|---|
| `index.html` | `index.html` |
| `docs/index.html`、`docs/*.json`（`articles_data.json`、`feed_raw.json`、`feed_health.json`、`run_summary.json`、`source_health.json`） | 同路徑 |
| `data/ptt_latest.json`、`data/dcard_latest.json` | 同路徑 |

- **路徑完全不變**，所以 Pages 網址不變：Muse 讀的 `.../news_feed/docs/feed_raw.json` 和 `news_feed_kick.sh` 都不用改網址。
- `docs/STEP*.md` 等設計文件留在 main（不是生成資料）。
- data 分支是 orphan 分支，只放生成檔；每次更新一個 commit（`data: <來源> <時間>`）。

### 2.2 GitHub Pages 怎麼改（由 Benny 在 repo 設定裡改）
選項 A（建議）：**Settings → Pages → Build and deployment → Source: Deploy from a branch → Branch: `data`、資料夾 `/ (root)` → Save**。
- 優點：不用新增 workflow；路徑與現在相同。
- 回滾：同一頁改回 `main` / `(root)`。

選項 B：`actions/deploy-pages`（Source 改成 GitHub Actions），新增 `pages.yml` 在 data 分支更新時部署。
- 優點：可以只部署需要的檔案。缺點：多一個 workflow、Actions 分鐘數。

### 2.3 要同步修改的地方
| 檔案 | 改法 |
|---|---|
| `fetch_raw.yml` | 產出後 checkout `data` 分支，複製 `docs/feed_raw.json`、`docs/feed_health.json` 再 commit/push 到 `data`（雙寫期間也推 main） |
| `daily_digest.yml` | 備援流程把 `docs/*`、`index.html` 推到 `data`；開頭的「今天已發布」檢查讀 `data` 分支 |
| `sync-to-blog.yml` | `actions/checkout` 加 `ref: data`，從 data 分支複製；觸發條件除了 `workflow_run` 再加 `push: branches: [data]`（GX10 推送時也同步） |
| `tools/daily_social_sync.sh`（Mac） | 改推 `data` 分支；或在 GX10 接手收集後停用（§1.5） |
| GX10 `~/bin/news_feed_kick.sh` | 網址不變，不用改；只在選項 B 改變路徑時才需調整 |
| `src/main.py`、`src/export_raw.py` | 輸出位置不變（`output/`、`docs/`），由發布步驟決定推到哪個分支 |
| `README.md` | 說明 main 只放程式、data 放生成資料、Pages 來源 |

### 2.4 遷移順序與回滾
1. **建立 data 分支**：以 main 現在的生成檔為初始內容（不改 Pages）。
2. **雙寫一週**：fetch_raw、daily（GitHub 備援）、GX10 日報、social sync 同時推 main 和 data。每天比對兩邊 `docs/feed_raw.json` 的 `generated_at` 與 `run_summary.json` 的 `run_date` 是否一致。
3. **切 Pages**：Benny 把 Pages 來源改成 `data`（§2.2 選項 A）。確認 Muse T-271 當天讀到今天的資料、`news_feed_kick.log` 正常。
4. **停寫 main**：再觀察 2～3 天，移除各流程推 main 的步驟；main 上的舊生成檔改名 `_prev_<時間>`（不刪）或留著但不再更新。
- **回滾**：任一天出問題 → Pages 改回 `main`（雙寫期間 main 一直是最新的）；停寫 main 之後要回滾，先把各流程推 main 的步驟加回，再改 Pages。

## 3. 實作切片（同意後）
1. `LocalVLLMSummarizer` + 測試（CI 上不啟用）。
2. data 分支發布腳本（`tools/publish_data.sh`）+ 測試（暫存 bare repo）。
3. GX10 timer 範本與安裝說明（user unit，不用 sudo）。
4. workflows：daily 備援檢查、fetch_raw 雙寫、sync-to-blog 改讀 data。
5. 雙寫一週 → Benny 切 Pages → 停寫 main。

## 4. 要 Benny 決定的事
1. **失敗通知管道**：GX10 目前沒有 Telegram bridge。選項：(a) 重新啟用 `telegram-llm-bot` 或另建一個只發通知的 bot（需要新的 bot token，放 GX10 `.env`）；(b) 比照 oracle_bot，用 GitHub App 在 news_feed 開 issue（GitHub 會寄 email）；(c) 發到 OpenBot 頻道。建議 (b)，已有現成做法、不需新 token 類型。
2. **Pages 改法**：§2.2 選項 A（建議）或 B。
3. **GX10 推 data 分支的身分**：(a) 新的 GitHub App（只裝在 news_feed，Contents 寫入）；(b) 現有 yopitek gh 登入（範圍較大）；(c) deploy key（只限此 repo，但不能開 issue）。建議 (a)，可和決定 1 的 (b) 共用。
4. **06:30 是否合適**：要等 06:23 的 fetch_raw；若想更早上線，可把 fetch_raw 第 3 次提前或改在 GX10 本機抓。
5. **Dcard**：視第 2 部分 M3 結果決定是否在 GX10 收集，或正式停用 Dcard 分頁。
6. **雙寫期間長度**：預設一週。
