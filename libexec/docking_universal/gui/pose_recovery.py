"""Compact benchmark estimates for the selected ligand, independent of sorting."""
from .qt import QtCore, QtGui, QtWidgets
from .navigation_table import numeric_cell
from .pose_calibration import CalibrationExplanation
from ..figure_theme import Recovery
from ..services import pose_recovery as recovery


CONFIDENCE_COLUMNS = (
    ('first_pose', 'First pose', 'Chance that the first-ranked cluster representative matches.'),
    ('any_top3', 'Any of\ntop 3', 'Chance that at least one of the first three cluster representatives matches.'),
)
ESTIMATE_ROLE = QtCore.Qt.ItemDataRole.UserRole + 5

GRAPH_EXPLANATION = (
    "Docking Universal uses cross-docking tests to estimate the chance of matching an experimental pose. "
    "The dot is the estimated chance of a match. The capped line is the 95% confidence interval "
    "for that estimate. In the calibration graph, the shaded bands show those intervals across "
    "observed scores and the dotted line marks this run’s score.\n\n"
    "First refers to the highest-ranked cluster representative. "
    "Any of top 3 refers to at least one match among the first three representatives from distinct clusters. "
    "The numbers in parentheses next to the shortlist are their pose IDs in rank order."
)


def add_confidence_headers(table, start):
    for column, (_, title, description) in enumerate(CONFIDENCE_COLUMNS, start):
        item = QtWidgets.QTableWidgetItem(title)
        item.setToolTip(description + ' The range below the estimate is a 95% confidence interval. '
                        'A match is a valid pose within 2 Å RMSD of the experimental pose, '
                        'assuming the ligand binds. This estimate comes from the calibrated cluster ranking.')
        table.setHorizontalHeaderItem(column, item)


def set_confidence_visibility(table, start, rows):
    for column, (endpoint, _, _) in enumerate(CONFIDENCE_COLUMNS, start):
        table.setColumnHidden(column, not any(row[f'{endpoint}_match_probability'] is not None for row in rows))


def set_confidence_cells(table, row, start, fields, result=None):
    for column, (endpoint, _, _) in enumerate(CONFIDENCE_COLUMNS, start):
        estimate = fields[f'{endpoint}_match_probability']
        low, high = fields[f'{endpoint}_match_ci95_low'], fields[f'{endpoint}_match_ci95_high']
        cell = numeric_cell(estimate, '—' if estimate is None else f'{estimate:.0%}\n{low:.0%}–{high:.0%}')
        tooltip = table.horizontalHeaderItem(column).toolTip()
        if estimate is not None and result is not None:
            key = 'first' if endpoint == 'first_pose' else 'any'
            cell.setData(ESTIMATE_ROLE, (result, key))
            font = cell.font()
            font.setUnderline(True)
            cell.setFont(font)
            cell.setForeground(table.palette().link())
            tooltip = recovery.endpoint_description(result, key) + '\nClick to see the calibration and 95% interval.'
        cell.setToolTip(tooltip)
        table.setItem(row, column, cell)


class Interval(QtWidgets.QWidget):
    def __init__(self, band, color):
        super().__init__()
        self.band = band
        self.color = color
        self.setMinimumSize(66, 14)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setAccessibleName("95% confidence interval, " + recovery.format_band(band))

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        background = self.palette().window().color()
        dark = background.lightness() < 128
        color = self.color
        if dark:
            color = Recovery.dark_first if color == Recovery.first else Recovery.dark_any_pose
        axis = Recovery.dark_axis if dark else Recovery.axis
        y = self.height() / 2
        scale = self.width() - 10

        def x(field):
            return 5 + self.band[field] * scale

        painter.setPen(QtGui.QPen(QtGui.QColor(axis), 1))
        painter.drawLine(QtCore.QLineF(5, y, 5 + scale, y))
        painter.setPen(QtGui.QPen(QtGui.QColor(color), 2))
        painter.drawLine(QtCore.QLineF(x("low"), y, x("high"), y))
        for field in ("low", "high"):
            painter.drawLine(QtCore.QLineF(x(field), y - 3, x(field), y + 3))
        painter.setBrush(QtGui.QColor(color))
        painter.setPen(background)
        painter.drawEllipse(QtCore.QPointF(x("estimate"), y), 4, 4)


