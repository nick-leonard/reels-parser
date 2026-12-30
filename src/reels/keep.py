"""Google Keep → sources, via the unofficial gkeepapi client."""

import json
import sqlite3
import uuid

import gkeepapi
import gpsoauth
import httpx

from . import db
from .config import Config
from .normalize import find_reel_shortcodes, find_share_links, reel_url


def exchange_oauth_token(email: str, oauth_token: str) -> str:
    """Trade the browser `oauth_token` cookie for a long-lived master token."""
    android_id = uuid.uuid4().hex[:16]
    resp = gpsoauth.exchange_token(email, oauth_token, android_id)
    token = resp.get("Token")
    if not token:
        raise RuntimeError(f"Token exchange failed: {resp.get('Error', resp)}")
    return token


def _keep(cfg: Config) -> gkeepapi.Keep:
    if not (cfg.keep_email and cfg.keep_master_token):
        raise SystemExit("KEEP_EMAIL and KEEP_MASTER_TOKEN must be set. Run `reels keep-login` first.")
    state_path = cfg.data_dir / "keep_state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else None
    keep = gkeepapi.Keep()
    try:
        keep.authenticate(cfg.keep_email, cfg.keep_master_token, state=state)
    except gkeepapi.exception.ResyncRequiredException:
        # The cached state is too old for Google to update incrementally, so download everything again
        keep = gkeepapi.Keep()
        keep.authenticate(cfg.keep_email, cfg.keep_master_token)
    _save_state(keep, cfg)
    return keep


def _save_state(keep: gkeepapi.Keep, cfg: Config) -> None:
    state_path = cfg.data_dir / "keep_state.json"
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(keep.dump()))


def _label(keep: gkeepapi.Keep, cfg: Config):
    label = keep.findLabel(cfg.keep_label)
    if label is None:
        names = sorted(lbl.name for lbl in keep.labels())
        raise SystemExit(f"No Keep label named {cfg.keep_label!r}. Labels found: {names}")
    return label


def _note_text(note) -> str:
    return "\n".join(filter(None, [note.title, note.text, *(link.url for link in note.annotations.links)]))


def _resolve_share(conn: sqlite3.Connection, url: str) -> str | None:
    """The shortcode a share link redirects to. Successes are cached; failures are tried again next time."""
    row = conn.execute("SELECT shortcode FROM share_links WHERE url = ?", (url,)).fetchone()
    if row:
        return row["shortcode"]
    try:
        location = httpx.get(url, timeout=10).headers.get("location", "")
    except httpx.HTTPError:
        return None
    codes = find_reel_shortcodes(location)
    if not codes:
        return None
    conn.execute("INSERT INTO share_links (url, shortcode) VALUES (?, ?)", (url, codes[0]))
    conn.commit()
    return codes[0]


def _note_reels(conn: sqlite3.Connection, text: str) -> tuple[list[str], list[str]]:
    """Returns (shortcodes, share links that couldn't be resolved) for a note."""
    codes = find_reel_shortcodes(text)
    shares = find_share_links(text)
    # Keep usually attaches the real URL next to a share link; only look links up when some are unaccounted for
    if len(shares) <= len(codes):
        return codes, []
    resolved = {url: _resolve_share(conn, url) for url in shares}
    codes = list(dict.fromkeys([*codes, *filter(None, resolved.values())]))
    return codes, [url for url, code in resolved.items() if code is None]


def sync(conn: sqlite3.Connection, cfg: Config) -> dict[str, int]:
    keep = _keep(cfg)
    label = _label(keep, cfg)
    stats = {"notes": 0, "urls": 0, "new": 0, "existing": 0}
    for note in keep.find(labels=[label], archived=None):
        stats["notes"] += 1
        text = _note_text(note)
        for code in _note_reels(conn, text)[0]:
            stats["urls"] += 1
            exists = conn.execute("SELECT 1 FROM sources WHERE shortcode = ?", (code,)).fetchone()
            if exists:
                stats["existing"] += 1
                continue
            conn.execute(
                "INSERT INTO sources (shortcode, url, keep_note_id, keep_note_text, saved_at, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (code, reel_url(code), note.id, text, note.timestamps.created.isoformat(), db.now(), db.now()),
            )
            stats["new"] += 1
    conn.commit()
    return stats


def archive(conn: sqlite3.Connection, cfg: Config, dry_run: bool = False) -> dict[str, list]:
    """Archive labeled notes whose Reels have all been analyzed.

    Returns {"archived": [note text, ...], "kept": [(note text, reason), ...]}.
    """
    keep = _keep(cfg)
    done = {r["shortcode"] for r in conn.execute(
        "SELECT shortcode FROM sources WHERE stage = 'analyzed' AND error IS NULL")}
    result: dict[str, list] = {"archived": [], "kept": []}
    for note in keep.find(labels=[_label(keep, cfg)], archived=False):
        text = _note_text(note)
        codes, unresolved = _note_reels(conn, text)
        unfinished = [c for c in codes if c not in done]
        if unresolved:
            result["kept"].append((text, "share link didn't resolve"))
        elif not codes:
            result["kept"].append((text, "no Reel link"))
        elif unfinished:
            result["kept"].append((text, f"not analyzed: {', '.join(unfinished)}"))
        else:
            result["archived"].append(text)
            if not dry_run:
                note.archived = True
    if result["archived"] and not dry_run:
        keep.sync()  # pushes the change; state is only saved once Google has accepted it
        _save_state(keep, cfg)
    return result
