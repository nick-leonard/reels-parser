"""Canonical forms for Reel URLs and entity keys. Deduplication depends on these."""

import re
from urllib.parse import parse_qsl, urlencode, urlsplit

import tldextract

_IG_RE = re.compile(
    r"https?://(?:www\.|m\.)?instagram\.com/(?!share/)(?:[A-Za-z0-9_.]+/)?(?:reels?|p|tv)/([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)
# The app's short share links; the id is not a shortcode, it only redirects to the post
_IG_SHARE_RE = re.compile(
    r"https?://(?:www\.|m\.)?instagram\.com/share/(?:(?:reels?|p|tv)/)?[A-Za-z0-9_-]+", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")
_GITHUB_RE = re.compile(
    r"^(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9._-]+?)(?:\.git)?(?:[/?#].*)?$",
    re.IGNORECASE,
)
_YOUTUBE_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?(?:.*&)?v=|shorts/|embed/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})", re.IGNORECASE
)
_TRACKING_RE = re.compile(r"^(utm_|fbclid$|gclid$|igsh$|igshid$|si$|ref$|ref_src$|mc_)", re.IGNORECASE)
# github.com/<these>/... are site pages, not repo owners
# Bundled suffix list, no network. Private suffixes make user.github.io its own site rather than github.io.
_TLD = tldextract.TLDExtract(suffix_list_urls=(), include_psl_private_domains=True)
# Only these kinds are hidden as well-known; an article, model or repo on a big site is still specific content
WELL_KNOWN_KINDS = {"website", "product", "company"}
_GITHUB_RESERVED = {"orgs", "topics", "trending", "marketplace", "features", "sponsors", "settings", "apps", "collections"}


def find_reel_shortcodes(text: str) -> list[str]:
    """Return unique Reel shortcodes in the order they appear in text."""
    seen: dict[str, None] = {}
    for m in _IG_RE.finditer(text or ""):
        seen.setdefault(m.group(1), None)
    return list(seen)


def find_share_links(text: str) -> list[str]:
    return list(dict.fromkeys(_IG_SHARE_RE.findall(text or "")))


def reel_url(shortcode: str) -> str:
    return f"https://www.instagram.com/reel/{shortcode}/"


def find_urls(text: str) -> list[str]:
    return [u.rstrip(".,;:!") for u in _URL_RE.findall(text or "")]


def github_repo(url_or_slug: str) -> tuple[str, str] | None:
    """Parse 'https://github.com/Owner/Repo/tree/main' or 'Owner/Repo' into (owner, repo)."""
    s = (url_or_slug or "").strip()
    if not s:
        return None
    if "github.com" not in s.lower():
        if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", s):
            return None
        s = "github.com/" + s
    m = _GITHUB_RE.match(s)
    if not m or m.group(1).lower() in _GITHUB_RESERVED:
        return None
    return m.group(1), m.group(2)


def youtube_id(url: str) -> str | None:
    """Video id from watch, youtu.be, shorts, embed and live URLs; None for channels and playlists."""
    m = _YOUTUBE_RE.search(url or "")
    return m.group(1) if m else None


def youtube_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def entity_key(kind: str, name: str, url: str | None) -> str:
    """One key per real-world thing: github:owner/repo, youtube:id, url:host/path?query, then name:kind/slug."""
    if url:
        gh = github_repo(url)
        if gh:
            return f"github:{gh[0].lower()}/{gh[1].lower()}"
        yt = youtube_id(url)
        if yt:
            return f"youtube:{yt}"
        parts = urlsplit(url if "://" in url else "https://" + url)
        host = parts.netloc.lower().removeprefix("www.")
        if host:
            query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not _TRACKING_RE.match(k)])
            return f"url:{host}{parts.path.rstrip('/').lower()}" + (f"?{query}" if query else "")
    gh = github_repo(name)
    if gh:
        return f"github:{gh[0].lower()}/{gh[1].lower()}"
    return f"name:{kind}/{slug(name)}"


def site_domain(url: str | None) -> str | None:
    """Registered domain of a URL (gemini.google.com -> google.com), the unit traffic ranks are kept for."""
    if not url:
        return None
    return _TLD(url).top_domain_under_public_suffix.lower() or None


def is_well_known(kind: str, url: str | None, rank: int | None, threshold: int) -> bool:
    """A popular site referenced as itself (homepage or one level down), not a specific page on it."""
    if not (threshold and rank and rank <= threshold and url and kind in WELL_KNOWN_KINDS):
        return False
    if github_repo(url) or youtube_id(url):
        return False
    return len([p for p in urlsplit(url).path.split("/") if p]) <= 1
