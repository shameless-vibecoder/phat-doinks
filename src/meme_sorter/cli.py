"""CLI interface using Click."""

import os
from pathlib import Path
import random
import shutil

import click
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from meme_sorter import __version__
from meme_sorter.config import (
    CONFIG_FILENAME,
    build_app_config,
    get_backend_model,
    get_state_dir,
    init_meme_dir,
)
from meme_sorter.core import category_folder, run_recheck, run_sort, run_undo
from meme_sorter.events import (
    EventBus,
    FileProcessed,
    ProgressUpdate,
    RunComplete,
    RunStarted,
)
from meme_sorter.metadata import MetadataStore
from meme_sorter.models import VALID_BACKENDS, VALID_FILENAME_MODES
from meme_sorter.state import StateStore

console = Console()


def _get_media_extensions_from_config(config) -> set[str]:
    return {"." + e.lstrip(".").lower() for e in config.processing.image_extensions} | {
        "." + e.lstrip(".").lower() for e in config.processing.video_extensions
    }


def _get_state_and_config(path, cli_overrides=None):
    meme_dir = Path(path).resolve()
    state_dir = get_state_dir(meme_dir)
    config = build_app_config(meme_dir, cli_overrides)
    state = StateStore(state_dir / "state.db")
    return meme_dir, config, state


def _make_cli_bus(console: Console) -> EventBus:
    """Create an event bus with Rich console output handlers."""
    bus = EventBus()
    stats = {"moved": 0, "kept": 0, "errors": 0, "current": 0, "total": 0}
    move_counts: dict[str, int] = {}

    def on_started(event: RunStarted):
        stats["total"] = event.total
        console.print(f"[bold]{event.mode.upper()} MODE[/bold]: {event.total} files to process")

    def on_processed(event: FileProcessed):
        safe_name = escape(event.path.name[:40])
        safe_cur = escape(event.current_category)
        safe_new = escape(event.new_category)
        if event.error:
            stats["errors"] += 1
            console.print(f"  [red]ERROR[/red] [{safe_name}]: {escape(event.error)}")
            return
        if event.moved:
            stats["moved"] += 1
            cat = event.new_category
            move_counts[cat] = move_counts.get(cat, 0) + 1
            console.print(
                f"  [yellow]MOVE[/yellow] {safe_name}  "
                f"[{safe_cur}] -> [{safe_new}]"
            )
        elif event.current_category == event.new_category:
            stats["kept"] += 1
            console.print(
                f"  [dim]KEEP[/dim] {safe_name}  [{safe_new}]"
            )
        else:
            console.print(
                f"  [cyan]DRY[/cyan]  {safe_name}  "
                f"[{safe_cur}] -> [{safe_new}]"
            )

    def on_progress(event: ProgressUpdate):
        stats["current"] = event.current
        elapsed = event.elapsed
        rate = event.current / elapsed if elapsed > 0 else 0
        eta = (event.total - event.current) / rate if rate > 0 else 0
        console.print(
            f"  [{event.current}/{event.total}] "
            f"{rate:.1f}/s  ETA: {eta / 60:.0f}m  "
            f"moved: {stats['moved']}  errors: {stats['errors']}",
            end="\r",
        )

    def on_complete(event: RunComplete):
        console.print()
        console.print("\n[bold green]Complete![/bold green]")
        console.print(f"  Processed: {event.processed}")
        console.print(f"  Moved:     {event.moved}")
        console.print(f"  Kept:      {event.kept}")
        console.print(f"  Errors:    {event.errors}")
        console.print(f"  Duration:  {event.duration / 60:.1f} minutes")
        if move_counts:
            console.print("\n  Move breakdown:")
            for cat, count in sorted(move_counts.items(), key=lambda x: -x[1]):
                console.print(f"    {cat:40s} {count:5d}")

    bus.subscribe(RunStarted, on_started)
    bus.subscribe(FileProcessed, on_processed)
    bus.subscribe(ProgressUpdate, on_progress)
    bus.subscribe(RunComplete, on_complete)
    return bus


@click.group()
@click.version_option(version=__version__, prog_name="phat-doinks")
def main():
    """Phat Doinks -- sort your meme collection using AI vision models."""


@main.command()
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--categories", "cat_file", type=click.Path(exists=True, dir_okay=False), help="Custom categories TOML file to copy")
def init(path, cat_file):
    """Initialize a meme directory with default config and categories."""
    meme_dir = Path(path).resolve()
    config_dest, cat_dest, created_cfg, created_cats = init_meme_dir(
        meme_dir, cat_file=Path(cat_file) if cat_file else None
    )

    if created_cfg:
        console.print(f"  Created {config_dest}")
    if cat_file:
        console.print(f"  Copied categories from {cat_file}")
    elif created_cats:
        console.print(f"  Created {cat_dest}")

    console.print(f"\n[bold green]Initialized[/bold green] {meme_dir}")
    console.print(f"  Edit categories: {cat_dest}")
    console.print(f"  Edit config:     {config_dest}")


