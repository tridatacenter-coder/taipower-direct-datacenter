"""
box_upload.py — 把本機暫存 out/ 直上 Box 交換區 datacenter-github，並寫心跳。

落點（研一所確認）：公司 Box 交換區 datacenter-github/
  data/<key>/<檔名>     抓到的資料檔（不 commit 進 git）
  manifest/manifest_<run_id>_<group>.json
  heartbeat/heartbeat_<run_id>_<group>.json（每輪必寫，含失敗清單）

認證介面（token 取得方式未定，先留介面）：
  環境變數 BOX_ACCESS_TOKEN（Actions Secrets 注入）。
  預設 folder id 可用 BOX_DATA_FOLDER_ID／BOX_HEARTBEAT_FOLDER_ID／
  BOX_MANIFEST_FOLDER_ID 覆寫。
  缺 token 或上傳失敗：如實 exit 2（workflow 會把 out/ 存 Actions
  artifact 短保留並讓 job 失敗告警），絕不假裝上傳成功。
  TODO（待定案）：Box token 取得方式——長期 access token 會過期，
  正式上線前需定案（例如 Box 應用程式 OAuth refresh token 或
  企業 JWT 應用），屆時在此模組加換 token 邏輯，secrets 名稱再補。

Box API：POST https://upload.box.com/api/2.0/files/content（multipart）
同名檔案已存在回 409，改用 POST /files/{id}/content 上傳新版本；
內容 sha1 相同則視為已上傳、跳過（去重）。
"""

import argparse
import hashlib
import json
import logging
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger(__name__)

TAIPEI = timezone(timedelta(hours=8))
API = "https://api.box.com/2.0"
UPLOAD_API = "https://upload.box.com/api/2.0"

DEFAULT_FOLDERS = {
    "data": "450259213949",
    "heartbeat": "450258169266",
    "manifest": "450253921267",
}


class BoxError(Exception):
    pass


