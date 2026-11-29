"""Metadata store for stable meme IDs and manual teaching signals."""

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading


@dataclass
class MemeRecord:
    meme_id: int
    external_id: str
    sha256: str
    file_path: str
    current_name: str
    slug: str | None = None
    folder: str | None = None
    status: str | None = None


class MetadataStore:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._lock = threading.Lock()
        conn = self._get_conn()
        self._init_schema_on(conn)

    def _get_conn(self) -> sqlite3.Connection:
        if not hasattr(self._local, "conn") or self._local.conn is None:
            conn = sqlite3.connect(str(self.db_path))
            conn.row_factory = sqlite3.Row
            self._local.conn = conn
        return self._local.conn

    def _init_schema_on(self, conn):
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS memes (
                id INTEGER PRIMARY KEY,
                external_id TEXT UNIQUE NOT NULL,
                file_path TEXT NOT NULL,
                original_name TEXT NOT NULL,
                current_name TEXT NOT NULL,
                ext TEXT NOT NULL,
                media_kind TEXT NOT NULL,
                sha256 TEXT UNIQUE NOT NULL,
                status TEXT NOT NULL DEFAULT 'dump',
                folder TEXT,
                slug TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS vision_results (
                id INTEGER PRIMARY KEY,
                meme_id INTEGER NOT NULL,
                model TEXT NOT NULL,
                ocr_text TEXT,
                visual_summary TEXT,
                ui_platform TEXT,
                raw_json TEXT NOT NULL,
                filename_suggestion TEXT,
                confidence REAL,
                run_id TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS reference_candidates (
                id INTEGER PRIMARY KEY,
                meme_id INTEGER NOT NULL,
                reference_name TEXT NOT NULL,
                source TEXT NOT NULL,
                score REAL
            );

            CREATE TABLE IF NOT EXISTS manual_tags (
                id INTEGER PRIMARY KEY,
                meme_id INTEGER NOT NULL,
                tag TEXT NOT NULL,
                tag_type TEXT NOT NULL,
                weight REAL NOT NULL DEFAULT 1.0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS manual_overrides (
                id INTEGER PRIMARY KEY,
                meme_id INTEGER UNIQUE NOT NULL,
                folder TEXT,
                slug TEXT,
                notes TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS aliases (
                id INTEGER PRIMARY KEY,
                alias TEXT UNIQUE NOT NULL,
                canonical_reference TEXT NOT NULL,
                reference_type TEXT NOT NULL
            );
        """)
        conn.commit()

    def _row_to_record(self, row: sqlite3.Row) -> MemeRecord:
        return MemeRecord(
            meme_id=row["id"],
            external_id=row["external_id"],
            sha256=row["sha256"],
            file_path=row["file_path"],
            current_name=row["current_name"],
            slug=row["slug"],
            folder=row["folder"],
            status=row["status"],
        )

    def _hash_file(self, path: Path) -> str:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()

    def _media_kind(self, path: Path) -> str:
        suffix = path.suffix.lower()
        if suffix == ".gif":
            return "gif"
        if suffix in {".mp4", ".webm", ".mov", ".mkv", ".avi"}:
            return "video"
        return "image"

    def find_meme_by_file(self, path: Path) -> MemeRecord | None:
        """Read-only lookup by file content hash (does not insert)."""
        sha256 = self._hash_file(path)
        row = self._get_conn().execute(
            """SELECT id, external_id, sha256, file_path, current_name, slug, folder, status
               FROM memes WHERE sha256=?""",
            (sha256,),
        ).fetchone()
        return self._row_to_record(row) if row else None

    def ensure_meme(self, path: Path) -> MemeRecord:
        sha256 = self._hash_file(path)
        conn = self._get_conn()
        row = conn.execute(
            """SELECT id, external_id, sha256, file_path, current_name, slug, folder, status
               FROM memes WHERE sha256=?""",
            (sha256,),
        ).fetchone()
        if row:
            return self._row_to_record(row)

        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._get_conn()
            row = conn.execute("SELECT COALESCE(MAX(id), 0) + 1 AS next_id FROM memes").fetchone()
            meme_id = row["next_id"]
            external_id = f"[#{meme_id:06d}]"
            conn.execute(
                """INSERT INTO memes
                   (id, external_id, file_path, original_name, current_name, ext, media_kind, sha256,
                    status, folder, slug, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    meme_id,
                    external_id,
                    str(path),
                    path.name,
                    path.name,
                    path.suffix.lower(),
                    self._media_kind(path),
                    sha256,
                    "unsorted",
                    None,
                    None,
                    now,
                    now,
                ),
            )
            conn.commit()

        return MemeRecord(
            meme_id=meme_id,
            external_id=external_id,
            sha256=sha256,
            file_path=str(path),
            current_name=path.name,
        )

    def update_file_location(
        self,
        meme_id: int,
        path: Path,
        status: str,
        folder: str | None,
        slug: str | None,
    ):
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """UPDATE memes
                   SET file_path=?, current_name=?, status=?, folder=?, slug=?, updated_at=?
                   WHERE id=?""",
                (str(path), path.name, status, folder, slug, now, meme_id),
            )
            conn.commit()

    def revert_file_location(
        self,
        old_dest_path: str,
        restored_path: Path,
        meme_dir: Path | None = None,
    ) -> bool:
        """Update a meme record after an undo moves a file back to its source path."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT id FROM memes WHERE file_path=?",
            (old_dest_path,),
        ).fetchone()
        if row is None and restored_path.exists():
            rec = self.find_meme_by_file(restored_path)
            meme_id = rec.meme_id if rec else None
        else:
            meme_id = row["id"] if row else None

        if meme_id is None:
            return False

        in_root = meme_dir is not None and restored_path.parent.resolve() == meme_dir.resolve()
        status = "unsorted" if in_root else "sorted"
        folder = None if in_root else restored_path.parent.name
        now = datetime.now(timezone.utc).isoformat()

        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """UPDATE memes
                   SET file_path=?, current_name=?, status=?, folder=?, slug=?, updated_at=?
                   WHERE id=?""",
                (str(restored_path), restored_path.name, status, folder, None, now, meme_id),
            )
            conn.commit()
        return True

    def record_vision_result(
        self, meme_id: int, model: str, result: dict, run_id: str | None = None
    ):
        now = datetime.now(timezone.utc).isoformat()
        ocr_text = result.get("ocr_text") or []
        refs = result.get("reference_candidates") or []
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """INSERT INTO vision_results
                   (meme_id, model, ocr_text, visual_summary, ui_platform, raw_json,
                    filename_suggestion, confidence, run_id, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    meme_id,
                    model,
                    json.dumps(ocr_text),
                    result.get("visual_summary"),
                    result.get("ui_platform"),
                    json.dumps(result),
                    result.get("slug") or result.get("filename"),
                    result.get("confidence"),
                    run_id,
                    now,
                ),
            )
            conn.execute("DELETE FROM reference_candidates WHERE meme_id=?", (meme_id,))
            for ref in refs:
                if not isinstance(ref, dict) or not ref.get("name"):
                    continue
                conn.execute(
                    """INSERT INTO reference_candidates (meme_id, reference_name, source, score)
                       VALUES (?, ?, ?, ?)""",
                    (
                        meme_id,
                        ref["name"],
                        ref.get("source", "vision"),
                        ref.get("score"),
                    ),
                )
            conn.commit()

    def add_manual_tag(self, external_id: str, tag: str, tag_type: str = "reference"):
        meme = self.get_meme_by_external_id(external_id)
        if meme is None:
            raise KeyError(external_id)
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """INSERT INTO manual_tags (meme_id, tag, tag_type, created_at)
                   VALUES (?, ?, ?, ?)""",
                (meme.meme_id, tag, tag_type, now),
            )
            conn.commit()

    def set_manual_override(
        self,
        external_id: str,
        folder: str | None = None,
        slug: str | None = None,
        notes: str | None = None,
    ):
        meme = self.get_meme_by_external_id(external_id)
        if meme is None:
            raise KeyError(external_id)
        now = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._get_conn()
            conn.execute(
                """INSERT INTO manual_overrides (meme_id, folder, slug, notes, created_at)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(meme_id) DO UPDATE SET
                       folder=excluded.folder,
                       slug=excluded.slug,
                       notes=excluded.notes,
                       created_at=excluded.created_at""",
                (meme.meme_id, folder, slug, notes, now),
            )
            conn.commit()

    def get_manual_override(self, meme_id: int) -> dict | None:
        row = self._get_conn().execute(
            "SELECT folder, slug, notes FROM manual_overrides WHERE meme_id=?",
            (meme_id,),
        ).fetchone()
        return dict(row) if row else None

    def get_meme_by_external_id(self, external_id: str) -> MemeRecord | None:
        row = self._get_conn().execute(
            """SELECT id, external_id, sha256, file_path, current_name, slug, folder, status
               FROM memes WHERE external_id=?""",
            (external_id,),
        ).fetchone()
        return self._row_to_record(row) if row else None

    def close(self):
        conn = getattr(self._local, "conn", None)
        if conn:
            conn.close()
            self._local.conn = None
