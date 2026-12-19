"""Explicit, sequential quantum charge calculations for inspected compounds."""

import base64
import json
import math
from pathlib import Path
import sys
from uuid import uuid4

from .qt import QtCore, QtGui, QtWidgets
from .ligand_library_panel import CompoundPreview
from ..job_timing import duration_text
from ..figure_theme import Surface


class LigandChargesPanel(QtWidgets.QWidget):
    result_ready = QtCore.pyqtSignal(dict, dict)

    def __init__(self, owner, python, receipt_dir, requests):
        super().__init__(owner)
        self.setObjectName("ligand_qm_panel")
        self.requests = tuple(requests)
        self.results = []
        self.receipt_dir = receipt_dir
        self.receipt = receipt_dir / f"qm-charges-{uuid4().hex}.json"
        self.process = QtCore.QProcess(self)
        self.process.setProgram(str(python or sys.executable))
        self.process.setArguments(["-m", "docking_universal.services.ligand_qm"])
        env = QtCore.QProcessEnvironment.systemEnvironment()
        libexec = str(Path(__file__).resolve().parents[2])
        env.insert("PYTHONPATH", libexec)
        self.process.setProcessEnvironment(env)
        self.process.started.connect(self._send)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._process_error)
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._timeout)
        self._timed_out = False
        self._cancelled = False
        self.busy = False
        self._running = False
        self.elapsed = QtCore.QElapsedTimer()
        self.clock = QtCore.QTimer(self)
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self._update_elapsed)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.status = QtWidgets.QLabel()
        self.status.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        row = QtWidgets.QHBoxLayout()
        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("QM calculation in progress")
        row.addWidget(self.progress, 1)
        self.time = QtWidgets.QLabel()
        row.addWidget(self.time)
        self.cancel = QtWidgets.QPushButton("Stop" if len(self.requests) == 1 else "Stop batch")
        self.cancel.clicked.connect(self._cancel)
        row.addWidget(self.cancel)
        layout.addLayout(row)
        details_row = QtWidgets.QHBoxLayout()
        self.choices = QtWidgets.QComboBox()
        self.choices.currentIndexChanged.connect(self._show_result)
        details_row.addWidget(self.choices, 1)
        self.choices.setVisible(False)
        self.details = QtWidgets.QPushButton("Atom charges and details")
        self.details.setCheckable(True)
        self.details.setVisible(False)
        details_row.addWidget(self.details)
        layout.addLayout(details_row)
        self.output = QtWidgets.QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setFixedHeight(125)
        self.output.hide()
        self.details.toggled.connect(self.output.setVisible)
        layout.addWidget(self.output)

    def start(self):
        self.busy = True
        self.elapsed.start()
        self._update_elapsed()
        self.clock.start()
        self._next()

    def _update_elapsed(self):
        self.time.setText(duration_text(self.elapsed.elapsed() // 1000))


    def _next(self):
        if self._cancelled or len(self.results) >= len(self.requests):
            failures = sum(row["status"] == "failed" for row in self.results)
            completed = sum(row["status"] == "completed" for row in self.results)
            prefix = "Stopped. " if self._cancelled else ""
            self.busy = False
            self.clock.stop()
            self._update_elapsed()
            self.progress.hide()
            self.cancel.hide()
            if len(self.requests) == 1:
                result = self.results[0] if self.results else {}
                message = ("QM charges calculated." if completed else
                           result.get("message", "QM calculation stopped."))
            else:
                message = f"{prefix}QM charges · {completed}/{len(self.requests)} completed"
                if failures:
                    message += f" · {failures} failed"
            self.status.setText(message)
            return
        label = self.requests[len(self.results)]["label"]
        self.status.setText(f"Calculating QM charges for {label} ({len(self.results) + 1}/{len(self.requests)})…")
        self._timed_out = False
        self._running = True
        self.timer.start(480_000)
        self.process.start()

    def _send(self):
        self.process.write(json.dumps(self.requests[len(self.results)]).encode("utf-8"))
        self.process.closeWriteChannel()

    def _process_error(self, error):
        if error == QtCore.QProcess.ProcessError.FailedToStart:
            self._record({"status": "failed", "message": self.process.errorString()})

    def _timeout(self):
        self._timed_out = True
        self.process.kill()

    def _finished(self, code, status):
        stdout = bytes(self.process.readAllStandardOutput())
        stderr = bytes(self.process.readAllStandardError()).decode("utf-8", errors="replace").strip()
        if self._cancelled:
            result = {"status": "cancelled", "message": "Calculation stopped."}
        elif self._timed_out:
            result = {"status": "failed", "message": "The calculation exceeded eight minutes."}
        elif status == QtCore.QProcess.ExitStatus.CrashExit:
            result = {"status": "failed", "message": "The local quantum calculation crashed."}
        else:
            try:
                result = json.loads(stdout)
                if not isinstance(result, dict) or (code == 0 and result.get("status") != "completed"):
                    raise ValueError
                if code != 0 and result.get("status") != "failed":
                    raise ValueError
            except (ValueError, UnicodeError):
                result = {"status": "failed", "message": f"The quantum worker returned no usable result (exit {code})."}
        if stderr:
            result["diagnostics"] = stderr
        self._record(result)

    def _record(self, result):
        if not self._running:
            return
        self._running = False
        self.timer.stop()
        request = self.requests[len(self.results)]
        result["label"] = request["label"]
        self.results.append(result)
        self._save()
        self.choices.addItem(result["label"] + " · " + result["status"])
        self.choices.setVisible(len(self.requests) > 1)
        self.details.show()
        self.choices.setCurrentIndex(self.choices.count() - 1)
        self.result_ready.emit(request, result)
        QtCore.QTimer.singleShot(0, self._next)

    def _save(self):
        try:
            self.receipt_dir.mkdir(parents=True, exist_ok=True)
            stage = self.receipt.with_suffix(".tmp")
            stage.write_text(json.dumps({
                "requested": [row["label"] for row in self.requests], "results": self.results,
            }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            stage.replace(self.receipt)
        except OSError as exc:
            self.status.setToolTip(f"Could not save the QM charge report: {exc}")
        else:
            self.status.setToolTip(str(self.receipt))

    def _show_result(self, index):
        if not 0 <= index < len(self.results):
            return
        result = self.results[index]
        if result["status"] != "completed":
            self.output.setPlainText(result.get("message", "Calculation failed."))
            return
        self.output.setPlainText("\n".join((
            result["label"], result["method"], result["geometry"],
            f"Formal charge: {result['formal_charge_e']} e", "",
            "Atom    Element    QM charge (e)",
            *(f"{atom['index']:4d}    {atom['element']:7s}    {atom['charge_e']:+.4f}" for atom in result["atoms"]),
        )))

    def _cancel(self):
        self._cancelled = True
        self.cancel.setEnabled(False)
        if self._running:
            self.status.setText("Stopping the QM calculation…")
            self.process.kill()


def qm_surface_key():
    limit = Surface.ligand_qm_limit
    colors = Surface.ligand_qm_colors
    stops = zip((colors[0], colors[len(colors) // 2], colors[-1]), (f"−{limit:g}", "0", f"+{limit:g}"))
    legend = " &nbsp; ".join(f'<span style="color:{color}">■</span> {value}' for color, value in stops)
    key = QtWidgets.QLabel("Ligand point-charge potential (V) &nbsp; " + legend)
    key.setWordWrap(True)
    key.setToolTip("Electrostatic potential calculated from the QM partial point charges in vacuum.")
    key.hide()
    return key


def charge_preview(result):
    """Place manuscript-style charge markers on the prepared 2D ligand drawing."""
    atoms = result["atoms"]
    drawing = result["drawing"]
    if "error" in drawing:
        raise ValueError(drawing["error"])
    if len(drawing["centers"]) != len(atoms) or not atoms:
        raise ValueError("The calculated charges do not match the ligand drawing.")
    charges = [row["charge_e"] for row in atoms]
    limit = max(0.1, math.ceil(max(map(abs, charges)) * 10) / 10)
    palette = [QtGui.QColor(color) for color in Surface.ligand_qm_colors]
    stops = len(palette) - 1
    colors = []
    for charge in charges:
        position = (charge / limit + 1) * stops / 2
        lower = min(int(position), stops - 1)
        fraction = position - lower
        lo, hi = palette[lower], palette[lower + 1]
        colors.append(QtGui.QColor.fromRgbF(*(a + fraction * (b - a)
                                              for a, b in zip(lo.getRgbF()[:3], hi.getRgbF()[:3]))))

    structure = QtGui.QPixmap()
    if not structure.loadFromData(base64.b64decode(drawing["png"], validate=True)):
        raise ValueError("The 2D charge drawing could not be displayed.")

    preview = QtGui.QPixmap(820, 588)
    preview.fill(QtGui.QColor("white"))
    painter = QtGui.QPainter(preview)
    painter.drawPixmap(0, 0, structure)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    atom_radius = drawing["atom_radius"]
    center = QtCore.Qt.AlignmentFlag.AlignCenter
    font = painter.font()
    font.setBold(True)
    for atom, (x, y), color in zip(atoms, drawing["centers"], colors):
        element = atom["element"]
        radius = atom_radius * (0.84 if element == "H" else 1)
        bounds = QtCore.QRectF(x - radius, y - radius, 2 * radius, 2 * radius)
        painter.setPen(QtGui.QPen(QtGui.QColor("#536472"), 1))
        painter.setBrush(color)
        painter.drawEllipse(bounds)
        red, green, blue, _ = color.getRgbF()
        ink = "white" if 0.21 * red + 0.72 * green + 0.07 * blue < 0.5 else "#212b33"
        painter.setPen(QtGui.QColor(ink))
        font.setPixelSize(max(1, int(radius * (0.93 if len(element) == 1 else 0.79))))
        painter.setFont(font)
        painter.drawText(bounds, center, element)

    left, right, y = 187, 633, 523
    scale = QtGui.QLinearGradient(left, y, right, y)
    for index, color in enumerate(palette):
        scale.setColorAt(index / stops, color)
    painter.fillRect(QtCore.QRect(left, y, right - left, 14), QtGui.QBrush(scale))
    font.setBold(False)
    font.setPixelSize(25)
    painter.setFont(font)
    painter.setPen(QtGui.QColor("#212b33"))
    painter.drawText(QtCore.QRect(0, 487, 820, 33), center, "QM partial charge (e)")
    for x, label in ((left, f"−{limit:.2f}"), (410, "0"), (right, f"+{limit:.2f}")):
        painter.drawText(QtCore.QRect(x - 62, 541, 124, 36), center, label)
    painter.end()
    return preview


class ChargePreview(CompoundPreview):
    def __init__(self):
        super().__init__()
        self._result = None
        self.setMouseTracking(True)
        self.charge_readout = QtWidgets.QLabel(self)
        self.charge_readout.setObjectName("qm_atom_charge_readout")
        self.charge_readout.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.charge_readout.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.charge_readout.setStyleSheet(
            "QLabel { color: white; background: #17212b; border-radius: 5px; padding: 5px 8px; }"
        )
        self.charge_readout.hide()

    def set_result(self, result):
        self.charge_readout.hide()
        self._result = None
        self.setPixmap(charge_preview(result))
        self._result = result

    def _charge_at(self, point):
        if self._result is None or self.picture is None:
            return None
        target = self._picture_target(self.rect().adjusted(10, 10, -10, -10))
        if not target.contains(point):
            return None
        sx = target.width() / self.picture.width()
        sy = target.height() / self.picture.height()
        drawing = self._result["drawing"]
        nearest, closest = None, math.inf
        for atom, (px, py) in zip(self._result["atoms"], drawing["centers"]):
            distance = math.hypot(point.x() - target.left() - px * sx,
                                  point.y() - target.top() - py * sy)
            radius = drawing["atom_radius"] * (0.84 if atom["element"] == "H" else 1)
            if distance <= max(6, radius * min(sx, sy)) and distance < closest:
                nearest, closest = atom, distance
        return nearest

    def mouseMoveEvent(self, event):
        point = event.position().toPoint()
        atom = self._charge_at(point)
        if atom is None:
            self.charge_readout.hide()
        else:
            value = f"{atom['charge_e']:+.4f}".replace("-", "−")
            text = f"Atom {atom['index']} · {atom['element']}\nQM partial charge {value} e"
            if self.charge_readout.text() != text:
                self.charge_readout.setText(text)
                self.charge_readout.adjustSize()
            width, height = self.charge_readout.width(), self.charge_readout.height()
            x, y = point.x() + 12, point.y() + 12
            if x + width > self.width() - 8:
                x = point.x() - width - 12
            if y + height > self.height() - 8:
                y = point.y() - height - 12
            self.charge_readout.move(max(8, x), max(8, y))
            self.charge_readout.show()
            self.charge_readout.raise_()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.charge_readout.hide()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self.charge_readout.hide()
        super().hideEvent(event)
