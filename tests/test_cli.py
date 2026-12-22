"""Tests for headless CLI parsing, preset overrides, and sample rendering."""

import pytest
from PIL import Image

from streetnight.cli import run_cli
from streetnight.exporter import load_preset
from streetnight.main import main


def test_cli_sample_renders_single_png(tmp_path):
    out_file = tmp_path / "test_city.png"
    rc = run_cli(["--sample", "--res", "128", "-o", str(out_file), "-q"])
    assert rc == 0
    assert out_file.is_file()
    with Image.open(out_file) as img:
        assert img.mode == "RGBA"
        assert img.size == (128, 128)


def test_cli_sample_to_directory_with_prefix(tmp_path):
    rc = run_cli(["--sample", "--res", "64", "--prefix", "ci_", "-o", str(tmp_path), "-q"])
    assert rc == 0
    assert (tmp_path / "ci_1_1.png").is_file()


def test_cli_sample_ignores_multitile_grid(tmp_path):
    out_file = tmp_path / "single.png"
    rc = run_cli(
        ["--sample", "--cols", "2", "--rows", "2", "--res", "64", "-o", str(out_file), "-q"]
    )
    assert rc == 0
    assert out_file.is_file()


def test_cli_save_and_override_preset(tmp_path):
    base_preset = tmp_path / "base.json"
    updated_preset = tmp_path / "updated.json"

    assert run_cli(["--seed", "7", "--res", "256", "--save-preset", str(base_preset), "-q"]) == 0
    assert (
        run_cli(
            ["--preset", str(base_preset), "--seed", "99", "--save-preset", str(updated_preset), "-q"]
        )
        == 0
    )

    loaded = load_preset(str(updated_preset))
    assert loaded.seed == 99
    assert loaded.img_size == 256


def test_cli_validation_errors(tmp_path):
    assert (
        run_cli(
            [
                "--local-file",
                str(tmp_path / "missing.osm.pbf"),
                "-o",
                str(tmp_path / "out.png"),
                "-q",
            ]
        )
        == 2
    )
    assert run_cli(["--cols", "99", "-o", str(tmp_path), "-q"]) == 2

    with pytest.raises(SystemExit) as exc_info:
        run_cli([])
    assert exc_info.value.code == 2


def test_main_dispatches_arguments_to_cli(tmp_path):
    out_file = tmp_path / "via_main.png"
    rc = main(["--sample", "--res", "64", "-o", str(out_file), "-q"])
    assert rc == 0
    assert out_file.is_file()