"""Reel -> notes pipeline: fetch the video, let Gemini watch and listen to it, save notes + key frames."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import glob
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

# Gemini model (free tier in Google AI Studio). Falls back to the next one if a model is busy or unavailable.
GEMINI_MODELS = [m.strip() for m in os.environ.get(
    "GEMINI_MODEL", "gemini-3.8-flash,gemini-3.5-flash-lite").split(",") if m.strip()]
# Optional Instagram login for yt-dlp (Instagram often blocks anonymous downloads from servers):
#   COOKIES_FROM_BROWSER = "chrome" / "safari" / "firefox"   (local use)
#   INSTAGRAM_COOKIES     = contents of a Netscape cookies.txt  (deployed use)
COOKIES_BROWSER = os.environ.get("COOKIES_FROM_BROWSER", "").strip()
COOKIES_TEXT = os.environ.get("INSTAGRAM_COOKIES", "").strip()

Progress = Callable[[str], None]


def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg  # bundled ffmpeg binary, installed via requirements.txt

    return imageio_ffmpeg.get_ffmpeg_exe()


@dataclass
class ReelSource:
    video_path: Path
    caption: str = ""
    author: str = ""
    title: str = ""
    url: str = ""
    duration: float | None = None
    extra: dict = field(default_factory=dict)


# ---------------------------------------------------------------- fetching


def download_reel(url: str, workdir: Path) -> ReelSource:
    import yt_dlp

    opts = {
        "outtmpl": str(workdir / "reel.%(ext)s"),
        "format": "bv*+ba/b",
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
        "noplaylist": False,  # carousel posts come through as playlists
        "ffmpeg_location": ffmpeg_exe(),
    }
    if COOKIES_TEXT:
        cookie_file = workdir / "cookies.txt"
        cookie_file.write_text(COOKIES_TEXT.replace("\\n", "\n") + "\n")
        opts["cookiefile"] = str(cookie_file)
    elif COOKIES_BROWSER:
        opts["cookiesfrombrowser"] = (COOKIES_BROWSER,)
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except Exception as e:  # yt-dlp raises DownloadError with a long message
        raise RuntimeError(
            "Couldn't download that reel. Instagram may be asking for a login. "
            "Try uploading the video file instead, or add Instagram cookies (see README). "
            f"Details: {str(e)[:300]}"
        ) from e

    entry = info
    if info.get("_type") == "playlist" and info.get("entries"):
        entry = next((e for e in info["entries"] if e), info)

    files = [f for f in glob.glob(str(workdir / "reel*")) if not f.endswith((".part", ".json"))]
    if not files:
        raise RuntimeError("The download finished but no video file was found.")
    files.sort(key=lambda f: os.path.getsize(f), reverse=True)

    return ReelSource(
        video_path=Path(files[0]),
        caption=(entry.get("description") or info.get("description") or "").strip(),
        author=entry.get("uploader") or entry.get("channel") or info.get("uploader") or "",
        extra={"author_handle": entry.get("uploader_id") or entry.get("channel") or ""},
        title=entry.get("title") or info.get("title") or "",
        url=url,
        duration=entry.get("duration") or info.get("duration"),
    )


# ---------------------------------------------------------------- media


def probe_duration(video: Path) -> float | None:
    out = subprocess.run([ffmpeg_exe(), "-i", str(video)], capture_output=True, text=True).stderr
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", out)
    if not m:
        return None
    h, mnt, s = m.groups()
    return int(h) * 3600 + int(mnt) * 60 + float(s)


def grab_frame(video: Path, seconds: float, out: Path) -> bool:
    """Save one frame at the given time as a JPEG (max 1280px wide)."""
    subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{max(0.0, seconds):.2f}",
         "-i", str(video), "-frames:v", "1", "-vf", "scale='min(1280,iw)':-2", "-q:v", "3", str(out)],
        check=False,
    )
    return out.exists() and out.stat().st_size > 0


# ---------------------------------------------------------------- Gemini

DEFAULT_FOLDERS = ["Recipe", "Decoration", "Tech", "Fitness"]

PROMPT = """You are turning a short video (an Instagram reel) into clean, concise notes for a personal library.
Watch the whole video and listen to all of the audio. Read every bit of on-screen text, slides, code, product names,
websites, handles, ingredients, measurements and book covers. Combine the video, the audio and the caption below;
don't just summarise the speech.

