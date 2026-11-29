# T-288 設計：GX10 本機跑日報（D2）與 data 分支（D4）

- 狀態：**設計；Benny 已於 2026-11-29 回覆 6 項決定（§4），實作另開 PR**（T-288 gx10_prompt_v2 第 3 部分）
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
| Telegram | GX10 目前沒有在跑的 Telegram bridge（Hermes 已於 2026-11-28 移除）；依決定 1 通知不用 Telegram |

## 1. D2：GX10 本機跑日報

### 1.1 排程與執行
- user systemd unit `news_feed_digest.service` + `news_feed_digest.timer`：`OnCalendar=*-*-* 06:00:00 Asia/Taipei`、`Persistent=true`（決定 4）。
- 執行內容：在 GX10 上的 news_feed 工作目錄（專用 clone，例如 `~/srv/news_feed`）
  1. `git fetch` 並 checkout `main`（取程式）；
  2. `python -m src.main`（uv venv，不裝到系統）。`src.main` 自己抓 RSS，不依賴 fetch_raw 的 `feed_raw.json`，所以不用等 06:23 那一輪；
  3. 用 news_feed 專用 GitHub App（§1.8）把產出（§2.1）推到 `data` 分支。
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
- 輸入變長時 prefill 會增加，保守估 15～25 分鐘；06:00 開始，約 06:25 前完成，07:37 的 GitHub 備援之前有充分餘裕。實作後第一週記錄實際耗時。

### 1.4 對 vLLM 其他服務的影響
- 同時使用 vLLM 的：OpenBot qwen-researcher（每 3 分鐘心跳）、premarket 報告相關流程、互動使用。
- 06:00～06:30 是低用量時段；3 併發時 vLLM 會把請求和心跳一起排批次，心跳延遲預估增加數秒（推論，未實測）。
- 保護：摘要請求逾時 60 秒；整段 vLLM 錯誤率超過 20% 就整批改走雲端提供者鏈，不硬撐。

### 1.5 PTT／Dcard 改在 GX10 收集
- PTT：GX10 是辦公室網路（台灣 IP），`tools/collect_ptt.py` 直接跑；在日報前 05:40 跑一次。
- Dcard：**已正式停用**，見 §1.9。GX10 只收集 PTT。
- Mac 的 launchd（`com.benny.social-sync.plist`）等 GX10 收集穩定一週後，由 Benny 在 Mac 上停用；本設計不動 Mac。

### 1.6 GitHub Actions 保留為備援
- `daily_digest.yml` cron 改為 **`37 23 * * *`（07:37 台北）**（決定 4）：GX10 06:00 開始、預估 06:25 前完成，07:37 才檢查，避免 GX10 還沒跑完備援就重跑一次。
- 第一個 step：讀 `data` 分支的 `docs/run_summary.json`，`run_date` 是今天（台北）就印 `GX10 already published` 並結束（不呼叫摘要 API）。
- 只有 GX10 沒跑出來時，GitHub 才會跑完整流程（含雲端摘要）。
- 取代已關閉的 PR #6（cron `37 21` + 07:15 guard）：GX10 本機跑之後，不需要再從 GX10 觸發 GitHub。

### 1.7 失敗通知（決定 1）
- 用 news_feed 專用 GitHub App（§1.8）在 `yopitek/news_feed` 開 issue，label `digest-alert`；作者是 App（bot），Watch 這個 repo 的 Benny 會收到 GitHub email。做法同 oracle_bot（ADR 0002）。
- 觸發：GX10 執行失敗；或 08:00 時 data 分支 `docs/run_summary.json` 的 `run_date` 仍不是今天（GitHub 07:37 備援也沒跑出來）。
- 去重：`<種類>-<日期>`，同一天同一種最多一張。
- 內容：日期、失敗步驟、`run_summary.json` 的 status；不含 log 原文、token、IP。
- **第一次實測**：用假狀態開 1 張 `[news_feed] 通知測試` issue，要 Benny 回報確實收到 email 才算完成。

