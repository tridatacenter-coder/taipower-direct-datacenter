# service＋月報組（完整清單待研一所補）

依董事長 2026-12-23 指示，路線分工定案：
service.taipower.com.tw 直連、www.taipower.com.tw 瀏覽器模擬。
目前直連組只有舊 25 檔中的 2 支 opendata：
region_power（d006019，always）、region_flow（d006009，daily），
已實作在 `scripts/fetch_service_direct.py`＋
`.github/workflows/service-direct.yml`。

service＋月報組的完整來源清單待研一所確認後補給，清單到齊前
不編造來源。新增方式（介面已留）：
1. 在 `scripts/sources.py` 的 SOURCES 依清單新增條目，
   route 填 `service-direct`，group 依清單頻率
   （always／hourly／daily／weekly；service-direct workflow
   的 group 選項屆時同步擴充）。
2. 資料落點同 repo 內 data/<key>/（workflow commit 回 repo，
   datacenter 再定時同步 Box datacenter-github，無 Box 權杖），
   心跳 kind 用 service-direct，不需新 workflow
   （除非清單要求獨立排程）。
3. 月報若屬 www 入口頁，route 填 `www-browser`、kind 填 `page`。

CODiS、24tw.de 不搬（交辦明定）。
