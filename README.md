<div align="center">

<img src="src/reels/static/favicon.svg" width="112" alt="reels-parser icon">

# reels-parser

**Turn your saved Instagram Reels into a searchable research inventory.**

[![tests](https://github.com/nick-leonard/reels-parser/actions/workflows/tests.yml/badge.svg)](https://github.com/nick-leonard/reels-parser/actions/workflows/tests.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue?logo=python&logoColor=white)
![Claude](https://img.shields.io/badge/Claude-structured%20outputs-D97757?logo=claude&logoColor=white)
![Docker](https://img.shields.io/badge/docker-compose-2496ED?logo=docker&logoColor=white)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![last commit](https://img.shields.io/github/last-commit/nick-leonard/reels-parser)](https://github.com/nick-leonard/reels-parser/commits/main)

[Quick start](#quick-start) · [How it works](#how-it-works) · [Commands](#commands) · [Home server](#run-it-on-a-home-server) · [Troubleshooting](#troubleshooting)

</div>

---

Reels are full of useful repos, tools and tips, and saving one is usually the last you see of it. reels-parser reads the Reels you've saved to Google Keep, transcribes them, and has Claude pull out every GitHub repo, agent skill, MCP server, video and site they mention. It then researches those references and builds one page where you can search it all.

It's a personal tool for Reels you've saved yourself. It reads your own Keep notes and uses your own Instagram session; it doesn't crawl Instagram.

## What you get

- **A card for every Reel**, with a summary, category, transcript, key frames, commands and links.
- **One deduplicated list of references** across all your Reels, with GitHub stats, README summaries, and YouTube and site previews.
- **Claims checked against the source.** What a creator says about a GitHub repo is compared with its README and marked supported, partially supported, contradicted or unclear.
- **Evidence for every reference**: where it was found (caption, transcript, a specific frame or your note), with a quote.
- **Hands-off mode.** On a home server it checks Keep every hour, archives finished notes, and works from your phone.

## How it works

```mermaid
flowchart LR
    A[Google Keep<br/>notes] --> B[Download<br/>yt-dlp]
    B --> C[Transcribe<br/>faster-whisper]
    C --> D[Extract frames<br/>ffmpeg]
    D --> E[Analyze<br/>Claude]
    E --> F[Enrich<br/>GitHub, YouTube, web]
    F --> G[(SQLite)]
    G --> H[HTML page]
```

- **Structured outputs only.** Every Claude call returns a typed Pydantic model, so the pipeline never parses free text.
- **Multimodal.** Deduplicated video frames go to the model alongside the transcript, so tools that only appear on screen still get picked up.
- **Resumable.** Each Reel moves through the stages independently, with its state in SQLite. Failed steps can be retried without redoing finished work.

## Quick start

You need macOS or Linux with **Python 3.12** and **ffmpeg** (on macOS: `brew install python@3.12 ffmpeg`), plus an [Anthropic API key](https://platform.claude.com/).

```bash
git clone https://github.com/nick-leonard/reels-parser && cd reels-parser
python3.12 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
cp .env.example .env        # then add your ANTHROPIC_API_KEY
```

Connect Google Keep. You do this once, and the command walks you through it:

```bash
reels keep-login
```

Give the Keep notes that hold your Reel links the label **IG Saves**, then try it on a few:

```bash
reels run --limit 5
reels serve --open          # http://localhost:8000
```

The project is called reels-parser; the command it installs is `reels`.

## Configuration

Settings live in `.env`, which takes priority over variables exported in your shell. [.env.example](.env.example) lists them all.

| Setting | Default | What it does |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | | Your Anthropic API key. Required. |
| `CLAUDE_MODEL` | `claude-haiku-5-5` | The model used for analysis and research. |
| `KEEP_LABEL` | `IG Saves` | The Keep label to read. |
| `IG_COOKIES_BROWSER` | `chrome` | A browser where you're logged in to Instagram. Downloads use its cookies. |
| `IG_COOKIES_FILE` | | An exported `cookies.txt` to use instead of the browser. |
| `ARCHIVE_PROCESSED` | `false` | Archive Keep notes after each run, once all their Reels are analyzed. |
| `GITHUB_TOKEN` | | Raises the GitHub API limit from 60 to 5,000 requests an hour. |
| `WHISPER_MODEL` | `small` | `medium` gives better transcripts but is slower. |
| `WELL_KNOWN_RANK` | `5000` | Hides [well-known sites](#hiding-well-known-sites). `0` shows everything. |

## Commands

```bash
reels run                      # sync Keep, process anything new, rebuild the page
reels run --limit 5            # at most 5 Reels per step
reels run --retry              # also retry Reels that failed before
reels run --no-sync            # skip Keep, just process what's already imported
reels serve --open             # serve the page, with a Refresh button
reels serve --every 60         # also run everything once an hour
reels status                   # Reels at each step, plus any failures
reels archive --dry-run        # list the Keep notes that are fully processed
reels archive                  # archive them in Keep
reels reset SHORTCODE framed   # re-analyze one Reel (SHORTCODE is the id in its URL)
```

`reels run` is safe to stop with Ctrl+C and run again, because finished work is never redone.

## The page

`reels serve` listens only on your own machine unless you pass `--host`. The page has two tabs:

- **Reels**: search and filter by category. Open a card for the full transcript, frames, claims and commands.
- **Links & repos**: every reference, sortable. Open a row for its GitHub research, video preview or site description.

You can also open it without a server, using `reels report --open`.

### Hiding well-known sites

Many Reels mention sites everyone already knows (LinkedIn, Yelp, Substack, Claude). They're hidden by default; the dashed **Show N well-known sites** button at the end of the filter row brings them back.

"Well-known" means the site's domain is in the top `WELL_KNOWN_RANK` (default 5,000) of the [Tranco list](https://tranco-list.eu). That's a research ranking of the most-visited domains, built from Chrome usage data, Cloudflare traffic and other sources. Raw visit counts aren't freely available, so a traffic rank is the practical stand-in. For scale: LinkedIn is #18, Yelp #715, Lovable #3,348, Obsidian #5,208, and most niche tools rank below 10,000. Only websites, products and companies linked by their homepage (or one level down) are hidden. A specific article, tweet, model page or product page on a big site stays visible. Ranks are looked up once per domain during `reels enrich`.

## Run it on a home server

[**docs/DEPLOY.md**](docs/DEPLOY.md) covers the full setup:

- **Docker** runs the app, with hourly Keep checks and automatic archiving.
- **Caddy** gives it a name with HTTPS, such as `https://reels.home.example.com`.
- **Tailscale** lets only your own devices reach it. The page has no login, so don't expose it to the internet.

## Where things are stored

Everything is in `data/`, which git ignores. Set `DATA_DIR` to change it.

| Path | Contents |
| --- | --- |
| `reels.db` | Reels, references, mentions and claims (SQLite) |
| `reels/<shortcode>/` | Metadata, transcript, frames and raw analysis for one Reel |
| `index.html` | The page |

Videos and audio are deleted once they've been processed. Set `KEEP_MEDIA=true` to keep them.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| "Anthropic rejected the API key" | The key in `.env` is invalid or revoked. Replace it and run again; nothing was marked failed. |
| Downloads suddenly fail | Update yt-dlp with `pip install -U yt-dlp`, and check that you're still logged in to Instagram, or export a new `cookies.txt`. |
| Keep sync fails on login | Run `reels keep-login` again. |
| You need the full error | Run `touch data/DEBUG`, then try again. |

## Development

```bash
pytest -q
```

[CLAUDE.md](CLAUDE.md) describes the architecture and the design decisions behind it.

Google Keep and Instagram have no official API for this, so reels-parser relies on [gkeepapi](https://github.com/kiwiz/gkeepapi) and [yt-dlp](https://github.com/yt-dlp/yt-dlp), which can break when those sites change. This project isn't affiliated with Instagram, Meta or Google.

## License

MIT. See [LICENSE](LICENSE).
