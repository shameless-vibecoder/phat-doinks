"""Tests for the standalone GUI-first / CLI-capable launcher."""

import types
from unittest.mock import MagicMock, patch

from meme_sorter.launcher import dispatch


def test_launcher_no_args_starts_gui():
    fake_gui = types.ModuleType("meme_sorter.gui")
    fake_gui.launch_gui = MagicMock()
    with patch.dict("sys.modules", {"meme_sorter.gui": fake_gui}):
        dispatch([])
    fake_gui.launch_gui.assert_called_once_with(None)


def test_launcher_dir_arg_starts_gui_on_dir(tmp_path):
    fake_gui = types.ModuleType("meme_sorter.gui")
    fake_gui.launch_gui = MagicMock()
    with patch.dict("sys.modules", {"meme_sorter.gui": fake_gui}):
        dispatch([str(tmp_path)])
    fake_gui.launch_gui.assert_called_once_with(tmp_path.resolve())


def test_launcher_subcommand_and_flags_dispatch_to_cli():
    with patch("meme_sorter.cli.main.main") as mock_cli:
        dispatch(["--version"])
    mock_cli.assert_called_once_with(args=["--version"], prog_name="phat-doinks")

    with patch("meme_sorter.cli.main.main") as mock_cli:
        dispatch(["sort", ".", "--dry-run"])
    mock_cli.assert_called_once_with(args=["sort", ".", "--dry-run"], prog_name="phat-doinks")