@main.command()
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--dry-run", is_flag=True, help="Classify without moving files or writing DB state")
@click.option("--limit", type=int, default=0, help="Max files to process (0=all)")
@click.option("--resume", is_flag=True, help="Resume an interrupted sort run")
@click.option("--backend", type=click.Choice(VALID_BACKENDS), help="Override vision backend")
@click.option("--workers", type=int, help="Override concurrent workers count")
@click.option("--model", type=str, help="Override model name for the active backend")
@click.option("--endpoint", type=str, help="Override API base URL or Ollama endpoint")
@click.option("--filename-mode", type=click.Choice(VALID_FILENAME_MODES), help="Filename mode: id_slug, slug, or keep")
def sort(path, dry_run, limit, resume, backend, workers, model, endpoint, filename_mode):
    """Sort unsorted memes in the directory."""
    overrides = {
        "backend": backend,
        "workers": workers,
        "model": model,
        "endpoint": endpoint,
        "filename_mode": filename_mode,
    }
    meme_dir, config, state = _get_state_and_config(path, overrides)
    bus = _make_cli_bus(console)

    resume_id = None
    if resume and not dry_run:
        history = state.get_run_history(5)
        for run in history:
            if run["mode"] == "sort" and not run["finished_at"]:
                resume_id = run["run_id"]
                console.print(f"Resuming run {resume_id}")
                break

    try:
        run_sort(meme_dir, config, bus, state, dry_run, limit, resume_id)
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted. Use --resume to continue.[/yellow]")
    finally:
        state.close()


@main.command()
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--dry-run", is_flag=True, help="Classify without moving files or writing DB state")
@click.option("--limit", type=int, default=0, help="Max files to process (0=all)")
@click.option("--resume", is_flag=True, help="Resume an interrupted recheck run")
@click.option("--folder", type=str, help="Only recheck a specific category folder")
@click.option("--backend", type=click.Choice(VALID_BACKENDS), help="Override vision backend")
@click.option("--workers", type=int, help="Override concurrent workers count")
@click.option("--model", type=str, help="Override model name for the active backend")
@click.option("--endpoint", type=str, help="Override API base URL or Ollama endpoint")
@click.option("--filename-mode", type=click.Choice(VALID_FILENAME_MODES), help="Filename mode: id_slug, slug, or keep")
def recheck(path, dry_run, limit, resume, folder, backend, workers, model, endpoint, filename_mode):
    """Re-classify already-sorted files."""
    overrides = {
        "backend": backend,
        "workers": workers,
        "model": model,
        "endpoint": endpoint,
        "filename_mode": filename_mode,
    }
    meme_dir, config, state = _get_state_and_config(path, overrides)
    bus = _make_cli_bus(console)

    resume_id = None
    if resume and not dry_run:
        history = state.get_run_history(5)
        for run in history:
            if run["mode"] == "recheck" and not run["finished_at"]:
                resume_id = run["run_id"]
                console.print(f"Resuming run {resume_id}")
                break

    try:
        run_recheck(meme_dir, config, bus, state, dry_run, limit, folder, resume_id)
    except KeyboardInterrupt:
        console.print("\n[yellow]Interrupted. Use --resume to continue.[/yellow]")
    finally:
        state.close()


@main.command()
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
def status(path):
    """Show current state: file counts per category."""
    meme_dir = Path(path).resolve()
    config = build_app_config(meme_dir)

    table = Table(title=f"Meme Directory: {meme_dir}")
    table.add_column("Category", style="cyan")
    table.add_column("Files", justify="right", style="green")

    total = 0
    exts = _get_media_extensions_from_config(config)

    for cat_name in sorted(config.categories.keys()):
        cat_cfg = config.categories[cat_name]
        cat_dir = category_folder(meme_dir, cat_name, config)
        label = (
            f"{cat_cfg.parent} / {cat_name}"
            if cat_cfg.parent and cat_cfg.parent in config.categories
            else cat_name
        )
        if cat_dir.is_dir():
            count = sum(
                1 for f in cat_dir.iterdir()
                if f.is_file() and f.suffix.lower() in exts
            )
            if count > 0:
                table.add_row(label, str(count))
                total += count

    nm_dir = meme_dir / config.non_meme_folder
    if nm_dir.is_dir():
        count = sum(
            1 for f in nm_dir.iterdir()
            if f.is_file() and f.suffix.lower() in exts
        )
        if count > 0:
            table.add_row(config.non_meme_folder, str(count))
            total += count

    unsorted = sum(
        1 for f in meme_dir.iterdir()
        if f.is_file() and f.suffix.lower() in exts
    )
    if unsorted > 0:
        table.add_row("(unsorted)", str(unsorted))
        total += unsorted

    table.add_section()
    table.add_row("[bold]Total[/bold]", f"[bold]{total}[/bold]")
    console.print(table)


