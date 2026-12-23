# taipower-direct-datacenter

GitHub 同步備援抓取（datacenter 接手，2026-12-23 研一所交辦）。
與三台專責爬蟲、NAS bridge 並行抓公開資料，哪邊出事另一邊還在。
舊 repo（8858gp-create／stablepower1-source 的 taipower-direct）
資料已備份回 Box，新 repo 驗證跑通對帳後舊 repo 才退場。

## 設計

- **一個 public repo，兩支 workflow**：
  - `www-direct`：直連抓 www 25 檔（清單見 SOURCES.md），
    以 `group` 輸入分組（always／hourly／daily／weekly）。
  - `www-browser-daily`：Playwright/Chromium headless 瀏覽器模擬
    抓每日組（前日能源別、區域別、每日尖峰備轉），驗證能否過
    CloudFront IP 封阻；單輪耗時寫入心跳，評估十分鐘組可行性。
  - service＋月報組來源清單待研一所補，見 SERVICE_GROUP.md。
- **資料直上 Box，不 commit**：抓完寫本機暫存 `out/`，
  `scripts/box_upload.py` 上傳公司 Box 交換區 `datacenter-github/`
  （`data/<key>/`、`manifest/`、`heartbeat/`）。repo 只留程式碼。
- **逐項容錯**：每支來源獨立抓取，單項逾時／403／格式異常
  只記錄、續抓其他項；成功項照常上傳不等失敗項；失敗清單寫入
  manifest 與心跳，下一輪同分組自動重試。403 不重試（同 IP 無用）。
  抓取全失敗也 exit 0，結果看心跳，不寄失敗通知信。
- **心跳**：每輪寫 `heartbeat/heartbeat_<run_id>_<group>.json`
  （成功／失敗數、失敗清單、耗時、上傳結果），每日缺格盤點涵蓋此腿。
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
存 cron-job.org、不進程式碼。兩組排程錯開：

| cron job | 排程（Asia/Taipei） | URL | Body |
|---|---|---|---|
| www-direct-always | `*/2 * * * *` | `https://api.github.com/repos/tridatacenter-coder/taipower-direct-datacenter/actions/workflows/www-direct.yml/dispatches` | `{"ref":"main","inputs":{"group":"always"}}` |
| www-direct-hourly | 每小時（00 點那輪不設） | 同上 | `{"ref":"main","inputs":{"group":"hourly"}}` |
| www-direct-daily | 每天一次 | 同上 | `{"ref":"main","inputs":{"group":"daily"}}` |
| www-direct-weekly | 每週一次 | 同上 | `{"ref":"main","inputs":{"group":"weekly"}}` |
| www-browser-daily | 每天一次（可兩次互備，與 daily 錯開） | `.../actions/workflows/www-browser-daily.yml/dispatches` | `{"ref":"main"}` |

Headers：`Accept: application/vnd.github+json`、
`Authorization: Bearer <fine-grained token>`。

## 背景

2026-11-27 起台電站前 Amazon CloudFront 按 IP 段擋機房 IP，
直連多數 403（舊兩 repo data/ 絕大多數為 0 位元組空檔，
真正有內容的只有 region_power／region_flow）。
策略：高頻觸發抽 runner IP＋瀏覽器模擬驗證，抓不到照實記錄卡點。
