"""Tests for stable meme metadata."""

from meme_sorter.metadata import MetadataStore


def test_ensure_meme_assigns_stable_id(tmp_path):
    db_path = tmp_path / ".meme-sorter" / "library.db"
    store = MetadataStore(db_path)

    meme = tmp_path / "meme.jpg"
    meme.write_bytes(b"abc123")

    first = store.ensure_meme(meme)
    second = store.ensure_meme(meme)

    assert first.external_id == "[#000001]"
    assert second.external_id == first.external_id
    store.close()


def test_manual_tag_lookup_by_external_id(tmp_path):
    db_path = tmp_path / ".meme-sorter" / "library.db"
    store = MetadataStore(db_path)

    meme = tmp_path / "meme.jpg"
    meme.write_bytes(b"abc123")
    record = store.ensure_meme(meme)

    store.add_manual_tag(record.external_id, "FromSoft", "reference")
    row = store._get_conn().execute(
        "SELECT tag, tag_type FROM manual_tags WHERE meme_id=?",
        (record.meme_id,),
    ).fetchone()

    assert row["tag"] == "FromSoft"
    assert row["tag_type"] == "reference"
    store.close()
