import functools
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from reels.cli import _Handler


@pytest.fixture
def request_(tmp_path):
    frames = tmp_path / "reels" / "Ab_-1" / "frames"
    frames.mkdir(parents=True)
    for p in (tmp_path / "index.html", tmp_path / "icon.png", tmp_path / "favicon.svg", tmp_path / "manifest.webmanifest", tmp_path / "reels.db", tmp_path / "keep_state.json",
              frames / "01_0000s.jpg", frames.parent / "info.json"):
        p.write_text("x")
    refresher = SimpleNamespace(start=lambda: True, status=dict)
    cls = type("Handler", (_Handler,), {"refresher": refresher})
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(cls, directory=str(tmp_path)))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def send(method, path, **headers):
        c = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        c.request(method, path, headers=headers)
        status = c.getresponse().status
        c.close()
        return status

    yield send
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("path", ["/", "/index.html", "/?x=1", "/icon.png", "/favicon.svg", "/manifest.webmanifest", "/reels/Ab_-1/frames/01_0000s.jpg", "/api/refresh"])
def test_public_paths(request_, path):
    assert request_("GET", path) == 200


@pytest.mark.parametrize("path", [
    "/reels.db", "/keep_state.json", "/reels/", "/reels/Ab_-1/info.json", "/reels/Ab_-1/frames/",
    "/reels/../reels.db", "/%72eels.db", "//reels.db", "/index.html/../reels.db", "/reels.db?/index.html",
])
def test_private_paths(request_, path):
    assert request_("GET", path) == 404
    assert request_("HEAD", path) == 404


def test_refresh_origin(request_):
    host = "reels.home.example.com"
    assert request_("POST", "/api/refresh", Host=host, Origin=f"https://{host}") == 202
    assert request_("POST", "/api/refresh", Host=host, Origin="https://evil.example") == 403
    assert request_("POST", "/api/refresh", Host=host, Origin="null") == 403
