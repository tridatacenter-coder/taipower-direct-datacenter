"""fetch_www_browser.py — www.taipower.com.tw 瀏覽器模擬抓取。

依董事長 2026-12-23 指示：www 全部走 Playwright headless
瀏覽器模擬，不再直連探測（直連已被 CloudFront 按 IP 擋）。
抓 sources.py 中 route="www-browser" 的 23 檔，依 --group 分頻：
always（即時 6 檔）／hourly（前日曲線＋每日尖峰 3 檔）／
daily（月報入口頁 8 檔）／weekly（年度 reserve 6 檔）／all。

作法（2026-12-23 首跑修正）：首跑以 context.request 抓資料檔，
always 6 檔全 HTTP 403（CloudFront ERROR 頁）、整輪僅 0.8 秒，
疑似 request 層被擋或暖機未建立工作階段。改真實頁面導航：
headless Chromium（真實 UA、zh-TW locale、Asia/Taipei 時區）
先 goto 官網首頁等 networkidle＋停留數秒，再逐檔 page.goto
資料 URL 取 response body；goto 觸發下載或取不到 body 時，
退回首頁同源頁面內 fetch（credentials 同源）取內容。
月報入口頁 goto 後抓頁內 PDF 連結（最多 5 個），找不到存頁面本身。
逐項容錯：單檔失敗只記錄、續抓其他檔；每檔記錄 HTTP 狀態、
抓取方式與耗時，403 照實記錄不假裝成功；全失敗也 exit 0，
結果看 manifest／心跳（抓不到照實記錄卡點，不硬湊）。

單輪耗時（瀏覽器啟動＋暖機＋抓取）寫入 manifest 的
browser_duration_secs 並經心跳回報；always 組先驗證耗時是否
穩定 5 分鐘內，再決定觸發頻率。
輸出 repo 內 data/<key>/<檔>、manifest/latest-<kind>-<group>.json
與 heartbeat/<kind>-<group>.json，由 workflow commit 回 repo，
datacenter 再定時同步 Box datacenter-github（無 Box 權杖）。
"""

import argparse
import base64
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
GOTO_TIMEOUT_MS = 60000


class HttpError(RuntimeError):
    def __init__(self, status, body=b""):
        super().__init__(f"HTTP {status}: {body[:200]!r}")
        self.status = status


def _goto_body(page, url):
    """真實頁面導航取 response body，回傳 (status, body bytes)。

    HTTP 非 2xx 拋 HttpError（帶狀態碼）；goto 觸發下載等
    Playwright 例外原樣拋出，由呼叫端決定是否退回頁面內 fetch。
    """
    resp = page.goto(url, wait_until="domcontentloaded",
                     timeout=GOTO_TIMEOUT_MS)
    if resp is None:
        raise RuntimeError(f"goto 無 response: {url}")
    body = resp.body()
    if not resp.ok:
        raise HttpError(resp.status, body)
    return resp.status, body


def _fetch_in_page(home_page, url):
    """退回作法：首頁同源頁面內 fetch，回傳 (status, body bytes)。"""
    result = home_page.evaluate(
        """async (url) => {
            const r = await fetch(url, {credentials: "include"});
            const buf = await r.arrayBuffer();
            let bin = "";
            const bytes = new Uint8Array(buf);
            for (let i = 0; i < bytes.length; i += 0x8000) {
                bin += String.fromCharCode.apply(
                    null, bytes.subarray(i, i + 0x8000));
            }
            return {status: r.status, b64: btoa(bin)};
        }""", url)
    body = base64.b64decode(result["b64"])
    if not (200 <= result["status"] < 300):
        raise HttpError(result["status"], body)
    return result["status"], body


def _get(page, home_page, url):
    """先真實導航、失敗退回頁面內 fetch。

    回傳 (status, body, method)；403 兩種方式都擋時拋 HttpError，
    照實記錄。導航遇下載觸發等非 HTTP 例外才退回 fetch；
    HTTP 錯誤（含 403）直接退回 fetch 再試一次同源請求，
    仍失敗以 fetch 的狀態為準記錄。
    """
    try:
        status, body = _goto_body(page, url)
        return status, body, "goto"
    except Exception as e:
        log.warning(f"goto 失敗（{type(e).__name__}: {e}），"
                    f"退回頁面內 fetch: {url}")
        status, body = _fetch_in_page(home_page, url)
        return status, body, "in-page-fetch"


