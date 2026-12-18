"""Explicit, sequential quantum charge calculations for inspected compounds."""

import json
from pathlib import Path
import sys
from uuid import uuid4

from .qt import QtCore, QtWidgets


class LigandChargesDialog(QtWidgets.QDialog):
    def __init__(self, owner, python, receipt_dir, requests):
        super().__init__(owner)
        self.setWindowTitle("QM charges")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(610, 460)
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
        self._running = False

        layout = QtWidgets.QVBoxLayout(self)
        self.status = QtWidgets.QLabel("QM calculations can take several minutes per compound.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.choices = QtWidgets.QComboBox()
        self.choices.currentIndexChanged.connect(self._show_result)
        layout.addWidget(self.choices)
        self.output = QtWidgets.QPlainTextEdit()
        self.output.setReadOnly(True)
        layout.addWidget(self.output, 1)
        self.cancel = QtWidgets.QPushButton("Stop batch")
        self.cancel.clicked.connect(self._cancel)
        layout.addWidget(self.cancel)
        self._next()

    def _next(self):
        if self._cancelled or len(self.results) >= len(self.requests):
            failures = sum(row["status"] == "failed" for row in self.results)
            completed = sum(row["status"] == "completed" for row in self.results)
            prefix = "Stopped. " if self._cancelled else ""
            self.status.setText(
                f"{prefix}{completed} completed · {failures} failed · "
                f"{len(self.requests) - completed - failures} stopped or pending."
            )
            self.cancel.setText("Close")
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
        result["label"] = self.requests[len(self.results)]["label"]
        self.results.append(result)
        self.choices.addItem(result["label"] + " · " + result["status"])
        self.choices.setCurrentIndex(self.choices.count() - 1)
        QtCore.QTimer.singleShot(0, self._advance)

    def _advance(self):
        self._next()
        self._save()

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
        if not self._running:
            self.close()
        else:
            self._cancelled = True
            self.process.kill()

    def closeEvent(self, event):
        if self._running:
            self._cancel()
            event.ignore()
        else:
            super().closeEvent(event)
