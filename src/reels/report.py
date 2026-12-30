"""Render the database into a single static HTML page at data/index.html."""

import json
import shutil
import sqlite3
from pathlib import Path

from . import db
from .config import Config
from .normalize import is_well_known, site_domain
from .pipeline import site_ranks


def _j(value: str | None, default):
    return json.loads(value) if value else default


def build_data(conn: sqlite3.Connection, cfg: Config) -> dict:
    claims_by_source: dict[int, list] = {}
    claims_by_entity: dict[int, list] = {}
    for c in conn.execute(
        "SELECT c.*, e.name entity_name, s.shortcode FROM claims c "
        "LEFT JOIN entities e ON e.id = c.entity_id JOIN sources s ON s.id = c.source_id"
    ):
        item = {"text": c["text"], "status": c["verification_status"], "notes": c["verification_notes"],
                "entity": c["entity_name"], "source": c["shortcode"]}
        claims_by_source.setdefault(c["source_id"], []).append(item)
        if c["entity_id"]:
            claims_by_entity.setdefault(c["entity_id"], []).append(item)

    mentions_by_source: dict[int, list] = {}
    sources_by_entity: dict[int, list] = {}
    for m in conn.execute(
        "SELECT m.*, s.shortcode, s.creator FROM mentions m JOIN sources s ON s.id = m.source_id"
    ):
        mentions_by_source.setdefault(m["source_id"], []).append(
            {"entity": m["entity_id"], "evidence": m["evidence"], "evidence_text": m["evidence_text"]})
        sources_by_entity.setdefault(m["entity_id"], []).append(
            {"shortcode": m["shortcode"], "creator": m["creator"], "evidence": m["evidence"]})

    ranks = site_ranks(conn)
    entities = []
    for e in conn.execute("SELECT * FROM entities ORDER BY id"):
        meta = _j(e["metadata_json"], {})
        rank = ranks.get(site_domain(e["url"]) or "")
        entities.append({
            "id": e["id"], "key": e["canonical_key"], "kind": e["kind"], "name": e["name"], "url": e["url"],
            "description": e["description"], "meta": meta, "research": _j(e["research_json"], None),
            "error": e["enrich_error"], "sources": sources_by_entity.get(e["id"], []),
            "claims": claims_by_entity.get(e["id"], []), "rank": rank,
            "well_known": is_well_known(e["kind"], e["url"], rank, cfg.well_known_rank),
        })

    reels = []
    for s in conn.execute("SELECT * FROM sources ORDER BY COALESCE(saved_at, created_at) DESC"):
        frames_dir = cfg.reel_dir(s["shortcode"]) / "frames"
        frames = sorted(p.relative_to(cfg.data_dir).as_posix() for p in frames_dir.glob("*.jpg"))
        reels.append({
            "shortcode": s["shortcode"], "url": s["url"], "creator": s["creator"], "caption": s["caption"],
            "summary": s["summary"], "category": s["category"], "topics": _j(s["topics_json"], []),
            "commands": _j(s["commands_json"], []), "transcript": s["transcript"], "posted_at": s["posted_at"],
            "saved_at": s["saved_at"], "duration": s["duration"], "views": s["view_count"],
            "stage": s["stage"], "error": s["error"], "error_stage": s["error_stage"], "frames": frames,
            "mentions": mentions_by_source.get(s["id"], []), "claims": claims_by_source.get(s["id"], []),
        })
    return {"reels": reels, "entities": entities, "well_known_rank": cfg.well_known_rank,
            "fetch_problem": db.get_meta(conn, "fetch_problem")}


STATIC = Path(__file__).parent / "static"  # home-screen icon and manifest, copied next to the page


def write(conn: sqlite3.Connection, cfg: Config) -> Path:
    data = json.dumps(build_data(conn, cfg), ensure_ascii=False).replace("</", "<\\/")
    out = cfg.data_dir / "index.html"
    for f in STATIC.iterdir():
        shutil.copyfile(f, cfg.data_dir / f.name)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(TEMPLATE.replace("__DATA__", data))
    tmp.replace(out)  # atomic, so a page load during a run never gets half a file
    return out


TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="Reels">
<link rel="icon" type="image/svg+xml" href="favicon.svg">
<link rel="apple-touch-icon" href="icon.png">
<link rel="manifest" href="manifest.webmanifest">
<meta name="theme-color" content="#f7f7f5" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#151514" media="(prefers-color-scheme: dark)">
<title>Reel Research</title>
<style>
:root {
  --bg: #f7f7f5; --panel: #ffffff; --text: #1d1d1b; --muted: #6b6b66; --border: #e3e2dd;
  --accent: #2f5bd3; --chip: #efeee9; --ok: #237a46; --warn: #a86a00; --bad: #b3261e;
  color-scheme: light;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #151514; --panel: #1f1f1d; --text: #ecebe6; --muted: #9b9a94; --border: #33332f;
    --accent: #7d9cff; --chip: #2a2a27; --ok: #5cc48a; --warn: #e3a63b; --bad: #f2776e;
    color-scheme: dark;
  }
}
:root[data-theme="dark"] {
  --bg: #151514; --panel: #1f1f1d; --text: #ecebe6; --muted: #9b9a94; --border: #33332f;
  --accent: #7d9cff; --chip: #2a2a27; --ok: #5cc48a; --warn: #e3a63b; --bad: #f2776e;
  color-scheme: dark;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text);
  font: 14px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, sans-serif; }
a { color: var(--accent); text-decoration: none; } a:hover { text-decoration: underline; }
header { position: sticky; top: 0; z-index: 5; background: var(--bg); border-bottom: 1px solid var(--border);
  padding: 14px 0 10px; }
.wrap { max-width: 1272px; margin: 0 auto; padding-left: 16px; padding-right: 16px; }
h1 { font-size: 18px; margin: 0 0 2px; }
.stats { color: var(--muted); font-size: 13px; }
.bar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 10px; }
.tabs button, .chip { border: 1px solid var(--border); background: var(--panel); color: var(--text);
  border-radius: 999px; padding: 4px 12px; font: inherit; font-size: 13px; cursor: pointer; }
.tabs button.on, .chip.on { background: var(--text); color: var(--bg); border-color: var(--text); }
input[type=search] { flex: 1 1 220px; min-width: 0; padding: 7px 12px; border-radius: 8px;
  border: 1px solid var(--border); background: var(--panel); color: var(--text); font: inherit; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.chip.known { border-style: dashed; color: var(--muted); }
main { padding-top: 16px; padding-bottom: 32px; }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: 14px; }
.card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; overflow: hidden;
  display: flex; flex-direction: column; cursor: pointer; }
.card:hover { border-color: var(--muted); }
.thumbs { display: flex; height: 150px; background: var(--chip); }
.thumbs img { flex: 1; min-width: 0; object-fit: cover; }
.card .body { padding: 10px 12px 12px; display: flex; flex-direction: column; gap: 6px; }
.meta { color: var(--muted); font-size: 12px; display: flex; gap: 8px; flex-wrap: wrap; }
.badge { display: inline-block; font-size: 11px; padding: 1px 8px; border-radius: 999px; background: var(--chip);
  color: var(--text); white-space: nowrap; }
.badge.cat { background: var(--accent); color: var(--bg); }
.badge.err { background: var(--bad); color: #fff; }
.tags { display: flex; flex-wrap: wrap; gap: 4px; }
.summary { margin: 0; }
table { width: 100%; border-collapse: collapse; background: var(--panel); border: 1px solid var(--border);
  border-radius: 10px; overflow: hidden; }
th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid var(--border); vertical-align: top; }
th { font-size: 12px; color: var(--muted); font-weight: 600; cursor: pointer; user-select: none; white-space: nowrap; }
a.badge { color: var(--text); } a.badge:hover { text-decoration: none; background: var(--border); }
.srch { font-size: 11px; color: var(--muted); font-weight: 400; }
.namecell { display: flex; gap: 10px; align-items: flex-start; }
.vthumb { position: relative; display: block; flex: none; width: 112px; aspect-ratio: 16 / 9; border-radius: 6px;
  overflow: hidden; background: var(--chip); }
.vthumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
.vthumb.lg { width: min(360px, 100%); }
.dur { position: absolute; right: 4px; bottom: 4px; background: rgba(0,0,0,.78); color: #fff; font-size: 11px;
  padding: 0 4px; border-radius: 3px; }
.btn { display: inline-block; margin-top: 8px; padding: 5px 12px; border-radius: 999px; background: var(--accent);
  color: var(--bg); font-size: 13px; } .btn:hover { text-decoration: none; opacity: .9; }
