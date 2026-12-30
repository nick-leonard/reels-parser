from types import SimpleNamespace

import pytest

from reels import db, keep


class FakeKeep:
    def __init__(self, notes):
        self.notes, self.synced = notes, 0

    def findLabel(self, name):
        return name

    def find(self, labels, archived):
        return [n for n in self.notes if n.archived == archived]

    def sync(self):
        self.synced += 1

    def dump(self):
        return {}


def note(*codes, archived=False):
    text = "\n".join(f"https://www.instagram.com/reel/{c}/" for c in codes) or "just text"
    return SimpleNamespace(title="", text=text, annotations=SimpleNamespace(links=[]), archived=archived)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "reels.db")
    for code, stage, error in [("done1", "analyzed", None), ("done2", "analyzed", None),
                               ("failed", "transcribed", "boom"), ("waiting", "new", None)]:
        conn.execute("INSERT INTO sources (shortcode, url, stage, error, created_at, updated_at) "
                     "VALUES (?, '', ?, ?, '', '')", (code, stage, error))
    notes = [note("done1"), note("done1", "done2"), note("done1", "failed"), note("waiting"),
             note("unknown"), note(), note("done2", archived=True)]
    fake = FakeKeep(notes)
    monkeypatch.setattr(keep, "_keep", lambda cfg: fake)
    yield conn, SimpleNamespace(data_dir=tmp_path, keep_label="IG Saves"), fake
    conn.close()


def test_archives_only_fully_analyzed_notes(setup):
    conn, cfg, fake = setup
    result = keep.archive(conn, cfg)
    assert [n.archived for n in fake.notes] == [True, True, False, False, False, False, True]
    assert len(result["archived"]) == 2 and len(result["kept"]) == 4
    assert fake.synced == 1


def test_dry_run_changes_nothing(setup):
    conn, cfg, fake = setup
    assert len(keep.archive(conn, cfg, dry_run=True)["archived"]) == 2
    assert [n.archived for n in fake.notes] == [False] * 6 + [True]
    assert fake.synced == 0


def test_stale_keep_cache_is_downloaded_again(tmp_path, monkeypatch):
    states = []

    class Client(FakeKeep):
        def __init__(self):
            super().__init__([])

        def authenticate(self, email, token, state=None):
            states.append(state)
            if state is not None:
                raise keep.gkeepapi.exception.ResyncRequiredException("Full resync required")

    monkeypatch.setattr(keep.gkeepapi, "Keep", Client)
    (tmp_path / "keep_state.json").write_text('{"old": 1}')
    keep._keep(SimpleNamespace(data_dir=tmp_path, keep_email="e", keep_master_token="t"))
    assert states == [{"old": 1}, None]
    assert (tmp_path / "keep_state.json").read_text() == "{}"
