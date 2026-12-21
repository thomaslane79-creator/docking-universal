"""Show the fitted curve behind each saved pose-confidence estimate."""
from .explanations import ExplanationLabel, ExplanationWindow
from .qt import QtCore, QtGui, QtWidgets
from ..figure_theme import Recovery
from ..services import pose_recovery as recovery


class CalibrationChart(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(235)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.result = None
        self.samples = []
        self.endpoint = None

    def sizeHint(self):
        return QtCore.QSize(640, 255)

    def show_result(self, result, endpoint=None):
        self.result = result
        self.endpoint = endpoint
        self.samples = recovery.calibration_samples(result) if result else []
        if self.samples and endpoint is not None:
            depth = 1 if endpoint == "first" else result["depth"]
            self.samples = [curve for curve in self.samples if curve[0] == depth]
        self.setVisible(bool(self.samples))
        if result:
            endpoints = (endpoint,) if endpoint else (("first", "any") if result["depth"] > 1 else ("first",))
            self.setAccessibleName(" ".join(recovery.endpoint_description(result, key) for key in endpoints))
        self.update()

    def paintEvent(self, event):
        if not self.samples:
            return
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        background = self.palette().base().color()
        text = self.palette().text().color()
        painter.fillRect(self.rect(), background)
        dark = background.lightness() < 128
        colors = (Recovery.dark_first, Recovery.dark_any_pose) if dark else (Recovery.first, Recovery.any_pose)
        grid = QtGui.QColor(Recovery.dark_axis if dark else Recovery.axis)
        plot = QtCore.QRectF(52, 42, self.width() - 74, self.height() - 88)
        center = QtCore.Qt.AlignmentFlag.AlignCenter

        def position(score, chance):
            return QtCore.QPointF(plot.left() + score * plot.width(), plot.bottom() - chance * plot.height())

        painter.setPen(text)
        painter.drawText(QtCore.QPointF(12, 19), "Chance of matching the experimental pose")
        for tick in (0, .25, .5, .75, 1):
            left, right = position(0, tick), position(1, tick)
            painter.setPen(grid)
            painter.drawLine(left, right)
            painter.setPen(text)
            painter.drawText(QtCore.QRectF(2, left.y() - 10, 44, 20), center, f"{tick:.0%}")
            tick_x = position(tick, 0).x()
            painter.drawText(QtCore.QRectF(tick_x - 20, plot.bottom() + 4, 40, 18), center, f"{tick:g}")
        painter.drawLine(plot.topLeft(), plot.bottomLeft())
        painter.drawLine(plot.bottomLeft(), plot.bottomRight())
        painter.drawText(QtCore.QRectF(plot.left(), plot.bottom() + 25, plot.width(), 18),
                         center, "Leading GNINA CNNscore")

        score = self.result["score"]
        labels = ("First pose", f"Any of top {self.result['depth']}")
        legend_x = plot.left()
        for depth, points in self.samples:
            index = int(depth > 1)
            color_name = colors[index]
            color = QtGui.QColor(color_name)
            band_color = QtGui.QColor(color)
            band_color.setAlpha(44)
            lower = [position(x, band["low"]) for x, band in points]
            upper = [position(x, band["high"]) for x, band in points]
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(band_color)
            painter.drawPolygon(QtGui.QPolygonF(lower + upper[::-1]))
            style = QtCore.Qt.PenStyle.DashLine if index else QtCore.Qt.PenStyle.SolidLine
            painter.setPen(QtGui.QPen(color, 2, style))
            painter.drawPolyline(QtGui.QPolygonF([position(x, band["estimate"]) for x, band in points]))
            painter.drawLine(QtCore.QLineF(legend_x, 32, legend_x + 22, 32))
            painter.setPen(text)
            painter.drawText(QtCore.QPointF(legend_x + 28, 36), labels[index])
            legend_x += 49 + painter.fontMetrics().horizontalAdvance(labels[index])

        painter.setPen(QtGui.QPen(text, 1, QtCore.Qt.PenStyle.DotLine))
        painter.drawLine(position(score, 0), position(score, 1))
        for depth, _points in self.samples:
            result = self.result["first" if depth == 1 else "any"]
            painter.setBrush(QtGui.QColor(colors[int(depth > 1)]))
            painter.setPen(QtGui.QPen(background, 1))
            painter.drawEllipse(position(score, result["estimate"]), 4, 4)


class CalibrationWindow(ExplanationWindow):
    def __init__(self, title, parent):
        super().__init__(title, parent)
        self.resize(710, 715)
        self.site = QtWidgets.QComboBox()
        self.site.setAccessibleName("Docking region")
        self.score = QtWidgets.QLabel()
        self.score.setWordWrap(True)
        self.chart = CalibrationChart()
        layout = self.layout()
        for index, widget in enumerate((self.site, self.score, self.chart)):
            layout.insertWidget(index, widget)
        self.site.currentIndexChanged.connect(self._show_selected)
        self.endpoint = None
        self.details = None

    def set_content(self, text):
        self.details = text
        result = self.site.currentData()
        references = recovery.calibration_references(recovery.panels_for([result])) if result else ()
        super().set_content(text, references=references)

    def set_results(self, rows, *, region=None, endpoint=None):
        self.endpoint = endpoint
        selected = region or self.site.currentText()
        with QtCore.QSignalBlocker(self.site):
            self.site.clear()
            for row in rows:
                self.site.addItem(row["region"], row)
            index = self.site.findText(selected)
            self.site.setCurrentIndex(index if index >= 0 else (0 if rows else -1))
        self.site.setVisible(len(rows) > 1)
        self._show_selected()

    def _show_selected(self, _index=None):
        result = self.site.currentData()
        if result and self.endpoint:
            self.score.setText(recovery.endpoint_description(result, self.endpoint))
        elif result:
            site, source = result["region"], "Boltz-2" if result["source"] == "boltz2" else "Vina"
            score = result["score"]
            estimates = "First pose " + recovery.format_band(result["first"])
            if result["depth"] > 1:
                estimates += f" · Any of top {result['depth']} " + recovery.format_band(result["any"])
            self.score.setText(f"{site} · {source} lead · GNINA CNNscore {score:.3f}\n{estimates}")
        self.score.setVisible(bool(result))
        self.chart.show_result(result, self.endpoint)
        if self.details is not None:
            self.set_content(self.details)


class CalibrationExplanation(ExplanationLabel):
    def __init__(self):
        super().__init__('', recovery.CONTEXT_TITLE, '')
        self.rows = []
        self.focused_estimate = None
        self.overview_details = ""

    def set_results(self, rows):
        current = [row for row in rows if row["status"] == "estimated"]
        if current != self.rows:
            self.rows = current
            self.focused_estimate = None
            if self.explanation_window is not None:
                self.explanation_window.set_results(self.rows)

    def set_overview(self, summary, details, rows):
        self.overview_details = details
        self.set_results(rows)
        if self.focused_estimate is None:
            self.set_content(summary, details)

    def show_estimate(self, result, endpoint, details):
        if result not in self.rows or endpoint not in ("first", "any"):
            return
        self.focused_estimate = result, endpoint
        if self.explanation_window is not None:
            self.explanation_window.set_results([result], region=result["region"], endpoint=endpoint)
        self.set_content(self.summary_text, details)
        super().show_explanation()

    def show_explanation(self, _link=None):
        self.focused_estimate = None
        self.set_content(self.summary_text, self.overview_details)
        if self.explanation_window is not None:
            self.explanation_window.set_results(self.rows)
        super().show_explanation()

    def create_explanation_window(self, parent):
        window = CalibrationWindow(self.explanation_title, parent)
        if self.focused_estimate:
            result, endpoint = self.focused_estimate
            window.set_results([result], region=result["region"], endpoint=endpoint)
        else:
            window.set_results(self.rows)
        return window