def fetch_file(page, home_page, source, now, root_dir):
    status, body, method = _get(page, home_page, source["url"])
    name = filename_for(source, body.decode("utf-8", "replace"), now)
    return [save_file(root_dir, source["key"], name, body)], status, method


def fetch_page(page, home_page, source, now, root_dir):
    """月報入口頁：goto 頁面抓頁內 PDF，找不到存頁面本身。"""
    status, html_bytes, method = _get(page, home_page, source["url"])
    date7 = roc_date(now)
    hrefs = []
    for h in PDF_RE.findall(html_bytes.decode("utf-8", "replace")):
        full = urljoin(source["url"], h)
        if full not in hrefs:
            hrefs.append(full)
    if not hrefs:
        log.warning(f"{source['key']}：頁面裡沒找到 PDF 連結，改存頁面本身")
        return [save_file(root_dir, source["key"], f"{date7}.html",
                          html_bytes)], None, status, method
    files, errors = [], []
    for i, pdf_url in enumerate(hrefs[:MAX_PDFS_PER_PAGE]):
        try:
            _, body, _ = _get(page, home_page, pdf_url)
        except Exception as e:
            errors.append(f"{type(e).__name__}: {e}")
            continue
        name = f"{date7}.pdf" if len(hrefs) == 1 else f"{date7}_{i + 1}.pdf"
        files.append(save_file(root_dir, source["key"], name, body))
    if not files:
        raise RuntimeError("; ".join(errors))
    return files, ("; ".join(errors) if errors else None), status, method


def fetch_one(page, home_page, source, now, root_dir):
    """抓單一來源，回傳 manifest entry；失敗不拋例外。

    entry 另記 http_status 與 method（goto／in-page-fetch），
    403 等失敗照實記錄狀態碼。
    """
    t0 = time.time()
    try:
        if source.get("kind") == "page":
            files, error, status, method = fetch_page(
                page, home_page, source, now, root_dir)
        else:
            files, status, method = fetch_file(
                page, home_page, source, now, root_dir)
            error = None
        log.info(f"{source['key']} 成功 HTTP {status} via {method} "
                 f"{sum(f['bytes'] for f in files)} bytes")
        e = entry(source["key"], "ok", files=files, error=error,
                  duration_secs=time.time() - t0)
        e["http_status"] = status
        e["method"] = method
        return e
    except HttpError as e:
        log.error(f"{source['key']} 失敗：{e}")
        ent = entry(source["key"], "fail",
                    error=f"{type(e).__name__}: {e}",
                    duration_secs=time.time() - t0)
        ent["http_status"] = e.status
        return ent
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
    warmup_status = None
    browser_started = time.time()
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"])
        context = browser.new_context(
            user_agent=USER_AGENT,
            locale="zh-TW",
            timezone_id="Asia/Taipei",
            viewport={"width": 1920, "height": 1080},
            extra_http_headers={"Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8"})
        home_page = context.new_page()
        try:
            resp = home_page.goto(WARMUP_URL, wait_until="networkidle",
                                  timeout=GOTO_TIMEOUT_MS)
            warmup_status = resp.status if resp else None
            home_page.wait_for_timeout(3000)
            log.info(f"暖機頁載入完成：HTTP {warmup_status} "
                     f"{home_page.title()!r}")
        except Exception as e:
            log.warning(f"暖機頁載入失敗（續抓資料檔）：{type(e).__name__}: {e}")
        page = context.new_page()
        entries = [fetch_one(page, home_page, s, now, root_dir)
                   for s in selected]
        browser.close()
    browser_duration = round(time.time() - browser_started, 1)
    log.info(f"瀏覽器單輪耗時 {browser_duration} 秒"
             f"（always 組門檻：穩定 5 分鐘內）")
    return write_manifest(root_dir, "www-browser", group, now, started,
                          entries,
                          extra={"browser_duration_secs": browser_duration,
                                 "warmup_status": warmup_status})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default="always",
                    choices=["always", "hourly", "daily", "weekly", "all"])
    ap.add_argument("--root", default=".",
                    help="repo 根目錄（data/manifest/heartbeat 落點）")
    args = ap.parse_args()
    run(args.group, Path(args.root))
    sys.exit(0)