ul.refs { list-style: none; padding: 0; margin: 0; display: grid; gap: 10px; }
ul.refs li { display: flex; gap: 10px; align-items: flex-start; }
tr.ent { cursor: pointer; } tr.ent:hover td { background: var(--chip); }
td.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.tablewrap { overflow-x: auto; }
.detail td { background: var(--bg); }
.research { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 10px 20px; }
.research h4, dialog h4 { margin: 8px 0 2px; font-size: 12px; color: var(--muted); text-transform: uppercase;
  letter-spacing: .04em; }
.research p, dialog p { margin: 0; }
ul.claims { margin: 0; padding-left: 18px; }
.st-supported { color: var(--ok); } .st-partially_supported, .st-unclear { color: var(--warn); }
.st-contradicted { color: var(--bad); } .st-unverified { color: var(--muted); }
dialog { width: min(900px, calc(100vw - 32px)); max-height: calc(100vh - 48px); border: 1px solid var(--border);
  border-radius: 12px; background: var(--panel); color: var(--text); padding: 0; }
dialog::backdrop { background: rgba(0,0,0,.45); }
.dlg-head { display: flex; justify-content: space-between; gap: 12px; padding: 14px 18px;
  border-bottom: 1px solid var(--border); position: sticky; top: 0; background: var(--panel); }
.dlg-body { padding: 4px 18px 18px; }
.close { border: 0; background: none; color: var(--muted); font-size: 22px; cursor: pointer; line-height: 1; }
.filmstrip { display: flex; gap: 6px; overflow-x: auto; padding: 10px 0; }
.filmstrip img { height: 220px; border-radius: 6px; }
pre { white-space: pre-wrap; word-break: break-word; background: var(--bg); border: 1px solid var(--border);
  border-radius: 8px; padding: 10px; font: 12px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace;
  max-height: 340px; overflow: auto; margin: 0; }
.empty { color: var(--muted); padding: 40px 0; text-align: center; }
#refresh { margin-left: auto; }
#refresh:disabled { opacity: .6; cursor: progress; }
#refreshlog { display: none; margin-top: 8px; max-height: 160px; }
#refreshlog.show { display: block; }
.notice { display: none; border: 1px solid var(--warn); border-left-width: 4px; border-radius: 8px;
  background: var(--panel); padding: 8px 12px; margin-bottom: 14px; }
.notice.show { display: block; }
#sort { display: none; }
body:has(dialog[open]) { overflow: hidden; }
@media (max-width: 640px) {
  .hide-sm { display: none; }
  .wrap { padding-left: max(12px, env(safe-area-inset-left)); padding-right: max(12px, env(safe-area-inset-right)); }
  header { padding-top: max(10px, env(safe-area-inset-top)); }
  main { padding-top: 12px; padding-bottom: max(32px, env(safe-area-inset-bottom)); }
  h1 { display: none; }
  .stats { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .tabs button, .chip { min-height: 40px; padding: 6px 14px; font-size: 14px; }
  input[type=search], #sort { font-size: 16px; min-height: 42px; }  /* below 16px iOS zooms in on focus */
  input[type=search] { order: 3; flex-basis: 100%; }
  .chips { flex-wrap: nowrap; overflow-x: auto; scrollbar-width: none; margin-left: -12px; margin-right: -12px; padding: 0 12px; }
  .chip { flex: none; }
  .grid { grid-template-columns: 1fr; }
  .tags { gap: 8px; } .tags a.badge { font-size: 13px; padding: 6px 12px; white-space: normal; }
  #sort.show { display: block; width: 100%; margin-bottom: 12px; padding: 6px 10px; border-radius: 8px;
    border: 1px solid var(--border); background: var(--panel); color: var(--text); font-family: inherit; }
  /* The table becomes a stack of cards */
  table, tbody { display: block; border: 0; background: none; border-radius: 0; } thead { display: none; }
  tr.ent { display: flex; flex-wrap: wrap; gap: 4px 14px; align-items: center; margin-top: 10px; padding: 12px;
    background: var(--panel); border: 1px solid var(--border); border-radius: 10px; }
  tr.ent:hover td { background: none; }
  tr.ent td { padding: 0; border: 0; color: var(--muted); font-size: 13px; }
  tr.ent td:first-child { flex: 0 0 100%; color: var(--text); font-size: 15px; overflow-wrap: anywhere; }
  tr.ent td.hide-sm { display: block; } td[data-label]:not(:empty)::before { content: attr(data-label) " "; }
  tr.ent td:empty { display: none; }
  tr.detail, .detail td { display: block; } .detail td { padding: 8px 12px; border: 0; }
  .vthumb { width: 96px; }
  /* A Reel fills the screen */
  dialog { width: 100vw; max-width: none; height: 100dvh; max-height: none; margin: 0; border: 0; border-radius: 0; }
  .dlg-head { padding: max(10px, env(safe-area-inset-top)) 14px 10px; }
  .dlg-body { padding: 4px 14px max(24px, env(safe-area-inset-bottom)); overflow-wrap: anywhere; }
  .close { flex: none; width: 44px; height: 44px; font-size: 30px; }
  .filmstrip { scroll-snap-type: x proximity; } .filmstrip img { height: 52vh; scroll-snap-align: start; }
}
</style>
</head>
<body>
<header><div class="wrap">
  <h1>Reel Research</h1>
  <div class="stats" id="stats"></div>
  <div class="bar">
    <div class="tabs"><button data-tab="reels" class="on">Reels</button> <button data-tab="entities">Links &amp; repos</button></div>
    <input type="search" id="q" placeholder="Search summaries, transcripts, repos…">
    <span class="tabs"><button id="refresh" hidden title="Pull new Reels from Google Keep, process them, and update this page">↻ Refresh<span class="hide-sm"> from Keep</span></button></span>
  </div>
  <pre id="refreshlog"></pre>
  <div class="chips" id="chips"></div>
