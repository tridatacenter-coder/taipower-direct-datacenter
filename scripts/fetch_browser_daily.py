"""
fetch_browser_daily.py — 瀏覽器模擬（Playwright/Chromium headless）抓台電 www 每日組。

交辦（研一所 2026-12-23）：直接抓被 CloudFront 按 IP 擋（403），
加瀏覽器模擬驗證 GitHub runner 能否通過封阻。先做每日組：
前日能源別（loadfueltype_1.csv）、前日區域別（loadareas_1.csv）、
每日尖峰備轉（reserve.csv），每日抓一次（可排兩次互備）。
十分鐘組先量測：本程式記錄單輪耗時（瀏覽器啟動＋頁面載入＋抓取）
寫入 manifest 的 browser_duration_secs 與心跳；穩定 5 分鐘內
再評估每 10 分鐘一輪，否則維持每日組＋每小時探測。

作法：headless Chromium 開台電官網首頁建立瀏覽器工作階段，
再以同一 context 的 request 抓資料檔（帶瀏覽器 cookie／UA）。
逐項容錯：單檔失敗只記錄、續抓其他檔；全失敗也 exit 0，
結果看 manifest／心跳（抓不到照實回報卡點，不硬湊）。

輸出格式與 fetch_all_direct.py 相同：out/data/<key>/<檔>＋out/manifest.json，
後續由 box_upload.py 直上 Box。
"""

import argparse
import hashlib
import json
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from fetch_all_direct import SERIES, TAIPEI, filename_for  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

DAILY_KEYS = ["loadfueltype", "loadareas", "reserve"]
WARMUP_URL = "https://www.taipower.com.tw/"


def run(out_dir):
    from playwright.sync_api import sync_playwright

    now = datetime.now(TAIPEI)
    started = time.time()
    selected = [s for s in SERIES if s["key"] in DAILY_KEYS]
    entries = []
    browser_started = time.time()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                       "AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/139.0.0.0 Safari/537.36",
            locale="zh-TW",
        )
        page = context.new_page()
        try:
            page.goto(WARMUP_URL, wait_until="domcontentloaded", timeout=60000)
            log.info(f"暖機頁載入完成：{page.title()!r}")
        except Exception as e:
            log.warning(f"暖機頁載入失敗（續抓資料檔）：{type(e).__name__}: {e}")
        for s in selected:
            t0 = time.time()
            try:
                resp = context.request.get(s["url"], timeout=60000)
                body = resp.body()
                if not resp.ok:
                    raise RuntimeError(
                        f"HTTP {resp.status}: {body[:200]!r}")
                name = filename_for(s, body.decode("utf-8", "replace"), now)
                d = out_dir / "data" / s["key"]
                d.mkdir(parents=True, exist_ok=True)
                (d / name).write_bytes(body)
                entries.append({
                    "key": s["key"], "status": "ok",
                    "files": [{"name": name, "bytes": len(body),
                               "sha256": hashlib.sha256(body).hexdigest()}],
                    "error": None,
                    "duration_secs": round(time.time() - t0, 1),
                })
                log.info(f"{s['key']} 成功 {len(body)} bytes")
            except Exception as e:
                entries.append({
                    "key": s["key"], "status": "fail", "files": [],
                    "error": f"{type(e).__name__}: {e}",
                    "duration_secs": round(time.time() - t0, 1),
                })
                log.error(f"{s['key']} 失敗：{e}")
        browser.close()
    browser_duration = round(time.time() - browser_started, 1)
    counts = {"ok": 0, "skip": 0, "fail": 0}
    for e in entries:
        counts[e["status"]] += 1
    manifest = {
        "run_id": now.strftime("%Y%m%d-%H%M%S"),
        "group": "browser-daily",
        "started_at": now.isoformat(),
        "duration_secs": round(time.time() - started, 1),
        "browser_duration_secs": browser_duration,
        "counts": counts,
        "failures": [e["key"] for e in entries if e["status"] == "fail"],
        "entries": entries,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info(f"完成：成功 {counts['ok']} / 失敗 {counts['fail']}，"
             f"瀏覽器單輪耗時 {browser_duration} 秒")
    return manifest


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out")
    args = ap.parse_args()
    run(Path(args.out))
    sys.exit(0)
