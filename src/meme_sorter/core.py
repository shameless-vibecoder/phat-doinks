"""Core sorting orchestrator."""

from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
import hashlib
from pathlib import Path
import shutil
import threading
import time

from meme_sorter.classifier import classify_image, strip_external_id_prefix
from meme_sorter.config import get_backend_model, get_state_dir
from meme_sorter.events import (
    EventBus,
    FileProcessed,
    ProgressUpdate,
    RunComplete,
    RunStarted,
)
from meme_sorter.metadata import MemeRecord, MetadataStore
from meme_sorter.models import AppConfig
from meme_sorter.prompt import build_prompt
from meme_sorter.state import StateStore


def _get_media_extensions(config: AppConfig) -> set[str]:
    img = {"." + e.lstrip(".").lower() for e in config.processing.image_extensions}
    vid = {"." + e.lstrip(".").lower() for e in config.processing.video_extensions}
    return img | vid


def _safe_move(src: Path, dest_dir: Path, new_name: str | None = None) -> Path:
    """Move a file to dest_dir, optionally renaming it. Never overwrites existing files."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    ext = src.suffix
    stem = new_name if new_name else src.stem
    dest = dest_dir / f"{stem}{ext}"

    if dest.resolve() == src.resolve():
        return src

    if dest.exists():
        h = hashlib.md5(str(src).encode("utf-8", errors="replace")).hexdigest()[:6]
        dest = dest_dir / f"{stem}_{h}{ext}"
        counter = 1
        while dest.exists() and dest.resolve() != src.resolve():
            dest = dest_dir / f"{stem}_{h}_{counter}{ext}"
            counter += 1

    shutil.move(str(src), str(dest))
    return dest


def _safe_restore(dest: Path, original_source: Path) -> Path:
    """Restore a moved file to its exact original source path without overwriting anything."""
    original_source.parent.mkdir(parents=True, exist_ok=True)
    target = original_source
    if target.exists() and target.resolve() != dest.resolve():
        h = hashlib.md5(str(dest).encode("utf-8", errors="replace")).hexdigest()[:6]
        target = original_source.parent / f"{original_source.stem}_{h}{original_source.suffix}"
        counter = 1
        while target.exists() and target.resolve() != dest.resolve():
            target = (
                original_source.parent
                / f"{original_source.stem}_{h}_{counter}{original_source.suffix}"
            )
            counter += 1
    shutil.move(str(dest), str(target))
    return target


def category_folder(meme_dir: Path, category: str, config: AppConfig) -> Path:
    """Resolve a category name to its folder path, respecting parent nesting."""
    if category == config.non_meme_folder:
        return meme_dir / config.non_meme_folder
    cat = config.categories.get(category)
    if cat and cat.parent and cat.parent in config.categories and cat.parent != category:
        return meme_dir / cat.parent / category
    return meme_dir / category


# Backward-compatible internal alias
_category_folder = category_folder
_get_backend_model = get_backend_model


def _resolve_final_stem(
    config: AppConfig,
    img_path: Path,
    meme: MemeRecord | None,
    resolved_slug: str | None,
) -> str | None:
    """Compute the destination filename stem according to processing.filename_mode."""
    mode = config.processing.filename_mode
    if mode == "keep":
        return None

    clean_slug = strip_external_id_prefix(resolved_slug or "")
    if not clean_slug:
        clean_slug = strip_external_id_prefix(img_path.stem) or img_path.stem

    if mode == "slug" or meme is None:
        return clean_slug

    return f"{meme.external_id}{clean_slug}"


def collect_unsorted(meme_dir: Path, config: AppConfig) -> list[Path]:
    """Collect unsorted media files from the root meme directory."""
    exts = _get_media_extensions(config)
    return sorted(
        f for f in meme_dir.iterdir()
        if f.is_file() and f.suffix.lower() in exts
    )


def collect_for_recheck(
    meme_dir: Path, config: AppConfig, folder: str | None = None
) -> list[tuple[Path, str]]:
    """Collect files from category folders for rechecking.

    Returns list of (file_path, current_category), respecting parent/child nesting.
    """
    exts = _get_media_extensions(config)
    folders = [folder] if folder else list(config.categories.keys()) + [config.non_meme_folder]

    files: list[tuple[Path, str]] = []
    seen_dirs: set[Path] = set()
    for cat in folders:
        cat_dir = category_folder(meme_dir, cat, config)
        if not cat_dir.is_dir():
            continue
        resolved = cat_dir.resolve()
        if resolved in seen_dirs:
            continue
        seen_dirs.add(resolved)
        for f in sorted(cat_dir.iterdir()):
            if f.is_file() and f.suffix.lower() in exts:
                files.append((f, cat))
    return files


def _iter_classified(
    items: list,
    worker_fn,
    max_workers: int,
    stop_event: threading.Event | None,
):
    """Submit work in a bounded window and yield results as they complete.

    Stops submitting new tasks immediately if stop_event is set or the caller breaks out.
    """
    workers = max(1, int(max_workers))
    max_in_flight = workers * 2
    it = iter(items)
    pending: set[Future] = set()
    exhausted = False

    executor = ThreadPoolExecutor(max_workers=workers)
    try:
        while True:
            while not exhausted and len(pending) < max_in_flight:
                if stop_event and stop_event.is_set():
                    exhausted = True
                    break
                try:
                    item = next(it)
                except StopIteration:
                    exhausted = True
                    break
                pending.add(executor.submit(worker_fn, item))

            if not pending:
                break

            if stop_event and stop_event.is_set():
                break

            done, pending = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
            for future in done:
                yield future.result()
                if stop_event and stop_event.is_set():
                    break
    finally:
        for future in pending:
            future.cancel()
        executor.shutdown(wait=False, cancel_futures=True)


def run_sort(
    meme_dir: Path,
    config: AppConfig,
    bus: EventBus,
    state: StateStore,
    dry_run: bool = False,
    limit: int = 0,
    resume_run_id: str | None = None,
    stop_event: threading.Event | None = None,
) -> None:
    """Sort unsorted memes from the root directory."""
    images = collect_unsorted(meme_dir, config)
    prompt = build_prompt(config)
    non_meme_dir = meme_dir / config.non_meme_folder
    lib_path = get_state_dir(meme_dir) / "library.db"
    metadata: MetadataStore | None = None
    if not dry_run or lib_path.exists():
        metadata = MetadataStore(lib_path)

    run_id: str | None = None
    if not dry_run:
        if resume_run_id:
            run_id = resume_run_id
            already_done = state.get_processed_paths(run_id)
            images = [f for f in images if str(f) not in already_done]
        else:
            run_id = state.new_run("sort")

    if limit > 0:
        images = images[:limit]

    if not dry_run:
        non_meme_dir.mkdir(parents=True, exist_ok=True)
        for cat in config.categories:
            category_folder(meme_dir, cat, config).mkdir(parents=True, exist_ok=True)

    bus.emit(RunStarted(total=len(images), mode="sort"))

    errors = 0
    moved = 0
    processed = 0
    start_time = time.time()
    model_name = get_backend_model(config)

    def process_one(img_path: Path):
        return img_path, classify_image(img_path, prompt, config)

    try:
        for img_path, result in _iter_classified(
            images, process_one, config.processing.workers, stop_event
        ):
            if result.fatal:
                errors += 1
                bus.emit(FileProcessed(
                    path=img_path,
                    current_category="(unsorted)",
                    new_category=result.category,
                    is_meme=result.is_meme,
                    moved=False,
                    error=f"FATAL: {result.error}",
                    dest_path=None,
                ))
                break

            if result.error:
                # Never move or mark processed when classification failed.
                errors += 1
                processed += 1
                bus.emit(FileProcessed(
                    path=img_path,
                    current_category="(unsorted)",
                    new_category="(skipped)",
                    is_meme=result.is_meme,
                    moved=False,
                    error=result.error,
                    dest_path=None,
                ))
                bus.emit(ProgressUpdate(
                    current=processed,
                    total=len(images),
                    elapsed=time.time() - start_time,
                ))
                continue

            resolved_category = result.category if result.is_meme else config.non_meme_folder
            resolved_slug = result.filename or strip_external_id_prefix(img_path.stem) or img_path.stem

            meme: MemeRecord | None = None
            override: dict | None = None
            if dry_run:
                if metadata is not None:
                    meme = metadata.find_meme_by_file(img_path)
                    if meme is not None:
                        override = metadata.get_manual_override(meme.meme_id)
            else:
                assert metadata is not None and run_id is not None
                meme = metadata.ensure_meme(img_path)
                metadata.record_vision_result(
                    meme.meme_id,
                    model_name,
                    result.raw_result or {},
                    run_id,
                )
                override = metadata.get_manual_override(meme.meme_id)

            if override:
                if override.get("folder"):
                    resolved_category = override["folder"]
                if override.get("slug"):
                    resolved_slug = override["slug"]

            effective_is_meme = resolved_category != config.non_meme_folder
            dest_dir = (
                category_folder(meme_dir, resolved_category, config)
                if effective_is_meme
                else non_meme_dir
            )

            did_move = False
            dest: Path | None = None
            if not dry_run:
                assert metadata is not None and meme is not None and run_id is not None
                final_stem = _resolve_final_stem(config, img_path, meme, resolved_slug)
                dest = _safe_move(img_path, dest_dir, final_stem)
                did_move = True
                metadata.update_file_location(
                    meme.meme_id,
                    dest,
                    status="sorted" if effective_is_meme else "not_meme",
                    folder=resolved_category,
                    slug=strip_external_id_prefix(resolved_slug),
                )
                state.record_move(
                    run_id, str(img_path), str(dest),
                    resolved_category, effective_is_meme,
                )
                state.mark_processed(
                    str(img_path), resolved_category,
                    effective_is_meme, model_name, run_id,
                )
                moved += 1

            processed += 1

            bus.emit(FileProcessed(
                path=img_path,
                current_category="(unsorted)",
                new_category=resolved_category,
                is_meme=effective_is_meme,
                moved=did_move,
                error=None,
                dest_path=dest,
                confidence=result.confidence,
                visual_summary=result.visual_summary,
                raw_category=result.raw_result.get("category") if result.raw_result else None,
            ))
            bus.emit(ProgressUpdate(
                current=processed,
                total=len(images),
                elapsed=time.time() - start_time,
            ))
    finally:
        if metadata is not None:
            metadata.close()

    duration = time.time() - start_time
    if not dry_run and run_id is not None:
        state.finish_run(run_id, processed, moved, errors)

    bus.emit(RunComplete(
        processed=processed, moved=moved, kept=0,
        errors=errors, duration=duration,
    ))


def run_recheck(
    meme_dir: Path,
    config: AppConfig,
    bus: EventBus,
    state: StateStore,
    dry_run: bool = False,
    limit: int = 0,
    folder: str | None = None,
    resume_run_id: str | None = None,
    stop_event: threading.Event | None = None,
) -> None:
    """Re-classify files already in category folders."""
    images = collect_for_recheck(meme_dir, config, folder)
    prompt = build_prompt(config)
    non_meme_dir = meme_dir / config.non_meme_folder
    lib_path = get_state_dir(meme_dir) / "library.db"
    metadata: MetadataStore | None = None
    if not dry_run or lib_path.exists():
        metadata = MetadataStore(lib_path)

    run_id: str | None = None
    if not dry_run:
        if resume_run_id:
            run_id = resume_run_id
            already_done = state.get_processed_paths(run_id)
            images = [(f, c) for f, c in images if str(f) not in already_done]
        else:
            run_id = state.new_run("recheck")

    if limit > 0:
        images = images[:limit]

    if not dry_run:
        non_meme_dir.mkdir(parents=True, exist_ok=True)
        for cat in config.categories:
            category_folder(meme_dir, cat, config).mkdir(parents=True, exist_ok=True)

    bus.emit(RunStarted(total=len(images), mode="recheck"))

    errors = 0
    moved = 0
    kept = 0
    processed = 0
    start_time = time.time()
    model_name = get_backend_model(config)

    def process_one(item):
        img_path, current_cat = item
        return img_path, current_cat, classify_image(img_path, prompt, config)

    try:
        for img_path, current_cat, result in _iter_classified(
            images, process_one, config.processing.workers, stop_event
        ):
            if result.fatal:
                errors += 1
                bus.emit(FileProcessed(
                    path=img_path,
                    current_category=current_cat,
                    new_category=result.category,
                    is_meme=result.is_meme,
                    moved=False,
                    error=f"FATAL: {result.error}",
                    dest_path=None,
                ))
                break

            if result.error:
                # Never move or mark processed when classification failed.
                errors += 1
                processed += 1
                bus.emit(FileProcessed(
                    path=img_path,
                    current_category=current_cat,
                    new_category=current_cat,
                    is_meme=result.is_meme,
                    moved=False,
                    error=result.error,
                    dest_path=None,
                ))
                bus.emit(ProgressUpdate(
                    current=processed,
                    total=len(images),
                    elapsed=time.time() - start_time,
                ))
                continue

            new_cat = result.category if result.is_meme else config.non_meme_folder
            resolved_slug = result.filename or strip_external_id_prefix(img_path.stem) or img_path.stem

            meme: MemeRecord | None = None
            override: dict | None = None
            if dry_run:
                if metadata is not None:
                    meme = metadata.find_meme_by_file(img_path)
                    if meme is not None:
                        override = metadata.get_manual_override(meme.meme_id)
            else:
                assert metadata is not None and run_id is not None
                meme = metadata.ensure_meme(img_path)
                metadata.record_vision_result(
                    meme.meme_id,
                    model_name,
                    result.raw_result or {},
                    run_id,
                )
                override = metadata.get_manual_override(meme.meme_id)

            if override:
                if override.get("folder"):
                    new_cat = override["folder"]
                if override.get("slug"):
                    resolved_slug = override["slug"]

            effective_is_meme = new_cat != config.non_meme_folder
            needs_move = new_cat != current_cat
            did_move = False
            dest: Path | None = None

            if needs_move:
                if not dry_run:
                    assert metadata is not None and meme is not None and run_id is not None
                    dest_dir = (
                        category_folder(meme_dir, new_cat, config)
                        if effective_is_meme
                        else non_meme_dir
                    )
                    final_stem = _resolve_final_stem(config, img_path, meme, resolved_slug)
                    dest = _safe_move(img_path, dest_dir, final_stem)
                    did_move = True
                    moved += 1
                    metadata.update_file_location(
                        meme.meme_id,
                        dest,
                        status="sorted" if effective_is_meme else "not_meme",
                        folder=new_cat,
                        slug=strip_external_id_prefix(resolved_slug),
                    )
                    state.record_move(
                        run_id, str(img_path), str(dest),
                        new_cat, effective_is_meme,
                    )
            else:
                kept += 1

            if not dry_run and run_id is not None:
                state.mark_processed(
                    str(img_path), new_cat,
                    effective_is_meme, model_name, run_id,
                )

            processed += 1

            bus.emit(FileProcessed(
                path=img_path,
                current_category=current_cat,
                new_category=new_cat,
                is_meme=effective_is_meme,
                moved=did_move,
                error=None,
                dest_path=dest,
                confidence=result.confidence,
                visual_summary=result.visual_summary,
                raw_category=result.raw_result.get("category") if result.raw_result else None,
            ))
            bus.emit(ProgressUpdate(
                current=processed,
                total=len(images),
                elapsed=time.time() - start_time,
            ))
    finally:
        if metadata is not None:
            metadata.close()

    duration = time.time() - start_time
    if not dry_run and run_id is not None:
        state.finish_run(run_id, processed, moved, errors)

    bus.emit(RunComplete(
        processed=processed, moved=moved, kept=kept,
        errors=errors, duration=duration,
    ))


def run_undo(
    state: StateStore,
    run_id: str | None = None,
    meme_dir: Path | None = None,
) -> int:
    """Undo moves from a run, restoring exact original filenames and updating library.db."""
    batch = state.get_undo_batch(run_id)
    if not batch:
        return 0

    reverted = 0
    move_ids: list[int] = []
    restored_sources: list[str] = []

    lib_path = state.db_path.parent / "library.db"
    metadata = MetadataStore(lib_path) if lib_path.exists() else None
    resolved_meme_dir = meme_dir or state.db_path.parent.parent

    try:
        for move in batch:
            dest = Path(move["dest_path"])
            src = Path(move["source_path"])

            if dest.exists():
                target = _safe_restore(dest, src)
                reverted += 1
                if metadata is not None:
                    metadata.revert_file_location(
                        move["dest_path"], target, meme_dir=resolved_meme_dir
                    )

            move_ids.append(move["id"])
            restored_sources.append(move["source_path"])
    finally:
        if metadata is not None:
            metadata.close()

    state.mark_undone(move_ids)
    state.clear_processed(restored_sources)
    return reverted
