# 25 檔清單與路線（2026-12-23 依董事長指示改版）

路線分工：**service.taipower.com.tw 直連、www.taipower.com.tw
瀏覽器模擬（Playwright headless），www 不再直連探測。**
清單表在 `scripts/sources.py`（唯一清單），本檔為說明。

URL 型態：d006 = `https://www.taipower.com.tw/d006/loadGraph/loadGraph/data/<檔>`；
www = `https://www.taipower.com.tw/<路徑>`；
opendata = `https://service.taipower.com.tw/data/opendata/apply/file/<dataset>/001.<ext>`。

## always（即時檔）

| key | 來源 | 路線 | 內容 |
|---|---|---|---|
| loadpara_json | d006/loadpara.json | 瀏覽器 | 電力供需參數 |
| loadpara_txt | d006/loadpara.txt | 瀏覽器 | 電力供需參數（txt） |
| genary_txt | d006/genary.txt | 瀏覽器 | 各機組即時發電量 |
| genary_json | d006/genary.json | 瀏覽器 | 各機組即時發電量 |
| genloadareaperc | d006/genloadareaperc.csv | 瀏覽器 | 區域用電占比 |
| load_today | d006/loadToday/D051loadToday.csv | 瀏覽器 | 十分鐘系統負載長序列（台電自 2026-11-22 後未再更新） |
| region_power | opendata d006019/001.csv | **直連** | 各區域發電與用電 |

## hourly（前日曲線＋每日檔，00:00–01:00 不觸發）

| key | 來源 | 路線 | 內容 |
|---|---|---|---|
| loadfueltype | d006/loadfueltype_1.csv | 瀏覽器 | 前一天能源別發電量 |
| loadareas | d006/loadareas_1.csv | 瀏覽器 | 前一天區域別用電量 |
| reserve | d006/reserve.csv | 瀏覽器 | 每日尖峰負載與備轉容量 |

## daily（月報入口頁＋開放資料月更）

| key | 來源 | 路線 | 內容 |
|---|---|---|---|
| monthly_u040 | www/2289/2363/48864/51157/normalPost | 瀏覽器 | 月報 PDF 入口頁 |
| monthly_u041 | www/2289/2363/2367/2372/10314/normalPost | 瀏覽器 | 月報 PDF 入口頁 |
| monthly_u042 | www/2289/2363/2367/2372/10317/normalPost | 瀏覽器 | 月報 PDF 入口頁 |
| monthly_u043 | www/2289/2345/50429/54971/57487/normalPost | 瀏覽器 | 月報 PDF 入口頁 |
| monthly_u044 | www/2289/2345/50429/54971/57690/ | 瀏覽器 | 月報 PDF 入口頁 |
| monthly_u045 | www/2289/2345/50429/54971/57491/normalPost | 瀏覽器 | 月報 PDF 入口頁 |
| monthly_u046 | www/2289/2345/50429/54971/57668/normalPost | 瀏覽器 | 月報 PDF 入口頁 |
| monthly_u047 | www/2289/2345/50429/54971/57487/ | 瀏覽器 | 月報 PDF 入口頁 |
| region_flow | opendata d006009/001.json | **直連** | 各區域間電力潮流（約 5MB，月更） |

## weekly（年度歷史檔）

| key | 來源 | 路線 | 內容 |
|---|---|---|---|
| reserve2020–reserve2025 | d006/reserveYYYY.csv | 瀏覽器 | 歷年備轉容量（6 檔） |

合計直連 2 檔＋瀏覽器 23 檔＝25 檔。
落點：repo 內 `data/<key>/`，workflow commit 回 repo，
datacenter 再定時同步 Box `datacenter-github/`（無 Box 權杖）。
檔名規則保留民國年（即時檔 11 碼、日期檔 7 碼、region_flow
起訖日期、weekly 原始檔名），實作在 `scripts/common.py`。