### 1.8 news_feed 專用 GitHub App（決定 3；建立和放私鑰由 Benny 做）
權限（Repository permissions，其他全部 No access）：
| 權限 | 等級 | 用途 |
|---|---|---|
| Contents | Read and write | 推 `data` 分支 |
| Issues | Read and write | 失敗通知 issue |
| Metadata | Read-only（自動附帶） | — |

建立步驟：
1. GitHub → Settings → Developer settings → GitHub Apps → **New GitHub App**。
2. GitHub App name：`yopitek-news-feed-bot`（被占用就加尾碼）；Homepage URL：`https://github.com/yopitek/news_feed`。
3. Webhook：**取消勾選 Active**。
4. Repository permissions：照上表；Where can this GitHub App be installed：**Only on this account** → Create GitHub App。
5. 記下設定頁上方的 **App ID**；頁面下方 **Generate a private key**，下載 `.pem`。
6. 左側 **Install App** → Install → **Only select repositories** → 只勾 `news_feed`；安裝後網址最後一串數字是 **Installation ID**。
7. 在 GX10 放私鑰（root 不需要；日報是 user unit，用 yopitek 帳號讀）：
   `install -d -m 700 ~/.config/news_feed_bot`、`install -m 600 <下載的.pem> ~/.config/news_feed_bot/app.pem`，再刪掉下載的那份。
8. 把 App ID、Installation ID 告訴 GX10 Claude Code（不是機密），寫進 `~/.config/news_feed_bot/app.env`（600）。
9. `yopitek/news_feed` 的 Watch 設成 **All Activity**（才收得到 bot 開的 issue email）。
- token 取得沿用 oracle_bot 的 `lib_ghapp.sh` 做法（openssl 簽 JWT → installation token，只放在變數，不寫檔、不寫 log）。

### 1.9 Dcard 已停用（決定 5，2026-11-29）
在 GX10（辦公室網路）只測看板 `tech_job`，每次請求間隔至少 5 秒，共 4 次請求；不登入、不帶 cookie、不用付費代理或驗證碼服務。實測檔只留在 GX10 本機，不進 repo。

| 方法 | 做法 | 結果 | 耗時 | 記憶體峰值 |
|---|---|---|---|---|
| M1 | `requests` GET `https://www.dcard.tw/service/api/v2/forums/tech_job/posts?popular=true&limit=30`（Accept: application/json，Referer: dcard.tw） | 403，Cloudflare 驗證頁 | 0.03 秒 | 32 MB |
| M1 | 同上，改 `/_api/` 路徑 | 403 | 0.02 秒 | 32 MB |
| M2 | `curl_cffi`（`impersonate="chrome"`）打 M1 網址 | 403，Cloudflare 驗證頁 | 0.02 秒 | 34 MB |
| M3 | Patchright 1.64 + 本機 Brave，xvfb 非 headless，開 `https://www.dcard.tw/f/tech_job`，攔截 `_api` 回應並檢查 `__NEXT_DATA__` | 403，頁面停在「Just a moment...」；沒有 `_api` 回應、沒有 `__NEXT_DATA__` | 13.7 秒 | 約 390 MB（最大單一行程） |

- 結論：Cloudflare 對 GX10 的程式請求和自動化瀏覽器都擋，換方法也一樣（參考 `linhinet7451/dcard-analysis-tool` 的結論：主因是 IP 信譽與 Cloudflare 驗證，不是請求寫法）。費用要維持 $0，所以不用付費代理。
- 影響：`data/dcard_latest.json` 停在 2026-10-30；PR A 的新鮮度判斷讓 Dcard 分頁在網頁上隱藏（超過 7 天），健康報表把它列為 expired。程式裡的 Dcard 收集器和分頁程式碼先保留不刪，之後要恢復時另開票。

