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
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import pipeline

BASE = Path(__file__).parent
NOTES_DIR = BASE / "notes"
NOTES_DIR.mkdir(exist_ok=True)

app = FastAPI(title="Reel Notes")
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "200"))


@app.middleware("http")
async def password_gate(request: Request, call_next):
    """If APP_PASSWORD is set, every /api call must carry it (the page asks once and remembers)."""
    if APP_PASSWORD and request.url.path.startswith("/api/"):
        given = request.headers.get("x-app-password") or request.query_params.get("pw", "")
        if not hmac.compare_digest(given.encode(), APP_PASSWORD.encode()):
            return JSONResponse({"detail": "Wrong or missing password"}, status_code=401)
    return await call_next(request)


@app.get("/api/ping")
def ping():
    return {"ok": True}

jobs: dict[str, dict] = {}
# One job at a time keeps memory sane (Whisper + video on a laptop).
run_lock = threading.Lock()


def slug(text: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return s[:60] or "reel"


def save_note(result: dict) -> str:
    first = result["notes"].splitlines()[0] if result["notes"] else "reel"
    title = first.lstrip("# ").strip()
    name = f"{datetime.now():%Y-%m-%d_%H%M}_{slug(title)}.md"
    body = result["notes"]
    if result.get("url"):
        body += f"\n\n---\nSource: {result['url']}"
    if result.get("transcript"):
        body += f"\n\n<details><summary>Full transcript</summary>\n\n{result['transcript']}\n\n</details>\n"
    (NOTES_DIR / name).write_text(body, encoding="utf-8")
    return name


def run_job(job_id: str, workdir: Path, **kwargs) -> None:
    job = jobs[job_id]

    def progress(stage: str) -> None:
        job["stage"] = stage

    try:
        progress("Waiting for another reel to finish")
        with run_lock:
            result = pipeline.process(workdir, progress, **kwargs)
        result["file"] = save_note(result)
        job.update(status="done", stage="Done", result=result)
    except Exception as e:
        job.update(status="error", stage="Failed", error=str(e))
    finally:
        job["finished"] = time.time()
        shutil.rmtree(workdir, ignore_errors=True)


@app.post("/api/process")
async def start(url: str = Form(""), caption: str = Form(""), video: UploadFile | None = File(None)):
    url = url.strip()
    if not url and (video is None or not video.filename):
        raise HTTPException(400, "Paste a reel link or choose a video file.")
    if url and not re.match(r"https?://", url):
        raise HTTPException(400, "That doesn't look like a link.")

    workdir = Path(tempfile.mkdtemp(prefix="reel_"))
    kwargs: dict = {"caption": caption.strip()}
    if video is not None and video.filename:
        dest = workdir / ("upload" + Path(video.filename).suffix.lower())
        with dest.open("wb") as f:
            shutil.copyfileobj(video.file, f)
        if dest.stat().st_size > MAX_UPLOAD_MB * 1024 * 1024:
            shutil.rmtree(workdir, ignore_errors=True)
            raise HTTPException(413, f"Video is larger than {MAX_UPLOAD_MB} MB.")
        kwargs["upload"] = dest
    else:
        kwargs["url"] = url

    job_id = uuid.uuid4().hex[:12]
    jobs[job_id] = {"status": "running", "stage": "Starting", "started": time.time()}
    threading.Thread(target=run_job, args=(job_id, workdir), kwargs=kwargs, daemon=True).start()
    return {"id": job_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "Unknown job")
    return JSONResponse(job)


@app.get("/api/notes")
def list_notes():
    files = sorted(NOTES_DIR.glob("*.md"), reverse=True)
    out = []
    for f in files[:100]:
        first = f.read_text(encoding="utf-8").splitlines()[:1]
        out.append({"file": f.name, "title": (first[0].lstrip("# ").strip() if first else f.stem)})
    return out


@app.get("/api/notes/{name}")
def get_note(name: str):
    path = (NOTES_DIR / name).resolve()
    if path.parent != NOTES_DIR.resolve() or not path.exists():
        raise HTTPException(404, "Not found")
    return FileResponse(path, media_type="text/markdown; charset=utf-8", filename=name)


app.mount("/", StaticFiles(directory=BASE / "static", html=True), name="static")


if __name__ == "__main__":
    import uvicorn

    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8000"))
    print(f"\n  Reel Notes running at http://localhost:{port}\n")
    uvicorn.run(app, host=host, port=port)