</div></header>
<main class="wrap"><div class="notice" id="notice"></div>
  <select id="sort" aria-label="Sort by"></select><div id="main"></div></main>
<dialog id="dlg"></dialog>
<script>
const DATA = __DATA__;
const LABELS = {github_repo:"GitHub repo", agent_skill:"Agent skill", mcp_server:"MCP server", model:"Model",
  dev_tool:"Dev tool", technique:"Technique", paper:"Paper", news:"News", other:"Other", library:"Library",
  product:"Product", website:"Website", company:"Company", video:"Video", article:"Article", resources:"Resources"};
const FAILED = {fetched: "download failed", transcribed: "transcription failed", framed: "frame extraction failed",
  analyzed: "analysis failed"};
const STATUS = {supported:"✓ supported", partially_supported:"◐ partially", contradicted:"✗ contradicted",
  unclear:"? unclear", unverified:"· unverified"};
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const label = k => LABELS[k] || k || "Unanalyzed";
const ents = Object.fromEntries(DATA.entities.map(e => [e.id, e]));
const fmtN = n => n == null ? "" : n >= 1e6 ? (n / 1e6).toFixed(n >= 1e7 ? 0 : 1) + "M"
  : n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1) + "k" : String(n);
const fmtD = d => !d ? "" : /^\d{8}$/.test(d) ? `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6)}` : d.slice(0, 10);
const fmtDur = t => {
  if (!t) return "";
  t = Math.round(t);
  const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), sec = String(t % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
};
const ATTR = `target="_blank" rel="noopener"`;

// Every reference is clickable: its own URL, or a search when the Reel gave no link
function linkFor(e) {
  if (e.url) return {href: e.url, search: false};
  const q = encodeURIComponent(e.name);
  if (e.kind === "video")
    return {href: `https://www.youtube.com/results?search_query=${encodeURIComponent(`${e.name} ${e.meta.author || ""}`.trim())}`, search: true};
  if (["github_repo", "agent_skill", "mcp_server"].includes(e.kind))
    return {href: `https://github.com/search?type=repositories&q=${q}`, search: true};
  return {href: `https://www.google.com/search?q=${q}`, search: true};
}
function entLink(e) {
  const l = linkFor(e);
  return `<a href="${esc(l.href)}" ${ATTR}${l.search ? ` title="No link in the Reel; opens a search"` : ""}>${esc(e.name)}${l.search ? ` <span class="srch">search ↗</span>` : ""}</a>`;
}
function thumb(e, big) {
  if (!e.meta.thumbnail) return "";
  return `<a class="vthumb${big ? " lg" : ""}" href="${esc(e.url)}" ${ATTR} title="Watch on YouTube"><img loading="lazy" src="${esc(e.meta.thumbnail)}" alt="">${
    e.meta.duration ? `<span class="dur">${fmtDur(e.meta.duration)}</span>` : ""}</a>`;
}
function entSubtitle(e) {
  const m = e.meta;
  if (m.type === "youtube") return [m.channel, m.views != null && `${fmtN(m.views)} views`, fmtD(m.upload_date)].filter(Boolean).join(" · ");
  return e.description || e.research?.what_it_does || (e.error === "not_found" ? "No link found" : e.error ? `Lookup failed: ${e.error}` : "");
}
let state = {tab: "reels", q: "", filter: null, sort: "mentions", dir: -1, open: null, showKnown: false};
try { Object.assign(state, JSON.parse(localStorage.getItem("reels-ui") || "{}"), {open: null}); } catch {}
const save = () => { try { localStorage.setItem("reels-ui", JSON.stringify({tab: state.tab, sort: state.sort, dir: state.dir, showKnown: state.showKnown})); } catch {} };
// Popular sites (LinkedIn, Yelp, Claude…) are hidden from cards and the table unless toggled on
const visible = e => state.showKnown || !e.well_known;
const knownCount = DATA.entities.filter(e => e.well_known).length;
const knownBadge = e => e.well_known ? ` <span class="badge" title="Tranco traffic rank #${e.rank}">well-known</span>` : "";