#### Mac 上只停用 Dcard 的步驟（Benny 在 Mac 上操作；GX10 不動 Mac）
`tools/daily_social_sync.sh` 目前會依序跑 PTT 和 Dcard，沒有單獨關掉 Dcard 的開關。做法分兩段：

1. **實作 PR 會加的開關**：`daily_social_sync.sh` 支援環境變數 `SOCIAL_SYNC_SKIP_DCARD=1`，設定時不呼叫 `collect_dcard.py`（不開 Brave），log 寫 `collect_dcard.py skipped (SOCIAL_SYNC_SKIP_DCARD=1)`，也不算失敗；PTT 照常收集、推送。
2. **該 PR 合併後，Benny 在 Mac 上：**
   1. `cd ~/Project/news_feed && git pull`
   2. 編輯 `~/Library/LaunchAgents/com.benny.social-sync.plist`，在 `<dict>` 裡加：
      ```xml
      <key>EnvironmentVariables</key>
      <dict>
          <key>SOCIAL_SYNC_SKIP_DCARD</key>
          <string>1</string>
      </dict>
      ```
   3. 重新載入：`launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.benny.social-sync.plist`，再 `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.benny.social-sync.plist`
   4. 立刻跑一次確認：`launchctl kickstart -k gui/$(id -u)/com.benny.social-sync`，然後 `tail -n 5 ~/Project/news_feed/logs/social_sync.log`，應看到 `collect_ptt.py ok` 和 `collect_dcard.py skipped`。
- 在那之前不需要做任何事：`collect_dcard.py` 失敗時會保留舊檔、PTT 照常推送，只是每天 07:30 會開一次 Brave、job 以 exit 1 結束。
- 之後 PTT 搬到 GX10 收集（§1.5）並穩定一週後，Mac 的 job 整個停用：`launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.benny.social-sync.plist`（plist 檔留著不刪）。

## 2. D4：data 分支

### 2.1 移過去的檔案
| 現在（main） | data 分支（同路徑） |
|---|---|
| `index.html` | `index.html` |
| `docs/index.html`、`docs/*.json`（`articles_data.json`、`feed_raw.json`、`feed_health.json`、`run_summary.json`、`source_health.json`） | 同路徑 |
| `data/ptt_latest.json`、`data/dcard_latest.json` | 同路徑 |

- **路徑完全不變**，所以 Pages 網址不變：Muse 讀的 `.../news_feed/docs/feed_raw.json` 和 `news_feed_kick.sh` 都不用改網址。
- 注意：Pages 會把選定的資料夾當網站根目錄。要讓 `.../news_feed/docs/feed_raw.json` 不變，Pages 要選 data 分支的 **`/ (root)`**；如果選 `/docs`，網址會變成 `.../news_feed/feed_raw.json`，Muse 和 news_feed_kick 都要改（見 §2.2）。
- `docs/STEP*.md` 等設計文件留在 main（不是生成資料）。
- data 分支是 orphan 分支，只放生成檔；每次更新一個 commit（`data: <來源> <時間>`）。

### 2.2 GitHub Pages 怎麼改（決定 2；由 Benny 在 repo 設定裡改）
**Settings → Pages → Build and deployment → Source: Deploy from a branch → Branch: `data`，資料夾 `/ (root)` → Save**。
- 選 `/ (root)` 網址才會和現在完全一樣（現在是 main 的 root）。
- 若改選 `/docs`：`docs/` 底下的檔案會變成網站根目錄，`.../news_feed/docs/feed_raw.json` → `.../news_feed/feed_raw.json`，`index.html` 也要搬進 `docs/`；Muse T-271、`news_feed_kick.sh` 的網址都要同步改。除非有其他理由，建議用 `/ (root)`。
- 不採用 `actions/deploy-pages`（多一個 workflow、Actions 分鐘數）。
- 回滾：同一頁改回 `main`、`/ (root)`。

