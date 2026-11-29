"""Tests for sample staging workflow."""

from click.testing import CliRunner

from meme_sorter.cli import main


def test_stage_moves_sample_from_dump(tmp_path):
    meme_dir = tmp_path / "memes"
    dump_dir = meme_dir / "# Dump" / "Animals"
    meme_dir.mkdir()
    dump_dir.mkdir(parents=True)

    for i in range(3):
        (dump_dir / f"cat_{i}.jpg").write_bytes(b"\xff\xd8\xff" + b"\x00" * 32)

    runner = CliRunner()
    result = runner.invoke(main, ["stage", str(meme_dir), "--count", "2", "--seed", "7"])

    assert result.exit_code == 0
    staged = sorted(p.name for p in meme_dir.iterdir() if p.is_file())
    remaining = sorted(p.name for p in dump_dir.iterdir() if p.is_file())

    assert len(staged) == 2
    assert len(remaining) == 1


def test_stage_copy_preserves_dump_files(tmp_path):
    meme_dir = tmp_path / "memes"
    dump_dir = meme_dir / "# Dump"
    meme_dir.mkdir()
    dump_dir.mkdir()
    (dump_dir / "meme.jpg").write_bytes(b"\xff\xd8\xff" + b"\x00" * 32)

    runner = CliRunner()
    result = runner.invoke(main, ["stage", str(meme_dir), "--count", "1", "--copy"])

    assert result.exit_code == 0
    assert (meme_dir / "meme.jpg").is_file()
    assert (dump_dir / "meme.jpg").is_file()
