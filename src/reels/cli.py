import argparse
import functools
import getpass
import json
import re
import shutil
import sys
import threading
import webbrowser
from datetime import UTC, datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from . import config, db, pipeline, report

LOGIN_HELP = """\
One-time Google Keep login (gkeepapi has no official OAuth flow):

  1. In a browser, open https://accounts.google.com/EmbeddedSetup and sign in with the
     Google account that owns your Keep notes. Ignore the page if it spins or errors after login.
  2. Open DevTools → Application → Cookies → accounts.google.com and copy the value of
     the `oauth_token` cookie (it starts with "oauth2_4/"). It expires within minutes.
  3. Paste it below. It is exchanged for a long-lived master token, which is saved to .env.
"""


def _set_env(path: Path, key: str, value: str) -> None:
    if not path.exists():
        example = Path(".env.example")
        path.write_text(example.read_text() if example.exists() else "")
    text = path.read_text()
    line = f"{key}={value}"
    if re.search(rf"^{key}=.*$", text, flags=re.M):
        text = re.sub(rf"^{key}=.*$", lambda _: line, text, flags=re.M)
    else:
        text = text.rstrip("\n") + f"\n{line}\n"
    path.write_text(text)


def cmd_keep_login(args, cfg, conn):
    from .keep import exchange_oauth_token

    print(LOGIN_HELP)
    email = input(f"Google account email [{cfg.keep_email}]: ").strip() or cfg.keep_email
    oauth_token = getpass.getpass("oauth_token cookie (hidden): ").strip()
    token = exchange_oauth_token(email, oauth_token)
    _set_env(Path(".env"), "KEEP_EMAIL", email)
    _set_env(Path(".env"), "KEEP_MASTER_TOKEN", token)
    print("Saved KEEP_EMAIL and KEEP_MASTER_TOKEN to .env")


def cmd_sync(args, cfg, conn):
    from .keep import sync

    s = sync(conn, cfg)
    print(f"Keep notes with label {cfg.keep_label!r}: {s['notes']}")
    print(f"Reel URLs found: {s['urls']}  new: {s['new']}  already tracked: {s['existing']}")


def cmd_archive(args, cfg, conn):
    from .keep import archive

    def show(text):
        line = " ".join(text.split())
        return line if len(line) <= 110 else line[:109] + "…"

    result = archive(conn, cfg, dry_run=args.dry_run)
    print(f"{'Would archive' if args.dry_run else 'Archived'} {len(result['archived'])} Keep notes")
    if args.dry_run:
        for text in result["archived"]:
            print(f"  {show(text)}")
    print(f"Left in place: {len(result['kept'])}")
    for text, reason in result["kept"]:
        print(f"  [{reason}] {show(text)}")


def _rebuild_report(cfg, conn):
    print(f"Updated {report.write(conn, cfg)}")


def cmd_report(args, cfg, conn):
    out = report.write(conn, cfg)
    print(f"Wrote {out}")
    if args.open:
        webbrowser.open(out.resolve().as_uri())


class _Tee:
    """Copies stdout into a buffer so the browser can show refresh progress."""

    def __init__(self, stream, lines: list[str]):
        self.stream, self.lines = stream, lines

    def write(self, text):
        self.stream.write(text)
        if self.lines and not self.lines[-1].endswith("\n"):
            self.lines[-1] += text
        else:
            self.lines.append(text)
        return len(text)

    def flush(self):
        self.stream.flush()


