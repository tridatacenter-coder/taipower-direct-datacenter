# 25 檔清單（沿用 taipower-direct 舊程式，程式社交接）

URL 型態：d006 = `https://www.taipower.com.tw/d006/loadGraph/loadGraph/data/<檔>`；
www = `https://www.taipower.com.tw/<路徑>`；
opendata = `https://service.taipower.com.tw/data/opendata/apply/file/<dataset>/001.<ext>`。

## always（即時檔，cron 每 2 分鐘觸發）

| key | 來源 | 內容 |
|---|---|---|
| loadpara_json | d006/loadpara.json | 電力供需參數 |
| loadpara_txt | d006/loadpara.txt | 電力供需參數（txt） |
| genary_txt | d006/genary.txt | 各機組即時發電量 |
| genary_json | d006/genary.json | 各機組即時發電量 |
| genloadareaperc | d006/genloadareaperc.csv | 區域用電占比 |
| load_today | d006/loadToday/D051loadToday.csv | 十分鐘系統負載長序列（台電自 2026-11-22 後未再更新） |
| region_power | opendata d006019/001.csv | 各區域發電與用電 |

## hourly（前日曲線＋每日檔，cron 每小時觸發，00:00–01:00 不觸發）

| key | 來源 | 內容 |
|---|---|---|
| loadfueltype | d006/loadfueltype_1.csv | 前一天能源別發電量 |
| loadareas | d006/loadareas_1.csv | 前一天區域別用電量 |
| reserve | d006/reserve.csv | 每日尖峰負載與備轉容量 |

## daily（月報入口頁＋開放資料月更，cron 每天觸發）

| key | 來源 | 內容 |
|---|---|---|
| monthly_u040 | www/2289/2363/48864/51157/normalPost | 月報 PDF 入口頁 |
| monthly_u041 | www/2289/2363/2367/2372/10314/normalPost | 月報 PDF 入口頁 |
| monthly_u042 | www/2289/2363/2367/2372/10317/normalPost | 月報 PDF 入口頁 |
| monthly_u043 | www/2289/2345/50429/54971/57487/normalPost | 月報 PDF 入口頁 |
| monthly_u044 | www/2289/2345/50429/54971/57690/ | 月報 PDF 入口頁 |
| monthly_u045 | www/2289/2345/50429/54971/57491/normalPost | 月報 PDF 入口頁 |
| monthly_u046 | www/2289/2345/50429/54971/57668/normalPost | 月報 PDF 入口頁 |
| monthly_u047 | www/2289/2345/50429/54971/57487/ | 月報 PDF 入口頁 |
| region_flow | opendata d006009/001.json | 各區域間電力潮流（約 5MB，月更） |

## weekly（年度歷史檔，cron 每週觸發）

| key | 來源 | 內容 |
|---|---|---|
| reserve2020–reserve2025 | d006/reserveYYYY.csv | 歷年備轉容量（6 檔） |

合計 7＋3＋9＋6＝25 檔。檔名規則（民國年 11 碼／7 碼等）見
`scripts/fetch_all_direct.py` 檔頭說明，沿用舊程式不變。
