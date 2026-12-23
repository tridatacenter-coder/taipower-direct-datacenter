"""fetch_service_direct.py — service.taipower.com.tw 直連抓取。

依董事長 2026-12-23 指示：service 走直連、www 走瀏覽器模擬
（見 fetch_www_browser.py），www 不再直連探測。
本程式只抓 sources.py 中 route="service-direct" 的來源
（目前 region_power always、region_flow daily 兩檔；
service＋月報組完整清單待研一所補，見 SERVICE_GROUP.md）。

逐項容錯：單項逾時／HTTP 錯誤只記錄、續抓其他項；403 不重試
（同 IP 重試無用），逾時與其他錯誤重試 1 次。
timeout connect 10 秒／read 120 秒（2026-12-23 首跑實測：
region_flow 成功耗時 67.7 秒、region_power read timeout=30 逾時，
service 端回應慢，read 上限拉長至 120 秒）。全失敗也 exit 0，
結果看 manifest／心跳，不寄失敗通知信。
輸出 repo 內 data/<key>/<檔>、manifest/latest-<kind>-<group>.json
與 heartbeat/<kind>-<group>.json，由 workflow commit 回 repo，
datacenter 再定時同步 Box datacenter-github（無 Box 權杖）。
不需環境變數、不需 token。
"""

import argparse
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).parent))
from common import TAIPEI, entry, filename_for, save_file, write_manifest  # noqa: E402
from sources import select  # noqa: E402

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/139.0.0.0 Safari/537.36",
    "Accept": "*/*",
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
}


def fetch_one(source, now, root_dir):
    """抓單一來源，回傳 manifest entry；失敗不拋例外。"""
    t0 = time.time()
    timeout = (10, 120)  # (connect, read)；首跑實測 service 回應慢
    last_err = "unknown"
    for attempt in (1, 2):
        try:
            resp = requests.get(source["url"], headers=HEADERS,
                                timeout=timeout)
            resp.raise_for_status()
            name = filename_for(source, resp.text, now)
            f = save_file(root_dir, source["key"], name, resp.content)
            log.info(f"{source['key']} 成功 {len(resp.content)} bytes")
            return entry(source["key"], "ok", files=[f],
                         duration_secs=time.time() - t0)
        except requests.HTTPError as e:
            last_err = f"HTTP {e.response.status_code}: {e.response.text[:200]!r}"
            log.warning(f"{source['key']} {last_err}")
            if e.response.status_code == 403:
                break
        except (requests.Timeout, requests.ConnectionError) as e:
            # 逾時／連線錯誤重試 1 次（attempt 2），逐項容錯不中斷整輪
            last_err = f"{type(e).__name__}: {e}"
            log.warning(f"{source['key']} 第 {attempt} 次逾時/連線錯誤: {e}")
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
            log.warning(f"{source['key']} 連線錯誤: {e}")
        if attempt == 1:
            time.sleep(3)
    return entry(source["key"], "fail", error=last_err,
                 duration_secs=time.time() - t0)


def run(group, root_dir):
    now = datetime.now(TAIPEI)
    started = time.time()
    selected = select("service-direct", group)
    entries = [fetch_one(s, now, root_dir) for s in selected]
    return write_manifest(root_dir, "service-direct", group, now, started,
                          entries)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", default="always",
                    choices=["always", "daily", "all"])
    ap.add_argument("--root", default=".",
                    help="repo 根目錄（data/manifest/heartbeat 落點）")
    args = ap.parse_args()
    run(args.group, Path(args.root))
    sys.exit(0)
