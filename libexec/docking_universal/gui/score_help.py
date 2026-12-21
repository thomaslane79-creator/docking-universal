"""Open the validation note for the score actually shown."""
import math

from .explanations import ExplanationWindow
from .qt import QtCore, QtGui, QtWidgets
from ..score_guidance import GUIDES


SCORE_GUIDE_ROLE = QtCore.Qt.ItemDataRole.UserRole + 6


class ScoreHeader(QtWidgets.QHeaderView):
    """Open help from linked headings and keep their numeric sort on Shift-click."""

    explanationRequested = QtCore.pyqtSignal(object)

    def __init__(self, table):
        super().__init__(QtCore.Qt.Orientation.Horizontal, table)
        self._table = table
        self._help_section = -1
        self.setMouseTracking(True)

    def _help_item(self, section):
        if section >= 0:
            item = self._table.horizontalHeaderItem(section)
            if item is not None and item.data(SCORE_GUIDE_ROLE):
                return item
        return None

    def initStyleOptionForIndex(self, option, section):
        super().initStyleOptionForIndex(option, section)
        if self._help_item(section) is not None:
            option.sortIndicator = QtWidgets.QStyleOptionHeader.SortIndicator.None_

    def paintSection(self, painter, rect, section):
        super().paintSection(painter, rect, section)
        if (not rect.isValid() or not self.isSortIndicatorShown() or self.sortIndicatorSection() != section
                or self._help_item(section) is None):
            return
        # Draw the indicator above the text so a compact heading stays readable.
        ascending = self.sortIndicatorOrder() == QtCore.Qt.SortOrder.AscendingOrder
        left, top = rect.right() - 11, rect.top() + 3
        tip = top if ascending else top + 4
        edge = top + 4 if ascending else top
        painter.save()
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setPen(self.palette().color(QtGui.QPalette.ColorRole.ButtonText))
        painter.drawPolyline(QtGui.QPolygonF([
            QtCore.QPointF(left, edge), QtCore.QPointF(left + 4, tip), QtCore.QPointF(left + 8, edge),
        ]))
        painter.restore()

    def mousePressEvent(self, event):
        section = self.logicalIndexAt(event.position().toPoint())
        if (event.button() == QtCore.Qt.MouseButton.LeftButton
                and event.modifiers() in (QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.KeyboardModifier.ShiftModifier)
                and self._help_item(section) is not None):
            self._help_section = section
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self._help_section >= 0 and event.button() == QtCore.Qt.MouseButton.LeftButton:
            section = self._help_section
            self._help_section = -1
            if section == self.logicalIndexAt(event.position().toPoint()):
                item = self._help_item(section)
                if item is not None:
                    if event.modifiers() == QtCore.Qt.KeyboardModifier.ShiftModifier:
                        if self._table.isSortingEnabled():
                            ascending = QtCore.Qt.SortOrder.AscendingOrder
                            descending = QtCore.Qt.SortOrder.DescendingOrder
                            reverse = self.sortIndicatorSection() == section and self.sortIndicatorOrder() == ascending
                            self.setSortIndicator(section, descending if reverse else ascending)
                    else:
                        self.explanationRequested.emit(item)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        section = self.logicalIndexAt(event.position().toPoint())
        if self._help_item(section) is not None:
            self.viewport().setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        else:
            self.viewport().unsetCursor()
        super().mouseMoveEvent(event)


def set_header_score_help(table, column, keys, description):
    item = table.horizontalHeaderItem(column)
    item.setData(SCORE_GUIDE_ROLE, keys)
    item.setToolTip(
        description + '\nClick for explanation. Shift-click to sort.' if keys else description
    )
    item.setData(QtCore.Qt.ItemDataRole.ForegroundRole, table.palette().link() if keys else None)
    font = table.horizontalHeader().font()
    font.setUnderline(True)
    item.setData(QtCore.Qt.ItemDataRole.FontRole, font if keys else None)


def set_ranking_score_header(table, column, *, has_cnn_scores, has_energies, cnn_guide, energy_guide):
    if has_cnn_scores and has_energies:
        heading = 'Score'
        description = 'Rows show either unitless GNINA CNNscore or docking energy in kcal/mol. Compare ranks within a site and scoring method.'
    elif has_cnn_scores:
        heading = 'CNNscore'
        description = 'GNINA CNNscore (unitless)'
    elif has_energies:
        heading = 'Energy\nkcal/mol'
        description = 'Docking energy (kcal/mol)'
    else:
        heading = 'Score'
        description = ''
    table.horizontalHeaderItem(column).setText(heading)
    keys = tuple(key for available, key in (
        (has_cnn_scores, cnn_guide), (has_energies, energy_guide),
    ) if available)
    set_header_score_help(table, column, keys, description)


def mark_score(item, guide_key, parent, value):
    try:
        if not math.isfinite(float(value)):
            return
    except (TypeError, ValueError):
        return
    item.setData(SCORE_GUIDE_ROLE, guide_key)
    font = item.font()
    font.setUnderline(True)
    item.setFont(font)
    item.setForeground(parent.palette().link())
    item.setToolTip(f"{GUIDES[guide_key].name}. Click for validation and sources.")


class ScoreHelp:
    def __init__(self, parent):
        self.parent = parent
        self.dialog = None

    def connect_table(self, table):
        table.itemClicked.connect(self.open_item)
        table.itemActivated.connect(self.open_item)

    def open_item(self, item):
        key = item.data(SCORE_GUIDE_ROLE)
        if key and QtWidgets.QApplication.keyboardModifiers() == QtCore.Qt.KeyboardModifier.NoModifier:
            self.show(key, item.text())

    def show(self, key, value=None):
        entry = GUIDES[key]
        context = f"{value}\n\n" if value is not None else ""
        self._show(entry.name, context + entry.text(), entry.sources)

    def show_ranking(self, header):
        keys = header.data(SCORE_GUIDE_ROLE)
        if not keys:
            return
        if len(keys) == 1:
            self.show(keys[0])
            return
        entries = [GUIDES[key] for key in keys]
        text = "\n\n".join(f"{entry.name}\n{entry.text()}" for entry in entries)
        sources = tuple(dict.fromkeys(source for entry in entries for source in entry.sources))
        self._show("Ranking scores", text, sources)

    def _show(self, title, text, sources):
        if self.dialog is None:
            self.dialog = ExplanationWindow(title, self.parent)
        self.dialog.setWindowTitle(title)
        self.dialog.set_content(text, references=sources)
        self.dialog.show()
        self.dialog.raise_()

    def button(self, label, key):
        button = QtWidgets.QPushButton(label, self.parent)
        button.setFlat(True)
        button.clicked.connect(lambda: self.show(key()))
        return button
