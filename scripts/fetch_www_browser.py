"""fetch_www_browser.py — www.taipower.com.tw 多方法並行嘗試抓取。

依董事長 2026-12-23 指示：模擬器、直連、其他方法都放下去跑，
不管哪條通、通了就存。抓 sources.py 中 route="www-browser"
的 23 檔，依 --group 分頻：always（即時 6 檔）／hourly（前日
曲線＋每日尖峰 3 檔）／daily（月報入口頁 8 檔）／weekly
（年度 reserve 6 檔）／all。

每檔依序嘗試以下方法，直到成功為止（逐項容錯，單檔全失敗
只記錄、續抓其他檔；403 照實記錄不假裝成功）：
  1. browser：Playwright headless 真實頁面導航（暖機官網首頁
     後逐檔 page.goto，失敗退回同源頁面內 fetch）
  2. direct：requests 直連（真實 UA、zh-TW headers）
  3. curl-cffi：curl_cffi impersonate Chrome（TLS 指紋模擬；
     未安裝就跳過並記錄）
  4. alt-host-no-www：taipower.com.tw（無 www）同路徑直連
     alt-host-service：service.taipower.com.tw 同路徑直連
  5. http：http:// 明文同路徑直連（轉址照實記錄最終 URL）
不用 Cloudflare Worker、不用任何 proxy 連結、不用密鑰。
manifest entry 記錄成功 method、http_status，以及 attempts
（每種方法的 http_status／error 摘要與耗時），供判斷哪條路通、
哪條被擋。月報入口頁拿到頁面後才抓頁內 PDF（最多 5 個，
PDF 同樣走多方法），找不到 PDF 存頁面本身。

整輪耗時寫入 manifest／心跳的 total_duration_secs，並保留
browser_duration_secs 欄位相容既有判讀（兩者同值：瀏覽器
全程開啟、多方法都在同一輪內跑）。always 組先驗證耗時是否
穩定 5 分鐘內，再決定觸發頻率。
輸出 repo 內 data/<key>/<檔>、manifest/latest-<kind>-<group>.json
與 heartbeat/<kind>-<group>.json，由 workflow commit 回 repo，
datacenter 再定時同步 Box datacenter-github（無 Box 權杖）。
全失敗也 exit 0，結果看 manifest／心跳。
"""

import argparse
import base64
import logging
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse, urlunparse

import requests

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
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "*/*",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
}
PDF_RE = re.compile(r"""["']([^"']+\.pdf(?:\?[^"']*)?)["']""", re.I)
MAX_PDFS_PER_PAGE = 5
GOTO_TIMEOUT_MS = 60000
DIRECT_TIMEOUT = (10, 30)  # (connect, read) 秒


class HttpError(RuntimeError):
    def __init__(self, status, body=b""):
        super().__init__(f"HTTP {status}: {body[:200]!r}")
        self.status = status


class MultiFetchError(RuntimeError):
    """全部方法都失敗；attempts 帶每種方法的結果摘要。"""

    def __init__(self, attempts):
        summary = "; ".join(
            f"{a['method']}="
            + (f"HTTP {a['http_status']}" if a.get("http_status")
               else a.get("error", "fail")[:80])
            for a in attempts)
        super().__init__(f"全部方法失敗：{summary}")
        self.attempts = attempts


def _record(attempts, method, t0, status=None, error=None, note=None):
    a = {"method": method, "http_status": status,
         "error": error, "duration_secs": round(time.time() - t0, 1)}
    if note:
        a["note"] = note
    attempts.append(a)
    return a


# ── 方法 1：瀏覽器模擬真實導航 ──────────────────────────────────────

def _goto_body(page, url):
    """真實頁面導航取 response body，回傳 (status, body bytes)。"""
    resp = page.goto(url, wait_until="domcontentloaded",
                     timeout=GOTO_TIMEOUT_MS)
    if resp is None:
        raise RuntimeError(f"goto 無 response: {url}")
    body = resp.body()
    if not resp.ok:
        raise HttpError(resp.status, body)
    return resp.status, body


def _fetch_in_page(home_page, url):
    """首頁同源頁面內 fetch，回傳 (status, body bytes)。"""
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


