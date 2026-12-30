"""Pipeline stages. Each picks up sources whose last completed stage is the one before it."""

import json
import os
import re
import shutil
import sqlite3
import time
import traceback
from collections.abc import Callable
from datetime import UTC, datetime

import anthropic

from . import analyze, db, links, media
from .config import Config
from .github import GitHub, NotFound
from .normalize import WELL_KNOWN_KINDS, entity_key, github_repo, is_well_known, site_domain


def _bad_key() -> None:
    """A bad key fails every item the same way, so stop instead of marking them all failed."""
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    shown = f"ending in …{key[-4:]}" if key else "(none set)"
    raise SystemExit(
        f"\nAnthropic rejected the API key {shown}. Nothing was marked failed.\n"
        "Put a valid key in .env as ANTHROPIC_API_KEY=... and re-run."
    )


def _run(conn: sqlite3.Connection, cfg: Config, from_stage: str, to_stage: str, retry: bool, limit: int | None,
         work: Callable[[sqlite3.Row], dict]) -> tuple[int, int]:
    """Returns (succeeded, failed)."""
    failed = 0
    rows = db.pending(conn, from_stage, retry, limit)
    print(f"{to_stage}: {len(rows)} to process")
    for i, row in enumerate(rows, 1):
        print(f"  [{i}/{len(rows)}] {row['shortcode']} ... ", end="", flush=True)
        try:
            fields = work(row)
        except KeyboardInterrupt:
            raise
        except anthropic.AuthenticationError:
            conn.rollback()
            print("FAILED")
            _bad_key()
        except Exception as e:
            conn.rollback()
            failed += 1
            db.fail(conn, row["id"], to_stage, f"{type(e).__name__}: {e}")
            print(f"FAILED: {type(e).__name__}: {str(e).splitlines()[0][:150] if str(e) else ''}")
            if cfg.data_dir.joinpath("DEBUG").exists():
                traceback.print_exc()
            continue
        stage = fields.pop("stage", to_stage)
        db.advance(conn, row["id"], stage, **fields)
        print("ok" if stage == to_stage else f"ok (photo post, skipping to {stage})")
    return len(rows) - failed, failed


def fetch(conn: sqlite3.Connection, cfg: Config, retry: bool = False, limit: int | None = None) -> None:
    def work(row):
        info, image_count = media.download(row["url"], cfg.reel_dir(row["shortcode"]), cfg)
        ts = info.get("timestamp")
        keep = {k: info.get(k) for k in ("id", "title", "uploader", "uploader_id", "channel", "webpage_url",
                                          "comment_count", "thumbnail")}
        photo = {} if image_count is None else {
            # Photo posts: images are already in frames/, nothing to transcribe
            "stage": "framed", "transcript": "", "frame_count": image_count,
        }
        return photo | {
            "creator": info.get("channel") or info.get("uploader_id") or info.get("uploader"),
            "caption": info.get("description"),
            "posted_at": datetime.fromtimestamp(ts, UTC).isoformat() if ts else None,
            "duration": info.get("duration"),
            "view_count": info.get("view_count"),
            "like_count": info.get("like_count"),
            "provider_json": db.dumps(keep),
        }

    if cfg.cookies_file and not cfg.cookies_file.exists():
        # Don't mark anything failed: the Reels are fine, the login is missing
        print(f"fetched: skipped, {cfg.cookies_file} not found")
        db.set_meta(conn, "fetch_problem", "Downloads are paused: the Instagram cookies.txt file is missing.")
        return
    ok, failed = _run(conn, cfg, "new", "fetched", retry, limit, work)
    if ok:
        db.set_meta(conn, "fetch_problem", None)
    elif failed:
        db.set_meta(conn, "fetch_problem", f"The last download attempt failed for all {failed} Reel(s). If new Reels "
                    "keep failing, the Instagram login has probably expired: export a new cookies.txt, then refresh.")


def transcribe(conn: sqlite3.Connection, cfg: Config, retry: bool = False, limit: int | None = None) -> None:
    def work(row):
        out = cfg.reel_dir(row["shortcode"])
        video = media.video_path(out)
        if video is None:
            raise FileNotFoundError("video missing; re-run fetch with --retry after resetting stage")
        if not media.has_audio(video):
            return {"transcript": "", "transcript_lang": None}
        wav = out / "audio.wav"
        media.extract_audio(video, wav)
        text, lang = media.transcribe(wav, cfg.whisper_model)
        (out / "transcript.txt").write_text(text)
        if not cfg.keep_media:
            wav.unlink(missing_ok=True)
        return {"transcript": text, "transcript_lang": lang}

    _run(conn, cfg, "fetched", "transcribed", retry, limit, work)


