"""Reel -> notes pipeline: fetch video, transcribe audio, sample frames, ask Claude for notes."""

from __future__ import annotations

import base64
import glob
import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import anthropic

MODEL = os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "small")
MAX_FRAMES = int(os.environ.get("MAX_FRAMES", "24"))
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


def extract_frames(video: Path, workdir: Path, duration: float | None) -> list[Path]:
    """Sample frames evenly, drop near-duplicates, cap the count."""
    frames_dir = workdir / "frames"
    frames_dir.mkdir(exist_ok=True)
    duration = duration or probe_duration(video) or 30.0
    # Aim for ~2x MAX_FRAMES candidates, then mpdecimate removes repeats.
    interval = max(0.75, duration / (MAX_FRAMES * 2))
    vf = (
        f"fps=1/{interval:.3f},"
        "mpdecimate=hi=64*24:lo=64*12:frac=0.5,"
        "scale='min(1024,iw)':-2"
    )
    subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-i", str(video),
         "-vf", vf, "-fps_mode", "vfr", "-q:v", "4", str(frames_dir / "f_%04d.jpg")],
        check=True,
    )
    frames = sorted(frames_dir.glob("f_*.jpg"))
    if len(frames) > MAX_FRAMES:  # keep an even spread
        step = len(frames) / MAX_FRAMES
        frames = [frames[int(i * step)] for i in range(MAX_FRAMES)]
    return frames


def has_audio(video: Path) -> bool:
    out = subprocess.run([ffmpeg_exe(), "-i", str(video)], capture_output=True, text=True).stderr
    return "Audio:" in out


# Transcription: a hosted Whisper API (OpenAI-compatible /audio/transcriptions) when a key is set,
# otherwise local faster-whisper (fine on a laptop, too heavy for small cloud servers).
GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()
OPENAI_KEY = os.environ.get("OPENAI_API_KEY", "").strip()
_whisper = None


def extract_audio(video: Path) -> Path:
    out = video.with_name("audio.mp3")
    subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(video),
         "-vn", "-ac", "1", "-ar", "16000", "-b:a", "48k", str(out)],
        check=True,
    )
    return out


def _fmt(start: float, text: str) -> str:
    m, s = divmod(int(start), 60)
    return f"[{m}:{s:02d}] {text.strip()}"


def transcribe_api(audio: Path) -> str:
    import requests

    if GROQ_KEY:
        url, key = "https://api.groq.com/openai/v1/audio/transcriptions", GROQ_KEY
        model = os.environ.get("TRANSCRIBE_MODEL", "whisper-large-v3-turbo")
    else:
        url, key = "https://api.openai.com/v1/audio/transcriptions", OPENAI_KEY
        model = os.environ.get("TRANSCRIBE_MODEL", "whisper-1")
    url = os.environ.get("TRANSCRIBE_URL", url)
    with audio.open("rb") as f:
        r = requests.post(
            url,
            headers={"Authorization": f"Bearer {key}"},
            files={"file": (audio.name, f, "audio/mpeg")},
            data={"model": model, "response_format": "verbose_json"},
            timeout=300,
        )
    if r.status_code != 200:
        raise RuntimeError(f"Transcription failed ({r.status_code}): {r.text[:300]}")
    data = r.json()
    segs = data.get("segments") or []
    if segs:
        return "\n".join(_fmt(sg.get("start", 0), sg.get("text", "")) for sg in segs)
    return (data.get("text") or "").strip()


def transcribe_local(video: Path) -> str:
    global _whisper
    from faster_whisper import WhisperModel

    if _whisper is None:
        _whisper = WhisperModel(WHISPER_MODEL, device="auto", compute_type="int8")
    segments, _ = _whisper.transcribe(str(video), vad_filter=True)
    return "\n".join(_fmt(seg.start, seg.text) for seg in segments)


def transcribe(video: Path) -> str:
    if not has_audio(video):
        return ""
    if GROQ_KEY or OPENAI_KEY:
        return transcribe_api(extract_audio(video))
    try:
        return transcribe_local(video)
    except ImportError as e:
        raise RuntimeError("No transcription set up: add GROQ_API_KEY or OPENAI_API_KEY.") from e


# ---------------------------------------------------------------- Claude

DEFAULT_FOLDERS = ["Recipe", "Decoration", "Tech", "Fitness"]

