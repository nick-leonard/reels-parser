"""Metadata for non-GitHub references: YouTube videos via yt-dlp, other sites via their HTML <head>."""

import html
import re
from difflib import SequenceMatcher

import httpx
import yt_dlp

from .normalize import youtube_id, youtube_url

_YDL_OPTS = {"quiet": True, "no_warnings": True, "skip_download": True}
# A search hit must be at least this similar to the title seen in the Reel
_TITLE_MATCH = 0.6
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"


def youtube_info(url: str) -> dict:
    with yt_dlp.YoutubeDL(_YDL_OPTS) as ydl:
        info = ydl.extract_info(url, download=False)
    vid = info["id"]
    return {
        "type": "youtube",
        "url": youtube_url(vid),
        "title": info.get("title"),
        "channel": info.get("channel") or info.get("uploader"),
        "duration": info.get("duration"),
        "views": info.get("view_count"),
        "upload_date": info.get("upload_date"),
        "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        "description": (info.get("description") or "")[:500],
    }


def _similar(a: str, b: str) -> float:
    return SequenceMatcher(None, a.lower(), b.lower()).ratio()


def youtube_search(title: str, author: str | None) -> str | None:
    """Find the video a Reel showed by title (and channel); None unless a result's title clearly matches."""
    query = f"{title} {author or ''}".strip()
    with yt_dlp.YoutubeDL(_YDL_OPTS | {"extract_flat": "in_playlist"}) as ydl:
        results = ydl.extract_info(f"ytsearch5:{query}", download=False).get("entries") or []
    best, best_score = None, 0.0
    for r in results:
        score = _similar(title, r.get("title") or "")
        channel = r.get("channel") or r.get("uploader") or ""
        if author and channel and _similar(author, channel) > 0.7:
            score += 0.15
        if score > best_score:
            best, best_score = r, score
    if best is None or best_score < _TITLE_MATCH:
        return None
    return youtube_url(best["id"])


def _meta(head: str, *names: str) -> str | None:
    for name in names:
        m = re.search(
            rf'<meta[^>]+(?:property|name)=["\']{re.escape(name)}["\'][^>]*content=["\']([^"\']*)["\']', head, re.I
        ) or re.search(
            rf'<meta[^>]+content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']{re.escape(name)}["\']', head, re.I
        )
        if m and m.group(1).strip():
            return html.unescape(m.group(1).strip())
    return None


def page_info(url: str) -> dict:
    with httpx.Client(timeout=20, follow_redirects=True, headers={"User-Agent": _UA}) as http:
        r = http.get(url)
    r.raise_for_status()
    head = r.text[:200_000]
    title = _meta(head, "og:title", "twitter:title")
    if not title:
        m = re.search(r"<title[^>]*>(.*?)</title>", head, re.I | re.S)
        title = html.unescape(m.group(1).strip()) if m else None
    image = _meta(head, "og:image", "twitter:image")
    if image and image.startswith("/"):
        image = str(r.url.join(image))
    return {
        "type": "web",
        "url": str(r.url),
        "title": title,
        "description": _meta(head, "og:description", "description", "twitter:description"),
        "site_name": _meta(head, "og:site_name"),
        "image": image,
    }


def site_rank(domain: str) -> int | None:
    """Latest Tranco rank (1 = most visited); None when the domain isn't in the top million."""
    r = httpx.get(f"https://tranco-list.eu/api/ranks/domain/{domain}", timeout=20)
    r.raise_for_status()
    ranks = r.json().get("ranks") or []
    return max(ranks, key=lambda x: x["date"])["rank"] if ranks else None


def is_youtube_video(url: str | None) -> bool:
    return bool(url and youtube_id(url))
