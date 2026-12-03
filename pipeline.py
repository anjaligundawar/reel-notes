"""Reel -> notes pipeline: fetch video, transcribe audio, sample frames, ask Claude for notes."""

from __future__ import annotations

import base64
import glob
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

SYSTEM = """You turn short-form videos (Instagram reels) into clean, concise study notes.

You receive: the post caption, an audio transcript with timestamps, and frames sampled in order from the video.
Read everything carefully, including on-screen text, slides, code, product names, websites, handles, book covers
and anything shown in the frames. Combine all sources; don't just summarise the transcript.

Write Markdown with exactly these sections (omit a section only if it would be empty):

# <short descriptive title>
**TL;DR:** one or two sentences.

## Notes
Concise bullets grouped under bold mini-headings when helpful. Capture every concrete fact, tip, number,
step, name and recommendation. No filler, no "the speaker says".

## Steps
A numbered list, only if the reel teaches a process or recipe.

## Links & resources
Every link, website, app, tool, book, course, product, account handle, code or other material mentioned
in the audio, on screen, or in the caption. Format: `- **Name** — what it is / why it was mentioned — URL`.
Only give a URL if it literally appears in the caption, audio or frames, or is the obvious official homepage
of a well-known product (e.g. notion.so). Never invent URLs. If unsure, write "(search: <query>)" instead.
Note where it came from in brackets: [caption], [audio], or [on screen].

## On-screen text
Important text shown in the video that isn't already covered above (quotes, lists, code). Use code blocks for code.

Be accurate and concise. If something is unclear or partly cut off, say so briefly rather than guessing."""


def make_notes(src: ReelSource, transcript: str, frames: list[Path]) -> str:
    client = anthropic.Anthropic()

    content: list[dict] = []
    for i, f in enumerate(frames, 1):
        content.append({"type": "text", "text": f"Frame {i}/{len(frames)}"})
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg",
                       "data": base64.standard_b64encode(f.read_bytes()).decode()},
        })

    meta = []
    if src.author:
        meta.append(f"Author: {src.author}")
    if src.url:
        meta.append(f"URL: {src.url}")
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
        output_config={"effort": "high"},
        betas=["server-side-fallback-2026-07-01"],
        extra_body={"fallbacks": "default"},
        messages=[{"role": "user", "content": content}],
    ) as stream:
        msg = stream.get_final_message()

    if msg.stop_reason == "refusal":
        raise RuntimeError("Claude declined to process this reel.")
    text = "".join(b.text for b in msg.content if b.type == "text").strip()
    if not text:
        raise RuntimeError("Claude returned no notes.")
    return text


# ---------------------------------------------------------------- orchestration


def process(workdir: Path, progress: Progress, url: str | None = None,
            upload: Path | None = None, caption: str = "") -> dict:
    if url:
        progress("Downloading reel")
        src = download_reel(url, workdir)
        if caption and not src.caption:
            src.caption = caption
    elif upload:
        src = ReelSource(video_path=upload, caption=caption)
    else:
        raise ValueError("Give a reel link or upload a video.")

    progress("Reading frames")
    frames = extract_frames(src.video_path, workdir, src.duration)

    progress("Transcribing audio")
    transcript = transcribe(src.video_path)

    progress(f"Writing notes with Claude ({len(frames)} frames)")
    notes = make_notes(src, transcript, frames)

    return {
        "notes": notes,
        "transcript": transcript,
        "caption": src.caption,
        "author": src.author,
        "url": src.url,
        "frames": len(frames),
    }
