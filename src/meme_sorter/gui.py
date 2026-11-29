"""PySide6 GUI for Phat Doinks (meme-sorter)."""

import html
import os
from pathlib import Path
import sys
import threading
import time

from PySide6.QtCore import QObject, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QMovie, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from meme_sorter.classifier import strip_external_id_prefix
from meme_sorter.config import (
    build_app_config,
    get_backend_model,
    get_state_dir,
    init_meme_dir,
    read_asset_bytes,
    save_categories,
    save_config,
)
from meme_sorter.core import (
    _safe_move,
    category_folder,
    run_recheck,
    run_sort,
    run_undo,
)
from meme_sorter.events import (
    EventBus,
    FileProcessed,
    ProgressUpdate,
    RunComplete,
    RunStarted,
)
from meme_sorter.metadata import MetadataStore
from meme_sorter.models import AppConfig, Category
from meme_sorter.state import StateStore

REVIEW_CONFIDENCE_THRESHOLD = 0.90

_FILENAME_MODE_OPTIONS = [
    ("ID + AI slug  ([#000001]cat_beer.jpg)", "id_slug"),
    ("AI slug only  (cat_beer.jpg)", "slug"),
    ("Keep original filename", "keep"),
]

_BACKEND_OPTIONS = [
    ("OpenAI", "openai"),
    ("Ollama (Local)", "ollama"),
    ("Claude", "claude"),
]


class WorkerSignals(QObject):
    """Signals to bridge background worker events onto the Qt main thread."""

    file_processed = Signal(object)
    progress_update = Signal(object)
    run_started = Signal(object)
    run_complete = Signal(object)
    error = Signal(str)


class SortWorker:
    """Runs sorting in a background thread, emitting Qt signals."""

    def __init__(self, signals: WorkerSignals):
        self.signals = signals
        self._thread = None
        self.stop_event = threading.Event()

    def start(self, target, args):
        self.stop_event.clear()
        self._thread = threading.Thread(target=self._run, args=(target, args), daemon=True)
        self._thread.start()

    def _run(self, target, args):
        try:
            target(*args)
        except Exception as e:
            self.signals.error.emit(str(e))

    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()


class ImagePreview(QLabel):
    """Widget to display the current image being processed, with aspect-preserving GIF support."""

    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(200, 200)
        self.setStyleSheet("border: 1px solid #555; background-color: #1a1a1a;")
        self.setText("No image")
        self._movie: QMovie | None = None
        self._movie_base_size: QSize | None = None
        self._pixmap: QPixmap | None = None

    def _stop_movie(self):
        if self._movie:
            self._movie.stop()
            self._movie.deleteLater()
            self._movie = None
            self._movie_base_size = None

    def _scale_movie(self):
        if self._movie and self._movie.isValid():
            base = self._movie_base_size
            if base and base.width() > 0 and base.height() > 0:
                self._movie.setScaledSize(base.scaled(self.size(), Qt.KeepAspectRatio))

    def _scale_pixmap(self):
        if self._pixmap and not self._pixmap.isNull():
            scaled = self._pixmap.scaled(
                self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            self.setPixmap(scaled)

    def show_image(self, path: Path):
        self._stop_movie()
        self._pixmap = None
        try:
            if path.suffix.lower() == ".gif":
                movie = QMovie(str(path))
                if movie.isValid():
                    movie.jumpToFrame(0)
                    frame_size = movie.currentPixmap().size()
                    self._movie = movie
                    self._movie_base_size = frame_size if frame_size.isValid() else None
                    self._scale_movie()
                    self.setMovie(movie)
                    movie.start()
                    return
            pixmap = QPixmap(str(path))
            if pixmap.isNull():
                self.setText(path.name)
                return
            self._pixmap = pixmap
            self._scale_pixmap()
        except Exception:
            self.setText(path.name)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._scale_movie()
        self._scale_pixmap()


class CategoryTable(QTableWidget):
    """Live-updating table of category file counts (supports nested parent folders)."""

    def __init__(self):
        super().__init__()
        self.setColumnCount(3)
        self.setHorizontalHeaderLabels(["Category", "Files", "Moved"])
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.setEditTriggers(QTableWidget.NoEditTriggers)
        self.setSelectionMode(QTableWidget.NoSelection)
        self.verticalHeader().setVisible(False)
        self._counts: dict[str, int] = {}
        self._moved: dict[str, int] = {}
        self._labels: dict[str, str] = {}

    def load_initial_counts(
        self, meme_dir: Path, config: AppConfig, media_exts: set[str]
    ):
        """Load existing file counts from disk, respecting parent/child nesting."""
        self._counts = {}
        self._moved = {}
        self._labels = {}

        all_cats = list(config.categories.keys()) + [config.non_meme_folder]
        for cat in all_cats:
            cat_cfg = config.categories.get(cat)
            if cat_cfg and cat_cfg.parent and cat_cfg.parent in config.categories:
                self._labels[cat] = f"{cat_cfg.parent} / {cat}"
            else:
                self._labels[cat] = cat

            cat_dir = category_folder(meme_dir, cat, config)
            if cat_dir.is_dir():
                count = sum(
                    1 for f in cat_dir.iterdir()
                    if f.is_file() and f.suffix.lower() in media_exts
                )
            else:
                count = 0
            self._counts[cat] = count
            self._moved[cat] = 0
        self._refresh()

    def record_move(self, from_category: str, to_category: str):
        """Update counts when a file is actually moved."""
        if from_category in self._counts and self._counts[from_category] > 0:
            self._counts[from_category] -= 1
        self._counts[to_category] = self._counts.get(to_category, 0) + 1
        self._moved[to_category] = self._moved.get(to_category, 0) + 1
        self._refresh()

    def _refresh(self):
        sorted_cats = sorted(self._counts.items(), key=lambda x: (-x[1], x[0]))
        self.setRowCount(len(sorted_cats))
        for i, (cat, count) in enumerate(sorted_cats):
            label = self._labels.get(cat, cat)
            self.setItem(i, 0, QTableWidgetItem(label))
            count_item = QTableWidgetItem(str(count))
            count_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.setItem(i, 1, count_item)
            moved_val = self._moved.get(cat, 0)
            moved_item = QTableWidgetItem(str(moved_val))
            moved_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if moved_val > 0:
                moved_item.setForeground(QColor("#f0c040"))
            self.setItem(i, 2, moved_item)


class LogPanel(QTextEdit):
    """Scrolling log of classification results with HTML escaping and bounded memory."""

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setFont(QFont("Monospace", 9))
        self.setStyleSheet("background-color: #0d0d0d; color: #cccccc;")
        self.document().setMaximumBlockCount(1000)

    def log(self, message: str, color: str = "#cccccc"):
        timestamp = time.strftime("%H:%M:%S")
        safe_msg = html.escape(message)
        self.append(
            f'<span style="color: #666;">{timestamp}</span> '
            f'<span style="color: {color};">{safe_msg}</span>'
        )
        scrollbar = self.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())


