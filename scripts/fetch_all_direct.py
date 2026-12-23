"""
fetch_all_direct.py — 台電 www 25 檔直連抓取（datacenter 版）

沿用 taipower-direct 舊程式（程式社交接）：25 檔清單、民國年檔名、
逐項容錯（單項 403／逾時／格式異常只記錄、續抓其他項）、403 不重試、
全失敗也 exit 0（抽籤沒中不是程式壞掉，結果看 manifest／心跳）。

與舊版差異（研一所 2026-12-23 確認的新設計）：
- 資料不 commit 進 git，寫到本機暫存目錄 --out（預設 out/），
  由 scripts/box_upload.py 直上 Box 交換區 datacenter-github。
- 舊版節流靠 repo 內 data/ 檔案 mtime；新版不存資料在 repo，
  改由觸發端分組：--group always|hourly|daily|weekly|all，
  cron-job.org 依分組頻率觸發 workflow_dispatch。
- 每輪產 manifest.json：逐項 ok/skip/fail、檔名、位元組、sha256、
  失敗原因；失敗清單供心跳回報，下一輪同分組自動重試。
- SHA 去重改為同輪內與 manifest 比對的基礎：檔案以內容時間命名，
  Box 端同名同內容由上傳模組處理（見 box_upload.py）。

不需環境變數、不需 token。密鑰一律只放 Actions Secrets。
"""

import argparse
import hashlib
import json
import logging
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urljoin

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

TAIPEI = timezone(timedelta(hours=8))

BASE_D006 = "https://www.taipower.com.tw/d006/loadGraph/loadGraph/data"
BASE_WWW = "https://www.taipower.com.tw"
BASE_OPENDATA = "https://service.taipower.com.tw/data/opendata/apply/file"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
}

# 25 檔清單：key／URL／副檔名／分組（throttle）。詳見 SOURCES.md。
SERIES = [
    # 即時檔（always）：每跑必抓，cron 每 2 分鐘觸發
    {"key": "loadpara_json", "url": f"{BASE_D006}/loadpara.json", "ext": "json", "throttle": "always"},
    {"key": "loadpara_txt", "url": f"{BASE_D006}/loadpara.txt", "ext": "txt", "throttle": "always"},
    {"key": "genary_txt", "url": f"{BASE_D006}/genary.txt", "ext": "txt", "throttle": "always"},
    {"key": "genary_json", "url": f"{BASE_D006}/genary.json", "ext": "json", "throttle": "always"},
    {"key": "genloadareaperc", "url": f"{BASE_D006}/genloadareaperc.csv", "ext": "csv", "throttle": "always"},
    {"key": "load_today", "url": f"{BASE_D006}/loadToday/D051loadToday.csv", "ext": "csv", "throttle": "always", "ts": "last"},
    {"key": "region_power", "url": f"{BASE_OPENDATA}/d006019/001.csv", "ext": "csv", "throttle": "always"},
    # 前日曲線＋每日檔（hourly）：每小時觸發（00:00–01:00 不觸發，由 cron 設定）
    {"key": "loadfueltype", "url": f"{BASE_D006}/loadfueltype_1.csv", "ext": "csv", "throttle": "hourly", "name": "date"},
    {"key": "loadareas", "url": f"{BASE_D006}/loadareas_1.csv", "ext": "csv", "throttle": "hourly", "name": "date"},
    {"key": "reserve", "url": f"{BASE_D006}/reserve.csv", "ext": "csv", "throttle": "hourly", "name": "date"},
    # 年度歷史檔（weekly）：每週觸發，原始檔名
    {"key": "reserve2020", "url": f"{BASE_D006}/reserve2020.csv", "ext": "csv", "throttle": "weekly", "name": "fixed"},
    {"key": "reserve2021", "url": f"{BASE_D006}/reserve2021.csv", "ext": "csv", "throttle": "weekly", "name": "fixed"},
    {"key": "reserve2022", "url": f"{BASE_D006}/reserve2022.csv", "ext": "csv", "throttle": "weekly", "name": "fixed"},
    {"key": "reserve2023", "url": f"{BASE_D006}/reserve2023.csv", "ext": "csv", "throttle": "weekly", "name": "fixed"},
    {"key": "reserve2024", "url": f"{BASE_D006}/reserve2024.csv", "ext": "csv", "throttle": "weekly", "name": "fixed"},
    {"key": "reserve2025", "url": f"{BASE_D006}/reserve2025.csv", "ext": "csv", "throttle": "weekly", "name": "fixed"},
    # 月報入口頁（daily）：每天觸發，抓頁面裡的 PDF，找不到存頁面
    {"key": "monthly_u040", "url": f"{BASE_WWW}/2289/2363/48864/51157/normalPost", "ext": "pdf", "throttle": "daily", "kind": "page"},
    {"key": "monthly_u041", "url": f"{BASE_WWW}/2289/2363/2367/2372/10314/normalPost", "ext": "pdf", "throttle": "daily", "kind": "page"},
    {"key": "monthly_u042", "url": f"{BASE_WWW}/2289/2363/2367/2372/10317/normalPost", "ext": "pdf", "throttle": "daily", "kind": "page"},
    {"key": "monthly_u043", "url": f"{BASE_WWW}/2289/2345/50429/54971/57487/normalPost", "ext": "pdf", "throttle": "daily", "kind": "page"},
    {"key": "monthly_u044", "url": f"{BASE_WWW}/2289/2345/50429/54971/57690/", "ext": "pdf", "throttle": "daily", "kind": "page"},
    {"key": "monthly_u045", "url": f"{BASE_WWW}/2289/2345/50429/54971/57491/normalPost", "ext": "pdf", "throttle": "daily", "kind": "page"},
    {"key": "monthly_u046", "url": f"{BASE_WWW}/2289/2345/50429/54971/57668/normalPost", "ext": "pdf", "throttle": "daily", "kind": "page"},
    {"key": "monthly_u047", "url": f"{BASE_WWW}/2289/2345/50429/54971/57487/", "ext": "pdf", "throttle": "daily", "kind": "page"},
    # 開放資料月更歷史檔（daily）
    {"key": "region_flow", "url": f"{BASE_OPENDATA}/d006009/001.json", "ext": "json", "throttle": "daily"},
]