function stats() {
  const r = DATA.reels, done = r.filter(x => x.stage === "analyzed").length, failed = r.filter(x => x.error).length;
  const gh = DATA.entities.filter(e => e.key.startsWith("github:")).length;
  const vids = DATA.entities.filter(e => e.kind === "video").length;
  document.getElementById("stats").textContent =
    `${r.length} reels · ${done} analyzed${failed ? ` · ${failed} failed` : ""} · ${DATA.entities.length} references · ${gh} GitHub repos · ${vids} videos`;
}

function chips() {
  const counts = {};
  const items = state.tab === "reels" ? DATA.reels.map(r => r.category || "_none") : DATA.entities.filter(visible).map(e => e.kind);
  items.forEach(k => counts[k] = (counts[k] || 0) + 1);
  const keys = Object.keys(counts).sort((a, b) => counts[b] - counts[a]);
  const el = document.getElementById("chips");
  el.innerHTML = `<button class="chip ${state.filter ? "" : "on"}" data-f="">All</button>` + keys.map(k =>
    `<button class="chip ${state.filter === k ? "on" : ""}" data-f="${esc(k)}">${esc(k === "_none" ? "Unanalyzed" : label(k))} <span>${counts[k]}</span></button>`).join("")
    + (knownCount ? `<button class="chip known" id="known" title="Websites, products and companies in the top ${fmtN(DATA.well_known_rank)} sites by traffic">${
      state.showKnown ? "Hide" : "Show"} ${knownCount} well-known sites</button>` : "");
  el.querySelectorAll(".chip[data-f]").forEach(b => b.onclick = () => { state.filter = b.dataset.f || null; render(); });
  const known = document.getElementById("known");
  if (known) known.onclick = () => { state.showKnown = !state.showKnown; render(); };
}

function match(text) { return !state.q || text.toLowerCase().includes(state.q); }

function reelText(r) {
  return [r.creator, r.summary, r.caption, r.transcript, r.topics.join(" "), r.commands.join(" "),
    ...r.mentions.map(m => ents[m.entity]?.name)].join(" ");
}

function renderReels() {
  const list = DATA.reels.filter(r => (!state.filter || (r.category || "_none") === state.filter) && match(reelText(r)));
  if (!list.length) return `<div class="empty">No reels match.</div>`;
  return `<div class="grid">` + list.map(r => {
    const thumbs = r.frames.length ? [0, Math.floor(r.frames.length / 2), r.frames.length - 1]
      .filter((v, i, a) => a.indexOf(v) === i).map(i => `<img loading="lazy" src="${esc(r.frames[i])}" alt="">`).join("") : "";
    const refs = r.mentions.map(m => ents[m.entity]).filter(e => e && visible(e));
    return `<article class="card" data-reel="${esc(r.shortcode)}">
      <div class="thumbs">${thumbs}</div>
      <div class="body">
        <div class="meta"><span class="badge ${r.error ? "err" : r.category ? "cat" : ""}">${esc(r.error ? FAILED[r.error_stage] || "failed" : label(r.category))}</span>
          <span>@${esc(r.creator || "?")}</span><span>${fmtD(r.saved_at)}</span></div>
        <p class="summary">${esc(r.summary || (r.error ? r.error.slice(0, 140) : "Stage: " + r.stage))}</p>
        ${refs.length ? `<div class="tags">${refs.map(e => { const l = linkFor(e);
          return `<a class="badge" href="${esc(l.href)}" ${ATTR}>${e.kind === "video" ? "▶ " : ""}${esc(e.name)}</a>`; }).join("")}</div>` : ""}
      </div></article>`;
  }).join("") + `</div>`;
}

