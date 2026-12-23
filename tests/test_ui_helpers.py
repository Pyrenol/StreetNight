"""Headless tests for pure UI helper functions and callback state transitions."""

import io
import json
import urllib.request

import pytest
from PIL import Image

from streetnight.config import StreetNightParams
from streetnight.ui import map_panel, theme


def test_apply_toner_filter_light_and_dark():
    src = Image.new("RGB", (32, 32), (240, 240, 240))
    light = map_panel.apply_toner_filter(src, dark_mode=False)
    dark = map_panel.apply_toner_filter(src, dark_mode=True)

    assert light.mode == "RGB" and light.size == (32, 32)
    assert dark.mode == "RGB" and dark.size == (32, 32)
    assert light.getpixel((0, 0))[0] > dark.getpixel((0, 0))[0]


def test_geocode_place_parses_nominatim_response(monkeypatch):
    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def _fake_urlopen(req, timeout=10.0, context=None):
        assert "StreetNight/" in req.get_header("User-agent")
        payload = [{"lat": "52.3676", "lon": "4.9041", "display_name": "Amsterdam, Netherlands"}]
        return _FakeResp(json.dumps(payload).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", _fake_urlopen)
    res = map_panel.geocode_place("Amsterdam")
    assert res == (52.3676, 4.9041, "Amsterdam, Netherlands")


def test_resolve_palette_explicit_modes():
    assert theme.resolve_palette("light")[0] == "light"
    assert theme.resolve_palette("dark")[0] == "dark"


def test_app_on_complete_updates_ui_for_all_modes():
    tk = pytest.importorskip("tkinter")
    from streetnight.ui.app import StreetNightApp

    class _StubWidget:
        def __init__(self):
            self.state: dict = {}

        def config(self, **kwargs):
            self.state.update(kwargs)

    class _StubNotebook:
        def __init__(self):
            self.selected = None

        def select(self, idx):
            self.selected = idx

    class _StubPreview:
        def __init__(self):
            self.calls = []

        def set_image(self, pil_img, cols, rows, label="", tile_indexing="top_left"):
            self.calls.append((pil_img, cols, rows, label, tile_indexing))

    def _make_app():
        app = StreetNightApp.__new__(StreetNightApp)
        app.is_running = True
        app.gen_btn = _StubWidget()
        app.save_btn = _StubWidget()
        app.notebook = _StubNotebook()
        app.preview_panel = _StubPreview()
        statuses = []
        app._update_status = lambda pct, msg: statuses.append((pct, msg))
        return app, statuses

    dummy_img = Image.new("RGBA", (16, 16), (0, 0, 0, 255))

    # 1. Single tile RGBA
    app, statuses = _make_app()
    app._on_complete(dummy_img, StreetNightParams(img_size=16, output_mode="rgba"), None, dummy_img)
    assert app.is_running is False
    assert app.gen_btn.state["state"] == tk.NORMAL
    assert app.save_btn.state["state"] == tk.NORMAL
    assert app.save_btn.state["text"] == "Save PNG (RGBA)"
    assert statuses[-1][0] == 100
    assert app.notebook.selected == 1
    assert app.preview_panel.calls[-1][3]

    # 2. Single tile RGB black
    app, statuses = _make_app()
    app._on_complete(
        dummy_img, StreetNightParams(img_size=16, output_mode="rgb_black"), None, dummy_img
    )
    assert app.save_btn.state["state"] == tk.NORMAL
    assert app.save_btn.state["text"] == "Save PNG (RGB)"
    assert statuses[-1][0] == 100
    assert "RGB" in app.preview_panel.calls[-1][3]

    # 3. Multi-tile grid with center indexing
    app, statuses = _make_app()
    grid_params = StreetNightParams(
        grid_cols=2, grid_rows=2, img_size=16, tile_indexing="center", output_mode="rgb_black"
    )
    app._on_complete(dummy_img, grid_params, None, dummy_img)
    assert app.save_btn.state["state"] == tk.NORMAL
    assert app.save_btn.state["text"] == "Export 4 Grid PNGs"
    assert statuses[-1][0] == 100
    assert app.preview_panel.calls[-1][4] == "center"
    assert "2×2" in app.preview_panel.calls[-1][3]

    # 4. Streamed mode
    app, statuses = _make_app()
    app._on_complete(None, grid_params, "/tmp/out", dummy_img)
    assert app.save_btn.state["state"] == tk.DISABLED
    assert app.save_btn.state["text"] == "Streamed to Folder"
    assert statuses[-1][0] == 100
    assert "Streamed Mosaic" in app.preview_panel.calls[-1][3]