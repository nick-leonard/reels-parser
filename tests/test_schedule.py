import threading
import time
from types import SimpleNamespace

import pytest

from reels import cli


@pytest.fixture
def cfg(tmp_path):
    return SimpleNamespace(db_path=tmp_path / "reels.db", data_dir=tmp_path, archive_processed=False)


def test_scheduled_runs_repeat_and_never_overlap(cfg, monkeypatch):
    monkeypatch.setattr(cli.shutil, "which", lambda _: "ffmpeg")
    runs, second, release = [], threading.Event(), threading.Event()

    def run_all(cfg, conn, retry):
        runs.append(retry)
        if len(runs) == 1:
            release.wait(5)
        else:
            second.set()

    monkeypatch.setattr(cli, "_run_all", run_all)
    r = cli._Refresher(cfg)
    assert r.start() is True          # the button: retries failures
    assert r.start(scheduled=True) is False
    release.set()
    stop = r.every(0.0005)
    assert second.wait(5)
    stop.set()
    while r.running:
        time.sleep(0.01)
    assert runs[:2] == [True, False]  # scheduled: skips failures


@pytest.mark.parametrize("enabled, sync, expected", [(True, True, 1), (False, True, 0), (True, False, 0)])
def test_archives_after_a_run_only_when_enabled(cfg, monkeypatch, enabled, sync, expected):
    calls = []
    cfg.archive_processed = enabled
    monkeypatch.setattr(cli, "cmd_sync", lambda *a: None)
    monkeypatch.setattr(cli, "cmd_archive", lambda args, *a: calls.append(args.dry_run))
    monkeypatch.setattr(cli.report, "write", lambda *a: "page")
    for stage in ("fetch", "transcribe", "frames", "analyze_stage", "enrich"):
        monkeypatch.setattr(cli.pipeline, stage, lambda *a, **k: None)
    assert cli._run_all(cfg, None, sync=sync) == "page"
    assert calls == [False] * expected