class _Refresher:
    """Runs sync + every stage + report in a background thread, one run at a time."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.running = False
        self.lines: list[str] = []
        self.scheduled = False
        self.started_at = self.finished_at = self.error = None

    def start(self, scheduled: bool = False) -> bool:
        with self.lock:
            if self.running:
                return False
            self.running, self.lines, self.error, self.scheduled = True, [], None, scheduled
            self.started_at, self.finished_at = datetime.now(UTC).isoformat(), None
        threading.Thread(target=self._work, daemon=True).start()
        return True

    def _work(self):
        old = sys.stdout
        sys.stdout = _Tee(old, self.lines)
        try:
            if not shutil.which("ffmpeg"):
                raise RuntimeError("ffmpeg not found on PATH (brew install ffmpeg)")
            # sqlite connections can't cross threads, so the run gets its own
            conn = db.connect(self.cfg.db_path)
            try:
                # The button also retries failures, so it's the way to recover after replacing cookies.txt.
                # Scheduled runs don't, or a deleted Reel would be requested again every hour.
                _run_all(self.cfg, conn, retry=not self.scheduled)
            finally:
                conn.close()
        except BaseException as e:  # noqa: BLE001 - includes SystemExit from a bad API key
            self.error = str(e).strip() or type(e).__name__
            print(f"\nRefresh failed: {self.error}")
        finally:
            sys.stdout = old
            with self.lock:
                self.running = False
                self.finished_at = datetime.now(UTC).isoformat()

    def every(self, minutes: float) -> threading.Event:
        """Run now and then every N minutes, until the returned event is set."""
        stop = threading.Event()

        def loop():
            while not stop.is_set():
                self.start(scheduled=True)  # does nothing if a run is already going
                stop.wait(minutes * 60)

        threading.Thread(target=loop, daemon=True).start()
        return stop

    def status(self) -> dict:
        return {"running": self.running, "scheduled": self.scheduled, "started_at": self.started_at, "finished_at": self.finished_at,
                "error": self.error, "log": "".join(self.lines)[-20000:]}


# DATA_DIR also holds the database, the Keep cache and transcripts, so only the page, its icon and its images are served
_PUBLIC_PATH = re.compile(r"/(index\.html|icon\.png|favicon\.svg|manifest\.webmanifest)?|/reels/[\w-]+/frames/[\w-]+\.jpg", re.ASCII)


class _Handler(SimpleHTTPRequestHandler):
    refresher: _Refresher

    def log_message(self, *args):
        pass

    def end_headers(self):
        if self.path == "/" or self.path.startswith(("/?", "/index.html")):
            self.send_header("Cache-Control", "no-cache")  # the page is rewritten after every run
        super().end_headers()

    def _json(self, code: int, body: dict):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/refresh":
            return self._json(200, self.refresher.status())
        return super().do_GET()

    def send_head(self):  # used by both GET and HEAD
        if not _PUBLIC_PATH.fullmatch(urlsplit(self.path).path):
            self.send_error(404)
            return None
        return super().send_head()

    def do_POST(self):
        if self.path != "/api/refresh":
            return self._json(404, {"error": "not found"})
        # Same-origin only, so another site open in the browser can't trigger a run.
        # The scheme is ignored: behind an HTTPS proxy the browser says https but we're reached over http.
        origin = self.headers.get("Origin")
        if origin and urlsplit(origin).netloc != self.headers.get("Host"):
            return self._json(403, {"error": "cross-origin request refused"})
        started = self.refresher.start()
        return self._json(202 if started else 409, self.refresher.status())


def cmd_serve(args, cfg, conn):
    report.write(conn, cfg)
    refresher = _Refresher(cfg)
    handler_cls = type("Handler", (_Handler,), {"refresher": refresher})
    handler = functools.partial(handler_cls, directory=str(cfg.data_dir))
    # Localhost by default: there is no login, so anything that can reach the port can read your saves
    server = ThreadingHTTPServer((args.host, args.port), handler)
    if args.every:
        refresher.every(args.every)
    url = f"http://localhost:{args.port}/"
    print(f"Serving {cfg.data_dir}/ at {url}  (Ctrl+C to stop)")
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    finally:
        server.server_close()


def _run_all(cfg, conn, retry: bool = False, limit: int | None = None, sync: bool = True):
    if sync:
        cmd_sync(None, cfg, conn)
    for stage in (pipeline.fetch, pipeline.transcribe, pipeline.frames, pipeline.analyze_stage, pipeline.enrich):
        stage(conn, cfg, retry=retry, limit=limit)
    out = report.write(conn, cfg)
    if sync and cfg.archive_processed:
        cmd_archive(argparse.Namespace(dry_run=False), cfg, conn)
    return out


def cmd_run(args, cfg, conn):
    out = _run_all(cfg, conn, retry=args.retry, limit=args.limit, sync=not args.no_sync)
    print(f"Wrote {out}")
    if args.open:
        webbrowser.open(out.resolve().as_uri())


def main() -> None:
    p = argparse.ArgumentParser(prog="reels", description="Saved Instagram Reels → research inventory")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("keep-login", help="one-time Google Keep authentication").set_defaults(fn=cmd_keep_login)
    sub.add_parser("sync", help="import Reel URLs from Keep notes with KEEP_LABEL").set_defaults(fn=cmd_sync)

    ar = sub.add_parser("archive", help="archive Keep notes whose Reels have all been analyzed")
    ar.add_argument("--dry-run", action="store_true", help="only list what would be archived")
    ar.set_defaults(fn=cmd_archive)

    def stage(name, fn, help):
        sp = sub.add_parser(name, help=help)
        sp.add_argument("--retry", action="store_true", help="also retry items that failed this stage")
        sp.add_argument("--limit", type=int, help="process at most N items")
        sp.set_defaults(fn=lambda a, c, k: (fn(k, c, retry=a.retry, limit=a.limit), _rebuild_report(c, k)))

    stage("fetch", pipeline.fetch, "download Reels with yt-dlp")
    stage("transcribe", pipeline.transcribe, "extract audio and transcribe with faster-whisper")
    stage("frames", pipeline.frames, "extract and deduplicate video frames")
    stage("analyze", pipeline.analyze_stage, "analyze with Claude: summary, category, references, claims")
    stage("enrich", pipeline.enrich, "research GitHub repos: metadata, README summary, claim checks")

    rp = sub.add_parser("report", help="write data/index.html")
    rp.add_argument("--open", action="store_true", help="open in the browser")
    rp.set_defaults(fn=cmd_report)

    sv = sub.add_parser("serve", help="rebuild the report and serve it at http://localhost:8000/ (with a Refresh button)")
    sv.add_argument("--port", type=int, default=8000)
    sv.add_argument("--host", default="127.0.0.1", help="address to listen on (there is no login; default 127.0.0.1)")
    sv.add_argument("--every", type=float, default=0, metavar="MINUTES", help="also run the whole pipeline every N minutes")
    sv.add_argument("--open", action="store_true", help="open in the browser")
    sv.set_defaults(fn=cmd_serve)

    run = sub.add_parser("run", help="sync + every stage + report")
    run.add_argument("--retry", action="store_true")
    run.add_argument("--limit", type=int, help="process at most N items per stage")
    run.add_argument("--no-sync", action="store_true", help="skip pulling from Keep")
    run.add_argument("--open", action="store_true")
    run.set_defaults(fn=cmd_run)

    sub.add_parser("status", help="counts per stage and failures").set_defaults(
        fn=lambda a, c, k: pipeline.status(k))

    rs = sub.add_parser("reset", help="send a Reel back to an earlier stage")
    rs.add_argument("shortcode")
    rs.add_argument("stage", choices=db.STAGES)
    rs.set_defaults(fn=lambda a, c, k: pipeline.reset(k, c, a.shortcode, a.stage))

    args = p.parse_args()
    if args.cmd in ("fetch", "transcribe", "frames", "run") and not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg not found on PATH (brew install ffmpeg)")
    cfg = config.load()
    conn = db.connect(cfg.db_path)
    try:
        args.fn(args, cfg, conn)
    except KeyboardInterrupt:
        print("\nInterrupted; progress so far is saved. Re-run to continue.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
