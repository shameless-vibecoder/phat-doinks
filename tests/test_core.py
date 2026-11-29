"""Tests for core sorting, dry-run isolation, error handling, recheck, and undo."""

from unittest.mock import patch

from meme_sorter.core import run_recheck, run_sort, run_undo
from meme_sorter.events import EventBus, RunComplete
from meme_sorter.metadata import MetadataStore
from meme_sorter.models import AppConfig, Category, ClassificationResult
from meme_sorter.state import StateStore


def _make_config(filename_mode: str = "id_slug") -> AppConfig:
    cfg = AppConfig(
        categories={
            "Gaming": Category(name="Gaming", description="Games", priority=6),
            "FromSoft": Category(
                name="FromSoft",
                description="Souls",
                priority=10,
                parent="Gaming",
            ),
            "Shitpost": Category(name="Shitpost", description="Default", priority=0),
        },
        default_category="Shitpost",
    )
    cfg.processing.workers = 1
    cfg.processing.filename_mode = filename_mode
    return cfg


def test_dry_run_has_zero_side_effects(tmp_meme_dir):
    cfg = _make_config()
    state = StateStore(tmp_meme_dir / ".meme-sorter" / "state.db")
    bus = EventBus()
    completed = []
    bus.subscribe(RunComplete, completed.append)

    fake_res = ClassificationResult(is_meme=True, category="Gaming", filename="cool_game")
    with patch("meme_sorter.core.classify_image", return_value=fake_res):
        run_sort(tmp_meme_dir, cfg, bus, state, dry_run=True)

    # All 5 files still in root with original names, no category dirs created, no DB mutations
    assert len(list(tmp_meme_dir.glob("*.jpg"))) == 5
    assert not (tmp_meme_dir / "Gaming").exists()
    assert not (tmp_meme_dir / ".meme-sorter" / "library.db").exists()
    assert state.get_run_history() == []
    assert state.get_stats() == {}
    assert completed[0].processed == 5
    assert completed[0].moved == 0
    state.close()


def test_non_fatal_error_leaves_file_untouched(tmp_meme_dir):
    cfg = _make_config()
    state = StateStore(tmp_meme_dir / ".meme-sorter" / "state.db")
    bus = EventBus()
    completed = []
    bus.subscribe(RunComplete, completed.append)

    def fake_classify(path, prompt, config):
        if path.name == "meme_0.jpg":
            return ClassificationResult(is_meme=True, category="Shitpost", error="JSON parse failed")
        return ClassificationResult(is_meme=True, category="Gaming", filename=path.stem)

    with patch("meme_sorter.core.classify_image", side_effect=fake_classify):
        run_sort(tmp_meme_dir, cfg, bus, state, dry_run=False)

    # Failed file stayed untouched in root and was NOT moved to Shitpost or marked processed
    assert (tmp_meme_dir / "meme_0.jpg").exists()
    assert list((tmp_meme_dir / "Shitpost").glob("*")) == []
    assert not state.is_processed(str(tmp_meme_dir / "meme_0.jpg"))
    assert len(list((tmp_meme_dir / "Gaming").glob("*.jpg"))) == 4
    assert completed[0].errors == 1
    assert completed[0].moved == 4
    state.close()


def test_sort_and_undo_restore_original_filenames_and_library_db(tmp_meme_dir):
    cfg = _make_config(filename_mode="id_slug")
    state = StateStore(tmp_meme_dir / ".meme-sorter" / "state.db")
    bus = EventBus()

    fake_res = ClassificationResult(is_meme=True, category="FromSoft", filename="dark_souls_bonfire")
    with patch("meme_sorter.core.classify_image", return_value=fake_res):
        run_sort(tmp_meme_dir, cfg, bus, state, dry_run=False, limit=2)

    nested_dir = tmp_meme_dir / "Gaming" / "FromSoft"
    moved_files = sorted(nested_dir.glob("*.jpg"))
    assert len(moved_files) == 2
    assert moved_files[0].name.startswith("[#000001]dark_souls_bonfire")

    # Even after a subsequent dry-run, undo still finds and reverts the real sort run
    with patch("meme_sorter.core.classify_image", return_value=fake_res):
        run_sort(tmp_meme_dir, cfg, bus, state, dry_run=True, limit=1)

    reverted = run_undo(state, meme_dir=tmp_meme_dir)
    assert reverted == 2
    assert (tmp_meme_dir / "meme_0.jpg").exists()
    assert (tmp_meme_dir / "meme_1.jpg").exists()
    assert list(nested_dir.glob("*")) == []

    # library.db was reverted to unsorted + original filename
    meta = MetadataStore(tmp_meme_dir / ".meme-sorter" / "library.db")
    rec = meta.get_meme_by_external_id("[#000001]")
    assert rec is not None
    assert rec.status == "unsorted"
    assert rec.current_name in ("meme_0.jpg", "meme_1.jpg")
    meta.close()
    state.close()


def test_filename_mode_keep_and_recheck_no_double_id_prefix(tmp_meme_dir):
    cfg = _make_config(filename_mode="keep")
    state = StateStore(tmp_meme_dir / ".meme-sorter" / "state.db")
    bus = EventBus()

    with patch(
        "meme_sorter.core.classify_image",
        return_value=ClassificationResult(is_meme=True, category="Gaming", filename="ignored_slug"),
    ):
        run_sort(tmp_meme_dir, cfg, bus, state, limit=1)

    assert (tmp_meme_dir / "Gaming" / "meme_0.jpg").exists()

    # Now switch to id_slug and recheck an already-[#000001]-prefixed file with no new slug
    cfg.processing.filename_mode = "id_slug"
    tagged_file = tmp_meme_dir / "Gaming" / "[#000001]existing_slug.jpg"
    (tmp_meme_dir / "Gaming" / "meme_0.jpg").rename(tagged_file)

    with patch(
        "meme_sorter.core.classify_image",
        return_value=ClassificationResult(is_meme=True, category="FromSoft", filename=None),
    ):
        run_recheck(tmp_meme_dir, cfg, bus, state, folder="Gaming")

    dest_files = list((tmp_meme_dir / "Gaming" / "FromSoft").glob("*.jpg"))
    assert len(dest_files) == 1
    assert dest_files[0].name == "[#000001]existing_slug.jpg"
    state.close()
