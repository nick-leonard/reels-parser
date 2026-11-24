# Batch-processing Instagram Reels with reel-scout

Take a list of reel URLs, download them, transcribe/analyze them, and export structured results.

> Commands below come from the reel-scout PyPI page (v1.4.x). Run `reel-scout --help` to confirm flags on your installed version. Run everything on your Mac (or via Claude Code there); the Claude cloud workspace can't reach Instagram.

## 1. Install

```bash
pip install "reel-scout[whisper]"   # includes faster-whisper for transcription
reel-scout config check             # verify yt-dlp, ffmpeg, whisper, etc.
```

Optional: install the Claude skill so you can run `/scout <url>` from Claude Code.

```bash
reel-scout skill install            # copies to ~/.claude/skills/reel-scout
```

## 2. Prepare your URL list

Create `urls.txt`, one URL per line, using canonical reel links:

```
https://www.instagram.com/reel/XXXXXXXXXXX/
https://www.instagram.com/reel/YYYYYYYYYYY/
```

## 3. Authenticate (if needed)

Instagram often blocks anonymous downloads. Export cookies from a browser you're logged into:

```bash
yt-dlp --cookies-from-browser chrome --cookies /tmp/ig_cookies.txt \
       --skip-download "https://www.instagram.com/reel/<code>/"
```

Notes:
- Use a throwaway/secondary Instagram account if you can; automated access with your main account risks flags.
- Keep yt-dlp current (`pip install -U yt-dlp`). Instagram breaks it frequently, and an outdated version is the first thing to check when downloads fail.
- Delete the cookie file when done: `rm /tmp/ig_cookies.txt`.

## 4. Run the batch

```bash
reel-scout analyze --file urls.txt --skip-vision
```

- `--skip-vision` does download + transcription only (faster, cheaper). Drop it to also run frame/vision analysis.
- Single URL: `reel-scout analyze "<url>"`
- Download only: `reel-scout crawl "<url>"`
- Bilingual audio: `WHISPER_MULTILINGUAL=1 WHISPER_CHUNK_LENGTH=15 reel-scout analyze "<url>"`

## 5. Inspect results

```bash
reel-scout list                # all processed videos
reel-scout show <video_id>     # transcript + analysis for one reel
```

## 6. Export

```bash
reel-scout export --format json -o ./export
```

Output is JSON you can load into pandas, a spreadsheet, or hand back to Claude for summarizing/tagging.

## Troubleshooting

| Symptom | Likely fix |
|---|---|
| Login/rate-limit errors | Refresh cookies; slow down; try again later |
| Sudden download failures | Update yt-dlp |
| Empty transcript | Reel may have no speech; check with `reel-scout show` |
| Slow transcription | Skip vision, use a smaller Whisper model if configurable |

## Caveats

- Scraping Instagram violates its Terms of Service. Stick to public reels and modest volumes.
- Only process content you have a legitimate reason to analyze; respect creators' copyright when storing or republishing downloads.