def frames(conn: sqlite3.Connection, cfg: Config, retry: bool = False, limit: int | None = None) -> None:
    def work(row):
        out = cfg.reel_dir(row["shortcode"])
        video = media.video_path(out)
        if video is None:
            raise FileNotFoundError("video missing")
        kept = media.extract_frames(video, out / "frames", cfg)
        if not cfg.keep_media:
            video.unlink()
        return {"frame_count": len(kept)}

    _run(conn, cfg, "transcribed", "framed", retry, limit, work)


def _resolve_github_name(gh: GitHub, ref: analyze.Reference) -> str | None:
    if ref.url or ref.kind not in ("github_repo", "mcp_server"):
        return None
    try:
        full = gh.search_repo(ref.name)
    except Exception:
        return None
    return f"https://github.com/{full}" if full else None


def analyze_stage(conn: sqlite3.Connection, cfg: Config, retry: bool = False, limit: int | None = None) -> None:
    gh = GitHub(cfg.github_token)

    def work(row):
        out = cfg.reel_dir(row["shortcode"])
        out.mkdir(parents=True, exist_ok=True)
        frame_paths = sorted((out / "frames").glob("*.jpg"))
        result = analyze.analyze_reel(
            cfg.claude_model, caption=row["caption"], transcript=row["transcript"],
            keep_note=row["keep_note_text"], creator=row["creator"], frames=frame_paths,
        )
        (out / "analysis.json").write_text(result.model_dump_json(indent=1))

        # Re-analysis replaces this source's mentions and claims
        conn.execute("DELETE FROM mentions WHERE source_id = ?", (row["id"],))
        conn.execute("DELETE FROM claims WHERE source_id = ?", (row["id"],))
        entity_ids: dict[str, int] = {}
        for ref in result.references:
            if ref.url and "instagram.com" in ref.url.lower():
                continue  # the Reel itself, its creator, or the Keep note's own link
            url = ref.url or _resolve_github_name(gh, ref)
            key = entity_key(ref.kind, ref.name, url)
            eid = db.upsert_entity(conn, key, ref.kind, ref.name, url, ref.author)
            entity_ids[ref.name.lower()] = eid
            evidence_text = ref.evidence_text + (f" (at {ref.frame_seconds}s)" if ref.frame_seconds is not None else "")
            conn.execute(
                "INSERT OR IGNORE INTO mentions (source_id, entity_id, raw_text, evidence, evidence_text) "
                "VALUES (?, ?, ?, ?, ?)",
                (row["id"], eid, ref.name, ref.evidence, evidence_text),
            )
        for claim in result.claims:
            eid = entity_ids.get((claim.about or "").lower())
            conn.execute("INSERT INTO claims (source_id, entity_id, text) VALUES (?, ?, ?)",
                         (row["id"], eid, claim.text))
        # References no Reel mentions anymore (left over from an earlier analysis)
        conn.execute("DELETE FROM entities WHERE id NOT IN (SELECT entity_id FROM mentions)")
        return {
            "summary": result.summary,
            "category": result.category,
            "topics_json": db.dumps(result.topics),
            "commands_json": db.dumps(result.commands),
            "analysis_json": result.model_dump_json(),
        }

    _run(conn, cfg, "framed", "analyzed", retry, limit, work)


def _rekey(conn: sqlite3.Connection, ent: sqlite3.Row, new_key: str) -> tuple[int, bool]:
    """Give an entity its resolved canonical key, merging into an existing entity with that key.

    Returns (entity id to continue with, whether that entity is already enriched).
    """
    if new_key == ent["canonical_key"]:
        return ent["id"], False
    other = conn.execute("SELECT id, enriched_at FROM entities WHERE canonical_key = ?", (new_key,)).fetchone()
    if other:
        db.merge_entity(conn, ent["id"], other["id"])
        conn.commit()
        return other["id"], bool(other["enriched_at"])
    conn.execute("UPDATE entities SET canonical_key = ? WHERE id = ?", (new_key, ent["id"]))
    return ent["id"], False


def enrich(conn: sqlite3.Connection, cfg: Config, retry: bool = False, limit: int | None = None) -> None:
    _enrich_github(conn, cfg, retry, limit)
    _rank_sites(conn)
    _enrich_links(conn, cfg, retry, limit)


def site_ranks(conn: sqlite3.Connection) -> dict[str, int | None]:
    return {r["domain"]: r["rank"] for r in conn.execute("SELECT domain, rank FROM site_ranks")}


