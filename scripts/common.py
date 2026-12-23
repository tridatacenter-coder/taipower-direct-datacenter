"""common.py — 兩條路線共用：民國年檔名、存檔、manifest、心跳。

落點（2026-12-23 董事長定案）：Box 為個人免費、沒有 Box 權杖，
資料直接 commit 回本 repo，datacenter 再定時同步到 Box
datacenter-github。輸出約定（repo 根目錄下）：
  data/<key>/<檔名>                    抓到的資料檔
  manifest/latest-<kind>-<group>.json  本輪逐項結果（ok/fail、
                                       檔名、位元組、sha256、
                                       失敗原因、耗時），覆寫最新
  heartbeat/<kind>-<group>.json        本輪心跳（成功／失敗數、
                                       失敗清單、耗時、
                                       browser_duration_secs），
                                       覆寫最新
manifest／心跳只覆寫最新版、不逐輪新增檔案：每輪 commit 的 git
歷史即完整歷史紀錄，避免 repo 檔案數無限膨脹；檔名帶 group，
always／daily 等分組互不覆蓋、平行跑也不撞檔。
逐項容錯：單項失敗只記錄在 manifest，續抓其他項；成功項照常
commit 不等失敗項；失敗清單進 manifest 與心跳，下一輪同分組重試。
"""

import hashlib
import json
import logging
import re
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

TAIPEI = timezone(timedelta(hours=8))


# ── 民國年檔名（保留舊規則：即時檔 11 碼、日期檔 7 碼）──────────────

def _roc(year, month, day, hour=None, minute=None):
    y = int(year)
    if y > 1000:
        y -= 1911
    base = f"{y:03d}{month}{day}"
    return base if hour is None else f"{base}{hour}{minute}"


_TS_PATTERNS = [
    (r"(\d{3})\.(\d{2})\.(\d{2})[^\d]*(\d{2}):(\d{2})", True),
    (r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})", True),
    (r"(\d{4})/(\d{2})/(\d{2})[^\d]*(\d{2}):(\d{2})", True),
    (r"(\d{4})-(\d{2})-(\d{2})", False),
    (r"(\d{3})\.(\d{2})\.(\d{2})", False),
    (r"(\d{4})/(\d{2})/(\d{2})", False),
]


def _content_timestamp(text, last=False):
    """從內容找時間戳，回傳民國年字串（11 碼或 7 碼），找不到回 None。"""
    for pat, has_time in _TS_PATTERNS:
        hits = list(re.finditer(pat, text))
        if hits:
            g = (hits[-1] if last else hits[0]).groups()
            return _roc(*g) if has_time else _roc(g[0], g[1], g[2])
    return None


def filename_for(source, text, now):
    if source.get("name") == "fixed":
        return source["url"].rsplit("/", 1)[-1]
    if source["key"] == "region_flow":
        start = re.search(r'"START_DATE"\s*:\s*"(\d{4})-(\d{2})-(\d{2})', text)
        end = re.search(r'"END_DATE"\s*:\s*"(\d{4})-(\d{2})-(\d{2})', text)
        if start and end:
            return (f"{_roc(*start.groups())}-{_roc(*end.groups())}"
                    f".{source['ext']}")
    ts = _content_timestamp(text, last=(source.get("ts") == "last"))
    if ts is None:
        log.info(f"{source['key']}：內容無時間戳，改用抓取時間")
        ts = _roc(now.year, f"{now.month:02d}", f"{now.day:02d}",
                  f"{now.hour:02d}", f"{now.minute:02d}")
    if source.get("name") == "date":
        ts = ts[:7]
    return f"{ts}.{source['ext']}"


def roc_date(now):
    return _roc(now.year, f"{now.month:02d}", f"{now.day:02d}")


# ── 存檔與 manifest／心跳 ────────────────────────────────────────────

def save_file(root_dir, key, name, data):
    """存到 repo 內 data/<key>/<name>；同名同內容寫入不產生 git 變更，
    同名不同內容覆寫，舊版留在 git 歷史。"""
    d = Path(root_dir) / "data" / key
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)
    return {"name": name, "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}


def entry(key, status, files=None, error=None, duration_secs=None):
    e = {"key": key, "status": status, "files": files or [], "error": error}
    if duration_secs is not None:
        e["duration_secs"] = round(duration_secs, 1)
    return e


def write_manifest(root_dir, route, group, now, started, entries, extra=None):
    """寫 manifest/latest-<kind>-<group>.json 與
    heartbeat/<kind>-<group>.json（皆覆寫最新，歷史在 git 紀錄）。"""
    entries = sorted(entries, key=lambda e: e["key"])
    counts = {"ok": 0, "skip": 0, "fail": 0}
    for e in entries:
        counts[e["status"]] += 1
    manifest = {
        "run_id": now.strftime("%Y%m%d-%H%M%S"),
        "route": route,
        "group": group,
        "started_at": now.isoformat(),
        "duration_secs": round(time.time() - started, 1),
        "counts": counts,
        "failures": [e["key"] for e in entries if e["status"] == "fail"],
        "entries": entries,
    }
    if extra:
        manifest.update(extra)
    root_dir = Path(root_dir)
    manifest_dir = root_dir / "manifest"
    heartbeat_dir = root_dir / "heartbeat"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    heartbeat_dir.mkdir(parents=True, exist_ok=True)
    manifest_name = f"latest-{route}-{group}.json"
    (manifest_dir / manifest_name).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    heartbeat = {
        "run_id": manifest["run_id"],
        "route": route,
        "group": group,
        "started_at": manifest["started_at"],
        "duration_secs": manifest["duration_secs"],
        "counts": counts,
        "failures": manifest["failures"],
        "manifest": f"manifest/{manifest_name}",
    }
    if extra and "browser_duration_secs" in extra:
        heartbeat["browser_duration_secs"] = extra["browser_duration_secs"]
    if extra and "total_duration_secs" in extra:
        heartbeat["total_duration_secs"] = extra["total_duration_secs"]
    (heartbeat_dir / f"{route}-{group}.json").write_text(
        json.dumps(heartbeat, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info(f"完成：成功 {counts['ok']} / 失敗 {counts['fail']}，"
             f"耗時 {manifest['duration_secs']} 秒")
    return manifest
