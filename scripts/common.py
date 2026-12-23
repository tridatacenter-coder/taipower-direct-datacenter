"""common.py — 兩條路線共用：民國年檔名、存檔、manifest。

輸出約定（box_upload.py 依此上傳）：
  out/data/<key>/<檔名>   抓到的資料檔
  out/manifest.json       本輪逐項結果（ok/fail、檔名、位元組、
                          sha256、失敗原因、耗時）
逐項容錯：單項失敗只記錄在 manifest，續抓其他項；成功項照常
上傳不等失敗項；失敗清單進 manifest 與心跳，下一輪同分組重試。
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


# ── 存檔與 manifest ──────────────────────────────────────────────────

def save_file(out_dir, key, name, data):
    d = Path(out_dir) / "data" / key
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)
    return {"name": name, "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}


def entry(key, status, files=None, error=None, duration_secs=None):
    e = {"key": key, "status": status, "files": files or [], "error": error}
    if duration_secs is not None:
        e["duration_secs"] = round(duration_secs, 1)
    return e


def write_manifest(out_dir, route, group, now, started, entries, extra=None):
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
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info(f"完成：成功 {counts['ok']} / 失敗 {counts['fail']}，"
             f"耗時 {manifest['duration_secs']} 秒")
    return manifest
