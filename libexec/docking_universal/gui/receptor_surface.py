"""Opt-in molecular surfaces for the embedded structural review."""

from pathlib import Path
import re

from ..figure_theme import Surface
from ..protocol_finalization import sha256
from ..receptor_surfaces import MAP_VERSION, retained_receptor_map
from .qt import QtCore, QtGui, QtWidgets


class ReceptorSurfaceControl(QtWidgets.QWidget):
    error = QtCore.pyqtSignal(str)

    def __init__(self, owner, *, pose_receptor=None):
        super().__init__(owner)
        self.owner = owner
        self._pose_receptor = pose_receptor
        self._process = None
        self._context = None
        self._map = None
        self._ligand_review = False
        layout = (QtWidgets.QHBoxLayout(self) if pose_receptor is None
                  else QtWidgets.QGridLayout(self))
        layout.setContentsMargins(0, 0, 0, 0)
        self.mode = QtWidgets.QComboBox()
        self.mode.setObjectName("receptor_surface_mode")
        self.mode.setAccessibleName("Receptor surface mode")
        self.mode.addItem("Surface off", "off")
        self.mode.addItem("Electrostatic surface", "potential")
        self.mode.addItem("Electrostatics + hydropathy", "combined")
        self.mode.setToolTip(
            "Generate a local APBS map on a separate PDB2PQR receptor copy using AMBER parameters. "
            "White marks residues with positive Kyte–Doolittle hydropathy in the combined view. "
            "The map is for inspection. Docking uses the retained receptor and scoring settings."
        )
        self.key = QtWidgets.QLabel()
        self.key.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.key.hide()
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.ligand_surface = QtWidgets.QCheckBox("Ligand surface")
        self.ligand_surface.setObjectName("ligand_surface_toggle")
        swatch = QtGui.QPixmap(10, 10)
        swatch.fill(QtGui.QColor(Surface.ligand_color))
        self.ligand_surface.setIcon(QtGui.QIcon(swatch))
        self.ligand_surface.setToolTip(
            "Show the shape of each visible ligand in green. "
            "The protein surface becomes more transparent while both surfaces are visible."
        )
        if pose_receptor is not None:
            self.ligand_surface.setToolTip(
                "Show the ligand shape in green. The QM charge surface takes precedence while it is on.")
        self.ligand_surface.toggled.connect(self._set_ligand_surface)
        if pose_receptor is None:
            layout.addWidget(self.mode)
            layout.addWidget(self.key)
            layout.addWidget(self.ligand_surface)
        else:
            layout.addWidget(self.mode, 0, 0)
            layout.addWidget(self.ligand_surface, 0, 1)
            layout.setColumnStretch(2, 1)
            self.key.setWordWrap(True)
            layout.addWidget(self.key, 1, 0, 1, 3)
        self.hide()

    def _review_adapter(self):
        if self._pose_receptor is not None:
            return getattr(self.owner.viewer_coordinator, "adapter", None)
        if (getattr(self.owner, "_workflow_target", None) != "central"
                or getattr(self.owner, "_linked_pose_active", False)
                or getattr(self.owner, "_paired_interaction_window", None) is not None):
            return None
        return getattr(self.owner.viewer_coordinator, "adapter", None)

    def _review_source(self):
        if not callable(getattr(self._review_adapter(), "show_receptor_surface", None)):
            return None
        cache = self.owner.store.path_for(self.owner.study_id).parent / "receptor_surface_maps"
        if self._pose_receptor is not None:
            try:
                digest = sha256(self._pose_receptor)
            except OSError:
                return None
            return self._pose_receptor, digest, cache / f"{MAP_VERSION}-{digest}"
        artifacts = self.owner.state.artifacts
        receptor = next((item for item in artifacts if item.kind == "prepared_receptor_structure"), None)
        if receptor is None:
            receptor = next((item for item in artifacts if item.kind == "site_review_receptor_structure"), None)
        if (not receptor or not re.fullmatch(r"[a-f0-9]{64}", receptor.sha256 or "")
                or not Path(receptor.path).is_file()):
            return None
        return Path(receptor.path), receptor.sha256, cache / f"{MAP_VERSION}-{receptor.sha256}"

    def refresh_context(self, *, ligand_review=None):
        if ligand_review is not None:
            self._ligand_review = ligand_review
        source = self._review_source()
        if source != self._context:
            self._reset_receptor()
            self.stop()
            self._context = source
        ligand_available = bool(self._ligand_review
                               and callable(getattr(self._review_adapter(), "set_ligand_surface_visible", None)))
        connected = getattr(self.owner.viewer_coordinator, "connected", False)
        if not ligand_available:
            self.ligand_surface.setChecked(False)
        self.ligand_surface.setVisible(ligand_available)
        self.ligand_surface.setEnabled(bool(connected))
        self.mode.setVisible(source is not None)
        self.mode.setEnabled(bool(source and connected and self._process is None))
        self.setVisible(source is not None or ligand_available)

    def _set_ligand_surface(self, visible):
        coordinator = self.owner.viewer_coordinator
        adapter = getattr(coordinator, "adapter", None)
        display = getattr(adapter, "set_ligand_surface_visible", None)
        if callable(display) and coordinator.connected:
            try:
                display(visible)
            except (OSError, RuntimeError, ValueError) as exc:
                with QtCore.QSignalBlocker(self.ligand_surface):
                    self.ligand_surface.setChecked(False)
                self._notify(f"Ligand surface unavailable. {exc}")

    def reset(self):
        self._reset_receptor()
        self.ligand_surface.setChecked(False)

    def _reset_receptor(self):
        if self._map is not None:
            adapter = getattr(self.owner.viewer_coordinator, "adapter", None)
            if adapter is not None:
                adapter.hide_receptor_surface()
        self._map = None
        with QtCore.QSignalBlocker(self.mode):
            self.mode.setCurrentIndex(0)
        self.key.clear()
        self.key.hide()

    def stop(self):
        process = self._process
        self._process = None
        if process is None:
            return
        if process.state() != QtCore.QProcess.ProcessState.NotRunning:
            process.terminate()
            if not process.waitForFinished(1000):
                process.kill()
                process.waitForFinished(1000)
        process.deleteLater()

    def _mode_changed(self, _index):
        if self.mode.currentData() == "off":
            self._reset_receptor()
            self._update_layout()
            return
        if not self._context or not self.owner.viewer_coordinator.connected:
            self._reset_receptor()
            return
        receptor, digest, cache = self._context
        try:
            self._map = self._map or retained_receptor_map(cache, digest)
            if self._map:
                self.focus_selection()
                return
            active = self.owner.state.active_job
            if active and active.status.value in {"running", "queued"}:
                raise ValueError("Wait for the active scientific stage before generating a map.")
            python = getattr(self.owner.host_client, "python_executable", None)
            if python is None:
                raise ValueError("The scientific environment is unavailable.")
            self._start(python, receptor, digest, cache)
        except (OSError, RuntimeError, ValueError) as exc:
            self._show_error(exc)

    def _start(self, python, receptor, digest, cache):
        cache.mkdir(parents=True, exist_ok=True)
        process = QtCore.QProcess(self)
        environment = QtCore.QProcessEnvironment()
        for name, value in self.owner.host_client._environment().items():
            environment.insert(name, value)
        process.setProcessEnvironment(environment)
        process.setProcessChannelMode(QtCore.QProcess.ProcessChannelMode.MergedChannels)
        log = cache / "worker.log"
        process.setStandardOutputFile(str(log))
        process.finished.connect(lambda code, _status: self._finished(process, (receptor, digest, cache), code))
        process.errorOccurred.connect(
            lambda error: self._finished(process, (receptor, digest, cache), -1)
            if error == QtCore.QProcess.ProcessError.FailedToStart else None
        )
        self._process = process
        self.mode.setEnabled(False)
        self.key.setText("Calculating surface…")
        self.key.show()
        self._update_layout()
        worker = Path(__file__).resolve().parents[2] / "docking-universal-receptor-surface.py"
        process.start(str(python), [str(worker), str(receptor), digest, str(cache)])

    def _finished(self, process, context, code):
        if process is not self._process:
            return
        self._process = None
        process.deleteLater()
        self.refresh_context()
        if context != self._context or self.mode.currentData() == "off":
            return
        _receptor, digest, cache = context
        self._map = retained_receptor_map(cache, digest) if code == 0 else None
        if self._map is None:
            log = cache / "worker.log"
            try:
                message = log.read_text(errors="replace").strip()
            except OSError:
                message = ""
            self._show_error(message[-360:] or "The surface calculation could not start.")
            return
        self.focus_selection()

    def focus_selection(self):
        mode = self.mode.currentData()
        coordinator = self.owner.viewer_coordinator
        if (self._map is None or mode == "off" or not coordinator.connected
                or self._context != self._review_source()):
            return
        try:
            if self._pose_receptor is not None:
                coordinator.adapter.show_receptor_surface(self._map, mode=mode, linked=True)
            else:
                candidates = self.owner._selected_candidates()
                geometry = (candidates[0].get("evidence") or {}).get("geometry") if len(candidates) == 1 else None
                coordinator.adapter.show_receptor_surface(self._map, mode=mode, geometry=geometry)
        except (OSError, RuntimeError, ValueError) as exc:
            self._show_error(exc)
            return
        limit = Surface.potential_limit
        labels = (f"−{limit:g}", "0", f"+{limit:g} kT/e")
        swatches = [f'<span style="color:{color}">■</span> {label}'
                    for color, label in zip(Surface.potential, labels)]
        if mode == "combined":
            swatches.append("White · hydrophobic")
        self.key.setText(" &nbsp; ".join(swatches))
        detail = [f"PDB2PQR {self._map['pdb2pqr']} · APBS {self._map['apbs']}"]
        if added := self._map["terminal_oxygens"]:
            detail.append("Terminal oxygen added for mapping at " + ", ".join(added))
        self.key.setToolTip("\n".join(detail))
        self.key.show()
        self._update_layout()

    def _show_error(self, detail):
        self._reset_receptor()
        self._notify(f"Receptor surface unavailable. {detail}")
        self._update_layout()

    def _notify(self, text):
        if self._pose_receptor is None:
            self.owner.statusBar().showMessage(text, 20000)
        else:
            self.error.emit(text)

    def _update_layout(self):
        if self._pose_receptor is None:
            self.owner._layout_pocket_controls()
        else:
            self.updateGeometry()
