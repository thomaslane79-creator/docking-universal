"""On-device discussion and user-reviewed proposals for local analyses."""

import json
import os
import platform
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .assistant_context import METHODS
from .explanations import ExplanationWindow
from .protocol_help import AUTODOCK_GPU_HELP
from .qt import QtCore, QtWidgets


_ACTIVE_RANKING = r"(?:my |the )?(?:current|selected) pose ranking(?: choice| setting| method)?"
_RANKING_QUESTION = re.compile(
    rf"(?:how does {_ACTIVE_RANKING} (?:rank poses|work)(?:,? and does it add (?:any )?new poses)?|"
    rf"(?:what is|explain) {_ACTIVE_RANKING}|does {_ACTIVE_RANKING} add (?:any )?new poses)[?.]?",
    re.IGNORECASE,
)


_AD4_NAME = re.compile(r"\b(?:auto\s*dock[\s‐‑–-]*gpu|ad(?:4|gpu))\b", re.IGNORECASE)
_AD4_DIRECT_QUESTION = re.compile(
    r"\b(?:advantages?|benefits?|useful|faster|support|supported|available|what\s+is|how\s+does|"
    r"explain|what\s+does|why\s+use|can\s+(?:i|it|this|docking universal))\b", re.IGNORECASE,
)


def installed_helper():
    if sys.platform != "darwin" or platform.machine() != "arm64":
        return None
    major = platform.mac_ver()[0].partition(".")[0]
    if not major.isdecimal() or int(major) < 26:
        return None
    path = Path(__file__).resolve().parents[2] / "docking-universal-mac-assistant"
    return path if path.is_file() and os.access(path, os.X_OK) else None


def show_screen_help(dialog, snapshot):
    text = [snapshot["name"], snapshot["guidance"]]
    for setting in snapshot["settings"]:
        text.append(f'{setting["name"]} · {setting["value"]}\n{setting["help"]}'.rstrip())
    text.extend(f"{name}\n{detail}" for name, detail in METHODS.items())
    dialog.set_content("\n\n".join(text))
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()


