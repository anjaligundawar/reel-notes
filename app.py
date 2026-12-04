"""Reel Notes web app. Run: python app.py  then open http://localhost:8000"""

from __future__ import annotations

import hmac
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import unquote

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

import pipeline
from store import DEFAULT_FOLDERS, get_store, now_iso

BASE = Path(__file__).parent
APP_PASSWORD = os.environ.get("APP_PASSWORD", "").strip()


def _norm_pw(value: str) -> bytes:
    """Forgiving match for a personal gate: ignore surrounding spaces, letter case and iPhone smart quotes."""
    value = value.strip().casefold()
    for a, b in (("\u2019", "'"), ("\u2018", "'"), ("\u201c", '"'), ("\u201d", '"'), ("\u2014", "--"), ("\u2013", "-")):
        value = value.replace(a, b)
    return value.encode()
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "200"))

app = FastAPI(title="Reel Notes")
store = get_store()
jobs: dict[str, dict] = {}
run_lock = threading.Lock()  # one reel at a time keeps memory low on small servers


@app.middleware("http")
async def password_gate(request: Request, call_next):
    """If APP_PASSWORD is set, every /api call must carry it (the page asks once and remembers)."""
    if APP_PASSWORD and request.url.path.startswith("/api/"):
        # The page sends the password URL-encoded so any character (emoji, accents) survives the header.
        given = unquote(request.headers.get("x-app-password", "")) or request.query_params.get("pw", "")
        if not hmac.compare_digest(_norm_pw(given), _norm_pw(APP_PASSWORD)):
            return JSONResponse({"detail": "Wrong or missing password"}, status_code=401)
    return await call_next(request)


@app.get("/api/ping")
def ping():
    return {"ok": True}


def clean_folder(name: str) -> str:
    name = re.sub(r"\s+", " ", (name or "").strip())[:30]
    if not name:
        raise HTTPException(400, "Folder name can't be empty.")
    return name


def folder_names() -> list[str]:
    saved = store.get_setting("folders", None) or list(DEFAULT_FOLDERS)
    used = [r["folder"] for r in reversed(store.list_reels())]  # oldest first
    out: list[str] = []
    for n in saved + used:
        if n and n.lower() not in (x.lower() for x in out):
            out.append(n)
    return out


# ---------------------------------------------------------------- processing


def run_job(job_id: str, workdir: Path, **kwargs) -> None:
    job = jobs[job_id]

    def progress(stage: str) -> None:
        job["stage"] = stage

    try:
        progress("Waiting for another reel to finish")
        with run_lock:
            out = pipeline.process(workdir, progress, folders=folder_names(), **kwargs)
            reel = out["reel"]
            # Match an existing folder regardless of case, so "recipe" lands in "Recipe".
            for f in folder_names():
                if f.lower() == reel["folder"].lower():
                    reel["folder"] = f
            reel["id"] = uuid.uuid4().hex[:10]
            reel["created_at"] = now_iso()
            progress("Saving")
            store.save_reel(reel, out["images"])
            add_folder(reel["folder"])  # remember new folders in the order they were added
        job.update(status="done", stage="Done", reel_id=reel["id"], folder=reel["folder"])
    except Exception as e:
        job.update(status="error", stage="Failed", error=str(e))
    finally:
        job["finished"] = time.time()
        shutil.rmtree(workdir, ignore_errors=True)


