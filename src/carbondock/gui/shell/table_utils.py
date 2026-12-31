"""Sortable QTableWidget helpers with numeric/scientific sort keys and adaptive column sizing."""

from __future__ import annotations

from typing import Any

try:
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QHeaderView, QTableWidget, QTableWidgetItem as _QTableWidgetItem
except ImportError:  # pragma: no cover - headless environments without PySide6
    QEvent = None  # type: ignore[misc, assignment]
    QObject = object  # type: ignore[misc, assignment]
    QHeaderView = None  # type: ignore[misc, assignment]
    QTableWidget = None  # type: ignore[misc, assignment]
    _QTableWidgetItem = object  # type: ignore[misc, assignment]

_KI_UNIT_SCALE: dict[str, float] = {
    "pM": 1e-12,
    "nM": 1e-9,
    "uM": 1e-6,
    "mM": 1e-3,
    "M": 1.0,
}

_CONTROLLER_ATTR = "_carbondock_adaptive_col_ctrl"


def ki_to_molar(value: float | None, unit: str) -> float | None:
    """Convert an estimated Ki value + unit string into molar units for sorting."""
    if value is None:
        return None
    scale = _KI_UNIT_SCALE.get((unit or "").strip())
    if scale is None:
        return float(value)
    return float(value) * scale


def make_sort_key(value: Any, text: str = "") -> tuple[int, float, str]:
    """Build a homogeneous `(group, number, text)` sort key that never raises TypeError."""
    if value is None:
        return (2, 0.0, "")
    if isinstance(value, bool):
        return (0, 1.0 if value else 0.0, "")
    if isinstance(value, (int, float)):
        return (0, float(value), "")
    if isinstance(value, tuple) and len(value) >= 2:
        num, label = value[0], value[1]
        if isinstance(num, (int, float)):
            return (0, float(num), str(label).casefold())
        return (1, 0.0, f"{num} {label}".casefold())
    if isinstance(value, str):
        return (1, 0.0, value.casefold())
    return (1, 0.0, text.casefold())


class SortableTableWidgetItem(_QTableWidgetItem):  # type: ignore[valid-type, misc]
    """QTableWidgetItem that sorts by a typed scientific sort key instead of lexicographic text."""

    def __init__(self, text: str = "", sort_value: Any = None) -> None:
        super().__init__(text)
        self._sort_key = make_sort_key(sort_value, text)

    def __lt__(self, other: object) -> bool:
        if isinstance(other, SortableTableWidgetItem):
            return self._sort_key < other._sort_key
        return super().__lt__(other)  # type: ignore[misc, return-value]