def _rank_sites(conn: sqlite3.Connection) -> None:
    """Traffic rank for each new domain among websites/products/companies, so well-known ones can be hidden."""
    marks = ",".join("?" * len(WELL_KNOWN_KINDS))
    urls = conn.execute(f"SELECT url FROM entities WHERE url IS NOT NULL AND kind IN ({marks})",
                        tuple(WELL_KNOWN_KINDS)).fetchall()
    known = site_ranks(conn)
    domains = sorted({d for (u,) in urls if (d := site_domain(u)) and d not in known})
    if not domains:
        return
    print(f"enrich: {len(domains)} sites to rank by traffic (tranco-list.eu)")
    for i, domain in enumerate(domains, 1):
        if i > 1:
            time.sleep(1.1)  # the Tranco API allows one query per second
        try:
            rank = links.site_rank(domain)
        except KeyboardInterrupt:
            raise
        except Exception as e:
            print(f"  {domain}: FAILED: {type(e).__name__}: {e}")
            continue  # left unranked; retried on the next enrich
        conn.execute("INSERT OR REPLACE INTO site_ranks (domain, rank, checked_at) VALUES (?, ?, ?)",
                     (domain, rank, db.now()))
        conn.commit()


def _enrich_github(conn: sqlite3.Connection, cfg: Config, retry: bool, limit: int | None) -> None:
    """Research every GitHub entity: API metadata, README summary, and checks of Reel claims about it."""
    gh = GitHub(cfg.github_token)
    sql = "SELECT * FROM entities WHERE canonical_key LIKE 'github:%' AND enriched_at IS NULL"
    if not retry:
        sql += " AND enrich_error IS NULL"
    rows = conn.execute(sql + " ORDER BY id" + (f" LIMIT {int(limit)}" if limit else "")).fetchall()
    print(f"enrich: {len(rows)} GitHub repos to research")
    for i, ent in enumerate(rows, 1):
        owner, name = github_repo(ent["canonical_key"].removeprefix("github:"))
        print(f"  [{i}/{len(rows)}] {owner}/{name} ... ", end="", flush=True)
        try:
            meta = gh.repo(owner, name)
            full = meta["full_name"]
            # Renamed or differently-cased repos collapse into one entity
            ent_id, done = _rekey(conn, ent, f"github:{full.lower()}")
            if done:
                print(f"merged into {full}")
                continue  # its new claims are checked in the pass below

            readme = gh.readme(full)
            research = analyze.research_repo(cfg.claude_model, full, meta["description"], readme)
            _check_claims(conn, cfg, ent_id, full, readme)
            conn.execute(
                "UPDATE entities SET name = ?, url = ?, description = ?, metadata_json = ?, research_json = ?, "
                "enriched_at = ?, enrich_error = NULL, updated_at = ? WHERE id = ?",
                (full, f"https://github.com/{full}", meta["description"], db.dumps(meta),
                 research.model_dump_json(), db.now(), db.now(), ent_id),
            )
            conn.commit()
            print("ok")
        except NotFound:
            conn.execute("UPDATE entities SET enrich_error = 'not_found', updated_at = ? WHERE id = ?",
                         (db.now(), ent["id"]))
            conn.commit()
            print("not found")
        except KeyboardInterrupt:
            raise
        except anthropic.AuthenticationError:
            conn.rollback()
            print("FAILED")
            _bad_key()
        except Exception as e:
            conn.execute("UPDATE entities SET enrich_error = ?, updated_at = ? WHERE id = ?",
                         (f"{type(e).__name__}: {e}"[:2000], db.now(), ent["id"]))
            conn.commit()
            print(f"FAILED: {type(e).__name__}: {e}")

    # Claims from Reels analyzed after their repo was already researched
    stale = conn.execute(
        "SELECT DISTINCT e.id, e.name FROM entities e JOIN claims c ON c.entity_id = e.id "
        "WHERE e.enriched_at IS NOT NULL AND e.canonical_key LIKE 'github:%' AND c.verification_status = 'unverified'"
    ).fetchall()
    for ent in stale:
        print(f"  checking new claims about {ent['name']} ... ", end="", flush=True)
        try:
            _check_claims(conn, cfg, ent["id"], ent["name"], gh.readme(ent["name"]))
            conn.commit()
            print("ok")
        except anthropic.AuthenticationError:
            conn.rollback()
            _bad_key()
        except Exception as e:
            conn.rollback()
            print(f"FAILED: {type(e).__name__}: {e}")