@app.post("/api/process")
async def start(url: str = Form(""), caption: str = Form(""), video: UploadFile | None = File(None)):
    url = url.strip()
    has_video = video is not None and bool(video.filename)
    if not url and not has_video:
        raise HTTPException(400, "Paste a reel link or choose a video file.")
    if url and not re.match(r"https?://", url):
        raise HTTPException(400, "That doesn't look like a link.")

    workdir = Path(tempfile.mkdtemp(prefix="reel_"))
    kwargs: dict = {"caption": caption.strip(), "url": url or None}
    if has_video:
        dest = workdir / ("upload" + Path(video.filename).suffix.lower())
        with dest.open("wb") as f:
            shutil.copyfileobj(video.file, f)
        if dest.stat().st_size > MAX_UPLOAD_MB * 1024 * 1024:
            shutil.rmtree(workdir, ignore_errors=True)
            raise HTTPException(413, f"Video is larger than {MAX_UPLOAD_MB} MB.")
        kwargs["upload"] = dest

    job_id = uuid.uuid4().hex[:12]
    jobs[job_id] = {"status": "running", "stage": "Starting", "started": time.time()}
    threading.Thread(target=run_job, args=(job_id, workdir), kwargs=kwargs, daemon=True).start()
    return {"id": job_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Unknown job")
    return job


# ---------------------------------------------------------------- library


@app.get("/api/library")
def library():
    """Everything the home screen needs: folders with counts and up to 4 thumbnails each."""
    reels = store.list_reels()
    folders = []
    for name in folder_names():
        inside = [r for r in reels if r["folder"].lower() == name.lower()]
        folders.append({"name": name, "count": len(inside), "thumbs": [r["id"] for r in inside[:4]]})
    return {"folders": folders, "reels": reels}


@app.post("/api/folders")
def add_folder(name: str = Body(..., embed=True)):
    name = clean_folder(name)
    names = store.get_setting("folders", None) or list(DEFAULT_FOLDERS)
    if name.lower() not in (n.lower() for n in names):
        names.append(name)
        store.set_setting("folders", names)
    return {"ok": True}


@app.patch("/api/folders/{old}")
def rename_folder(old: str, name: str = Body(..., embed=True)):
    new = clean_folder(name)
    names = store.get_setting("folders", None) or list(DEFAULT_FOLDERS)
    names = [new if n.lower() == old.lower() else n for n in names]
    if new not in names:
        names.append(new)
    store.set_setting("folders", names)
    for r in store.list_reels():
        if r["folder"].lower() == old.lower():
            store.update_reel(r["id"], {"folder": new})
    return {"ok": True}


@app.delete("/api/folders/{name}")
def delete_folder(name: str):
    if any(r["folder"].lower() == name.lower() for r in store.list_reels()):
        raise HTTPException(400, "Move or delete the reels in this folder first.")
    names = store.get_setting("folders", None) or list(DEFAULT_FOLDERS)
    store.set_setting("folders", [n for n in names if n.lower() != name.lower()])
    return {"ok": True}


@app.get("/api/reels/{rid}")
def get_reel(rid: str):
    reel = store.get_reel(rid)
    if not reel:
        raise HTTPException(404, "Not found")
    return reel


@app.patch("/api/reels/{rid}")
def update_reel(rid: str, changes: dict = Body(...)):
    allowed = {}
    if "folder" in changes:
        allowed["folder"] = clean_folder(changes["folder"])
    if "title" in changes and str(changes["title"]).strip():
        allowed["title"] = str(changes["title"]).strip()[:120]
    reel = store.update_reel(rid, allowed)
    if not reel:
        raise HTTPException(404, "Not found")
    if "folder" in allowed:
        add_folder(allowed["folder"])
    return reel


@app.post("/api/reels/{rid}/pictures")
async def add_picture(rid: str, image: UploadFile = File(...), caption: str = Form("")):
    """Your own photo for a reel. The page shrinks it to a JPEG before uploading."""
    reel = store.get_reel(rid)
    if not reel:
        raise HTTPException(404, "Not found")
    data = await image.read()
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(413, "That photo is too big.")
    if not data.startswith(b"\xff\xd8"):
        raise HTTPException(400, "Please upload a JPEG photo.")
    name = f"user{uuid.uuid4().hex[:8]}.jpg"
    store.put_image(rid, name, data)
    pics = reel.get("pictures", []) + [{"file": name, "caption": caption.strip()[:120], "mine": True}]
    return store.update_reel(rid, {"pictures": pics})


@app.delete("/api/reels/{rid}/pictures/{name}")
def remove_picture(rid: str, name: str):
    reel = store.get_reel(rid)
    if not reel:
        raise HTTPException(404, "Not found")
    return store.update_reel(rid, {"pictures": [p for p in reel.get("pictures", []) if p["file"] != name]})


@app.delete("/api/reels/{rid}")
def delete_reel(rid: str):
    store.delete_reel(rid)
    return {"ok": True}


@app.get("/api/reels/{rid}/markdown")
def reel_markdown(rid: str, download: int = 0):
    reel = store.get_reel(rid)
    if not reel:
        raise HTTPException(404, "Not found")
    headers = {}
    if download:
        fname = re.sub(r"[^a-zA-Z0-9]+", "-", reel["title"].lower()).strip("-")[:60] or "reel"
        headers["Content-Disposition"] = f'attachment; filename="{fname}.md"'
    return PlainTextResponse(pipeline.to_markdown(reel), media_type="text/markdown; charset=utf-8", headers=headers)


@app.get("/api/reels/{rid}/img/{name}")
def reel_image(rid: str, name: str):
    try:
        data = store.get_image(rid, name)
    except KeyError:
        data = None
    if data is None:
        raise HTTPException(404, "Not found")
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=604800"})


# ---------------------------------------------------------------- profile


EMPTY_PROFILE = {"name": "", "instagram": "", "bio": ["", "", ""], "avatar": ""}


@app.get("/api/profile")
def get_profile():
    return {**EMPTY_PROFILE, **(store.get_setting("profile", None) or {})}


@app.put("/api/profile")
def put_profile(profile: dict = Body(...)):
    current = get_profile()
    value = dict(current)
    if "name" in profile:
        value["name"] = str(profile["name"]).strip()[:40]
    if "instagram" in profile:
        value["instagram"] = re.sub(r"[^a-zA-Z0-9._]", "", str(profile["instagram"]).replace("@", ""))[:30]
    if "bio" in profile and isinstance(profile["bio"], list):
        value["bio"] = [str(b).strip()[:140] for b in profile["bio"][:3]] + [""] * (3 - len(profile["bio"][:3]))
    if "avatar" in profile:
        av = str(profile["avatar"])
        # small JPEG data URL made by the page (256 px), or "" to go back to the kitsune
        if av and (not av.startswith("data:image/jpeg;base64,") or len(av) > 200_000):
            raise HTTPException(400, "Avatar must be a small JPEG.")
        value["avatar"] = av
    store.set_setting("profile", value)
    return value


app.mount("/", StaticFiles(directory=BASE / "static", html=True), name="static")


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    print(f"\n  Reel Notes running at http://localhost:{port}\n")
    uvicorn.run(app, host=host, port=port)