function entText(e) {
  return [e.name, e.key, e.description, e.research?.what_it_does, e.meta.channel, e.meta.site_name, e.meta.author,
    ...(e.meta.topics || []), ...e.claims.map(c => c.text)].join(" ");
}

const COLS = [
  ["name", "Name", e => e.name.toLowerCase()],
  ["kind", "Type", e => e.kind],
  ["mentions", "Reels", e => e.sources.length],
  ["stars", "Stars / views", e => e.meta.stars ?? e.meta.views ?? -1],
  ["pushed", "Updated", e => e.meta.pushed_at || fmtD(e.meta.upload_date)],
];

function renderEntities() {
  const col = COLS.find(c => c[0] === state.sort) || COLS[2];
  const list = DATA.entities.filter(e => visible(e) && (!state.filter || e.kind === state.filter) && match(entText(e)))
    .sort((a, b) => { const x = col[2](a), y = col[2](b); return (x < y ? -1 : x > y ? 1 : 0) * state.dir; });
  if (!list.length) return `<div class="empty">No references match.</div>`;
  const head = COLS.map(([k, t]) => `<th data-sort="${k}" class="${k === "pushed" || k === "kind" ? "hide-sm" : ""}">${t}${state.sort === k ? (state.dir > 0 ? " ↑" : " ↓") : ""}</th>`).join("");
  const rows = list.map(e => {
    const m = e.meta;
    const pop = m.stars != null ? `★ ${fmtN(m.stars)}` : m.views != null ? `▶ ${fmtN(m.views)}` : "";
    let html = `<tr class="ent" data-ent="${e.id}">
      <td><div class="namecell">${thumb(e, false)}<div><strong>${entLink(e)}</strong>
        ${m.archived ? ` <span class="badge err">archived</span>` : ""}${knownBadge(e)}
        <div class="meta">${esc(entSubtitle(e).slice(0, 160))}</div></div></div></td>
      <td class="hide-sm"><span class="badge">${esc(label(e.kind))}</span></td>
      <td class="num" data-label="Reels">${e.sources.length}</td>
      <td class="num">${pop}</td>
      <td class="num hide-sm" data-label="Updated">${fmtD(m.pushed_at || m.upload_date)}</td></tr>`;
    if (state.open === e.id) html += `<tr class="detail"><td colspan="5">${entDetail(e)}</td></tr>`;
    return html;
  }).join("");
  return `<div class="tablewrap"><table><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>`;
}

function claimList(claims, showEntity) {
  if (!claims.length) return "<p>None recorded.</p>";
  return `<ul class="claims">` + claims.map(c => `<li>${esc(c.text)}${showEntity && c.entity ? ` <span class="meta">(${esc(c.entity)})</span>` : ""}
    <span class="st-${esc(c.status)}">${esc(STATUS[c.status] || c.status)}</span>${c.notes ? `<div class="meta">${esc(c.notes)}</div>` : ""}</li>`).join("") + `</ul>`;
}

