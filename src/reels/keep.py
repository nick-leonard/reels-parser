"""Google Keep → sources, via the unofficial gkeepapi client."""

import json
import sqlite3
import uuid

import gkeepapi
import gpsoauth

from . import db
from .config import Config
from .normalize import find_reel_shortcodes, reel_url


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
    keep.authenticate(cfg.keep_email, cfg.keep_master_token, state=state)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(keep.dump()))
    return keep


def sync(conn: sqlite3.Connection, cfg: Config) -> dict[str, int]:
    keep = _keep(cfg)
    label = keep.findLabel(cfg.keep_label)
    if label is None:
        names = sorted(lbl.name for lbl in keep.labels())
        raise SystemExit(f"No Keep label named {cfg.keep_label!r}. Labels found: {names}")

    stats = {"notes": 0, "urls": 0, "new": 0, "existing": 0}
    for note in keep.find(labels=[label], archived=None):
        stats["notes"] += 1
        text = "\n".join(filter(None, [note.title, note.text, *(link.url for link in note.annotations.links)]))
        for code in find_reel_shortcodes(text):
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
