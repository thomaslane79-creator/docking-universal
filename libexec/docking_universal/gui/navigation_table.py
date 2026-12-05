"""Candidate navigation without moving text that is already on screen."""

import math

from .qt import QtCore, QtWidgets


class NumericTableItem(QtWidgets.QTableWidgetItem):
    """Sort the underlying number while keeping the original display text."""

    def __lt__(self, other):
        def key(item):
            try:
                number = float(item.data(QtCore.Qt.ItemDataRole.UserRole + 1))
                if math.isfinite(number):
                    return 0, number
            except (TypeError, ValueError):
                pass
            return 1, item.text().casefold()

        return key(self) < key(other)


def numeric_cell(value, text=None):
    item = NumericTableItem(str(value) if text is None else text)
    item.setData(QtCore.Qt.ItemDataRole.UserRole + 1, value)
    return item


def enable_table_sorting(table, *, show_row_numbers=False):
    """Keep the initial record order until a column header is clicked."""
    table.verticalHeader().setVisible(show_row_numbers)
    table.horizontalHeader().setSortIndicator(-1, QtCore.Qt.SortOrder.AscendingOrder)
    table.setSortingEnabled(True)


class NavigationTable(QtWidgets.QTableWidget):
    def scrollTo(self, index, hint=QtWidgets.QAbstractItemView.ScrollHint.EnsureVisible):
        # Qt also invokes this on selection/focus changes. A partially visible
        # cell can already be clicked; ensuring its entire row/column is visible
        # shifts the list under the pointer, especially with clipped long text.
        if (hint == QtWidgets.QAbstractItemView.ScrollHint.EnsureVisible
                and self.visualRect(index).intersects(self.viewport().rect())):
            return
        super().scrollTo(index, hint)
