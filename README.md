# taipower-direct-datacenter

GitHub 同步備援抓取（datacenter 接手，2026-12-23 研一所交辦）。
與三台專責爬蟲、NAS bridge 並行抓公開資料，哪邊出事另一邊還在。
舊 repo（8858gp-create／stablepower1-source 的 taipower-direct）
資料已備份回 Box，新 repo 驗證跑通對帳後舊 repo 才退場。

**2026-12-23 依董事長指示改版**：不整包沿用舊程式，只保留
25 檔清單、民國年檔名規則與分頻概念，抓取邏輯乾淨重寫；
路線分工定案為 **service.taipower.com.tw 直連、
www.taipower.com.tw 瀏覽器模擬（Playwright headless）**；
同日董事長再指示 www 改多方法並行嘗試（模擬器、直連、
curl_cffi、替代主機名、http 明文都放下去跑，見下）
（直連已被 CloudFront 按 IP 擋，
舊兩 repo data/ 絕大多數為 0 位元組空檔，真正有內容的
只有 service 的 region_power／region_flow）。

## 設計

- **一個 public repo，兩支 workflow**（清單見 SOURCES.md，
  清單表在 `scripts/sources.py`）：
  - `service-direct`：直連抓 service 開放資料（目前
    region_power always、region_flow daily 兩檔），
    以 `group` 輸入分組（always／daily／all）。
  - `www-browser`：www 23 檔多方法並行嘗試（2026-12-23
    董事長指示：模擬器、直連、其他方法都放下去跑），以
    `group` 輸入分組（always 即時 6 檔／hourly 前日曲線
    3 檔／daily 月報入口頁 8 檔／weekly 年度檔 6 檔／all）。
    每檔依序嘗試直到成功：①瀏覽器模擬真實導航（Playwright，
    失敗退回頁面內 fetch）②requests 直連 ③curl_cffi
    impersonate Chrome（TLS 指紋模擬，未安裝跳過記錄）
    ④替代主機名同路徑直連（taipower.com.tw 無 www、
    service.taipower.com.tw）⑤http:// 明文同路徑直連
    （轉址記錄最終 URL）。不用 Cloudflare Worker、不用
    proxy、不用密鑰；403 照實記錄。manifest entry 記成功
    `method`、`http_status` 與 `attempts`（每種方法的狀態／
    錯誤摘要），月報頁拿到頁面才抓 PDF（PDF 同走多方法）。
    整輪耗時寫入 manifest／心跳 `total_duration_secs`
    （保留 `browser_duration_secs` 同值相容），always 組
    先驗證耗時是否穩定 5 分鐘內，再決定觸發頻率。
  - service＋月報組完整來源清單待研一所補，見 SERVICE_GROUP.md。
- **落點 commit 回 repo**（2026-12-23 董事長定案：Box 為個人
  免費、沒有 Box 權杖，不走直上 Box）：抓完寫 repo 內
  `data/<key>/`，workflow 以 github-actions[bot] commit+push 回
  main（有變更才 commit；push 撞版 rebase 重試一次），
  **datacenter 再定時把 repo 新資料同步到 Box
  `datacenter-github/`**。公開資料、無密鑰，commit 無暴露問題；
  代價是 repo 會隨資料長大（舊 repo 即此作法）。
- **manifest／心跳覆寫最新**：每輪寫
  `manifest/latest-<kind>-<group>.json`（逐項結果）與
  `heartbeat/<kind>-<group>.json`（成功／失敗數、失敗清單、
  耗時、www 組另含 `browser_duration_secs`），不逐輪新增檔案，
  每輪 commit 的 git 歷史即完整歷史；檔名帶 group，
  always／daily 等分組互不覆蓋。每日缺格盤點涵蓋此腿。
- **逐項容錯**：每支來源獨立抓取，單項逾時／403／格式異常
  只記錄、續抓其他項；成功項照常 commit 不等失敗項；失敗清單
  寫入 manifest 與心跳，下一輪同分組自動重試。抓取全失敗也
  exit 0，結果看心跳，不寄失敗通知信。
- **commit／push 失敗**：job 失敗，本輪 `data/`、`manifest/`、
  `heartbeat/` 存 Actions artifact 保留 3 天備查，供人工搬回，
  避免本輪資料遺失；正常路徑不存 artifact。

## Secrets

無。抓取與 commit 都不需 Actions Secrets（commit 用 workflow
內建 `GITHUB_TOKEN`，permissions `contents: write`）；沒有
Box 權杖。唯一權杖是 cron-job.org 觸發用的 fine-grained
token，只存 cron-job.org、不進程式碼（見下）。

## 排程（cron-job.org 觸發，不用 GitHub 內建 schedule）

在 GitHub 生 fine-grained token（只選本 repo、Actions Read and write），
存 cron-job.org、不進程式碼。兩條路線排程錯開：

| cron job | 排程（Asia/Taipei） | URL | Body |
|---|---|---|---|
| service-direct-always | 待定（比照即時檔頻率） | `https://api.github.com/repos/tridatacenter-coder/taipower-direct-datacenter/actions/workflows/service-direct.yml/dispatches` | `{"ref":"main","inputs":{"group":"always"}}` |
| service-direct-daily | 每天一次 | 同上 | `{"ref":"main","inputs":{"group":"daily"}}` |
| www-browser-always | 先驗證單輪耗時穩定 5 分鐘內再定 | `.../actions/workflows/www-browser.yml/dispatches` | `{"ref":"main","inputs":{"group":"always"}}` |
| www-browser-hourly | 每小時（00 點那輪不設） | 同上 | `{"ref":"main","inputs":{"group":"hourly"}}` |
| www-browser-daily | 每天一次 | 同上 | `{"ref":"main","inputs":{"group":"daily"}}` |
| www-browser-weekly | 每週一次 | 同上 | `{"ref":"main","inputs":{"group":"weekly"}}` |

Headers：`Accept: application/vnd.github+json`、
`Authorization: Bearer <fine-grained token>`。
