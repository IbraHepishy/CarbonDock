"""Sortable QTableWidget helpers with numeric/scientific sort keys."""

from __future__ import annotations

from typing import Any

try:
    from PySide6.QtWidgets import QTableWidgetItem as _QTableWidgetItem
except ImportError:  # pragma: no cover - headless environments without PySide6
    _QTableWidgetItem = object  # type: ignore[misc, assignment]

_KI_UNIT_SCALE: dict[str, float] = {
    "pM": 1e-12,
    "nM": 1e-9,
    "uM": 1e-6,
    "mM": 1e-3,
    "M": 1.0,
}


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
