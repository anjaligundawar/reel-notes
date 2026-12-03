"""Storage for saved reels, their pictures, folders and the profile.

SupabaseStore is used when SUPABASE_URL and SUPABASE_SERVICE_KEY are set (deployed app);
otherwise LocalStore keeps everything in ./data (local use and tests).
"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_FOLDERS = ["Recipe", "Decoration", "Tech", "Fitness"]
SUMMARY_FIELDS = ("id", "created_at", "folder", "title", "tldr", "author", "author_handle", "url")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def summary(reel: dict) -> dict:
    s = {k: reel.get(k, "") for k in SUMMARY_FIELDS}
    s["thumb"] = "thumb.jpg"
    return s


class LocalStore:
    def __init__(self, root: Path):
        self.root = root
        (root / "reels").mkdir(parents=True, exist_ok=True)

    def _dir(self, rid: str) -> Path:
        d = (self.root / "reels" / rid).resolve()
        if d.parent != (self.root / "reels").resolve():
            raise KeyError(rid)
        return d

    # reels
    def save_reel(self, reel: dict, images: dict[str, bytes]) -> None:
        d = self._dir(reel["id"])
        d.mkdir(parents=True, exist_ok=True)
        for name, data in images.items():
            (d / name).write_bytes(data)
        (d / "reel.json").write_text(json.dumps(reel, ensure_ascii=False), encoding="utf-8")

    def put_image(self, rid: str, name: str, data: bytes) -> None:
        d = self._dir(rid)
        d.mkdir(parents=True, exist_ok=True)
        (d / Path(name).name).write_bytes(data)

    def list_reels(self) -> list[dict]:
        out = []
        for f in (self.root / "reels").glob("*/reel.json"):
            out.append(summary(json.loads(f.read_text(encoding="utf-8"))))
        return sorted(out, key=lambda r: r["created_at"], reverse=True)

    def get_reel(self, rid: str) -> dict | None:
        f = self._dir(rid) / "reel.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None

    def update_reel(self, rid: str, changes: dict) -> dict | None:
        reel = self.get_reel(rid)
        if reel is None:
            return None
        reel.update(changes)
        (self._dir(rid) / "reel.json").write_text(json.dumps(reel, ensure_ascii=False), encoding="utf-8")
        return reel

    def delete_reel(self, rid: str) -> None:
        shutil.rmtree(self._dir(rid), ignore_errors=True)

    def get_image(self, rid: str, name: str) -> bytes | None:
        f = self._dir(rid) / Path(name).name
        return f.read_bytes() if f.exists() else None

    # settings (profile, folder list)
    def get_setting(self, key: str, default=None):
        f = self.root / "settings.json"
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        return data.get(key, default)

    def set_setting(self, key: str, value) -> None:
        f = self.root / "settings.json"
        data = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        data[key] = value
        f.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class SupabaseStore:
    BUCKET = "reel-images"

    def __init__(self, url: str, key: str):
        import requests

        self.http = requests.Session()
        self.url = url.rstrip("/")
        self.http.headers["apikey"] = key
        if key.startswith("eyJ"):  # legacy JWT service_role key; new sb_secret_ keys go in apikey only
            self.http.headers["Authorization"] = f"Bearer {key}"

    def _rest(self, method: str, path: str, **kw):
        r = self.http.request(method, f"{self.url}/rest/v1/{path}", timeout=30, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"Supabase error {r.status_code}: {r.text[:300]}")
        return r

    # reels
    def put_image(self, rid: str, name: str, data: bytes) -> None:
        r = self.http.post(
            f"{self.url}/storage/v1/object/{self.BUCKET}/{rid}/{Path(name).name}",
            data=data, headers={"Content-Type": "image/jpeg", "x-upsert": "true"}, timeout=60,
        )
        if r.status_code >= 400:
            raise RuntimeError(f"Supabase storage error {r.status_code}: {r.text[:300]}")

    def save_reel(self, reel: dict, images: dict[str, bytes]) -> None:
        for name, data in images.items():
            self.put_image(reel["id"], name, data)
        row = {"id": reel["id"], "created_at": reel["created_at"], "folder": reel["folder"],
               "title": reel["title"], "data": reel}
        self._rest("POST", "reels", json=row, headers={"Prefer": "resolution=merge-duplicates"})

    def list_reels(self) -> list[dict]:
        sel = "id,created_at,folder,title,tldr:data->>tldr,author:data->>author,author_handle:data->>author_handle,url:data->>url"
        rows = self._rest("GET", f"reels?select={sel}&order=created_at.desc&limit=1000").json()
        for r in rows:
            r["thumb"] = "thumb.jpg"
            for k in ("tldr", "author", "author_handle", "url"):
                r[k] = r.get(k) or ""
        return rows

    def get_reel(self, rid: str) -> dict | None:
        rows = self._rest("GET", "reels", params={"id": f"eq.{rid}", "select": "data,folder,title"}).json()
        if not rows:
            return None
        reel = rows[0]["data"]
        reel["folder"], reel["title"] = rows[0]["folder"], rows[0]["title"]
        return reel

    def update_reel(self, rid: str, changes: dict) -> dict | None:
        reel = self.get_reel(rid)
        if reel is None:
            return None
        reel.update(changes)
        self._rest("PATCH", "reels", params={"id": f"eq.{rid}"},
                   json={"folder": reel["folder"], "title": reel["title"], "data": reel})
        return reel

    def delete_reel(self, rid: str) -> None:
        reel = self.get_reel(rid)
        if reel:
            names = ["thumb.jpg"] + [p["file"] for p in reel.get("pictures", [])]
            self.http.delete(f"{self.url}/storage/v1/object/{self.BUCKET}",
                             json={"prefixes": [f"{rid}/{n}" for n in names]}, timeout=30)
        self._rest("DELETE", "reels", params={"id": f"eq.{rid}"})

    def get_image(self, rid: str, name: str) -> bytes | None:
        r = self.http.get(f"{self.url}/storage/v1/object/{self.BUCKET}/{rid}/{Path(name).name}", timeout=30)
        return r.content if r.status_code == 200 else None

    # settings
    def get_setting(self, key: str, default=None):
        rows = self._rest("GET", "settings", params={"key": f"eq.{key}", "select": "value"}).json()
        return rows[0]["value"] if rows else default

    def set_setting(self, key: str, value) -> None:
        self._rest("POST", "settings", json={"key": key, "value": value},
                   headers={"Prefer": "resolution=merge-duplicates"})


def get_store():
    url, key = os.environ.get("SUPABASE_URL", "").strip(), os.environ.get("SUPABASE_SERVICE_KEY", "").strip()
    if url and key:
        return SupabaseStore(url, key)
    return LocalStore(Path(os.environ.get("DATA_DIR", Path(__file__).parent / "data")))
