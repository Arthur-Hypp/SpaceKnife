"""Directory ranking and the read-only file changes view."""
from __future__ import annotations

import ctypes
from datetime import date
from functools import partial
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QHeaderView, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

import datafeed


def _new_cell(text: str, alignment=Qt.AlignLeft) -> QTableWidgetItem:
    cell = QTableWidgetItem(text)
    cell.setTextAlignment(alignment | Qt.AlignVCenter)
    cell.setToolTip(text)
    return cell


class StorageTable(QTableWidget):
    def __init__(self, headers, widths, accessible_name, parent=None):
        super().__init__(0, len(headers), parent)
        self.setObjectName("storageTable")
        self.setAccessibleName(accessible_name)
        self.setHorizontalHeaderLabels(headers)
        self.setSelectionBehavior(QTableWidget.SelectRows)
        self.setSelectionMode(QTableWidget.SingleSelection)
        self.setEditTriggers(QTableWidget.NoEditTriggers)
        self.setTextElideMode(Qt.ElideMiddle)
        self.setTabKeyNavigation(False)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(30)
        header = self.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for column, width in enumerate(widths, 1):
            self.setColumnWidth(column, width)


class GrowthTable(StorageTable):
    def __init__(self, parent=None):
        super().__init__(("目录", "增长量", "增长事件"), (108, 88), "今日目录增长排行", parent)
        for column in (1, 2):
            self.horizontalHeaderItem(column).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._items = []

    def selected_directory(self) -> str:
        rows = self.selectionModel().selectedRows()
        return rows[0].data() if rows else ""

    def mousePressEvent(self, event):  # noqa: N802
        super().mousePressEvent(event)
        if event.button() == Qt.LeftButton and not self.indexAt(event.position().toPoint()).isValid():
            self.selectionModel().clear()
            self.clearFocus()

    def focusInEvent(self, event):  # noqa: N802
        super().focusInEvent(event)
        if (event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
                and self.rowCount() and not self.currentIndex().isValid()):
            self.setCurrentCell(0, 0)

    def set_items(self, items: list[datafeed.DirGrowth]) -> None:
        if items == self._items:
            return
        selected = self.selected_directory()
        scroll = self.verticalScrollBar().value()
        self._items = list(items)
        self.setRowCount(len(items))
        selected_row = None
        for row, item in enumerate(items):
            self.setItem(row, 0, _new_cell(item.path))
            self.setItem(row, 1, _new_cell(datafeed.size(item.delta, True), Qt.AlignRight))
            self.setItem(row, 2, _new_cell(f"{item.events:,}", Qt.AlignRight))
            if item.path == selected:
                selected_row = row
        self.verticalScrollBar().setValue(scroll)
        if selected_row is not None:
            self.setCurrentCell(selected_row, 0)
            self.scrollToItem(self.item(selected_row, 0))
        else:
            self.selectionModel().clear()


_OPERATION_NAMES = {
    "CREATE": "新建", "EXTEND": "增长", "DELETE": "删除",
    "TRUNCATE": "缩减", "RENAME": "重命名", "OVERWRITE": "覆盖",
}
_PAGE_SIZE = 100


def _window_text(change: datafeed.FileChange, compact: bool = False) -> str:
    start, end = change.window_start, change.window_end
    if start and end:
        if compact and start[:10] == end[:10]:
            return f"{start[11:19]} – {end[11:19]}"
        if compact:
            return f"{start[5:19]} – {end[5:19]}"
        return f"{start} – {end}"
    return "未记录完整区间"


def _select_in_explorer(path: Path) -> bool:
    """Select the item by its Shell ID, keeping the file itself unopened."""
    from ctypes import wintypes

    shell = ctypes.windll.shell32
    ole = ctypes.windll.ole32
    parse = shell.SHParseDisplayName
    parse.argtypes = (wintypes.LPCWSTR, ctypes.c_void_p,
                      ctypes.POINTER(ctypes.c_void_p), wintypes.DWORD, ctypes.c_void_p)
    select = shell.SHOpenFolderAndSelectItems
    select.argtypes = (ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, wintypes.DWORD)
    ole.CoTaskMemFree.argtypes = (ctypes.c_void_p,)
    ole.CoTaskMemFree.restype = None

    initialized = ole.CoInitialize(None)
    if initialized < 0 and initialized != ctypes.c_long(0x80010106).value:
        return False
    item = ctypes.c_void_p()
    try:
        if parse(str(path), None, ctypes.byref(item), 0, None) < 0 or not item:
            return False
        return select(item, 0, None, 0) >= 0
    finally:
        if item:
            ole.CoTaskMemFree(item)
        if initialized >= 0:
            ole.CoUninitialize()