def _try_browser(page, home_page, url, attempts):
    """goto，失敗退回頁面內 fetch；成功回 (status, body, method)。"""
    t0 = time.time()
    try:
        status, body = _goto_body(page, url)
        _record(attempts, "browser-goto", t0, status=status)
        return status, body, "browser-goto"
    except Exception as e:
        _record(attempts, "browser-goto", t0,
                status=getattr(e, "status", None),
                error=f"{type(e).__name__}: {e}"[:300])
        log.warning(f"browser-goto 失敗（{type(e).__name__}: {e}），"
                    f"退回頁面內 fetch: {url}")
    t0 = time.time()
    try:
        status, body = _fetch_in_page(home_page, url)
        _record(attempts, "browser-in-page-fetch", t0, status=status)
        return status, body, "browser-in-page-fetch"
    except Exception as e:
        _record(attempts, "browser-in-page-fetch", t0,
                status=getattr(e, "status", None),
                error=f"{type(e).__name__}: {e}"[:300])
        raise


# ── 方法 2／4／5：requests 直連（原主機、替代主機、http 明文）──────

def _try_requests(method, url, attempts):
    t0 = time.time()
    try:
        resp = requests.get(url, headers=HEADERS, timeout=DIRECT_TIMEOUT)
        note = None
        if resp.history or resp.url != url:
            note = (f"redirect {[r.status_code for r in resp.history]}"
                    f" -> {resp.url}")
        if not resp.ok:
            _record(attempts, method, t0, status=resp.status_code,
                    error=f"HTTP {resp.status_code}: "
                          f"{resp.content[:200]!r}", note=note)
            raise HttpError(resp.status_code, resp.content)
        _record(attempts, method, t0, status=resp.status_code, note=note)
        return resp.status_code, resp.content, method
    except HttpError:
        raise
    except Exception as e:
        _record(attempts, method, t0,
                error=f"{type(e).__name__}: {e}"[:300])
        raise


# ── 方法 3：curl_cffi impersonate Chrome（TLS 指紋模擬）────────────

def _try_curl_cffi(url, attempts):
    t0 = time.time()
    try:
        from curl_cffi import requests as cffi_requests
    except ImportError as e:
        _record(attempts, "curl-cffi", t0,
                error=f"skipped: curl_cffi 未安裝 ({e})"[:300])
        raise
    try:
        resp = cffi_requests.get(url, headers=HEADERS,
                                 impersonate="chrome", timeout=30)
        if not (200 <= resp.status_code < 300):
            _record(attempts, "curl-cffi", t0, status=resp.status_code,
                    error=f"HTTP {resp.status_code}: "
                          f"{resp.content[:200]!r}")
            raise HttpError(resp.status_code, resp.content)
        _record(attempts, "curl-cffi", t0, status=resp.status_code)
        return resp.status_code, resp.content, "curl-cffi"
    except HttpError:
        raise
    except Exception as e:
        _record(attempts, "curl-cffi", t0,
                status=getattr(getattr(e, "response", None),
                               "status_code", None),
                error=f"{type(e).__name__}: {e}"[:300])
        raise


# ── 多方法依序嘗試 ──────────────────────────────────────────────────

def _alt_urls(url):
    """替代主機同路徑 URL；非 www 主機回空清單。"""
    p = urlparse(url)
    if p.hostname != "www.taipower.com.tw":
        return []
    return [
        ("alt-host-no-www",
         urlunparse(p._replace(netloc="taipower.com.tw"))),
        ("alt-host-service",
         urlunparse(p._replace(netloc="service.taipower.com.tw"))),
    ]


def _get(page, home_page, url):
    """依序嘗試全部方法直到成功。

    回傳 (status, body, method, attempts)；全失敗拋 MultiFetchError
    （帶 attempts），403 等照實記錄在 attempts 裡。
    """
    attempts = []
    tries = [
        lambda: _try_browser(page, home_page, url, attempts),
        lambda: _try_requests("direct", url, attempts),
        lambda: _try_curl_cffi(url, attempts),
    ]
    tries += [lambda m=m, u=u: _try_requests(m, u, attempts)
              for m, u in _alt_urls(url)]
    p = urlparse(url)
    if p.scheme == "https":
        http_url = urlunparse(p._replace(scheme="http"))
        tries.append(lambda: _try_requests("http", http_url, attempts))
    for try_one in tries:
        try:
            status, body, method = try_one()
            return status, body, method, attempts
        except Exception:
            continue
    raise MultiFetchError(attempts)