class CategoryEditorDialog(QDialog):
    """Dialog for editing categories, descriptions, priorities, parents, and references."""

    def __init__(self, categories: dict[str, Category], default_category: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Categories")
        self.setMinimumSize(850, 620)
        self.resize(950, 680)
        self._categories = {
            name: Category(
                name=cat.name,
                description=cat.description,
                priority=cat.priority,
                references=list(cat.references),
                parent=cat.parent,
            )
            for name, cat in categories.items()
        }
        self._default_category = default_category
        self._selected_row = -1
        self._setup_ui()
        self._refresh_table()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        self._table = QTableWidget()
        self._table.setColumnCount(4)
        self._table.setHorizontalHeaderLabels(["Category", "Parent", "Priority", "Description"])
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Interactive)
        self._table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self._table.setColumnWidth(0, 190)
        self._table.setColumnWidth(1, 140)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.setSelectionMode(QTableWidget.SingleSelection)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.currentCellChanged.connect(self._on_row_selected)
        layout.addWidget(self._table, 1)

        edit_group = QGroupBox("Edit Category")
        edit_layout = QGridLayout(edit_group)

        edit_layout.addWidget(QLabel("Name:"), 0, 0)
        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("Category name")
        edit_layout.addWidget(self._name_edit, 0, 1)

        edit_layout.addWidget(QLabel("Priority:"), 0, 2)
        self._priority_spin = QSpinBox()
        self._priority_spin.setRange(0, 100)
        self._priority_spin.setToolTip(
            "Higher priority appears earlier in the prompt. 0 = catch-all, 100 = highest."
        )
        edit_layout.addWidget(self._priority_spin, 0, 3)

        edit_layout.addWidget(QLabel("Parent folder:"), 1, 0)
        self._parent_combo = QComboBox()
        self._parent_combo.setToolTip(
            "Optional parent category to nest this folder under (e.g. Gaming / FromSoft)."
        )
        edit_layout.addWidget(self._parent_combo, 1, 1)

        edit_layout.addWidget(QLabel("References:"), 1, 2)
        self._refs_edit = QLineEdit()
        self._refs_edit.setPlaceholderText("Comma-separated (e.g. Dark Souls, Elden Ring)")
        edit_layout.addWidget(self._refs_edit, 1, 3)

        edit_layout.addWidget(QLabel("Description:"), 2, 0, Qt.AlignTop)
        self._desc_edit = QPlainTextEdit()
        self._desc_edit.setMaximumHeight(95)
        self._desc_edit.setPlaceholderText(
            "Description shown to the AI model to help classify images into this category..."
        )
        edit_layout.addWidget(self._desc_edit, 2, 1, 1, 3)

        apply_btn = QPushButton("Apply Changes")
        apply_btn.clicked.connect(self._apply_edit)
        edit_layout.addWidget(apply_btn, 3, 1)

        layout.addWidget(edit_group)

        btn_layout = QHBoxLayout()

        add_btn = QPushButton("+ Add Category")
        add_btn.setStyleSheet("background-color: #1a5c2a; border-color: #2a8c3a;")
        add_btn.clicked.connect(self._add_category)
        btn_layout.addWidget(add_btn)

        remove_btn = QPushButton("- Remove Selected")
        remove_btn.setStyleSheet("background-color: #6c1a1a; border-color: #8c2a2a;")
        remove_btn.clicked.connect(self._remove_category)
        btn_layout.addWidget(remove_btn)

        btn_layout.addStretch()

        button_box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        btn_layout.addWidget(button_box)

        layout.addLayout(btn_layout)

    def _populate_parent_combo(self, exclude_name: str, current_parent: str | None):
        self._parent_combo.clear()
        self._parent_combo.addItem("(None)", None)
        for cat_name in sorted(self._categories.keys()):
            if cat_name != exclude_name:
                self._parent_combo.addItem(cat_name, cat_name)
        idx = self._parent_combo.findData(current_parent)
        self._parent_combo.setCurrentIndex(idx if idx >= 0 else 0)

    def _refresh_table(self):
        sorted_cats = sorted(self._categories.items(), key=lambda x: (-x[1].priority, x[0]))
        self._table.setRowCount(len(sorted_cats))
        for i, (name, cat) in enumerate(sorted_cats):
            name_item = QTableWidgetItem(name)
            if name == self._default_category:
                name_item.setForeground(QColor("#f0c040"))
                name_item.setToolTip("Default catch-all category")
            self._table.setItem(i, 0, name_item)

            parent_item = QTableWidgetItem(cat.parent or "")
            parent_item.setForeground(QColor("#88aadd"))
            self._table.setItem(i, 1, parent_item)

            pri_item = QTableWidgetItem(str(cat.priority))
            pri_item.setTextAlignment(Qt.AlignCenter)
            self._table.setItem(i, 2, pri_item)

            desc_text = cat.description[:100] + ("..." if len(cat.description) > 100 else "")
            desc_item = QTableWidgetItem(desc_text)
            desc_item.setForeground(QColor("#aaa"))
            self._table.setItem(i, 3, desc_item)

    def _on_row_selected(self, row, col, prev_row, prev_col):
        if row < 0:
            return
        self._selected_row = row
        name = self._table.item(row, 0).text()
        cat = self._categories.get(name)
        if cat:
            self._name_edit.setText(name)
            self._priority_spin.setValue(cat.priority)
            self._desc_edit.setPlainText(cat.description)
            self._refs_edit.setText(", ".join(cat.references))
            self._populate_parent_combo(name, cat.parent)

    def _apply_edit(self):
        if self._selected_row < 0:
            return
        old_name = self._table.item(self._selected_row, 0).text()
        new_name = self._name_edit.text().strip()
        if not new_name:
            return

        new_desc = self._desc_edit.toPlainText().strip()
        new_priority = self._priority_spin.value()
        new_parent = self._parent_combo.currentData()
        if new_parent == new_name:
            new_parent = None
        new_refs = [r.strip() for r in self._refs_edit.text().split(",") if r.strip()]

        if old_name != new_name:
            if new_name in self._categories:
                QMessageBox.warning(self, "Duplicate", f'Category "{new_name}" already exists.')
                return
            del self._categories[old_name]
            if self._default_category == old_name:
                self._default_category = new_name
            for other in self._categories.values():
                if other.parent == old_name:
                    other.parent = new_name

        self._categories[new_name] = Category(
            name=new_name,
            description=new_desc,
            priority=new_priority,
            references=new_refs,
            parent=new_parent,
        )
        self._refresh_table()

        for i in range(self._table.rowCount()):
            if self._table.item(i, 0).text() == new_name:
                self._table.selectRow(i)
                break

    def _add_category(self):
        name = "New Category"
        suffix = 1
        while name in self._categories:
            name = f"New Category {suffix}"
            suffix += 1

        self._categories[name] = Category(name=name, description="", priority=5)
        self._refresh_table()

        for i in range(self._table.rowCount()):
            if self._table.item(i, 0).text() == name:
                self._table.selectRow(i)
                self._name_edit.setFocus()
                self._name_edit.selectAll()
                break

    def _remove_category(self):
        if self._selected_row < 0:
            return
        name = self._table.item(self._selected_row, 0).text()
        if name == self._default_category:
            QMessageBox.warning(
                self, "Cannot Remove", f'Cannot remove the default category "{name}".'
            )
            return

        reply = QMessageBox.question(
            self,
            "Remove Category",
            f'Remove "{name}"? Files in this category will need re-sorting.',
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            del self._categories[name]
            for other in self._categories.values():
                if other.parent == name:
                    other.parent = None
            self._selected_row = -1
            self._name_edit.clear()
            self._desc_edit.clear()
            self._refs_edit.clear()
            self._refresh_table()

    def get_categories(self) -> dict[str, Category]:
        return self._categories

    def get_default_category(self) -> str:
        return self._default_category


class SettingsDialog(QDialog):
    """Dialog for editing OpenAI, Ollama, Claude, processing, video, and prompt settings."""

    def __init__(self, config: AppConfig, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumSize(620, 480)
        self.resize(660, 520)
        self._config = config
        self._ollama_refreshed = False
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        self._tabs = QTabWidget()

        # === OpenAI tab ===
        openai_tab = QWidget()
        oai = QGridLayout(openai_tab)

        oai.addWidget(QLabel("Model:"), 0, 0)
        self._oai_model_edit = QLineEdit(self._config.openai.model)
        self._oai_model_edit.setPlaceholderText("gpt-5.4-mini")
        oai.addWidget(self._oai_model_edit, 0, 1)

        oai.addWidget(QLabel("Base URL:"), 1, 0)
        self._oai_url_edit = QLineEdit(self._config.openai.base_url)
        self._oai_url_edit.setPlaceholderText("https://api.openai.com/v1")
        self._oai_url_edit.setToolTip(
            "Official OpenAI API or any OpenAI-compatible endpoint (OpenRouter, LM Studio, llama.cpp)."
        )
        oai.addWidget(self._oai_url_edit, 1, 1)

        oai.addWidget(QLabel("Image detail:"), 2, 0)
        self._oai_detail_combo = QComboBox()
        self._oai_detail_combo.addItems(["low", "high", "auto"])
        idx = self._oai_detail_combo.findText(self._config.openai.image_detail)
        if idx >= 0:
            self._oai_detail_combo.setCurrentIndex(idx)
        oai.addWidget(self._oai_detail_combo, 2, 1)

        oai.addWidget(QLabel("Max tokens:"), 3, 0)
        self._oai_tokens_spin = QSpinBox()
        self._oai_tokens_spin.setRange(100, 4096)
        self._oai_tokens_spin.setValue(max(100, self._config.openai.max_tokens))
        oai.addWidget(self._oai_tokens_spin, 3, 1)

        oai.addWidget(QLabel("Temperature:"), 4, 0)
        self._oai_temp_spin = QSpinBox()
        self._oai_temp_spin.setRange(0, 100)
        self._oai_temp_spin.setValue(int(round(self._config.openai.temperature * 100)))
        self._oai_temp_spin.setSuffix("%")
        oai.addWidget(self._oai_temp_spin, 4, 1)

        oai.addWidget(QLabel("Retries:"), 5, 0)
        self._oai_retries_spin = QSpinBox()
        self._oai_retries_spin.setRange(0, 10)
        self._oai_retries_spin.setValue(self._config.openai.retries)
        oai.addWidget(self._oai_retries_spin, 5, 1)

        oai.setRowStretch(6, 1)
        self._tabs.addTab(openai_tab, "OpenAI")

        # === Ollama tab ===
        ollama_tab = QWidget()
        ol = QGridLayout(ollama_tab)

        ol.addWidget(QLabel("Endpoint:"), 0, 0)
        self._endpoint_edit = QLineEdit(self._config.ollama.endpoint)
        self._endpoint_edit.setPlaceholderText("http://localhost:11434")
        ol.addWidget(self._endpoint_edit, 0, 1)

        test_btn = QPushButton("Test Connection")
        test_btn.clicked.connect(self._test_connection)
        ol.addWidget(test_btn, 0, 2)

        ol.addWidget(QLabel("Model:"), 1, 0)
        self._model_combo = QComboBox()
        self._model_combo.setEditable(True)
        self._model_combo.setCurrentText(self._config.ollama.model)
        ol.addWidget(self._model_combo, 1, 1)

        refresh_btn = QPushButton("Refresh Models")
        refresh_btn.clicked.connect(self._refresh_models)
        ol.addWidget(refresh_btn, 1, 2)

        ol.addWidget(QLabel("Temperature:"), 2, 0)
        self._temp_spin = QSpinBox()
        self._temp_spin.setRange(0, 100)
        self._temp_spin.setValue(int(round(self._config.ollama.temperature * 100)))
        self._temp_spin.setSuffix("%")
        ol.addWidget(self._temp_spin, 2, 1)

        ol.addWidget(QLabel("Max tokens:"), 3, 0)
        self._tokens_spin = QSpinBox()
        self._tokens_spin.setRange(100, 4096)
        self._tokens_spin.setValue(max(100, self._config.ollama.max_tokens))
        self._tokens_spin.setToolTip(
            "Max output tokens for the JSON response. Recommended: 700."
        )
        ol.addWidget(self._tokens_spin, 3, 1)

        ol.addWidget(QLabel("Timeout (sec):"), 4, 0)
        self._timeout_spin = QSpinBox()
        self._timeout_spin.setRange(10, 600)
        self._timeout_spin.setValue(self._config.ollama.timeout)
        self._timeout_spin.setSuffix("s")
        ol.addWidget(self._timeout_spin, 4, 1)

        ol.addWidget(QLabel("Retries:"), 5, 0)
        self._retries_spin = QSpinBox()
        self._retries_spin.setRange(0, 10)
        self._retries_spin.setValue(self._config.ollama.retries)
        ol.addWidget(self._retries_spin, 5, 1)

        self._connection_status = QLabel("")
        ol.addWidget(self._connection_status, 6, 0, 1, 3)

        ol.setRowStretch(7, 1)
        self._ollama_tab_index = self._tabs.addTab(ollama_tab, "Ollama")

        # === Claude tab ===
        claude_tab = QWidget()
        cl = QGridLayout(claude_tab)

        cl.addWidget(QLabel("Model:"), 0, 0)
        self._claude_model_edit = QLineEdit(self._config.claude.model)
        self._claude_model_edit.setPlaceholderText("claude-haiku-4-5-20251001")
        cl.addWidget(self._claude_model_edit, 0, 1)

        cl.addWidget(QLabel("Max tokens:"), 1, 0)
        self._claude_tokens_spin = QSpinBox()
        self._claude_tokens_spin.setRange(100, 4096)
        self._claude_tokens_spin.setValue(max(100, self._config.claude.max_tokens))
        cl.addWidget(self._claude_tokens_spin, 1, 1)

        cl.addWidget(QLabel("Temperature:"), 2, 0)
        self._claude_temp_spin = QSpinBox()
        self._claude_temp_spin.setRange(0, 100)
        self._claude_temp_spin.setValue(int(round(self._config.claude.temperature * 100)))
        self._claude_temp_spin.setSuffix("%")
        cl.addWidget(self._claude_temp_spin, 2, 1)

        cl.addWidget(QLabel("Retries:"), 3, 0)
        self._claude_retries_spin = QSpinBox()
        self._claude_retries_spin.setRange(0, 10)
        self._claude_retries_spin.setValue(self._config.claude.retries)
        cl.addWidget(self._claude_retries_spin, 3, 1)

        cl.setRowStretch(4, 1)
        self._tabs.addTab(claude_tab, "Claude")

        # === Processing tab ===
        proc_tab = QWidget()
        pl = QGridLayout(proc_tab)

        pl.addWidget(QLabel("Concurrent workers:"), 0, 0)
        self._workers_spin = QSpinBox()
        self._workers_spin.setRange(1, 16)
        self._workers_spin.setValue(self._config.processing.workers)
        pl.addWidget(self._workers_spin, 0, 1)

        pl.addWidget(QLabel("Filename mode:"), 1, 0)
        self._filename_mode_combo = QComboBox()
        for label, value in _FILENAME_MODE_OPTIONS:
            self._filename_mode_combo.addItem(label, value)
        fm_idx = self._filename_mode_combo.findData(self._config.processing.filename_mode)
        if fm_idx >= 0:
            self._filename_mode_combo.setCurrentIndex(fm_idx)
        pl.addWidget(self._filename_mode_combo, 1, 1)

        pl.addWidget(QLabel("Save interval:"), 2, 0)
        self._save_spin = QSpinBox()
        self._save_spin.setRange(1, 500)
        self._save_spin.setValue(self._config.processing.save_interval)
        pl.addWidget(self._save_spin, 2, 1)

        pl.addWidget(QLabel("Image extensions:"), 3, 0)
        self._img_ext_edit = QLineEdit(", ".join(self._config.processing.image_extensions))
        pl.addWidget(self._img_ext_edit, 3, 1)

        pl.addWidget(QLabel("Video extensions:"), 4, 0)
        self._vid_ext_edit = QLineEdit(", ".join(self._config.processing.video_extensions))
        pl.addWidget(self._vid_ext_edit, 4, 1)

        pl.setRowStretch(5, 1)
        self._tabs.addTab(proc_tab, "Processing")

        # === Video tab ===
        vid_tab = QWidget()
        vl = QGridLayout(vid_tab)

        vl.addWidget(QLabel("Frames to extract:"), 0, 0)
        self._frames_spin = QSpinBox()
        self._frames_spin.setRange(1, 16)
        self._frames_spin.setValue(self._config.video.num_frames)
        vl.addWidget(self._frames_spin, 0, 1)

        vl.addWidget(QLabel("Thumbnail size:"), 1, 0)
        self._thumb_spin = QSpinBox()
        self._thumb_spin.setRange(128, 2048)
        self._thumb_spin.setSingleStep(64)
        self._thumb_spin.setValue(self._config.video.thumbnail_size)
        self._thumb_spin.setSuffix("px")
        vl.addWidget(self._thumb_spin, 1, 1)

        vl.setRowStretch(2, 1)
        self._tabs.addTab(vid_tab, "Video")

        # === Prompt tab ===
        prompt_tab = QWidget()
        pml = QVBoxLayout(prompt_tab)
        pml.addWidget(QLabel("Prompt preamble (instructions given to the AI before categories):"))
        self._preamble_edit = QPlainTextEdit()
        self._preamble_edit.setPlainText(self._config.prompt_preamble or "")
        pml.addWidget(self._preamble_edit)

        pml.addWidget(QLabel("Default category (catch-all):"))
        self._default_cat_edit = QLineEdit(self._config.default_category)
        pml.addWidget(self._default_cat_edit)

        pml.addWidget(QLabel("Non-meme folder name:"))
        self._non_meme_edit = QLineEdit(self._config.non_meme_folder)
        pml.addWidget(self._non_meme_edit)

        self._tabs.addTab(prompt_tab, "Prompt")

        # Focus active backend tab
        backend_tab_map = {"openai": 0, "ollama": 1, "claude": 2}
        self._tabs.setCurrentIndex(backend_tab_map.get(self._config.backend, 0))
        self._tabs.currentChanged.connect(self._on_tab_changed)

        layout.addWidget(self._tabs)

        button_box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    def _on_tab_changed(self, index: int):
        if index == self._ollama_tab_index and not self._ollama_refreshed:
            self._ollama_refreshed = True
            self._refresh_models()

    def _test_connection(self):
        import requests

        endpoint = self._endpoint_edit.text().strip().rstrip("/")
        try:
            resp = requests.get(f"{endpoint}/api/tags", timeout=2)
            resp.raise_for_status()
            models = resp.json().get("models", [])
            self._connection_status.setText(
                f'<span style="color: #88cc88;">Connected! {len(models)} model(s) available.</span>'
            )
            self._connection_status.setTextFormat(Qt.RichText)
        except Exception as e:
            safe_err = html.escape(str(e))
            self._connection_status.setText(
                f'<span style="color: #f04040;">Connection failed: {safe_err}</span>'
            )
            self._connection_status.setTextFormat(Qt.RichText)

    def _refresh_models(self):
        import requests

        endpoint = self._endpoint_edit.text().strip().rstrip("/")
        current = self._model_combo.currentText()
        try:
            resp = requests.get(f"{endpoint}/api/tags", timeout=2)
            resp.raise_for_status()
            models = resp.json().get("models", [])
            self._model_combo.clear()
            for m in models:
                name = m.get("name", "")
                if name:
                    self._model_combo.addItem(name, name)
            idx = self._model_combo.findData(current)
            if idx >= 0:
                self._model_combo.setCurrentIndex(idx)
            else:
                self._model_combo.setCurrentText(current)
            self._connection_status.setText(
                f'<span style="color: #88cc88;">Found {len(models)} model(s).</span>'
            )
            self._connection_status.setTextFormat(Qt.RichText)
        except Exception:
            if self._model_combo.count() == 0:
                self._model_combo.setCurrentText(current)

    def get_settings(self) -> dict:
        """Return all settings as a dict to apply to config."""
        ollama_model = self._model_combo.currentText().strip()
        return {
            "openai": {
                "model": self._oai_model_edit.text().strip() or self._config.openai.model,
                "base_url": self._oai_url_edit.text().strip() or self._config.openai.base_url,
                "image_detail": self._oai_detail_combo.currentText(),
                "max_tokens": self._oai_tokens_spin.value(),
                "temperature": self._oai_temp_spin.value() / 100.0,
                "retries": self._oai_retries_spin.value(),
            },
            "ollama": {
                "endpoint": self._endpoint_edit.text().strip() or self._config.ollama.endpoint,
                "model": ollama_model or self._config.ollama.model,
                "temperature": self._temp_spin.value() / 100.0,
                "max_tokens": self._tokens_spin.value(),
                "timeout": self._timeout_spin.value(),
                "retries": self._retries_spin.value(),
            },
            "claude": {
                "model": self._claude_model_edit.text().strip() or self._config.claude.model,
                "max_tokens": self._claude_tokens_spin.value(),
                "temperature": self._claude_temp_spin.value() / 100.0,
                "retries": self._claude_retries_spin.value(),
            },
            "processing": {
                "workers": self._workers_spin.value(),
                "filename_mode": self._filename_mode_combo.currentData(),
                "save_interval": self._save_spin.value(),
                "image_extensions": [
                    e.strip().lstrip(".").lower()
                    for e in self._img_ext_edit.text().split(",")
                    if e.strip()
                ],
                "video_extensions": [
                    e.strip().lstrip(".").lower()
                    for e in self._vid_ext_edit.text().split(",")
                    if e.strip()
                ],
            },
            "video": {
                "num_frames": self._frames_spin.value(),
                "thumbnail_size": self._thumb_spin.value(),
            },
            "prompt": {
                "preamble": self._preamble_edit.toPlainText().strip(),
                "default_category": self._default_cat_edit.text().strip(),
                "non_meme_folder": self._non_meme_edit.text().strip(),
            },
        }


class ReviewDialog(QDialog):
    """Dialog for reviewing low-confidence and reference-overridden classifications."""

    def __init__(self, items, config: AppConfig, meme_dir: Path, state: StateStore | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Review ({len(items)} items)")
        self.setMinimumSize(900, 600)
        self.resize(1000, 700)
        self._items = items
        self._config = config
        self._meme_dir = meme_dir
        self._state = state
        self._review_run_id: str | None = None
        self._index = 0
        self._setup_ui()
        self._show_current()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        content = QHBoxLayout()

        self._preview_stack = QStackedWidget()
        self._preview_stack.setMinimumSize(400, 400)

        self._preview = ImagePreview()
        self._preview_stack.addWidget(self._preview)

        self._video_widget = QVideoWidget()
        self._video_widget.setStyleSheet("background-color: #1a1a1a;")
        self._preview_stack.addWidget(self._video_widget)

        self._player = QMediaPlayer()
        self._audio = QAudioOutput()
        self._audio.setVolume(0.5)
        self._player.setAudioOutput(self._audio)
        self._player.setVideoOutput(self._video_widget)
        self._player.setLoops(QMediaPlayer.Infinite)

        content.addWidget(self._preview_stack, 3)

        details = QVBoxLayout()

        self._file_label = QLabel()
        self._file_label.setWordWrap(True)
        self._file_label.setStyleSheet("font-size: 13px; font-weight: bold;")
        details.addWidget(self._file_label)

        self._info_label = QLabel()
        self._info_label.setWordWrap(True)
        self._info_label.setStyleSheet("font-size: 12px; color: #ccc;")
        details.addWidget(self._info_label)

        self._summary_label = QLabel()
        self._summary_label.setWordWrap(True)
        self._summary_label.setStyleSheet("font-size: 11px; color: #aaa; padding: 8px 0;")
        details.addWidget(self._summary_label)

        details.addSpacing(16)

        details.addWidget(QLabel("Reassign to:"))
        self._cat_combo = QComboBox()
        for name in sorted(self._config.categories.keys()):
            self._cat_combo.addItem(name)
        self._cat_combo.addItem(self._config.non_meme_folder)
        details.addWidget(self._cat_combo)

        details.addStretch()

        btn_layout = QHBoxLayout()
        self._action_btn = QPushButton("Keep")
        self._action_btn.setStyleSheet(
            "background-color: #1a5c2a; border-color: #2a8c3a; font-weight: bold;"
        )
        self._action_btn.setToolTip("Leave the file in its current category")
        self._action_btn.clicked.connect(self._on_action)
        btn_layout.addWidget(self._action_btn)
        self._action_is_reassign = False

        self._cat_combo.currentIndexChanged.connect(self._on_combo_changed)

        details.addLayout(btn_layout)
        content.addLayout(details, 2)

        layout.addLayout(content, 1)

        nav = QHBoxLayout()
        self._prev_btn = QPushButton("<- Previous")
        self._prev_btn.clicked.connect(self._prev)
        nav.addWidget(self._prev_btn)

        self._counter_label = QLabel()
        self._counter_label.setAlignment(Qt.AlignCenter)
        self._counter_label.setStyleSheet("font-size: 13px; font-weight: bold;")
        nav.addWidget(self._counter_label, 1)

        self._next_btn = QPushButton("Next ->")
        self._next_btn.clicked.connect(self._next)
        nav.addWidget(self._next_btn)

        close_btn = QPushButton("Done")
        close_btn.clicked.connect(self.accept)
        nav.addWidget(close_btn)

        layout.addLayout(nav)

    def _show_current(self):
        if not self._items or self._index >= len(self._items):
            self.accept()
            return

        item = self._items[self._index]
        path = item["path"]

        suffix = path.suffix.lower()
        image_exts = {"." + e.lstrip(".").lower() for e in self._config.processing.image_extensions}
        video_exts = {"." + e.lstrip(".").lower() for e in self._config.processing.video_extensions}

        self._player.stop()
        self._player.setSource(QUrl())

        if suffix in video_exts and path.exists():
            self._preview_stack.setCurrentIndex(1)
            self._player.setSource(QUrl.fromLocalFile(str(path)))
            self._player.play()
        elif suffix in image_exts and path.exists():
            self._preview_stack.setCurrentIndex(0)
            self._preview.show_image(path)
        else:
            self._preview_stack.setCurrentIndex(0)
            self._preview._stop_movie()
            self._preview.setText(f"[{suffix}]\n{path.name}")

        self._file_label.setText(path.name)

        conf = item.get("confidence")
        conf_str = f"{conf:.0%}" if conf is not None else "?"
        raw_cat = item.get("raw_category", "?")
        final_cat = item["category"]

        override_note = ""
        if raw_cat and raw_cat != final_cat:
            override_note = f"\nOverridden: {raw_cat} -> {final_cat}"

        self._info_label.setText(
            f"Category: {final_cat}\n"
            f"Confidence: {conf_str}\n"
            f"Model said: {raw_cat}"
            f"{override_note}"
        )

        summary = item.get("summary") or ""
        self._summary_label.setText(f'"{summary}"' if summary else "")

        idx = self._cat_combo.findText(final_cat)
        if idx >= 0:
            self._cat_combo.setCurrentIndex(idx)

        self._action_btn.setText("Keep")
        self._action_btn.setStyleSheet(
            "background-color: #1a5c2a; border-color: #2a8c3a; font-weight: bold;"
        )
        self._action_btn.setToolTip("Leave the file in its current category")
        self._action_is_reassign = False

        self._counter_label.setText(f"{self._index + 1} / {len(self._items)}")
        self._prev_btn.setEnabled(self._index > 0)
        self._next_btn.setEnabled(self._index < len(self._items) - 1)

    def _on_combo_changed(self):
        if self._index >= len(self._items):
            return
        current_cat = self._items[self._index]["category"]
        selected = self._cat_combo.currentText()
        if selected != current_cat:
            self._action_btn.setText("Reassign")
            self._action_btn.setStyleSheet(
                "background-color: #4a3a1a; border-color: #6a5a2a; font-weight: bold;"
            )
            self._action_btn.setToolTip("Move file to the category selected above")
            self._action_is_reassign = True
        else:
            self._action_btn.setText("Keep")
            self._action_btn.setStyleSheet(
                "background-color: #1a5c2a; border-color: #2a8c3a; font-weight: bold;"
            )
            self._action_btn.setToolTip("Leave the file in its current category")
            self._action_is_reassign = False

    def _on_action(self):
        if self._action_is_reassign:
            self._move()
        else:
            self._confirm()

    def _confirm(self):
        if self._index < len(self._items) - 1:
            self._index += 1
            self._show_current()
        else:
            self.accept()

    def _move(self):
        if self._index >= len(self._items):
            return

        item = self._items[self._index]
        new_cat = self._cat_combo.currentText()
        old_path = item["path"]

        if not old_path.exists():
            QMessageBox.warning(self, "File Not Found", f"{old_path.name} no longer exists.")
            self._confirm()
            return

        if new_cat == item["category"]:
            self._confirm()
            return

        # Release media player file handle before moving (required on Windows)
        self._player.stop()
        self._player.setSource(QUrl())
        self._preview._stop_movie()

        dest_dir = category_folder(self._meme_dir, new_cat, self._config)
        dest = _safe_move(old_path, dest_dir)

        effective_is_meme = new_cat != self._config.non_meme_folder
        if self._state is not None:
            if self._review_run_id is None:
                self._review_run_id = self._state.new_run("review")
            self._state.record_move(
                self._review_run_id,
                str(old_path),
                str(dest),
                new_cat,
                effective_is_meme,
            )

        try:
            meta = MetadataStore(get_state_dir(self._meme_dir) / "library.db")
            try:
                meme = meta.ensure_meme(dest)
                clean_slug = strip_external_id_prefix(dest.stem) or dest.stem
                meta.update_file_location(
                    meme.meme_id,
                    dest,
                    status="sorted" if effective_is_meme else "not_meme",
                    folder=new_cat,
                    slug=clean_slug,
                )
                meta.set_manual_override(meme.external_id, folder=new_cat)
            finally:
                meta.close()
        except Exception:
            pass

        item["path"] = dest
        item["category"] = new_cat
        self._confirm()

    def _prev(self):
        if self._index > 0:
            self._player.stop()
            self._index -= 1
            self._show_current()

    def _next(self):
        if self._index < len(self._items) - 1:
            self._player.stop()
            self._index += 1
            self._show_current()

    def closeEvent(self, event):
        self._player.stop()
        self._player.setSource(QUrl())
        super().closeEvent(event)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Phat Doinks")
        self.setMinimumSize(1000, 700)
        self.resize(1220, 820)

        self._meme_dir: Path | None = None
        self._config: AppConfig | None = None
        self._state: StateStore | None = None
        self._bus: EventBus | None = None
        self._signals = WorkerSignals()
        self._worker = SortWorker(self._signals)
        self._review_items: list[dict] = []
        self._current_run_dry = False

        self._signals.file_processed.connect(self._on_file_processed)
        self._signals.progress_update.connect(self._on_progress_update)
        self._signals.run_started.connect(self._on_run_started)
        self._signals.run_complete.connect(self._on_run_complete)
        self._signals.error.connect(self._on_error)

        self._setup_ui()
        self._apply_dark_theme()

    def _apply_dark_theme(self):
        self.setStyleSheet("""
            QMainWindow { background-color: #1e1e1e; }
            QWidget { background-color: #1e1e1e; color: #e0e0e0; }
            QGroupBox {
                border: 1px solid #444;
                border-radius: 4px;
                margin-top: 8px;
                padding-top: 8px;
                font-weight: bold;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 4px;
            }
            QPushButton {
                background-color: #2d2d2d;
                border: 1px solid #555;
                border-radius: 4px;
                padding: 6px 14px;
                color: #e0e0e0;
            }
            QPushButton:hover { background-color: #3d3d3d; }
            QPushButton:pressed { background-color: #4d4d4d; }
            QPushButton:disabled { color: #666; background-color: #222; }
            QPushButton#startBtn {
                background-color: #1a5c2a;
                border-color: #2a8c3a;
                font-weight: bold;
            }
            QPushButton#startBtn:hover { background-color: #2a7c3a; }
            QPushButton#stopBtn {
                background-color: #6c1a1a;
                border-color: #8c2a2a;
            }
            QPushButton#stopBtn:hover { background-color: #8c2a2a; }
            QPushButton#undoBtn {
                background-color: #4a3a1a;
                border-color: #6a5a2a;
            }
            QPushButton#undoBtn:hover { background-color: #6a5a2a; }
            QProgressBar {
                border: 1px solid #555;
                border-radius: 4px;
                text-align: center;
                background-color: #2d2d2d;
                color: #e0e0e0;
                height: 22px;
            }
            QProgressBar::chunk {
                background-color: #3a7a4a;
                border-radius: 3px;
            }
            QTableWidget {
                background-color: #1a1a1a;
                gridline-color: #333;
                border: 1px solid #444;
            }
            QTableWidget::item { padding: 2px 6px; }
            QHeaderView::section {
                background-color: #2d2d2d;
                border: 1px solid #444;
                padding: 4px;
                font-weight: bold;
            }
            QComboBox, QSpinBox, QLineEdit {
                background-color: #2d2d2d;
                border: 1px solid #555;
                border-radius: 4px;
                padding: 4px;
                color: #e0e0e0;
            }
            QComboBox::drop-down { border: none; }
            QSplitter::handle { background-color: #444; }
            QLabel#statsLabel { font-size: 13px; }
        """)

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setSpacing(8)

        # === Top bar: folder selection ===
        top_bar = QHBoxLayout()

        self._folder_label = QLabel("No folder selected")
        self._folder_label.setStyleSheet("font-size: 12px; color: #aaa;")
        top_bar.addWidget(self._folder_label, 1)

        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_folder)
        top_bar.addWidget(browse_btn)

        main_layout.addLayout(top_bar)

        # === Controls bar ===
        controls = QHBoxLayout()

        controls.addWidget(QLabel("Mode:"))
        self._mode_combo = QComboBox()
        self._mode_combo.addItems(["Sort (unsorted)", "Recheck all", "Recheck folder..."])
        self._mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        controls.addWidget(self._mode_combo)

        self._folder_combo = QComboBox()
        self._folder_combo.setVisible(False)
        self._folder_combo.setMinimumWidth(180)
        controls.addWidget(self._folder_combo)

        controls.addSpacing(10)

        controls.addWidget(QLabel("Dry run:"))
        self._dry_run_check = QCheckBox()
        controls.addWidget(self._dry_run_check)

        controls.addWidget(QLabel("Limit:"))
        self._limit_spin = QSpinBox()
        self._limit_spin.setRange(0, 999999)
        self._limit_spin.setSpecialValueText("All")
        controls.addWidget(self._limit_spin)

        controls.addSpacing(10)

        controls.addWidget(QLabel("Backend:"))
        self._backend_combo = QComboBox()
        for label, value in _BACKEND_OPTIONS:
            self._backend_combo.addItem(label, value)
        self._backend_combo.currentIndexChanged.connect(self._on_backend_changed)
        controls.addWidget(self._backend_combo)

        self._api_key_edit = QLineEdit()
        self._api_key_edit.setPlaceholderText("API key (session only)")
        self._api_key_edit.setEchoMode(QLineEdit.Password)
        self._api_key_edit.setMinimumWidth(190)
        self._api_key_edit.setMaximumWidth(250)
        controls.addWidget(self._api_key_edit)

        self._ollama_model_combo = QComboBox()
        self._ollama_model_combo.setEditable(True)
        self._ollama_model_combo.setMinimumWidth(180)
        self._ollama_model_combo.setVisible(False)
        controls.addWidget(self._ollama_model_combo)

        controls.addStretch()

        self._start_btn = QPushButton("Start")
        self._start_btn.setObjectName("startBtn")
        self._start_btn.setEnabled(False)
        self._start_btn.clicked.connect(self._start_sort)
        controls.addWidget(self._start_btn)

        self._stop_btn = QPushButton("Stop")
        self._stop_btn.setObjectName("stopBtn")
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self._stop_sort)
        controls.addWidget(self._stop_btn)

        self._undo_btn = QPushButton("Undo Last Run")
        self._undo_btn.setObjectName("undoBtn")
        self._undo_btn.setEnabled(False)
        self._undo_btn.clicked.connect(self._undo_last)
        controls.addWidget(self._undo_btn)

        self._review_btn = QPushButton("Review")
        self._review_btn.setObjectName("undoBtn")
        self._review_btn.setEnabled(False)
        self._review_btn.clicked.connect(self._open_review)
        controls.addWidget(self._review_btn)

        self._edit_cats_btn = QPushButton("Categories")
        self._edit_cats_btn.setEnabled(False)
        self._edit_cats_btn.clicked.connect(self._edit_categories)
        controls.addWidget(self._edit_cats_btn)

        self._settings_btn = QPushButton("Settings")
        self._settings_btn.setEnabled(False)
        self._settings_btn.clicked.connect(self._open_settings)
        controls.addWidget(self._settings_btn)

        main_layout.addLayout(controls)

        # === Progress bar ===
        self._progress_bar = QProgressBar()
        self._progress_bar.setFormat("%v / %m  (%p%)")
        self._progress_bar.setValue(0)
        main_layout.addWidget(self._progress_bar)

        # === Stats line ===
        self._stats_label = QLabel("Ready")
        self._stats_label.setObjectName("statsLabel")
        main_layout.addWidget(self._stats_label)

        # === Main content ===
        splitter = QSplitter(Qt.Vertical)

        top_widget = QWidget()
        top_layout = QHBoxLayout(top_widget)
        top_layout.setContentsMargins(0, 0, 0, 0)

        preview_group = QGroupBox("Current Image")
        preview_layout = QVBoxLayout(preview_group)
        self._image_preview = ImagePreview()
        self._image_name_label = QLabel("")
        self._image_name_label.setAlignment(Qt.AlignCenter)
        self._image_name_label.setStyleSheet("color: #aaa; font-size: 11px;")
        self._image_result_label = QLabel("")
        self._image_result_label.setAlignment(Qt.AlignCenter)
        self._image_result_label.setStyleSheet("font-size: 12px; font-weight: bold;")
        preview_layout.addWidget(self._image_preview, 1)
        preview_layout.addWidget(self._image_name_label)
        preview_layout.addWidget(self._image_result_label)
        top_layout.addWidget(preview_group, 2)

        table_group = QGroupBox("Categories")
        table_layout = QVBoxLayout(table_group)
        self._category_table = CategoryTable()
        table_layout.addWidget(self._category_table)
        top_layout.addWidget(table_group, 3)

        splitter.addWidget(top_widget)

        log_group = QGroupBox("Log")
        log_layout = QVBoxLayout(log_group)
        self._log_panel = LogPanel()
        log_layout.addWidget(self._log_panel)

        splitter.addWidget(log_group)
        splitter.setSizes([400, 250])

        main_layout.addWidget(splitter, 1)

    def _media_exts(self) -> set[str]:
        if not self._config:
            return set()
        return {
            "." + e.lstrip(".").lower() for e in self._config.processing.image_extensions
        } | {
            "." + e.lstrip(".").lower() for e in self._config.processing.video_extensions
        }

    def _refresh_folder_views(self):
        if not self._meme_dir or not self._config:
            return
        self._category_table.load_initial_counts(
            self._meme_dir, self._config, self._media_exts()
        )
        self._folder_combo.clear()
        for cat in sorted(self._config.categories.keys()) + [self._config.non_meme_folder]:
            cat_dir = category_folder(self._meme_dir, cat, self._config)
            if cat_dir.is_dir():
                self._folder_combo.addItem(cat)

    def _refresh_ollama_toolbar_models(self):
        if not self._config:
            return
        import requests

        current = self._config.ollama.model
        self._ollama_model_combo.clear()
        try:
            endpoint = self._config.ollama.endpoint.rstrip("/")
            resp = requests.get(f"{endpoint}/api/tags", timeout=1.5)
            resp.raise_for_status()
            models = [m.get("name", "") for m in resp.json().get("models", []) if m.get("name")]
            for name in sorted(models):
                self._ollama_model_combo.addItem(name, name)
        except Exception:
            pass

        idx = self._ollama_model_combo.findText(current)
        if idx >= 0:
            self._ollama_model_combo.setCurrentIndex(idx)
        else:
            if self._ollama_model_combo.count() == 0:
                self._ollama_model_combo.addItem(current, current)
            self._ollama_model_combo.setCurrentText(current)

    def _sync_backend_controls(self):
        if not self._config:
            return
        backend = self._backend_combo.currentData()
        if backend == "ollama":
            self._api_key_edit.setVisible(False)
            self._ollama_model_combo.setVisible(True)
            self._refresh_ollama_toolbar_models()
        elif backend == "claude":
            self._ollama_model_combo.setVisible(False)
            self._api_key_edit.setVisible(True)
            self._api_key_edit.setPlaceholderText("ANTHROPIC_API_KEY (session only)")
            key = self._config.claude.api_key or os.environ.get("ANTHROPIC_API_KEY", "")
            self._api_key_edit.setText(key)
        else:
            self._ollama_model_combo.setVisible(False)
            self._api_key_edit.setVisible(True)
            self._api_key_edit.setPlaceholderText("OPENAI_API_KEY (session only)")
            key = self._config.openai.api_key or os.environ.get("OPENAI_API_KEY", "")
            self._api_key_edit.setText(key)

    def _browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Meme Folder")
        if not folder:
            return
        self._load_folder(Path(folder))

    def _load_folder(self, meme_dir: Path):
        if self._state:
            self._state.close()

        self._meme_dir = meme_dir
        self._folder_label.setText(str(meme_dir))

        _, _, created_cfg, created_cats = init_meme_dir(meme_dir)
        state_dir = get_state_dir(meme_dir)
        self._config = build_app_config(meme_dir)
        self._state = StateStore(state_dir / "state.db")

        self._refresh_folder_views()

        idx = self._backend_combo.findData(self._config.backend)
        self._backend_combo.blockSignals(True)
        self._backend_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self._backend_combo.blockSignals(False)
        self._sync_backend_controls()

        self._start_btn.setEnabled(True)
        self._undo_btn.setEnabled(True)
        self._edit_cats_btn.setEnabled(True)
        self._settings_btn.setEnabled(True)

        self._log_panel.log(f"Loaded: {meme_dir}", "#88cc88")
        if created_cfg or created_cats:
            self._log_panel.log("Initialized default .meme-sorter/ config files.", "#88cc88")
        self._log_panel.log(
            f"Backend: {self._config.backend} ({get_backend_model(self._config)}) | "
            f"Categories: {len(self._config.categories)}",
            "#8888cc",
        )

    def _on_mode_changed(self, index: int):
        self._folder_combo.setVisible(index == 2)

    def _on_backend_changed(self, index: int):
        if not self._config:
            return
        self._config.backend = self._backend_combo.currentData()
        self._sync_backend_controls()

    def _start_sort(self):
        if not self._meme_dir or not self._config or not self._state:
            return
        if self._worker.is_running():
            return

        self._bus = EventBus()
        self._bus.subscribe(FileProcessed, lambda e: self._signals.file_processed.emit(e))
        self._bus.subscribe(ProgressUpdate, lambda e: self._signals.progress_update.emit(e))
        self._bus.subscribe(RunStarted, lambda e: self._signals.run_started.emit(e))
        self._bus.subscribe(RunComplete, lambda e: self._signals.run_complete.emit(e))

        backend = self._backend_combo.currentData()
        self._config.backend = backend

        if backend == "openai":
            api_key = (
                self._api_key_edit.text().strip()
                or self._config.openai.api_key
                or os.environ.get("OPENAI_API_KEY", "")
            )
            if not api_key:
                self._log_panel.log(
                    "No OpenAI API key provided. Paste one or set OPENAI_API_KEY.", "#f04040"
                )
                return
            self._config.openai.api_key = api_key
            self._log_panel.log(f"Using: OpenAI ({self._config.openai.model})", "#8888cc")
        elif backend == "claude":
            api_key = (
                self._api_key_edit.text().strip()
                or self._config.claude.api_key
                or os.environ.get("ANTHROPIC_API_KEY", "")
            )
            if not api_key:
                self._log_panel.log(
                    "No Anthropic API key provided. Paste one or set ANTHROPIC_API_KEY.", "#f04040"
                )
                return
            self._config.claude.api_key = api_key
            self._log_panel.log(f"Using: Claude ({self._config.claude.model})", "#8888cc")
        else:
            selected_model = self._ollama_model_combo.currentText().strip()
            if selected_model:
                self._config.ollama.model = selected_model
            self._log_panel.log(
                f"Using: Ollama ({self._config.ollama.model} @ {self._config.ollama.endpoint})",
                "#8888cc",
            )

        dry_run = self._dry_run_check.isChecked()
        self._current_run_dry = dry_run
        limit = self._limit_spin.value()
        mode = self._mode_combo.currentIndex()

        self._start_btn.setEnabled(False)
        self._stop_btn.setEnabled(True)
        self._undo_btn.setEnabled(False)
        self._review_btn.setEnabled(False)
        self._review_items = []
        self._log_panel.log("Starting..." + (" (DRY RUN)" if dry_run else ""), "#f0c040")

        stop = self._worker.stop_event
        if mode == 0:
            args = (self._meme_dir, self._config, self._bus, self._state, dry_run, limit, None, stop)
            self._worker.start(run_sort, args)
        elif mode == 1:
            args = (
                self._meme_dir, self._config, self._bus, self._state, dry_run, limit, None, None, stop
            )
            self._worker.start(run_recheck, args)
        elif mode == 2:
            folder = self._folder_combo.currentText()
            args = (
                self._meme_dir, self._config, self._bus, self._state, dry_run, limit, folder, None, stop
            )
            self._worker.start(run_recheck, args)

    def _stop_sort(self):
        self._worker.stop_event.set()
        self._stop_btn.setEnabled(False)
        self._log_panel.log("Stop requested -- finishing in-flight item(s)...", "#f04040")

    def _undo_last(self):
        if not self._state or not self._meme_dir:
            return
        batch = self._state.get_undo_batch()
        if not batch:
            self._log_panel.log("Nothing to undo.", "#888")
            return

        reply = QMessageBox.question(
            self,
            "Undo Last Run",
            f"Revert {len(batch)} file move(s) and restore original filenames?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            reverted = run_undo(self._state, meme_dir=self._meme_dir)
            self._log_panel.log(f"Reverted {reverted} move(s).", "#88cc88")
            self._refresh_folder_views()

    def _edit_categories(self):
        if not self._config or not self._meme_dir:
            return
        if self._worker.is_running():
            QMessageBox.warning(self, "Busy", "Cannot edit categories while sorting is in progress.")
            return

        dialog = CategoryEditorDialog(
            self._config.categories,
            self._config.default_category,
            parent=self,
        )
        if dialog.exec() == QDialog.Accepted:
            self._config.categories = dialog.get_categories()
            self._config.default_category = dialog.get_default_category()
            save_categories(self._meme_dir, self._config)
            self._refresh_folder_views()
            self._log_panel.log(
                f"Categories saved ({len(self._config.categories)} categories).", "#88cc88"
            )

    def _open_settings(self):
        if not self._config or not self._meme_dir:
            return
        if self._worker.is_running():
            QMessageBox.warning(self, "Busy", "Cannot edit settings while sorting is in progress.")
            return

        dialog = SettingsDialog(self._config, parent=self)
        if dialog.exec() == QDialog.Accepted:
            settings = dialog.get_settings()
            self._apply_settings(settings)
            save_config(self._meme_dir, self._config, preserve_stored_keys=True)
            save_categories(self._meme_dir, self._config)
            self._sync_backend_controls()
            self._log_panel.log(
                f"Settings saved. Backend: {self._config.backend} ({get_backend_model(self._config)}) | "
                f"Workers: {self._config.processing.workers} | "
                f"Filenames: {self._config.processing.filename_mode}",
                "#88cc88",
            )

    def _apply_settings(self, settings: dict):
        oai = settings["openai"]
        self._config.openai.model = oai["model"]
        self._config.openai.base_url = oai["base_url"]
        self._config.openai.image_detail = oai["image_detail"]
        self._config.openai.max_tokens = oai["max_tokens"]
        self._config.openai.temperature = oai["temperature"]
        self._config.openai.retries = oai["retries"]

        ol = settings["ollama"]
        self._config.ollama.endpoint = ol["endpoint"]
        self._config.ollama.model = ol["model"]
        self._config.ollama.temperature = ol["temperature"]
        self._config.ollama.max_tokens = ol["max_tokens"]
        self._config.ollama.timeout = ol["timeout"]
        self._config.ollama.retries = ol["retries"]

        cl = settings["claude"]
        self._config.claude.model = cl["model"]
        self._config.claude.max_tokens = cl["max_tokens"]
        self._config.claude.temperature = cl["temperature"]
        self._config.claude.retries = cl["retries"]

        pr = settings["processing"]
        self._config.processing.workers = pr["workers"]
        self._config.processing.filename_mode = pr["filename_mode"]
        self._config.processing.save_interval = pr["save_interval"]
        if pr["image_extensions"]:
            self._config.processing.image_extensions = pr["image_extensions"]
        if pr["video_extensions"]:
            self._config.processing.video_extensions = pr["video_extensions"]

        vd = settings["video"]
        self._config.video.num_frames = vd["num_frames"]
        self._config.video.thumbnail_size = vd["thumbnail_size"]

        pm = settings["prompt"]
        if pm["preamble"]:
            self._config.prompt_preamble = pm["preamble"]
        if pm["default_category"]:
            self._config.default_category = pm["default_category"]
        if pm["non_meme_folder"]:
            self._config.non_meme_folder = pm["non_meme_folder"]

    def _on_file_processed(self, event: FileProcessed):
        needs_review = False
        if event.confidence is not None and event.confidence < REVIEW_CONFIDENCE_THRESHOLD:
            needs_review = True
        if event.raw_category and event.raw_category != event.new_category:
            needs_review = True
        if needs_review and not event.error and not self._current_run_dry:
            self._review_items.append({
                "path": event.dest_path or event.path,
                "category": event.new_category,
                "raw_category": event.raw_category,
                "confidence": event.confidence,
                "summary": event.visual_summary,
            })

        preview_path = event.dest_path or event.path
        suffix = preview_path.suffix.lower()
        image_exts = (
            {"." + e.lstrip(".").lower() for e in self._config.processing.image_extensions}
            if self._config
            else {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".webp"}
        )
        if suffix in image_exts and preview_path.exists():
            self._image_preview.show_image(preview_path)
        else:
            self._image_preview._stop_movie()
            self._image_preview.setText(f"[{suffix}]\n{preview_path.name}")

        self._image_name_label.setText(event.path.name[:60])

        if event.error:
            self._image_result_label.setText(f"ERROR: {event.error[:45]}")
            self._image_result_label.setStyleSheet(
                "font-size: 12px; font-weight: bold; color: #f04040;"
            )
            self._log_panel.log(f"ERROR [{event.path.name[:40]}]: {event.error}", "#f04040")
        elif event.moved:
            self._image_result_label.setText(
                f"{event.current_category} -> {event.new_category}"
            )
            self._image_result_label.setStyleSheet(
                "font-size: 12px; font-weight: bold; color: #f0c040;"
            )
            self._log_panel.log(
                f"MOVE {event.path.name[:40]}  [{event.current_category}] -> [{event.new_category}]",
                "#f0c040",
            )
            self._category_table.record_move(event.current_category, event.new_category)
        elif self._current_run_dry and event.current_category != event.new_category:
            self._image_result_label.setText(
                f"[DRY] {event.current_category} -> {event.new_category}"
            )
            self._image_result_label.setStyleSheet(
                "font-size: 12px; font-weight: bold; color: #55ccdd;"
            )
            self._log_panel.log(
                f"DRY  {event.path.name[:40]}  [{event.current_category}] -> [{event.new_category}]",
                "#55ccdd",
            )
        else:
            self._image_result_label.setText(f"KEEP {event.new_category}")
            self._image_result_label.setStyleSheet(
                "font-size: 12px; font-weight: bold; color: #88cc88;"
            )

    def _on_progress_update(self, event: ProgressUpdate):
        self._progress_bar.setMaximum(max(1, event.total))
        self._progress_bar.setValue(event.current)

        elapsed = event.elapsed
        rate = event.current / elapsed if elapsed > 0 else 0
        eta = (event.total - event.current) / rate if rate > 0 else 0

        self._stats_label.setText(
            f"Processing: {event.current}/{event.total}  |  "
            f"Speed: {rate:.1f}/s  |  "
            f"Elapsed: {elapsed / 60:.1f}m  |  "
            f"ETA: {eta / 60:.1f}m"
        )

    def _on_run_started(self, event: RunStarted):
        self._progress_bar.setMaximum(max(1, event.total))
        self._progress_bar.setValue(0)
        self._log_panel.log(
            f"{event.mode.upper()}: {event.total} file(s) to process", "#88cc88"
        )

    def _on_run_complete(self, event: RunComplete):
        self._start_btn.setEnabled(True)
        self._stop_btn.setEnabled(False)
        self._undo_btn.setEnabled(True)

        review_count = len(self._review_items)
        if review_count > 0:
            self._review_btn.setText(f"Review ({review_count})")
            self._review_btn.setEnabled(True)
        else:
            self._review_btn.setText("Review")
            self._review_btn.setEnabled(False)

        self._stats_label.setText(
            f"Complete!  Processed: {event.processed}  |  "
            f"Moved: {event.moved}  |  Kept: {event.kept}  |  "
            f"Errors: {event.errors}  |  Duration: {event.duration / 60:.1f}m"
        )
        self._log_panel.log(
            f"DONE -- {event.processed} processed, {event.moved} moved, "
            f"{event.errors} errors in {event.duration / 60:.1f}m",
            "#88cc88",
        )
        if review_count > 0:
            self._log_panel.log(
                f"Review: {review_count} item(s) flagged (low confidence or overridden).",
                "#f0c040",
            )
        self._refresh_folder_views()

    def _open_review(self):
        if not self._review_items or not self._config or not self._meme_dir:
            return
        dialog = ReviewDialog(
            self._review_items, self._config, self._meme_dir, state=self._state, parent=self
        )
        dialog.exec()
        self._refresh_folder_views()
        self._log_panel.log("Review complete.", "#88cc88")

    def _on_error(self, message: str):
        self._start_btn.setEnabled(True)
        self._stop_btn.setEnabled(False)
        self._undo_btn.setEnabled(True)
        self._log_panel.log(f"FATAL: {message}", "#f04040")
        self._stats_label.setText(f"Error: {message}")

    def closeEvent(self, event):
        self._worker.stop_event.set()
        if self._state:
            self._state.close()
        super().closeEvent(event)


def launch_gui(meme_dir: Path | None = None):
    """Launch the GUI application."""
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Phat Doinks")

    for icon_name in ("icon.png", "icon.svg"):
        icon_bytes = read_asset_bytes(icon_name)
        if icon_bytes:
            pixmap = QPixmap()
            if pixmap.loadFromData(icon_bytes):
                app.setWindowIcon(QIcon(pixmap))
                break

    window = MainWindow()
    if meme_dir:
        window._load_folder(meme_dir)
    window.show()

    sys.exit(app.exec())
