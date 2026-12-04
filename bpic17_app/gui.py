"""PySide6 Desktop GUI for Interactive Process Mining Exploration."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from functools import partial
from html import escape
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Set

import matplotlib
matplotlib.use("QtAgg")
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
import numpy as np
import pandas as pd

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QRect,
    QSettings,
    QSignalBlocker,
    QSize,
    QSortFilterProxyModel,
    QTimer,
    Qt,
    QThread,
    Signal,
    Slot,
)
from PySide6.QtGui import QAction, QCloseEvent, QColor, QFontMetrics, QKeySequence, QResizeEvent, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLayoutItem,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from bpic17_app.analyzer import (
    AnalysisBundle,
    analyze_fast_slow,
    build_overall_summary_rows,
    filter_by_activity_rule,
    filter_rework_and_resource,
    filter_sequence_relation,
    get_case_trace,
    get_environment_info,
    run_full_analysis,
)
from bpic17_app.discovery import DiscoveryResult, discover_process_model
from bpic17_app.exporting import export_dataframe_csv, export_summary_rows
from bpic17_app.graph_view import ProcessGraphView, save_png_image


from bpic17_app.theme import DARK, LIGHT, icon, palette, stylesheet, ui_font


PAGES = (
    ("Log Overview", "Review log quality, activity frequency, and case durations.", "overview"),
    ("Activity & Endpoint Filter", "Compare cases by activity and by the start or end of a trace.", "filter"),
    ("Rework & Resource Filter", "Find repeated work and inspect the events and resources behind it.", "rework"),
    ("Sequence & Follower Filter", "Check event ordering and inspect the matching witness pairs.", "sequence"),
    ("Duration & Activity Prevalence", "Compare case durations and activity prevalence across the split.", "duration"),
    ("Case Explorer", "Select a case to inspect its chronological event trace.", "cases"),
    ("Process Discovery & DFG", "Discover a model and inspect its nodes, edges, and relations.", "graph"),
)


DEFAULT_HIGHLIGHT_ACTIVITIES = {
    "O_Accepted",
    "O_Refused",
    "O_Cancelled",
    "W_Assess Potential Fraud",
    "W_Assess potential fraud",
}

DISCOVERY_KPI_TITLES = ("CASES COVERED", "ELEMENTS", "EDGES / TRANSITIONS", "METRIC")
TABLE_HEADERS = {
    "case_id": "Case ID",
    "event_count": "Events",
    "case_count": "Cases",
    "case_pct": "Case coverage (%)",
    "duration_days": "Duration (days)",
    "mean_cycle_time_days": "Mean cycle time (days)",
    "median_cycle_time_days": "Median cycle time (days)",
    "concept:name": "Activity",
    "org:resource": "Resource",
    "lifecycle:transition": "Lifecycle",
    "timestamp": "Timestamp (UTC)",
    "time:timestamp": "Timestamp (UTC)",
    "EventID": "Event ID",
    "OfferID": "Offer ID",
    "EventOrigin": "Event origin",
}


class PandasTableModel(QAbstractTableModel):
    """Virtualized table model backed by a pandas DataFrame."""

    def __init__(
        self,
        df: Optional[pd.DataFrame] = None,
        highlight_activities: Optional[Set[str]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._df = df if df is not None else pd.DataFrame()
        self._highlight = highlight_activities or set()

    def set_dataframe(
        self,
        df: pd.DataFrame,
        highlight_activities: Optional[Set[str]] = None,
    ) -> None:
        self.beginResetModel()
        self._df = df.reset_index(drop=True) if df is not None else pd.DataFrame()
        if highlight_activities is not None:
            self._highlight = highlight_activities
        self.endResetModel()

    def dataframe(self) -> pd.DataFrame:
        return self._df

    def set_highlight_activities(self, activities: Set[str]) -> None:
        if activities == self._highlight:
            return
        self._highlight = activities
        if self.rowCount() and self.columnCount():
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(self.rowCount() - 1, self.columnCount() - 1),
                [Qt.BackgroundRole],
            )

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._df)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._df.columns)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid():
            return None
        row, col = index.row(), index.column()
        if role in (Qt.DisplayRole, Qt.EditRole, Qt.TextAlignmentRole):
            val = self._df.iat[row, col]

        if role == Qt.TextAlignmentRole and isinstance(val, (int, float, np.number)):
            return Qt.AlignRight | Qt.AlignVCenter

        if role == Qt.DisplayRole:
            if pd.isna(val):
                return ""
            if isinstance(val, (float, np.floating)):
                return f"{float(val):,.2f}"
            if isinstance(val, (int, np.integer)):
                return f"{int(val):,}"
            return str(val)

        if role == Qt.EditRole:
            if pd.isna(val):
                return ""
            if isinstance(val, (float, np.floating)):
                return float(val)
            if isinstance(val, (int, np.integer)):
                return int(val)
            return str(val)

        if role == Qt.BackgroundRole and self._highlight:
            if "activity" in self._df.columns:
                act_val = str(self._df.iat[row, self._df.columns.get_loc("activity")])
                if act_val in self._highlight:
                    light = getattr(self, "light_theme", False)
                    if act_val == "O_Accepted":
                        return QColor("#D1FAE5" if light else "#064E3B")
                    if act_val in ("O_Cancelled", "O_Refused"):
                        return QColor("#FEE2E2" if light else "#7F1D1D")
                    if "fraud" in act_val.lower():
                        return QColor("#FEF3C7" if light else "#78350F")
                    return QColor((LIGHT if light else DARK)["selected"])
        return None

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.DisplayRole,
    ) -> Any:
        if orientation == Qt.Horizontal and section < len(self._df.columns):
            key = str(self._df.columns[section])
            if role == Qt.ToolTipRole:
                return key
            if role == Qt.DisplayRole:
                return TABLE_HEADERS.get(key, key.replace("_", " ").capitalize())
        if orientation == Qt.Vertical and role == Qt.DisplayRole:
            return str(section + 1)
        return None


class AnalysisInterrupted(Exception):
    """Stop at a progress boundary after Qt requests interruption."""


class AnalysisWorker(QThread):
    """Parse and summarize an XES log away from the GUI thread."""

    progress = Signal(str, int)

    def __init__(self, file_path: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.file_path = file_path
        self.bundle: Optional[AnalysisBundle] = None
        self.error: Optional[str] = None

    def run(self) -> None:
        try:
            self.bundle = run_full_analysis(
                self.file_path,
                progress_cb=self._report_progress,
            )
        except AnalysisInterrupted:
            return
        except Exception as exc:
            self.error = str(exc)

    def _report_progress(self, message: str, percent: int) -> None:
        if self.isInterruptionRequested():
            raise AnalysisInterrupted()
        self.progress.emit(message, percent)


class DiscoveryParameters(NamedTuple):
    algorithm: str
    lifecycle: str
    top_k_variants: int
    min_edge_freq: int
    dependency_threshold: float
    noise_threshold: float


@dataclass(frozen=True)
class DiscoveryRequest:
    dataset_generation: int
    request_id: int
    file_path: str
    parameters: DiscoveryParameters


class DiscoveryWorker(QThread):
    """Run PM4Py discovery and graph layout away from the GUI thread."""

    def __init__(
        self,
        df: pd.DataFrame,
        request: DiscoveryRequest,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._df: Optional[pd.DataFrame] = df
        self.request = request
        self.result: Optional[DiscoveryResult] = None
        self.error: Optional[str] = None

    def run(self) -> None:
        try:
            if self.isInterruptionRequested():
                return
            assert self._df is not None
            result = discover_process_model(self._df, *self.request.parameters)
            if not self.isInterruptionRequested():
                self.result = result
        except Exception as exc:
            self.error = str(exc)
        finally:
            self._df = None


@dataclass(frozen=True)
class FilterRequest:
    dataset_generation: int
    tab: str
    parameters: tuple[Any, ...]
    compute: Callable[..., Dict[str, Any]]


@dataclass
class ViewSettings:
    combo_text: tuple[str, ...]
    spin_values: tuple[int | float, ...]
    exclude_empty_resources: bool
    searches: tuple[str, ...]
    selected_case: Optional[str]
    applied_filters: Dict[str, tuple[Any, ...]]
    discovery: Optional[DiscoveryParameters]


class FilterWorker(QThread):
    """Compute one filter against the active dataset snapshot."""

    def __init__(
        self, bundle: AnalysisBundle, request: FilterRequest, parent: QWidget
    ) -> None:
        super().__init__(parent)
        self.request = request
        self.frames: Optional[tuple[pd.DataFrame, pd.DataFrame]] = (bundle.df, bundle.case_stats)
        self.result: Optional[Dict[str, Any]] = None
        self.error: Optional[str] = None

    def run(self) -> None:
        try:
            if self.isInterruptionRequested():
                return
            assert self.frames is not None
            result = self.request.compute(*self.frames, *self.request.parameters)
            if not self.isInterruptionRequested():
                self.result = result
        except Exception as exc:
            self.error = str(exc)
        finally:
            self.frames = None


class ExportWorker(QThread):
    """Write a captured export without accessing a widget or table model."""

    def __init__(
        self, destination: str, save: Callable[[], Path | None], parent: QWidget
    ) -> None:
        super().__init__(parent)
        self.destination = destination
        self._save: Optional[Callable[[], Path | None]] = save
        self.companion: Optional[Path] = None
        self.error: Optional[str] = None

    def run(self) -> None:
        try:
            assert self._save is not None
            self.companion = self._save()
        except Exception as exc:
            self.error = str(exc)
        finally:
            self._save = None


class WrappingLayout(QLayout):
    """Arrange controls left to right, wrapping whole controls when space runs out."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._items: List[QLayoutItem] = []
        self.setSpacing(8)

    def addItem(self, item: QLayoutItem) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> Optional[QLayoutItem]:
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> Optional[QLayoutItem]:
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Horizontal

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(QRect(0, 0, width, 0), False)

    def minimumSize(self) -> QSize:
        minimum = QSize(0, 0)
        for item in self._items:
            if not item.isEmpty():
                minimum = minimum.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return minimum + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def sizeHint(self) -> QSize:
        return self.minimumSize()

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._arrange(rect, True)

    def _arrange(self, rect: QRect, apply: bool) -> int:
        margins = self.contentsMargins()
        start_x = rect.x() + margins.left()
        limit = max(start_x, rect.x() + rect.width() - margins.right())
        x, y, row_height = start_x, rect.y() + margins.top(), 0
        for item in self._items:
            if item.isEmpty():
                continue
            width = min(item.sizeHint().width(), limit - start_x)
            height = item.heightForWidth(width) if item.hasHeightForWidth() else item.sizeHint().height()
            if x > start_x and x + width > limit:
                x, y, row_height = start_x, y + row_height + self.spacing(), 0
            if apply:
                item.setGeometry(QRect(x, y, width, height))
            x += width + self.spacing()
            row_height = max(row_height, height)
        return y + row_height + margins.bottom() - rect.y()


def _add_labeled_control(layout: QLayout, text: str, control: QWidget) -> QWidget:
    group = QWidget()
    row = QHBoxLayout(group)
    row.setContentsMargins(0, 0, 0, 0)
    label = QLabel(text)
    label.setStyleSheet("font-weight: 600")
    label.setBuddy(control)
    control.setAccessibleName(text.replace("&", "").rstrip(":"))
    if isinstance(control, QComboBox):
        control.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        control.setMinimumContentsLength(18)
        control.setToolTip(control.currentText())
        control.currentTextChanged.connect(control.setToolTip)
    row.addWidget(label)
    row.addWidget(control)
    layout.addWidget(group)
    return group


