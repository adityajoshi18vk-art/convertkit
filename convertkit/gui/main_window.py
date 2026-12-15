"""Main drag-and-drop desktop window for ConvertKit."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDragLeaveEvent, QDropEvent
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from convertkit import __app_name__, __version__
from convertkit.config import AppConfig, get_config_path, load_config, save_config
from convertkit.core.registry import (
    ActionSpec,
    get_actions_for_files,
    get_supported_extensions,
)
from convertkit.core.updater import (
    UpdateInfo,
    check_for_update,
    download_and_verify_installer,
    launch_installer_and_upgrade,
)
from convertkit.core.utils import format_file_size, normalize_ext
from convertkit.gui.dialogs import (
    BatchRunner,
    BatchWorker,
    prompt_params_for_action,
    show_error_dialog,
)
from convertkit.gui.styles import create_app_icon


class _UpdateCheckThread(QThread):
    found = Signal(object)
    failed = Signal(str)

    def run(self) -> None:
        try:
            self.found.emit(check_for_update())
        except Exception as exc:
            self.failed.emit(str(exc))


class _UpdateDownloadThread(QThread):
    progress = Signal(int, int)
    ready = Signal(str)
    failed = Signal(str)

    def __init__(self, info: UpdateInfo, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._info = info

    def run(self) -> None:
        try:
            path = download_and_verify_installer(
                self._info,
                progress_cb=lambda done, total: self.progress.emit(done, total),
            )
            self.ready.emit(str(path))
        except Exception as exc:
            self.failed.emit(str(exc))


class DropFileListWidget(QListWidget):
    """File list widget supporting drag-and-drop from Windows File Explorer."""

    files_dropped = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.setProperty("dragActive", False)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self._set_drag_active(True)
        else:
            event.ignore()

    def dragMoveEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_drag_active(False)
        urls = event.mimeData().urls()
        dropped: list[Path] = []
        for url in urls:
            local = url.toLocalFile()
            if local:
                path = Path(local)
                if path.is_file():
                    dropped.append(path)
        if dropped:
            self.files_dropped.emit(dropped)
            event.acceptProposedAction()

    def _set_drag_active(self, active: bool) -> None:
        self.setProperty("dragActive", active)
        self.style().unpolish(self)
        self.style().polish(self)


class MainWindow(QMainWindow):
    """Primary ConvertKit GUI window with drag-and-drop queue, actions, and settings."""

    def __init__(
        self,
        runner: BatchRunner,
        initial_files: list[Path] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._runner = runner
        self._config: AppConfig = load_config()
        self._files: list[Path] = []
        self._worker: BatchWorker | None = None
        self._update_check_thread: _UpdateCheckThread | None = None
        self._update_dl_thread: _UpdateDownloadThread | None = None
        self._last_output_dir: Path | None = None

        self.setWindowTitle(f"{__app_name__} v{__version__}")
        self.setWindowIcon(create_app_icon())
        self.resize(940, 640)
        self.setMinimumSize(780, 540)

        self._build_ui()
        self._load_settings_into_ui()

        if initial_files:
            self.add_files(initial_files)

        if sys.platform == "win32" and getattr(sys, "frozen", False):
            QTimer.singleShot(250, self._ensure_context_menu_on_first_run)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Prevent abruptly destroying a running background QThread on window close."""
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.information(
                self,
                "Conversion In Progress",
                "Please wait for the current conversion to finish before closing ConvertKit.",
            )
            event.ignore()
            return
        if self._update_dl_thread is not None and self._update_dl_thread.isRunning():
            QMessageBox.information(
                self,
                "Update Download In Progress",
                "Please wait for the update download to finish before closing ConvertKit.",
            )
            event.ignore()
            return
        if self._update_check_thread is not None and self._update_check_thread.isRunning():
            self._update_check_thread.wait(2000)
        super().closeEvent(event)

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        header = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        title_lbl = QLabel(__app_name__)
        title_lbl.setObjectName("AppTitle")
        subtitle_lbl = QLabel("Offline file converter for images and PDFs")
        subtitle_lbl.setObjectName("AppSubtitle")
        title_box.addWidget(title_lbl)
        title_box.addWidget(subtitle_lbl)
        header.addLayout(title_box)
        header.addStretch()

        self.add_files_btn = QPushButton("Add Files...")
        self.add_files_btn.setObjectName("PrimaryButton")
        self.add_files_btn.clicked.connect(self._browse_files)
        header.addWidget(self.add_files_btn)

        self.clear_files_btn = QPushButton("Clear All")
        self.clear_files_btn.clicked.connect(self._clear_files)
        header.addWidget(self.clear_files_btn)
        root.addLayout(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(8)

        left_card = QFrame()
        left_card.setObjectName("Card")
        left_layout = QVBoxLayout(left_card)
        left_layout.setContentsMargins(12, 12, 12, 12)
        left_layout.setSpacing(8)

        queue_header = QHBoxLayout()
        self.queue_label = QLabel("Files (Drag & drop images or PDFs here)")
        self.queue_label.setObjectName("SectionHeader")
        queue_header.addWidget(self.queue_label)
        queue_header.addStretch()
        left_layout.addLayout(queue_header)

        self.file_list = DropFileListWidget()
        self.file_list.files_dropped.connect(self.add_files)
        left_layout.addWidget(self.file_list, stretch=1)

        order_row = QHBoxLayout()
        self.move_up_btn = QPushButton("Move Up")
        self.move_up_btn.clicked.connect(lambda: self._move_selected(-1))
        self.move_down_btn = QPushButton("Move Down")
        self.move_down_btn.clicked.connect(lambda: self._move_selected(1))
        self.remove_btn = QPushButton("Remove Selected")
        self.remove_btn.clicked.connect(self._remove_selected)

        order_row.addWidget(self.move_up_btn)
        order_row.addWidget(self.move_down_btn)
        order_row.addStretch()
        order_row.addWidget(self.remove_btn)
        left_layout.addLayout(order_row)

        splitter.addWidget(left_card)

        self.right_tabs = QTabWidget()

        actions_tab = QWidget()
        actions_outer = QVBoxLayout(actions_tab)
        actions_outer.setContentsMargins(4, 4, 4, 4)

        self.actions_hint = QLabel(
            "Drop one or more image files (PNG, JPEG, WebP, BMP, TIFF, HEIC) "
            "or PDF files on the left to see available actions."
        )
        self.actions_hint.setWordWrap(True)
        self.actions_hint.setStyleSheet("color: #64748B; padding: 12px;")
        actions_outer.addWidget(self.actions_hint)

        self.actions_scroll = QScrollArea()
        self.actions_scroll.setWidgetResizable(True)
        self.actions_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.actions_container = QWidget()
        self.actions_layout = QVBoxLayout(self.actions_container)
        self.actions_layout.setContentsMargins(2, 2, 2, 2)
        self.actions_layout.setSpacing(6)
        self.actions_layout.addStretch()
        self.actions_scroll.setWidget(self.actions_container)
        actions_outer.addWidget(self.actions_scroll, stretch=1)

        self.right_tabs.addTab(actions_tab, "Available Actions")
        self.right_tabs.addTab(self._build_settings_tab(), "Settings")

        splitter.addWidget(self.right_tabs)
        splitter.setSizes([470, 430])
        root.addWidget(splitter, stretch=1)

        footer_card = QFrame()
        footer_card.setObjectName("Card")
        footer_layout = QVBoxLayout(footer_card)
        footer_layout.setContentsMargins(12, 10, 12, 10)
        footer_layout.setSpacing(6)

        status_row = QHBoxLayout()
        self.status_label = QLabel("Ready. All conversions run 100% locally offline.")
        self.status_label.setWordWrap(True)
        status_row.addWidget(self.status_label, stretch=1)

        self.open_output_btn = QPushButton("Open Output Folder")
        self.open_output_btn.setEnabled(False)
        self.open_output_btn.clicked.connect(self._open_last_output_folder)
        status_row.addWidget(self.open_output_btn)
        footer_layout.addLayout(status_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        footer_layout.addWidget(self.progress_bar)

        root.addWidget(footer_card)

    def _build_settings_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        out_group = QGroupBox("Output Folder")
        out_layout = QVBoxLayout(out_group)
        self.same_dir_radio = QRadioButton("Save next to original file (default)")
        self.custom_dir_radio = QRadioButton("Save to a custom folder:")

        custom_row = QHBoxLayout()
        self.custom_dir_input = QLineEdit()
        self.custom_dir_input.setPlaceholderText("Select destination folder...")
        self.custom_dir_browse = QPushButton("Browse...")
        self.custom_dir_browse.clicked.connect(self._browse_output_dir)
        custom_row.addWidget(self.custom_dir_input, stretch=1)
        custom_row.addWidget(self.custom_dir_browse)

        self.custom_dir_radio.toggled.connect(self.custom_dir_input.setEnabled)
        self.custom_dir_radio.toggled.connect(self.custom_dir_browse.setEnabled)

        out_layout.addWidget(self.same_dir_radio)
        out_layout.addWidget(self.custom_dir_radio)
        out_layout.addLayout(custom_row)
        layout.addWidget(out_group)

        defaults_group = QGroupBox("Default Options")
        defaults_form = QFormLayout(defaults_group)

        self.jpeg_quality_spin = QSpinBox()
        self.jpeg_quality_spin.setRange(10, 100)
        self.jpeg_quality_spin.setSuffix(" %")
        defaults_form.addRow("JPEG / WebP quality:", self.jpeg_quality_spin)

        self.pdf_dpi_combo = QComboBox()
        for dpi in (72, 150, 200, 300):
            self.pdf_dpi_combo.addItem(f"{dpi} DPI", dpi)
        defaults_form.addRow("PDF to Images DPI:", self.pdf_dpi_combo)

        self.compress_kb_spin = QSpinBox()
        self.compress_kb_spin.setRange(10, 50000)
        self.compress_kb_spin.setSuffix(" KB")
        defaults_form.addRow("Default compress target:", self.compress_kb_spin)

        self.notify_cb = QCheckBox("Show desktop notification after silent conversions")
        defaults_form.addRow("", self.notify_cb)
        layout.addWidget(defaults_group)

        save_btn = QPushButton("Save Settings")
        save_btn.setObjectName("PrimaryButton")
        save_btn.clicked.connect(self._save_settings_from_ui)
        layout.addWidget(save_btn)

        shell_group = QGroupBox("Windows File Explorer Integration (No Admin Needed)")
        shell_layout = QVBoxLayout(shell_group)
        shell_info = QLabel(
            "Adds 'ConvertKit' to the right-click menu for supported image and PDF files. "
            "On Windows 11, entries appear under 'Show more options'."
        )
        shell_info.setWordWrap(True)
        shell_info.setStyleSheet("color: #64748B; font-size: 12px;")
        shell_layout.addWidget(shell_info)

        shell_btns = QHBoxLayout()
        install_btn = QPushButton("Install Right-Click Menu")
        install_btn.clicked.connect(self._install_context_menu)
        uninstall_btn = QPushButton("Remove Right-Click Menu")
        uninstall_btn.setObjectName("DangerButton")
        uninstall_btn.clicked.connect(self._uninstall_context_menu)
        shell_btns.addWidget(install_btn)
        shell_btns.addWidget(uninstall_btn)
        shell_layout.addLayout(shell_btns)
        layout.addWidget(shell_group)

        update_group = QGroupBox("Software Updates")
        update_layout = QHBoxLayout(update_group)
        update_layout.addWidget(QLabel(f"Installed version: v{__version__}"))
        update_layout.addStretch()
        self.check_update_btn = QPushButton("Check for Updates")
        self.check_update_btn.clicked.connect(self._check_for_updates)
        update_layout.addWidget(self.check_update_btn)
        layout.addWidget(update_group)

        layout.addStretch()
        scroll.setWidget(tab)
        return scroll

    def _load_settings_into_ui(self) -> None:
        is_custom = self._config.output_mode == "custom"
        self.same_dir_radio.setChecked(not is_custom)
        self.custom_dir_radio.setChecked(is_custom)
        self.custom_dir_input.setText(self._config.custom_output_dir)
        self.custom_dir_input.setEnabled(is_custom)
        self.custom_dir_browse.setEnabled(is_custom)

        self.jpeg_quality_spin.setValue(self._config.default_jpeg_quality)
        idx = self.pdf_dpi_combo.findData(self._config.default_pdf_dpi)
        if idx >= 0:
            self.pdf_dpi_combo.setCurrentIndex(idx)
        self.compress_kb_spin.setValue(self._config.default_compress_kb)
        self.notify_cb.setChecked(self._config.show_notifications)

    def _save_settings_from_ui(self) -> None:
        if self.custom_dir_radio.isChecked() and not self.custom_dir_input.text().strip():
            QMessageBox.warning(self, "Output Folder", "Please select a custom output folder.")
            return

        self._config = AppConfig(
            output_mode="custom" if self.custom_dir_radio.isChecked() else "same_as_source",
            custom_output_dir=self.custom_dir_input.text().strip(),
            default_jpeg_quality=self.jpeg_quality_spin.value(),
            default_pdf_dpi=int(self.pdf_dpi_combo.currentData()),
            default_compress_kb=self.compress_kb_spin.value(),
            show_notifications=self.notify_cb.isChecked(),
        )
        save_config(self._config)
        self.status_label.setText("Settings saved.")

    def _browse_output_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Choose Output Folder",
            self.custom_dir_input.text() or str(Path.home()),
        )
        if chosen:
            self.custom_dir_input.setText(chosen)

    def _browse_files(self) -> None:
        exts = " ".join(f"*{ext}" for ext in get_supported_extensions())
        selected, _ = QFileDialog.getOpenFileNames(
            self,
            "Select Images or PDFs",
            str(Path.home()),
            f"Supported Files ({exts});;All Files (*.*)",
        )
        if selected:
            self.add_files([Path(p) for p in selected])

    def add_files(self, paths: list[Path]) -> None:
        """Add supported files to the queue while ignoring duplicates and unsupported types."""
        supported = set(get_supported_extensions())
        existing = {p.resolve() for p in self._files}
        rejected: list[str] = []

        for path in paths:
            if not path.is_file():
                continue
            if normalize_ext(path) not in supported:
                rejected.append(path.name)
                continue
            resolved = path.resolve()
            if resolved not in existing:
                self._files.append(path)
                existing.add(resolved)

        self._refresh_file_list()
        self._refresh_actions()

        if rejected:
            sample = ", ".join(rejected[:4])
            extra = f" (+{len(rejected) - 4} more)" if len(rejected) > 4 else ""
            self.status_label.setText(f"Skipped unsupported file(s): {sample}{extra}")

    def _refresh_file_list(self) -> None:
        self.file_list.clear()
        for path in self._files:
            try:
                size_str = format_file_size(path.stat().st_size)
            except OSError:
                size_str = "?"
            ext = normalize_ext(path).lstrip(".").upper()
            item = QListWidgetItem(f"[{ext}]  {path.name}   ({size_str})")
            item.setToolTip(str(path))
            self.file_list.addItem(item)

        count = len(self._files)
        self.queue_label.setText(
            f"Files ({count} loaded)" if count else "Files (Drag & drop images or PDFs here)"
        )

    def _clear_files(self) -> None:
        self._files.clear()
        self._refresh_file_list()
        self._refresh_actions()
        self.progress_bar.setValue(0)
        self.status_label.setText("File list cleared.")

    def _remove_selected(self) -> None:
        rows = sorted({idx.row() for idx in self.file_list.selectedIndexes()}, reverse=True)
        for row in rows:
            if 0 <= row < len(self._files):
                del self._files[row]
        self._refresh_file_list()
        self._refresh_actions()

    def _move_selected(self, delta: int) -> None:
        row = self.file_list.currentRow()
        target = row + delta
        if row < 0 or not (0 <= target < len(self._files)):
            return
        self._files[row], self._files[target] = self._files[target], self._files[row]
        self._refresh_file_list()
        self.file_list.setCurrentRow(target)

    def _refresh_actions(self) -> None:
        while self.actions_layout.count() > 0:
            item = self.actions_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        actions = get_actions_for_files(self._files)
        if not self._files:
            self.actions_hint.setText(
                "Drop one or more image files (PNG, JPEG, WebP, BMP, TIFF, HEIC) "
                "or PDF files on the left to see available actions."
            )
            self.actions_hint.setVisible(True)
            self.actions_layout.addStretch()
            return

        if not actions:
            self.actions_hint.setText(
                "Mixed file types detected (images + PDFs). "
                "Please keep either only images or only PDFs in the queue."
            )
            self.actions_hint.setVisible(True)
            self.actions_layout.addStretch()
            return

        self.actions_hint.setVisible(False)
        for spec in actions:
            btn = QPushButton(f"{spec.label}\n{spec.description}")
            btn.setObjectName("ActionButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, a=spec: self._trigger_action(a))
            self.actions_layout.addWidget(btn)

        self.actions_layout.addStretch()

    def _trigger_action(self, spec: ActionSpec) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        if not self._files:
            return

        params: dict[str, Any] = dict(spec.default_params)
        if spec.needs_dialog:
            user_params = prompt_params_for_action(
                spec.id,
                self._files,
                config=self._config,
                parent=self,
            )
            if user_params is None:
                return
            params.update(user_params)

        self._set_busy(True)
        self.progress_bar.setRange(0, max(1, len(self._files)))
        self.progress_bar.setValue(0)
        self.status_label.setText(f"Running: {spec.label}...")

        self._worker = BatchWorker(
            runner=self._runner,
            action_id=spec.id,
            files=list(self._files),
            params=params,
            config=self._config,
            parent=self,
        )
        self._worker.progress.connect(self._on_worker_progress)
        self._worker.finished_ok.connect(self._on_worker_finished)
        self._worker.failed.connect(self._on_worker_failed)
        self._worker.start()

    def _set_busy(self, busy: bool) -> None:
        self.add_files_btn.setEnabled(not busy)
        self.clear_files_btn.setEnabled(not busy)
        self.actions_container.setEnabled(not busy)
        self.move_up_btn.setEnabled(not busy)
        self.move_down_btn.setEnabled(not busy)
        self.remove_btn.setEnabled(not busy)

    def _on_worker_progress(self, current: int, total: int, message: str) -> None:
        if total <= 0:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(min(current, total))
        self.status_label.setText(message)

    def _on_worker_finished(self, output_paths: list[str], summary: str) -> None:
        self._worker = None
        self._set_busy(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.status_label.setText(f"Done: {summary}")

        if output_paths:
            self._last_output_dir = Path(output_paths[0]).parent
            self.open_output_btn.setEnabled(True)

    def _on_worker_failed(self, error_msg: str) -> None:
        self._worker = None
        self._set_busy(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setText(f"Error: {error_msg}")
        show_error_dialog("ConvertKit — Conversion Failed", error_msg, parent=self)

    def _open_last_output_folder(self) -> None:
        if self._last_output_dir is None or not self._last_output_dir.exists():
            return
        if sys.platform == "win32":
            os.startfile(str(self._last_output_dir))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(self._last_output_dir)])
        else:
            subprocess.Popen(["xdg-open", str(self._last_output_dir)])

    def _menu_opt_out_marker(self) -> Path:
        return get_config_path().parent / ".menu_opt_out"

    def _ensure_context_menu_on_first_run(self) -> None:
        """Auto-register the File Explorer right-click menu on first launch of the .exe."""
        from convertkit.shell.install_menu import install_context_menu, is_context_menu_installed

        if self._menu_opt_out_marker().exists() or is_context_menu_installed():
            return
        try:
            count = install_context_menu()
            self.status_label.setText(
                f"Right-click menu added to File Explorer ({count} file types). "
                "On Windows 11, check 'Show more options'."
            )
        except Exception:
            pass

    def _install_context_menu(self) -> None:
        from convertkit.shell.install_menu import install_context_menu

        try:
            self._menu_opt_out_marker().unlink(missing_ok=True)
            count = install_context_menu()
            QMessageBox.information(
                self,
                "Context Menu Installed",
                f"Registered ConvertKit in Windows File Explorer for {count} file type(s).\n\n"
                "Note: On Windows 11, right-click a file and click 'Show more options' "
                "to see the ConvertKit submenu.",
            )
        except Exception as exc:
            show_error_dialog("Registration Failed", str(exc), parent=self)

    def _uninstall_context_menu(self) -> None:
        from convertkit.shell.install_menu import uninstall_context_menu

        try:
            uninstall_context_menu()
            marker = self._menu_opt_out_marker()
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.touch()
            QMessageBox.information(
                self,
                "Context Menu Removed",
                "Removed ConvertKit entries from the Windows File Explorer right-click menu.",
            )
        except Exception as exc:
            show_error_dialog("Removal Failed", str(exc), parent=self)

    def _check_for_updates(self) -> None:
        self.check_update_btn.setEnabled(False)
        self.status_label.setText("Checking for updates...")
        self._update_check_thread = _UpdateCheckThread(self)
        self._update_check_thread.found.connect(self._on_update_checked)
        self._update_check_thread.failed.connect(self._on_update_error)
        self._update_check_thread.start()

    def _on_update_checked(self, info: object) -> None:
        self.check_update_btn.setEnabled(True)
        if info is None:
            self.status_label.setText(f"ConvertKit v{__version__} is up to date.")
            QMessageBox.information(
                self,
                "Up to Date",
                f"You already have the latest version (v{__version__}).",
            )
            return

        assert isinstance(info, UpdateInfo)
        notes = f"\n\nWhat's new:\n{info.release_notes}" if info.release_notes else ""
        reply = QMessageBox.question(
            self,
            "Update Available",
            f"ConvertKit v{info.version} is available (you have v{__version__}).{notes}\n\n"
            "Download and install the update now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._start_update_download(info)

    def _start_update_download(self, info: UpdateInfo) -> None:
        self.check_update_btn.setEnabled(False)
        self.status_label.setText(f"Downloading ConvertKit v{info.version}...")
        self._update_dl_thread = _UpdateDownloadThread(info, self)
        self._update_dl_thread.progress.connect(self._on_update_progress)
        self._update_dl_thread.ready.connect(self._on_update_ready)
        self._update_dl_thread.failed.connect(self._on_update_error)
        self._update_dl_thread.start()

    def _on_update_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(int((downloaded / total) * 100))
        else:
            self.progress_bar.setRange(0, 0)

    def _on_update_ready(self, installer_path: str) -> None:
        try:
            launch_installer_and_upgrade(Path(installer_path))
            QApplication.quit()
        except Exception as exc:
            self._on_update_error(str(exc))

    def _on_update_error(self, message: str) -> None:
        self.check_update_btn.setEnabled(True)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.status_label.setText(message)
        show_error_dialog("ConvertKit — Update Error", message, parent=self)
