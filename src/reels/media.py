"""Download (yt-dlp), audio + frame extraction (ffmpeg), and transcription (faster-whisper)."""

import io
import json
import subprocess
import wave
from functools import cache
from pathlib import Path

import httpx
import imagehash
import numpy as np
import yt_dlp
from PIL import Image

from .config import Config

# Frames whose perceptual hashes differ by less than this are treated as duplicates
_DUPLICATE_DISTANCE = 6


def download(url: str, out_dir: Path, cfg: Config) -> tuple[dict, int | None]:
    """Download the Reel to out_dir/reel.mp4 and return (yt-dlp metadata, image count).

    Photo posts and carousels have no video; their images are saved straight into frames/
    and the image count is returned so the caller can skip transcription and frame extraction.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    opts = {
        "outtmpl": str(out_dir / "reel.%(ext)s"),
        "format": "best[ext=mp4]/best",
        "merge_output_format": "mp4",
        "ignore_no_formats_error": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
    }
    if cfg.cookies_file:
        opts["cookiefile"] = str(cfg.cookies_file)
    elif cfg.cookies_browser:
        opts["cookiesfrombrowser"] = (cfg.cookies_browser,)
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
        items = info.get("entries") or [info]
        has_video = any(item.get("formats") for item in items)
        if has_video:
            ydl.process_ie_result(info, download=True)
        info = ydl.sanitize_info(info)
    (out_dir / "info.json").write_text(json.dumps(info, ensure_ascii=False, indent=1))
    if has_video:
        return info, None
    return info, _save_images(items, out_dir / "frames", cfg.max_frames)


def _save_images(items: list[dict], frames_dir: Path, max_images: int) -> int:
    frames_dir.mkdir(parents=True, exist_ok=True)
    for old in frames_dir.glob("*.jpg"):
        old.unlink()
    urls = []
    for item in items:
        # yt-dlp orders thumbnails worst to best
        thumbs = [t["url"] for t in item.get("thumbnails") or [] if t.get("url")]
        if thumbs or item.get("thumbnail"):
            urls.append(thumbs[-1] if thumbs else item["thumbnail"])
    if not urls:
        raise RuntimeError("post has neither video nor images")
    if len(urls) > max_images:
        step = len(urls) / max_images
        urls = [urls[int(i * step)] for i in range(max_images)]
    with httpx.Client(timeout=30, follow_redirects=True) as http:
        for i, url in enumerate(urls, 1):
            r = http.get(url)
            r.raise_for_status()
            img = Image.open(io.BytesIO(r.content)).convert("RGB")
            img.thumbnail((1024, 1024))
            img.save(frames_dir / f"{i:02d}_image.jpg", quality=88)
    return len(urls)


def video_path(out_dir: Path) -> Path | None:
    return next(iter(sorted(out_dir.glob("reel.*"))), None)


def _ffmpeg(*args: str) -> None:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args],
                       capture_output=True, text=True, errors="replace")
    if r.returncode:
        raise RuntimeError(f"ffmpeg exited with {r.returncode}: {r.stderr.strip()[-1500:] or '(no error output)'}")


def has_audio(video: Path) -> bool:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(video)],
        capture_output=True, text=True,
    )
    return bool(out.stdout.strip())


def extract_audio(video: Path, wav: Path) -> None:
    _ffmpeg("-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav))


@cache
def _whisper(model_name: str):
    from faster_whisper import WhisperModel

    return WhisperModel(model_name, device="cpu", compute_type="int8")


def transcribe(wav: Path, model_name: str) -> tuple[str, str | None]:
    # Pass samples, not a path: faster-whisper's own decoder (PyAV) breaks across av releases
    with wave.open(str(wav), "rb") as w:
        samples = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    segments, info = _whisper(model_name).transcribe(samples, vad_filter=True)
    lines = [f"[{s.start:6.1f}s] {s.text.strip()}" for s in segments]
    return "\n".join(lines), info.language


def extract_frames(video: Path, frames_dir: Path, cfg: Config) -> list[Path]:
    """Sample one frame every N seconds, drop near-duplicates, keep at most MAX_FRAMES."""
    frames_dir.mkdir(parents=True, exist_ok=True)
    for old in frames_dir.glob("*.jpg"):
        old.unlink()
    # 1024px tall is enough to read on-screen URLs and code
    _ffmpeg("-i", str(video), "-vf", f"fps=1/{cfg.frame_interval},scale=-2:'min(1024,ih)'", "-q:v", "3",
            str(frames_dir / "raw_%04d.jpg"))
    raw = sorted(frames_dir.glob("raw_*.jpg"))
    kept: list[Path] = []
    last_hash = None
    for path in raw:
        h = imagehash.phash(Image.open(path))
        if last_hash is not None and h - last_hash < _DUPLICATE_DISTANCE:
            path.unlink()
            continue
        last_hash = h
        kept.append(path)
    if len(kept) > cfg.max_frames:
        # Spread the kept frames evenly across the video
        step = len(kept) / cfg.max_frames
        keep_idx = {int(i * step) for i in range(cfg.max_frames)}
        for i, path in enumerate(kept):
            if i not in keep_idx:
                path.unlink()
        kept = [p for i, p in enumerate(kept) if i in keep_idx]
    final = []
    for i, path in enumerate(kept, 1):
        raw_index = int(path.stem.removeprefix("raw_"))
        seconds = (raw_index - 1) * cfg.frame_interval
        target = frames_dir / f"{i:02d}_{seconds:04d}s.jpg"
        path.rename(target)
        final.append(target)
    return final


def frame_time(path: Path) -> int | None:
    """Seconds into the video, from a name like 03_0012s.jpg; None for photo-post images."""
    tag = path.stem.split("_")[1]
    return int(tag[:-1]) if tag.endswith("s") and tag[:-1].isdigit() else None
