"""Standalone binary / AppImage launcher.

- No arguments: launches the GUI.
- Single directory argument: launches the GUI on that folder.
- Any CLI subcommand or flag (--help, --version, sort, init, ...): runs the CLI.
"""

import multiprocessing
from pathlib import Path
import sys

_CLI_SUBCOMMANDS = {
    "config",
    "gui",
    "init",
    "models",
    "recheck",
    "sort",
    "stage",
    "status",
    "tag",
    "undo",
}


def dispatch(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)

    if not args:
        from meme_sorter.gui import launch_gui

        launch_gui(None)
        return

    first = args[0]
    if len(args) == 1 and not first.startswith("-") and first not in _CLI_SUBCOMMANDS:
        candidate = Path(first).expanduser()
        if candidate.is_dir():
            from meme_sorter.gui import launch_gui

            launch_gui(candidate.resolve())
            return

    from meme_sorter.cli import main as cli_main

    cli_main.main(args=args, prog_name="phat-doinks")


def main() -> None:
    multiprocessing.freeze_support()
    dispatch()


if __name__ == "__main__":
    main()
