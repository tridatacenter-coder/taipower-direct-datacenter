# taipower-direct-datacenter

GitHub 同步備援抓取（datacenter 接手，2026-12-23 研一所交辦）。
與三台專責爬蟲、NAS bridge 並行抓公開資料，哪邊出事另一邊還在。
舊 repo（8858gp-create／stablepower1-source 的 taipower-direct）
資料已備份回 Box，新 repo 驗證跑通對帳後舊 repo 才退場。

**2026-12-23 依董事長指示改版**：不整包沿用舊程式，只保留
25 檔清單、民國年檔名規則與分頻概念，抓取邏輯乾淨重寫；
路線分工定案為 **service.taipower.com.tw 直連、
www.taipower.com.tw 瀏覽器模擬（Playwright headless），
www 不再直連探測**（直連已被 CloudFront 按 IP 擋，
舊兩 repo data/ 絕大多數為 0 位元組空檔，真正有內容的
只有 service 的 region_power／region_flow）。

## 設計

- **一個 public repo，兩支 workflow**（清單見 SOURCES.md，
  清單表在 `scripts/sources.py`）：
  - `service-direct`：直連抓 service 開放資料（目前
    region_power always、region_flow daily 兩檔），
    以 `group` 輸入分組（always／daily／all）。
  - `www-browser`：瀏覽器模擬抓 www 23 檔，以 `group` 輸入
    分組（always 即時 6 檔／hourly 前日曲線 3 檔／
    daily 月報入口頁 8 檔／weekly 年度檔 6 檔／all）；
    單輪耗時寫入 manifest／心跳 `browser_duration_secs`，
    always 組先驗證耗時是否穩定 5 分鐘內，再決定觸發頻率。
  - service＋月報組完整來源清單待研一所補，見 SERVICE_GROUP.md。
- **資料直上 Box，不 commit**：抓完寫本機暫存 `out/`，
  `scripts/box_upload.py` 上傳公司 Box 交換區 `datacenter-github/`
  （`data/<key>/`、`manifest/`、`heartbeat/`）。repo 只留程式碼。
- **逐項容錯**：每支來源獨立抓取，單項逾時／403／格式異常
  只記錄、續抓其他項；成功項照常上傳不等失敗項；失敗清單寫入
  manifest 與心跳，下一輪同分組自動重試。抓取全失敗也 exit 0，
  結果看心跳，不寄失敗通知信。
- **心跳**：每輪寫 `heartbeat/heartbeat_<run_id>_<group>.json`
  （路線、成功／失敗數、失敗清單、耗時、上傳結果），
  每日缺格盤點涵蓋此腿。
- **上傳失敗**：job 失敗告警，本輪 `out/` 存 Actions artifact
  保留 3 天，搬回驗證通過才刪 GitHub 端暫存。

## Secrets（只放 Actions Secrets，不進程式碼）

| 名稱 | 用途 | 狀態 |
|---|---|---|
| `BOX_ACCESS_TOKEN` | Box 上傳認證 | **取得方式未定**：長期 token 會過期，正式上線前需定案（OAuth refresh／企業 JWT 應用），缺 token 時上傳如實失敗並保留 artifact |

可選環境變數覆寫落點：`BOX_DATA_FOLDER_ID`、`BOX_HEARTBEAT_FOLDER_ID`、
`BOX_MANIFEST_FOLDER_ID`（預設值在 `scripts/box_upload.py`）。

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
