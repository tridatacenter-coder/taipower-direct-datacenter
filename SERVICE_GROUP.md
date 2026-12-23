# service＋月報組（待清單，尚未實作）

交辦原訂 service 組先上線對帳，但程式社交接的 taipower-direct
現行包只有 www 25 檔（含 2 支 opendata：region_power、region_flow），
沒有 service 組程式；service＋月報組來源清單待研一所確認後補給。

清單到齊後的新增方式（介面先留，不編造來源）：
1. 在 `scripts/fetch_all_direct.py` 的 SERIES 依清單新增條目，
   throttle 用新分組名 `service`（或依清單頻率分組）。
2. 新增 workflow `.github/workflows/service-fetch.yml`
   （比照 www-direct.yml：workflow_dispatch＋cron-job.org 觸發＋
   box_upload.py 直上 Box＋失敗 artifact）。
3. 資料落點同 datacenter-github/data/<key>/，心跳 kind 用 service。

在清單確認前，本 repo 不抓任何 service 來源。
CODiS、24tw.de 不搬（交辦明定）。
