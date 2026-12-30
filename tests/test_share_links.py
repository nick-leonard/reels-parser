from types import SimpleNamespace

import httpx
import pytest

from reels import db, keep, pipeline
from reels.normalize import find_reel_shortcodes, find_share_links

SHARE = "https://www.instagram.com/share/"


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "reels.db")
    yield c
    c.close()


@pytest.fixture
def web(monkeypatch):
    calls = []

    def get(url, timeout):
        calls.append(url)
        if url.endswith("down"):
            raise httpx.ConnectError("offline")
        target = "accounts/login/" if url.endswith("login") else f"reel/R{url[-1]}/?x=1"
        return httpx.Response(302, headers={"location": f"https://www.instagram.com/{target}"})

    monkeypatch.setattr(keep.httpx, "get", get)
    return calls


def test_share_ids_are_not_shortcodes():
    text = f"{SHARE}Abc1 {SHARE}reel/Def2/ {SHARE}p/Ghi3"
    assert find_reel_shortcodes(text) == []
    assert len(find_share_links(text)) == 3


def test_resolved_once_then_cached(conn, web):
    for _ in range(2):
        assert keep._note_reels(conn, f"{SHARE}aa1\n{SHARE}aa2") == (["R1", "R2"], [])
    assert len(web) == 2


def test_no_request_when_keep_attached_the_real_url(conn, web):
    assert keep._note_reels(conn, f"{SHARE}aa1 https://www.instagram.com/reel/R1/") == (["R1"], [])
    assert web == []


@pytest.mark.parametrize("bad", ["login", "down"])
def test_unresolved_is_reported_and_retried(conn, web, bad):
    for _ in range(2):
        assert keep._note_reels(conn, SHARE + bad) == ([], [SHARE + bad])
    assert len(web) == 2


def test_missing_cookies_file_pauses_downloads(conn, tmp_path):
    conn.execute("INSERT INTO sources (shortcode, url, created_at, updated_at) VALUES ('a', '', '', '')")
    conn.commit()
    pipeline.fetch(conn, SimpleNamespace(cookies_file=tmp_path / "cookies.txt"))
    assert conn.execute("SELECT error FROM sources").fetchone()["error"] is None
    assert "missing" in db.get_meta(conn, "fetch_problem")


def test_fetch_problem_set_and_cleared(conn, tmp_path, monkeypatch):
    conn.execute("INSERT INTO sources (shortcode, url, created_at, updated_at) VALUES ('a', '', '', '')")
    conn.commit()
    cfg = SimpleNamespace(cookies_file=None, data_dir=tmp_path, reel_dir=lambda c: tmp_path / c)

    def boom(*a):
        raise RuntimeError("login required")

    monkeypatch.setattr(pipeline.media, "download", boom)
    pipeline.fetch(conn, cfg)
    assert "expired" in db.get_meta(conn, "fetch_problem")
    monkeypatch.setattr(pipeline.media, "download", lambda *a: ({}, None))
    pipeline.fetch(conn, cfg, retry=True)
    assert db.get_meta(conn, "fetch_problem") is None
