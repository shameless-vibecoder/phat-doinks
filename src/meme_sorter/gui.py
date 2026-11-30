"""PySide6 GUI for Phat Doinks (meme-sorter)."""

import html
import os
from pathlib import Path
import sys
import threading
import time

from PySide6.QtCore import QObject, QSize, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QKeySequence, QMovie, QPixmap, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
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
    collect_unsorted,
    run_recheck,
    run_sort,
    run_undo,
)
from meme_sorter.discovery import (
    CLAUDE_MODEL_SUGGESTIONS,
    LOCAL_SERVER_PRESETS,
    OPENAI_MODEL_SUGGESTIONS,
    DiscoveredModel,
    DiscoveredServer,
    detect_local_servers,
    pick_best_model,
    probe_ollama,
    probe_openai_compatible,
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
    ("OpenAI (API)", "openai"),
    ("Ollama (Local)", "ollama"),
    ("Local Server (LM Studio / llama.cpp)", "local"),
    ("Claude (API)", "claude"),
]

_DARK_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #14171d;
    color: #e6eaf2;
}
QWidget {
    color: #e6eaf2;
    font-size: 13px;
}
QFrame#card {
    background-color: #1c2029;
    border: 1px solid #2b3140;
    border-radius: 8px;
}
QFrame#divider {
    background-color: #2b3140;
    max-width: 1px;
}
QGroupBox {
    background-color: #1c2029;
    border: 1px solid #2b3140;
    border-radius: 8px;
    margin-top: 10px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
    color: #cfd6e6;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #9aa6be;
    font-size: 12px;
}
QLabel#muted {
    color: #8f9bb3;
    font-size: 12px;
}
QLabel#folderPath {
    font-size: 14px;
    font-weight: 600;
    color: #f1f5f9;
}
QLabel#statsLabel {
    font-size: 12px;
    color: #aeb8cc;
}
QLabel#statusPill {
    padding: 3px 9px;
    border-radius: 10px;
    font-size: 11px;
    font-weight: 600;
    background-color: #252b37;
    color: #9aa6be;
}
QPushButton {
    background-color: #262c38;
    border: 1px solid #384152;
    border-radius: 6px;
    padding: 6px 13px;
    color: #e6eaf2;
    font-weight: 500;
}
QPushButton:hover {
    background-color: #313949;
    border-color: #4b566b;
}
QPushButton:pressed {
    background-color: #3a4356;
}
QPushButton:disabled {
    color: #5d6678;
    background-color: #1c2028;
    border-color: #262b36;
}
QPushButton#startBtn {
    background-color: #16794b;
    border-color: #1f9d62;
    color: #ffffff;
    font-weight: 600;
    padding: 6px 18px;
}
QPushButton#startBtn:hover {
    background-color: #1c915b;
}
QPushButton#startBtn:disabled {
    background-color: #193226;
    border-color: #224433;
    color: #5d7a6b;
}
QPushButton#stopBtn {
    background-color: #9f232b;
    border-color: #c2303a;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#stopBtn:hover {
    background-color: #bd2a34;
}
QPushButton#stopBtn:disabled {
    background-color: #311c1e;
    border-color: #422427;
    color: #7c565a;
}
QPushButton#reviewBtn {
    background-color: #7c5414;
    border-color: #a6711c;
    color: #fff6e0;
    font-weight: 600;
}
QPushButton#reviewBtn:hover {
    background-color: #966619;
}
QPushButton#reviewBtn:disabled {
    background-color: #1c2028;
    border-color: #262b36;
    color: #5d6678;
}
QPushButton#accentBtn {
    background-color: #234375;
    border-color: #325da1;
    color: #e6f0ff;
    font-weight: 600;
}
QPushButton#accentBtn:hover {
    background-color: #2d5594;
}
QComboBox, QSpinBox, QLineEdit, QPlainTextEdit {
    background-color: #14171d;
    border: 1px solid #343c4c;
    border-radius: 6px;
    padding: 5px 8px;
    color: #eef2f9;
    selection-background-color: #325da1;
}
QComboBox:focus, QSpinBox:focus, QLineEdit:focus, QPlainTextEdit:focus {
    border-color: #4f83d1;
}
QComboBox::drop-down {
    border: none;
    width: 22px;
}
QComboBox QAbstractItemView {
    background-color: #1c2029;
    border: 1px solid #384152;
    selection-background-color: #2c4a7a;
    color: #eef2f9;
    outline: none;
}
QCheckBox {
    spacing: 6px;
    color: #d6dceb;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #485368;
    background-color: #14171d;
}
QCheckBox::indicator:checked {
    background-color: #2563eb;
    border-color: #3b82f6;
}
QProgressBar {
    border: 1px solid #2b3140;
    border-radius: 6px;
    text-align: center;
    background-color: #1c2029;
    color: #e6eaf2;
    height: 20px;
    font-size: 11px;
    font-weight: 600;
}
QProgressBar::chunk {
    background-color: #1f8a57;
    border-radius: 5px;
}
QTableWidget, QListWidget {
    background-color: #14171d;
    alternate-background-color: #181c24;
    gridline-color: #252b37;
    border: 1px solid #2b3140;
    border-radius: 6px;
    outline: none;
}
QTableWidget::item, QListWidget::item {
    padding: 4px 8px;
}
QTableWidget::item:selected, QListWidget::item:selected {
    background-color: #263f68;
    color: #ffffff;
}
QHeaderView::section {
    background-color: #1f2430;
    border: none;
    border-bottom: 1px solid #2b3140;
    padding: 6px 8px;
    font-weight: 600;
    color: #9aa6be;
}
QTabWidget::pane {
    border: 1px solid #2b3140;
    border-radius: 6px;
    background-color: #1c2029;
    padding: 8px;
}
QTabBar::tab {
    background-color: #161a21;
    border: 1px solid #2b3140;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 7px 14px;
    margin-right: 3px;
    color: #9aa6be;
}
QTabBar::tab:selected {
    background-color: #1c2029;
    color: #ffffff;
    font-weight: 600;
}
QSplitter::handle {
    background-color: #242936;
    height: 4px;
}
"""


def _format_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    mins, secs = divmod(total, 60)
    if mins >= 60:
        hrs, mins = divmod(mins, 60)
        return f"{hrs}h {mins:02d}m"
    return f"{mins}m {secs:02d}s"


def _combo_selected_value(combo: QComboBox) -> str:
    """Return the underlying itemData when an item is selected, else the edited text."""
    text = combo.currentText().strip()
    idx = combo.currentIndex()
    if idx >= 0 and combo.itemText(idx) == text:
        data = combo.itemData(idx)
        if isinstance(data, str) and data.strip():
            return data.strip()
    return text


def _populate_model_combo(
    combo: QComboBox,
    models: list[DiscoveredModel],
    selected_id: str,
):
    """Populate an editable QComboBox with discovered models (exact ID in itemData)."""
    combo.blockSignals(True)
    combo.clear()
    for m in models:
        combo.addItem(m.display_label(), m.id)

    if selected_id:
        idx = combo.findData(selected_id)
        if idx >= 0:
            combo.setCurrentIndex(idx)
        else:
            combo.addItem(selected_id, selected_id)
            combo.setCurrentIndex(combo.count() - 1)
    elif combo.count() > 0:
        combo.setCurrentIndex(0)
    combo.blockSignals(False)


class WorkerSignals(QObject):
    """Signals to bridge background worker events onto the Qt main thread."""

    file_processed = Signal(object)
    progress_update = Signal(object)
    run_started = Signal(object)
    run_complete = Signal(object)
    error = Signal(str)


class ProbeSignals(QObject):
    """Signals for async local server / model discovery (never blocks the GUI)."""

    server_probed = Signal(int, object)  # (seq, DiscoveredServer)
    servers_detected = Signal(int, list)  # (seq, list[DiscoveredServer])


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
        self.setWordWrap(True)
        self.setMinimumSize(220, 220)
        self.setStyleSheet(
            "border: 1px solid #2b3140; border-radius: 6px; "
            "background-color: #111419; color: #7e8aa3; padding: 14px;"
        )
        self.setText(
            "Select or drop a meme folder above,\n"
            "pick an AI backend & model,\n"
            "then try a Dry Run first."
        )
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
                target = self.size() - QSize(12, 12)
                if target.width() > 0 and target.height() > 0:
                    self._movie.setScaledSize(base.scaled(target, Qt.KeepAspectRatio))

    def _scale_pixmap(self):
        if self._pixmap and not self._pixmap.isNull():
            target = self.size() - QSize(12, 12)
            if target.width() > 0 and target.height() > 0:
                scaled = self._pixmap.scaled(
                    target, Qt.KeepAspectRatio, Qt.SmoothTransformation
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
        self.setAlternatingRowColors(True)
        self.verticalHeader().setVisible(False)
        self._counts: dict[str, int] = {}
        self._moved: dict[str, int] = {}
        self._labels: dict[str, str] = {}

    def load_initial_counts(
        self, meme_dir: Path, config: AppConfig, media_exts: set[str]
    ) -> int:
        """Load existing file counts from disk, returning total sorted count."""
        self._counts = {}
        self._moved = {}
        self._labels = {}
        total_sorted = 0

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
            total_sorted += count

        self._refresh()
        return total_sorted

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
            moved_item = QTableWidgetItem(f"+{moved_val}" if moved_val > 0 else "0")
            moved_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if moved_val > 0:
                moved_item.setForeground(QColor("#f5c242"))
            else:
                moved_item.setForeground(QColor("#5d6678"))
            self.setItem(i, 2, moved_item)


class LogPanel(QTextEdit):
    """Scrolling log of classification results with HTML escaping and bounded memory."""

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setFont(QFont("Monospace", 9))
        self.setStyleSheet(
            "background-color: #0e1116; color: #cfd6e6; "
            "border: 1px solid #2b3140; border-radius: 6px; padding: 4px;"
        )
        self.document().setMaximumBlockCount(1000)

    def log(self, message: str, color: str = "#cfd6e6"):
        timestamp = time.strftime("%H:%M:%S")
        safe_msg = html.escape(message)
        self.append(
            f'<span style="color: #5c677d;">{timestamp}</span>  '
            f'<span style="color: {color};">{safe_msg}</span>'
        )
        scrollbar = self.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())


class DetectedServersDialog(QDialog):
    """Picker shown when local detection finds multiple local servers or models."""

    def __init__(self, servers: list[DiscoveredServer], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Detected Local Models")
        self.setMinimumSize(620, 400)
        self._servers = servers
        self._choice: tuple[DiscoveredServer, str] | None = None
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        intro = QLabel(
            "Select the local server and model you want to use "
            "(vision-capable models are listed first):"
        )
        intro.setWordWrap(True)
        intro.setObjectName("muted")
        layout.addWidget(intro)

        self._list = QListWidget()
        self._list.setAlternatingRowColors(True)
        for srv in self._servers:
            if not srv.models:
                item = QListWidgetItem(
                    f"[{srv.name}]  {srv.endpoint}  —  (server reachable, no models loaded)"
                )
                item.setData(Qt.UserRole, (srv, ""))
                self._list.addItem(item)
                continue
            for m in srv.models:
                item = QListWidgetItem(
                    f"[{srv.name}]  {m.display_label()}   ({srv.endpoint})"
                )
                item.setData(Qt.UserRole, (srv, m.id))
                if m.likely_vision:
                    item.setForeground(QColor("#86efac"))
                self._list.addItem(item)

        if self._list.count() > 0:
            self._list.setCurrentRow(0)
        self._list.itemDoubleClicked.connect(self._accept_selected)
        layout.addWidget(self._list, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Use Selected")
        buttons.accepted.connect(self._accept_selected)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _accept_selected(self):
        item = self._list.currentItem()
        if item is not None:
            self._choice = item.data(Qt.UserRole)
            self.accept()

    def get_choice(self) -> tuple[DiscoveredServer, str] | None:
        return self._choice


class CategoryEditorDialog(QDialog):
    """Dialog for editing categories, descriptions, priorities, parents, and references."""

    def __init__(self, categories: dict[str, Category], default_category: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Categories")
        self.setMinimumSize(860, 620)
        self.resize(960, 680)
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
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.currentCellChanged.connect(self._on_row_selected)
        layout.addWidget(self._table, 1)

        edit_group = QGroupBox("Edit Selected Category")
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
        apply_btn.setObjectName("accentBtn")
        apply_btn.clicked.connect(self._apply_edit)
        edit_layout.addWidget(apply_btn, 3, 1)

        layout.addWidget(edit_group)

        btn_layout = QHBoxLayout()

        add_btn = QPushButton("+ Add Category")
        add_btn.setObjectName("startBtn")
        add_btn.clicked.connect(self._add_category)
        btn_layout.addWidget(add_btn)

        remove_btn = QPushButton("- Remove Selected")
        remove_btn.setObjectName("stopBtn")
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
                name_item.setForeground(QColor("#f5c242"))
                name_item.setToolTip("Default catch-all category")
            self._table.setItem(i, 0, name_item)

            parent_item = QTableWidgetItem(cat.parent or "")
            parent_item.setForeground(QColor("#7dd3fc"))
            self._table.setItem(i, 1, parent_item)

            pri_item = QTableWidgetItem(str(cat.priority))
            pri_item.setTextAlignment(Qt.AlignCenter)
            self._table.setItem(i, 2, pri_item)

            desc_text = cat.description[:100] + ("..." if len(cat.description) > 100 else "")
            desc_item = QTableWidgetItem(desc_text)
            desc_item.setForeground(QColor("#9aa6be"))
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
    """Tabbed settings dialog covering OpenAI, Ollama, Local Server, Claude, Processing, Video, Prompt."""

    def __init__(self, config: AppConfig, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumSize(680, 500)
        self.resize(720, 540)
        self._config = config
        self._probe_signals = ProbeSignals()
        self._probe_signals.server_probed.connect(self._on_server_probed)
        self._probe_seq = 0
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)
        self._tabs = QTabWidget()

        # === OpenAI tab ===
        openai_tab = QWidget()
        oai = QGridLayout(openai_tab)
        oai.addWidget(QLabel("Model:"), 0, 0)
        self._oai_model_edit = QComboBox()
        self._oai_model_edit.setEditable(True)
        for m in OPENAI_MODEL_SUGGESTIONS:
            self._oai_model_edit.addItem(m)
        self._oai_model_edit.setCurrentText(self._config.openai.model)
        oai.addWidget(self._oai_model_edit, 0, 1)

        oai.addWidget(QLabel("Base URL:"), 1, 0)
        self._oai_url_edit = QLineEdit(self._config.openai.base_url)
        self._oai_url_edit.setPlaceholderText("https://api.openai.com/v1")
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

        ol_test_btn = QPushButton("Test & Refresh")
        ol_test_btn.clicked.connect(self._probe_ollama_async)
        ol.addWidget(ol_test_btn, 0, 2)

        ol.addWidget(QLabel("Model:"), 1, 0)
        self._model_combo = QComboBox()
        self._model_combo.setEditable(True)
        self._model_combo.setCurrentText(self._config.ollama.model)
        ol.addWidget(self._model_combo, 1, 1, 1, 2)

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

        self._ollama_status = QLabel("")
        self._ollama_status.setObjectName("muted")
        ol.addWidget(self._ollama_status, 6, 0, 1, 3)

        ol.setRowStretch(7, 1)
        self._tabs.addTab(ollama_tab, "Ollama")

        # === Local Server (OpenAI-compatible) tab ===
        local_tab = QWidget()
        lc = QGridLayout(local_tab)
        lc.addWidget(QLabel("Server URL:"), 0, 0)
        self._local_url_combo = QComboBox()
        self._local_url_combo.setEditable(True)
        for label, url in LOCAL_SERVER_PRESETS:
            self._local_url_combo.addItem(f"{url}  ({label})", url)
        self._local_url_combo.setCurrentText(self._config.local.base_url)
        lc.addWidget(self._local_url_combo, 0, 1)

        lc_test_btn = QPushButton("Test & Refresh")
        lc_test_btn.clicked.connect(self._probe_local_async)
        lc.addWidget(lc_test_btn, 0, 2)

        lc.addWidget(QLabel("Model:"), 1, 0)
        self._local_model_combo = QComboBox()
        self._local_model_combo.setEditable(True)
        self._local_model_combo.setCurrentText(self._config.local.model)
        lc.addWidget(self._local_model_combo, 1, 1, 1, 2)

        lc.addWidget(QLabel("Image detail:"), 2, 0)
        self._local_detail_combo = QComboBox()
        self._local_detail_combo.addItems(["low", "high", "auto"])
        ld_idx = self._local_detail_combo.findText(self._config.local.image_detail)
        if ld_idx >= 0:
            self._local_detail_combo.setCurrentIndex(ld_idx)
        lc.addWidget(self._local_detail_combo, 2, 1)

        lc.addWidget(QLabel("Max tokens:"), 3, 0)
        self._local_tokens_spin = QSpinBox()
        self._local_tokens_spin.setRange(100, 4096)
        self._local_tokens_spin.setValue(max(100, self._config.local.max_tokens))
        lc.addWidget(self._local_tokens_spin, 3, 1)

        lc.addWidget(QLabel("Temperature:"), 4, 0)
        self._local_temp_spin = QSpinBox()
        self._local_temp_spin.setRange(0, 100)
        self._local_temp_spin.setValue(int(round(self._config.local.temperature * 100)))
        self._local_temp_spin.setSuffix("%")
        lc.addWidget(self._local_temp_spin, 4, 1)

        lc.addWidget(QLabel("Timeout (sec):"), 5, 0)
        self._local_timeout_spin = QSpinBox()
        self._local_timeout_spin.setRange(10, 600)
        self._local_timeout_spin.setValue(self._config.local.timeout)
        self._local_timeout_spin.setSuffix("s")
        lc.addWidget(self._local_timeout_spin, 5, 1)

        lc.addWidget(QLabel("Retries:"), 6, 0)
        self._local_retries_spin = QSpinBox()
        self._local_retries_spin.setRange(0, 10)
        self._local_retries_spin.setValue(self._config.local.retries)
        lc.addWidget(self._local_retries_spin, 6, 1)

        self._local_status = QLabel("Works with LM Studio, llama-server, vLLM, KoboldCPP, or any /v1 server.")
        self._local_status.setObjectName("muted")
        lc.addWidget(self._local_status, 7, 0, 1, 3)

        lc.setRowStretch(8, 1)
        self._tabs.addTab(local_tab, "Local Server")

        # === Claude tab ===
        claude_tab = QWidget()
        cl = QGridLayout(claude_tab)
        cl.addWidget(QLabel("Model:"), 0, 0)
        self._claude_model_edit = QComboBox()
        self._claude_model_edit.setEditable(True)
        for m in CLAUDE_MODEL_SUGGESTIONS:
            self._claude_model_edit.addItem(m)
        self._claude_model_edit.setCurrentText(self._config.claude.model)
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

        backend_tab_map = {"openai": 0, "ollama": 1, "local": 2, "claude": 3}
        self._tabs.setCurrentIndex(backend_tab_map.get(self._config.backend, 0))

        layout.addWidget(self._tabs)

        button_box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    def _probe_ollama_async(self):
        endpoint = self._endpoint_edit.text().strip()
        self._ollama_status.setText("Checking Ollama...")
        self._probe_seq += 1
        seq = self._probe_seq

        def _worker():
            srv = probe_ollama(endpoint, timeout=2.5)
            self._probe_signals.server_probed.emit(seq, srv)

        threading.Thread(target=_worker, daemon=True).start()

    def _probe_local_async(self):
        base_url = _combo_selected_value(self._local_url_combo)
        self._local_status.setText("Checking local server...")
        self._probe_seq += 1
        seq = self._probe_seq

        def _worker():
            srv = probe_openai_compatible(base_url, name="Local Server", timeout=2.5)
            self._probe_signals.server_probed.emit(seq, srv)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_server_probed(self, seq: int, srv: DiscoveredServer):
        if seq != self._probe_seq:
            return
        if srv.backend == "ollama":
            if srv.ok:
                current = _combo_selected_value(self._model_combo)
                best = pick_best_model(srv.models, current)
                _populate_model_combo(self._model_combo, srv.models, best)
                self._ollama_status.setText(
                    f"Connected: {len(srv.models)} model(s) available."
                )
            else:
                self._ollama_status.setText(f"Connection failed: {srv.error}")
        else:
            if srv.ok:
                current = _combo_selected_value(self._local_model_combo)
                best = pick_best_model(srv.models, current)
                _populate_model_combo(self._local_model_combo, srv.models, best)
                self._local_status.setText(
                    f"Connected: {len(srv.models)} model(s) listed at {srv.endpoint}."
                )
            else:
                self._local_status.setText(f"Connection failed: {srv.error}")

    def get_settings(self) -> dict:
        """Return all settings as a dict to apply to config."""
        return {
            "openai": {
                "model": self._oai_model_edit.currentText().strip() or self._config.openai.model,
                "base_url": self._oai_url_edit.text().strip() or self._config.openai.base_url,
                "image_detail": self._oai_detail_combo.currentText(),
                "max_tokens": self._oai_tokens_spin.value(),
                "temperature": self._oai_temp_spin.value() / 100.0,
                "retries": self._oai_retries_spin.value(),
            },
            "ollama": {
                "endpoint": self._endpoint_edit.text().strip() or self._config.ollama.endpoint,
                "model": _combo_selected_value(self._model_combo) or self._config.ollama.model,
                "temperature": self._temp_spin.value() / 100.0,
                "max_tokens": self._tokens_spin.value(),
                "timeout": self._timeout_spin.value(),
                "retries": self._retries_spin.value(),
            },
            "local": {
                "base_url": _combo_selected_value(self._local_url_combo) or self._config.local.base_url,
                "model": _combo_selected_value(self._local_model_combo),
                "image_detail": self._local_detail_combo.currentText(),
                "max_tokens": self._local_tokens_spin.value(),
                "temperature": self._local_temp_spin.value() / 100.0,
                "timeout": self._local_timeout_spin.value(),
                "retries": self._local_retries_spin.value(),
            },
            "claude": {
                "model": self._claude_model_edit.currentText().strip() or self._config.claude.model,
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

    def __init__(
        self,
        items,
        config: AppConfig,
        meme_dir: Path,
        state: StateStore | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"Review ({len(items)} items)")
        self.setMinimumSize(920, 620)
        self.resize(1020, 720)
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
        layout.setSpacing(10)

        content = QHBoxLayout()
        content.setSpacing(12)

        self._preview_stack = QStackedWidget()
        self._preview_stack.setMinimumSize(440, 420)

        self._preview = ImagePreview()
        self._preview_stack.addWidget(self._preview)

        self._video_widget = QVideoWidget()
        self._video_widget.setStyleSheet("background-color: #111419;")
        self._preview_stack.addWidget(self._video_widget)

        self._player = QMediaPlayer()
        self._audio = QAudioOutput()
        self._audio.setVolume(0.5)
        self._player.setAudioOutput(self._audio)
        self._player.setVideoOutput(self._video_widget)
        self._player.setLoops(QMediaPlayer.Infinite)

        content.addWidget(self._preview_stack, 3)

        details_card = QFrame()
        details_card.setObjectName("card")
        details = QVBoxLayout(details_card)
        details.setContentsMargins(14, 14, 14, 14)
        details.setSpacing(10)

        self._file_label = QLabel()
        self._file_label.setWordWrap(True)
        self._file_label.setStyleSheet("font-size: 14px; font-weight: 600;")
        details.addWidget(self._file_label)

        self._info_label = QLabel()
        self._info_label.setWordWrap(True)
        self._info_label.setStyleSheet("font-size: 12px; color: #cfd6e6;")
        details.addWidget(self._info_label)

        self._summary_label = QLabel()
        self._summary_label.setWordWrap(True)
        self._summary_label.setObjectName("muted")
        details.addWidget(self._summary_label)

        details.addSpacing(8)
        details.addWidget(QLabel("Reassign category:"))

        self._cat_combo = QComboBox()
        for name in sorted(self._config.categories.keys()):
            self._cat_combo.addItem(name)
        self._cat_combo.addItem(self._config.non_meme_folder)
        details.addWidget(self._cat_combo)

        details.addStretch()

        self._action_btn = QPushButton("Keep")
        self._action_btn.setObjectName("startBtn")
        self._action_btn.setToolTip("Leave the file in its current category (Enter)")
        self._action_btn.clicked.connect(self._on_action)
        details.addWidget(self._action_btn)
        self._action_is_reassign = False

        hint = QLabel("Shortcuts: ← / → navigate  ·  Enter apply  ·  Esc close")
        hint.setObjectName("muted")
        hint.setAlignment(Qt.AlignCenter)
        details.addWidget(hint)

        self._cat_combo.currentIndexChanged.connect(self._on_combo_changed)
        content.addWidget(details_card, 2)
        layout.addLayout(content, 1)

        nav = QHBoxLayout()
        self._prev_btn = QPushButton("← Previous")
        self._prev_btn.clicked.connect(self._prev)
        nav.addWidget(self._prev_btn)

        self._counter_label = QLabel()
        self._counter_label.setAlignment(Qt.AlignCenter)
        self._counter_label.setStyleSheet("font-size: 13px; font-weight: 600;")
        nav.addWidget(self._counter_label, 1)

        self._next_btn = QPushButton("Next →")
        self._next_btn.clicked.connect(self._next)
        nav.addWidget(self._next_btn)

        close_btn = QPushButton("Done")
        close_btn.clicked.connect(self.accept)
        nav.addWidget(close_btn)

        layout.addLayout(nav)

        QShortcut(QKeySequence(Qt.Key_Left), self, self._prev)
        QShortcut(QKeySequence(Qt.Key_Right), self, self._next)
        QShortcut(QKeySequence(Qt.Key_Return), self, self._on_action)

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
            override_note = f"\nOverridden: {raw_cat} → {final_cat}"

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

        self._set_action_mode(reassign=False)
        self._counter_label.setText(f"{self._index + 1} / {len(self._items)}")
        self._prev_btn.setEnabled(self._index > 0)
        self._next_btn.setEnabled(self._index < len(self._items) - 1)

    def _set_action_mode(self, reassign: bool):
        self._action_is_reassign = reassign
        if reassign:
            self._action_btn.setText("Reassign & Move")
            self._action_btn.setObjectName("reviewBtn")
            self._action_btn.setToolTip("Move file to the selected category and remember override")
        else:
            self._action_btn.setText("Keep")
            self._action_btn.setObjectName("startBtn")
            self._action_btn.setToolTip("Leave the file in its current category")
        self._action_btn.style().unpolish(self._action_btn)
        self._action_btn.style().polish(self._action_btn)

    def _on_combo_changed(self):
        if self._index >= len(self._items):
            return
        current_cat = self._items[self._index]["category"]
        selected = self._cat_combo.currentText()
        self._set_action_mode(reassign=(selected != current_cat))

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
        self.setMinimumSize(1020, 740)
        self.resize(1240, 860)
        self.setAcceptDrops(True)

        self._meme_dir: Path | None = None
        self._config: AppConfig | None = None
        self._state: StateStore | None = None
        self._bus: EventBus | None = None
        self._signals = WorkerSignals()
        self._probe_signals = ProbeSignals()
        self._worker = SortWorker(self._signals)
        self._review_items: list[dict] = []
        self._current_run_dry = False
        self._probe_seq = 0
        self._detect_seq = 0

        self._signals.file_processed.connect(self._on_file_processed)
        self._signals.progress_update.connect(self._on_progress_update)
        self._signals.run_started.connect(self._on_run_started)
        self._signals.run_complete.connect(self._on_run_complete)
        self._signals.error.connect(self._on_error)

        self._probe_signals.server_probed.connect(self._on_server_probed)
        self._probe_signals.servers_detected.connect(self._on_servers_detected)

        self._setup_ui()
        self.setStyleSheet(_DARK_STYLESHEET)

    def _setup_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(14, 12, 14, 12)
        main_layout.setSpacing(10)

        # =====================================================================
        # Card 1: Meme Folder Bar
        # =====================================================================
        folder_card = QFrame()
        folder_card.setObjectName("card")
        folder_row = QHBoxLayout(folder_card)
        folder_row.setContentsMargins(14, 10, 14, 10)
        folder_row.setSpacing(10)

        folder_info = QVBoxLayout()
        folder_info.setSpacing(2)
        self._folder_label = QLabel("No folder selected — click Browse or drop a folder here")
        self._folder_label.setObjectName("folderPath")
        self._folder_summary = QLabel("Ready to organize images & videos into category folders")
        self._folder_summary.setObjectName("muted")
        folder_info.addWidget(self._folder_label)
        folder_info.addWidget(self._folder_summary)
        folder_row.addLayout(folder_info, 1)

        browse_btn = QPushButton("Browse Folder...")
        browse_btn.setObjectName("accentBtn")
        browse_btn.clicked.connect(self._browse_folder)
        folder_row.addWidget(browse_btn)

        self._open_folder_btn = QPushButton("Open Folder")
        self._open_folder_btn.setEnabled(False)
        self._open_folder_btn.clicked.connect(self._open_folder_in_fm)
        folder_row.addWidget(self._open_folder_btn)

        main_layout.addWidget(folder_card)

        # =====================================================================
        # Card 2: Model & Backend Configuration
        # =====================================================================
        model_card = QFrame()
        model_card.setObjectName("card")
        model_grid = QVBoxLayout(model_card)
        model_grid.setContentsMargins(14, 10, 14, 10)
        model_grid.setSpacing(8)

        # Row 1: Backend + Specific Model Selector + Refresh + Detect Local
        row1 = QHBoxLayout()
        row1.setSpacing(8)

        row1.addWidget(QLabel("Backend:"))
        self._backend_combo = QComboBox()
        for label, value in _BACKEND_OPTIONS:
            self._backend_combo.addItem(label, value)
        self._backend_combo.setMinimumWidth(220)
        self._backend_combo.currentIndexChanged.connect(self._on_backend_changed)
        row1.addWidget(self._backend_combo)

        row1.addSpacing(6)
        row1.addWidget(QLabel("Model:"))
        self._model_combo = QComboBox()
        self._model_combo.setEditable(True)
        self._model_combo.setMinimumWidth(270)
        self._model_combo.setToolTip(
            "Choose a detected model from the dropdown or type any exact model name."
        )
        row1.addWidget(self._model_combo, 1)

        self._refresh_models_btn = QPushButton("Refresh")
        self._refresh_models_btn.setToolTip("Fetch available models from the configured local server")
        self._refresh_models_btn.clicked.connect(self._trigger_current_server_probe)
        row1.addWidget(self._refresh_models_btn)

        self._detect_local_btn = QPushButton("Detect Local")
        self._detect_local_btn.setObjectName("accentBtn")
        self._detect_local_btn.setToolTip(
            "Auto-detect running local AI servers (Ollama, LM Studio, llama.cpp, vLLM, KoboldCPP)"
        )
        self._detect_local_btn.clicked.connect(self._detect_local_servers)
        row1.addWidget(self._detect_local_btn)

        model_grid.addLayout(row1)

        # Row 2: Contextual Connection Strip (Local URL vs Cloud API Key) + Status Pill
        row2 = QHBoxLayout()
        row2.setSpacing(8)

        self._conn_stack = QStackedWidget()
        self._conn_stack.setMaximumHeight(34)

        # Page 0: Cloud API Key (OpenAI / Claude)
        key_page = QWidget()
        key_layout = QHBoxLayout(key_page)
        key_layout.setContentsMargins(0, 0, 0, 0)
        key_layout.setSpacing(8)
        key_layout.addWidget(QLabel("API Key:"))
        self._api_key_edit = QLineEdit()
        self._api_key_edit.setPlaceholderText("Paste OPENAI_API_KEY (session only — never saved)")
        self._api_key_edit.setEchoMode(QLineEdit.Password)
        self._api_key_edit.textChanged.connect(self._update_cloud_status_pill)
        key_layout.addWidget(self._api_key_edit, 1)

        self._toggle_key_btn = QPushButton("Show")
        self._toggle_key_btn.setCheckable(True)
        self._toggle_key_btn.setFixedWidth(64)
        self._toggle_key_btn.toggled.connect(self._on_toggle_api_key_visibility)
        key_layout.addWidget(self._toggle_key_btn)
        self._conn_stack.addWidget(key_page)

        # Page 1: Local Server URL (Ollama / LM Studio / llama.cpp / vLLM / LAN)
        url_page = QWidget()
        url_layout = QHBoxLayout(url_page)
        url_layout.setContentsMargins(0, 0, 0, 0)
        url_layout.setSpacing(8)
        url_layout.addWidget(QLabel("Server URL:"))
        self._server_url_combo = QComboBox()
        self._server_url_combo.setEditable(True)
        self._server_url_combo.setToolTip(
            "Local or LAN inference endpoint. Press Enter or click Refresh to query models."
        )
        self._server_url_combo.activated.connect(self._on_server_url_activated)
        if self._server_url_combo.lineEdit():
            self._server_url_combo.lineEdit().returnPressed.connect(
                self._trigger_current_server_probe
            )
        url_layout.addWidget(self._server_url_combo, 1)
        self._conn_stack.addWidget(url_page)

        row2.addWidget(self._conn_stack, 1)

        self._conn_status_pill = QLabel("Idle")
        self._conn_status_pill.setObjectName("statusPill")
        row2.addWidget(self._conn_status_pill)

        model_grid.addLayout(row2)
        main_layout.addWidget(model_card)

        # =====================================================================
        # Run Controls Bar
        # =====================================================================
        controls = QHBoxLayout()
        controls.setSpacing(8)

        controls.addWidget(QLabel("Mode:"))
        self._mode_combo = QComboBox()
        self._mode_combo.addItems(["Sort (unsorted)", "Recheck all", "Recheck folder..."])
        self._mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        controls.addWidget(self._mode_combo)

        self._folder_combo = QComboBox()
        self._folder_combo.setVisible(False)
        self._folder_combo.setMinimumWidth(170)
        controls.addWidget(self._folder_combo)

        controls.addSpacing(8)
        self._dry_run_check = QCheckBox("Dry run")
        self._dry_run_check.setToolTip(
            "Classify and preview without moving any files or modifying databases"
        )
        controls.addWidget(self._dry_run_check)

        controls.addSpacing(6)
        controls.addWidget(QLabel("Limit:"))
        self._limit_spin = QSpinBox()
        self._limit_spin.setRange(0, 999999)
        self._limit_spin.setSpecialValueText("All")
        self._limit_spin.setFixedWidth(84)
        controls.addWidget(self._limit_spin)

        controls.addStretch()

        self._start_btn = QPushButton("▶  Start")
        self._start_btn.setObjectName("startBtn")
        self._start_btn.setEnabled(False)
        self._start_btn.clicked.connect(self._start_sort)
        controls.addWidget(self._start_btn)

        self._stop_btn = QPushButton("■  Stop")
        self._stop_btn.setObjectName("stopBtn")
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self._stop_sort)
        controls.addWidget(self._stop_btn)

        div = QFrame()
        div.setObjectName("divider")
        div.setFrameShape(QFrame.VLine)
        controls.addWidget(div)

        self._review_btn = QPushButton("Review")
        self._review_btn.setObjectName("reviewBtn")
        self._review_btn.setEnabled(False)
        self._review_btn.clicked.connect(self._open_review)
        controls.addWidget(self._review_btn)

        self._undo_btn = QPushButton("Undo")
        self._undo_btn.setEnabled(False)
        self._undo_btn.clicked.connect(self._undo_last)
        controls.addWidget(self._undo_btn)

        self._edit_cats_btn = QPushButton("Categories")
        self._edit_cats_btn.setEnabled(False)
        self._edit_cats_btn.clicked.connect(self._edit_categories)
        controls.addWidget(self._edit_cats_btn)

        self._settings_btn = QPushButton("Settings")
        self._settings_btn.setEnabled(False)
        self._settings_btn.clicked.connect(self._open_settings)
        controls.addWidget(self._settings_btn)

        main_layout.addLayout(controls)

        # =====================================================================
        # Progress Bar + Stats
        # =====================================================================
        progress_col = QVBoxLayout()
        progress_col.setSpacing(4)

        self._progress_bar = QProgressBar()
        self._progress_bar.setFormat("%v / %m  (%p%)")
        self._progress_bar.setValue(0)
        progress_col.addWidget(self._progress_bar)

        self._stats_label = QLabel("Ready")
        self._stats_label.setObjectName("statsLabel")
        progress_col.addWidget(self._stats_label)

        main_layout.addLayout(progress_col)

        # =====================================================================
        # Workspace Splitter: Preview + Category Table | Activity Log
        # =====================================================================
        splitter = QSplitter(Qt.Vertical)

        top_widget = QWidget()
        top_layout = QHBoxLayout(top_widget)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(10)

        preview_group = QGroupBox("Preview")
        preview_layout = QVBoxLayout(preview_group)
        preview_layout.setSpacing(6)
        self._image_preview = ImagePreview()
        self._image_name_label = QLabel("")
        self._image_name_label.setAlignment(Qt.AlignCenter)
        self._image_name_label.setObjectName("muted")
        self._image_result_label = QLabel("")
        self._image_result_label.setAlignment(Qt.AlignCenter)
        self._image_result_label.setStyleSheet("font-size: 13px; font-weight: 600;")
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

        log_group = QGroupBox("Activity Log")
        log_layout = QVBoxLayout(log_group)
        self._log_panel = LogPanel()
        log_layout.addWidget(self._log_panel)

        splitter.addWidget(log_group)
        splitter.setSizes([430, 210])

        main_layout.addWidget(splitter, 1)

        # Initialize default control visibility before a folder is opened
        self._sync_backend_controls(trigger_probe=False)

    # -------------------------------------------------------------------------
    # Drag-and-drop folder loading
    # -------------------------------------------------------------------------
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.isLocalFile() and Path(url.toLocalFile()).is_dir():
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if url.isLocalFile():
                p = Path(url.toLocalFile())
                if p.is_dir():
                    self._load_folder(p)
                    return

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------
    def _set_status_pill(self, text: str, tone: str = "neutral", tooltip: str = ""):
        styles = {
            "neutral": ("#252b37", "#9aa6be"),
            "ok": ("#153928", "#6ee7b7"),
            "warn": ("#3d2e14", "#fcd34d"),
            "error": ("#421b20", "#fca5a5"),
            "info": ("#1b3154", "#93c5fd"),
        }
        bg, fg = styles.get(tone, styles["neutral"])
        self._conn_status_pill.setText(text)
        self._conn_status_pill.setToolTip(tooltip)
        self._conn_status_pill.setStyleSheet(
            f"padding: 3px 10px; border-radius: 10px; font-size: 11px; "
            f"font-weight: 600; background-color: {bg}; color: {fg};"
        )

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
        sorted_count = self._category_table.load_initial_counts(
            self._meme_dir, self._config, self._media_exts()
        )
        unsorted_count = len(collect_unsorted(self._meme_dir, self._config))
        cat_count = len(self._config.categories)
        self._folder_summary.setText(
            f"{unsorted_count} unsorted  ·  {sorted_count} sorted  ·  "
            f"{cat_count} categories  ·  filenames: {self._config.processing.filename_mode}"
        )

        self._folder_combo.clear()
        for cat in sorted(self._config.categories.keys()) + [self._config.non_meme_folder]:
            cat_dir = category_folder(self._meme_dir, cat, self._config)
            if cat_dir.is_dir():
                self._folder_combo.addItem(cat)

    def _populate_server_url_presets(self, backend: str):
        self._server_url_combo.blockSignals(True)
        self._server_url_combo.clear()
        if backend == "ollama":
            current = self._config.ollama.endpoint if self._config else "http://localhost:11434"
            self._server_url_combo.addItem("http://localhost:11434  (Ollama default)", "http://localhost:11434")
            if current and current.rstrip("/") != "http://localhost:11434":
                self._server_url_combo.addItem(current, current)
                self._server_url_combo.setCurrentIndex(1)
            else:
                self._server_url_combo.setCurrentIndex(0)
        else:
            current = self._config.local.base_url if self._config else "http://localhost:1234/v1"
            matched = -1
            for i, (label, url) in enumerate(LOCAL_SERVER_PRESETS):
                self._server_url_combo.addItem(f"{url}  ({label})", url)
                if current and current.rstrip("/") == url.rstrip("/"):
                    matched = i
            if matched >= 0:
                self._server_url_combo.setCurrentIndex(matched)
            elif current:
                self._server_url_combo.addItem(current, current)
                self._server_url_combo.setCurrentIndex(self._server_url_combo.count() - 1)
        self._server_url_combo.blockSignals(False)

    def _update_cloud_status_pill(self):
        backend = self._backend_combo.currentData()
        if backend not in ("openai", "claude"):
            return
        if self._api_key_edit.text().strip():
            self._set_status_pill("● Key ready", "ok", "Key will be used in memory only (not saved)")
        elif backend == "openai":
            self._set_status_pill(
                "● Key required", "warn", "Paste your OpenAI API key or set OPENAI_API_KEY"
            )
        else:
            self._set_status_pill(
                "● Key required", "warn", "Paste your Anthropic API key or set ANTHROPIC_API_KEY"
            )

    def _on_toggle_api_key_visibility(self, checked: bool):
        self._api_key_edit.setEchoMode(QLineEdit.Normal if checked else QLineEdit.Password)
        self._toggle_key_btn.setText("Hide" if checked else "Show")

    def _sync_backend_controls(self, *, trigger_probe: bool = True):
        backend = self._backend_combo.currentData()

        if backend in ("ollama", "local"):
            self._conn_stack.setCurrentIndex(1)
            self._refresh_models_btn.setVisible(True)
            self._populate_server_url_presets(backend)

            current_model = ""
            if self._config:
                current_model = (
                    self._config.ollama.model if backend == "ollama" else self._config.local.model
                )
            _populate_model_combo(self._model_combo, [], current_model)
            if not current_model and self._model_combo.lineEdit():
                self._model_combo.lineEdit().setPlaceholderText(
                    "Click Refresh / Detect Local or type model name..."
                )

            if trigger_probe:
                self._trigger_current_server_probe()
            else:
                self._set_status_pill("Click Refresh to list models", "neutral")
        elif backend == "claude":
            self._conn_stack.setCurrentIndex(0)
            self._refresh_models_btn.setVisible(False)
            self._api_key_edit.setPlaceholderText(
                "Paste ANTHROPIC_API_KEY (session only — never saved)"
            )
            current_model = (
                self._config.claude.model if self._config else CLAUDE_MODEL_SUGGESTIONS[0]
            )
            models = [DiscoveredModel(id=m) for m in CLAUDE_MODEL_SUGGESTIONS]
            _populate_model_combo(self._model_combo, models, current_model)
            key = (
                (self._config.claude.api_key if self._config else "")
                or os.environ.get("ANTHROPIC_API_KEY", "")
            )
            self._api_key_edit.setText(key)
            self._update_cloud_status_pill()
        else:
            self._conn_stack.setCurrentIndex(0)
            self._refresh_models_btn.setVisible(False)
            self._api_key_edit.setPlaceholderText(
                "Paste OPENAI_API_KEY (session only — never saved)"
            )
            current_model = (
                self._config.openai.model if self._config else OPENAI_MODEL_SUGGESTIONS[0]
            )
            models = [DiscoveredModel(id=m) for m in OPENAI_MODEL_SUGGESTIONS]
            _populate_model_combo(self._model_combo, models, current_model)
            key = (
                (self._config.openai.api_key if self._config else "")
                or os.environ.get("OPENAI_API_KEY", "")
            )
            self._api_key_edit.setText(key)
            self._update_cloud_status_pill()

    def _on_server_url_activated(self):
        self._trigger_current_server_probe()

    def _trigger_current_server_probe(self):
        backend = self._backend_combo.currentData()
        if backend not in ("ollama", "local"):
            return
        url = _combo_selected_value(self._server_url_combo)
        if not url:
            return

        if self._config:
            if backend == "ollama":
                self._config.ollama.endpoint = url
            else:
                self._config.local.base_url = url

        self._probe_seq += 1
        seq = self._probe_seq
        self._set_status_pill("● Checking...", "info", f"Querying {url}")

        def _worker():
            if backend == "ollama":
                srv = probe_ollama(url, timeout=2.0)
            else:
                srv = probe_openai_compatible(url, name="Local Server", timeout=2.0)
            self._probe_signals.server_probed.emit(seq, srv)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_server_probed(self, seq: int, srv: DiscoveredServer):
        if seq != self._probe_seq:
            return
        active_backend = self._backend_combo.currentData()
        if active_backend != srv.backend:
            return

        if srv.ok:
            current = _combo_selected_value(self._model_combo)
            best = pick_best_model(srv.models, current)
            _populate_model_combo(self._model_combo, srv.models, best)
            if srv.models:
                vision_count = sum(1 for m in srv.models if m.likely_vision)
                extra = f" ({vision_count} vision)" if vision_count else ""
                self._set_status_pill(
                    f"● Connected · {len(srv.models)} model(s){extra}",
                    "ok",
                    f"Reachable at {srv.endpoint}",
                )
            else:
                self._set_status_pill(
                    "● Connected · 0 models",
                    "warn",
                    f"{srv.endpoint} is reachable, but no models are loaded/pulled yet.",
                )
        else:
            self._set_status_pill(
                "● Offline",
                "error",
                f"Could not reach {srv.endpoint}: {srv.error}",
            )

    def _detect_local_servers(self):
        self._detect_seq += 1
        seq = self._detect_seq
        self._detect_local_btn.setEnabled(False)
        self._set_status_pill("● Scanning localhost...", "info")

        ollama_url = self._config.ollama.endpoint if self._config else "http://localhost:11434"
        local_url = self._config.local.base_url if self._config else None

        def _worker():
            servers = detect_local_servers(
                ollama_endpoint=ollama_url,
                local_base_url=local_url,
                timeout=1.2,
            )
            self._probe_signals.servers_detected.emit(seq, servers)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_detected_server(self, srv: DiscoveredServer, chosen_model: str):
        idx = self._backend_combo.findData(srv.backend)
        self._backend_combo.blockSignals(True)
        if idx >= 0:
            self._backend_combo.setCurrentIndex(idx)
        self._backend_combo.blockSignals(False)

        if self._config:
            self._config.backend = srv.backend
            if srv.backend == "ollama":
                self._config.ollama.endpoint = srv.endpoint
                if chosen_model:
                    self._config.ollama.model = chosen_model
            else:
                self._config.local.base_url = srv.endpoint
                if chosen_model:
                    self._config.local.model = chosen_model

        self._conn_stack.setCurrentIndex(1)
        self._refresh_models_btn.setVisible(True)
        self._populate_server_url_presets(srv.backend)
        best = chosen_model or pick_best_model(srv.models)
        _populate_model_combo(self._model_combo, srv.models, best)

        if srv.models:
            self._set_status_pill(
                f"● {srv.name} · {len(srv.models)} model(s)",
                "ok",
                f"Connected to {srv.endpoint}",
            )
            self._log_panel.log(
                f"Detected {srv.name} at {srv.endpoint} — selected '{best}' "
                f"({len(srv.models)} model(s) available).",
                "#6ee7b7",
            )
        else:
            self._set_status_pill(
                f"● {srv.name} · 0 models",
                "warn",
                f"Server reachable at {srv.endpoint}, but no models are loaded.",
            )
            self._log_panel.log(
                f"Detected {srv.name} at {srv.endpoint}, but no models are loaded yet.",
                "#fcd34d",
            )

    def _on_servers_detected(self, seq: int, servers: list):
        if seq != self._detect_seq:
            return
        self._detect_local_btn.setEnabled(True)

        if not servers:
            self._set_status_pill(
                "● No local server found",
                "warn",
                "Checked Ollama (:11434), LM Studio (:1234), llama.cpp (:8080), vLLM (:8000), KoboldCPP (:5001)",
            )
            self._log_panel.log(
                "No local AI servers detected on localhost "
                "(checked Ollama :11434, LM Studio :1234, llama.cpp :8080, vLLM :8000, KoboldCPP :5001).",
                "#fcd34d",
            )
            return

        total_models = sum(len(s.models) for s in servers)
        if len(servers) == 1 and total_models <= 1:
            srv = servers[0]
            chosen = srv.models[0].id if srv.models else ""
            self._apply_detected_server(srv, chosen)
            return

        dialog = DetectedServersDialog(servers, parent=self)
        if dialog.exec() == QDialog.Accepted:
            choice = dialog.get_choice()
            if choice:
                srv, model_id = choice
                self._apply_detected_server(srv, model_id)

    # -------------------------------------------------------------------------
    # Folder loading & actions
    # -------------------------------------------------------------------------
    def _browse_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Meme Folder")
        if not folder:
            return
        self._load_folder(Path(folder))

    def _open_folder_in_fm(self):
        if self._meme_dir and self._meme_dir.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._meme_dir)))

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
        self._sync_backend_controls(trigger_probe=True)

        self._open_folder_btn.setEnabled(True)
        self._start_btn.setEnabled(True)
        self._undo_btn.setEnabled(True)
        self._edit_cats_btn.setEnabled(True)
        self._settings_btn.setEnabled(True)

        self._log_panel.log(f"Loaded: {meme_dir}", "#6ee7b7")
        if created_cfg or created_cats:
            self._log_panel.log("Initialized default .meme-sorter/ config files.", "#6ee7b7")
        self._log_panel.log(
            f"Backend: {self._config.backend} ({get_backend_model(self._config) or 'unset'})  ·  "
            f"Categories: {len(self._config.categories)}",
            "#93c5fd",
        )

    def _on_mode_changed(self, index: int):
        self._folder_combo.setVisible(index == 2)

    def _on_backend_changed(self, index: int):
        if self._config:
            self._config.backend = self._backend_combo.currentData()
        self._sync_backend_controls(trigger_probe=True)

    def _apply_toolbar_to_config(self) -> bool:
        """Sync active toolbar backend/model/endpoint/key into self._config. Returns False if invalid."""
        if not self._config:
            return False

        backend = self._backend_combo.currentData()
        model = _combo_selected_value(self._model_combo)
        self._config.backend = backend

        if backend == "openai":
            api_key = (
                self._api_key_edit.text().strip()
                or self._config.openai.api_key
                or os.environ.get("OPENAI_API_KEY", "")
            )
            if not api_key:
                self._log_panel.log(
                    "No OpenAI API key provided. Paste one above or set OPENAI_API_KEY.", "#fca5a5"
                )
                return False
            self._config.openai.api_key = api_key
            if model:
                self._config.openai.model = model
        elif backend == "claude":
            api_key = (
                self._api_key_edit.text().strip()
                or self._config.claude.api_key
                or os.environ.get("ANTHROPIC_API_KEY", "")
            )
            if not api_key:
                self._log_panel.log(
                    "No Anthropic API key provided. Paste one above or set ANTHROPIC_API_KEY.",
                    "#fca5a5",
                )
                return False
            self._config.claude.api_key = api_key
            if model:
                self._config.claude.model = model
        elif backend == "local":
            url = _combo_selected_value(self._server_url_combo)
            if url:
                self._config.local.base_url = url
            self._config.local.model = model
            if not model:
                self._log_panel.log(
                    "No local model selected. Click Refresh or Detect Local, or type a model name.",
                    "#fca5a5",
                )
                return False
        else:
            url = _combo_selected_value(self._server_url_combo)
            if url:
                self._config.ollama.endpoint = url
            if not model:
                self._log_panel.log(
                    "No Ollama model selected. Click Refresh or type a model name.", "#fca5a5"
                )
                return False
            self._config.ollama.model = model

        return True

    def _start_sort(self):
        if not self._meme_dir or not self._config or not self._state:
            return
        if self._worker.is_running():
            return
        if not self._apply_toolbar_to_config():
            return

        # Persist chosen backend / model / server URL (never writes transient API keys)
        save_config(self._meme_dir, self._config, preserve_stored_keys=True)

        self._bus = EventBus()
        self._bus.subscribe(FileProcessed, lambda e: self._signals.file_processed.emit(e))
        self._bus.subscribe(ProgressUpdate, lambda e: self._signals.progress_update.emit(e))
        self._bus.subscribe(RunStarted, lambda e: self._signals.run_started.emit(e))
        self._bus.subscribe(RunComplete, lambda e: self._signals.run_complete.emit(e))

        backend = self._config.backend
        model_name = get_backend_model(self._config)
        if backend == "ollama":
            self._log_panel.log(
                f"Using Ollama: {model_name} @ {self._config.ollama.endpoint}", "#93c5fd"
            )
        elif backend == "local":
            self._log_panel.log(
                f"Using Local Server: {model_name} @ {self._config.local.base_url}", "#93c5fd"
            )
        else:
            self._log_panel.log(f"Using {backend.capitalize()}: {model_name}", "#93c5fd")

        dry_run = self._dry_run_check.isChecked()
        self._current_run_dry = dry_run
        limit = self._limit_spin.value()
        mode = self._mode_combo.currentIndex()

        self._start_btn.setEnabled(False)
        self._stop_btn.setEnabled(True)
        self._undo_btn.setEnabled(False)
        self._review_btn.setEnabled(False)
        self._review_items = []
        self._log_panel.log("Starting..." + (" (DRY RUN)" if dry_run else ""), "#fcd34d")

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
        self._log_panel.log("Stop requested — finishing in-flight item(s)...", "#fca5a5")

    def _undo_last(self):
        if not self._state or not self._meme_dir:
            return
        batch = self._state.get_undo_batch()
        if not batch:
            self._log_panel.log("Nothing to undo.", "#8f9bb3")
            return

        reply = QMessageBox.question(
            self,
            "Undo Last Run",
            f"Revert {len(batch)} file move(s) and restore original filenames?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            reverted = run_undo(self._state, meme_dir=self._meme_dir)
            self._log_panel.log(f"Reverted {reverted} move(s).", "#6ee7b7")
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
                f"Categories saved ({len(self._config.categories)} categories).", "#6ee7b7"
            )

    def _open_settings(self):
        if not self._config or not self._meme_dir:
            return
        if self._worker.is_running():
            QMessageBox.warning(self, "Busy", "Cannot edit settings while sorting is in progress.")
            return

        # Sync any unsaved toolbar edits into config before opening Settings
        backend = self._backend_combo.currentData()
        self._config.backend = backend
        selected_model = _combo_selected_value(self._model_combo)
        if backend == "ollama":
            self._config.ollama.endpoint = _combo_selected_value(self._server_url_combo) or self._config.ollama.endpoint
            if selected_model:
                self._config.ollama.model = selected_model
        elif backend == "local":
            self._config.local.base_url = _combo_selected_value(self._server_url_combo) or self._config.local.base_url
            if selected_model:
                self._config.local.model = selected_model
        elif backend == "openai" and selected_model:
            self._config.openai.model = selected_model
        elif backend == "claude" and selected_model:
            self._config.claude.model = selected_model

        dialog = SettingsDialog(self._config, parent=self)
        if dialog.exec() == QDialog.Accepted:
            settings = dialog.get_settings()
            self._apply_settings(settings)
            save_config(self._meme_dir, self._config, preserve_stored_keys=True)
            save_categories(self._meme_dir, self._config)
            self._sync_backend_controls(trigger_probe=False)
            self._refresh_folder_views()
            self._log_panel.log(
                f"Settings saved · Backend: {self._config.backend} "
                f"({get_backend_model(self._config) or 'unset'}) · "
                f"Workers: {self._config.processing.workers} · "
                f"Filenames: {self._config.processing.filename_mode}",
                "#6ee7b7",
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

        lc = settings["local"]
        self._config.local.base_url = lc["base_url"]
        self._config.local.model = lc["model"]
        self._config.local.image_detail = lc["image_detail"]
        self._config.local.max_tokens = lc["max_tokens"]
        self._config.local.temperature = lc["temperature"]
        self._config.local.timeout = lc["timeout"]
        self._config.local.retries = lc["retries"]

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

        self._image_name_label.setText(event.path.name[:64])

        if event.error:
            self._image_result_label.setText(f"ERROR: {event.error[:48]}")
            self._image_result_label.setStyleSheet(
                "font-size: 13px; font-weight: 600; color: #fca5a5;"
            )
            self._log_panel.log(f"ERROR  {event.path.name[:40]}  —  {event.error}", "#fca5a5")
        elif event.moved:
            self._image_result_label.setText(
                f"{event.current_category}  →  {event.new_category}"
            )
            self._image_result_label.setStyleSheet(
                "font-size: 13px; font-weight: 600; color: #fcd34d;"
            )
            self._log_panel.log(
                f"MOVE   {event.path.name[:40]}  [{event.current_category}] → [{event.new_category}]",
                "#fcd34d",
            )
            self._category_table.record_move(event.current_category, event.new_category)
        elif self._current_run_dry and event.current_category != event.new_category:
            self._image_result_label.setText(
                f"[DRY]  {event.current_category}  →  {event.new_category}"
            )
            self._image_result_label.setStyleSheet(
                "font-size: 13px; font-weight: 600; color: #67e8f9;"
            )
            self._log_panel.log(
                f"DRY    {event.path.name[:40]}  [{event.current_category}] → [{event.new_category}]",
                "#67e8f9",
            )
        else:
            self._image_result_label.setText(f"KEEP  ·  {event.new_category}")
            self._image_result_label.setStyleSheet(
                "font-size: 13px; font-weight: 600; color: #6ee7b7;"
            )

    def _on_progress_update(self, event: ProgressUpdate):
        self._progress_bar.setMaximum(max(1, event.total))
        self._progress_bar.setValue(event.current)

        elapsed = event.elapsed
        rate = event.current / elapsed if elapsed > 0 else 0
        eta = (event.total - event.current) / rate if rate > 0 else 0

        self._stats_label.setText(
            f"Processing {event.current} / {event.total}  ·  "
            f"{rate:.1f} files/s  ·  "
            f"Elapsed {_format_duration(elapsed)}  ·  "
            f"ETA {_format_duration(eta)}"
        )

    def _on_run_started(self, event: RunStarted):
        self._progress_bar.setMaximum(max(1, event.total))
        self._progress_bar.setValue(0)
        self._log_panel.log(
            f"{event.mode.upper()}: {event.total} file(s) to process", "#6ee7b7"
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
            f"Complete  ·  Processed: {event.processed}  ·  "
            f"Moved: {event.moved}  ·  Kept: {event.kept}  ·  "
            f"Errors: {event.errors}  ·  Duration: {_format_duration(event.duration)}"
        )
        self._log_panel.log(
            f"DONE — {event.processed} processed, {event.moved} moved, "
            f"{event.errors} errors in {_format_duration(event.duration)}",
            "#6ee7b7",
        )
        if review_count > 0:
            self._log_panel.log(
                f"Review: {review_count} item(s) flagged (low confidence or overridden).",
                "#fcd34d",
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
        self._log_panel.log("Review complete.", "#6ee7b7")

    def _on_error(self, message: str):
        self._start_btn.setEnabled(True)
        self._stop_btn.setEnabled(False)
        self._undo_btn.setEnabled(True)
        self._log_panel.log(f"FATAL: {message}", "#fca5a5")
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