### 2.3 要同步修改的地方
| 檔案 | 改法 |
|---|---|
| `fetch_raw.yml` | 產出後 checkout `data` 分支，複製 `docs/feed_raw.json`、`docs/feed_health.json` 再 commit/push 到 `data`（雙寫期間也推 main） |
| `daily_digest.yml` | 備援流程把 `docs/*`、`index.html` 推到 `data`；開頭的「今天已發布」檢查讀 `data` 分支 |
| `sync-to-blog.yml` | `actions/checkout` 加 `ref: data`，從 data 分支複製；觸發改為 `push: branches: [data]`（決定 2），保留 `workflow_dispatch`；移除 `workflow_run`（GX10 推 data 時就同步，不再等 GitHub 日報） |
| `tools/daily_social_sync.sh`（Mac） | 改推 `data` 分支；或在 GX10 接手收集後停用（§1.5） |
| GX10 `~/bin/news_feed_kick.sh` | 網址不變，不用改；只在選項 B 改變路徑時才需調整 |
| `src/main.py`、`src/export_raw.py` | 輸出位置不變（`output/`、`docs/`），由發布步驟決定推到哪個分支 |
| `README.md` | 說明 main 只放程式、data 放生成資料、Pages 來源 |

### 2.4 遷移順序與回滾
1. **建立 data 分支**：以 main 現在的生成檔為初始內容（不改 Pages）。
2. **雙寫一週**（決定 6）：fetch_raw、daily（GitHub 備援）、GX10 日報、social sync 同時推 main 和 data。每天比對兩邊 `docs/feed_raw.json` 的 `generated_at` 與 `run_summary.json` 的 `run_date` 是否一致。
3. **切 Pages**：Benny 把 Pages 來源改成 `data`（§2.2 選項 A）。確認 Muse T-271 當天讀到今天的資料、`news_feed_kick.log` 正常。
4. **停寫 main**：再觀察 2～3 天，移除各流程推 main 的步驟；main 上的舊生成檔改名 `_prev_<時間>`（不刪）或留著但不再更新。
- **回滾**：任一天出問題 → Pages 改回 `main`（雙寫期間 main 一直是最新的）；停寫 main 之後要回滾，先把各流程推 main 的步驟加回，再改 Pages。

## 3. 實作切片（同意後）
1. `LocalVLLMSummarizer` + 測試（CI 上不啟用）。
2. data 分支發布腳本（`tools/publish_data.sh`）+ 測試（暫存 bare repo）。
3. GX10 timer 範本與安裝說明（user unit，不用 sudo）。
4. workflows：daily 備援檢查、fetch_raw 雙寫、sync-to-blog 改讀 data。
5. 雙寫一週 → Benny 切 Pages → 停寫 main。

## 4. Benny 的決定（2026-11-29）
| # | 決定 | 本文件對應 |
|---|---|---|
| 1 | 通知用 GitHub App 開 issue；第一次實測要確認收到 email；不用 Telegram | §1.7 |
| 2 | Pages 改成 data 分支，網址不變；sync-to-blog 的觸發改成 data 分支；切換由 Benny 做 | §2.2、§2.3 |
| 3 | 另建只裝在 news_feed 的 App（Contents、Issues 讀寫）；建 App 和放私鑰由 Benny 做 | §1.8 |
| 4 | GX10 06:00 開始；GitHub 備援 07:37（`37 23 * * *`） | §1.1、§1.6 |
| 5 | Dcard：M3 也 403 就正式停用（PR A 的過期隱藏照常）→ **M3 實測 403，已停用** | §1.5、§1.9 |
| 6 | 雙寫一週 | §2.4 |

### 已確認
- Pages 資料夾用 data 分支的 `/ (root)`，網址維持 `.../news_feed/docs/feed_raw.json`（Benny 2026-11-29 確認）；Muse T-271 與 `news_feed_kick.sh` 不用改。