@main.command()
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--run-id", type=str, help="Undo a specific run (default: latest with moves)")
@click.option("--dry-run", is_flag=True, help="Show what would be undone")
def undo(path, run_id, dry_run):
    """Undo the last sort/recheck operation and restore original filenames."""
    meme_dir, _, state = _get_state_and_config(path)
    try:
        batch = state.get_undo_batch(run_id)
        if not batch:
            console.print("Nothing to undo.")
            return

        console.print(f"Will revert {len(batch)} move(s):")
        for move in batch[:10]:
            dest = Path(move["dest_path"])
            src = Path(move["source_path"])
            try:
                rel_src = src.relative_to(meme_dir)
            except ValueError:
                rel_src = src
            console.print(f"  {escape(dest.name)} -> {escape(str(rel_src))}")
        if len(batch) > 10:
            console.print(f"  ... and {len(batch) - 10} more")

        if dry_run:
            console.print("\n[yellow]Dry run -- no files moved.[/yellow]")
            return

        reverted = run_undo(state, run_id, meme_dir=meme_dir)
        console.print(f"\n[bold green]Reverted {reverted} move(s).[/bold green]")
    finally:
        state.close()


@main.command()
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
def gui(path):
    """Launch the graphical interface."""
    try:
        from meme_sorter.gui import launch_gui
    except ImportError:
        console.print("[red]PySide6 not installed.[/red] Install with:")
        console.print('  pip install "phat-doinks[gui] @ git+https://github.com/shameless-vibecoder/phat-doinks.git"')
        raise SystemExit(1)
    launch_gui(Path(path).resolve())


@main.command()
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--edit", is_flag=True, help="Open config.toml in $EDITOR")
def config(path, edit):
    """Show or edit configuration."""
    meme_dir = Path(path).resolve()
    state_dir = get_state_dir(meme_dir)

    if edit:
        config_path = state_dir / CONFIG_FILENAME
        if not config_path.exists():
            console.print(f"No config found. Run [bold]phat-doinks init {path}[/bold] first.")
            return
        click.edit(filename=str(config_path))
        return

    app_config = build_app_config(meme_dir)
    console.print(f"[bold]Meme directory:[/bold] {meme_dir}")
    console.print(f"[bold]State directory:[/bold] {state_dir}")
    console.print(f"[bold]Backend:[/bold] {app_config.backend}")
    console.print(f"[bold]Model:[/bold] {get_backend_model(app_config)}")
    if app_config.backend == "openai":
        console.print(f"[bold]OpenAI base URL:[/bold] {app_config.openai.base_url}")
    elif app_config.backend == "ollama":
        console.print(f"[bold]Ollama endpoint:[/bold] {app_config.ollama.endpoint}")
    elif app_config.backend == "local":
        console.print(f"[bold]Local server URL:[/bold] {app_config.local.base_url}")
    else:
        key_set = bool(app_config.claude.api_key or os.environ.get("ANTHROPIC_API_KEY"))
        console.print(f"[bold]Anthropic API key:[/bold] {'set' if key_set else 'not set'}")
    console.print(f"[bold]Workers:[/bold] {app_config.processing.workers}")
    console.print(f"[bold]Filename mode:[/bold] {app_config.processing.filename_mode}")
    console.print(f"[bold]Default category:[/bold] {app_config.default_category}")
    console.print(f"[bold]Categories:[/bold] {len(app_config.categories)}")
    for name in sorted(app_config.categories):
        cat = app_config.categories[name]
        desc = cat.description
        short = desc[:60] + "..." if len(desc) > 60 else desc
        parent_tag = f" (parent: {cat.parent})" if cat.parent else ""
        console.print(f"  {escape(name)}{escape(parent_tag)}: {escape(short)}")