def fetch_file(page, home_page, source, now, root_dir):
    status, body, method, attempts = _get(page, home_page, source["url"])
    name = filename_for(source, body.decode("utf-8", "replace"), now)
    return ([save_file(root_dir, source["key"], name, body)],
            status, method, attempts)


def fetch_page(page, home_page, source, now, root_dir):
    """月報入口頁：多方法拿到頁面後抓頁內 PDF，找不到存頁面本身。"""
    status, html_bytes, method, attempts = _get(
        page, home_page, source["url"])
    date7 = roc_date(now)
    hrefs = []
    for h in PDF_RE.findall(html_bytes.decode("utf-8", "replace")):
        full = urljoin(source["url"], h)
        if full not in hrefs:
            hrefs.append(full)
    if not hrefs:
        log.warning(f"{source['key']}：頁面裡沒找到 PDF 連結，改存頁面本身")
        return ([save_file(root_dir, source["key"], f"{date7}.html",
                           html_bytes)], None, status, method, attempts)
    files, errors = [], []
    for i, pdf_url in enumerate(hrefs[:MAX_PDFS_PER_PAGE]):
        try:
            _, body, pdf_method, _ = _get(page, home_page, pdf_url)
            log.info(f"{source['key']} PDF {i + 1} 成功 via {pdf_method}")
        except Exception as e:
            errors.append(f"{type(e).__name__}: {e}")
            continue
        name = f"{date7}.pdf" if len(hrefs) == 1 else f"{date7}_{i + 1}.pdf"
        files.append(save_file(root_dir, source["key"], name, body))
    if not files:
        raise RuntimeError("; ".join(errors))
    return (files, ("; ".join(errors) if errors else None),
            status, method, attempts)


def fetch_one(page, home_page, source, now, root_dir):
    """抓單一來源，回傳 manifest entry；失敗不拋例外。

    entry 記 method（成功方法，全失敗為 None）、http_status
    （成功狀態；全失敗為最後一個有狀態碼的方法）與 attempts
    （每種方法的 http_status／error 摘要）。
    """
    t0 = time.time()
    try:
        if source.get("kind") == "page":
            files, error, status, method, attempts = fetch_page(
                page, home_page, source, now, root_dir)
        else:
            files, status, method, attempts = fetch_file(
                page, home_page, source, now, root_dir)
            error = None
        log.info(f"{source['key']} 成功 HTTP {status} via {method} "
                 f"{sum(f['bytes'] for f in files)} bytes")
        e = entry(source["key"], "ok", files=files, error=error,
                  duration_secs=time.time() - t0)
        e["http_status"] = status
        e["method"] = method
        e["attempts"] = attempts
        return e
    except Exception as e:
        attempts = getattr(e, "attempts", [])
        log.error(f"{source['key']} 失敗：{e}")
        ent = entry(source["key"], "fail",
                    error=f"{type(e).__name__}: {e}"[:1000],
                    duration_secs=time.time() - t0)
        ent["method"] = None
        ent["http_status"] = next(
            (a["http_status"] for a in reversed(attempts)
             if a.get("http_status")), None)
        ent["attempts"] = attempts
        return ent


def run(group, root_dir):
    from playwright.sync_api import sync_playwright

    now = datetime.now(TAIPEI)
    started = time.time()
    selected = select("www-browser", group)
    entries = []
    warmup_status = None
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
    total_duration = round(time.time() - started, 1)
    log.info(f"整輪耗時 {total_duration} 秒（多方法依序嘗試；"
             f"always 組門檻：穩定 5 分鐘內）")
    return write_manifest(
        root_dir, "www-browser", group, now, started, entries,
        extra={"browser_duration_secs": total_duration,
               "total_duration_secs": total_duration,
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