PDF_RE = re.compile(r"""["']([^"']+\.pdf(?:\?[^"']*)?)["']""", re.I)
MAX_PDFS_PER_PAGE = 5


# ── 時間解析與檔名（沿用舊程式）────────────────────────────────────────────

def _roc_dt(year, month, day, hour="00", minute="00"):
    y = int(year)
    if y > 1000:
        y -= 1911
    return f"{y:03d}{month}{day}{hour}{minute}"


def _roc_d(year, month, day):
    y = int(year)
    if y > 1000:
        y -= 1911
    return f"{y:03d}{month}{day}"


_TS_PATTERNS = [
    (r"(\d{3})\.(\d{2})\.(\d{2})[^\d]*(\d{2}):(\d{2})", "dt", _roc_dt),
    (r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})", "dt", _roc_dt),
    (r"(\d{4})/(\d{2})/(\d{2})[^\d]*(\d{2}):(\d{2})", "dt", _roc_dt),
    (r"(\d{4})-(\d{2})-(\d{2})", "d", _roc_d),
    (r"(\d{3})\.(\d{2})\.(\d{2})", "d", _roc_d),
    (r"(\d{4})/(\d{2})/(\d{2})", "d", _roc_d),
]


def parse_timestamp(text, last=False):
    for pat, kind, conv in _TS_PATTERNS:
        hits = list(re.finditer(pat, text))
        if hits:
            m = hits[-1] if last else hits[0]
            return (kind, conv(*m.groups()))
    return None


def parse_range(text):
    m1 = re.search(r'"START_DATE"\s*:\s*"(\d{4})-(\d{2})-(\d{2})', text)
    m2 = re.search(r'"END_DATE"\s*:\s*"(\d{4})-(\d{2})-(\d{2})', text)
    if m1 and m2:
        return (_roc_d(*m1.groups()), _roc_d(*m2.groups()))
    return None


def filename_for(series, text, now):
    if series.get("name") == "fixed":
        return series["url"].rsplit("/", 1)[-1]
    if series["key"] == "region_flow":
        r = parse_range(text)
        if r:
            return f"{r[0]}-{r[1]}.{series['ext']}"
    ts = parse_timestamp(text, last=(series.get("ts") == "last"))
    if ts is None:
        log.info(f"{series['key']}：內容無時間戳，改用抓取時間")
        if series.get("name") == "date":
            val = _roc_d(now.year, f"{now.month:02d}", f"{now.day:02d}")
        else:
            val = _roc_dt(now.year, f"{now.month:02d}", f"{now.day:02d}",
                          f"{now.hour:02d}", f"{now.minute:02d}")
        return f"{val}.{series['ext']}"
    kind, val = ts
    if series.get("name") == "date":
        return f"{val[:7]}.{series['ext']}"
    return f"{val}.{series['ext']}"


# ── 下載（逐項容錯；403 不重試、其他錯誤重試 1 次）────────────────────────