class RecoveryPanel(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("pose_recovery_estimates")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 1, 0, 1)
        layout.setSpacing(2)
        self.grid = QtWidgets.QGridLayout()
        self.grid.setVerticalSpacing(2)
        self.grid.setColumnStretch(1, 1)
        layout.addLayout(self.grid)
        self.explanation = CalibrationExplanation()
        self.explanation.setObjectName('pose_confidence_explain')
        layout.addWidget(self.explanation)
        self.explanation.hide()
        self._rows = []
        self.hide()

    def explain_estimate(self, result, endpoint):
        context = recovery.benchmark_text([result])
        self.explanation.show_estimate(result, endpoint, f"{GRAPH_EXPLANATION}\n\n{context}")

    def explain_item(self, item):
        estimate = item.data(ESTIMATE_ROLE)
        if estimate and QtWidgets.QApplication.keyboardModifiers() == QtCore.Qt.KeyboardModifier.NoModifier:
            self.explain_estimate(*estimate)

    def show_results(self, rows):
        if rows == self._rows:
            return
        self._rows = rows
        while self.grid.count():
            widget = self.grid.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        context = recovery.benchmark_text(rows)
        self.setToolTip(context)
        self.setAccessibleDescription(context)
        explanation = f"{GRAPH_EXPLANATION}\n\n{context}" if context else GRAPH_EXPLANATION
        self.explanation.set_overview("Known binders only · ≤2 Å · no binding prediction", explanation, rows)
        self.explanation.setAccessibleName("Explain pose confidence")
        self.explanation.setVisible(bool(context))
        self.setVisible(bool(rows))
        if not rows:
            return

        def label(text, row, col=0, span=3):
            item = QtWidgets.QLabel(text)
            item.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            item.setWordWrap(True)
            self.grid.addWidget(item, row, col, 1, span)
            return item

        if context:
            title = label(recovery.HEADING + " · 95% CI", 0)
            font = title.font()
            font.setBold(True)
            title.setFont(font)
        index = 1 if context else 0
        for row in rows:
            if row["status"] != "estimated":
                prefix = f"{row.get('region') or ('Site ' + str(row['site']))} · " if "site" in row else ""
                reason = row["reason"]
                if not reason.startswith("Pose confidence"):
                    reason = "Pose confidence unavailable. " + reason
                label(prefix + reason, index)
                index += 1
                continue
            ids = ", ".join(map(str, row["poses"]))
            first = f"First · pose {row['poses'][0]}"
            if row.get('source') == 'boltz2':
                first += ' · Boltz-2'
            for key, name, color in (("first", first, Recovery.first),
                                     ("any", f"Any of top {row['depth']} ({ids})", Recovery.any_pose)):
                if key == "any" and row["depth"] == 1:
                    continue
                label(row["region"] + " · " + name, index, 0, 1)
                bar = Interval(row[key], color)
                self.grid.addWidget(bar, index, 1)
                estimate = QtWidgets.QPushButton(recovery.format_band(row[key]))
                estimate.setObjectName('pose_confidence_value_' + key)
                estimate.setFlat(True)
                estimate.setStyleSheet('QPushButton { color: palette(link); text-decoration: underline; '
                                       'text-align: left; padding: 0; border: 0; }')
                estimate.setToolTip(recovery.endpoint_description(row, key))
                estimate.setAccessibleName("Explain " + recovery.endpoint_description(row, key))
                estimate.clicked.connect(lambda _checked=False, result=row, endpoint=key:
                                         self.explain_estimate(result, endpoint))
                self.grid.addWidget(estimate, index, 2)
                index += 1