class KpiCard(QFrame):
    """Compact metric card displaying title, primary value, and subtitle."""

    def __init__(
        self,
        title: str,
        value: str = "-",
        subtitle: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self.setMinimumWidth(130)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(2)

        self.title_lbl = QLabel(title.title() if title.isupper() else title)
        self.title_lbl.setObjectName("CardTitle")
        self.title_lbl.setWordWrap(True)
        self.value_lbl = QLabel(value)
        self.value_lbl.setObjectName("CardValue")
        self.value_lbl.setWordWrap(True)
        self.sub_lbl = QLabel(subtitle)
        self.sub_lbl.setObjectName("CardSub")
        self.sub_lbl.setWordWrap(True)

        layout.addWidget(self.title_lbl)
        layout.addWidget(self.value_lbl)
        layout.addWidget(self.sub_lbl)

    def sizeHint(self) -> QSize:
        return QSize(172, super().sizeHint().height())

    def set_metrics(self, value: str, subtitle: str = "") -> None:
        self.value_lbl.setText(value)
        self.sub_lbl.setText(subtitle)
        self.value_lbl.setToolTip(f"{value}\n{subtitle}".strip())


class SearchableTableWidget(QWidget):
    """Reusable table view with debounced search, row count, and CSV export."""

    case_selected = Signal(str)
    search_applied = Signal()
    export_requested = Signal(object)

    def __init__(
        self,
        title: str,
        enable_inspect_btn: bool = False,
        highlight_activities: Optional[Set[str]] = None,
        parent: Optional[QWidget] = None,
        *,
        case_id_only: bool = False,
    ) -> None:
        super().__init__(parent)
        self.title = title
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        header_row = WrappingLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("SectionTitle")
        self.title_lbl.setWordWrap(True)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search case IDs…" if case_id_only else "Search rows…")
        self.search_input.setAccessibleName(f"Search {title}")
        self.search_input.setClearButtonEnabled(True)
        self.count_lbl = QLabel("0 rows")

        layout.addWidget(self.title_lbl)
        header_row.addWidget(self.search_input)
        header_row.addWidget(self.count_lbl)

        if enable_inspect_btn:
            self.inspect_btn = QPushButton("Inspect Case")
            self.inspect_btn.setAccessibleName("Inspect selected case in Case Explorer")
            self.inspect_btn.clicked.connect(self._emit_selected_case)
            header_row.addWidget(self.inspect_btn)
        else:
            self.inspect_btn = None

        self.export_btn = QPushButton("Export CSV")
        self.export_btn.setObjectName("SecondaryBtn")
        self.export_btn.clicked.connect(self._export_csv)
        header_row.addWidget(self.export_btn)

        layout.addLayout(header_row)

        self.model = PandasTableModel(highlight_activities=highlight_activities)
        self.column_widths: dict[str, int] = {}
        self.proxy = QSortFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self.proxy.setFilterKeyColumn(0 if case_id_only else -1)
        self.proxy.setSortRole(Qt.EditRole)

        self.table = QTableView()
        self.table.setAccessibleName(title)
        self.table.setModel(self.proxy)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setMouseTracking(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(29)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setSortingEnabled(True)
        self.proxy.sort(-1)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table.activated.connect(self._on_double_click)
        self.table.horizontalHeader().sectionResized.connect(self._remember_column_width)
        self.table.horizontalHeader().setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.horizontalHeader().customContextMenuRequested.connect(self._show_column_menu)
        copy = QShortcut(QKeySequence.Copy, self.table)
        copy.setContext(Qt.WidgetWithChildrenShortcut)
        copy.activated.connect(self._copy_row)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_row_menu)

        self._applied_search = ""
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(160)
        self._search_timer.timeout.connect(self.apply_search)
        self.search_input.textChanged.connect(self._on_search_changed)
        self.search_input.returnPressed.connect(self.apply_search)
        layout.addWidget(self.table, stretch=1)

    def set_dataframe(
        self,
        df: pd.DataFrame,
        highlight_activities: Optional[Set[str]] = None,
    ) -> None:
        with QSignalBlocker(self.table.horizontalHeader()):
            self.proxy.sort(-1)
            self.table.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
            self.model.set_dataframe(df, highlight_activities=highlight_activities)
            self._resize_columns_fast(df)
        self._update_count()

    def _resize_columns_fast(self, df: Optional[pd.DataFrame]) -> None:
        """Size columns from header + first 50 rows in O(1) instead of scanning 31k+ rows."""
        if df is None or df.empty:
            return
        fm = QFontMetrics(self.table.font())
        sample = df.head(50)
        for col_idx, col_name in enumerate(df.columns):
            if str(col_name) in self.column_widths:
                self.table.setColumnWidth(col_idx, self.column_widths[str(col_name)])
                continue
            max_w = fm.horizontalAdvance(self.model.headerData(col_idx, Qt.Horizontal)) + 28
            for val in sample.iloc[:, col_idx]:
                if pd.isna(val):
                    continue
                s = f"{float(val):,.2f}" if isinstance(val, (float, np.floating)) else (
                    f"{int(val):,}" if isinstance(val, (int, np.integer)) else str(val)
                )
                w = fm.horizontalAdvance(s[:48]) + 24
                if w > max_w:
                    max_w = w
            self.table.setColumnWidth(col_idx, max(80, min(320, max_w)))

    def _remember_column_width(self, section: int, old_width: int, width: int) -> None:
        frame = self.model.dataframe()
        if section < len(frame.columns) - 1 and width >= 28:
            self.column_widths[str(frame.columns[section])] = width

    def _show_column_menu(self, point) -> None:
        header = self.table.horizontalHeader()
        menu = QMenu(self)
        for column in range(self.model.columnCount()):
            action = menu.addAction(self.model.headerData(column, Qt.Horizontal))
            action.setCheckable(True)
            action.setChecked(not self.table.isColumnHidden(column))
            action.setEnabled(not action.isChecked() or header.count() - header.hiddenSectionCount() > 1)
            action.toggled.connect(lambda visible, index=column: self.table.setColumnHidden(index, not visible))
        if not menu.isEmpty():
            menu.exec(header.mapToGlobal(point))
        menu.deleteLater()

    def _copy_row(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if rows:
            source = self.proxy.mapToSource(rows[0])
            fields = (
                str(self.model.index(source.row(), col).data())
                for col in range(self.model.columnCount()) if not self.table.isColumnHidden(col)
            )
            QApplication.clipboard().setText("\t".join(fields))

    def _show_row_menu(self, point) -> None:
        index = self.table.indexAt(point)
        if not index.isValid():
            return
        self.table.selectRow(index.row())
        menu = QMenu(self)
        menu.addAction("Copy row", self._copy_row)
        case_id = self.get_selected_case_id(allow_first=False)
        if case_id is not None:
            menu.addAction("Copy case ID", lambda: QApplication.clipboard().setText(case_id))
        menu.exec(self.table.viewport().mapToGlobal(point))
        menu.deleteLater()

    def _on_search_changed(self, text: str) -> None:
        if text:
            self._search_timer.start()
        else:
            self.apply_search()

    def set_search(self, text: str) -> None:
        self.search_input.setText(text)
        self.apply_search()

    def apply_search(self) -> None:
        self._search_timer.stop()
        text = self.search_input.text()
        if text == self._applied_search:
            return
        self._applied_search = text
        self.proxy.setFilterFixedString(text)
        self._update_count()
        self.search_applied.emit()

    def _update_count(self) -> None:
        shown = self.proxy.rowCount()
        total = self.model.rowCount()
        self.count_lbl.setText(
            "No matching rows" if total and not shown else f"{shown:,} / {total:,} rows"
        )

    def get_selected_case_id(self, *, allow_first: bool = True) -> Optional[str]:
        df = self.model.dataframe()
        if df.empty or "case_id" not in df.columns:
            return None
        indexes = self.table.selectionModel().selectedRows()
        if not indexes:
            if allow_first and self.proxy.rowCount() > 0:
                src_idx = self.proxy.mapToSource(self.proxy.index(0, 0))
                return str(df.iloc[src_idx.row()]["case_id"])
            return None
        src_idx = self.proxy.mapToSource(indexes[0])
        return str(df.iloc[src_idx.row()]["case_id"])

    def _emit_selected_case(self) -> None:
        cid = self.get_selected_case_id()
        if cid:
            self.case_selected.emit(cid)

    def _on_double_click(self, proxy_index: QModelIndex) -> None:
        df = self.model.dataframe()
        if "case_id" in df.columns and proxy_index.isValid():
            src_idx = self.proxy.mapToSource(proxy_index)
            cid = str(df.iloc[src_idx.row()]["case_id"])
            self.case_selected.emit(cid)

    def _export_csv(self) -> None:
        self.export_requested.emit(self)

    def export_row_order(self, visible_only: bool) -> Optional[np.ndarray]:
        """Capture source indices in the active Qt sort order on the GUI thread."""
        row_count = self.model.rowCount()
        proxy = self.proxy
        column = proxy.sortColumn()
        order = proxy.sortOrder()
        if column < 0 and (not visible_only or proxy.rowCount() == row_count):
            if order == Qt.AscendingOrder:
                return None
            return np.arange(row_count - 1, -1, -1, dtype=np.intp)

        visible = np.fromiter(
            (proxy.mapToSource(proxy.index(row, 0)).row() for row in range(proxy.rowCount())),
            dtype=np.intp,
            count=proxy.rowCount(),
        )
        if visible_only or len(visible) == row_count:
            return visible

        unfiltered = QSortFilterProxyModel()
        unfiltered.setSourceModel(self.model)
        unfiltered.setSortCaseSensitivity(proxy.sortCaseSensitivity())
        unfiltered.setSortLocaleAware(proxy.isSortLocaleAware())
        unfiltered.setSortRole(proxy.sortRole())
        unfiltered.sort(column, order)
        positions = np.fromiter(
            (unfiltered.mapToSource(unfiltered.index(row, 0)).row() for row in range(row_count)),
            dtype=np.intp,
            count=row_count,
        )
        # Qt's stable sort can retain a prior order within equal values. Keep
        # the visible rows in that order when inserting the hidden rows.
        is_visible = np.zeros(row_count, dtype=bool)
        is_visible[visible] = True
        positions[is_visible[positions]] = visible
        return positions


class MainWindow(QMainWindow):
    """Main Process Mining Explorer window with interactive, user-driven filter tabs."""

    def __init__(
        self, initial_xes: Optional[str] = None, *,
        settings: QSettings | None = None, application_theme: bool = False,
    ) -> None:
        super().__init__()
        self._adaptive_splitters: List[QSplitter] = []
        self.setWindowTitle("PM4Py Process Mining & Event Log Explorer")
        self.resize(1380, 860)
        self._settings = settings
        self._application_theme = application_theme
        self._theme_name = settings.value("theme", "dark") if settings is not None else "dark"
        self._sidebar_collapsed = settings.value("sidebar/collapsed", False, type=bool) if settings is not None else False

        self.bundle: Optional[AnalysisBundle] = None
        self.worker: Optional[AnalysisWorker] = None
        self.discovery_worker: Optional[DiscoveryWorker] = None
        self.filter_worker: Optional[FilterWorker] = None
        self.export_worker: Optional[ExportWorker] = None
        self._filter_requests: Dict[str, FilterRequest] = {}
        self._pending_filters: Dict[str, FilterRequest] = {}
        self._applied_filter_settings: Dict[str, tuple[Any, ...]] = {}
        self._filter_status_labels: Dict[str, QLabel] = {}
        self._preserve_settings_on_import = False
        self._closing = False
        self._dataset_generation = 0
        self._discovery_request_id = 0
        self._pending_discovery: Optional[DiscoveryRequest] = None
        self._applied_discovery: Optional[DiscoveryRequest] = None
        self._last_discovery_parameters: Optional[DiscoveryParameters] = None
        self._initial_discovery_pending = False
        self._initial_discovery_parameters: Optional[DiscoveryParameters] = None
        self._duration_pending = False
        self._duration_defaults: Optional[Dict[str, Any]] = None
        self._duration_histogram = None
        self._threshold_line = None
        self._graph_summary = ""
        self._case_index: Mapping[str, slice | np.ndarray] = {}
        self._case_details = pd.DataFrame()
        self._displayed_case_id: Optional[str] = None
        self.pinned_outcome_rows: List[Dict[str, Any]] = []
        self.current_outcome_result: Optional[Dict[str, Any]] = None

        self._build_menu()
        self._build_ui()
        self._restore_preferences()
        self._apply_theme()
        self._refresh_navigation()
        self._update_job_actions()

        if initial_xes and os.path.isfile(initial_xes):
            self.start_analysis(initial_xes)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if hasattr(self, "_nav_buttons"):
            self._refresh_navigation()
        orientation = Qt.Vertical if event.size().width() < 980 else Qt.Horizontal
        for splitter in self._adaptive_splitters:
            if splitter.orientation() != orientation:
                sizes = splitter.property("defaultSizes") or splitter.sizes()
                splitter.setProperty(self._splitter_orientation(splitter), splitter.sizes())
                splitter.setOrientation(orientation)
                splitter.setSizes(splitter.property(self._splitter_orientation(splitter)) or sizes)

    def _build_menu(self) -> None:
        menubar = self.menuBar()
        file_menu = menubar.addMenu("&File")

        self.open_act = QAction("Open XES Event Log...", self)
        self.open_act.triggered.connect(self.prompt_open_xes)
        file_menu.addAction(self.open_act)

        self.export_all_act = QAction("Export Summary Snapshot (CSV)...", self)
        self.export_all_act.triggered.connect(self.export_all_summary)
        file_menu.addAction(self.export_all_act)

        file_menu.addSeparator()
        exit_act = QAction("Exit", self)
        exit_act.triggered.connect(self.close)
        file_menu.addAction(exit_act)

        help_menu = menubar.addMenu("&Help")
        about_act = QAction("About & Runtime Info", self)
        about_act.triggered.connect(self.show_about_dialog)
        help_menu.addAction(about_act)

    def _build_sidebar(self, shell: QHBoxLayout) -> None:
        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        rail = QVBoxLayout(self.sidebar)
        rail.setContentsMargins(8, 12, 8, 12)
        rail.setSpacing(4)
        self.sidebar_btn = QPushButton()
        self.sidebar_btn.setToolTip("Toggle navigation sidebar")
        self.sidebar_btn.setAccessibleName("Toggle navigation sidebar")
        self.sidebar_btn.clicked.connect(self._toggle_sidebar)
        rail.addWidget(self.sidebar_btn, alignment=Qt.AlignLeft)

        self.brand = QLabel("PM4Py")
        self.brand.setObjectName("Brand")
        self.brand.setToolTip(self.windowTitle())
        rail.addWidget(self.brand)
        self.dataset_card = QFrame()
        self.dataset_card.setObjectName("DatasetCard")
        dataset_layout = QVBoxLayout(self.dataset_card)
        dataset_layout.setContentsMargins(8, 6, 8, 6)
        dataset_layout.setSpacing(2)
        self.file_lbl = QLabel("No dataset loaded")
        self.file_lbl.setTextFormat(Qt.PlainText)
        self.file_lbl.setWordWrap(True)
        self.file_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.dataset_detail = QLabel("Open an XES event log")
        self.dataset_detail.setProperty("support", True)
        self.dataset_detail.setWordWrap(True)
        dataset_layout.addWidget(self.file_lbl)
        dataset_layout.addWidget(self.dataset_detail)
        rail.addWidget(self.dataset_card)
        self._nav_groups = []
        self._nav_buttons = {}
        for group, indices in (
            ("Workspace", (0, 5)),
            ("Process Analysis", (1, 2, 3, 4)),
            ("Process Discovery", (6,)),
        ):
            label = QLabel(group)
            label.setProperty("support", True)
            self._nav_groups.append(label)
            rail.addSpacing(4)
            rail.addWidget(label)
            for index in indices:
                title, _, _ = PAGES[index]
                button = QPushButton()
                button.setProperty("nav", True)
                button.setCheckable(True)
                button.setAutoExclusive(True)
                button.setAccessibleName(title)
                button.setToolTip(title)
                button.clicked.connect(lambda checked, page=index: self.tabs.setCurrentIndex(page))
                self._nav_buttons[index] = button
                rail.addWidget(button)
        rail.addStretch()
        self.theme_btn = QPushButton()
        self.theme_btn.clicked.connect(self._toggle_theme)
        rail.addWidget(self.theme_btn)
        shell.addWidget(self.sidebar)

    def _toggle_sidebar(self) -> None:
        self._sidebar_collapsed = not self._sidebar_is_compact
        self._refresh_navigation(force=True)

    def _refresh_navigation(self, *, force: bool = False) -> None:
        compact = self._sidebar_collapsed or (self.width() < 1000 and not force)
        if compact == getattr(self, "_sidebar_is_compact", None):
            return
        self._sidebar_is_compact = compact
        self.sidebar.setFixedWidth(60 if compact else 232)
        for widget in (self.brand, self.dataset_card, *self._nav_groups):
            widget.setVisible(not compact)
        for index, button in self._nav_buttons.items():
            button.setText("" if compact else PAGES[index][0].replace("&", "&&"))
        self._update_theme_button()

    def _update_page_header(self, index: int) -> None:
        title, context, _ = PAGES[index]
        self.page_title.setText(title)
        self.page_context.setText(context)
        self._nav_buttons[index].setChecked(True)

    def _toggle_theme(self) -> None:
        self._theme_name = "light" if self._theme_name == "dark" else "dark"
        self._apply_theme()
        if self._settings is not None:
            self._settings.setValue("theme", self._theme_name)

    def _update_theme_button(self) -> None:
        target = "Light mode" if self._theme_name == "dark" else "Dark mode"
        self.theme_btn.setText("" if getattr(self, "_sidebar_is_compact", False) else target)
        self.theme_btn.setToolTip(target)
        self.theme_btn.setAccessibleName(target)

    def _apply_theme(self) -> None:
        self._colors = LIGHT if self._theme_name == "light" else DARK
        colors = self._colors
        # The executable owns its Qt application. Embedded windows can use
        # the same workbench without restyling their host's other windows.
        target = QApplication.instance() if self._application_theme else self
        target.setPalette(palette(colors))
        target.setFont(ui_font())
        target.setStyleSheet(stylesheet(colors))
        for index, button in self._nav_buttons.items():
            button.setIcon(icon(PAGES[index][2], colors))
        self.sidebar_btn.setIcon(icon("sidebar", colors))
        self.theme_btn.setIcon(icon("theme", colors))
        self._update_theme_button()
        self.disc_graph_view.set_theme(colors)
        self._style_duration_chart()
        for table in self._search_tables:
            table.model.light_theme = colors is LIGHT
            table.table.viewport().update()

    def _restore_preferences(self) -> None:
        if self._settings is None:
            return
        geometry = self._settings.value("window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        for index, splitter in enumerate(self.findChildren(QSplitter)):
            for orientation in ("horizontal", "vertical"):
                sizes = self._settings.value(f"splitters/{index}/{orientation}")
                if sizes:
                    splitter.setProperty(orientation, [int(size) for size in sizes])
            self._restore_splitter_sizes(splitter)
        for index, table in enumerate(self._search_tables):
            widths = self._settings.value(f"columns/{index}", {})
            if isinstance(widths, dict):
                table.column_widths.update(widths)

    @staticmethod
    def _splitter_orientation(splitter: QSplitter) -> str:
        return "horizontal" if splitter.orientation() == Qt.Horizontal else "vertical"

    def _restore_splitter_sizes(self, splitter: QSplitter) -> None:
        sizes = splitter.property(self._splitter_orientation(splitter))
        if sizes and any(sizes):
            splitter.setSizes(sizes)

    def _save_preferences(self) -> None:
        if self._settings is None:
            return
        self._settings.setValue("window/geometry", self.saveGeometry())
        self._settings.setValue("sidebar/collapsed", self._sidebar_collapsed)
        for index, splitter in enumerate(self.findChildren(QSplitter)):
            splitter.setProperty(self._splitter_orientation(splitter), splitter.sizes())
            for orientation in ("horizontal", "vertical"):
                sizes = splitter.property(orientation)
                if sizes and any(sizes):
                    self._settings.setValue(f"splitters/{index}/{orientation}", sizes)
        for index, table in enumerate(self._search_tables):
            self._settings.setValue(f"columns/{index}", table.column_widths)

    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        shell = QHBoxLayout(central)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self._build_sidebar(shell)
        content = QWidget()
        root_layout = QVBoxLayout(content)
        root_layout.setContentsMargins(16, 12, 16, 12)
        root_layout.setSpacing(8)
        shell.addWidget(content, stretch=1)

        # Top control bar
        top_frame = QFrame()
        top_frame.setObjectName("Toolbar")
        top_bar = WrappingLayout(top_frame)
        top_bar.setContentsMargins(10, 6, 10, 6)

        self.open_btn = QPushButton("Open XES File...")
        self.open_btn.setProperty("primary", True)
        self.open_btn.clicked.connect(self.prompt_open_xes)

        self.rerun_btn = QPushButton("Reload File")
        self.rerun_btn.setObjectName("SecondaryBtn")
        self.rerun_btn.setEnabled(False)
        self.rerun_btn.clicked.connect(self.rerun_current_file)

        self.reset_filters_btn = QPushButton("Reset Filters")
        self.reset_filters_btn.setObjectName("SecondaryBtn")
        self.reset_filters_btn.clicked.connect(self.reset_filters)

        self.export_summary_btn = QPushButton("Export Summary (CSV)")
        self.export_summary_btn.setObjectName("SecondaryBtn")
        self.export_summary_btn.setEnabled(False)
        self.export_summary_btn.clicked.connect(self.export_all_summary)

        self.about_btn = QPushButton("About")
        self.about_btn.setObjectName("SecondaryBtn")
        self.about_btn.clicked.connect(self.show_about_dialog)

        self.status_lbl = QLabel("Ready — Open a .xes event log to explore.")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setTextFormat(Qt.PlainText)
        self.progress_bar = QProgressBar()
        self.progress_bar.setFixedSize(140, 8)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setAccessibleName("Import progress")
        self.progress_bar.setValue(0)

        top_bar.addWidget(self.open_btn)
        top_bar.addWidget(self.rerun_btn)
        top_bar.addWidget(self.reset_filters_btn)
        top_bar.addWidget(self.export_summary_btn)
        self.statusBar().addWidget(self.status_lbl, 1)
        self.statusBar().addPermanentWidget(self.progress_bar)
        top_bar.addWidget(self.about_btn)

        root_layout.addWidget(top_frame)

        self.page_title = QLabel()
        self.page_title.setObjectName("PageTitle")
        self.page_context = QLabel()
        self.page_context.setWordWrap(True)
        self.page_context.setProperty("support", True)
        root_layout.addWidget(self.page_title)
        root_layout.addWidget(self.page_context)
        self.tabs = QStackedWidget()
        # Let each page adapt after the window resizes. Hidden pages can have
        # wider minimum-size hints than the page the user is working on.
        self.tabs.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        root_layout.addWidget(self.tabs, stretch=1)

        self._build_tab_overview()
        self._build_tab_outcome_filter()
        self._build_tab_rework_filter()
        self._build_tab_sequence_filter()
        self._build_tab_fast_slow()
        self._build_tab_case_explorer()
        self._build_tab_discovery()
        self.tabs.currentChanged.connect(self._populate_visible_tab)
        self.tabs.currentChanged.connect(self._update_page_header)
        self._update_page_header(0)
        self._static_combo_defaults = {
            combo: combo.currentIndex()
            for combo in (self.out_mode_combo, self.rw_scope_combo, self.seq_rel_combo, self.disc_algo_combo)
        }
        self._view_combos = (
            *self._static_combo_defaults, self.out_activity_combo, self.out_lifecycle_combo,
            self.rw_activity_combo, self.rw_lifecycle_combo, self.seq_first_combo,
            self.seq_second_combo, self.seq_lifecycle_combo, self.explorer_highlight_combo,
            self.disc_lifecycle_combo,
        )
        self._spin_defaults = {
            spin: spin.value() for spin in (
                self.rw_min_spin, self.threshold_spin, self.disc_variants_spin,
                self.disc_min_freq_spin, self.disc_dep_spin, self.disc_noise_spin,
            )
        }
        self._search_tables = (
            self.ov_activity_table, self.ov_cases_table, self.out_comparison_table,
            self.out_cases_table, self.rw_cases_table, self.rw_evidence_table,
            self.seq_witness_table, self.fs_comp_table, self.fs_slow_cases_table,
            self.explorer_cases_table, self.explorer_trace_table, self.disc_table,
        )
        for table in self._search_tables:
            table.export_requested.connect(self._export_table_csv)
        self._filter_buttons = {
            "outcome": (self.out_apply_btn, self.out_apply_btn.text()),
            "rework": (self.rw_apply_btn, self.rw_apply_btn.text()),
            "sequence": (self.seq_apply_btn, self.seq_apply_btn.text()),
            "duration": (self.recalc_fs_btn, self.recalc_fs_btn.text()),
        }
        for tab, controls in (
            ("outcome", (self.out_activity_combo, self.out_mode_combo, self.out_lifecycle_combo)),
            ("rework", (self.rw_activity_combo, self.rw_lifecycle_combo, self.rw_scope_combo)),
            ("sequence", (self.seq_first_combo, self.seq_second_combo, self.seq_rel_combo,
                          self.seq_lifecycle_combo)),
        ):
            for combo in controls:
                combo.currentIndexChanged.connect(
                    lambda _value, name=tab: self._invalidate_filter(name)
                )
        self.rw_min_spin.valueChanged.connect(lambda _value: self._invalidate_filter("rework"))
        self.rw_exclude_empty_chk.toggled.connect(lambda _value: self._invalidate_filter("rework"))
        self.threshold_spin.valueChanged.connect(lambda _value: self._invalidate_filter("duration"))

    # ------------------------------------------------------------------
    # Tab 1: Log Overview
    # ------------------------------------------------------------------
    def _build_tab_overview(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self.validation_banner = QLabel(
            "<b>Dataset Metadata:</b> Load an XES event log to view detected attributes, lifecycle states, activity coverage, and case durations."
        )
        self.validation_banner.setObjectName("FilterBar")
        self.validation_banner.setWordWrap(True)
        self.validation_banner.setTextInteractionFlags(Qt.TextSelectableByMouse)
        details = QPushButton("Log details")
        details.setCheckable(True)
        details.toggled.connect(self.validation_banner.setVisible)
        self.validation_banner.hide()
        layout.addWidget(details, alignment=Qt.AlignLeft)
        layout.addWidget(self.validation_banner)

        cards_row = WrappingLayout()
        self.ov_card_cases = KpiCard("TOTAL CASES", "-", "Unique process instances")
        self.ov_card_events = KpiCard("TOTAL EVENTS", "-", "Events across log")
        self.ov_card_mean_ct = KpiCard("MEAN CYCLE TIME", "-", "Days (unfiltered traces)")
        self.ov_card_median_ct = KpiCard("MEDIAN / MAX DURATION", "-", "Days")
        self.ov_card_timerange = KpiCard("LOG TIME SPAN", "-", "First to last timestamp")
        for c in (
            self.ov_card_cases,
            self.ov_card_events,
            self.ov_card_mean_ct,
            self.ov_card_median_ct,
            self.ov_card_timerange,
        ):
            cards_row.addWidget(c)
        layout.addLayout(cards_row)

        splitter = QSplitter(Qt.Horizontal)
        self.ov_activity_table = SearchableTableWidget(
            "Activity Frequency & Case Coverage"
        )
        self.ov_cases_table = SearchableTableWidget(
            "All Cases & Cycle Time Duration (Double-click to Inspect Trace)",
            enable_inspect_btn=True,
        )
        self.ov_cases_table.case_selected.connect(self.open_case_in_explorer)

        splitter.addWidget(self.ov_activity_table)
        splitter.addWidget(self.ov_cases_table)
        splitter.setSizes([560, 760])
        self._adaptive_splitters.append(splitter)
        layout.addWidget(splitter, stretch=1)

        self.tabs.addWidget(tab)

    # ------------------------------------------------------------------
    # Tab 2: Activity & Endpoint Filter
    # ------------------------------------------------------------------
    def _build_tab_outcome_filter(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        fbar = QFrame()
        fbar.setObjectName("FilterBar")
        flayout = WrappingLayout(fbar)
        flayout.setContentsMargins(10, 6, 10, 6)

        self.out_mode_combo = QComboBox()
        self.out_mode_combo.addItem("Contains Activity (≥ 1 in trace)", "contains")
        self.out_mode_combo.addItem("Ends With Activity (Last event in trace)", "ends_with")
        self.out_mode_combo.addItem("Starts With Activity (First event in trace)", "starts_with")
        self.out_mode_combo.addItem("Does Not Contain Activity", "not_contains")
        _add_labeled_control(flayout, "Filter &Rule:", self.out_mode_combo)

        self.out_activity_combo = QComboBox()
        _add_labeled_control(flayout, "&Activity:", self.out_activity_combo)

        self.out_lifecycle_combo = QComboBox()
        self.out_lifecycle_combo.addItem("All")
        _add_labeled_control(flayout, "&Lifecycle:", self.out_lifecycle_combo)

        self.out_apply_btn = QPushButton("Apply Filter")
        self.out_apply_btn.clicked.connect(self.apply_outcome_filter)
        flayout.addWidget(self.out_apply_btn)

        self.out_pin_btn = QPushButton("Pin to Comparison")
        self.out_pin_btn.setObjectName("SecondaryBtn")
        self.out_pin_btn.clicked.connect(self.pin_current_outcome_filter)
        flayout.addWidget(self.out_pin_btn)

        self.out_reset_pins_btn = QPushButton("Reset Comparison")
        self.out_reset_pins_btn.setObjectName("SecondaryBtn")
        self.out_reset_pins_btn.clicked.connect(self.reset_outcome_comparison)
        flayout.addWidget(self.out_reset_pins_btn)

        layout.addWidget(fbar)

        cards_row = WrappingLayout()
        self._add_filter_status(layout, "outcome")
        self.out_card_rule = KpiCard("ACTIVE FILTER RULE", "-", "Select rule & activity above")
        self.out_card_cases = KpiCard("MATCHING CASES", "-", "Cases matching rule")
        self.out_card_mean = KpiCard("MEAN CYCLE TIME", "-", "Full trace duration (days)")
        self.out_card_med_max = KpiCard("MEDIAN / MAX DURATION", "-", "Days")
        for c in (
            self.out_card_rule,
            self.out_card_cases,
            self.out_card_mean,
            self.out_card_med_max,
        ):
            cards_row.addWidget(c)
        layout.addLayout(cards_row)

        splitter = QSplitter(Qt.Horizontal)
        self.out_comparison_table = SearchableTableWidget(
            "Filter Comparison Table (Click 'Pin to Comparison' to add custom rules)"
        )
        self.out_cases_table = SearchableTableWidget(
            "Matching Cases for Active Filter",
            enable_inspect_btn=True,
        )
        self.out_cases_table.case_selected.connect(self.open_case_in_explorer)

        splitter.addWidget(self.out_comparison_table)
        splitter.addWidget(self.out_cases_table)
        splitter.setSizes([240, 420])
        self._adaptive_splitters.append(splitter)
        layout.addWidget(splitter, stretch=1)

        self.tabs.addWidget(tab)

    # ------------------------------------------------------------------
    # Tab 3: Rework & Resource Filter
    # ------------------------------------------------------------------
    def _build_tab_rework_filter(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        fbar = QFrame()
        fbar.setObjectName("FilterBar")
        flayout = WrappingLayout(fbar)
        flayout.setContentsMargins(10, 6, 10, 6)

        self.rw_activity_combo = QComboBox()
        _add_labeled_control(flayout, "&Activity:", self.rw_activity_combo)

        self.rw_lifecycle_combo = QComboBox()
        self.rw_lifecycle_combo.addItem("complete")
        self.rw_lifecycle_combo.addItem("All")
        _add_labeled_control(flayout, "&Lifecycle:", self.rw_lifecycle_combo)

        self.rw_min_spin = QSpinBox()
        self.rw_min_spin.setRange(1, 100)
        self.rw_min_spin.setValue(2)
        _add_labeled_control(flayout, "&Min Occurrences (≥):", self.rw_min_spin)

        self.rw_scope_combo = QComboBox()
        self.rw_scope_combo.addItem("Any Resource (Case-Level Rework)", False)
        self.rw_scope_combo.addItem("Same Resource (Identical Resource in Case)", True)
        _add_labeled_control(flayout, "&Resource Scope:", self.rw_scope_combo)

        self.rw_exclude_empty_chk = QCheckBox("Exclude Empty / UNKNOWN Resource")
        self.rw_exclude_empty_chk.setChecked(True)
        self.rw_exclude_empty_chk.setToolTip("Applies to the Same Resource scope.")
        self.rw_exclude_empty_chk.setEnabled(False)
        self.rw_scope_combo.currentIndexChanged.connect(self._sync_rework_resource_options)
        flayout.addWidget(self.rw_exclude_empty_chk)

        self.rw_apply_btn = QPushButton("Apply Filter")
        self.rw_apply_btn.clicked.connect(self.apply_rework_filter)
        flayout.addWidget(self.rw_apply_btn)

        layout.addWidget(fbar)

        cards_row = WrappingLayout()
        self._add_filter_status(layout, "rework")
        self.rw_card_cases = KpiCard("MATCHING CASES", "-", "Cases meeting repetition rule")
        self.rw_card_share = KpiCard("CASE SHARE (%)", "-", "Matching / Total Cases")
        self.rw_card_events = KpiCard("EVIDENCE EVENTS", "-", "Supporting event occurrences")
        self.rw_card_resources = KpiCard("DISTINCT RESOURCES", "-", "Unique resources in evidence")
        for c in (
            self.rw_card_cases,
            self.rw_card_share,
            self.rw_card_events,
            self.rw_card_resources,
        ):
            cards_row.addWidget(c)
        layout.addLayout(cards_row)

        splitter = QSplitter(Qt.Horizontal)
        self.rw_cases_table = SearchableTableWidget(
            "Qualifying Cases (Double-click to Inspect in Case Explorer)",
            enable_inspect_btn=True,
        )
        self.rw_cases_table.case_selected.connect(self.open_case_in_explorer)

        self.rw_evidence_table = SearchableTableWidget(
            "Supporting Event Evidence (Exact Matching Occurrences)"
        )

        splitter.addWidget(self.rw_cases_table)
        splitter.addWidget(self.rw_evidence_table)
        splitter.setSizes([340, 280])
        self._adaptive_splitters.append(splitter)
        layout.addWidget(splitter, stretch=1)

        self.tabs.addWidget(tab)

    # ------------------------------------------------------------------
    # Tab 4: Sequence & Follower Filter
    # ------------------------------------------------------------------
    def _build_tab_sequence_filter(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        fbar = QFrame()
        fbar.setObjectName("FilterBar")
        flayout = WrappingLayout(fbar)
        flayout.setContentsMargins(10, 6, 10, 6)

        self.seq_first_combo = QComboBox()
        _add_labeled_control(flayout, "&First Activity (A):", self.seq_first_combo)

        self.seq_swap_btn = QPushButton("⇄ Swap")
        self.seq_swap_btn.setObjectName("SecondaryBtn")
        self.seq_swap_btn.clicked.connect(self.swap_sequence_activities)
        flayout.addWidget(self.seq_swap_btn)

        self.seq_rel_combo = QComboBox()
        self.seq_rel_combo.addItem(
            "Eventually Followed By (A ... → B, i < j)", "eventually_follows"
        )
        self.seq_rel_combo.addItem(
            "Directly Followed By (adjacent after lifecycle filtering)", "directly_follows"
        )
        _add_labeled_control(flayout, "&Relation:", self.seq_rel_combo)

        self.seq_second_combo = QComboBox()
        _add_labeled_control(flayout, "&Second Activity (B):", self.seq_second_combo)

        self.seq_lifecycle_combo = QComboBox()
        self.seq_lifecycle_combo.addItem("All")
        _add_labeled_control(flayout, "&Lifecycle:", self.seq_lifecycle_combo)

        self.seq_apply_btn = QPushButton("Apply Sequence Filter")
        self.seq_apply_btn.clicked.connect(self.apply_sequence_filter)
        flayout.addWidget(self.seq_apply_btn)

        layout.addWidget(fbar)

        cards_row = WrappingLayout()
        self._add_filter_status(layout, "sequence")
        self.seq_card_ans = KpiCard("PATTERN DETECTED?", "-", "Sequence occurrence in log")
        self.seq_card_count = KpiCard("MATCHING CASES (NUMERATOR)", "-", "Cases matching A → B")
        self.seq_card_denom = KpiCard("TOTAL CASES (DENOMINATOR)", "-", "Active log cases")
        self.seq_card_pct = KpiCard("PERCENTAGE OF CASES", "-", "Matched / Total × 100%")
        for c in (
            self.seq_card_ans,
            self.seq_card_count,
            self.seq_card_denom,
            self.seq_card_pct,
        ):
            cards_row.addWidget(c)
        layout.addLayout(cards_row)

        self.seq_witness_table = SearchableTableWidget(
            "Witness Pairs (Steps and Events Between in the Full Trace)",
            enable_inspect_btn=True,
        )
        self.seq_witness_table.case_selected.connect(self.open_case_in_explorer)
        layout.addWidget(self.seq_witness_table, stretch=1)

        self.tabs.addWidget(tab)

    # ------------------------------------------------------------------
    # Tab 5: Duration & Bottlenecks
    # ------------------------------------------------------------------
    def _build_tab_fast_slow(self) -> None:
        tab = QWidget()
        self.duration_tab = tab
        layout = QVBoxLayout(tab)

        fbar = QFrame()
        fbar.setObjectName("FilterBar")
        duration_controls = QVBoxLayout(fbar)
        duration_controls.setContentsMargins(10, 6, 10, 6)

        banner = QLabel(
            "<b>Cycle Time Distribution & Fast / Slow Case Comparison:</b> "
            "Compare the share of cases containing each activity below and at or above the duration threshold."
        )
        banner.setWordWrap(True)
        duration_controls.addWidget(banner)
        top_row = WrappingLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        duration_controls.addLayout(top_row)

        self.threshold_spin = QDoubleSpinBox()
        self.threshold_spin.setRange(1.0, 365.0)
        self.threshold_spin.setValue(45.0)
        self.threshold_spin.setSingleStep(5.0)
        _add_labeled_control(top_row, "Slow Case &Threshold (days):", self.threshold_spin)

        self.recalc_fs_btn = QPushButton("Apply Split")
        self.recalc_fs_btn.clicked.connect(self._recalculate_fast_slow)
        top_row.addWidget(self.recalc_fs_btn)
        layout.addWidget(fbar)

        cards_row = WrappingLayout()
        self._add_filter_status(layout, "duration")
        self.cfs_fast = KpiCard("FAST CASES (< THRESHOLD)", "-", "Below threshold")
        self.cfs_slow = KpiCard("SLOW CASES (≥ THRESHOLD)", "-", "At or above threshold")
        self.cfs_slow_max = KpiCard("SLOW MEAN / MAX DURATION", "-", "Cycle time in days")
        self.cfs_slow_end_cancel = KpiCard(
            "SLOW CASES ENDING W/ O_Cancelled", "-", "Canceled endpoint comparison"
        )
        for c in (
            self.cfs_fast,
            self.cfs_slow,
            self.cfs_slow_max,
            self.cfs_slow_end_cancel,
        ):
            cards_row.addWidget(c)
        layout.addLayout(cards_row)

        splitter = QSplitter(Qt.Horizontal)

        chart_frame = QFrame()
        chart_frame.setObjectName("Card")
        chart_layout = QVBoxLayout(chart_frame)
        self.fs_fig = Figure(figsize=(6, 4.5), dpi=100)
        self.fs_canvas = FigureCanvas(self.fs_fig)
        self.fs_canvas.setAccessibleName("Duration histogram and activity prevalence")
        chart_layout.addWidget(self.fs_canvas)
        splitter.addWidget(chart_frame)

        right_splitter = QSplitter(Qt.Vertical)
        self.fs_comp_table = SearchableTableWidget(
            "Activity Frequency Comparison: Slow Cases vs Fast Cases"
        )
        self.fs_slow_cases_table = SearchableTableWidget(
            "Slow Cases List (Sorted by Longest Duration)",
            enable_inspect_btn=True,
        )
        self.fs_slow_cases_table.case_selected.connect(self.open_case_in_explorer)
        right_splitter.addWidget(self.fs_comp_table)
        right_splitter.addWidget(self.fs_slow_cases_table)
        right_splitter.setSizes([300, 300])

        splitter.addWidget(right_splitter)
        splitter.setSizes([580, 740])
        self._adaptive_splitters.append(splitter)
        layout.addWidget(splitter, stretch=1)

        self.tabs.addWidget(tab)

    # ------------------------------------------------------------------
    # Tab 6: Case Explorer
    # ------------------------------------------------------------------
    def _build_tab_case_explorer(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        fbar = QFrame()
        fbar.setObjectName("FilterBar")
        flayout = WrappingLayout(fbar)
        flayout.setContentsMargins(10, 6, 10, 6)

        self.explorer_highlight_combo = QComboBox()
        self.explorer_highlight_combo.addItem("Default (Outcomes & Fraud Assessment)")
        self.explorer_highlight_combo.currentIndexChanged.connect(
            self._on_explorer_highlight_changed
        )
        _add_labeled_control(flayout, "&Highlight Activity:", self.explorer_highlight_combo)
        layout.addWidget(fbar)

        splitter = QSplitter(Qt.Horizontal)
        self.explorer_cases_table = SearchableTableWidget("Cases in Active Log", case_id_only=True)
        self.explorer_cases_table.table.selectionModel().selectionChanged.connect(
            self._on_explorer_case_selection_changed
        )
        self.explorer_cases_table.search_applied.connect(self._ensure_explorer_selection)

        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(0, 0, 0, 0)

        self.explorer_case_header = QLabel("Open an XES event log to view cases.")
        self.explorer_case_header.setWordWrap(True)
        right_layout.addWidget(self.explorer_case_header)

        self.explorer_trace_table = SearchableTableWidget(
            "Chronological Event Trace",
            highlight_activities=set(DEFAULT_HIGHLIGHT_ACTIVITIES),
        )
        right_layout.addWidget(self.explorer_trace_table, stretch=1)

        splitter.addWidget(self.explorer_cases_table)
        splitter.addWidget(right_widget)
        splitter.setSizes([450, 870])
        self._adaptive_splitters.append(splitter)
        layout.addWidget(splitter, stretch=1)

        self.tabs.addWidget(tab)

    # ------------------------------------------------------------------
    # Tab 7: Process Discovery & DFG
    # ------------------------------------------------------------------
    def _build_tab_discovery(self) -> None:
        tab = QWidget()
        self.discovery_tab = tab
        layout = QVBoxLayout(tab)

        fbar = QFrame()
        fbar.setObjectName("FilterBar")
        flayout = WrappingLayout(fbar)
        flayout.setContentsMargins(10, 6, 10, 6)

        self.disc_algo_combo = QComboBox()
        self.disc_algo_combo.addItem("DFG (Frequency)", "dfg_frequency")
        self.disc_algo_combo.addItem("DFG (Elapsed Gaps)", "dfg_performance")
        self.disc_algo_combo.addItem("Alpha Miner", "alpha")
        self.disc_algo_combo.addItem("Heuristics Miner", "heuristics")
        self.disc_algo_combo.addItem("Inductive Miner (Petri Net)", "inductive_petri")
        self.disc_algo_combo.addItem("Inductive Miner (Process Tree)", "inductive_tree")
        self.disc_algo_combo.currentIndexChanged.connect(
            self._sync_discovery_param_visibility
        )
        _add_labeled_control(flayout, "Al&gorithm:", self.disc_algo_combo)

        self.disc_lifecycle_combo = QComboBox()
        self.disc_lifecycle_combo.addItem("complete")
        self.disc_lifecycle_combo.addItem("All")
        _add_labeled_control(flayout, "&Lifecycle:", self.disc_lifecycle_combo)

        self.disc_variants_spin = QSpinBox()
        self.disc_variants_spin.setRange(0, 1000)
        self.disc_variants_spin.setValue(20)
        self.disc_variants_spin.setSpecialValueText("All")
        _add_labeled_control(flayout, "Top &Variants:", self.disc_variants_spin)

        self.disc_min_freq_spin = QSpinBox()
        self.disc_min_freq_spin.setRange(1, 1000000)
        self.disc_min_freq_spin.setValue(1)
        self.disc_min_freq_group = _add_labeled_control(
            flayout, "&Min Edge Freq:", self.disc_min_freq_spin
        )

        self.disc_dep_spin = QDoubleSpinBox()
        self.disc_dep_spin.setRange(0.0, 1.0)
        self.disc_dep_spin.setSingleStep(0.05)
        self.disc_dep_spin.setValue(0.50)
        self.disc_dep_group = _add_labeled_control(flayout, "&Dependency:", self.disc_dep_spin)

        self.disc_noise_spin = QDoubleSpinBox()
        self.disc_noise_spin.setRange(0.0, 1.0)
        self.disc_noise_spin.setSingleStep(0.05)
        self.disc_noise_spin.setValue(0.20)
        self.disc_noise_group = _add_labeled_control(flayout, "&Noise Threshold:", self.disc_noise_spin)

        self.disc_run_btn = QPushButton("Discover")
        self.disc_run_btn.setProperty("primary", True)
        self.disc_run_btn.clicked.connect(self.run_discovery_async)
        flayout.addWidget(self.disc_run_btn)

        self.disc_fit_btn = QPushButton("Fit View")
        self.disc_fit_btn.setObjectName("SecondaryBtn")
        self.disc_fit_btn.clicked.connect(lambda: self.disc_graph_view.fit_graph())
        flayout.addWidget(self.disc_fit_btn)

        self.disc_export_btn = QPushButton("Export PNG")
        self.disc_export_btn.setObjectName("SecondaryBtn")
        self.disc_export_btn.clicked.connect(self._export_discovery_png)
        flayout.addWidget(self.disc_export_btn)

        layout.addWidget(fbar)

        self.disc_status_lbl = QLabel("Open an XES event log to start discovery.")
        self.disc_status_lbl.setTextFormat(Qt.PlainText)
        self.disc_status_lbl.setWordWrap(True)
        layout.addWidget(self.disc_status_lbl)

        cards_row = WrappingLayout()
        self.disc_kpis = [KpiCard(title) for title in DISCOVERY_KPI_TITLES]
        for c in self.disc_kpis:
            cards_row.addWidget(c)
        layout.addLayout(cards_row)

        splitter = QSplitter(Qt.Horizontal)

        graph_container = QWidget()
        graph_layout = QVBoxLayout(graph_container)
        graph_layout.setContentsMargins(0, 0, 0, 0)
        graph_layout.setSpacing(4)

        self.disc_graph_view = ProcessGraphView()
        self.disc_inspect_lbl = QLabel("Scroll to zoom · Drag canvas or nodes · Click node/edge to inspect")
        self.disc_inspect_lbl.setProperty("support", True)
        self.disc_inspect_lbl.setWordWrap(True)
        self.disc_graph_view.item_inspected.connect(self.disc_inspect_lbl.setText)
        self.disc_graph_view.build_state_changed.connect(self._on_graph_build_state)

        graph_controls = QHBoxLayout()
        graph_controls.setSpacing(4)
        zoom = QLabel("100%")
        zoom.setAccessibleName("Graph zoom")
        for text, tooltip, action in (
            ("−", "Zoom out", lambda: self.disc_graph_view.zoom_by(1 / 1.15)),
            ("+", "Zoom in", lambda: self.disc_graph_view.zoom_by(1.15)),
            ("1:1", "Reset zoom to actual size", self.disc_graph_view.reset_zoom),
        ):
            button = QPushButton(text)
            button.setAccessibleName(tooltip)
            button.setToolTip(tooltip)
            button.clicked.connect(action)
            graph_controls.addWidget(button)
        graph_controls.addWidget(zoom)
        graph_controls.addStretch(1)
        inspector = QPushButton("Model Inspector")
        inspector.setCheckable(True)
        inspector.setChecked(True)
        graph_controls.addWidget(inspector)
        self.disc_graph_view.zoom_changed.connect(lambda scale: zoom.setText(f"{scale:.0%}"))
        graph_layout.addLayout(graph_controls)
        graph_layout.addWidget(self.disc_graph_view, stretch=1)
        graph_layout.addWidget(self.disc_inspect_lbl)

        self.disc_table = SearchableTableWidget("Model Edges / Relations")

        splitter.addWidget(graph_container)
        splitter.addWidget(self.disc_table)
        inspector.toggled.connect(self.disc_table.setVisible)
        splitter.setChildrenCollapsible(False)
        splitter.setSizes([960, 320])
        splitter.setProperty("defaultSizes", [960, 320])
        self._adaptive_splitters.append(splitter)
        layout.addWidget(splitter, stretch=1)

        self._sync_discovery_param_visibility()
        self.disc_algo_combo.currentIndexChanged.connect(self._on_discovery_parameters_changed)
        self.disc_lifecycle_combo.currentIndexChanged.connect(self._on_discovery_parameters_changed)
        for spin in (
            self.disc_variants_spin,
            self.disc_min_freq_spin,
            self.disc_dep_spin,
            self.disc_noise_spin,
        ):
            spin.valueChanged.connect(self._on_discovery_parameters_changed)
        self.tabs.addWidget(tab)

    # ------------------------------------------------------------------
    # File Loading & Worker Handlers
    # ------------------------------------------------------------------
    def prompt_open_xes(self) -> None:
        if self._closing or self.worker is not None:
            return
        default_dir = os.path.abspath("ignore_TUGAS-PM4PY")
        if not os.path.isdir(default_dir):
            default_dir = os.getcwd()
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select XES Event Log",
            default_dir,
            "XES Event Log (*.xes *.xes.gz);;All Files (*.*)",
        )
        if path:
            self.start_analysis(path)

    def rerun_current_file(self) -> None:
        if self.bundle is not None:
            self.start_analysis(self.bundle.file_path, preserve_settings=True)

    @Slot()
    def reset_filters(self) -> None:
        if self.bundle is not None and self.worker is None and not self._closing:
            self.populate_from_bundle(self.bundle)

    def start_analysis(self, file_path: str, *, preserve_settings: bool = False) -> None:
        if self._closing or self.worker is not None:
            return

        self.status_lbl.setText(f"Loading {os.path.basename(file_path)}…")
        self.dataset_detail.setText("Loading event log…")
        self.progress_bar.setValue(5)
        self._preserve_settings_on_import = preserve_settings

        self.worker = AnalysisWorker(file_path, self)
        self.worker.progress.connect(self._on_worker_progress, Qt.QueuedConnection)
        self.worker.finished.connect(self._on_analysis_stopped, Qt.QueuedConnection)
        self._update_job_actions()
        self.worker.start()

    @Slot(str, int)
    def _on_worker_progress(self, msg: str, pct: int) -> None:
        if self._closing or self.worker is None or self.sender() is not self.worker:
            return
        stage = msg if pct < 100 else "Preparing views…"
        self.status_lbl.setText(f"{os.path.basename(self.worker.file_path)} · {stage}")
        self.progress_bar.setValue(min(pct, 95))

    @Slot()
    def _on_analysis_stopped(self) -> None:
        worker = self.worker
        if worker is None or self.sender() is not worker:
            return
        self.worker = None
        bundle = worker.bundle
        error = worker.error
        file_name = os.path.basename(worker.file_path)
        preserve_settings = self._preserve_settings_on_import
        self._preserve_settings_on_import = False
        worker.bundle = None
        worker.deleteLater()

        if self._closing:
            self._finish_close_if_idle()
        elif error is not None:
            self.status_lbl.setText(f"Could not load {file_name}.")
            self.dataset_detail.setText("Import failed · previous log retained" if self.bundle else "Import failed")
            self.progress_bar.setValue(0)
            self._update_job_actions()
            self._populate_visible_tab()
            self._start_pending_discovery()
            self._start_pending_filter()
            QMessageBox.critical(self, "XES Import Error", error)
        elif bundle is not None:
            if preserve_settings:
                self.populate_from_bundle(bundle, preserve_settings=True)
            else:
                self.populate_from_bundle(bundle)
        else:
            self._update_job_actions()

    def _update_job_actions(self) -> None:
        can_open = not self._closing and self.worker is None
        has_dataset = can_open and self.bundle is not None
        self.progress_bar.setVisible(self.worker is not None)
        self.open_btn.setEnabled(can_open)
        self.open_act.setEnabled(can_open)
        self.rerun_btn.setEnabled(has_dataset)
        self.reset_filters_btn.setEnabled(has_dataset)
        can_export = has_dataset and self.export_worker is None
        self.export_summary_btn.setEnabled(can_export)
        self.export_all_act.setEnabled(can_export)
        self.disc_export_btn.setEnabled(can_export and self._has_displayed_model())
        for table in self._search_tables:
            table.export_btn.setEnabled(can_export)
        current_discovery_running = (
            self.discovery_worker is not None
            and self._is_current_discovery_request(self.discovery_worker.request)
        )
        self.disc_run_btn.setEnabled(
            has_dataset and self._pending_discovery is None and not current_discovery_running
        )
        for tab, (button, label) in self._filter_buttons.items():
            button.setEnabled(has_dataset)
            button.setText("Applying…" if tab in self._filter_requests else label)
            self._update_filter_status(tab)
        self.out_pin_btn.setEnabled(
            has_dataset and self.current_outcome_result is not None
            and "outcome" not in self._filter_requests
        )

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._workers_idle():
            self._save_preferences()
            super().closeEvent(event)
            return
        event.ignore()
        if not self._closing:
            self._closing = True
            self._invalidate_discovery_request()
            self._invalidate_all_filters()
            if self.worker is not None:
                self.worker.requestInterruption()
            self.tabs.setEnabled(False)
            self.status_lbl.setText("Closing when background work stops…")
            self._update_job_actions()

    def _finish_close_if_idle(self) -> None:
        if self._workers_idle():
            self.close()

    def _workers_idle(self) -> bool:
        return all(worker is None for worker in (
            self.worker, self.discovery_worker, self.filter_worker, self.export_worker,
        ))

    def _invalidate_filter(self, tab: str) -> None:
        self._filter_requests.pop(tab, None)
        self._pending_filters.pop(tab, None)
        if self.filter_worker is not None and self.filter_worker.request.tab == tab:
            self.filter_worker.requestInterruption()
        self._update_job_actions()

    def _invalidate_all_filters(self) -> None:
        self._filter_requests.clear()
        self._pending_filters.clear()
        if self.filter_worker is not None:
            self.filter_worker.requestInterruption()

    def _queue_filter(
        self, tab: str, parameters: tuple[Any, ...], compute: Callable[..., Dict[str, Any]]
    ) -> None:
        current = self._filter_requests.get(tab)
        if current is not None and current.parameters == parameters:
            return
        if self.filter_worker is not None and self.filter_worker.request.tab == tab:
            self.filter_worker.requestInterruption()
        request = FilterRequest(self._dataset_generation, tab, parameters, compute)
        self._filter_requests[tab] = request
        self._pending_filters[tab] = request
        self._start_pending_filter()
        self._update_job_actions()

    def _start_pending_filter(self) -> None:
        if (
            not self._pending_filters or self.filter_worker is not None
            or self.bundle is None or self.worker is not None or self._closing
        ):
            return
        tab = next(iter(self._pending_filters))
        request = self._pending_filters.pop(tab)
        self.filter_worker = FilterWorker(self.bundle, request, self)
        self.filter_worker.finished.connect(self._on_filter_stopped, Qt.QueuedConnection)
        self.filter_worker.start()

    @Slot()
    def _on_filter_stopped(self) -> None:
        worker = self.filter_worker
        if worker is None or self.sender() is not worker:
            return
        self.filter_worker = None
        request = worker.request
        result, error = worker.result, worker.error
        worker.result = None
        worker.deleteLater()
        if self._closing:
            self._finish_close_if_idle()
            return

        tab = request.tab
        current = (
            request.dataset_generation == self._dataset_generation
            and self._filter_requests.get(tab) is request
        )
        if current:
            self._filter_requests.pop(tab)
            if result is not None:
                self._publish_filter_result(tab, request.parameters, result)
        self._start_pending_filter()
        self._update_job_actions()
        if current and error is not None:
            QMessageBox.critical(self, "Filter Error", error)

    # ------------------------------------------------------------------
    # Dynamic Population & Interactive Filter Execution
    # ------------------------------------------------------------------
    def populate_from_bundle(self, bundle: AnalysisBundle, *, preserve_settings: bool = False) -> None:
        """Populate dynamic dropdowns and initial views from an AnalysisBundle."""
        settings = self._capture_view_settings() if preserve_settings and self.bundle else None
        self._dataset_generation += 1
        self._invalidate_discovery_request()
        self._invalidate_all_filters()
        self._applied_filter_settings.clear()
        if self.bundle is not None:
            self._clear_filter_results()
        if bundle is not self.bundle:
            self._duration_defaults = bundle.fast_slow
            self._duration_histogram = bundle.duration_histogram
            self._threshold_line = None
            self.fs_fig.clear()
        self.bundle = bundle
        if self._duration_defaults is not None:
            bundle.fast_slow = self._duration_defaults
        self._displayed_case_id = None
        self._case_index = (
            bundle.case_offsets if bundle.case_offsets is not None
            else bundle.df.groupby("case:concept:name", sort=False).indices
        )
        self._case_details = bundle.case_stats.set_index("case_id")

        v = bundle.validation
        ov = bundle.overview
        activities: List[str] = v.get("activities", [])
        lifecycles: List[str] = v.get("lifecycle_values", [])

        # Populate dynamic activity & lifecycle combo boxes across all tabs
        for combo in (
            self.out_activity_combo,
            self.rw_activity_combo,
            self.seq_first_combo,
            self.seq_second_combo,
        ):
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(activities)
            combo.blockSignals(False)

        for lc_combo in (self.out_lifecycle_combo, self.seq_lifecycle_combo):
            lc_combo.blockSignals(True)
            lc_combo.clear()
            lc_combo.addItem("All")
            for lc in lifecycles:
                lc_combo.addItem(lc)
            lc_combo.blockSignals(False)

        self.rw_lifecycle_combo.blockSignals(True)
        self.rw_lifecycle_combo.clear()
        self.rw_lifecycle_combo.addItems(lifecycles or ["complete"])
        self.rw_lifecycle_combo.addItem("All")
        idx_comp = self.rw_lifecycle_combo.findText("complete", Qt.MatchFixedString)
        if idx_comp >= 0:
            self.rw_lifecycle_combo.setCurrentIndex(idx_comp)
        self.rw_lifecycle_combo.blockSignals(False)
        self._sync_rework_resource_options()

        self.disc_lifecycle_combo.blockSignals(True)
        self.disc_lifecycle_combo.clear()
        self.disc_lifecycle_combo.addItems(lifecycles or ["complete"])
        self.disc_lifecycle_combo.addItem("All")
        idx_disc_comp = self.disc_lifecycle_combo.findText("complete", Qt.MatchFixedString)
        if idx_disc_comp >= 0:
            self.disc_lifecycle_combo.setCurrentIndex(idx_disc_comp)
        self.disc_lifecycle_combo.blockSignals(False)

        self.explorer_highlight_combo.blockSignals(True)
        self.explorer_highlight_combo.clear()
        self.explorer_highlight_combo.addItem("Default (Outcomes & Fraud Assessment)")
        for act in activities:
            self.explorer_highlight_combo.addItem(act)
        self.explorer_highlight_combo.blockSignals(False)

        # Set sensible initial selections based on activities in log
        self._set_combo_if_exists(self.out_activity_combo, "O_Accepted")
        self._set_combo_if_exists(
            self.rw_activity_combo,
            "W_Assess potential fraud",
            fallback="W_Assess Potential Fraud",
        )
        self._set_combo_if_exists(self.seq_first_combo, "O_Cancelled")
        self._set_combo_if_exists(self.seq_second_combo, "O_Accepted")
        self._restore_view_settings(settings)

        # Tab 1: Overview
        lc_str = ", ".join(lifecycles) if lifecycles else "None"
        attrs_str = ", ".join(v["attributes"])
        quality = v.get("quality", {})
        quality_note = ""
        if quality.get("rejected_events"):
            case_ids = quality["rejected_case_ids"]
            shown_case_ids = ", ".join(escape(case_id) for case_id in case_ids[:5])
            quality_note = (
                f"<br><b>Excluded:</b> {quality['rejected_events']:,} events "
                f"({quality['rejected_cases']:,} affected cases, "
                f"{quality['unassigned_events']:,} events without a case ID). "
                f"Invalid activity: {quality['invalid_activity_events']:,} events. "
                f"Invalid timestamp: {quality['invalid_timestamp_events']:,} events."
            )
            if shown_case_ids:
                suffix = ", …" if len(case_ids) > 5 else ""
                quality_note += f" Affected case IDs: <code>{shown_case_ids}{suffix}</code>"
        self.validation_banner.setText(
            f"<b>Status:</b> {v['status']} | <b>File:</b> {escape(v['file_name'])}<br>"
            f"<b>Event Attributes ({len(v['attributes'])}):</b> <code>{escape(attrs_str)}</code><br>"
            f"<b>Lifecycle Transitions:</b> <code>{escape(lc_str)}</code> | "
            f"<b>Resource Attribute (org:resource):</b> <code>{v['has_resource']}</code> | "
            f"<b>Event timestamps:</b> UTC{quality_note}"
        )
        self.ov_card_cases.set_metrics(f"{ov['total_cases']:,}", "100% of active log")
        self.ov_card_events.set_metrics(
            f"{ov['total_events']:,}",
            f"Avg {ov['total_events'] / max(ov['total_cases'], 1):.1f} events / case",
        )
        self.ov_card_mean_ct.set_metrics(
            f"{ov['mean_cycle_time_days']:.1f} days",
            f"Exact: {ov['mean_cycle_time_days']:.4f} days",
        )
        self.ov_card_median_ct.set_metrics(
            f"{ov['median_cycle_time_days']:.1f} d (med)",
            f"Min: {ov['min_cycle_time_days']:.2f} d | Max: {ov['max_cycle_time_days']:.1f} d",
        )
        self.ov_card_timerange.set_metrics(
            ov["min_timestamp"][:10], f"to {ov['max_timestamp'][:10]}"
        )
        self.ov_activity_table.set_dataframe(ov["activity_table"])
        self.ov_cases_table.set_dataframe(bundle.case_stats)

        # Tab 2: Activity & Endpoint Filter
        self.reset_outcome_comparison()
        applied = settings.applied_filters if settings else {}
        self.apply_outcome_filter(applied.get("outcome"))

        # Tab 3: Rework & Resource Filter
        self.apply_rework_filter(applied.get("rework"))

        # Tab 4: Sequence & Follower Filter
        self.apply_sequence_filter(applied.get("sequence"))

        # Tab 5: Duration & Bottlenecks
        self._duration_pending = True
        self._recalculate_fast_slow(applied.get("duration") or (bundle.fast_slow["threshold_days"],))

        # Tab 6: Case Explorer
        with QSignalBlocker(self.explorer_cases_table.table.selectionModel()):
            self.explorer_cases_table.set_dataframe(bundle.case_stats)
        case_id = settings.selected_case if settings else None
        if case_id is None or case_id not in self._case_details.index or not self._select_explorer_case(case_id):
            self._ensure_explorer_selection()

        # Populate the chart and start mining when their tabs are viewed.
        self._applied_discovery = None
        self._last_discovery_parameters = None
        self._initial_discovery_pending = True
        self._initial_discovery_parameters = settings.discovery if settings else None
        self._apply_discovery_result(
            DiscoveryResult(algorithm="", nodes=[], edges=[], table_df=pd.DataFrame())
        )
        self._set_discovery_status("The initial model runs when you open this tab.")
        self.file_lbl.setText(v["file_name"])
        self.dataset_detail.setText(f"{v['total_cases']:,} cases / {v['total_events']:,} events")
        self.dataset_card.setToolTip(v["file_path"])
        self.validation_banner.setToolTip(v["file_path"])
        self.status_lbl.setText(f"{v['status']}  |  {v['total_cases']:,} cases  |  {v['total_events']:,} events  |  UTC")
        self.progress_bar.setValue(100)
        self._populate_visible_tab()
        self._update_job_actions()

    @Slot()
    def _populate_visible_tab(self) -> None:
        if self.bundle is None or self._closing:
            return
        tab = self.tabs.currentWidget()
        if tab is self.duration_tab and self._duration_pending:
            self._populate_fast_slow(self.bundle.fast_slow)
            self._duration_pending = False
        elif tab is self.discovery_tab and self._initial_discovery_pending:
            self.run_discovery_async(self._initial_discovery_parameters)

    def _capture_view_settings(self) -> ViewSettings:
        return ViewSettings(
            combo_text=tuple(combo.currentText() for combo in self._view_combos),
            spin_values=tuple(spin.value() for spin in self._spin_defaults),
            exclude_empty_resources=self.rw_exclude_empty_chk.isChecked(),
            searches=tuple(table.search_input.text() for table in self._search_tables),
            selected_case=self._displayed_case_id,
            applied_filters=self._applied_filter_settings.copy(),
            discovery=self._last_discovery_parameters,
        )

    def _restore_view_settings(self, settings: Optional[ViewSettings]) -> None:
        if settings:
            for combo, value in zip(self._view_combos, settings.combo_text):
                if not value:
                    continue
                index = combo.findText(value, Qt.MatchExactly)
                if index < 0:
                    # Keep the requested value visible when the refreshed log no longer contains it.
                    combo.addItem(value)
                    index = combo.count() - 1
                combo.setCurrentIndex(index)
            for spin, value in zip(self._spin_defaults, settings.spin_values):
                spin.setValue(value)
            self.rw_exclude_empty_chk.setChecked(settings.exclude_empty_resources)
        else:
            for combo, index in self._static_combo_defaults.items():
                combo.setCurrentIndex(index)
            for spin, value in self._spin_defaults.items():
                spin.setValue(value)
            self.rw_exclude_empty_chk.setChecked(True)
        searches = settings.searches if settings else ("",) * len(self._search_tables)
        cases = self.explorer_cases_table
        with QSignalBlocker(cases), QSignalBlocker(cases.table.selectionModel()):
            for table, text in zip(self._search_tables, searches):
                table.set_search(text)

    def _add_filter_status(self, layout: QVBoxLayout, tab: str) -> None:
        label = QLabel()
        label.setWordWrap(True)
        label.setTextFormat(Qt.PlainText)
        self._filter_status_labels[tab] = label
        layout.addWidget(label)

    def _filter_parameters(self, tab: str) -> tuple[Any, ...]:
        if tab == "outcome":
            return (
                self.out_activity_combo.currentText(),
                self.out_mode_combo.currentData() or "contains",
                self.out_lifecycle_combo.currentText() or "All",
            )
        if tab == "rework":
            return (
                self.rw_activity_combo.currentText(), self.rw_lifecycle_combo.currentText() or "complete",
                self.rw_min_spin.value(), bool(self.rw_scope_combo.currentData()),
                self.rw_exclude_empty_chk.isChecked(),
            )
        if tab == "sequence":
            return (
                self.seq_first_combo.currentText(), self.seq_second_combo.currentText(),
                self.seq_rel_combo.currentData() or "eventually_follows",
                self.seq_lifecycle_combo.currentText() or "All",
            )
        return (self.threshold_spin.value(),)

    def _update_filter_status(self, tab: str) -> None:
        applied = self._applied_filter_settings.get(tab)
        if self.bundle is None:
            message = "Open an XES event log to see results."
        elif applied is None:
            message = "No applied result yet."
        elif tab == "duration":
            message = f"Applied threshold {applied[0]:g} days."
        else:
            message = "Showing applied results."
        if tab in self._filter_requests:
            message += " Calculating…"
        elif applied is not None and applied != self._filter_parameters(tab):
            message += " Settings edited. Apply to update."
        self._filter_status_labels[tab].setText(message)

    def _publish_filter_result(
        self, tab: str, parameters: tuple[Any, ...], result: Dict[str, Any]
    ) -> None:
        self._applied_filter_settings[tab] = parameters
        if tab == "outcome":
            self._show_outcome_filter(result)
        elif tab == "rework":
            self._show_rework_filter(result)
        elif tab == "sequence":
            self._show_sequence_filter(result)
        else:
            self._apply_duration_result(result)
        self._update_filter_status(tab)

    def _clear_filter_results(self) -> None:
        self.current_outcome_result = None
        for table in (
            self.out_cases_table, self.rw_cases_table, self.rw_evidence_table,
            self.seq_witness_table,
        ):
            table.set_dataframe(pd.DataFrame())
        for card in (
            self.out_card_rule, self.out_card_cases, self.out_card_mean, self.out_card_med_max,
            self.rw_card_cases, self.rw_card_share, self.rw_card_events, self.rw_card_resources,
            self.seq_card_ans, self.seq_card_count, self.seq_card_denom, self.seq_card_pct,
        ):
            card.set_metrics("-")

    @staticmethod
    def _set_combo_if_exists(
        combo: QComboBox, target: str, fallback: Optional[str] = None
    ) -> None:
        idx = combo.findText(target, Qt.MatchFixedString)
        if idx < 0 and fallback:
            idx = combo.findText(fallback, Qt.MatchFixedString)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    # ------------------------------------------------------------------
    # Tab 2 Handlers (Activity & Endpoint Filter)
    # ------------------------------------------------------------------
    @Slot()
    def apply_outcome_filter(self, parameters: Optional[tuple[Any, ...]] = None) -> None:
        if self.bundle is None or self.worker is not None or self._closing:
            return
        act, mode, lc = parameters or self._filter_parameters("outcome")
        if not act:
            return

        outcome = self.bundle.ex_11_7
        presets = outcome.get("outcome_filters", (outcome.get("accepted_filter"),))
        preset = next((
            result for result in presets
            if result is not None and (act, mode, lc) == (
                result["activity"], result["mode"], result["lifecycle"]
            )
        ), None)
        if preset is not None:
            self._invalidate_filter("outcome")
            self._publish_filter_result("outcome", (act, mode, lc), preset)
            self._update_job_actions()
        else:
            self._queue_filter("outcome", (act, mode, lc), filter_by_activity_rule)

    def _show_outcome_filter(self, res: Dict[str, Any]) -> None:
        self.current_outcome_result = res

        self.out_card_rule.set_metrics(
            res["rule_label"], res["lifecycle_notice"] or f"Lifecycle: {res['lifecycle']}"
        )
        self.out_card_cases.set_metrics(
            f"{res['case_count']:,} cases",
            f"{res['case_pct']:.2f}% of {res['total_cases']:,} cases",
        )
        self.out_card_mean.set_metrics(
            f"{res['mean_cycle_time_days']:.1f} days",
            f"Exact: {res['mean_cycle_time_days']:.4f} days",
        )
        self.out_card_med_max.set_metrics(
            f"{res['median_cycle_time_days']:.1f} d (med)",
            f"Min: {res['min_cycle_time_days']:.2f} d | Max: {res['max_cycle_time_days']:.1f} d",
        )
        self.out_cases_table.set_dataframe(res["cases_table"])

    def pin_current_outcome_filter(self) -> None:
        if not self.current_outcome_result or not self.out_pin_btn.isEnabled():
            return
        r = self.current_outcome_result
        row = {
            "filter_rule": r["rule_label"],
            "activity": r["activity"],
            "lifecycle": r["lifecycle"],
            "case_count": r["case_count"],
            "total_cases": r["total_cases"],
            "case_pct": round(r["case_pct"], 2),
            "mean_cycle_time_days": round(r["mean_cycle_time_days"], 2),
            "median_cycle_time_days": round(r["median_cycle_time_days"], 2),
            "max_cycle_time_days": round(r["max_cycle_time_days"], 2),
        }
        if not any(x["filter_rule"] == row["filter_rule"] for x in self.pinned_outcome_rows):
            self.pinned_outcome_rows.append(row)
        self.out_comparison_table.set_dataframe(pd.DataFrame(self.pinned_outcome_rows))

    def reset_outcome_comparison(self) -> None:
        if not self.bundle:
            return
        base_df = self.bundle.ex_11_7["summary_table"]
        self.pinned_outcome_rows = base_df.to_dict(orient="records")
        self.out_comparison_table.set_dataframe(base_df)

    # ------------------------------------------------------------------
    # Tab 3 Handlers (Rework & Resource Filter)
    # ------------------------------------------------------------------
    @Slot()
    def _sync_rework_resource_options(self) -> None:
        self.rw_exclude_empty_chk.setEnabled(
            self.bundle is not None
            and self.bundle.validation["has_resource"]
            and bool(self.rw_scope_combo.currentData())
        )

    @Slot()
    def apply_rework_filter(self, parameters: Optional[tuple[Any, ...]] = None) -> None:
        if self.bundle is None or self.worker is not None or self._closing:
            return
        act, lc, min_cnt, same_res, excl_empty = parameters or self._filter_parameters("rework")
        if not act:
            return

        preset = self.bundle.ex_11_18 if same_res else self.bundle.ex_11_15
        if (
            act.strip().lower() == preset["activity"].strip().lower()
            and lc.strip().lower() == preset["lifecycle"].strip().lower()
            and min_cnt == preset["min_count"]
            and (not same_res or excl_empty == preset["exclude_empty_resource"])
        ):
            # Presets expose legacy column names. Keep the interactive schema.
            cases_table = preset["cases_table"].rename(columns={
                "complete_count": "matching_occurrences",
                "same_resource_complete_count": "same_resource_occurrences",
                "total_case_completes": "total_case_occurrences",
                "complete_timestamps": "timestamps",
            })
            self._invalidate_filter("rework")
            self._publish_filter_result("rework", (act, lc, min_cnt, same_res, excl_empty), {
                **preset, "cases_table": cases_table, "activity": act, "lifecycle": lc
            })
        else:
            self._queue_filter(
                "rework", (act, lc, min_cnt, same_res, excl_empty), filter_rework_and_resource
            )

    def _show_rework_filter(self, res: Dict[str, Any]) -> None:
        same_res = res["same_resource"]
        min_cnt = res["min_count"]
        lc = res["lifecycle"]
        act = res["activity"]

        scope_str = "Same Resource" if same_res else "Any Resource"
        if same_res and not res["has_resource"]:
            self.rw_card_cases.set_metrics("Unavailable", "Same Resource needs a resource attribute")
        else:
            self.rw_card_cases.set_metrics(
                f"{res['case_count']:,} cases",
                res["lifecycle_notice"] or f"≥ {min_cnt} occurrences ({lc}, {scope_str})",
            )
        self.rw_card_share.set_metrics(
            f"{res['case_pct']:.4f}%",
            f"{res['case_count']:,} / {res['total_cases']:,} cases",
        )
        self.rw_card_events.set_metrics(
            f"{res['evidence_event_count']:,} events",
            f"Activity: {act}",
        )
        if not res["has_resource"]:
            resource_value = "—"
            resource_note = "Resource attribute missing"
        elif not same_res:
            resource_value = f"{res['distinct_resources']:,} known resources"
            resource_note = "Case counts include unidentified resources"
        elif res["resource_exclusion_applied"]:
            resource_value = f"{res['distinct_resources']:,} resources"
            resource_note = "Excluding unidentified resources"
        else:
            resource_value = f"{res['distinct_resources']:,} resource groups"
            resource_note = "Includes unidentified groups"
        self.rw_card_resources.set_metrics(resource_value, resource_note)
        self.rw_cases_table.set_dataframe(res["cases_table"])

        ev_df = res["evidence_events"]
        if not ev_df.empty:
            cols = [
                c
                for c in (
                    "case:concept:name",
                    "time:timestamp",
                    "concept:name",
                    "lifecycle:transition",
                    "org:resource",
                )
                if c in ev_df.columns
            ]
            ev_display = ev_df[cols].rename(columns={"case:concept:name": "case_id"})
        else:
            ev_display = pd.DataFrame()
        self.rw_evidence_table.set_dataframe(ev_display)

    # ------------------------------------------------------------------
    # Tab 4 Handlers (Sequence & Follower Filter)
    # ------------------------------------------------------------------
    def swap_sequence_activities(self) -> None:
        a = self.seq_first_combo.currentIndex()
        b = self.seq_second_combo.currentIndex()
        self.seq_first_combo.setCurrentIndex(b)
        self.seq_second_combo.setCurrentIndex(a)
        self.apply_sequence_filter()

    @Slot()
    def apply_sequence_filter(self, parameters: Optional[tuple[Any, ...]] = None) -> None:
        if self.bundle is None or self.worker is not None or self._closing:
            return
        act_a, act_b, rel, lc = parameters or self._filter_parameters("sequence")
        if not act_a or not act_b:
            return

        preset = self.bundle.ex_11_22
        if (act_a, act_b, rel, lc) == (
            preset["first_activity"], preset["second_activity"],
            preset["relation"], preset["lifecycle"],
        ):
            self._invalidate_filter("sequence")
            self._publish_filter_result("sequence", (act_a, act_b, rel, lc), preset)
        else:
            self._queue_filter(
                "sequence", (act_a, act_b, rel, lc), filter_sequence_relation
            )

    def _show_sequence_filter(self, res: Dict[str, Any]) -> None:
        rel_symbol = "... →" if res["relation"] == "eventually_follows" else "→"
        pattern = f"{res['first_activity']} {rel_symbol} {res['second_activity']} · Lifecycle {res['lifecycle']}"
        self.seq_card_ans.set_metrics(
            res["answer_yes_no"], res["lifecycle_notice"] or pattern
        )
        self.seq_card_count.set_metrics(
            f"{res['case_count']:,} cases", "Matching cases (Numerator)"
        )
        self.seq_card_denom.set_metrics(
            f"{res['denominator_total_cases']:,} cases", "Total cases (Denominator)"
        )
        self.seq_card_pct.set_metrics(
            f"{res['percentage']:.2f}%",
            f"Exact: {res['percentage']:.4f}% ({res['case_count']:,} / {res['denominator_total_cases']:,})",
        )
        self.seq_witness_table.set_dataframe(res["witness_table"])

    # ------------------------------------------------------------------
    # Tab 5 Handlers (Duration & Bottlenecks)
    # ------------------------------------------------------------------
    @Slot()
    def _recalculate_fast_slow(self, parameters: Optional[tuple[Any, ...]] = None) -> None:
        if self.bundle is None or self.worker is not None or self._closing:
            return
        (thresh,) = parameters or self._filter_parameters("duration")
        if thresh == self.bundle.fast_slow["threshold_days"]:
            self._invalidate_filter("duration")
            self._publish_filter_result("duration", (thresh,), self.bundle.fast_slow)
        elif self._duration_defaults is not None and thresh == self._duration_defaults["threshold_days"]:
            self._invalidate_filter("duration")
            self._publish_filter_result("duration", (thresh,), self._duration_defaults)
        else:
            self._queue_filter("duration", (thresh,), analyze_fast_slow)

    def _apply_duration_result(self, fs: Dict[str, Any]) -> None:
        assert self.bundle is not None
        self.bundle.fast_slow = fs
        self._duration_pending = self.tabs.currentWidget() is not self.duration_tab
        if not self._duration_pending:
            self._populate_fast_slow(fs)

    def _populate_fast_slow(self, fs: dict) -> None:
        thresh = fs["threshold_days"]
        threshold_text = f"{thresh:.2f}".rstrip("0").rstrip(".")
        self.cfs_fast.set_metrics(
            f"{fs['fast_count']:,} ({fs['fast_pct']:.1f}%)",
            f"< {threshold_text} days | Mean: {fs['fast_mean_days']:.1f} d",
        )
        self.cfs_slow.set_metrics(
            f"{fs['slow_count']:,} ({fs['slow_pct']:.1f}%)",
            f"≥ {threshold_text} days | Mean: {fs['slow_mean_days']:.1f} d",
        )
        self.cfs_slow_max.set_metrics(
            f"Max {fs['slow_max_days']:.1f} days",
            f"Slow mean: {fs['slow_mean_days']:.1f} days",
        )
        self.cfs_slow_end_cancel.set_metrics(
            f"{fs['slow_end_o_cancelled']:,} cases ({fs['slow_end_o_cancelled_pct']:.1f}%)",
            f"vs {fs['fast_end_o_cancelled']:,} in fast cases",
        )
        self.fs_comp_table.set_dataframe(fs["comparison_table"])
        self.fs_slow_cases_table.set_dataframe(fs["slow_cases_table"])

        if self.bundle is not None and not self.bundle.case_stats.empty:
            if self._threshold_line is None:
                self._build_duration_chart(thresh)
            self._threshold_line.set_xdata([thresh, thresh])
            self._threshold_legend.set_text(f"Threshold = {threshold_text}d")
            _, edges = self._duration_histogram
            lo, hi = min(edges[0], thresh), max(edges[-1], thresh)
            pad = (hi - lo) * 0.05
            self._duration_axis.set_xlim(lo - pad, hi + pad)

            comparison = fs["comparison_table"].head(6).iloc[::-1]
            for column, bars in self._prevalence_bars.items():
                values = comparison[column].tolist()
                for index, bar in enumerate(bars):
                    visible = index < len(values)
                    bar.set_visible(visible)
                    if visible:
                        bar.set_width(values[index])
            labels = [
                activity if len(activity) <= 25 else f"{activity[:24]}…"
                for activity in comparison["activity"]
            ]
            self._prevalence_axis.set_yticks(range(len(comparison)), labels)
            self._prevalence_axis.set_ylim(-0.55, max(0.55, len(comparison) - 0.45))
        self.fs_canvas.draw_idle()

    def _build_duration_chart(self, thresh: float) -> None:
        if self._duration_histogram is None:
            assert self.bundle is not None
            self._duration_histogram = np.histogram(self.bundle.case_stats["duration_days"], bins=50)
        counts, edges = self._duration_histogram
        self._duration_axis = self.fs_fig.add_subplot(211)
        self._prevalence_axis = self.fs_fig.add_subplot(212)
        self.fs_fig.subplots_adjust(left=0.29, right=0.96, top=0.92, bottom=0.11, hspace=0.57)
        self._histogram_artist = self._duration_axis.stairs(counts, edges, fill=True, alpha=0.85)
        self._threshold_line = self._duration_axis.axvline(
            thresh, linestyle="--", linewidth=2, label="Threshold"
        )
        self._duration_axis.set_yscale("log")
        self._duration_axis.set_title("Case Cycle Time Distribution (days)", fontsize=10)
        self._duration_axis.set_ylabel("Cases (log)", fontsize=9)
        self._threshold_legend = self._duration_axis.legend(fontsize=8).get_texts()[0]

        self._prevalence_bars = {
            "slow_case_pct": self._prevalence_axis.barh(
                [i + 0.18 for i in range(6)], [0] * 6,
                height=0.35, label="Slow Cases (%)",
            ),
            "fast_case_pct": self._prevalence_axis.barh(
                [i - 0.18 for i in range(6)], [0] * 6,
                height=0.35, label="Fast Cases (%)",
            ),
        }
        self._prevalence_axis.set_xlim(0, 100)
        self._prevalence_axis.set_title(
            "Top Activities More Frequent in Slow Cases", fontsize=10
        )
        self._prevalence_axis.set_xlabel("% of Cases Containing Activity", fontsize=9)
        self._prevalence_axis.legend(fontsize=8)
        self._style_duration_chart()

    def _style_duration_chart(self) -> None:
        colors = self._colors
        self.fs_fig.set_facecolor(colors["panel"])
        if self._threshold_line is not None:
            self._histogram_artist.set_color(colors["info"])
            self._threshold_line.set_color(colors["danger"])
            for name, bars in self._prevalence_bars.items():
                for bar in bars:
                    bar.set_color(colors["warning" if name == "slow_case_pct" else "info"])
            for axis in (self._duration_axis, self._prevalence_axis):
                axis.set_facecolor(colors["panel"])
                axis.set_axisbelow(True)
                axis.grid(axis="x", linewidth=0.5, color=colors["border"])
                axis.tick_params(colors=colors["secondary"], labelsize=8)
                axis.title.set_color(colors["text"])
                axis.xaxis.label.set_color(colors["secondary"])
                axis.yaxis.label.set_color(colors["secondary"])
                for spine in axis.spines.values():
                    spine.set_color(colors["border"])
                legend = axis.get_legend()
                legend.get_frame().set_facecolor(colors["panel"])
                legend.get_frame().set_edgecolor(colors["border"])
                for label in legend.get_texts():
                    label.set_color(colors["text"])
            legend_line = self._duration_axis.get_legend().get_lines()[0]
            legend_line.set_color(colors["danger"])
            for handle, token in zip(self._prevalence_axis.get_legend().legend_handles, ("warning", "info")):
                handle.set_color(colors[token])
        self.fs_canvas.draw_idle()

    # ------------------------------------------------------------------
    # Tab 6 Handlers (Case Explorer)
    # ------------------------------------------------------------------
    def open_case_in_explorer(self, case_id: str) -> None:
        if self.bundle is None or case_id not in self._case_details.index:
            return
        self.tabs.setCurrentIndex(5)
        self._select_explorer_case(case_id, reveal=True)
        self.explorer_cases_table.table.setFocus()

    def _select_explorer_case(self, case_id: str, *, reveal: bool = False) -> bool:
        cases = self.explorer_cases_table
        row = int(self._case_details.index.get_loc(case_id))
        source_index = cases.model.index(row, 0)
        with QSignalBlocker(cases), QSignalBlocker(cases.table.selectionModel()):
            cases.apply_search()
            index = cases.proxy.mapFromSource(source_index)
            if not index.isValid() and reveal:
                cases.set_search("")
                index = cases.proxy.mapFromSource(source_index)
            if not index.isValid():
                return False
            cases.table.selectRow(index.row())
            cases.table.scrollTo(index)
        self._on_explorer_case_selection_changed()
        return True

    def _ensure_explorer_selection(self) -> None:
        cases = self.explorer_cases_table
        if cases.get_selected_case_id(allow_first=False) is None and cases.proxy.rowCount():
            cases.table.selectRow(0)
        self._on_explorer_case_selection_changed()

    def _on_explorer_case_selection_changed(self) -> None:
        cid = self.explorer_cases_table.get_selected_case_id(allow_first=False)
        if cid:
            self._load_case_trace(cid)
        else:
            self._displayed_case_id = None
            if self.explorer_trace_table.model.rowCount():
                self.explorer_trace_table.set_dataframe(pd.DataFrame())
            message = "Select a case to view its trace."
            if self.bundle is None:
                message = "Open an XES event log to view cases."
            elif not self.explorer_cases_table.proxy.rowCount():
                message = "No cases match the search." if self.explorer_cases_table.search_input.text() else "No cases available."
            self.explorer_case_header.setText(message)

    def _on_explorer_highlight_changed(self) -> None:
        highlights = self._get_active_highlight_set()
        self.explorer_trace_table.model.set_highlight_activities(highlights)
        self._reveal_trace_highlight(highlights)

    def _get_active_highlight_set(self) -> Set[str]:
        if self.explorer_highlight_combo.currentIndex() <= 0:
            return set(DEFAULT_HIGHLIGHT_ACTIVITIES)
        return {self.explorer_highlight_combo.currentText()}

    def _load_case_trace(self, case_id: str) -> None:
        if not self.bundle:
            return
        case_id = str(case_id)
        highlights = self._get_active_highlight_set()
        if case_id == self._displayed_case_id:
            self._reveal_trace_highlight(highlights)
            return
        trace_df = get_case_trace(self.bundle.df, case_id, case_index=self._case_index)
        if case_id in self._case_details.index:
            r = self._case_details.loc[case_id]
            self.explorer_case_header.setText(
                f"<b>Selected Case:</b> <code>{escape(case_id)}</code> | "
                f"<b>Events:</b> {int(r['event_count'])} | "
                f"<b>Cycle Time:</b> {float(r['duration_days']):.2f} days "
                f"({float(r['duration_days']):.4f} d) | "
                f"<b>End Activity:</b> <code>{escape(r['end_activity'])}</code>"
            )
        else:
            self.explorer_case_header.setText(
                f"<b>Selected Case:</b> <code>{escape(case_id)}</code>"
            )

        self._displayed_case_id = case_id
        self.explorer_trace_table.set_dataframe(trace_df, highlight_activities=highlights)
        self._reveal_trace_highlight(highlights)

    def _reveal_trace_highlight(self, highlights: Set[str]) -> None:
        trace = self.explorer_trace_table
        df = trace.model.dataframe()
        if df.empty:
            return
        matches = df["activity"].isin(highlights).to_numpy()
        if matches.any():
            source_index = trace.model.index(int(matches.argmax()), 0)
            proxy_index = trace.proxy.mapFromSource(source_index)
            if proxy_index.isValid():
                trace.table.scrollTo(proxy_index, QAbstractItemView.PositionAtCenter)
                trace.table.selectRow(proxy_index.row())

    # ------------------------------------------------------------------
    # Tab 7 Handlers (Process Discovery & DFG)
    # ------------------------------------------------------------------
    def _sync_discovery_param_visibility(self) -> None:
        algo = self.disc_algo_combo.currentData() or "dfg_frequency"
        show_freq = algo in ("dfg_frequency", "dfg_performance", "heuristics")
        show_dep = algo == "heuristics"
        show_noise = algo in ("inductive_petri", "inductive_tree")

        self.disc_min_freq_group.setVisible(show_freq)
        self.disc_dep_group.setVisible(show_dep)
        self.disc_noise_group.setVisible(show_noise)

    def _get_discovery_params(self) -> DiscoveryParameters:
        return DiscoveryParameters(
            self.disc_algo_combo.currentData() or "dfg_frequency",
            self.disc_lifecycle_combo.currentText() or "complete",
            int(self.disc_variants_spin.value()),
            int(self.disc_min_freq_spin.value()),
            float(self.disc_dep_spin.value()),
            float(self.disc_noise_spin.value()),
        )

    def _invalidate_discovery_request(self) -> None:
        self._discovery_request_id += 1
        self._pending_discovery = None
        if self.discovery_worker is not None:
            self.discovery_worker.requestInterruption()

    def _is_current_discovery_request(self, request: DiscoveryRequest) -> bool:
        return (
            request.dataset_generation == self._dataset_generation
            and request.request_id == self._discovery_request_id
        )

    @Slot()
    def _on_discovery_parameters_changed(self) -> None:
        self._invalidate_discovery_request()
        if self.bundle is not None:
            self._set_discovery_status("Settings edited. Select Discover to apply them.")
        self._update_job_actions()

    def _set_discovery_status(self, message: str) -> None:
        if self._applied_discovery is not None:
            request = self._applied_discovery
            params = request.parameters
            index = self.disc_algo_combo.findData(params.algorithm)
            algorithm = self.disc_algo_combo.itemText(index) or params.algorithm
            variants = str(params.top_k_variants) if params.top_k_variants else "All"
            applied = (
                f"Applied to {os.path.basename(request.file_path)} · {algorithm} · "
                f"Lifecycle {params.lifecycle} · Top variants {variants}"
            )
            if params.algorithm in ("dfg_frequency", "dfg_performance", "heuristics"):
                applied += f" · Min edge frequency {params.min_edge_freq:,}"
            if params.algorithm == "heuristics":
                applied += f" · Dependency {params.dependency_threshold:.2f}"
            if params.algorithm in ("inductive_petri", "inductive_tree"):
                applied += f" · Noise {params.noise_threshold:.2f}"
            message = f"{applied}\n{message}" if message else applied
        self.disc_status_lbl.setText(message)

    @Slot()
    def run_discovery_async(self, parameters: Optional[DiscoveryParameters] = None) -> None:
        if self.bundle is None or self._closing or self.worker is not None:
            return
        if self._pending_discovery is not None or (
            self.discovery_worker is not None
            and self._is_current_discovery_request(self.discovery_worker.request)
        ):
            return

        self._initial_discovery_pending = False
        self._initial_discovery_parameters = None
        self._discovery_request_id += 1
        self._pending_discovery = DiscoveryRequest(
            self._dataset_generation,
            self._discovery_request_id,
            self.bundle.file_path,
            parameters or self._get_discovery_params(),
        )
        if self.discovery_worker is not None:
            self._set_discovery_status("Waiting for the previous discovery job to finish…")
        self._start_pending_discovery()
        self._update_job_actions()

    def _start_pending_discovery(self) -> None:
        request = self._pending_discovery
        if (
            request is None
            or self.bundle is None
            or self.discovery_worker is not None
            or self.worker is not None
            or self._closing
        ):
            return
        self._pending_discovery = None
        self._set_discovery_status("Discovering model…")
        self.discovery_worker = DiscoveryWorker(
            self.bundle.df, request, self
        )
        self.discovery_worker.finished.connect(self._on_discovery_stopped, Qt.QueuedConnection)
        self.discovery_worker.start()

    @Slot()
    def _on_discovery_stopped(self) -> None:
        worker = self.discovery_worker
        if worker is None or self.sender() is not worker:
            return
        self.discovery_worker = None
        result, error = worker.result, worker.error
        worker.result = None
        worker.deleteLater()

        if self._closing:
            self._finish_close_if_idle()
            return
        if self._is_current_discovery_request(worker.request):
            if error is not None:
                self._set_discovery_status(f"Discovery failed: {error}")
            elif result is not None:
                self._apply_discovery_result(result)
                self._last_discovery_parameters = worker.request.parameters
                self._applied_discovery = worker.request if result.nodes else None
                detail = result.notice
                if not result.nodes:
                    detail = f"No model for this selection. {detail}".strip()
                elif worker.request.parameters != self._get_discovery_params():
                    detail = f"{detail} Settings edited. Select Discover to apply them.".strip()
                self._set_discovery_status(detail)
        self._start_pending_discovery()
        self._update_job_actions()

    def _apply_discovery_result(self, res: DiscoveryResult) -> None:
        for index, card in enumerate(self.disc_kpis):
            if index < len(res.kpis):
                title, val, sub = res.kpis[index]
            else:
                title, val, sub = DISCOVERY_KPI_TITLES[index], "-", ""
            card.title_lbl.setText(title.upper())
            card.set_metrics(val, sub)
        self.disc_table.set_dataframe(res.table_df)
        self._graph_summary = (
            (
                f"{len(res.nodes):,} nodes · {len(res.edges):,} edges"
                " · Drag or scroll · Keyboard N/P inspect, +/− zoom, 0 fit"
            )
            if res.nodes else ""
        )
        self.disc_graph_view.render_discovery(res)

    @Slot(bool)
    def _on_graph_build_state(self, building: bool) -> None:
        self.disc_fit_btn.setEnabled(not building)
        self.disc_export_btn.setEnabled(self._can_export() and self._has_displayed_model())
        self.disc_inspect_lbl.setText("Building process graph…" if building else self._graph_summary)

    def _can_export(self) -> bool:
        return (
            self.bundle is not None and self.worker is None and self.export_worker is None
            and not self._closing
        )

    def _has_displayed_model(self) -> bool:
        request = self._applied_discovery
        return (
            request is not None and request.dataset_generation == self._dataset_generation
            and self.disc_graph_view.has_exportable_graph
        )

    def _dataset_export_metadata(self) -> Dict[str, Any]:
        assert self.bundle is not None
        overview = self.bundle.overview
        return {
            "file_name": self.bundle.file_name,
            "case_count": int(overview["total_cases"]),
            "event_count": int(overview["total_events"]),
            "first_timestamp": overview["min_timestamp"],
            "last_timestamp": overview["max_timestamp"],
            "excluded_events": self.bundle.validation.get("quality", {}).get("rejected_events", 0),
        }

    @staticmethod
    def _model_export_settings(request: DiscoveryRequest) -> Dict[str, Any]:
        parameters = request.parameters
        settings = {
            "algorithm": parameters.algorithm,
            "lifecycle": parameters.lifecycle,
            "top_k_variants": parameters.top_k_variants,
        }
        if parameters.algorithm in ("dfg_frequency", "dfg_performance", "heuristics"):
            settings["min_edge_freq"] = parameters.min_edge_freq
        if parameters.algorithm == "heuristics":
            settings["dependency_threshold"] = parameters.dependency_threshold
        if parameters.algorithm in ("inductive_petri", "inductive_tree"):
            settings["noise_threshold"] = parameters.noise_threshold
        return settings

    def _table_export_settings(self, table: SearchableTableWidget) -> Dict[str, Any]:
        for tables, tab, fields in (
            ((self.out_cases_table,), "outcome", ("activity", "mode", "lifecycle")),
            ((self.rw_cases_table, self.rw_evidence_table), "rework",
             ("activity", "lifecycle", "min_count", "same_resource", "exclude_empty_resource")),
            ((self.seq_witness_table,), "sequence",
             ("first_activity", "second_activity", "relation", "lifecycle")),
            ((self.fs_comp_table, self.fs_slow_cases_table), "duration", ("threshold_days",)),
        ):
            if table in tables:
                applied = self._applied_filter_settings.get(tab, ())
                settings = dict(zip(fields, applied))
                if tab == "rework" and applied:
                    settings["exclude_empty_resource"] = bool(
                        settings["same_resource"] and settings["exclude_empty_resource"]
                        and self.bundle is not None and self.bundle.validation["has_resource"]
                    )
                return {"source": "interactive_filter", "filter": tab, "settings": settings}
        if table is self.out_comparison_table:
            return {"source": "exercise_presets_and_pinned_filters", "settings": "Rules in CSV rows"}
        if table is self.explorer_trace_table:
            return {"source": "case_trace", "settings": {"case_id": self._displayed_case_id}}
        if table is self.disc_table and self._applied_discovery is not None:
            return {"source": "discovery", "settings": self._model_export_settings(self._applied_discovery)}
        return {"source": "active_log", "settings": {}}

    @Slot(object)
    def _export_table_csv(self, table: SearchableTableWidget) -> None:
        if not self._can_export():
            return
        table.apply_search()
        frame = table.model.dataframe()
        if frame.empty:
            QMessageBox.information(self, "Export CSV", "No table rows to export.")
            return
        generation = self._dataset_generation
        choices = {
            "Visible rows - Exact CSV (*.csv)": (True, False),
            "Visible rows - Spreadsheet-protected CSV (*.csv)": (True, True),
            "All rows - Exact CSV (*.csv)": (False, False),
            "All rows - Spreadsheet-protected CSV (*.csv)": (False, True),
        }
        path, option = QFileDialog.getSaveFileName(
            self, "Export Table to CSV", "analysis_table.csv",
            ";;".join(choices), next(iter(choices)),
        )
        if not path or not self._can_export():
            return
        if generation != self._dataset_generation or frame is not table.model.dataframe():
            QMessageBox.information(self, "Export CSV", "The displayed table changed. Export it again.")
            return
        if option not in choices:
            QMessageBox.information(self, "Export CSV", "Choose a row scope and CSV format to export.")
            return
        visible_only, protected = choices[option]
        if visible_only and not table.proxy.rowCount():
            QMessageBox.information(self, "Export CSV", "No visible rows. Clear the search or choose All rows.")
            return
        positions = table.export_row_order(visible_only)
        sort_column = table.proxy.sortColumn()
        metadata = {
            "report": "table",
            "table": table.title,
            "dataset": self._dataset_export_metadata(),
            **self._table_export_settings(table),
            "row_scope": "visible_rows" if visible_only else "all_rows",
            "rows_exported": len(frame) if positions is None else len(positions),
            "search": table._applied_search,
            "sort": {
                "column": str(frame.columns[sort_column]) if sort_column >= 0 else None,
                "order": "ascending" if table.proxy.sortOrder() == Qt.AscendingOrder else "descending",
            },
        }

        def save() -> Path | None:
            # Table updates replace the frame. Captured indices also survive later proxy changes.
            snapshot = frame if positions is None else frame.iloc[positions]
            return export_dataframe_csv(
                snapshot, path, provenance=metadata, spreadsheet_protected=protected
            )

        self._start_export(path, save)

    def _export_discovery_png(self) -> None:
        request = self._applied_discovery
        if not self._can_export() or request is None or not self._has_displayed_model():
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Process Model PNG",
            f"{request.parameters.algorithm}.png",
            "PNG Image (*.png)",
        )
        if not path or not self._can_export():
            return
        if request is not self._applied_discovery or not self._has_displayed_model():
            QMessageBox.information(self, "Export PNG", "The displayed model changed. Export it again.")
            return
        try:
            img = self.disc_graph_view.snapshot_png({
                "report": "process_model",
                "dataset": self._dataset_export_metadata(),
                "settings": self._model_export_settings(request),
            })
        except (ValueError, OSError) as exc:
            QMessageBox.critical(self, "Export failed", str(exc))
            return
        self._start_export(path, partial(save_png_image, img, path))

    def export_all_summary(self) -> None:
        bundle = self.bundle
        if bundle is None or not self._can_export():
            return
        rows = build_overall_summary_rows(bundle)
        metadata = {
            "report": "exercise_summary",
            "dataset": self._dataset_export_metadata(),
            "row_scope": "all_summary_rows",
            "rows_exported": len(rows),
            "sections": {
                "activity_endpoint": "exercise_presets",
                "rework": "exercise_presets",
                "sequence": "exercise_preset",
                "duration": {
                    "source": "applied_split",
                    "threshold_days": float(bundle.fast_slow["threshold_days"]),
                },
            },
        }
        exact = "Exact CSV (*.csv)"
        protected = "Spreadsheet-protected CSV (*.csv)"
        path, option = QFileDialog.getSaveFileName(
            self, "Export Exercise Summary with Applied Duration Split",
            "event_log_summary.csv", f"{exact};;{protected}", exact,
        )
        if path and option in (exact, protected) and self._can_export():
            self._start_export(path, partial(
                export_summary_rows, rows, path, provenance=metadata,
                spreadsheet_protected=option == protected,
            ))

    def _start_export(self, path: str, save: Callable[[], Path | None]) -> None:
        if not self._can_export():
            return
        self.export_worker = ExportWorker(path, save, self)
        self.export_worker.finished.connect(self._on_export_stopped, Qt.QueuedConnection)
        self.statusBar().showMessage(f"Saving {Path(path).name}…")
        self._update_job_actions()
        self.export_worker.start()

    @Slot()
    def _on_export_stopped(self) -> None:
        worker = self.export_worker
        if worker is None or self.sender() is not worker:
            return
        self.export_worker = None
        path, companion, error = worker.destination, worker.companion, worker.error
        worker.deleteLater()
        self.statusBar().clearMessage()
        if self._closing and error is None:
            self._finish_close_if_idle()
            return
        if self._closing:
            self._closing = False
            self.tabs.setEnabled(True)
            self.status_lbl.setText("Export failed.")
        self._update_job_actions()
        if error is not None:
            QMessageBox.critical(self, "Export failed", f"Could not save {path}.\n\n{error}")
        else:
            message = f"Saved to:\n{path}"
            if companion is not None:
                message += f"\n\nProvenance:\n{companion}"
            QMessageBox.information(self, "Export complete", message)

    def show_about_dialog(self) -> None:
        env = get_environment_info()
        lines = [f"<b>{k}:</b> {v}" for k, v in env.items()]
        QMessageBox.information(
            self,
            "About & Runtime Environment",
            "<h3>PM4Py Process Mining & Event Log Explorer</h3>"
            "<p>Interactive desktop analytics built with Python, PM4Py, pandas, Matplotlib, and PySide6.</p>"
            "<p>" + "<br>".join(lines) + "</p>",
        )


def launch_app(initial_xes: Optional[str] = None) -> int:
    """Launch the desktop application."""
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyle("Fusion")
    win = MainWindow(
        initial_xes=initial_xes, settings=QSettings("PM4Py Explorer", "Workbench"),
        application_theme=True,
    )
    win.show()
    return app.exec()