def _get(file_key, url, timeout=20):
    """回傳 (response, error_str)。失敗 response 為 None，error_str 記入 manifest。"""
    last_err = "unknown"
    for attempt in range(1, 3):
        try:
            log.info(f"[{attempt}/2] 取得 {file_key}：{url}")
            resp = requests.get(url, headers=HEADERS, timeout=timeout)
            resp.raise_for_status()
            log.info(f"成功 {len(resp.content)} bytes")
            return resp, None
        except requests.HTTPError as e:
            body = ""
            try:
                body = e.response.text[:200]
            except Exception:
                pass
            last_err = f"HTTP {e.response.status_code}: {body!r}"
            log.warning(last_err)
            if e.response.status_code == 403:
                return None, last_err
        except requests.RequestException as e:
            last_err = f"{type(e).__name__}: {e}"
            log.warning(f"連線錯誤: {e}")
        if attempt < 2:
            time.sleep(3)
    return None, last_err


def _entry(key, status, files=None, error=None):
    return {"key": key, "status": status, "files": files or [], "error": error}


def _save(out_dir, key, name, data):
    d = out_dir / "data" / key
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)
    return {"name": name, "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}


def run_series(s, now, out_dir):
    """回傳 manifest entry。單項失敗只記錄，不影響其他項。"""
    try:
        if s.get("kind") == "page":
            return run_page_series(s, now, out_dir)
        resp, err = _get(s["key"], s["url"],
                         timeout=30 if s["key"] == "region_flow" else 20)
        if resp is None:
            return _entry(s["key"], "fail", error=err)
        name = filename_for(s, resp.text, now)
        f = _save(out_dir, s["key"], name, resp.content)
        return _entry(s["key"], "ok", files=[f])
    except Exception as e:
        log.error(f"{s['key']} 例外：{e}")
        return _entry(s["key"], "fail", error=f"{type(e).__name__}: {e}")


def run_page_series(s, now, out_dir):
    resp, err = _get(s["key"], s["url"], timeout=20)
    if resp is None:
        return _entry(s["key"], "fail", error=err)
    html = resp.text
    date7 = _roc_d(now.year, f"{now.month:02d}", f"{now.day:02d}")
    hrefs = []
    for h in PDF_RE.findall(html):
        full = urljoin(s["url"], h)
        if full not in hrefs:
            hrefs.append(full)
    if not hrefs:
        log.warning(f"{s['key']}：頁面裡沒找到 PDF 連結，改存頁面本身")
        f = _save(out_dir, s["key"], f"{date7}.html", resp.content)
        return _entry(s["key"], "ok", files=[f])
    hrefs = hrefs[:MAX_PDFS_PER_PAGE]
    files, errors = [], []
    for i, pdf_url in enumerate(hrefs):
        r, e = _get(f"{s['key']} pdf {i + 1}/{len(hrefs)}", pdf_url, timeout=30)
        if r is None:
            errors.append(e)
            continue
        name = f"{date7}.pdf" if len(hrefs) == 1 else f"{date7}_{i + 1}.pdf"
        files.append(_save(out_dir, s["key"], name, r.content))
    if not files:
        return _entry(s["key"], "fail", error="; ".join(errors))
    return _entry(s["key"], "ok", files=files,
                  error="; ".join(errors) if errors else None)


def run(group, out_dir):
    now = datetime.now(TAIPEI)
    started = time.time()
    selected = [s for s in SERIES if group == "all" or s["throttle"] == group]
    entries = []
    with ThreadPoolExecutor(max_workers=max(1, len(selected))) as ex:
        futs = {ex.submit(run_series, s, now, out_dir): s["key"] for s in selected}
        for f in as_completed(futs):
            entries.append(f.result())
    entries.sort(key=lambda e: e["key"])
    counts = {"ok": 0, "skip": 0, "fail": 0}
    for e in entries:
        counts[e["status"]] += 1
    manifest = {
        "run_id": now.strftime("%Y%m%d-%H%M%S"),
        "group": group,
        "started_at": now.isoformat(),
        "duration_secs": round(time.time() - started, 1),
        "counts": counts,
        "failures": [e["key"] for e in entries if e["status"] == "fail"],
        "entries": entries,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info(f"完成：成功 {counts['ok']} / 跳過 {counts['skip']} / 失敗 {counts['fail']}")
    return manifest


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default="always",
                    choices=["always", "hourly", "daily", "weekly", "all"])
    ap.add_argument("--out", default="out")
    args = ap.parse_args()
    run(args.group, Path(args.out))
    # 全失敗也 exit 0：結果看 manifest／心跳，不寄失敗通知信。
    sys.exit(0)