class _QuerySignals(QObject):
    finished = Signal(int, object)
    located = Signal(int, str, str)


def _locate_path(signals: _QuerySignals, request: int, text: str) -> None:
    path = Path(text)
    message = "资源管理器未能定位该文件，可以复制完整路径"
    try:
        if not path.is_absolute() or not path.exists():
            message = "该路径已不存在或不可访问，可以复制记录中的路径"
        elif _select_in_explorer(path):
            message = "已在资源管理器中定位文件"
    except (OSError, AttributeError, ValueError):
        pass
    signals.located.emit(request, text, message)


def _read_page(signals: _QuerySignals, request: int, db: Path, directory: str,
               day: date, page: int, last_event_id: int | None,
               snapshot_id: int | None) -> None:
    try:
        result = datafeed.load_file_changes(db, directory, day, page * _PAGE_SIZE,
                                            _PAGE_SIZE, last_event_id, snapshot_id)
    except Exception as exc:
        result = str(exc) or type(exc).__name__
    signals.finished.emit(request, result)


class FileChangesPage(QWidget):
    back_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._signals = _QuerySignals()
        self._signals.finished.connect(self._show_result)
        self._signals.located.connect(self._show_locate_result)
        self._request = 0
        self._page = 0
        self._last_event_id = None
        self._snapshot_id = None
        self._rows: list[datafeed.FileChange] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        header = QHBoxLayout()
        self.back = self._button("返回概览", lambda: self.back_requested.emit())
        header.addWidget(self.back)
        title = QLabel("文件增长明细")
        title.setStyleSheet("font-size:18px; font-weight:bold;")
        header.addWidget(title, 1)
        self.day_label = QLabel()
        header.addWidget(self.day_label)
        layout.addLayout(header)

        self.directory_path = self._path_field("当前目录完整路径")
        layout.addWidget(self.directory_path)
        self.table = StorageTable(("文件路径", "空间变化", "操作", "时间与来源"),
                                  (115, 86, 252), "当前目录的文件变化")
        self.table.horizontalHeaderItem(1).setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.table.setAccessibleDescription("显示最近一次完整扫描中仍在此目录的文件增长，按增长量从大到小排列")
        self.table.itemSelectionChanged.connect(self._show_selection)
        layout.addWidget(self.table, 1)

        pages = QHBoxLayout()
        self.page_status = QLabel()
        self.page_status.setTextFormat(Qt.PlainText)
        self.page_status.setWordWrap(True)
        pages.addWidget(self.page_status, 1)
        self.retry = self._button("重试", lambda: self._load(self._page))
        self.previous = self._button("上一页", lambda: self._load(self._page - 1))
        self.next = self._button("下一页", lambda: self._load(self._page + 1))
        for button in (self.retry, self.previous, self.next):
            pages.addWidget(button)
        layout.addLayout(pages)

        actions = QHBoxLayout()
        self.selected_path = self._path_field("选中文件完整路径")
        self.selected_path.setPlaceholderText("选择一条记录查看完整路径")
        self.copy = self._button("复制路径", self._copy_path)
        self.locate = self._button("在资源管理器定位", self._locate_file)
        actions.addWidget(self.selected_path, 1)
        actions.addWidget(self.copy)
        actions.addWidget(self.locate)
        layout.addLayout(actions)
        self.selection_summary = QLabel()
        self.selection_summary.setTextFormat(Qt.PlainText)
        self.selection_summary.setWordWrap(True)
        self.selection_summary.setMinimumHeight(34)
        layout.addWidget(self.selection_summary)

        escape = QShortcut(QKeySequence(Qt.Key_Escape), self)
        escape.setContext(Qt.WidgetWithChildrenShortcut)
        escape.activated.connect(self.back_requested.emit)
        copy = QShortcut(QKeySequence(QKeySequence.Copy), self.table)
        copy.setContext(Qt.WidgetShortcut)
        copy.activated.connect(self._copy_path)

    @staticmethod
    def _button(text, callback) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("ghost")
        button.clicked.connect(callback)
        return button

    @staticmethod
    def _path_field(name) -> QLineEdit:
        line = QLineEdit()
        line.setReadOnly(True)
        line.setAccessibleName(name)
        return line

    def open_directory(self, db: Path, day: date, directory: str) -> None:
        self._db, self._day, self._directory = db, day, directory
        self._last_event_id = None
        self._snapshot_id = None
        self.day_label.setText(day.isoformat())
        self.directory_path.setText(directory)
        self.directory_path.home(False)
        self._load(0)
        self.table.setFocus()

    def _load(self, page: int) -> None:
        self._request += 1
        self._page = page
        self._rows = []
        self.table.setRowCount(0)
        self._show_selection()
        self.page_status.setText("正在读取留存文件的增长记录…")
        self.retry.hide()
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        read = partial(_read_page, self._signals, self._request, self._db,
                       self._directory, self._day, page, self._last_event_id,
                       self._snapshot_id)
        QThreadPool.globalInstance().start(QRunnable.create(read))

    def _show_result(self, request: int, result) -> None:
        if request != self._request:
            return
        if isinstance(result, str):
            self.page_status.setText(f"读取失败 · {result}")
            self.retry.show()
            self.previous.setEnabled(self._page > 0)
            return

        if self._snapshot_id is not None and self._snapshot_id != result.snapshot_id:
            self._page = 0
        self._snapshot_id = result.snapshot_id
        self._last_event_id = result.last_event_id
        self._rows = result.rows
        self.table.setRowCount(len(self._rows))
        for row, change in enumerate(self._rows):
            window = _window_text(change)
            if change.usn_local:
                time = f"USN · {change.usn_local[11:19]}"
                if change.usn_local[:10] != self._day.isoformat():
                    time = f"USN · {change.usn_local[5:19]}"
                time_detail = f"USN 记录 {change.usn_local}\n采样区间 {window}"
            else:
                time = f"快照 · {_window_text(change, compact=True)}"
                time_detail = f"采样区间 {window}"
            time_cell = _new_cell(time)
            time_cell.setToolTip(time_detail)
            delta_cell = _new_cell(datafeed.size(change.delta, True), Qt.AlignRight)
            delta_cell.setToolTip(f"{change.delta:+,} 字节 · 分配空间变化")
            cells = (_new_cell(change.path or "路径未记录"), delta_cell,
                     _new_cell(_OPERATION_NAMES.get(change.operation, change.operation or "未知")),
                     time_cell)
            for column, cell in enumerate(cells):
                self.table.setItem(row, column, cell)
        self.previous.setEnabled(self._page > 0)
        self.next.setEnabled(result.has_more)
        if self._rows:
            self.page_status.setText(f"第 {self._page + 1} 页 · {len(self._rows)} 条 · 最近一次完整扫描留存")
            self.table.setCurrentCell(0, 0)
        elif not result.snapshot_id:
            self.page_status.setText("完成一次完整扫描后即可查看留存文件的增长明细")
        else:
            self.page_status.setText("该页暂无记录" if self._page else "这个目录当天暂无留存文件的增长记录")
        self._show_selection()

    def _selected_change(self) -> datafeed.FileChange | None:
        row = self.table.currentRow()
        return self._rows[row] if 0 <= row < len(self._rows) else None

    def _show_selection(self) -> None:
        change = self._selected_change()
        path = change.path if change else ""
        self.selected_path.setText(path)
        self.selected_path.home(False)
        self.copy.setEnabled(bool(path))
        self.locate.setEnabled(bool(path))
        if change is None:
            self.selection_summary.clear()
            return
        summary = f"{change.delta:+,} 字节 · 采样区间 {_window_text(change)}"
        if change.usn_local:
            summary += f" · USN 记录 {change.usn_local}"
        self.selection_summary.setText(summary)

    def _copy_path(self) -> None:
        path = self.selected_path.text()
        if path:
            QApplication.clipboard().setText(path)
            self.selection_summary.setText("已复制完整文件路径")

    def _locate_file(self) -> None:
        path = self.selected_path.text()
        if not path:
            return
        self.locate.setEnabled(False)
        self.selection_summary.setText("正在资源管理器中定位…")
        locate = partial(_locate_path, self._signals, self._request, path)
        QThreadPool.globalInstance().start(QRunnable.create(locate))

    def _show_locate_result(self, request: int, path: str, message: str) -> None:
        if request == self._request and path == self.selected_path.text():
            self.locate.setEnabled(True)
            self.selection_summary.setText(message)