class MacAssistantDialog(QtWidgets.QDialog):
    """Run each question asynchronously and keep one follow-up exchange in memory."""

    CHECK_TIMEOUT_MS = 8_000
    ANSWER_TIMEOUT_MS = 30_000
    MODEL_STATUS = {
        "disabled": "Enable Apple Intelligence in System Settings to use this assistant.",
        "not_ready": "The Apple Intelligence model is not ready yet. Try again after it downloads.",
        "unavailable": "Apple Intelligence is unavailable on this Mac.",
        "failed": "The model couldn’t answer. Try rephrasing or open the built-in help.",
    }

    def __init__(self, helper, snapshot, open_help, parent, *, selected_results=None,
                 results_summary=None, analysis_directory=None, analysis_selection=None, analysis_actions=None):
        super().__init__(parent, QtCore.Qt.WindowType.Window)
        self.setWindowTitle("Ask Docking Universal (experimental)")
        self.setObjectName("local_docking_assistant")
        self.resize(600, 370)
        self._snapshot = snapshot
        self._selected_results = selected_results
        self._results_summary = results_summary
        self._analysis_directory = analysis_directory
        self._analysis_selection = analysis_selection or (lambda: None)
        self._analysis_actions = analysis_actions or {}
        self._proposal = None
        self._completed_analysis = None
        self._previous = None
        self._previous_context = None
        self._available = False
        self._pending = None
        self._timed_out = False
        self._process = QtCore.QProcess(self)
        self._process.setProgram(str(helper))
        self._process.setStandardErrorFile(QtCore.QProcess.nullDevice())
        self._process.started.connect(self._write_request)
        self._process.finished.connect(self._finished)
        self._process.errorOccurred.connect(self._process_error)
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._timeout)

        layout = QtWidgets.QVBoxLayout(self)
        privacy = QtWidgets.QLabel(
            "Experimental on-device assistant for docking questions and follow-up analyses. "
            "You review any proposed calculation before it starts."
        )
        privacy.setWordWrap(True)
        layout.addWidget(privacy)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.transcript = QtWidgets.QPlainTextEdit()
        self.transcript.setAccessibleName("Conversation")
        self.transcript.setReadOnly(True)
        self.transcript.setMaximumBlockCount(120)
        self.transcript.setPlaceholderText(
            "Try asking why two scores disagree or what follow-up could help interpret a pose."
        )
        layout.addWidget(self.transcript, 1)
        row = QtWidgets.QHBoxLayout()
        self.question = QtWidgets.QLineEdit()
        self.question.setAccessibleName("Question")
        self.question.setPlaceholderText("Ask a question")
        self.question.setMaxLength(600)
        self.question.textChanged.connect(self._update_controls)
        self.question.returnPressed.connect(self.ask)
        row.addWidget(self.question, 1)
        self.ask_button = QtWidgets.QPushButton("Ask")
        self.ask_button.clicked.connect(self.ask)
        row.addWidget(self.ask_button)
        self.results_button = QtWidgets.QPushButton("Ask with results")
        self.results_button.setToolTip("Include saved cluster scores and ranks for the selected compound.")
        self.results_button.clicked.connect(lambda: self.ask(include_results=True))
        self.results_button.hide()
        row.addWidget(self.results_button)
        layout.addLayout(row)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        self.review_analysis_button = buttons.addButton(
            "Review proposed analysis…", QtWidgets.QDialogButtonBox.ButtonRole.ActionRole
        )
        self.review_analysis_button.clicked.connect(self._review_analysis)
        self.review_analysis_button.hide()
        help_button = buttons.addButton("Built-in help", QtWidgets.QDialogButtonBox.ButtonRole.ActionRole)
        help_button.clicked.connect(open_help)
        layout.addWidget(buttons)
        for button in buttons.buttons():
            button.setAutoDefault(False)
        self.ask_button.setAutoDefault(False)
        self.results_button.setAutoDefault(False)
        self._update_controls()

    def open_assistant(self):
        if not self.isVisible():
            self._available = False
            self._previous = self._previous_context = None
            self.question.clear()
            self.transcript.clear()
            self.status.setText("Checking Apple Intelligence…")
            self._start(["--check"], None, self.CHECK_TIMEOUT_MS)
        self.update_results_available()
        self.show()
        self.raise_()
        self.activateWindow()

    def update_results_available(self, *_):
        self.results_button.setVisible(bool(self._selected_results and self._selected_results()))
        if self._proposal and self._proposal[1] != self._analysis_selection():
            self._clear_proposal()

    def _clear_proposal(self):
        self._proposal = None
        self.review_analysis_button.hide()

    def _review_analysis(self):
        proposal = self._proposal
        if not proposal or proposal[1] != self._analysis_selection():
            self._clear_proposal()
            return
        _, review = self._analysis_actions[proposal[0]]
        if review(self):
            self._clear_proposal()

    def show_analysis_result(self, selection, action, summary):
        if self.isVisible() and self._analysis_selection() == selection:
            self._completed_analysis = (selection, action, summary)
            self.transcript.appendPlainText(f"Completed follow-up analysis\n\n{summary}\n")
            self.status.setText("Analysis saved. You can ask about the comparison here.")
            return True
        return False

    def ask(self, *, include_results=False):
        question = self.question.text().strip()
        if not (self._available and self._pending is None and question):
            return
        screen = self._snapshot()
        selection = self._selected_results() if include_results and self._selected_results else None
        results = self._results_summary() if selection else None
        if include_results and not results:
            self.status.setText("Select a compound with saved clusters in Results review.")
            return
        analysis_selection = self._analysis_selection()
        completed = self._completed_analysis
        completed_action, analysis_summary = (
            completed[1:] if completed and completed[0] == analysis_selection else (None, None)
        )
        context = (screen, selection, results, analysis_selection, completed_action, analysis_summary)
        answer = None
        if not include_results:
            if _AD4_NAME.search(question) and _AD4_DIRECT_QUESTION.search(question):
                answer = AUTODOCK_GPU_HELP
            elif _RANKING_QUESTION.fullmatch(question):
                setting = next((item for item in screen["settings"] if item["name"] == "Pose ranking"), None)
                if setting is not None:
                    answer = f'{setting["name"]} · {setting["value"]}\n\n{setting["help"]}'
        if answer:
            self._clear_proposal()
            self._pending = (question, context, b"")
            self._timed_out = False
            self._complete({"status": "answer", "answer": answer}, source="Docking Universal help")
            return
        previous = self._previous if context == self._previous_context else None
        request = {"question": question, "screen": screen, "previous": previous, "reference": METHODS,
                   "results": results.interpretation if results else None,
                   "availableActions": [action for action in self._analysis_actions
                                        if analysis_selection and action != completed_action],
                   "analysisSummary": analysis_summary}
        payload = json.dumps(request, ensure_ascii=False).encode("utf-8")
        if len(payload) > 16_384:
            self.status.setText("The question and screen context are too long. Try a shorter question.")
            return
        if results:
            self.transcript.appendPlainText(f'You · {question}\n\n{results.display}\n')
        self._clear_proposal()
        self.status.setText(f'Answering for {screen["name"]}…')
        self._start([], (question, context, payload), self.ANSWER_TIMEOUT_MS)

    def _start(self, arguments, request, timeout):
        self._pending = request if request is not None else ()
        self._timed_out = False
        self._update_controls()
        self._timer.start(timeout)
        self._process.start(self._process.program(), arguments)

    def _write_request(self):
        if self._pending:
            self._process.write(self._pending[2])
        self._process.closeWriteChannel()

    def _update_controls(self):
        enabled = self._available and self._pending is None
        self.question.setEnabled(enabled)
        has_question = enabled and bool(self.question.text().strip())
        self.ask_button.setEnabled(has_question)
        self.results_button.setEnabled(has_question)

    def _timeout(self):
        self._timed_out = True
        self._process.kill()

    def _process_error(self, error):
        if error == QtCore.QProcess.ProcessError.FailedToStart:
            self._complete({"status": "unavailable"})

    def _finished(self, code, exit_status):
        raw = bytes(self._process.readAllStandardOutput())
        try:
            reply = json.loads(raw) if code == 0 and len(raw) <= 16_384 else {}
        except (ValueError, UnicodeError):
            reply = {}
        self._complete(reply if isinstance(reply, dict) else {})

    def _save_analysis(self, question, selection, results, answer):
        directory = self._analysis_directory
        directory.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc)
        report = (
            f"Docking Universal assistant analysis\n"
            f"{now.isoformat(timespec='seconds')}\n"
            f"Selected compound results folder · {selection}\n\n"
            f"Question\n{question}\n\n"
            f"{results.display}\n\n"
            f"Apple Intelligence interpretation\n{answer}\n"
        )
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=directory, delete=False,
                prefix=now.strftime("analysis-%Y%m%dT%H%M%SZ-"), suffix=".partial",
            ) as stream:
                temporary = Path(stream.name)
                stream.write(report)
            temporary.replace(temporary.with_suffix(".txt"))
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _complete(self, reply, *, source="Apple Intelligence"):
        self._timer.stop()
        request, self._pending = self._pending, None
        if request is None:
            return
        status = reply.get("status")
        if self._timed_out:
            self.status.setText("The model took too long. Built-in help is available.")
        elif request == () and status == "available":
            self._available = True
            self.status.setText("Apple Intelligence is ready.")
            self.question.setFocus()
        elif request and status == "answer" and isinstance(reply.get("answer"), str) and reply["answer"].strip():
            question, context, _ = request
            screen, selection, results, analysis_selection, completed_action, _ = context
            answer = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", reply["answer"]).strip()
            header = "Interpretation" if results else f'{screen["name"]}\nYou · {question}'
            self.transcript.appendPlainText(f'{header}\n\n{answer}\n')
            self._previous_context = context
            self._previous = {"question": question, "answer": answer[:1800]}
            self.question.clear()
            self.status.setText(source)
            action = reply.get("action")
            if (isinstance(action, str) and action in self._analysis_actions and action != completed_action
                    and analysis_selection
                    and self._analysis_selection() == analysis_selection):
                self._proposal = (action, analysis_selection)
                label, _ = self._analysis_actions[action]
                self.transcript.appendPlainText(f"Proposed analysis · {label}\n")
                self.review_analysis_button.show()
            if results and self._analysis_directory is not None:
                try:
                    self._save_analysis(question, selection, results, answer)
                except OSError:
                    self.status.setText("Couldn’t save the analysis. You can copy it from this window.")
                else:
                    self.status.setText("Analysis saved. Open it from Help → Saved assistant analyses…")
        else:
            if request == () or status in ("disabled", "not_ready", "unavailable"):
                self._available = False
            self.status.setText(self.MODEL_STATUS.get(status, self.MODEL_STATUS["failed"])
                                if isinstance(status, str) else self.MODEL_STATUS["failed"])
        self._update_controls()
        if self._available:
            self.question.setFocus()

    def done(self, result):
        self._timer.stop()
        self._pending = None
        self._previous = self._previous_context = None
        self._completed_analysis = None
        self._clear_proposal()
        self.question.clear()
        self.transcript.clear()
        if self._process.state() != QtCore.QProcess.ProcessState.NotRunning:
            self._process.kill()
            self._process.waitForFinished(250)
        super().done(result)
