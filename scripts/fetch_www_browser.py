"""fetch_www_browser.py — www.taipower.com.tw 瀏覽器模擬抓取。

依董事長 2026-12-23 指示：www 全部走 Playwright headless
瀏覽器模擬，不再直連探測（直連已被 CloudFront 按 IP 擋）。
抓 sources.py 中 route="www-browser" 的 23 檔，依 --group 分頻：
always（即時 6 檔）／hourly（前日曲線＋每日尖峰 3 檔）／
daily（月報入口頁 8 檔）／weekly（年度 reserve 6 檔）／all。

作法：headless Chromium 先開官網首頁建立瀏覽器工作階段，
再以同一 context 的 request 抓資料檔（帶瀏覽器 cookie／UA）；
月報入口頁抓頁內 PDF 連結（最多 5 個），找不到存頁面本身。
逐項容錯：單檔失敗只記錄、續抓其他檔；全失敗也 exit 0，
結果看 manifest／心跳（抓不到照實記錄卡點，不硬湊）。

單輪耗時（瀏覽器啟動＋暖機＋抓取）寫入 manifest 的
browser_duration_secs 並經心跳回報；always 組先驗證耗時是否
穩定 5 分鐘內，再決定觸發頻率。
輸出 repo 內 data/<key>/<檔>、manifest/latest-<kind>-<group>.json
與 heartbeat/<kind>-<group>.json，由 workflow commit 回 repo，
datacenter 再定時同步 Box datacenter-github（無 Box 權杖）。
"""

import argparse
import logging
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

sys.path.insert(0, str(Path(__file__).parent))
from common import (TAIPEI, entry, filename_for, roc_date, save_file,  # noqa: E402
                    write_manifest)
from sources import select  # noqa: E402

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

WARMUP_URL = "https://www.taipower.com.tw/"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
              "AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/139.0.0.0 Safari/537.36")
PDF_RE = re.compile(r"""["']([^"']+\.pdf(?:\?[^"']*)?)["']""", re.I)
MAX_PDFS_PER_PAGE = 5


def _get(context, url, timeout_ms=60000):
    """回傳 response body bytes；HTTP 非 2xx 拋 RuntimeError。"""
    resp = context.request.get(url, timeout=timeout_ms)
    body = resp.body()
    if not resp.ok:
        raise RuntimeError(f"HTTP {resp.status}: {body[:200]!r}")
    return body


def fetch_file(context, source, now, root_dir):
    body = _get(context, source["url"])
    name = filename_for(source, body.decode("utf-8", "replace"), now)
    return [save_file(root_dir, source["key"], name, body)]


def fetch_page(context, source, now, root_dir):
    """月報入口頁：抓頁內 PDF，找不到存頁面本身。"""
    html_bytes = _get(context, source["url"])
    date7 = roc_date(now)
    hrefs = []
    for h in PDF_RE.findall(html_bytes.decode("utf-8", "replace")):
        full = urljoin(source["url"], h)
        if full not in hrefs:
            hrefs.append(full)
    if not hrefs:
        log.warning(f"{source['key']}：頁面裡沒找到 PDF 連結，改存頁面本身")
        return [save_file(root_dir, source["key"], f"{date7}.html",
                          html_bytes)], None
    files, errors = [], []
    for i, pdf_url in enumerate(hrefs[:MAX_PDFS_PER_PAGE]):
        try:
            body = _get(context, pdf_url)
        except Exception as e:
            errors.append(f"{type(e).__name__}: {e}")
            continue
        name = f"{date7}.pdf" if len(hrefs) == 1 else f"{date7}_{i + 1}.pdf"
        files.append(save_file(root_dir, source["key"], name, body))
    if not files:
        raise RuntimeError("; ".join(errors))
    return files, ("; ".join(errors) if errors else None)


def fetch_one(context, source, now, root_dir):
    """抓單一來源，回傳 manifest entry；失敗不拋例外。"""
    t0 = time.time()
    try:
        if source.get("kind") == "page":
            files, error = fetch_page(context, source, now, root_dir)
        else:
            files, error = fetch_file(context, source, now, root_dir), None
        log.info(f"{source['key']} 成功 {sum(f['bytes'] for f in files)} bytes")
        return entry(source["key"], "ok", files=files, error=error,
                     duration_secs=time.time() - t0)
    except Exception as e:
        log.error(f"{source['key']} 失敗：{e}")
        return entry(source["key"], "fail", error=f"{type(e).__name__}: {e}",
                     duration_secs=time.time() - t0)


def run(group, root_dir):
    from playwright.sync_api import sync_playwright

    now = datetime.now(TAIPEI)
    started = time.time()
    selected = select("www-browser", group)
    entries = []
    browser_started = time.time()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(user_agent=USER_AGENT, locale="zh-TW")
        page = context.new_page()
        try:
            page.goto(WARMUP_URL, wait_until="domcontentloaded",
                      timeout=60000)
            log.info(f"暖機頁載入完成：{page.title()!r}")
        except Exception as e:
            log.warning(f"暖機頁載入失敗（續抓資料檔）：{type(e).__name__}: {e}")
        entries = [fetch_one(context, s, now, root_dir) for s in selected]
        browser.close()
    browser_duration = round(time.time() - browser_started, 1)
    log.info(f"瀏覽器單輪耗時 {browser_duration} 秒"
             f"（always 組門檻：穩定 5 分鐘內）")
    return write_manifest(root_dir, "www-browser", group, now, started,
                          entries,
                          extra={"browser_duration_secs": browser_duration})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default="always",
                    choices=["always", "hourly", "daily", "weekly", "all"])
    ap.add_argument("--root", default=".",
                    help="repo 根目錄（data/manifest/heartbeat 落點）")
    args = ap.parse_args()
    run(args.group, Path(args.root))
    sys.exit(0)