class BoxClient:
    def __init__(self, token):
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {token}"

    def _check(self, resp, what):
        if resp.status_code >= 400:
            raise BoxError(f"{what} HTTP {resp.status_code}: {resp.text[:300]}")
        return resp

    def find_child_folder(self, parent_id, name):
        r = self.session.get(
            f"{API}/folders/{parent_id}/items",
            params={"fields": "id,name,type", "limit": 1000}, timeout=30)
        self._check(r, f"list folder {parent_id}")
        for e in r.json().get("entries", []):
            if e.get("type") == "folder" and e.get("name") == name:
                return e["id"]
        return None

    def ensure_folder(self, parent_id, name):
        fid = self.find_child_folder(parent_id, name)
        if fid:
            return fid
        r = self.session.post(f"{API}/folders", timeout=30, json={
            "name": name, "parent": {"id": str(parent_id)}})
        if r.status_code == 409:  # 並行建立，重新查
            fid = self.find_child_folder(parent_id, name)
            if fid:
                return fid
        self._check(r, f"create folder {name}")
        return r.json()["id"]

    def upload(self, folder_id, path):
        """上傳單檔；同名同內容跳過，同名不同內容上傳新版本。
        回傳 "uploaded" / "skipped-same" / "new-version"。"""
        data = path.read_bytes()
        sha1 = hashlib.sha1(data).hexdigest()
        attrs = json.dumps({"name": path.name, "parent": {"id": str(folder_id)}})
        r = self.session.post(
            f"{UPLOAD_API}/files/content", timeout=120,
            data={"attributes": attrs},
            files={"file": (path.name, data)})
        if r.status_code in (200, 201):
            return "uploaded"
        if r.status_code != 409:
            raise BoxError(f"upload {path.name} HTTP {r.status_code}: {r.text[:300]}")
        # 同名已存在：取既有檔 id 與 sha1
        conflicts = (r.json().get("context_info") or {}).get("conflicts") or []
        if not conflicts:
            raise BoxError(f"upload {path.name} 409 但無 conflicts 資訊")
        existing = conflicts[0]
        if existing.get("sha1") == sha1:
            log.info(f"Box 已有同內容，跳過：{path.name}")
            return "skipped-same"
        r2 = self.session.post(
            f"{UPLOAD_API}/files/{existing['id']}/content", timeout=120,
            data={"attributes": json.dumps({"name": path.name})},
            files={"file": (path.name, data)})
        self._check(r2, f"upload new version {path.name}")
        return "new-version"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out")
    ap.add_argument("--kind", default="service-direct",
                    help="心跳標記來源 workflow，如 service-direct／www-browser")
    args = ap.parse_args()
    out_dir = Path(args.out)
    manifest_path = out_dir / "manifest.json"
    if not manifest_path.exists():
        log.error(f"找不到 {manifest_path}，抓取步驟未完成")
        return 2
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    token = os.environ.get("BOX_ACCESS_TOKEN", "").strip()
    heartbeat = {
        "kind": args.kind,
        "route": manifest.get("route"),
        "run_id": manifest.get("run_id"),
        "group": manifest.get("group"),
        "fetch_started_at": manifest.get("started_at"),
        "fetch_duration_secs": manifest.get("duration_secs"),
        "browser_duration_secs": manifest.get("browser_duration_secs"),
        "counts": manifest.get("counts"),
        "failures": manifest.get("failures"),
        "uploaded_at": datetime.now(TAIPEI).isoformat(),
        "upload": {"status": "not-started", "files": [], "errors": []},
    }
    if not token:
        heartbeat["upload"] = {"status": "failed", "files": [],
                               "errors": ["BOX_ACCESS_TOKEN 未設定（Actions Secrets）"]}
        (out_dir / "heartbeat.json").write_text(
            json.dumps(heartbeat, ensure_ascii=False, indent=2), encoding="utf-8")
        log.error("BOX_ACCESS_TOKEN 未設定，無法上傳 Box；out/ 將存 artifact")
        return 2

    folders = {
        k: os.environ.get(f"BOX_{k.upper()}_FOLDER_ID", v)
        for k, v in DEFAULT_FOLDERS.items()
    }
    client = BoxClient(token)
    errors = []
    uploaded = []
    # 資料檔：out/data/<key>/<檔> → Box data/<key>/
    data_root = out_dir / "data"
    if data_root.exists():
        for key_dir in sorted(p for p in data_root.iterdir() if p.is_dir()):
            try:
                fid = client.ensure_folder(folders["data"], key_dir.name)
            except Exception as e:
                errors.append(f"folder {key_dir.name}: {e}")
                continue
            for f in sorted(key_dir.iterdir()):
                if not f.is_file():
                    continue
                try:
                    result = client.upload(fid, f)
                    uploaded.append({"key": key_dir.name, "name": f.name,
                                     "result": result})
                except Exception as e:
                    errors.append(f"{key_dir.name}/{f.name}: {e}")
    # manifest
    manifest_name = f"manifest_{manifest.get('run_id')}_{manifest.get('group')}.json"
    tmp_manifest = out_dir / manifest_name
    tmp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                            encoding="utf-8")
    try:
        client.upload(folders["manifest"], tmp_manifest)
    except Exception as e:
        errors.append(f"manifest: {e}")

    heartbeat["upload"] = {
        "status": "failed" if errors else "ok",
        "files": uploaded,
        "errors": errors,
    }
    hb_name = f"heartbeat_{manifest.get('run_id')}_{manifest.get('group')}.json"
    hb_path = out_dir / hb_name
    hb_path.write_text(json.dumps(heartbeat, ensure_ascii=False, indent=2),
                       encoding="utf-8")
    (out_dir / "heartbeat.json").write_text(
        json.dumps(heartbeat, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        client.upload(folders["heartbeat"], hb_path)
    except Exception as e:
        errors.append(f"heartbeat: {e}")
        log.error(f"心跳上傳失敗：{e}")

    if errors:
        log.error(f"上傳有 {len(errors)} 項失敗，out/ 將存 artifact：{errors}")
        return 2
    log.info(f"上傳完成：{len(uploaded)} 檔＋manifest＋心跳")
    return 0


if __name__ == "__main__":
    sys.exit(main())