function entDetail(e) {
  const r = e.research, m = e.meta;
  const facts = [m.language, m.license, m.forks != null && `${fmtN(m.forks)} forks`, m.open_issues != null && `${m.open_issues} open issues`,
    m.created_at && `created ${fmtD(m.created_at)}`, m.latest_release && `release ${m.latest_release.tag} (${fmtD(m.latest_release.published_at)})`]
    .filter(Boolean).map(esc).join(" · ");
  return `<div class="research">
    ${r ? `<div><h4>What it does</h4><p>${esc(r.what_it_does)}</p><h4>How it works</h4><p>${esc(r.how_it_works)}</p></div>
      <div><h4>Install</h4><p>${esc(r.install || "Not documented")}</p><h4>Runs locally</h4><p>${esc(r.runs_locally)}</p>
      <h4>Maturity</h4><p>${esc(r.maturity)}</p>${facts ? `<p class="meta">${facts}</p>` : ""}</div>
      <div><h4>Limitations</h4><p>${esc(r.limitations.join("; ") || "None noted")}</p>
      <h4>Related</h4><p>${esc(r.related_projects.join(", ") || "None noted")}</p></div>` :
      m.type === "youtube" ? `<div>${thumb(e, true)}<p class="meta" style="margin-top:6px">${esc(entSubtitle(e))}${m.duration ? ` · ${fmtDur(m.duration)}` : ""}</p>
        <a class="btn" href="${esc(e.url)}" ${ATTR}>▶ Watch on YouTube</a></div>
        ${m.description ? `<div><h4>Description</h4><p>${esc(m.description)}</p></div>` : ""}` :
      m.type === "web" ? `<div><h4>${esc(m.site_name || "Website")}</h4><p>${esc(m.title || e.name)}</p>
        ${m.description ? `<p class="meta">${esc(m.description)}</p>` : ""}<a class="btn" href="${esc(e.url)}" ${ATTR}>Visit site ↗</a></div>` :
      `<div><p class="meta">${e.key.startsWith("github:") ? "Not researched yet. Run <code>reels enrich</code>." :
        e.url ? "Not looked up yet. Run <code>reels enrich</code>." : "The Reel didn't include a link."}</p>
        <a class="btn" href="${esc(linkFor(e).href)}" ${ATTR}>${e.url ? "Open ↗" : "Search for it ↗"}</a></div>`}
    <div><h4>Claims from Reels</h4>${claimList(e.claims, false)}</div>
    <div><h4>Mentioned in</h4><p>${e.sources.map(s => `<a href="#" data-reel="${esc(s.shortcode)}">@${esc(s.creator || s.shortcode)}</a> <span class="meta">(${esc(s.evidence)})</span>`).join(", ")}</p></div>
  </div>`;
}

function openReel(code) {
  const r = DATA.reels.find(x => x.shortcode === code); if (!r) return;
  const refs = r.mentions.map(m => ({m, e: ents[m.entity]})).filter(x => x.e);
  const dlg = document.getElementById("dlg");
  dlg.innerHTML = `<div class="dlg-head"><div><strong>@${esc(r.creator || "?")}</strong>
      <div class="meta"><span class="badge cat">${esc(label(r.category))}</span>
      <span>posted ${fmtD(r.posted_at)}</span><span>saved ${fmtD(r.saved_at)}</span>${r.duration ? `<span>${Math.round(r.duration)}s</span>` : ""}
      ${r.views ? `<span>${fmtN(r.views)} views</span>` : ""}<a href="${esc(r.url)}" target="_blank" rel="noopener">Open on Instagram ↗</a></div></div>
      <button class="close" aria-label="Close">×</button></div>
    <div class="dlg-body">
      ${r.error ? `<h4>${esc(FAILED[r.error_stage] || "Error")}</h4><pre>${esc(r.error)}</pre>` : ""}
      ${r.summary ? `<h4>Summary</h4><p>${esc(r.summary)}</p>` : ""}
      ${r.topics.length ? `<div class="tags" style="margin-top:6px">${r.topics.map(t => `<span class="badge">${esc(t)}</span>`).join("")}</div>` : ""}
      ${r.frames.length ? `<div class="filmstrip">${r.frames.map(f => `<img loading="lazy" src="${esc(f)}" alt="">`).join("")}</div>` : ""}
      ${refs.length ? `<h4>References</h4><ul class="refs">${refs.map(({m, e}) => `<li>${thumb(e, false)}<div>${entLink(e)}
        <span class="badge">${esc(label(e.kind))}</span><div class="meta">${esc(e.kind === "video" && e.meta.type ? entSubtitle(e) : `${m.evidence}: ${m.evidence_text}`)}</div></div></li>`).join("")}</ul>` : ""}
      ${r.commands.length ? `<h4>Commands</h4><pre>${esc(r.commands.join("\n"))}</pre>` : ""}
      <h4>Claims</h4>${claimList(r.claims, true)}
      <h4>Transcript</h4><pre>${esc(r.transcript || "No speech transcribed.")}</pre>
      <h4>Caption</h4><pre>${esc(r.caption || "None.")}</pre>
    </div>`;
  dlg.querySelector(".close").onclick = () => dlg.close();
  dlg.showModal();
  dlg.scrollTop = 0;
  history.pushState({reel: code}, "");  // so the phone's back gesture closes the Reel instead of leaving the page
}