def _enrich_links(conn: sqlite3.Connection, cfg: Config, retry: bool, limit: int | None) -> None:
    """YouTube videos (found by title when the Reel showed no link) and web pages: title, description, thumbnail."""
    ranks = site_ranks(conn)
    rows = []
    for e in conn.execute("SELECT * FROM entities WHERE canonical_key NOT LIKE 'github:%' AND enriched_at IS NULL "
                          "AND (url IS NOT NULL OR kind = 'video') ORDER BY id"):
        # Well-known sites are hidden in the report and often block bots, so don't fetch them
        if is_well_known(e["kind"], e["url"], ranks.get(site_domain(e["url"]) or ""), cfg.well_known_rank):
            if e["enrich_error"]:
                conn.execute("UPDATE entities SET enrich_error = NULL WHERE id = ?", (e["id"],))
        elif retry or not e["enrich_error"]:
            rows.append(e)
    conn.commit()
    rows = rows[:limit] if limit else rows
    print(f"enrich: {len(rows)} videos and links to look up")
    for i, ent in enumerate(rows, 1):
        print(f"  [{i}/{len(rows)}] {ent['name'][:70]} ... ", end="", flush=True)
        try:
            url = ent["url"]
            if not url:
                author = json.loads(ent["metadata_json"] or "{}").get("author")
                url = links.youtube_search(ent["name"], author)
                if not url:
                    conn.execute("UPDATE entities SET enrich_error = 'not_found', updated_at = ? WHERE id = ?",
                                 (db.now(), ent["id"]))
                    conn.commit()
                    print("no matching YouTube video")
                    continue
            if links.is_youtube_video(url):
                meta = links.youtube_info(url)
                kind = "video"
            else:
                meta = links.page_info(url)
                kind = ent["kind"]
            ent_id, done = _rekey(conn, ent, entity_key(kind, ent["name"], meta["url"]))
            if done:
                print("merged into existing entry")
                continue
            # A video's real title beats the one read off the Reel; a page <title> is usually SEO filler
            name = (meta["title"] or ent["name"]) if kind == "video" else ent["name"]
            conn.execute(
                "UPDATE entities SET kind = ?, name = ?, url = ?, description = ?, metadata_json = ?, "
                "enriched_at = ?, enrich_error = NULL, updated_at = ? WHERE id = ?",
                (kind, name, meta["url"], meta["description"], db.dumps(meta), db.now(), db.now(), ent_id),
            )
            conn.commit()
            print("ok")
        except KeyboardInterrupt:
            raise
        except Exception as e:
            conn.rollback()
            msg = re.sub(r"\x1b\[[0-9;]*m", "", f"{type(e).__name__}: {e}")
            conn.execute("UPDATE entities SET enrich_error = ?, updated_at = ? WHERE id = ?",
                         (msg[:2000], db.now(), ent["id"]))
            conn.commit()
            print(f"FAILED: {msg.splitlines()[0][:150]}")


def _check_claims(conn: sqlite3.Connection, cfg: Config, ent_id: int, full: str, readme: str) -> None:
    claims = conn.execute("SELECT id, text FROM claims WHERE entity_id = ? AND verification_status = 'unverified'",
                          (ent_id,)).fetchall()
    if not claims or not readme:
        return
    checks = analyze.check_claims(cfg.claude_model, full, readme, [c["text"] for c in claims])
    for chk in checks.checks:
        if 0 <= chk.index < len(claims):
            conn.execute("UPDATE claims SET verification_status = ?, verification_notes = ? WHERE id = ?",
                         (chk.status, chk.notes, claims[chk.index]["id"]))


def reset(conn: sqlite3.Connection, cfg: Config, shortcode: str, stage: str) -> None:
    """Send a source back to an earlier stage. Going back past 'fetched' re-downloads the video."""
    if stage not in db.STAGES:
        raise SystemExit(f"stage must be one of {db.STAGES}")
    row = conn.execute("SELECT id FROM sources WHERE shortcode = ?", (shortcode,)).fetchone()
    if not row:
        raise SystemExit(f"No source {shortcode}")
    if db.STAGES.index(stage) < db.STAGES.index("framed") and not cfg.keep_media:
        stage = "new"
        shutil.rmtree(cfg.reel_dir(shortcode) / "frames", ignore_errors=True)
    db.advance(conn, row["id"], stage)
    print(f"{shortcode} reset to '{stage}'")


def status(conn: sqlite3.Connection) -> None:
    print("Sources by stage:")
    for st in db.STAGES:
        n = conn.execute("SELECT COUNT(*) FROM sources WHERE stage = ? AND error IS NULL", (st,)).fetchone()[0]
        print(f"  {st:<12} {n}")
    failed = conn.execute(
        "SELECT shortcode, error_stage, error, attempts FROM sources WHERE error IS NOT NULL ORDER BY error_stage"
    ).fetchall()
    if failed:
        print(f"\nFailed ({len(failed)}), retry with --retry:")
        for r in failed:
            print(f"  {r['shortcode']:<14} {r['error_stage']:<12} x{r['attempts']}  {r['error'][:110]}")
    ents = conn.execute(
        "SELECT kind, COUNT(*) n FROM entities GROUP BY kind ORDER BY n DESC"
    ).fetchall()
    if ents:
        print("\nEntities: " + ", ".join(f"{r['kind']} {r['n']}" for r in ents))
        pending_gh = conn.execute(
            "SELECT COUNT(*) FROM entities WHERE canonical_key LIKE 'github:%' AND enriched_at IS NULL"
        ).fetchone()[0]
        print(f"GitHub repos not yet enriched: {pending_gh}")