Fill the JSON fields like this:
- title: short and specific (max ~6 words), e.g. "15-min garlic butter pasta".
- folder: the best folder for this reel. Prefer one of these existing folders: {folders}.
  Only if none fits, invent a new short Title Case folder name (1-2 words, e.g. "Travel", "Skincare", "Finance").
- tldr: one or two sentences.
- notes_md: Markdown bullets of every concrete fact, tip, number, ingredient, name and recommendation, grouped
  under bold mini-headings when helpful. No filler, no "the speaker says". Don't repeat the steps here.
- steps: ordered steps if the reel teaches a process or recipe, else an empty list.
- links: every link, website, app, tool, book, course, product, account handle, code or other material mentioned.
  url: only if it literally appears in the caption, audio or video, or is the obvious official homepage of a
  well-known product. Never invent URLs; use "" when unsure. source: where it came from ("audio", "on screen" or "caption").
- key_moments: the 1-4 moments most worth keeping as pictures (the finished dish, a recipe card, a diagram, a product,
  a slide full of info), as seconds from the start, with a short caption. Pick sharp, still moments, not transitions.
- on_screen_text_md: important on-screen text not already covered (quotes, lists, code in code blocks), or "".
- transcript: what is said in the video, as lines like "[0:12] ...". Empty string if nobody speaks.

Be accurate and concise. If something is unclear or cut off, say so briefly rather than guessing.