class _AdaptiveTableColumnController(QObject):  # type: ignore[valid-type, misc]
    """Parented controller that keeps table columns content-fitted and widens them equally on extra space."""

    def __init__(
        self,
        table: Any,
        *,
        padding: int = 14,
        min_widths: dict[int, int] | None = None,
        max_widths: dict[int, int] | None = None,
        skip_cols: set[int] | None = None,
    ) -> None:
        super().__init__(table)
        self.table = table
        self.padding = int(padding)
        self.min_widths: dict[int, int] = dict(min_widths or {})
        self.max_widths: dict[int, int] = dict(max_widths or {})
        self.skip_cols: set[int] = set(skip_cols or ())
        self._base_widths: list[int] = []
        self._applying = False
        self._user_resized = False
        self._last_avail = -1

        header = table.horizontalHeader()
        header.sectionResized.connect(self._on_section_resized)
        viewport = table.viewport()
        if viewport is not None:
            viewport.installEventFilter(self)
        table.installEventFilter(self)

    def update_options(
        self,
        *,
        padding: int | None = None,
        min_widths: dict[int, int] | None = None,
        max_widths: dict[int, int] | None = None,
        skip_cols: set[int] | None = None,
    ) -> None:
        if padding is not None:
            self.padding = int(padding)
        if min_widths is not None:
            self.min_widths = dict(min_widths)
        if max_widths is not None:
            self.max_widths = dict(max_widths)
        if skip_cols is not None:
            self.skip_cols = set(skip_cols)

    def _on_section_resized(self, _logical_index: int, _old_size: int, _new_size: int) -> None:
        if not self._applying:
            self._user_resized = True

    def eventFilter(self, watched: Any, event: Any) -> bool:
        if QEvent is not None and event is not None:
            etype = event.type()
            if etype in (QEvent.Type.Resize, QEvent.Type.Show):
                if not self._applying and not self._user_resized:
                    if self._base_widths and len(self._base_widths) == self.table.columnCount():
                        vp = self.table.viewport()
                        avail = vp.width() if vp is not None else 0
                        if avail > 0 and avail != self._last_avail:
                            self.apply_widths(avail)
                    else:
                        self.refit()
        return super().eventFilter(watched, event)  # type: ignore[misc, no-any-return]

    def measure_base_widths(self) -> list[int]:
        tbl = self.table
        header = tbl.horizontalHeader()
        col_count = tbl.columnCount()
        row_count = tbl.rowCount()
        fm = header.fontMetrics()
        sort_extra = 36 if tbl.isSortingEnabled() else 24

        base: list[int] = []
        for col in range(col_count):
            if col in self.skip_cols or tbl.isColumnHidden(col):
                base.append(0)
                continue

            # Ensure horizontal header text never clips even with 0 rows or unpolished offscreen style.
            hdr_item = tbl.horizontalHeaderItem(col)
            hdr_text = hdr_item.text() if hdr_item is not None else ""
            if not hdr_text and tbl.model() is not None:
                raw_hdr = tbl.model().headerData(col, header.orientation())
                hdr_text = str(raw_hdr) if raw_hdr is not None else ""
            hdr_text_w = (fm.horizontalAdvance(hdr_text) + sort_extra) if hdr_text else 0
            hdr_hint_w = max(0, header.sectionSizeHint(col))

            content_w = max(0, tbl.sizeHintForColumn(col))
            # Measure embedded cellWidgets (buttons, combos, pills) since sizeHintForColumn ignores them.
            for r in range(row_count):
                if tbl.isRowHidden(r):
                    continue
                w = tbl.cellWidget(r, col)
                if w is not None:
                    cw = max(w.sizeHint().width(), w.minimumSizeHint().width())
                    if cw > content_w:
                        content_w = cw

            width = max(hdr_text_w, hdr_hint_w, content_w + self.padding)
            if col in self.min_widths:
                width = max(width, int(self.min_widths[col]))
            if col in self.max_widths:
                width = min(width, int(self.max_widths[col]))
            base.append(int(max(0, width)))
        return base

    def apply_widths(self, avail: int | None = None) -> list[int]:
        tbl = self.table
        header = tbl.horizontalHeader()
        col_count = tbl.columnCount()
        if avail is None:
            vp = tbl.viewport()
            eff_avail = int(vp.width()) if vp is not None else 0
        else:
            eff_avail = int(avail)

        if len(self._base_widths) != col_count:
            self._base_widths = self.measure_base_widths()

        visible_cols = [c for c in range(col_count) if c not in self.skip_cols and not tbl.isColumnHidden(c)]
        content_total = sum(self._base_widths[c] for c in visible_cols)
        final_widths = list(self._base_widths)

        if eff_avail > content_total and visible_cols:
            extra = eff_avail - content_total
            per_col, rem = divmod(extra, len(visible_cols))
            for idx, col in enumerate(visible_cols):
                final_widths[col] = self._base_widths[col] + per_col + (1 if idx < rem else 0)

        self._applying = True
        try:
            header.setStretchLastSection(False)
            if QHeaderView is not None:
                for col in range(col_count):
                    if header.sectionResizeMode(col) != QHeaderView.ResizeMode.Interactive:
                        header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            for col in visible_cols:
                tbl.setColumnWidth(col, final_widths[col])
            self._last_avail = eff_avail
        finally:
            self._applying = False
        return final_widths

    def refit(self) -> list[int]:
        self._user_resized = False
        self._base_widths = self.measure_base_widths()
        self._last_avail = -1
        return self.apply_widths()


def _get_or_install_controller(
    table: Any,
    *,
    padding: int = 14,
    min_widths: dict[int, int] | None = None,
    max_widths: dict[int, int] | None = None,
    skip_cols: set[int] | None = None,
) -> _AdaptiveTableColumnController:
    ctrl = getattr(table, _CONTROLLER_ATTR, None)
    if isinstance(ctrl, _AdaptiveTableColumnController):
        ctrl.update_options(
            padding=padding,
            min_widths=min_widths,
            max_widths=max_widths,
            skip_cols=skip_cols,
        )
        return ctrl
    ctrl = _AdaptiveTableColumnController(
        table,
        padding=padding,
        min_widths=min_widths,
        max_widths=max_widths,
        skip_cols=skip_cols,
    )
    setattr(table, _CONTROLLER_ATTR, ctrl)
    return ctrl


def install_adaptive_table_columns(
    table: Any,
    *,
    padding: int = 14,
    min_widths: dict[int, int] | None = None,
    max_widths: dict[int, int] | None = None,
    skip_cols: set[int] | None = None,
) -> None:
    """Attach adaptive content-fit + equal-expansion column sizing to a QTableWidget."""
    if QTableWidget is None or QHeaderView is None:
        return
    ctrl = _get_or_install_controller(
        table,
        padding=padding,
        min_widths=min_widths,
        max_widths=max_widths,
        skip_cols=skip_cols,
    )
    header = table.horizontalHeader()
    ctrl._applying = True
    try:
        header.setStretchLastSection(False)
        for col in range(table.columnCount()):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
    finally:
        ctrl._applying = False


def fit_adaptive_table_columns(
    table: Any,
    *,
    padding: int = 14,
    min_widths: dict[int, int] | None = None,
    max_widths: dict[int, int] | None = None,
    skip_cols: set[int] | None = None,
) -> list[int]:
    """Size every visible column to its content, widening all visible columns equally if viewport is wider."""
    if QTableWidget is None or QHeaderView is None:
        return []
    ctrl = _get_or_install_controller(
        table,
        padding=padding,
        min_widths=min_widths,
        max_widths=max_widths,
        skip_cols=skip_cols,
    )
    return ctrl.refit()
