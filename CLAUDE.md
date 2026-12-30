# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

`reels` is a CLI you run by hand. It pulls Instagram Reel URLs from Google Keep notes that have a given label (`KEEP_LABEL`, default "IG Saves"). It downloads and transcribes each Reel and analyzes it with Claude. It researches every referenced GitHub repo, then renders a static HTML overview. The PRD (`Reel Research Inbox — Product Requirements & Technical Design.md`) is the larger vision this is cut down from. Its API server, job queue, phone capture and actions workflow are deliberately out of scope. `reel-scout-guide.md` covers an unrelated third-party tool.

## Commands

The venv uses **Python 3.12**. The system `python3` is 3.15, which faster-whisper/ctranslate2 don't support.

```bash
python3.12 -m venv .venv && .venv/bin/pip install -e '.[dev]'   # setup; also needs ffmpeg on PATH
.venv/bin/pytest -q                                              # tests
.venv/bin/pytest tests/test_normalize.py::test_github_repo_parsing   # single test
.venv/bin/reels keep-login        # one-time: trades browser oauth_token cookie for KEEP_MASTER_TOKEN in .env
.venv/bin/reels run --limit 5     # sync + all stages + report, at most 5 items per stage
.venv/bin/reels status            # counts per stage, failures
.venv/bin/reels <stage> --retry   # stages: fetch, transcribe, frames, analyze, enrich
.venv/bin/reels reset SHORTCODE framed   # e.g. re-run analysis for one Reel
.venv/bin/reels report --open     # writes data/index.html
.venv/bin/reels serve --open      # rebuilds the report, serves DATA_DIR at http://localhost:8000/ (127.0.0.1 only); the page gets a "Refresh from Keep" button
```

Config lives in `.env` (see `.env.example`), loaded with `override=True` so it wins over stale shell exports. An `AuthenticationError` stops the whole run (`pipeline._bad_key`) instead of marking every item failed. Everything generated goes under `DATA_DIR` (default `data/`): `reels.db`, `reels/<shortcode>/` (info.json, transcript.txt, frames/, analysis.json), `keep_state.json` (gkeepapi cache), `index.html`. Creating an empty `data/DEBUG` file makes failed stages print full tracebacks.

## Architecture

