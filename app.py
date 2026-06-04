from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSplitter,
    QStatusBar,
    QToolBar,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from blf_player import ChannelInfo, list_default_logs, load_log_signals, scan_log_channels
from can_decoder import MultiDbcDecoder, discover_default_dbcs
from signal_store import DecodeStats, SignalInfo, SignalSeries, SignalStore


ROOT = Path(__file__).resolve().parent
ALL_CHANNELS = "__ALL_CHANNELS__"
A_COLOR = "#D55E00"
B_COLOR = "#0072B2"
PLAY_COLOR = "#222222"
PALETTE = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#000000"]


class LoadWorker(QObject):
    progress = Signal(str)
    finished = Signal(object, object)
    failed = Signal(str)

    def __init__(self, blf_path: Path, dbc_paths: list[Path], channel_filter_key: str | None):
        super().__init__()
        self.blf_path = blf_path
        self.dbc_paths = dbc_paths
        self.channel_filter_key = channel_filter_key

    @Slot()
    def run(self) -> None:
        try:
            self.progress.emit("Loading DBC files...")
            decoder = MultiDbcDecoder(self.dbc_paths)

            def on_progress(_count: int, message: str) -> None:
                self.progress.emit(message)

            store, stats = load_log_signals(
                self.blf_path,
                decoder,
                channel_filter_key=self.channel_filter_key,
                progress_callback=on_progress,
            )
            self.finished.emit(store, stats)
        except Exception as exc:
            self.failed.emit(str(exc))


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("CAN Log DBC Signal Viewer")
        self.resize(1420, 900)

        self.blf_path: Path | None = None
        self.default_dbc_paths: list[Path] = discover_default_dbcs(ROOT)
        self.channel_dbc_paths: dict[str, list[Path]] = {}
        self.channels: list[ChannelInfo] = []

        self.store: SignalStore | None = None
        self.stats: DecodeStats | None = None
        self.signal_by_key: dict[str, SignalInfo] = {}
        self.selected_keys: set[str] = set()
        self.curves: dict[str, pg.PlotDataItem] = {}
        self.plot_by_key: dict[str, pg.PlotWidget] = {}
        self.plot_widgets: list[pg.PlotWidget] = []
        self.play_cursors: list[pg.InfiniteLine] = []
        self.anchor_cursors: dict[str, list[pg.InfiniteLine]] = {"A": [], "B": []}
        self.anchor_markers: dict[str, pg.PlotDataItem | None] = {"A": None, "B": None}
        self.anchor_positions: dict[str, float | None] = {"A": None, "B": None}
        self.active_anchor_name: str | None = None
        self.syncing_cursors = False

        self.duration_s = 0.0
        self.current_time_s = 0.0
        self.play_started_at = 0.0
        self.play_started_time_s = 0.0

        self.thread: QThread | None = None
        self.worker: LoadWorker | None = None

        self._build_ui()
        self._load_defaults()

    def _build_ui(self) -> None:
        toolbar = QToolBar("Main")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        self.open_blf_button = QPushButton("Open Log")
        self.open_blf_button.clicked.connect(self.open_blf)
        toolbar.addWidget(self.open_blf_button)

        self.scan_channels_button = QPushButton("Scan Channels")
        self.scan_channels_button.clicked.connect(self.scan_channels)
        toolbar.addWidget(self.scan_channels_button)

        self.open_dbc_button = QPushButton("Load DBC")
        self.open_dbc_button.clicked.connect(self.open_dbcs)
        toolbar.addWidget(self.open_dbc_button)

        self.load_button = QPushButton("Decode")
        self.load_button.clicked.connect(self.load_selected_blf)
        toolbar.addWidget(self.load_button)

        self.export_button = QPushButton("Export CSV")
        self.export_button.clicked.connect(self.export_csv)
        self.export_button.setEnabled(False)
        toolbar.addWidget(self.export_button)

        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QVBoxLayout(central)

        top_row = QHBoxLayout()
        top_row.addWidget(QLabel("Log"))
        self.blf_combo = QComboBox()
        self.blf_combo.currentIndexChanged.connect(self._on_blf_combo_changed)
        top_row.addWidget(self.blf_combo, 2)
        top_row.addWidget(QLabel("Channel"))
        self.channel_combo = QComboBox()
        self.channel_combo.currentIndexChanged.connect(lambda _index: self.on_channel_changed())
        top_row.addWidget(self.channel_combo)
        self.dbc_label = QLabel("DBC: none")
        top_row.addWidget(self.dbc_label, 1)
        main_layout.addLayout(top_row)

        splitter = QSplitter(Qt.Horizontal)
        main_layout.addWidget(splitter, 1)

        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.addWidget(QLabel("Signals"))
        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("Search signal, message, DBC, channel, unit...")
        self.search_box.textChanged.connect(self.refresh_signal_list)
        left_layout.addWidget(self.search_box)
        self.signal_list = QTreeWidget()
        self.signal_list.setHeaderLabels(["Channel / Signal"])
        self.signal_list.itemChanged.connect(self.on_signal_item_changed)
        left_layout.addWidget(self.signal_list, 1)
        splitter.addWidget(left_panel)

        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)

        plot_controls = QHBoxLayout()
        plot_controls.addWidget(QLabel("Curve"))
        self.plot_mode_combo = QComboBox()
        self.plot_mode_combo.addItems(["Points + Lines", "Points Only", "Lines Only"])
        self.plot_mode_combo.currentTextChanged.connect(lambda _text: self.replot_selected())
        plot_controls.addWidget(self.plot_mode_combo)
        plot_controls.addWidget(QLabel("Y Mode"))
        self.y_mode_combo = QComboBox()
        self.y_mode_combo.addItems(["Shared Axis", "Stacked Axes"])
        self.y_mode_combo.currentTextChanged.connect(lambda _text: self.replot_selected())
        plot_controls.addWidget(self.y_mode_combo)
        plot_controls.addWidget(QLabel("A Signal"))
        self.anchor_a_combo = QComboBox()
        self.anchor_a_combo.setMinimumWidth(250)
        self.anchor_a_combo.currentIndexChanged.connect(lambda _index: self.on_anchor_signal_changed("A"))
        plot_controls.addWidget(self.anchor_a_combo, 1)
        self.set_a_button = QPushButton("Set A")
        self.set_a_button.clicked.connect(lambda: self.arm_anchor("A"))
        self.set_a_button.setEnabled(False)
        plot_controls.addWidget(self.set_a_button)
        plot_controls.addWidget(QLabel("B Signal"))
        self.anchor_b_combo = QComboBox()
        self.anchor_b_combo.setMinimumWidth(250)
        self.anchor_b_combo.currentIndexChanged.connect(lambda _index: self.on_anchor_signal_changed("B"))
        plot_controls.addWidget(self.anchor_b_combo, 1)
        self.set_b_button = QPushButton("Set B")
        self.set_b_button.clicked.connect(lambda: self.arm_anchor("B"))
        self.set_b_button.setEnabled(False)
        plot_controls.addWidget(self.set_b_button)
        right_layout.addLayout(plot_controls)

        self.plot_scroll = QScrollArea()
        self.plot_scroll.setWidgetResizable(True)
        self.plot_container = QWidget()
        self.plot_layout = QVBoxLayout(self.plot_container)
        self.plot_layout.setContentsMargins(0, 0, 0, 0)
        self.plot_layout.setSpacing(6)
        self.plot_scroll.setWidget(self.plot_container)
        right_layout.addWidget(self.plot_scroll, 1)

        playback = QHBoxLayout()
        self.play_button = QPushButton("Play")
        self.play_button.clicked.connect(self.toggle_playback)
        self.play_button.setEnabled(False)
        playback.addWidget(self.play_button)

        self.time_slider = QSlider(Qt.Horizontal)
        self.time_slider.setRange(0, 10000)
        self.time_slider.sliderMoved.connect(self.seek_slider)
        self.time_slider.setEnabled(False)
        playback.addWidget(self.time_slider, 1)

        self.time_label = QLabel("0.000 / 0.000 s")
        playback.addWidget(self.time_label)

        self.speed_combo = QComboBox()
        self.speed_combo.addItems(["0.5x", "1x", "2x", "5x"])
        self.speed_combo.setCurrentText("1x")
        playback.addWidget(self.speed_combo)

        self.value_label = QLabel("")
        playback.addWidget(self.value_label, 1)
        right_layout.addLayout(playback)

        self.anchor_readout = QLabel("A/B: select plotted signals, choose A/B Signal, click Set A or Set B, then click the plot.")
        self.anchor_readout.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.anchor_readout.setWordWrap(True)
        right_layout.addWidget(self.anchor_readout)

        splitter.addWidget(right_panel)
        splitter.setSizes([390, 1030])

        self.timer = QTimer(self)
        self.timer.setInterval(30)
        self.timer.timeout.connect(self.on_timer)

        self.setStatusBar(QStatusBar())
        self.replot_selected()

    def _load_defaults(self) -> None:
        blfs = list_default_logs(ROOT)
        self.blf_combo.clear()
        for path in blfs:
            self.blf_combo.addItem(path.name, str(path))
        if blfs:
            self.blf_path = blfs[0]
            self.scan_channels()
        else:
            self.populate_channel_combo([])
            self.statusBar().showMessage("No BLF/ASC files found in Log/")
        self.update_dbc_label()

    def _on_blf_combo_changed(self, index: int) -> None:
        value = self.blf_combo.itemData(index)
        self.blf_path = Path(value) if value else None
        self.channels = []
        self.populate_channel_combo([])
        self.clear_decoded_view()
        self.update_dbc_label()

    def open_blf(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open CAN Log",
            str(ROOT / "Log"),
            "CAN log files (*.blf *.BLF *.asc *.ASC);;BLF files (*.blf *.BLF);;ASC files (*.asc *.ASC)",
        )
        if not path:
            return
        path_obj = Path(path)
        self.blf_combo.addItem(path_obj.name, str(path_obj))
        self.blf_combo.setCurrentIndex(self.blf_combo.count() - 1)
        self.blf_path = path_obj
        self.scan_channels()

    def scan_channels(self) -> None:
        if self.blf_path is None:
            QMessageBox.warning(self, "Missing Log", "Select a BLF or ASC file first.")
            return
        try:
            self.statusBar().showMessage("Scanning log channels...")
            self.channels = scan_log_channels(self.blf_path)
        except Exception as exc:
            QMessageBox.critical(self, "Scan failed", str(exc))
            return
        self.populate_channel_combo(self.channels)
        self.statusBar().showMessage(
            f"Found channels: {', '.join(channel.label for channel in self.channels) or 'none'}"
        )

    def populate_channel_combo(self, channels: list[ChannelInfo]) -> None:
        current = self.channel_combo.currentData()
        self.channel_combo.blockSignals(True)
        self.channel_combo.clear()
        total_frames = sum(channel.frames for channel in channels)
        self.channel_combo.addItem(f"All Channels ({total_frames:,} frames)", ALL_CHANNELS)
        for channel in channels:
            self.channel_combo.addItem(f"{channel.label} ({channel.frames:,} frames)", channel.key)
            self.channel_dbc_paths.setdefault(channel.key, list(self.default_dbc_paths))
        if current:
            index = self.channel_combo.findData(current)
            if index >= 0:
                self.channel_combo.setCurrentIndex(index)
        self.channel_combo.blockSignals(False)
        self.update_dbc_label()

    def current_channel_key(self) -> str:
        value = self.channel_combo.currentData()
        return value or ALL_CHANNELS

    def current_channel_filter_key(self) -> str | None:
        key = self.current_channel_key()
        return None if key == ALL_CHANNELS else key

    def current_channel_label(self) -> str:
        key = self.current_channel_key()
        if key == ALL_CHANNELS:
            return "All Channels"
        for channel in self.channels:
            if channel.key == key:
                return channel.label
        return key

    def current_dbcs(self) -> list[Path]:
        key = self.current_channel_key()
        if key == ALL_CHANNELS:
            return self.default_dbc_paths
        return self.channel_dbc_paths.get(key) or self.default_dbc_paths

    def update_dbc_label(self) -> None:
        names = ", ".join(path.name for path in self.current_dbcs()) or "none"
        self.dbc_label.setText(f"{self.current_channel_label()} DBC: {names}")

    def on_channel_changed(self) -> None:
        self.clear_decoded_view()
        self.update_dbc_label()

    def open_dbcs(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Load DBC", str(ROOT / "DBC"), "DBC files (*.dbc *.DBC)")
        if not paths:
            return
        selected = [Path(path) for path in paths]
        key = self.current_channel_key()
        if key == ALL_CHANNELS:
            self.default_dbc_paths = selected
        else:
            self.channel_dbc_paths[key] = selected
        self.clear_decoded_view()
        self.update_dbc_label()
        self.statusBar().showMessage(f"DBC changed for {self.current_channel_label()}. Select Decode to reload.")

    def clear_decoded_view(self) -> None:
        self.store = None
        self.stats = None
        self.signal_by_key.clear()
        self.selected_keys.clear()
        self.curves.clear()
        self.plot_by_key.clear()
        self.anchor_positions = {"A": None, "B": None}
        self.signal_list.clear()
        self.refresh_anchor_combos()
        self.duration_s = 0.0
        self.current_time_s = 0.0
        self.update_time_label()
        if hasattr(self, "plot_layout"):
            self.replot_selected()
        if hasattr(self, "export_button"):
            self.export_button.setEnabled(False)
            self.play_button.setEnabled(False)
            self.time_slider.setEnabled(False)

    def load_selected_blf(self) -> None:
        if self.blf_path is None:
            QMessageBox.warning(self, "Missing Log", "Select a BLF or ASC file first.")
            return
        dbc_paths = self.current_dbcs()
        if not dbc_paths:
            QMessageBox.warning(self, "Missing DBC", "Load at least one DBC file first.")
            return

        self._set_loading(True)
        self.thread = QThread()
        self.worker = LoadWorker(self.blf_path, dbc_paths, self.current_channel_filter_key())
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.statusBar().showMessage)
        self.worker.finished.connect(self.on_load_finished)
        self.worker.failed.connect(self.on_load_failed)
        self.worker.finished.connect(self.thread.quit)
        self.worker.failed.connect(self.thread.quit)
        self.thread.finished.connect(self.thread.deleteLater)
        self.thread.start()

    @Slot(object, object)
    def on_load_finished(self, store: SignalStore, stats: DecodeStats) -> None:
        self.store = store
        self.stats = stats
        self.signal_by_key = {info.key: info for info in store.signals}
        self.selected_keys.clear()
        self.curves.clear()
        self.plot_by_key.clear()
        self.anchor_positions = {"A": None, "B": None}
        self.duration_s = stats.duration_s
        self.current_time_s = 0.0
        self.refresh_signal_list()
        self.refresh_anchor_combos()
        self.replot_selected()
        self._set_loading(False)
        self.play_button.setEnabled(True)
        self.time_slider.setEnabled(True)
        self.export_button.setEnabled(True)
        self.update_anchor_buttons()
        self.update_time_label()

        if not store.signals:
            QMessageBox.information(
                self,
                "No decoded signals",
                "No signals were decoded for the selected mode and DBC configuration.\n\n"
                f"Mode: {self.current_channel_label()}\n"
                f"DBC: {', '.join(path.name for path in self.current_dbcs()) or 'none'}\n"
                f"Log frames: {stats.raw_frames:,}\n"
                f"Frames sent to decoder: {stats.selected_channel_frames:,}\n"
                f"Decoded frames: {stats.decoded_frames:,}\n"
                f"Decoded values: {stats.decoded_values:,}\n\n"
                "Use All Channels + both DBC files first to verify the baseline, then narrow to one channel.",
            )

        self.statusBar().showMessage(
            f"mode={self.current_channel_label()}; log frames={stats.raw_frames:,}; "
            f"decoder frames={stats.selected_channel_frames:,}; decoded frames={stats.decoded_frames:,}; "
            f"values={stats.decoded_values:,}"
        )

    @Slot(str)
    def on_load_failed(self, message: str) -> None:
        self._set_loading(False)
        QMessageBox.critical(self, "Load failed", message)
        self.statusBar().showMessage("Load failed")

    def _set_loading(self, loading: bool) -> None:
        self.open_blf_button.setEnabled(not loading)
        self.scan_channels_button.setEnabled(not loading)
        self.open_dbc_button.setEnabled(not loading)
        self.load_button.setEnabled(not loading)
        self.play_button.setEnabled((not loading) and self.store is not None)
        if loading:
            self.timer.stop()
            self.play_button.setText("Play")
            self.statusBar().showMessage("Loading...")

    def clear_plot_widgets(self) -> None:
        while self.plot_layout.count():
            item = self.plot_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.curves.clear()
        self.plot_by_key.clear()
        self.plot_widgets.clear()
        self.play_cursors.clear()
        self.anchor_cursors = {"A": [], "B": []}
        self.anchor_markers = {"A": None, "B": None}

    def make_plot(self, title: str = "") -> pg.PlotWidget:
        plot = pg.PlotWidget()
        plot.setBackground("w")
        plot.showGrid(x=True, y=True, alpha=0.25)
        plot.setLabel("bottom", "Time", units="s")
        plot.setLabel("left", title or "Value")
        plot.setDownsampling(mode="peak")
        plot.setClipToView(True)
        plot.addLegend(offset=(10, 10))
        play_cursor = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen(PLAY_COLOR, width=1))
        cursor_a = pg.InfiniteLine(angle=90, movable=True, pen=pg.mkPen(A_COLOR, width=2))
        cursor_b = pg.InfiniteLine(angle=90, movable=True, pen=pg.mkPen(B_COLOR, width=2))
        cursor_a.setVisible(self.anchor_positions["A"] is not None)
        cursor_b.setVisible(self.anchor_positions["B"] is not None)
        if self.anchor_positions["A"] is not None:
            cursor_a.setValue(self.anchor_positions["A"])
        if self.anchor_positions["B"] is not None:
            cursor_b.setValue(self.anchor_positions["B"])
        play_cursor.setValue(self.current_time_s)
        cursor_a.sigPositionChanged.connect(lambda line: self.on_cursor_line_moved("A", line))
        cursor_b.sigPositionChanged.connect(lambda line: self.on_cursor_line_moved("B", line))
        plot.addItem(play_cursor)
        plot.addItem(cursor_a)
        plot.addItem(cursor_b)
        plot.scene().sigMouseClicked.connect(lambda event, plot=plot: self.on_plot_clicked(event, plot))
        plot.scene().sigMouseMoved.connect(lambda pos, plot=plot: self.on_mouse_moved(pos, plot))
        self.play_cursors.append(play_cursor)
        self.anchor_cursors["A"].append(cursor_a)
        self.anchor_cursors["B"].append(cursor_b)
        self.plot_widgets.append(plot)
        return plot

    def refresh_signal_list(self) -> None:
        self.signal_list.blockSignals(True)
        self.signal_list.clear()

        if not self.store:
            self.signal_list.blockSignals(False)
            return

        query = self.search_box.text().strip().lower()
        groups: dict[str, list[tuple[SignalInfo, int]]] = {}
        for info in self.store.signals:
            series = self.store.get(info.key)
            sample_count = len(series.times) if series else 0
            if sample_count == 0:
                continue
            display_name = info.display_name
            haystack = f"{info.channel} {display_name} 0x{info.frame_id:X}".lower()
            if query and query not in haystack:
                continue
            groups.setdefault(info.channel, []).append((info, sample_count))

        for channel in sorted(groups):
            entries = sorted(groups[channel], key=lambda item: item[0].display_name.lower())
            parent = QTreeWidgetItem([f"{channel} ({len(entries)} signals)"])
            parent.setData(0, Qt.UserRole, ("channel", None))
            parent.setFlags(
                Qt.ItemIsEnabled
                | Qt.ItemIsSelectable
                | Qt.ItemIsUserCheckable
            )

            checked_count = 0
            for info, sample_count in entries:
                child = QTreeWidgetItem([f"{info.display_name}  samples={sample_count}"])
                child.setData(0, Qt.UserRole, ("signal", info.key))
                child.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                state = Qt.Checked if info.key in self.selected_keys else Qt.Unchecked
                child.setCheckState(0, state)
                if state == Qt.Checked:
                    checked_count += 1
                parent.addChild(child)

            if checked_count == len(entries):
                parent.setCheckState(0, Qt.Checked)
            elif checked_count:
                parent.setCheckState(0, Qt.PartiallyChecked)
            else:
                parent.setCheckState(0, Qt.Unchecked)
            self.signal_list.addTopLevelItem(parent)
            parent.setExpanded(True)

        self.signal_list.resizeColumnToContents(0)

        self.signal_list.blockSignals(False)

    def display_name_for_series(self, info: SignalInfo, show_channel: bool | None = None) -> str:
        if show_channel is None:
            show_channel = self.current_channel_key() == ALL_CHANNELS
        return f"{info.channel} / {info.display_name}" if show_channel else info.display_name

    def on_signal_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if column != 0:
            return
        item_data = item.data(0, Qt.UserRole)
        item_type, key = item_data if isinstance(item_data, tuple) else (None, None)
        if item_type == "channel":
            self.set_channel_children_checked(item, item.checkState(0) == Qt.Checked)
        elif item_type == "signal":
            self.set_signal_checked(key, item.checkState(0) == Qt.Checked)
            self.refresh_parent_check_state(item.parent())
        self.replot_selected()
        self.refresh_anchor_combos()
        self.update_anchor_buttons()

    def set_channel_children_checked(self, parent: QTreeWidgetItem, checked: bool) -> None:
        self.signal_list.blockSignals(True)
        try:
            for index in range(parent.childCount()):
                child = parent.child(index)
                child_data = child.data(0, Qt.UserRole)
                _item_type, key = child_data if isinstance(child_data, tuple) else (None, None)
                child.setCheckState(0, Qt.Checked if checked else Qt.Unchecked)
                self.set_signal_checked(key, checked)
            parent.setCheckState(0, Qt.Checked if checked else Qt.Unchecked)
        finally:
            self.signal_list.blockSignals(False)

    def set_signal_checked(self, key: str | None, checked: bool) -> None:
        if not key:
            return
        if checked:
            self.selected_keys.add(key)
        else:
            self.selected_keys.discard(key)
            for name in ("A", "B"):
                if self.anchor_key(name) == key:
                    self.anchor_positions[name] = None

    def refresh_parent_check_state(self, parent: QTreeWidgetItem | None) -> None:
        if parent is None:
            return
        checked_count = 0
        for index in range(parent.childCount()):
            if parent.child(index).checkState(0) == Qt.Checked:
                checked_count += 1
        if checked_count == parent.childCount():
            state = Qt.Checked
        elif checked_count:
            state = Qt.PartiallyChecked
        else:
            state = Qt.Unchecked
        self.signal_list.blockSignals(True)
        try:
            parent.setCheckState(0, state)
        finally:
            self.signal_list.blockSignals(False)

    def refresh_anchor_combos(self) -> None:
        if not hasattr(self, "anchor_a_combo"):
            return
        current = {"A": self.anchor_a_combo.currentData(), "B": self.anchor_b_combo.currentData()}
        for name, combo in (("A", self.anchor_a_combo), ("B", self.anchor_b_combo)):
            combo.blockSignals(True)
            combo.clear()
            if self.store:
                for key in sorted(self.selected_keys):
                    series = self.store.get(key)
                    if series and series.times:
                        combo.addItem(self.display_name_for_series(series.info), key)
            wanted = current[name]
            if wanted not in self.selected_keys:
                wanted = next(iter(sorted(self.selected_keys)), None)
            if wanted:
                index = combo.findData(wanted)
                if index >= 0:
                    combo.setCurrentIndex(index)
            combo.blockSignals(False)
        self.update_anchor_buttons()
        self.update_anchor_markers()
        self.update_anchor_readout()

    def update_anchor_buttons(self) -> None:
        if not hasattr(self, "anchor_a_combo"):
            return
        self.set_a_button.setEnabled(self.anchor_a_combo.count() > 0)
        self.set_b_button.setEnabled(self.anchor_b_combo.count() > 0)

    def anchor_combo(self, name: str) -> QComboBox:
        return self.anchor_a_combo if name == "A" else self.anchor_b_combo

    def anchor_key(self, name: str) -> str | None:
        return self.anchor_combo(name).currentData() if hasattr(self, "anchor_a_combo") else None

    def on_anchor_signal_changed(self, name: str) -> None:
        if self.anchor_positions[name] is not None:
            self.update_anchor_markers()
            self.update_anchor_readout()

    def replot_selected(self) -> None:
        self.clear_plot_widgets()
        if not self.store:
            plot = self.make_plot()
            self.plot_layout.addWidget(plot, 1)
            self.anchor_readout.setText("A/B: decode and select signals first.")
            return

        selected = [key for key in sorted(self.selected_keys) if self.store.has_data(key)]
        if self.y_mode_combo.currentText() == "Stacked Axes" and selected:
            self.replot_stacked(selected)
        else:
            self.replot_shared(selected)
        self.update_anchor_markers()
        self.update_anchor_readout()
        self.show_plot_status()

    def replot_shared(self, selected: list[str]) -> None:
        plot = self.make_plot()
        self.plot_layout.addWidget(plot, 1)
        for offset, key in enumerate(selected):
            series = self.store.get(key)
            if not series:
                continue
            curve = self.add_curve(plot, series, PALETTE[offset % len(PALETTE)])
            self.curves[key] = curve
            self.plot_by_key[key] = plot
        if self.curves:
            plot.autoRange()

    def replot_stacked(self, selected: list[str]) -> None:
        first_plot: pg.PlotWidget | None = None
        for offset, key in enumerate(selected):
            series = self.store.get(key)
            if not series:
                continue
            title = self.display_name_for_series(series.info)
            plot = self.make_plot(title)
            plot.setMinimumHeight(190)
            if first_plot is not None:
                plot.setXLink(first_plot)
            else:
                first_plot = plot
            self.plot_layout.addWidget(plot)
            curve = self.add_curve(plot, series, PALETTE[offset % len(PALETTE)], name=series.info.signal_name)
            self.curves[key] = curve
            self.plot_by_key[key] = plot
            plot.autoRange()

    def add_curve(self, plot: pg.PlotWidget, series: SignalSeries, color: str, name: str | None = None) -> pg.PlotDataItem:
        x = np.asarray(series.times, dtype=float)
        y = np.asarray(series.values, dtype=float)
        pen, symbol = self.plot_style(color)
        return plot.plot(
            x,
            y,
            pen=pen,
            symbol=symbol,
            symbolSize=5,
            symbolBrush=color,
            symbolPen=pg.mkPen("#FFFFFF", width=0.5) if symbol else None,
            name=name or series.info.display_name,
        )

    def plot_style(self, color: str):
        mode = self.plot_mode_combo.currentText()
        if mode == "Points Only":
            return None, "o"
        if mode == "Lines Only":
            return pg.mkPen(color, width=2), None
        return pg.mkPen(color, width=1.5), "o"

    def show_plot_status(self) -> None:
        if not hasattr(self, "statusBar"):
            return
        a_state = "A set" if self.anchor_positions["A"] is not None else "A unset"
        b_state = "B set" if self.anchor_positions["B"] is not None else "B unset"
        self.statusBar().showMessage(
            f"{self.y_mode_combo.currentText()}; {self.plot_mode_combo.currentText()}; "
            f"selected={len(self.selected_keys)}; plotted={len(self.curves)}; {a_state}; {b_state}"
        )

    def arm_anchor(self, name: str) -> None:
        if self.anchor_combo(name).count() == 0:
            QMessageBox.information(self, "No anchor signal", "Select and plot at least one signal with samples.")
            return
        self.active_anchor_name = name
        self.statusBar().showMessage(f"Click the plot to place cursor {name}")

    def on_plot_clicked(self, event, plot: pg.PlotWidget) -> None:
        if self.active_anchor_name is None or not plot.sceneBoundingRect().contains(event.scenePos()):
            return
        point = plot.plotItem.vb.mapSceneToView(event.scenePos())
        self.place_anchor(self.active_anchor_name, point.x())
        self.active_anchor_name = None

    def place_anchor(self, name: str, requested_time_s: float) -> None:
        key = self.anchor_key(name)
        series = self.store.get(key) if self.store and key else None
        if not series or not series.times:
            return
        index = nearest_index(series.times, requested_time_s)
        snapped_time = series.times[index]
        self.anchor_positions[name] = snapped_time
        self.set_anchor_cursor_values(name, snapped_time)
        self.update_anchor_markers()
        self.update_anchor_readout()
        self.show_plot_status()

    def set_anchor_cursor_values(self, name: str, time_s: float) -> None:
        self.syncing_cursors = True
        try:
            for line in self.anchor_cursors[name]:
                line.setVisible(True)
                line.setValue(time_s)
        finally:
            self.syncing_cursors = False

    def on_cursor_line_moved(self, name: str, line: pg.InfiniteLine) -> None:
        if self.syncing_cursors or not line.isVisible():
            return
        self.place_anchor(name, float(line.value()))

    def anchor_snapshot(self, name: str) -> tuple[SignalSeries, int] | None:
        key = self.anchor_key(name)
        series = self.store.get(key) if self.store and key else None
        if not series or not series.times or self.anchor_positions[name] is None:
            return None
        index = nearest_index(series.times, self.anchor_positions[name])
        return series, index

    def update_anchor_markers(self) -> None:
        for name in ("A", "B"):
            marker = self.anchor_markers.get(name)
            if marker is not None:
                try:
                    marker.getViewBox().removeItem(marker)
                except Exception:
                    pass
                self.anchor_markers[name] = None
            snapshot = self.anchor_snapshot(name)
            if not snapshot:
                for line in self.anchor_cursors[name]:
                    line.setVisible(False)
                continue
            series, index = snapshot
            time_s = series.times[index]
            value = series.values[index]
            self.anchor_positions[name] = time_s
            self.set_anchor_cursor_values(name, time_s)
            plot = self.plot_by_key.get(series.info.key)
            if plot is None and self.plot_widgets:
                plot = self.plot_widgets[0]
            if plot is None:
                continue
            color = A_COLOR if name == "A" else B_COLOR
            marker = plot.plot(
                [time_s],
                [value],
                pen=None,
                symbol="o",
                symbolSize=13,
                symbolBrush=None,
                symbolPen=pg.mkPen(color, width=3),
                name=f"{name} snap",
            )
            self.anchor_markers[name] = marker

    def update_anchor_readout(self, *_args) -> None:
        if not hasattr(self, "anchor_readout"):
            return
        a = self.anchor_snapshot("A")
        b = self.anchor_snapshot("B")
        lines = []
        if a:
            lines.append(format_anchor("A", a[0], a[1]))
        if b:
            lines.append(format_anchor("B", b[0], b[1]))
        if a and b:
            a_series, a_index = a
            b_series, b_index = b
            dt = b_series.times[b_index] - a_series.times[a_index]
            delta_text = f"Delta: dt={dt:.6f}s"
            if a_series.info.key == b_series.info.key:
                dv = b_series.values[b_index] - a_series.values[a_index]
                delta_text += f", d(decoded)={dv:.6g}{a_series.info.unit}"
            lines.append(delta_text)
        if not lines:
            lines.append("A/B: choose A Signal and B Signal independently, then Set A/B and click the plot.")
        self.anchor_readout.setText("    ".join(lines))

    def toggle_playback(self) -> None:
        if self.timer.isActive():
            self.timer.stop()
            self.play_button.setText("Play")
            return
        self.play_started_at = time.monotonic()
        self.play_started_time_s = self.current_time_s
        self.timer.start()
        self.play_button.setText("Pause")

    def on_timer(self) -> None:
        speed = self.current_speed()
        elapsed = time.monotonic() - self.play_started_at
        self.set_current_time(self.play_started_time_s + elapsed * speed)
        if self.current_time_s >= self.duration_s:
            self.timer.stop()
            self.play_button.setText("Play")

    def current_speed(self) -> float:
        text = self.speed_combo.currentText().replace("x", "")
        try:
            return float(text)
        except ValueError:
            return 1.0

    def seek_slider(self, value: int) -> None:
        if self.duration_s <= 0:
            return
        self.set_current_time(self.duration_s * value / 10000.0)
        if self.timer.isActive():
            self.play_started_at = time.monotonic()
            self.play_started_time_s = self.current_time_s

    def set_current_time(self, value: float) -> None:
        self.current_time_s = min(max(0.0, value), self.duration_s)
        for cursor in self.play_cursors:
            cursor.setValue(self.current_time_s)
        if self.duration_s > 0:
            self.time_slider.blockSignals(True)
            self.time_slider.setValue(round(self.current_time_s / self.duration_s * 10000))
            self.time_slider.blockSignals(False)
        self.update_time_label()

    def update_time_label(self) -> None:
        if hasattr(self, "time_label"):
            self.time_label.setText(f"{self.current_time_s:.3f} / {self.duration_s:.3f} s")

    def on_mouse_moved(self, position, plot: pg.PlotWidget) -> None:
        if not self.store or not plot.sceneBoundingRect().contains(position):
            return
        mouse_point = plot.plotItem.vb.mapSceneToView(position)
        time_s = mouse_point.x()
        values = []
        for key, curve_plot in self.plot_by_key.items():
            if curve_plot is not plot and self.y_mode_combo.currentText() == "Stacked Axes":
                continue
            series = self.store.get(key)
            if not series or not series.times:
                continue
            idx = nearest_index(series.times, time_s)
            info = series.info
            unit = info.unit or ""
            values.append(f"{info.signal_name}={series.values[idx]:.3f}{unit}")
        self.value_label.setText("; ".join(values[:3]))

    def export_csv(self) -> None:
        if not self.store:
            return
        keys = sorted(self.selected_keys)
        if not keys:
            QMessageBox.information(self, "No signals", "Select at least one signal to export.")
            return
        keys_with_data = [key for key in keys if self.store.has_data(key)]
        if not keys_with_data:
            QMessageBox.information(self, "No data", "Selected signals have no decoded samples in this log.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV", str(ROOT / "signals.csv"), "CSV files (*.csv)")
        if not path:
            return
        self.store.export_csv(keys_with_data, path)
        self.statusBar().showMessage(f"Exported {Path(path).name}")


def nearest_index(times: list[float], target: float) -> int:
    index = int(np.searchsorted(times, target))
    if index <= 0:
        return 0
    if index >= len(times):
        return len(times) - 1
    before = index - 1
    after = index
    return before if abs(times[before] - target) <= abs(times[after] - target) else after


def format_anchor(name: str, series: SignalSeries, index: int) -> str:
    info = series.info
    unit = info.unit or ""
    raw = series.raw_values[index] if index < len(series.raw_values) else ""
    frame_hex = series.frame_hex_values[index] if index < len(series.frame_hex_values) else ""
    return (
        f"{name}: #{index}, {info.channel} / {info.signal_name}, "
        f"t={series.times[index]:.6f}s, decoded={series.values[index]:.6g}{unit}, "
        f"raw={format_raw_value(raw)}, frame_hex={frame_hex}"
    )


def format_raw_value(raw: object) -> str:
    if isinstance(raw, bool):
        return f"{int(raw)} (0x{int(raw):X})"
    if isinstance(raw, int):
        return f"{raw} (0x{raw:X})"
    return str(raw)


def main() -> int:
    pg.setConfigOptions(antialias=True)
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
