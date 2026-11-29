"""Tests for CLI commands."""

from unittest.mock import patch

from click.testing import CliRunner

from meme_sorter.cli import main
from meme_sorter.metadata import MetadataStore
from meme_sorter.models import ClassificationResult


def test_cli_init_config_status_and_tag(tmp_meme_dir):
    runner = CliRunner()

    res_init = runner.invoke(main, ["init", str(tmp_meme_dir)])
    assert res_init.exit_code == 0
    assert (tmp_meme_dir / ".meme-sorter" / "config.toml").is_file()
    assert (tmp_meme_dir / ".meme-sorter" / "categories.toml").is_file()

    res_cfg = runner.invoke(main, ["config", str(tmp_meme_dir)])
    assert res_cfg.exit_code == 0
    assert "Backend:" in res_cfg.output
    assert "Filename mode:" in res_cfg.output

    res_status = runner.invoke(main, ["status", str(tmp_meme_dir)])
    assert res_status.exit_code == 0
    assert "(unsorted)" in res_status.output

    # Sort one file then tag it using shorthand numeric ID
    fake = ClassificationResult(is_meme=True, category="Gaming", filename="test_meme")
    with patch("meme_sorter.core.classify_image", return_value=fake):
        res_sort = runner.invoke(
            main, ["sort", str(tmp_meme_dir), "--backend", "ollama", "--limit", "1"]
        )
    assert res_sort.exit_code == 0
    assert (tmp_meme_dir / "Gaming" / "[#000001]test_meme.jpg").is_file()

    res_tag = runner.invoke(main, ["tag", str(tmp_meme_dir), "1", "FromSoft"])
    assert res_tag.exit_code == 0
    assert "[#000001]" in res_tag.output

    meta = MetadataStore(tmp_meme_dir / ".meme-sorter" / "library.db")
    row = meta._get_conn().execute("SELECT tag FROM manual_tags").fetchone()
    assert row["tag"] == "FromSoft"
    meta.close()

    # Undo restores original filename
    res_undo = runner.invoke(main, ["undo", str(tmp_meme_dir)])
    assert res_undo.exit_code == 0
    assert (tmp_meme_dir / "meme_0.jpg").is_file()
    assert not (tmp_meme_dir / "Gaming" / "[#000001]test_meme.jpg").exists()