{meta}
<caption>
{caption}
</caption>"""

NOTES_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "folder": {"type": "string"},
        "tldr": {"type": "string"},
        "notes_md": {"type": "string"},
        "steps": {"type": "array", "items": {"type": "string"}},
        "links": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "url": {"type": "string"},
                    "source": {"type": "string", "enum": ["audio", "on screen", "caption"]},
                },
                "required": ["name", "description", "url", "source"],
            },
        },
        "key_moments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"seconds": {"type": "number"}, "caption": {"type": "string"}},
                "required": ["seconds", "caption"],
            },
        },
        "on_screen_text_md": {"type": "string"},
        "transcript": {"type": "string"},
    },
    "required": ["title", "folder", "tldr", "notes_md", "steps", "links", "key_moments", "on_screen_text_md", "transcript"],
}


def _friendly_gemini_error(e: Exception) -> str:
    code = getattr(e, "code", None)
    if code == 429:
        return "Gemini's free limit is used up for now. Wait a minute (or until tomorrow if it's the daily limit) and try again."
    if code in (401, 403):
        return "Gemini rejected the API key. Check GEMINI_API_KEY in Render's settings."
    return f"Gemini couldn't process this reel: {str(e)[:250]}"


def make_notes(src: ReelSource, folders: list[str], progress: Progress) -> dict:
    from google import genai
    from google.genai import errors, types

    client = genai.Client()  # reads GEMINI_API_KEY from the environment

    progress("Sending video to Gemini")
    mime = {".mov": "video/quicktime", ".webm": "video/webm", ".3gp": "video/3gpp"}.get(src.video_path.suffix.lower(), "video/mp4")
    upload = client.files.upload(file=str(src.video_path), config={"mime_type": mime})
    try:
        deadline = time.time() + 300
        while not upload.state or upload.state.name != "ACTIVE":
            if upload.state and upload.state.name == "FAILED":
                raise RuntimeError("Gemini couldn't read that video file.")
            if time.time() > deadline:
                raise RuntimeError("Gemini took too long to prepare the video. Try again.")
            time.sleep(3)
            upload = client.files.get(name=upload.name)

        meta = []
        if src.author:
            meta.append(f"Author: {src.author}")
        if src.duration:
            meta.append(f"Duration: {src.duration:.0f} seconds")
        prompt = PROMPT.format(folders=", ".join(folders), meta="\n".join(meta),
                               caption=src.caption or "(no caption available)")

        progress("Watching and listening")
        last_err: Exception | None = None
        tried: list[str] = []
        for model in GEMINI_MODELS:
            try:
                resp = client.models.generate_content(
                    model=model,
                    contents=[types.Part.from_uri(file_uri=upload.uri, mime_type=upload.mime_type), prompt],
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_json_schema=NOTES_SCHEMA,
                    ),
                )
                break
            except errors.APIError as e:
                last_err = e
                tried.append(f"{model}: {getattr(e, 'code', '?')} {str(getattr(e, 'message', '') or e)[:160]}")
                print("Gemini model failed ->", tried[-1], flush=True)
                if getattr(e, "code", None) in (429, 404, 500, 503):
                    continue  # busy, over the free limit, or not available: try the next model
                raise RuntimeError(_friendly_gemini_error(e)) from e
        else:
            if getattr(last_err, "code", None) == 429:
                raise RuntimeError(_friendly_gemini_error(last_err)) from last_err
            raise RuntimeError("Gemini couldn't process this reel. " + " | ".join(tried)) from last_err
    finally:
        try:
            client.files.delete(name=upload.name)
        except Exception:
            pass

    try:
        data = json.loads(resp.text or "")
    except json.JSONDecodeError as e:
        raise RuntimeError("Gemini returned notes in an unexpected format. Try again.") from e
    data["folder"] = (data.get("folder") or "Other").strip().title()[:30] or "Other"
    return data


def to_markdown(reel: dict) -> str:
    """Plain Markdown version of a saved reel (for copy / download / share)."""
    out = [f"# {reel['title']}", "", f"**TL;DR:** {reel['tldr']}", "", "## Notes", reel["notes_md"]]
    if reel.get("steps"):
        out += ["", "## Steps"] + [f"{i}. {s}" for i, s in enumerate(reel["steps"], 1)]
    if reel.get("links"):
        out += ["", "## Links & resources"]
        for l in reel["links"]:
            url = f" — {l['url']}" if l.get("url") else ""
            out.append(f"- **{l['name']}** — {l['description']}{url} [{l['source']}]")
    if reel.get("on_screen_text_md"):
        out += ["", "## On-screen text", reel["on_screen_text_md"]]
    if reel.get("url"):
        out += ["", f"Original reel: {reel['url']}"]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- orchestration


def process(workdir: Path, progress: Progress, url: str | None = None,
            upload: Path | None = None, caption: str = "", folders: list[str] | None = None) -> dict:
    """Returns {"reel": <data to save>, "images": {name: bytes}}."""
    if upload:
        src = ReelSource(video_path=upload, caption=caption, url=url or "")
    elif url:
        progress("Downloading reel")
        src = download_reel(url, workdir)
        if caption and not src.caption:
            src.caption = caption
    else:
        raise ValueError("Give a reel link or upload a video.")
    src.duration = src.duration or probe_duration(src.video_path)

    data = make_notes(src, folders or DEFAULT_FOLDERS, progress)

    # Grab the pictures Gemini picked; the first one (or the middle of the video) becomes the thumbnail.
    progress("Saving pictures")
    images: dict[str, bytes] = {}
    pics = []
    dur = src.duration or 0
    for i, k in enumerate(data.pop("key_moments", [])[:4], 1):
        t = float(k.get("seconds") or 0)
        if dur:
            t = min(t, max(0.0, dur - 0.2))
        out = workdir / f"pic{i}.jpg"
        if grab_frame(src.video_path, t, out):
            images[out.name] = out.read_bytes()
            pics.append({"file": out.name, "caption": k.get("caption", ""), "seconds": round(t, 1)})
    if pics:
        images["thumb.jpg"] = images[pics[0]["file"]]
    else:
        thumb = workdir / "thumb.jpg"
        if not grab_frame(src.video_path, dur / 2 if dur else 1.0, thumb):
            raise RuntimeError("Couldn't read any frames from that video.")
        images["thumb.jpg"] = thumb.read_bytes()

    reel = {
        **data,
        "pictures": pics,
        "caption": src.caption,
        "author": src.author,
        "author_handle": src.extra.get("author_handle", ""),
        "url": src.url,
        "duration": src.duration,
    }
    return {"reel": reel, "images": images}
