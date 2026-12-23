"""sources.py — 25 檔來源清單表（唯一清單，fetch 程式共用）。

依董事長 2026-12-23 指示改版的路線分工：
- route="service-direct"：service.taipower.com.tw 開放資料，直連抓取。
  目前只有 region_power（d006019）、region_flow（d006009）兩檔。
- route="www-browser"：www.taipower.com.tw 其餘 23 檔，全部走
  Playwright headless 瀏覽器模擬，www 不再直連探測
  （直連已被 CloudFront 按 IP 擋、舊資料多為空檔）。

只保留舊清單的 25 檔、分頻概念（always/hourly/daily/weekly）
與民國年檔名規則；抓取邏輯為新寫的乾淨結構，不沿用舊程式。
service＋月報組完整清單待研一所補，新增方式見 SERVICE_GROUP.md，
清單到齊前不要在此編造來源。CODiS、24tw.de 不搬。
"""

WWW = "https://www.taipower.com.tw"
D006 = f"{WWW}/d006/loadGraph/loadGraph/data"
OPENDATA = "https://service.taipower.com.tw/data/opendata/apply/file"

# 欄位：key / url / ext（存檔副檔名）/ group（分頻）/ route（路線）
# 選填：kind="page"（月報入口頁，抓頁內 PDF，找不到存頁面）、
#       name="date"（檔名只取日期 7 碼）、name="fixed"（原始檔名）、
#       ts="last"（內容時間戳取最後一個）
SOURCES = [
    # ── always：即時檔 ──────────────────────────────────────────────
    # www 瀏覽器模擬（先驗證單輪耗時是否穩定 5 分鐘內，再定頻率）
    {"key": "loadpara_json", "url": f"{D006}/loadpara.json",
     "ext": "json", "group": "always", "route": "www-browser"},
    {"key": "loadpara_txt", "url": f"{D006}/loadpara.txt",
     "ext": "txt", "group": "always", "route": "www-browser"},
    {"key": "genary_txt", "url": f"{D006}/genary.txt",
     "ext": "txt", "group": "always", "route": "www-browser"},
    {"key": "genary_json", "url": f"{D006}/genary.json",
     "ext": "json", "group": "always", "route": "www-browser"},
    {"key": "genloadareaperc", "url": f"{D006}/genloadareaperc.csv",
     "ext": "csv", "group": "always", "route": "www-browser"},
    {"key": "load_today", "url": f"{D006}/loadToday/D051loadToday.csv",
     "ext": "csv", "group": "always", "route": "www-browser", "ts": "last"},
    # service 直連
    {"key": "region_power", "url": f"{OPENDATA}/d006019/001.csv",
     "ext": "csv", "group": "always", "route": "service-direct"},

    # ── hourly：前日曲線＋每日檔（www 瀏覽器模擬）──────────────────
    {"key": "loadfueltype", "url": f"{D006}/loadfueltype_1.csv",
     "ext": "csv", "group": "hourly", "route": "www-browser", "name": "date"},
    {"key": "loadareas", "url": f"{D006}/loadareas_1.csv",
     "ext": "csv", "group": "hourly", "route": "www-browser", "name": "date"},
    {"key": "reserve", "url": f"{D006}/reserve.csv",
     "ext": "csv", "group": "hourly", "route": "www-browser", "name": "date"},

    # ── daily：月報入口頁（www 瀏覽器模擬）＋開放資料月更（service 直連）
    {"key": "monthly_u040", "url": f"{WWW}/2289/2363/48864/51157/normalPost",
     "ext": "pdf", "group": "daily", "route": "www-browser", "kind": "page"},
    {"key": "monthly_u041", "url": f"{WWW}/2289/2363/2367/2372/10314/normalPost",
     "ext": "pdf", "group": "daily", "route": "www-browser", "kind": "page"},
    {"key": "monthly_u042", "url": f"{WWW}/2289/2363/2367/2372/10317/normalPost",
     "ext": "pdf", "group": "daily", "route": "www-browser", "kind": "page"},
    {"key": "monthly_u043", "url": f"{WWW}/2289/2345/50429/54971/57487/normalPost",
     "ext": "pdf", "group": "daily", "route": "www-browser", "kind": "page"},
    {"key": "monthly_u044", "url": f"{WWW}/2289/2345/50429/54971/57690/",
     "ext": "pdf", "group": "daily", "route": "www-browser", "kind": "page"},
    {"key": "monthly_u045", "url": f"{WWW}/2289/2345/50429/54971/57491/normalPost",
     "ext": "pdf", "group": "daily", "route": "www-browser", "kind": "page"},
    {"key": "monthly_u046", "url": f"{WWW}/2289/2345/50429/54971/57668/normalPost",
     "ext": "pdf", "group": "daily", "route": "www-browser", "kind": "page"},
    {"key": "monthly_u047", "url": f"{WWW}/2289/2345/50429/54971/57487/",
     "ext": "pdf", "group": "daily", "route": "www-browser", "kind": "page"},
    {"key": "region_flow", "url": f"{OPENDATA}/d006009/001.json",
     "ext": "json", "group": "daily", "route": "service-direct"},

    # ── weekly：年度歷史檔（www 瀏覽器模擬，原始檔名）──────────────
    *[{"key": f"reserve{y}", "url": f"{D006}/reserve{y}.csv",
       "ext": "csv", "group": "weekly", "route": "www-browser",
       "name": "fixed"} for y in range(2020, 2026)],
]

GROUPS = ("always", "hourly", "daily", "weekly")


def select(route, group):
    """依路線＋分組挑來源；group="all" 取該路線全部。"""
    return [s for s in SOURCES
            if s["route"] == route and (group == "all" or s["group"] == group)]