- **The pipeline is resumable by design** (`pipeline.py`). Each source row has a `stage` column holding the last completed stage, `new → fetched → transcribed → framed → analyzed` (`db.STAGES`). Each stage function selects rows at the previous stage, so re-running a command only picks up unfinished work. A failure writes `error`/`error_stage` and leaves `stage` unchanged. Failed rows are skipped until `--retry` is passed. `_run` rolls back before recording a failure, so a partial analysis never persists.
- **Media is deleted as it's consumed.** `transcribe` deletes the WAV and `frames` deletes the MP4 (unless `KEEP_MEDIA=true`). Going back past `framed` therefore forces a re-download, which `reset` handles.
- **Deduplication comes from canonical keys** (`normalize.py`). Reels are keyed by shortcode, which is unique in `sources`. Entities are keyed `github:owner/repo` (lowercased), then `youtube:<video id>`, then `url:host/path?query` (tracking params dropped), then `name:kind/slug`. When `enrich` resolves an entity to its real URL (a renamed repo, or a video found by title), `pipeline._rekey` re-keys it or merges it into the existing entity (`db.merge_entity`). A merge into an already-researched repo only checks the new claims.
- **Data model.** `sources` ↔ `mentions` ↔ `entities` is many-to-many; never duplicate an entity per Reel. `claims` hold creator assertions. Their `verification_status` is set only by checking against the repo README in `enrich`, so the creator's claims and the research findings stay separate.
- **All Claude calls go through `analyze._parse`.** It uses `client.messages.parse` with Pydantic `output_format` (`ReelAnalysis`, `RepoResearch`, `ClaimChecks`) and `effort: low`, and raises on `refusal`. The model comes from `CLAUDE_MODEL` (default `claude-haiku-5-5`). Frames are sent as base64 JPEGs. Their filenames (`03_0012s.jpg`) encode the second they came from, which is how frame evidence gets a timestamp.
- **Transcription.** `media.transcribe` reads the WAV with `wave`+numpy and passes the samples to faster-whisper. Don't pass the file path: faster-whisper's PyAV decoder breaks against newer `av` releases.
- **Enrichment has two halves.** `_enrich_github` (`github.py`) reads repos through the REST API only (never clones or runs code). A bare name with no URL is resolved through repo search only for `github_repo`/`mcp_server` kinds, and only on an exact repo-name match. `_enrich_links` (`links.py`) handles everything else that has a URL, plus `video` entities without one: a video is found with yt-dlp `ytsearch5:` using the title and the author hint, and accepted only if the title similarity is at least 0.6. YouTube metadata comes from yt-dlp. Other sites get title, description and image from their HTML `<head>`. Before enrichment, an entity's `metadata_json` holds only `{"author": ...}` from analysis. Web pages keep the analysis name; only videos take their fetched title.
- **Well-known sites.** `enrich` also caches a Tranco traffic rank per registered domain in `site_ranks` (`links.site_rank`, at most 1 request/s; `normalize.site_domain` uses tldextract with private suffixes so `user.github.io` isn't `github.io`). `normalize.is_well_known` (rank ≤ `WELL_KNOWN_RANK`, kind website/product/company, path depth ≤ 1) decides which entities the report hides by default. Those are also skipped by page lookups.
- **Analysis drops Instagram links** (the Reel itself, its creator, the Keep note's link) and deletes entities no mention points to anymore.
- **Report.** `report.py` embeds all data as JSON in one self-contained HTML file with vanilla JS (tabs, search, category filters, a Reel detail dialog, sortable entity table). `linkFor` makes every reference clickable, falling back to a YouTube, GitHub or Google search when there is no URL. Frame images are referenced relative to `DATA_DIR`, so the page has to stay there.
- **Archiving.** `reels archive [--dry-run]` (`keep.archive`) archives a labeled note only when every Reel in it is `analyzed` with no error. `sync` reads archived notes too, so archiving never loses or re-imports a Reel. With `ARCHIVE_PROCESSED=true`, `_run_all` calls it after the report. Nothing else writes to Keep.
- **Share links.** `instagram.com/share/<id>` ids are not shortcodes. `keep._note_reels` resolves them through their redirect when a note has more share links than Reel URLs, and caches them in `share_links`. An unresolved one keeps its note from being archived.
- **`serve` uses an allowlist** (`cli._PUBLIC_PATH`): the page, its icon/manifest (`static/`, copied to `DATA_DIR` by `report.write`) and frame images only, because `DATA_DIR` also holds the database and the Keep cache. New static files need adding there.
- **Hourly checks.** `serve --every MINUTES` starts runs through the same `_Refresher` as the button, so they can't overlap. Scheduled runs skip failed rows; the button retries them. `meta.fetch_problem` holds the download warning shown on the page.
- **Deployment** (`Dockerfile`, `compose.yml`, `deploy/caddy/`, `docs/DEPLOY.md`): the page has no login, so the app container publishes no ports and Caddy binds only the Tailscale address. Keep real domains and addresses in `.env`; this repo is public.
- **Refresh button.** Under `reels serve`, `POST /api/refresh` (same-origin only) runs `cli._run_all` (sync, then every stage, then the report) in a background thread with its own sqlite connection. Only one run can go at a time. stdout is teed into a buffer that `GET /api/refresh` returns. The page polls that endpoint, shows the log, and reloads when the run finishes; if the run fails, the log stays on screen. The button is hidden when the page is opened as a file:// URL.

## External dependencies that break

- **gkeepapi is unofficial** and authenticates with a master token from `gpsoauth`. If `sync` starts failing on auth, re-run `keep-login`.
- **yt-dlp needs browser cookies** for Instagram (`IG_COOKIES_BROWSER`). When downloads suddenly fail, first try `.venv/bin/pip install -U yt-dlp`.