SYSTEM = """You turn short-form videos (Instagram reels) into clean, concise notes for a personal library.

You receive: the post caption, an audio transcript with timestamps, and frames sampled in order from the video
(each labelled "Frame N"). Read everything carefully, including on-screen text, slides, code, product names,
websites, handles, ingredients, measurements and book covers. Combine all sources; don't just summarise the transcript.

Fill the JSON fields like this:
- title: short and specific (max ~6 words), e.g. "15-min garlic butter pasta".
- folder: the best folder for this reel. Prefer one of the existing folders listed by the user. Only if none fits,
  invent a new short Title Case folder name (1-2 words, e.g. "Travel", "Skincare", "Finance").
- tldr: one or two sentences.
- notes_md: Markdown bullets of every concrete fact, tip, number, ingredient, name and recommendation, grouped
  under bold mini-headings when helpful. No filler, no "the speaker says". Don't repeat the steps here.
- steps: ordered steps if the reel teaches a process or recipe, else an empty list.
- links: every link, website, app, tool, book, course, product, account handle, code or other material mentioned.
  url: only if it literally appears in the caption, audio or frames, or is the obvious official homepage of a
  well-known product. Never invent URLs; use "" when unsure. source: where it came from.
- key_frames: the 1-4 frames most worth keeping as pictures (the finished dish, a recipe card, a diagram, a product,
  a slide full of info). Use the frame numbers. Skip near-duplicates and blurry transition frames.
- on_screen_text_md: important on-screen text not already covered (quotes, lists, code in code blocks), or "".

Be accurate and concise. If something is unclear or cut off, say so briefly rather than guessing."""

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
                "additionalProperties": False,
            },
        },
        "key_frames": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"frame": {"type": "integer"}, "caption": {"type": "string"}},
                "required": ["frame", "caption"],
                "additionalProperties": False,
            },
        },
        "on_screen_text_md": {"type": "string"},
    },
    "required": ["title", "folder", "tldr", "notes_md", "steps", "links", "key_frames", "on_screen_text_md"],
    "additionalProperties": False,
}


def make_notes(src: ReelSource, transcript: str, frames: list[Path], folders: list[str]) -> dict:
    client = anthropic.Anthropic()

    content: list[dict] = []
    for i, f in enumerate(frames, 1):
        content.append({"type": "text", "text": f"Frame {i}"})
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg",
                       "data": base64.standard_b64encode(f.read_bytes()).decode()},
        })

    meta = [f"Existing folders: {', '.join(folders)}"]
    if src.author:
        meta.append(f"Author: {src.author}")
    if src.duration:
        meta.append(f"Duration: {src.duration:.0f}s")
    content.append({
        "type": "text",
        "text": (
            "\n".join(meta)
            + f"\n\n<caption>\n{src.caption or '(no caption available)'}\n</caption>\n\n"
            + f"<transcript>\n{transcript or '(no speech detected)'}\n</transcript>\n\n"
            + "Write the notes now."
        ),
    })

    with client.beta.messages.stream(
        model=MODEL,
        max_tokens=32000,
        system=SYSTEM,
        thinking={"type": "adaptive"},
        output_config={
            "effort": "high",
            "format": {"type": "json_schema", "schema": NOTES_SCHEMA},
        },
        betas=["server-side-fallback-2026-07-01"],
        extra_body={"fallbacks": "default"},
        messages=[{"role": "user", "content": content}],
    ) as stream:
        msg = stream.get_final_message()

    if msg.stop_reason == "refusal":
        raise RuntimeError("Claude declined to process this reel.")
    if msg.stop_reason == "max_tokens":
        raise RuntimeError("The notes were too long and got cut off. Try again.")
    text = "".join(b.text for b in msg.content if b.type == "text").strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise RuntimeError("Claude returned notes in an unexpected format. Try again.") from e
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

    progress("Reading frames")
    frames = extract_frames(src.video_path, workdir, src.duration)
    if not frames:
        raise RuntimeError("Couldn't read any frames from that video.")

    progress("Transcribing audio")
    transcript = transcribe(src.video_path)

    progress("Writing notes")
    data = make_notes(src, transcript, frames, folders or DEFAULT_FOLDERS)

    # Keep the pictures Claude picked; fall back to a middle frame for the thumbnail.
    images: dict[str, bytes] = {}
    pics = []
    for k in data.pop("key_frames", [])[:4]:
        n = k.get("frame", 0)
        if 1 <= n <= len(frames) and f"pic{n}.jpg" not in images:
            images[f"pic{n}.jpg"] = frames[n - 1].read_bytes()
            pics.append({"file": f"pic{n}.jpg", "caption": k.get("caption", "")})
    thumb = frames[(pics and int(pics[0]["file"][3:-4]) - 1) or len(frames) // 2]
    images["thumb.jpg"] = thumb.read_bytes()

    reel = {
        **data,
        "pictures": pics,
        "transcript": transcript,
        "caption": src.caption,
        "author": src.author,
        "author_handle": src.extra.get("author_handle", ""),
        "url": src.url,
        "duration": src.duration,
    }
    return {"reel": reel, "images": images}
