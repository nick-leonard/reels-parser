import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

# Pipeline stages, in order. A source's `stage` is the last stage it completed.
STAGES = ["new", "fetched", "transcribed", "framed", "analyzed"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id              INTEGER PRIMARY KEY,
    shortcode       TEXT NOT NULL UNIQUE,
    url             TEXT NOT NULL,
    keep_note_id    TEXT,
    keep_note_text  TEXT,
    saved_at        TEXT,
    creator         TEXT,
    caption         TEXT,
    posted_at       TEXT,
    duration        REAL,
    view_count      INTEGER,
    like_count      INTEGER,
    provider_json   TEXT,
    transcript      TEXT,
    transcript_lang TEXT,
    frame_count     INTEGER,
    summary         TEXT,
    category        TEXT,
    topics_json     TEXT,
    commands_json   TEXT,
    analysis_json   TEXT,
    stage           TEXT NOT NULL DEFAULT 'new',
    error           TEXT,
    error_stage     TEXT,
    attempts        INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entities (
    id            INTEGER PRIMARY KEY,
    canonical_key TEXT NOT NULL UNIQUE,
    kind          TEXT NOT NULL,
    name          TEXT NOT NULL,
    url           TEXT,
    description   TEXT,
    metadata_json TEXT,
    research_json TEXT,
    enriched_at   TEXT,
    enrich_error  TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mentions (
    source_id     INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    entity_id     INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    raw_text      TEXT NOT NULL,
    evidence      TEXT NOT NULL,
    evidence_text TEXT,
    PRIMARY KEY (source_id, entity_id)
);

CREATE TABLE IF NOT EXISTS claims (
    id                  INTEGER PRIMARY KEY,
    source_id           INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    entity_id           INTEGER REFERENCES entities(id) ON DELETE SET NULL,
    text                TEXT NOT NULL,
    verification_status TEXT NOT NULL DEFAULT 'unverified',
    verification_notes  TEXT
);

-- Tranco traffic rank per registered domain; rank is NULL when the domain is outside the top million
CREATE TABLE IF NOT EXISTS site_ranks (
    domain     TEXT PRIMARY KEY,
    rank       INTEGER,
    checked_at TEXT NOT NULL
);

-- instagram.com/share/... links and the Reel each one redirects to
CREATE TABLE IF NOT EXISTS share_links (
    url       TEXT PRIMARY KEY,
    shortcode TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    return conn


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: str | None) -> None:
    if value is None:
        conn.execute("DELETE FROM meta WHERE key = ?", (key,))
    else:
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))
    conn.commit()


def pending(conn: sqlite3.Connection, stage: str, retry: bool, limit: int | None) -> list[sqlite3.Row]:
    """Sources whose last completed stage is `stage`; failed ones only when retry=True."""
    sql = "SELECT * FROM sources WHERE stage = ?"
    if not retry:
        sql += " AND error IS NULL"
    sql += " ORDER BY id"
    if limit:
        sql += f" LIMIT {int(limit)}"
    return conn.execute(sql, (stage,)).fetchall()


def update_source(conn: sqlite3.Connection, source_id: int, **fields) -> None:
    fields["updated_at"] = now()
    cols = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE sources SET {cols} WHERE id = ?", (*fields.values(), source_id))
    conn.commit()


def advance(conn: sqlite3.Connection, source_id: int, stage: str, **fields) -> None:
    update_source(conn, source_id, stage=stage, error=None, error_stage=None, **fields)


def fail(conn: sqlite3.Connection, source_id: int, stage: str, error: str) -> None:
    error = re.sub(r"\x1b\[[0-9;]*m", "", error)  # yt-dlp colors its error messages
    conn.execute(
        "UPDATE sources SET error = ?, error_stage = ?, attempts = attempts + 1, updated_at = ? WHERE id = ?",
        (error[:2000], stage, now(), source_id),
    )
    conn.commit()


def upsert_entity(conn: sqlite3.Connection, key: str, kind: str, name: str, url: str | None,
                  author: str | None = None) -> int:
    row = conn.execute("SELECT id, url FROM entities WHERE canonical_key = ?", (key,)).fetchone()
    if row:
        if url and not row["url"]:
            conn.execute("UPDATE entities SET url = ?, updated_at = ? WHERE id = ?", (url, now(), row["id"]))
        return row["id"]
    # Until enrichment fills metadata_json, it carries the author hint used to find the video or page
    cur = conn.execute(
        "INSERT INTO entities (canonical_key, kind, name, url, metadata_json, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (key, kind, name, url, dumps({"author": author}) if author else None, now(), now()),
    )
    return cur.lastrowid


def merge_entity(conn: sqlite3.Connection, from_id: int, into_id: int) -> None:
    """Move mentions and claims from one entity to another, then delete the first."""
    conn.execute(
        "INSERT OR IGNORE INTO mentions (source_id, entity_id, raw_text, evidence, evidence_text) "
        "SELECT source_id, ?, raw_text, evidence, evidence_text FROM mentions WHERE entity_id = ?",
        (into_id, from_id),
    )
    conn.execute("UPDATE claims SET entity_id = ? WHERE entity_id = ?", (into_id, from_id))
    conn.execute("DELETE FROM entities WHERE id = ?", (from_id,))


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)