@main.command()
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
@click.option("--count", type=int, default=20, show_default=True, help="How many files to stage")
@click.option(
    "--source",
    "source_name",
    type=str,
    default="# Dump",
    show_default=True,
    help="Folder under PATH to stage files from",
)
@click.option("--copy", is_flag=True, help="Copy files instead of moving them")
@click.option("--seed", type=int, help="Random seed for repeatable samples")
def stage(path, count, source_name, copy, seed):
    """Stage a small sample from a dump folder into the meme root."""
    meme_dir, app_config, state = _get_state_and_config(path)
    try:
        source_dir = meme_dir / source_name

        if count <= 0:
            console.print("[red]Count must be greater than 0.[/red]")
            raise SystemExit(1)

        if not source_dir.is_dir():
            console.print(f"[red]Source folder not found:[/red] {source_dir}")
            raise SystemExit(1)

        exts = _get_media_extensions_from_config(app_config)
        candidates = sorted(
            f for f in source_dir.rglob("*")
            if f.is_file() and f.suffix.lower() in exts
        )

        if not candidates:
            console.print(f"No media files found under {source_dir}")
            return

        rng = random.Random(seed)
        sample_size = min(count, len(candidates))
        selection = rng.sample(candidates, sample_size)

        staged = []
        for src in selection:
            dest = meme_dir / src.name
            if dest.exists():
                stem = src.stem
                suffix = src.suffix
                i = 1
                while dest.exists():
                    dest = meme_dir / f"{stem}_{i}{suffix}"
                    i += 1
            if copy:
                shutil.copy2(src, dest)
            else:
                shutil.move(src, dest)
            staged.append((src, dest))

        mode = "Copied" if copy else "Moved"
        console.print(
            f"[bold green]{mode} {len(staged)} file(s)[/bold green] "
            f"from {source_dir.name} to {meme_dir}"
        )
        for src, dest in staged[:10]:
            console.print(f"  {escape(str(src.relative_to(source_dir)))} -> {escape(dest.name)}")
        if len(staged) > 10:
            console.print(f"  ... and {len(staged) - 10} more")
    finally:
        state.close()


def _normalize_external_id(raw_id: str) -> str:
    raw_id = raw_id.strip()
    if raw_id.startswith("[#") and raw_id.endswith("]"):
        return raw_id
    if raw_id.startswith("#"):
        digits = raw_id[1:]
        if digits.isdigit():
            return f"[#{int(digits):06d}]"
    if raw_id.isdigit():
        return f"[#{int(raw_id):06d}]"
    return raw_id


@main.command()
@click.argument("path", default=".", type=click.Path(exists=True, file_okay=False))
@click.argument("external_id", type=str)
@click.argument("tags", nargs=-1)
@click.option("--type", "tag_type", default="reference", show_default=True, help="Tag type to store")
def tag(path, external_id, tags, tag_type):
    """Attach manual tags to a meme by stable ID, e.g. '[#000123]' or 123."""
    if not tags:
        console.print("[red]Provide at least one tag.[/red]")
        raise SystemExit(1)

    normalized_id = _normalize_external_id(external_id)
    meme_dir = Path(path).resolve()
    store = MetadataStore(get_state_dir(meme_dir) / "library.db")
    try:
        for tag_value in tags:
            store.add_manual_tag(normalized_id, tag_value, tag_type)
        console.print(
            f"[bold green]Tagged {escape(normalized_id)}[/bold green] "
            f"with {len(tags)} {escape(tag_type)} tag(s)"
        )
    except KeyError:
        console.print(f"[red]Unknown meme ID:[/red] {escape(normalized_id)}")
        raise SystemExit(1)
    finally:
        store.close()


@main.command()
@click.option("--endpoint", type=str, help="Probe a specific Ollama or OpenAI-compatible URL")
def models(endpoint):
    """Detect local AI servers (Ollama, LM Studio, llama.cpp, vLLM) and list models."""
    from meme_sorter.discovery import (
        detect_local_servers,
        probe_ollama,
        probe_openai_compatible,
    )

    if endpoint:
        clean = endpoint.strip().rstrip("/")
        servers = []
        if clean.endswith("/v1") or "/v1/" in clean:
            srv = probe_openai_compatible(clean, name="Custom Server")
            if srv.ok:
                servers.append(srv)
        else:
            ol = probe_ollama(clean)
            if ol.ok:
                servers.append(ol)
            else:
                oai = probe_openai_compatible(clean, name="Custom Server")
                if oai.ok:
                    servers.append(oai)
    else:
        servers = detect_local_servers()

    if not servers:
        console.print(
            "[yellow]No local AI servers detected.[/yellow] "
            "Start Ollama (:11434), LM Studio (:1234), llama-server (:8080), or vLLM (:8000)."
        )
        return

    table = Table(title="Detected Local Models")
    table.add_column("Server", style="cyan")
    table.add_column("Backend", style="magenta")
    table.add_column("Endpoint", style="dim")
    table.add_column("Model", style="green")

    for srv in servers:
        if not srv.models:
            table.add_row(srv.name, srv.backend, srv.endpoint, "(no models loaded)")
            continue
        for m in srv.models:
            table.add_row(srv.name, srv.backend, srv.endpoint, m.display_label())

    console.print(table)