function render() {
  document.querySelectorAll(".tabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === state.tab));
  chips();
  const main = document.getElementById("main");
  main.innerHTML = state.tab === "reels" ? renderReels() : renderEntities();
  const sort = document.getElementById("sort");  // stands in for the table headers on phones
  sort.classList.toggle("show", state.tab === "entities");
  sort.innerHTML = COLS.flatMap(([k, t]) => [-1, 1].map(d =>
    `<option value="${k}:${d}" ${state.sort === k && state.dir === d ? "selected" : ""}>Sort: ${t} ${d > 0 ? "↑" : "↓"}</option>`)).join("");
  save();
}
document.getElementById("sort").onchange = e => { const [k, d] = e.target.value.split(":"); state.sort = k; state.dir = +d; render(); };
const notices = {};
function notice(key, text) {
  notices[key] = text;
  const el = document.getElementById("notice"), all = Object.values(notices).filter(Boolean);
  el.textContent = all.join(" "); el.classList.toggle("show", all.length > 0);
}
notice("fetch", DATA.fetch_problem);

document.querySelectorAll(".tabs button").forEach(b => b.onclick = () => { state.tab = b.dataset.tab; state.filter = null; render(); });
document.getElementById("q").oninput = e => { state.q = e.target.value.trim().toLowerCase(); render(); };
document.addEventListener("click", e => {
  const reel = e.target.closest("[data-reel]");
  if (reel && !e.target.closest("a[href^='http']")) { e.preventDefault(); openReel(reel.dataset.reel); return; }
  const th = e.target.closest("th[data-sort]");
  if (th) { state.dir = state.sort === th.dataset.sort ? -state.dir : (th.dataset.sort === "name" ? 1 : -1); state.sort = th.dataset.sort; render(); return; }
  const row = e.target.closest("tr.ent");
  if (row && !e.target.closest("a")) { const id = +row.dataset.ent; state.open = state.open === id ? null : id; render(); }
});
document.getElementById("dlg").addEventListener("click", e => { if (e.target.id === "dlg") e.target.close(); });
document.getElementById("dlg").addEventListener("close", () => { if (history.state?.reel) history.back(); });
window.addEventListener("popstate", () => { const d = document.getElementById("dlg"); if (d.open) d.close(); });
if (history.state?.reel) history.replaceState(null, "");  // left over from reloading with a Reel open
stats(); render();

// Refresh only works when the page comes from `reels serve`, not from a file:// URL
(async () => {
  if (!location.protocol.startsWith("http")) return;
  const btn = document.getElementById("refresh"), log = document.getElementById("refreshlog");
  const api = async (method) => { const r = await fetch("api/refresh", {method}); return r.json(); };
  let st;
  try { st = await api("GET"); } catch { return; }
  btn.hidden = false;
  if (st.error) notice("run", `The last check failed: ${st.error}`);
  if (st.finished_at) document.getElementById("stats").textContent += ` · checked ${new Date(st.finished_at).toLocaleTimeString([], {hour: "numeric", minute: "2-digit"})}`;
  const idle = btn.innerHTML;
  let clicked = false;
  const poll = async () => {
    try { st = await api("GET"); } catch { setTimeout(poll, 5000); return; }  // e.g. the phone was asleep
    log.textContent = st.log || "Starting…";
    log.scrollTop = log.scrollHeight;
    if (st.running) { btn.disabled = true; btn.textContent = "↻ Refreshing…"; setTimeout(poll, 1500); return; }
    btn.disabled = false; btn.innerHTML = idle;
    if (!clicked) {  // a scheduled run finished: don't reload under someone who is reading
      if (st.error) notice("run", `The last check failed: ${st.error}`);
      else { btn.textContent = "↻ Show latest"; btn.onclick = () => location.reload(); }
      return;
    }
    if (st.error) return;  // keep the log visible so the failure can be read
    location.reload();
  };
  btn.onclick = async () => {
    clicked = true;
    log.classList.add("show"); log.textContent = "Starting…";
    try { await api("POST"); } catch (e) { log.textContent = "Could not start refresh: " + e; return; }
    poll();
  };
  if (st.running) {  // a run was already going when the page loaded
    clicked = !st.scheduled;
    if (clicked) log.classList.add("show");
    poll();
  }
})();
</script>
</body>
</html>
"""
