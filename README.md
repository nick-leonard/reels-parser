# reels

Turns the Instagram Reels you've saved to Google Keep into a searchable research inventory.

`reels` finds every Keep note with your label (default **IG Saves**) and downloads each Reel. It transcribes the audio with Whisper and has Claude Haiku pull out the GitHub repos, Claude/agent skills, MCP servers, YouTube videos and sites it mentions. It looks up those references (GitHub stats and README summaries, YouTube titles and thumbnails, page titles), saves everything to SQLite and builds one HTML page to browse it all.

It's a personal research tool for Reels you've saved yourself. It reads your own Keep notes and uses your own browser session; it doesn't crawl Instagram.

## How it works

```
Keep notes ─▶ download (yt-dlp) ─▶ transcribe (faster-whisper) ─▶ frames (ffmpeg, perceptual dedupe)
          ─▶ analyze (Claude Haiku) ─▶ enrich (GitHub API, README research, claim checks) ─▶ SQLite ─▶ HTML report
```

- **Structured outputs only.** Every Claude call goes through `messages.parse` with a Pydantic model, so the pipeline never parses free text. A Reel's analysis is a typed list of references, claims and commands.
- **Evidence on every reference.** The model must say where it found each reference (caption, transcript, a specific frame, or the Keep note) and quote the evidence, which makes misses and hallucinations easy to spot in the report.
- **Multimodal.** Deduplicated video frames go to the model alongside the transcript, so repos and tools that only appear on screen still get picked up.
- **Claim checks.** Creator claims about a GitHub repo are checked against that repo's README and marked supported, partially supported, contradicted or unclear.
- **Resumable stages.** Each Reel moves through the stages independently, and its state lives in SQLite. Failed steps can be retried without redoing finished work.

## Setup (once)

You need macOS (or Linux) with **Python 3.12** and **ffmpeg**:

```bash
brew install python@3.12 ffmpeg
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
cp .env.example .env
```

Edit `.env`:

| Setting | What it is |
|---|---|
| `ANTHROPIC_API_KEY` | Your Anthropic API key. Values in `.env` take priority over keys exported in your shell. |
| `KEEP_LABEL` | The Keep label to read (default `IG Saves`). |
| `IG_COOKIES_BROWSER` | A browser where you're logged in to Instagram (default `chrome`). Downloads use its cookies. |
| `IG_COOKIES_FILE` | Optional. An exported `cookies.txt` to use instead of the browser. |
| `ARCHIVE_PROCESSED` | `true` archives Keep notes at the end of each run, once all their Reels are analyzed (default `false`). |
| `GITHUB_TOKEN` | Optional. Raises the GitHub API limit from 60 to 5,000 requests/hour. |
| `WELL_KNOWN_RANK` | Hides sites in the top N by traffic, such as LinkedIn, Yelp and Claude (default `5000`). `0` shows everything. See below. |
| `WHISPER_MODEL` | `small` by default. Use `medium` for better transcripts, at a slower speed. |

Then connect Google Keep. This is a one-time step; the command walks you through copying a cookie from your browser:

```bash
.venv/bin/reels keep-login
```

## Running it

```bash
.venv/bin/reels run
```

This pulls new notes from Keep and runs every step on anything not yet processed: download → transcribe → frames → analyze → enrich. Then it rebuilds the report. It's safe to stop with Ctrl+C and re-run, because finished work is never redone. Add `--limit 5` to try it on a few Reels first.

Other useful commands:

```bash
.venv/bin/reels status                 # how many Reels are at each step, plus any failures
.venv/bin/reels run --retry            # also retry Reels that failed before
.venv/bin/reels run --no-sync          # skip Keep, just process what's already imported
.venv/bin/reels archive --dry-run      # list the Keep notes that are fully processed
.venv/bin/reels archive                # archive them in Keep (notes with an unfinished Reel stay)
.venv/bin/reels reset SHORTCODE framed # re-analyze one Reel (SHORTCODE is the id in its URL)
```

## Viewing the output

Start the local web server:

```bash
.venv/bin/reels serve --open
```

Then go to **http://localhost:8000/**. `--open` opens it for you. The server rebuilds the report each time it starts, and Ctrl+C stops it. Use `--port 8080` if port 8000 is taken. It only listens on your own machine.

The page is a single self-contained file, so you can also skip the server and open it directly:

```bash
open data/index.html          # or: .venv/bin/reels report --open
```

The page has two tabs:

- **Reels**: one card per Reel with its summary, category and links, plus a search box and category filters. Click a card for the full transcript, frames, creator claims and commands.
- **Links & repos**: every repo, skill, video and site across all Reels, deduplicated and sortable. Click a row for its GitHub research, YouTube preview or site description.

Re-run `reels run` after new saves and refresh the page. Every command that processes Reels also rebuilds the page.

### Hiding well-known sites

Many Reels mention sites everyone already knows (LinkedIn, Yelp, Substack, Claude). They're hidden by default; the dashed **Show N well-known sites** button at the end of the filter row brings them back.

"Well-known" means the site's domain is in the top `WELL_KNOWN_RANK` (default 5,000) of the [Tranco list](https://tranco-list.eu). That's a research ranking of the most-visited domains, built from Chrome usage data, Cloudflare traffic and other sources. Raw visit counts aren't freely available, so a traffic rank is the practical stand-in. For scale: LinkedIn is #18, Yelp #715, Lovable #3,348, Obsidian #5,208, and most niche tools rank below 10,000. Only websites, products and companies linked by their homepage (or one level down) are hidden. A specific article, tweet, model page or product page on a big site stays visible. Ranks are looked up once per domain during `reels enrich`.

## Running it on a home server

[docs/DEPLOY.md](docs/DEPLOY.md) covers Docker, hourly Keep checks, automatic archiving, and opening the page from your phone by name.

## Where things are stored

Everything is in `data/` (set `DATA_DIR` to change it):

- `reels.db`: the SQLite database (Reels, references, mentions, claims)
- `reels/<shortcode>/`: per-Reel metadata, transcript, frames and raw analysis
- `index.html`: the report

Videos and audio are deleted once they've been processed. Set `KEEP_MEDIA=true` to keep them.

## Troubleshooting

- **"Anthropic rejected the API key ending in …XXXX"**: the key in `.env` is invalid or revoked. Fix it and re-run; nothing was marked failed.
- **Downloads suddenly fail**: Instagram changes often. Run `.venv/bin/pip install -U yt-dlp`, and make sure you're still logged in to Instagram in `IG_COOKIES_BROWSER`.
- **Keep sync fails on auth**: run `reels keep-login` again.
- **Want to see a full error**: `touch data/DEBUG`, then re-run.
