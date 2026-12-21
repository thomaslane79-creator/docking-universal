"""Dockable read-only workspace for one persisted scientific study."""

from __future__ import annotations

import csv
import json
import math
import re
import subprocess
import tempfile
import threading
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path

from ..runtime_inventory import discover_poseedit_runtime
from ..application import setup_restart_blocker
from ..stage_feedback import control_recovery_evidence, validated_control_scope
from ..state import JsonStudyStore, StudyState
from ..score_guidance import GUIDES, energy_guide

try:
    from .qt import QtCore, QtGui, QtWidgets
    from .session import ActiveStudySession
    from .results_review import ContactMeasurementsPanel, ResultsReviewPanel, save_results_export
    from .results_model import ResultsReviewModel, screen_manifest, site_display_name
    from .results_controller import ResultsReviewController
    from .workflow_panels import (
        PreparationProgressPanel, ProtocolFinalizationPanel, ScreeningSetupPanel,
        StudySetupPanel,
    )
    from .workflow_navigation import WorkflowNavigationController
    from .scientific_detail import ScientificDetailPanel
    from .workspace_controller import WorkspaceWindowController
    from .application_host_controller import ApplicationHostController
    from .pocket_evidence import PocketEvidencePanel, conformation_summary
    from .pocket_plot import PocketScorePlot
    from .receptor_surface import ReceptorSurfaceControl
    from .navigation_table import NavigationTable, enable_table_sorting, numeric_cell
    from .decision_dialog import DecisionDialog
    from .explanations import ExplanationLabel
    from .score_help import ScoreHelp, mark_score, set_header_score_help, set_ranking_score_header
    from .linked_pose_review import LinkedPosePanel, pose_view, control_view, write_comparison_report
    from .cluster_contacts import ClusterContactControls
    from .image_export import ImageExport, save_image_button, pymol_export, diagram_export, export_dialog
except ImportError as exc:  # pragma: no cover - diagnosed by runtime inventory
    QtCore = QtGui = QtWidgets = None
    QT_IMPORT_ERROR = exc
else:
    QT_IMPORT_ERROR = None


def require_qt() -> None:
    if QtWidgets is None:
        raise RuntimeError(f"The selected PyQt6 desktop runtime is unavailable: {QT_IMPORT_ERROR}")


def _available_study_folder(documents: Path, label: str, now: datetime) -> Path:
    base = documents / f"{label}_{now:%Y-%m-%d}"
    if not base.exists():
        return base
    timestamped = base.with_name(f"{base.name}_{now:%H%M%S}")
    candidate = timestamped
    suffix = 2
    while candidate.exists():
        candidate = base.with_name(f"{timestamped.name}_{suffix}")
        suffix += 1
    return candidate


def _failure_summary(state, job) -> str:
    """Recover a preparation diagnosis from this attempt's retained output."""
    error = (job.error or '').strip()
    if error and error.lower() != job.status.value:
        return error
    if job.stage in {'preparation_and_pocket_detection', 'receptor_parameterization'}:
        if job.stage == 'receptor_parameterization':
            attempt = next((entry for entry in reversed(state.workflow_data.get('receptor_preparation_attempts', []))
                            if job.request_id and entry.get('request_id') == job.request_id), None)
            if attempt and attempt.get('root'):
                diagnosis = Path(attempt['root']) / 'receptor' / 'receptor_failure_diagnosis.txt'
                try:
                    with diagnosis.open(encoding='utf-8', errors='replace') as stream:
                        category = stream.readline(4096).strip()
                except OSError:
                    category = ''
                if category.startswith('Receptor preparation failure category:'):
                    return category
        for artifact in reversed(state.artifacts):
            if artifact.kind != 'job_stdout_log' or artifact.metadata.get('job_id') != job.id:
                continue
            try:
                with Path(artifact.path).open('rb') as stream:
                    stream.seek(0, 2)
                    stream.seek(max(0, stream.tell() - 65536))
                    lines = stream.read().decode('utf-8', errors='replace').splitlines()
            except OSError:
                continue
            category = next((line.removeprefix('ERROR: ').strip() for line in lines
                             if line.startswith('ERROR: Receptor preparation failure category:')), '')
            detail = next((line.strip() for line in lines if line.startswith('Detected detail:')), '')
            if category:
                return ' '.join(filter(None, (category, detail)))
    return 'Inspect the retained logs before retrying.'


if QtWidgets is not None:
    class StudyWindow(QtWidgets.QMainWindow):
        studySwitchRequested = QtCore.pyqtSignal(str)
        screeningResultRequested = QtCore.pyqtSignal(str, str)
        pocketApprovalFinished = QtCore.pyqtSignal(object)
        def _send_windows_back(self) -> None:
            """Lower all visible application windows before handing focus to PyMOL."""
            for window in QtWidgets.QApplication.topLevelWidgets():
                if window.isVisible():
                    window.lower()

        def _uses_companion_viewer(self) -> bool:
            return bool(
                self.viewer_coordinator is not None
                and getattr(self.viewer_coordinator, "backend_kind", "companion") == "companion"
            )

        def _show_embedded_viewer(self) -> None:
            if getattr(self, "_paired_interaction_window", None) is not None:
                return
            if self.viewer_widget is not None and self.live_page is not None:
                detached = getattr(self, "_detached_structure_window", None)
                if detached is not None:
                    # The live viewport is already in this window. Never pull
                    # the main application over it during study navigation.
                    return
                if self.review_tabs.currentWidget() is not self.live_page:
                    self.review_tabs.setCurrentWidget(self.live_page)
                # In-window navigation already has focus. Re-activating the
                # native window on every row click can disturb macOS stacking.
                if not self.isActiveWindow():
                    self.raise_()
                    self.activateWindow()
        """Multiple instances present the same store; none owns scientific state."""

        WORKFLOW_RAIL_MINIMUM_WIDTH = 200
        COMPACT_WORKSPACE_MAX_WIDTH = 1440
        COMPACT_WORKFLOW_WIDTH = 168

        def __init__(
            self, store: JsonStudyStore, study_id: str, *, settings=None,
            host_client=None, viewer_coordinator=None, viewer_widget=None, session=None,
            initial_screening_compound=None,
        ):
            super().__init__()
            self.store = store
            self.study_id = study_id
            self.session = session or ActiveStudySession.shared(store, study_id)
            if self.session.study_id != study_id:
                raise ValueError("ActiveStudySession study does not match this window")
            self.settings = settings or QtCore.QSettings("DockingUniversal", "Desktop")
            self._full_resolution_pdf = QtGui.QAction("Full resolution", self)
            self._full_resolution_pdf.setCheckable(True)
            self._full_resolution_pdf.setChecked(self.settings.value("reports/full_resolution", False, type=bool))
            self._full_resolution_pdf.toggled.connect(
                lambda enabled: self.settings.setValue("reports/full_resolution", enabled)
            )
            self.host_client = host_client
            self.host_controller = ApplicationHostController(
                study_id, lambda: self.host_client,
            )
            self.viewer_coordinator = viewer_coordinator
            self.viewer_widget = viewer_widget
            self._compact_workspace = False
            self._pose_split_adjusted = False
            self._input_preview_dialog = None
            self._draft_reference_sha256 = None
            self._retained_setup_signature = None
            self._prepared_meeko_template_file = None
            self._seen_running_preparations = set()
            self._offered_preparation_reviews = set()
            if self.viewer_widget is not None and self.viewer_coordinator is None:
                raise ValueError("An embedded viewer widget requires a viewer coordinator")
            self._build_study_menu()
            self._build_help_menu()
            self._exit_after_cancel = False
            self._current_interaction_diagram = None
            self._interaction_source_pixmap = None
            self._applying_session_selection = False
            self._initial_screening_compound = initial_screening_compound
            self._workflow_phase = None
            self.poseedit_runtime = discover_poseedit_runtime()
            self.results_model = ResultsReviewModel()
            self.results_controller = ResultsReviewController(self.results_model)
            self.setObjectName("docking_universal_study_window")
            self.setWindowTitle("Docking Universal — Scientific Decision Support")
            screen = self.screen()
            available = screen.availableGeometry().size() if screen is not None else QtCore.QSize(1725, 970)
            self._workspace_screen = None
            self._workspace_handle = None
            self.resize(1725, 970)
            self._fit_workspace_to_display(available)
            self._default_workflow_width = min(248, max(self.WORKFLOW_RAIL_MINIMUM_WIDTH, round(self.width() * .16)))
            self._default_evidence_width = max(320, round(self.width() * .239))
            self._build()
            self._apply_runtime_capabilities()
            self._show_runtime_identity()
            self.workspace_controller = WorkspaceWindowController(
                self, self.settings, self._refresh_polled_state,
            )
            self.refresh_timer = self.workspace_controller.timer
            self.session.selectionChanged.connect(self._apply_session_selection)
            self.session.studyChanged.connect(self._schedule_session_refresh)
            self.session.viewerChanged.connect(self._apply_session_viewer_state)
            self.refresh()
            if initial_screening_compound is not None and not self._focus_screening_compound(initial_screening_compound):
                self.statusBar().showMessage('The saved compound result for this job is unavailable.', 8000)
            self.workspace_controller.restore_layout()
            self._fit_workspace_to_display()
            # The review panel starts in the right-hand stack. A saved dock
            # layout may otherwise reopen its empty detach-window placeholder.
            self.screening_results_dock.hide()
            self.study_setup_dock.hide()
            self._update_stage_review_visibility()
            # Dense diagnostic surfaces never reopen automatically. They are
            # available from explicit toolbar actions when the user asks.
            self.workflow_detail_dock.hide()
            self.logs_dock.hide()
            self.reports_dock.hide()
            self._restore_form_values()
            self._library_restore_attempted = False
            QtCore.QTimer.singleShot(0, self._restore_screening_library_if_needed)
            self._apply_runtime_capabilities()
            self.refresh()

        def _apply_runtime_capabilities(self) -> None:
            """Do not offer unaccepted Windows methods as if they were usable."""
            runtime = getattr(self.host_client, "runtime", {}) or {}
            self.study_setup_panel._coordinate_review_supported = bool(runtime.get('coordinate_site_review_supported'))
            self.study_setup_panel._coordinate_p2rank_available = runtime.get('coordinate_p2rank_available', True)
            self.study_setup_panel._update_mode()
            self._refresh_input_preview_button()
            if not runtime.get("native_scientific_preview"):
                return
            allowed = ((self.protocol_engine, runtime["supported_engines"]),
                       (self.control_engine, runtime["supported_engines"]),
                       (self.site_mode, runtime["supported_site_modes"]),
                       (self.pocket_engine, [*runtime["supported_pocket_engines"], "auto"]))
            for combo, values in allowed:
                for index in range(combo.count()):
                    # Keep retained choices visible when an older study opens;
                    # never relabel its engine as Vina by removing its item.
                    combo.model().item(index).setEnabled(combo.itemData(index) in values)
            panel = self.study_setup_panel
            # Preserve the serialized choice for read-only older-study review.
            index = self.study_pathway.findData("control")
            if index >= 0:
                self.study_pathway.model().item(index).setEnabled(bool(runtime.get('known_ligand_control_supported')))
            panel.set_native_capabilities(runtime)

        def _show_runtime_identity(self) -> None:
            self.runtime_status = QtWidgets.QLabel()
            self.runtime_status.setObjectName("runtime_identity_status")
            self.runtime_brand = QtWidgets.QWidget()
            self.runtime_brand.setObjectName("docking_universal_status_brand")
            self.runtime_brand.setAccessibleName("Docking Universal runtime details")
            brand_layout = QtWidgets.QHBoxLayout(self.runtime_brand)
            brand_layout.setContentsMargins(8, 3, 8, 3)
            brand_layout.setSpacing(6)
            self.runtime_logo = QtWidgets.QLabel(self.runtime_brand)
            self.runtime_logo.setObjectName("docking_universal_status_logo")
            brand_name = QtWidgets.QLabel("Docking Universal")
            brand_name.setObjectName("docking_universal_status_name")
            brand_font = brand_name.font()
            if brand_font.pointSizeF() > 0:
                brand_font.setPointSizeF(brand_font.pointSizeF() + 1)
            else:
                brand_font.setPixelSize(brand_font.pixelSize() + 1)
            brand_name.setFont(brand_font)
            self._runtime_logo_size = brand_name.fontMetrics().height() + 6
            self._refresh_runtime_logo(self.palette())
            QtWidgets.QApplication.instance().paletteChanged.connect(self._refresh_runtime_logo)
            brand_layout.addWidget(self.runtime_logo)
            brand_layout.addWidget(brand_name)
            self.reconnect_services_button = QtWidgets.QPushButton("Reconnect scientific host")
            self.reconnect_services_button.setObjectName("reconnect_scientific_host_button")
            self.reconnect_services_button.clicked.connect(self.reconnect_scientific_host)
            self.reconnect_services_button.setVisible(False)
            status_bar = self.statusBar()
            footer = QtWidgets.QWidget()
            footer_layout = QtWidgets.QHBoxLayout(footer)
            footer_layout.setContentsMargins(6, 3, 16, 3)
            footer_layout.setSpacing(14)
            status_message = QtWidgets.QLabel(status_bar.currentMessage())
            status_message.setObjectName("study_status_message")
            status_message.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            status_message.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
            status_bar.messageChanged.connect(status_message.setText)
            status_bar.messageChanged.connect(status_message.setToolTip)
            footer_layout.addWidget(status_message, 1)
            footer_layout.addWidget(self.runtime_brand)
            # Use Qt's message timer while reserving a permanent area for the name.
            status_bar.addPermanentWidget(footer, 1)
            status_bar.addPermanentWidget(self.reconnect_services_button)
            status_bar.addPermanentWidget(self.runtime_status)
            self._show_connected_runtime_identity()

        def _refresh_runtime_logo(self, palette):
            from .branding import brand_mark_path

            dark = palette.color(QtGui.QPalette.ColorRole.Window).lightnessF() < .5
            size = self._runtime_logo_size
            logo = QtGui.QIcon(str(brand_mark_path(dark=dark))).pixmap(
                QtCore.QSize(size, size), self.devicePixelRatioF(),
            )
            self.runtime_logo.setPixmap(logo)
            self.runtime_logo.setVisible(not logo.isNull())

        def _host_connected(self) -> bool:
            if self.host_client is None:
                return False
            return bool(getattr(self.host_client, "connected", True))

        def _viewer_runtime_label(self) -> str:
            if self.viewer_coordinator is None:
                return "structural viewer unavailable"
            name = getattr(self.viewer_coordinator, "backend_name", "PyMOL viewer")
            return f"{name} configured"

        def _refresh_host_lifecycle(self) -> None:
            if self.host_client is None:
                return
            failed = not self._host_connected()
            self.reconnect_services_button.setVisible(failed)
            if failed:
                self.runtime_status.setText(
                    "SCIENTIFIC HOST DISCONNECTED · the study is retained · reconnect to continue"
                )
                self.runtime_status.setStyleSheet(
                    "background:#8b1e1e;color:white;font-weight:bold;padding:4px"
                )
                self.runtime_status.show()
            else:
                self.runtime_status.hide()

        def reconnect_scientific_host(self) -> None:
            if self.host_client is None or not hasattr(self.host_client, "restart"):
                return
            self.reconnect_services_button.setEnabled(False)
            self.runtime_status.setText("Reconnecting the scientific application host…")
            self.runtime_status.show()
            QtWidgets.QApplication.processEvents()
            try:
                self.host_client.restart()
                self.session.refresh()
            except Exception as exc:
                self.runtime_status.setText(
                    f"SCIENTIFIC HOST RECONNECT FAILED · {exc}"
                )
                self.reconnect_services_button.setVisible(True)
                self.reconnect_services_button.setEnabled(True)
                return
            self.reconnect_services_button.setVisible(False)
            self.reconnect_services_button.setEnabled(True)
            self._apply_runtime_capabilities()
            self._show_connected_runtime_identity()
            self.refresh()

        def _show_connected_runtime_identity(self) -> None:
            host_runtime = getattr(self.host_client, "runtime", {}) or {}
            host_version = host_runtime.get("python_version", "unavailable")
            host_environment = host_runtime.get("conda_environment") or "explicit interpreter"
            viewer = self._viewer_runtime_label()
            details = (
                f"GUI Qt {QtCore.qVersion()} · scientific host Python {host_version} "
                f"({host_environment}) · {viewer}"
            )
            self.runtime_brand.setToolTip(details)
            self.runtime_brand.setAccessibleDescription(details)
            self.runtime_status.clear()
            self.runtime_status.setStyleSheet("")
            self.runtime_status.hide()

        def _build(self) -> None:
            self.automation_banner = QtWidgets.QLabel("AUTOMATED SCIENTIFIC DECISIONS")
            self.automation_banner.setObjectName("automation_banner")
            self.automation_banner.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.automation_banner.setStyleSheet("background:#8b1e1e;color:white;font-weight:bold;padding:8px")
            self.decision_banner = QtWidgets.QLabel()
            self.decision_banner.setObjectName("decision_banner")
            self.decision_banner.setWordWrap(True)
            self.decision_banner.setStyleSheet("background:#fff1b8;color:#332600;padding:8px")
            self.summary = QtWidgets.QLabel()
            self.summary.setWordWrap(True)
            self.feedback_card = QtWidgets.QFrame()
            self.feedback_card.setObjectName("scientific_feedback_card")
            feedback_layout = QtWidgets.QVBoxLayout(self.feedback_card)
            feedback_layout.setContentsMargins(8, 2, 8, 2)
            feedback_layout.setSpacing(2)
            self.feedback_contents_row = QtWidgets.QBoxLayout(QtWidgets.QBoxLayout.Direction.LeftToRight)
            self.feedback_contents_row.setSpacing(7)
            self.feedback_message_row = QtWidgets.QBoxLayout(QtWidgets.QBoxLayout.Direction.LeftToRight)
            self.feedback_message_row.setSpacing(7)
            self.feedback_heading = QtWidgets.QLabel("Scientific feedback")
            self.feedback_heading.setObjectName("scientific_feedback_heading")
            self.feedback_heading.setWordWrap(True)
            feedback_font = self.feedback_heading.font()
            feedback_font.setBold(True)
            self.feedback_heading.setFont(feedback_font)
            self.feedback_text = QtWidgets.QLabel()
            self.feedback_text.setObjectName("scientific_feedback_text")
            self.feedback_text.setWordWrap(True)
            self.feedback_text.setTextInteractionFlags(
                QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
            )
            self.feedback_message_row.addWidget(self.feedback_heading)
            self.feedback_message_row.addWidget(self.feedback_text, 1)
            self.feedback_contents_row.addLayout(self.feedback_message_row, 1)
            feedback_layout.addLayout(self.feedback_contents_row)
            self.stop_pdb_search_button = QtWidgets.QPushButton('Stop search and review results so far')
            self.stop_pdb_search_button.setToolTip('Finish the current structure, then review the evidence already collected. The search will be marked incomplete.')
            self.stop_pdb_search_button.clicked.connect(self.stop_pdb_evidence_search)
            self.stop_pdb_search_button.hide()
            self.retry_site_button = QtWidgets.QPushButton('Restart site detection')
            self.retry_site_button.setObjectName('retry_site_detection')
            # The feedback card is light in both system themes; native dark-mode
            # button text otherwise becomes nearly invisible against it.
            action_style = (
                'QPushButton {color:#172b3a; background:#ffffff; '
                'border:1px solid #6b7880; border-radius:4px; padding:2px 8px;}'
                'QPushButton:hover {background:#e7f1f9;}'
                'QPushButton:disabled {color:#687780; background:#e4e8eb;}'
            )
            self.retry_site_button.setToolTip('Repeat site detection with the retained setup in a new attempt folder. Previous output and logs are kept.')
            self.retry_site_button.clicked.connect(self.retry_site_detection)
            self.retry_site_button.hide()
            self.review_preparation_failure_button = QtWidgets.QPushButton('Review failure and model options…')
            self.review_preparation_failure_button.setObjectName('review_parameterization_failure_from_banner')
            self.review_preparation_failure_button.clicked.connect(
                lambda: self.review_receptor_changes())
            self.review_preparation_failure_button.hide()
            self.restart_setup_button = QtWidgets.QPushButton('Restart study setup…')
            self.restart_setup_button.setToolTip('Return to Study setup to pick a different pocket search.')
            self.restart_setup_button.clicked.connect(self.restart_study_setup)
            self.restart_setup_button.hide()
            self.feedback_actions = QtWidgets.QWidget()
            self.feedback_action_row = QtWidgets.QBoxLayout(QtWidgets.QBoxLayout.Direction.LeftToRight, self.feedback_actions)
            self.feedback_action_row.setContentsMargins(0, 0, 0, 0)
            self.feedback_action_row.setSpacing(4)
            for button in (self.stop_pdb_search_button, self.review_preparation_failure_button,
                           self.retry_site_button, self.restart_setup_button):
                button.setStyleSheet(action_style)
                self.feedback_action_row.addWidget(button)
            self.feedback_actions.hide()
            self.feedback_contents_row.addWidget(
                self.feedback_actions, alignment=QtCore.Qt.AlignmentFlag.AlignTop | QtCore.Qt.AlignmentFlag.AlignRight)
            self.running_indicator = QtWidgets.QProgressBar()
            self.running_indicator.setObjectName("central_running_indicator")
            self.running_indicator.setRange(0, 0)
            self.running_indicator.setTextVisible(False)
            self.running_indicator.setFixedHeight(8)
            self.running_indicator.setStyleSheet(
                "QProgressBar {background:#c9dff1;border:1px solid #2478bd;"
                "border-radius:3px;} QProgressBar::chunk {background:#2478bd;}"
            )
            self.running_indicator.hide()
            feedback_progress_row = QtWidgets.QHBoxLayout()
            feedback_progress_row.setSpacing(7)
            feedback_progress_row.addWidget(self.running_indicator, 1, QtCore.Qt.AlignmentFlag.AlignVCenter)
            self.running_elapsed = QtWidgets.QLabel()
            self.running_elapsed.setObjectName("central_running_elapsed")
            self.running_elapsed.hide()
            feedback_progress_row.addWidget(self.running_elapsed)
            feedback_layout.addLayout(feedback_progress_row)
            self.feedback_card.installEventFilter(self)
            self.feedback_card.setStyleSheet(
                "QFrame#scientific_feedback_card { background:#eef5ff; "
                "border:1px solid #8bb7e8; border-radius:5px; }"
                "QFrame#scientific_feedback_card QLabel {color:#172b3a;background:transparent;}"
            )
            self.workspace_heading = QtWidgets.QLabel("Structural Review")
            self.workspace_heading.setObjectName("workspace_heading")
            heading_font = self.workspace_heading.font()
            heading_font.setPointSize(heading_font.pointSize() + 3)
            heading_font.setBold(True)
            self.workspace_heading.setFont(heading_font)
            self.workspace_context = QtWidgets.QLabel(
                "Review retained receptor, site, pose, and interaction evidence before making a decision."
            )
            self.workspace_context.setWordWrap(True)
            self.structural_view = QtWidgets.QLabel(
                "Interactive 3D scene\n\n"
                "Choose a retained scene in the Interactive structure tab. "
                "Viewing does not change approval."
            )
            self.structural_view.setObjectName("central_structural_review")
            self.structural_view.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.structural_view.setWordWrap(True)
            self.structural_view.setMinimumHeight(180)
            self.structural_view.setStyleSheet(
                "background:#14242f;color:#dbeaf0;border:1px solid #49616d;padding:18px"
            )
            self.review_tabs = QtWidgets.QTabWidget()
            self.review_tabs.setObjectName("central_review_modes")
            self.structure_scene_choice = QtWidgets.QComboBox()
            self.structure_scene_choice.setObjectName("structure_scene_choice")
            self.structure_scene_choice.setToolTip("Choose a retained interactive 3D scene")
            self.structure_scene_choice.currentIndexChanged.connect(self._structure_scene_changed)
            self.review_tabs.tabBar().hide()
            if self.viewer_widget is not None:
                self.live_page = QtWidgets.QWidget()
                self.live_layout = QtWidgets.QVBoxLayout(self.live_page)
                self.live_layout.setContentsMargins(0, 0, 0, 0)
                self.pose_split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
                self.pose_split.setObjectName("linked_2d_3d_splitter")
                self.pose_split.setChildrenCollapsible(False)
                self.pose_split.addWidget(self.viewer_widget)
                self.linked_pose_panel = LinkedPosePanel()
                self.pose_split.addWidget(self.linked_pose_panel)
                self.pose_split.setStretchFactor(0, 2)
                self.pose_split.setStretchFactor(1, 1)
                self.pose_split.setSizes([760, 440])
                self.pose_split.installEventFilter(self)
                self.pose_split.splitterMoved.connect(self._remember_pose_split_adjustment)
                self.linked_pose_panel.installEventFilter(self)
                self.linked_pose_panel.hide()
                self.linked_pose_panel.ligandActivated.connect(self._center_linked_pose_view)
                self.linked_pose_panel.query_image.residueActivated.connect(self._center_linked_residue)
                self.linked_pose_panel.exportRequested.connect(self._export_ligand_comparison)
                self.linked_pose_panel.detaching.connect(self._return_detached_structure)
                self.linked_pose_panel.detach_button.clicked.disconnect(self.linked_pose_panel.detach_diagram)
                self.linked_pose_panel.detach_button.clicked.connect(
                    lambda: self._open_interaction_review(self.linked_pose_panel.query))
                self.linked_pose_panel.detach_button.setText("Open 2D/3D…")
                self.result_canvas_split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
                self.result_canvas_split.setObjectName('structure_contact_splitter')
                self.result_canvas_split.setChildrenCollapsible(False)
                self.pose_split.setMinimumHeight(190)
                self.result_canvas_split.addWidget(self.pose_split)
                self.live_layout.addWidget(self.result_canvas_split, 1)
                self.show_2d_interactions = QtWidgets.QCheckBox('Show 2D interactions')
                self.show_2d_interactions.setChecked(True)
                self.show_2d_interactions.setToolTip('Hide the 2D panel to browse structures without starting new PLIP calculations.')
                self.show_2d_interactions.toggled.connect(self._toggle_2d_interactions)
                self.linked_pose_panel.closeRequested.connect(lambda: self.show_2d_interactions.setChecked(False))
                self.pose_review_controls = QtWidgets.QWidget()
                pose_controls_layout = QtWidgets.QVBoxLayout(self.pose_review_controls)
                pose_controls_layout.setContentsMargins(0, 0, 0, 0)
                pose_options_row = QtWidgets.QHBoxLayout()
                pose_options_row.addWidget(self.show_2d_interactions)
                self.pose_calculation_actions = QtWidgets.QHBoxLayout()
                self.auto_plip_main = QtWidgets.QCheckBox('Automatically calculate PLIP interactions')
                self.auto_plip_main.setChecked(getattr(self, '_auto_plip_enabled', True))
                self.auto_plip_main.setToolTip('Uncheck to show saved PLIP results only. A running calculation is not stopped.')
                self.auto_plip_main.toggled.connect(self._set_auto_plip_enabled)
                self.calculate_plip_main = QtWidgets.QPushButton('Calculate PLIP for selected pose')
                self.calculate_plip_main.clicked.connect(self._calculate_selected_plip_main)
                self.batch_plip_main = QtWidgets.QPushButton('Calculate PLIP for all clusters')
                self.batch_plip_main.setToolTip('Calculate the lowest-energy representative of each cluster for the selected compound, reusing saved results.')
                self.batch_plip_main.clicked.connect(self._toggle_cluster_plip_batch)
                pose_options_row.addWidget(self.auto_plip_main)
                pose_options_row.addStretch()
                self.show_result_display_options = QtWidgets.QToolButton()
                self.show_result_display_options.setText('3D display options')
                self.show_result_display_options.setCheckable(True)
                self.show_result_display_options.setToolButtonStyle(QtCore.Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                self.show_result_display_options.setArrowType(QtCore.Qt.ArrowType.RightArrow)
                pose_options_row.addWidget(self.show_result_display_options)
                pose_controls_layout.addLayout(pose_options_row)
                self.pose_calculation_actions.addWidget(self.calculate_plip_main)
                self.pose_calculation_actions.addWidget(self.batch_plip_main)
                pose_controls_layout.addLayout(self.pose_calculation_actions)
                self.batch_plip_status = QtWidgets.QLabel()
                self.batch_plip_status.setWordWrap(True)
                self.batch_plip_status.hide()
                pose_controls_layout.addWidget(self.batch_plip_status)
                self.batch_plip_progress = QtWidgets.QProgressBar()
                self.batch_plip_progress.setFormat('%v / %m clusters processed')
                self.batch_plip_progress.hide()
                pose_controls_layout.addWidget(self.batch_plip_progress)
                self.cluster_contact_controls = ClusterContactControls(getattr(self.viewer_coordinator, 'adapter', None))
                self.result_display_options = QtWidgets.QWidget()
                display_options_layout = QtWidgets.QVBoxLayout(self.result_display_options)
                display_options_layout.setContentsMargins(0, 0, 0, 0)
                display_options_layout.addWidget(self.cluster_contact_controls)
                self.result_display_options.hide()
                self.show_result_display_options.toggled.connect(self.result_display_options.setVisible)
                self.show_result_display_options.toggled.connect(lambda expanded: self.show_result_display_options.setArrowType(
                    QtCore.Qt.ArrowType.DownArrow if expanded else QtCore.Qt.ArrowType.RightArrow))
                self.inline_contacts = ContactMeasurementsPanel(compact=True, protected_paths=self._protected_image_sources)
                self.inline_contacts.setObjectName('selected_pose_contact_measurements')
                self.inline_contacts.residueActivated.connect(self._center_result_contact)
                self.inline_contacts.exportSaved.connect(lambda path: self.statusBar().showMessage(f'Saved {path}', 8000))
                self.inline_contacts.hide()
                self.result_canvas_split.addWidget(self.inline_contacts)
                contact_handle = self.result_canvas_split.handle(1)
                contact_handle.setAccessibleName('Resize the contact table')
                contact_handle.setToolTip('Drag to give more room to the contact table or the structure views.')
                self.result_canvas_split.setStretchFactor(0, 1)
                self.result_canvas_split.setStretchFactor(1, 0)
                self.result_canvas_split.splitterMoved.connect(lambda *_: self.settings.setValue(
                    'review/contact_height', self.inline_contacts.height()))
                pose_controls_layout.addWidget(self.result_display_options)
                self.live_layout.addWidget(self.pose_review_controls)
                self.review_tabs.addTab(self.live_page, "Interactive structure")
            else:
                self.live_page = self.structural_view
                self.live_layout = None
                self.review_tabs.addTab(self.live_page, "Interactive structure")
            self._detached_structure_window = None
            self._paired_interaction_window = None
            self._structure_scene_artifacts = None
            self._selected_structure_scene = None
            self._selected_structure_scenes = []
            self.central_selection_status = QtWidgets.QLabel("No shared structural selection")
            self.central_selection_status.setObjectName("central_selection_status")
            self.central_selection_status.setWordWrap(True)
            self.candidates = NavigationTable(0, 4)
            self.candidates.setHorizontalHeaderLabels(("Candidate", "Rank", "Summary", "Evidence"))
            self.candidates.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
            self.candidates.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
            self.candidates.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
            enable_table_sorting(self.candidates, show_row_numbers=True)
            self.candidates.itemDoubleClicked.connect(self._show_candidate_evidence_details)
            self.candidates.itemClicked.connect(self._center_clicked_candidate)
            self.candidates.verticalHeader().sectionClicked.connect(self._center_candidate_row)
            self._candidate_evidence_dialogs = []
            self._site_expansion_dialog = None
            central = QtWidgets.QWidget()
            layout = QtWidgets.QVBoxLayout(central)
            layout.addWidget(self.automation_banner)
            layout.addWidget(self.summary)
            layout.addWidget(self.feedback_card)
            layout.addWidget(self.decision_banner)
            layout.addWidget(self.workspace_heading)
            layout.addWidget(self.workspace_context)
            self.review_splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
            self.review_splitter.setObjectName('structure_site_splitter')
            self.review_splitter.setChildrenCollapsible(False)
            self.review_splitter.setHandleWidth(6)
            self.review_splitter.setToolTip('')
            self.structure_review_container = QtWidgets.QWidget()
            self.structure_review_container.setAutoFillBackground(True)
            structure_layout = QtWidgets.QVBoxLayout(self.structure_review_container)
            structure_layout.setContentsMargins(0, 0, 0, 0)
            structure_layout.setSpacing(3)
            structure_layout.addWidget(self.review_tabs, 1)
            structure_layout.addWidget(self.central_selection_status)
            self.review_splitter.addWidget(self.structure_review_container)
            layout.addWidget(self.review_splitter, 6)
            self.pymol_controls = QtWidgets.QWidget()
            self.pymol_controls.setObjectName("pymol_review_controls")
            self.pymol_controls.setAutoFillBackground(True)
            viewer_row = QtWidgets.QGridLayout(self.pymol_controls)
            viewer_row.setContentsMargins(0, 0, 0, 0)
            viewer_row.setHorizontalSpacing(6)
            viewer_row.setVerticalSpacing(2)
            self.viewer_button = QtWidgets.QPushButton(
                "Load selected scene" if self.viewer_widget is not None
                else "Open selected scene in PyMOL"
            )
            self.viewer_button.setObjectName("open_pymol_review_button")
            self.viewer_button.clicked.connect(self.open_visual_review)
            # Embedded scenes are selected and loaded directly from the scene
            # chooser.  Never expose a control that looks like it launches a
            # second PyMOL application while that workspace is active.
            self.viewer_button.setVisible(self.viewer_widget is None)
            self.reset_view_button = QtWidgets.QPushButton("Reset to report view")
            self.reset_view_button.setObjectName("reset_report_view_button")
            self.reset_view_button.clicked.connect(self.reset_report_view)
            self.detach_viewer_button = QtWidgets.QPushButton("Detach PyMOL")
            self.detach_viewer_button.setObjectName("detach_embedded_viewer_button")
            self.detach_viewer_button.setVisible(self.viewer_widget is not None)
            self.detach_viewer_button.setToolTip("Open the full PyMOL interface using this same live scene and camera; closing it returns to the workspace.")
            self.detach_viewer_button.clicked.connect(self.open_full_pymol)
            self.decision_synopsis_button = QtWidgets.QPushButton("Review decision…")
            self.decision_synopsis_button.setObjectName("decision_synopsis_button")
            self.decision_synopsis_button.clicked.connect(self.show_decision_synopsis)
            self.full_synopsis_button = QtWidgets.QPushButton("Full synopsis report")
            self.full_synopsis_button.setObjectName("full_synopsis_report_button")
            self.full_synopsis_button.clicked.connect(self.show_full_synopsis_report)
            self.viewer_status = QtWidgets.QLabel(
                "Interactive structure has not been loaded"
                if self.viewer_widget is not None else "PyMOL review has not been opened"
            )
            self.scene_choice_label = QtWidgets.QLabel("Scene:")
            viewer_row.addWidget(self.scene_choice_label, 0, 0)
            viewer_row.addWidget(self.structure_scene_choice, 0, 1)
            viewer_row.addWidget(self.viewer_button, 0, 3)
            viewer_row.addWidget(self.detach_viewer_button, 0, 4)
            viewer_row.addWidget(self.reset_view_button, 0, 5)
            viewer_row.addWidget(self.decision_synopsis_button, 0, 6)
            viewer_row.addWidget(self.full_synopsis_button, 0, 7)
            viewer_row.setColumnStretch(1, 1)
            viewer_row.addWidget(self.viewer_status, 2, 0, 1, 8)
            self.site_box_toggle = QtWidgets.QCheckBox('Search boxes')
            self.site_box_toggle.setObjectName('review_show_docking_boxes')
            self.site_box_toggle.setToolTip('Toggle the search boxes while keeping the selected pockets and ligands visible.')
            self.site_box_toggle.toggled.connect(self._apply_site_box_visibility)
            self.all_pockets_toggle = QtWidgets.QCheckBox('All pockets')
            self.all_pockets_toggle.setObjectName('review_show_all_pockets')
            self.all_pockets_toggle.setChecked(True)
            self.all_pockets_toggle.setToolTip('Show all predicted pocket surfaces. Select one pocket to focus on it.')
            self.all_pockets_toggle.toggled.connect(self._update_all_pockets)
            self.site_box_toggle.toggled.connect(self._restore_unselected_pocket_overview)
            self.pocket_controls = pocket_controls = QtWidgets.QHBoxLayout()
            pocket_controls.setSpacing(8)
            pocket_controls.addWidget(self.all_pockets_toggle)
            self.hide_pockets_toggle = QtWidgets.QCheckBox('Hide all pockets')
            self.hide_pockets_toggle.setToolTip('Hide pocket surfaces while keeping the site selection, ligands and search-box setting.')
            self.hide_pockets_toggle.toggled.connect(self._update_hide_pockets)
            pocket_controls.addWidget(self.hide_pockets_toggle)
            pocket_controls.addWidget(self.site_box_toggle)
            self.pocket_pan_toggle = QtWidgets.QCheckBox('Animate centering')
            self.pocket_pan_toggle.setObjectName('animate_pocket_centering')
            self.pocket_pan_toggle.setToolTip('Uncheck to center immediately when you click a pocket.')
            pocket_controls.addWidget(self.pocket_pan_toggle)
            self.removed_residue_labels = QtWidgets.QCheckBox('Label removed residues')
            self.removed_residue_labels.setChecked(True)
            self.removed_residue_labels.setToolTip('Show labels next to removed-residue markers in the selected pocket.')
            self.removed_residue_labels.toggled.connect(self._show_removed_residue_locations)
            self.removed_residue_labels.hide()
            pocket_controls.addWidget(self.removed_residue_labels)
            self.receptor_surface_control = ReceptorSurfaceControl(self)
            pocket_controls.addWidget(self.receptor_surface_control)
            pocket_controls.addStretch()
            self.fit_receptor_button = QtWidgets.QPushButton('Fit receptor')
            self.fit_receptor_button.setToolTip('Center and fit the full receptor in the 3D view.')
            self.fit_receptor_button.clicked.connect(self._reset_receptor_fit)
            pocket_controls.addWidget(self.fit_receptor_button)
            viewer_row.addLayout(pocket_controls, 0, 2)
            self.pymol_controls.installEventFilter(self)
            self.pymol_controls.hide()
            self.review_tabs.currentChanged.connect(self._review_mode_changed)
            self._review_mode_changed(self.review_tabs.currentIndex())
            structure_layout.addWidget(self.pymol_controls)
            self.review_splitter.addWidget(self.candidates)
            self.review_splitter.handle(1).setToolTip('Drag to resize the panels')
            self.review_splitter.setStretchFactor(0, 4)
            self.review_splitter.setStretchFactor(1, 1)
            self.review_splitter.setSizes([570, 110])
            self.region_approval_controls = QtWidgets.QWidget()
            self.region_approval_controls.setAutoFillBackground(True)
            approval_row = QtWidgets.QHBoxLayout(self.region_approval_controls)
            approval_row.setContentsMargins(0, 0, 0, 0)
            approval_row.setSpacing(6)
            self.candidate_review_button = QtWidgets.QPushButton(
                "Review selected region in 3D"
            )
            self.candidate_review_button.setObjectName("review_selected_candidate_button")
            self.candidate_review_button.setToolTip(
                "Open the retained receptor, pocket coordinates, and proposed box. "
                "Viewing does not approve the region."
            )
            self.candidate_review_button.clicked.connect(
                self.open_selected_candidate_review
            )
            self.rationale = QtWidgets.QLineEdit()
            self.rationale.setPlaceholderText("Optional decision note")
            self.rationale.setToolTip("Record why you chose these regions. This note is saved with your approval.")
            self.approve_button = QtWidgets.QPushButton("Approve selected docking region(s)")
            self.approve_button.setObjectName("approve_regions_button")
            self.approve_button.clicked.connect(self.approve_selected_regions)
            self.change_sites_review_button = QtWidgets.QPushButton('Change approved sites')
            self.change_sites_review_button.clicked.connect(self.reopen_site_review)
            self.change_sites_review_button.hide()
            approval_row.addWidget(self.candidate_review_button)
            self.combine_sites_button = QtWidgets.QPushButton('Combine selected sites…')
            self.combine_sites_button.setObjectName('combine_sites_button')
            self.combine_sites_button.setToolTip('Preview a box covering the experimental ligands of two or more selected sites.')
            self.combine_sites_button.clicked.connect(self.combine_selected_sites)
            approval_row.addWidget(self.combine_sites_button)
            approval_row.addWidget(self.rationale, 1)
            approval_row.addWidget(self.change_sites_review_button)
            approval_row.addWidget(self.approve_button)
            for strip in (self.pymol_controls, self.region_approval_controls):
                for control in strip.findChildren(QtWidgets.QAbstractButton):
                    control.setAttribute(QtCore.Qt.WidgetAttribute.WA_MacSmallSize)
            layout.addWidget(self.region_approval_controls)
            self.setCentralWidget(central)

            self.view_toolbar = self.addToolBar("View")
            self.view_toolbar.setObjectName("view_toolbar")
            self.scientific_detail_action = self.view_toolbar.addAction("Scientific Detail")
            self.scientific_detail_action.setCheckable(True)
            self.focus_canvas_action = self.view_toolbar.addAction("Focus canvas")
            self.focus_canvas_action.setCheckable(True)
            self.focus_canvas_action.setShortcut("Ctrl+Shift+F")
            self.focus_canvas_action.toggled.connect(self.set_canvas_focus_mode)

            self.scientific_detail_panel = ScientificDetailPanel()
            self.event_view = self.scientific_detail_panel.view
            self.log_view = QtWidgets.QPlainTextEdit()
            self.log_view.setReadOnly(True)
            self.report_list = QtWidgets.QListWidget()
            self.report_list.itemDoubleClicked.connect(self.open_artifact)
            self.workflow_detail_dock = self._dock("Scientific Workflow Detail", self.scientific_detail_panel, QtCore.Qt.DockWidgetArea.RightDockWidgetArea, "workflow_detail_dock")
            self.scientific_detail_action.triggered.connect(
                lambda checked: self._set_auxiliary_dock_visible(
                    self.workflow_detail_dock,
                    QtCore.Qt.DockWidgetArea.RightDockWidgetArea, checked,
                )
            )
            self.workflow_detail_dock.visibilityChanged.connect(
                self.scientific_detail_action.setChecked
            )
            self.logs_dock = self._dock("Complete Logs", self.log_view, QtCore.Qt.DockWidgetArea.BottomDockWidgetArea, "logs_dock")
            self.reports_dock = self._dock("Reports and Study Files", self.report_list, QtCore.Qt.DockWidgetArea.BottomDockWidgetArea, "reports_dock")
            self.tabifyDockWidget(self.logs_dock, self.reports_dock)
            self.logs_dock.hide()
            self.reports_dock.hide()
            self.logs_action = self._add_auxiliary_dock_action(
                "Logs", self.logs_dock, QtCore.Qt.DockWidgetArea.BottomDockWidgetArea,
            )
            self.artifacts_action = self._add_auxiliary_dock_action(
                "Study files", self.reports_dock, QtCore.Qt.DockWidgetArea.BottomDockWidgetArea,
            )
            self.score_help = ScoreHelp(self)
            self.pocket_evidence_panel = PocketEvidencePanel()
            self.pocket_score_plot = PocketScorePlot(top_count=5, include_experimental=False, include_selected=False)
            self.pocket_score_scroll = QtWidgets.QScrollArea()
            self.pocket_score_scroll.setWidgetResizable(True)
            self.pocket_score_scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.pocket_score_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
            self.pocket_score_scroll.setMinimumHeight(90)
            self.pocket_score_scroll.setWidget(self.pocket_score_plot)
            self.pocket_score_plot._adjust_plot_height()
            self.pocket_score_scroll.setMaximumHeight(self.pocket_score_plot.height())
            self.pocket_score_plot.layoutHeightChanged.connect(self.pocket_score_scroll.setMaximumHeight)
            self.pocket_graph_area = QtWidgets.QWidget()
            graph_layout = QtWidgets.QVBoxLayout(self.pocket_graph_area)
            graph_layout.setContentsMargins(0, 0, 0, 0)
            graph_layout.setSpacing(4)
            graph_layout.addWidget(self.pocket_score_scroll, 1)
            graph_actions = QtWidgets.QHBoxLayout()
            graph_actions.setContentsMargins(6, 0, 6, 0)
            graph_actions.setSpacing(4)
            self.pocket_graph_summary = QtWidgets.QLabel('Top 5 sites')
            self.pocket_graph_summary.setWordWrap(True)
            graph_actions.addWidget(self.pocket_graph_summary, 1)
            self.show_selected_site_button = QtWidgets.QPushButton('Add selected site')
            self.show_selected_site_button.setToolTip('Add or remove the selected site from the main graph.')
            self.show_selected_site_button.clicked.connect(self._toggle_selected_site_on_graph)
            self.show_selected_site_button.hide()
            graph_actions.addWidget(self.show_selected_site_button)
            self.full_pocket_graph_button = QtWidgets.QPushButton('Show all sites…')
            self.full_pocket_graph_button.setObjectName('show_all_pocket_graph')
            self.full_pocket_graph_button.clicked.connect(self.show_full_pocket_graph)
            graph_actions.addWidget(self.full_pocket_graph_button)
            graph_layout.addLayout(graph_actions)
            self.select_experimental_sites = QtWidgets.QCheckBox('Select all experimental sites')
            self.select_experimental_sites.setObjectName('select_all_experimental_sites')
            self.select_experimental_sites.setToolTip(
                'Select regions with retained experimental ligand evidence. Approve your selection to use these regions.'
            )
            self.select_experimental_sites.clicked.connect(self._toggle_experimental_sites)
            self.select_experimental_sites.hide()
            graph_layout.addWidget(self.select_experimental_sites)
            self.pocket_choice_help = ExplanationLabel(
                'Choosing one or more sites',
                'Choosing docking sites and reading pose confidence',
                'To choose a site, look for a deposited or aligned experimental ligand and check '
                'that the search box covers its binding region. Use P2Rank rank to prioritize predicted '
                'pockets when experimental evidence is limited.\n\n'
                'If the evidence favors one site, start there. If several distinct sites have '
                'credible evidence and the target site is uncertain, searching each separately '
                'keeps those alternatives available and takes more compute. Review the leading poses '
                'and interactions separately for each pocket.\n\n'
                'Pose confidence is available after docking when the method and site have a matching '
                'calibration. A site without an estimate may still have experimental support.\n\n'
                'First pose and Any of top 3 describe pose recovery at an individual site, assuming '
                'the compound binds there. They do not estimate which pocket is correct. Keep confidence '
                'estimates per site instead of adding them or using them alone to rank sites.',
            )
            self.pocket_choice_help.setObjectName('pocket_choice_help')
            graph_help = QtWidgets.QHBoxLayout()
            graph_help.addWidget(self.pocket_choice_help, 1)
            self.pocket_score_help = self.score_help.button(
                'Explain score…', lambda: self.pocket_score_plot.detector.lower())
            graph_help.addWidget(self.pocket_score_help)
            graph_layout.addLayout(graph_help)
            self.pocket_score_plot.candidateActivated.connect(self._select_plotted_candidate)
            self.full_pocket_graph_dialog = QtWidgets.QDialog(self, QtCore.Qt.WindowType.Window)
            self.full_pocket_graph_dialog.setWindowTitle('All docking-site scores')
            self.full_pocket_graph_dialog.resize(1050, 420)
            full_layout = QtWidgets.QVBoxLayout(self.full_pocket_graph_dialog)
            full_layout.addWidget(QtWidgets.QLabel('All sites; scroll horizontally to see the complete graph.'))
            full_scroll = QtWidgets.QScrollArea()
            full_scroll.setWidgetResizable(True)
            self.full_pocket_score_plot = PocketScorePlot()
            full_scroll.setWidget(self.full_pocket_score_plot)
            full_layout.addWidget(full_scroll, 1)
            self.full_pocket_score_help = self.score_help.button(
                'Explain score…', lambda: self.full_pocket_score_plot.detector.lower())
            full_layout.addWidget(self.full_pocket_score_help, alignment=QtCore.Qt.AlignmentFlag.AlignLeft)
            close_graph = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
            close_graph.rejected.connect(self.full_pocket_graph_dialog.hide)
            full_layout.addWidget(close_graph)
            self.full_pocket_score_plot.candidateActivated.connect(self._select_plotted_candidate)
            self.pocket_evidence_panel.set_viewer_presentation(
                embedded=self.viewer_widget is not None
            )
            self.pocket_evidence_panel.ligandRequested.connect(self.show_evidence_ligand)
            self.pocket_evidence_panel.ligandCenterRequested.connect(self.center_evidence_ligand)
            self.pocket_evidence_panel.interactionsRequested.connect(self.render_evidence_interactions)
            self.pocket_evidence_panel.residuesRequested.connect(self.highlight_evidence_residues)
            self.pocket_evidence_panel.ligandsRequested.connect(self.show_evidence_ligands)
            self.pocket_evidence_panel.selectionChanged.connect(self.sync_evidence_selection)
            self.pocket_evidence_page = QtWidgets.QWidget()
            self.pocket_evidence_panel.paint_scope = self.pocket_evidence_page
            evidence_page_layout = QtWidgets.QVBoxLayout(self.pocket_evidence_page)
            evidence_page_layout.setContentsMargins(0, 0, 0, 0)
            evidence_page_layout.setSpacing(4)
            self.pocket_evidence_splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
            self.pocket_evidence_splitter.setObjectName("scientific_evidence_splitter")
            self.pocket_evidence_splitter.addWidget(self.pocket_graph_area)
            self.pocket_evidence_splitter.addWidget(self.pocket_evidence_panel)
            self.pocket_evidence_splitter.setCollapsible(1, False)
            self.pocket_evidence_splitter.setStretchFactor(0, 0)
            self.pocket_evidence_splitter.setStretchFactor(1, 1)
            self.pocket_evidence_splitter.setHandleWidth(8)
            self.pocket_evidence_splitter.handle(1).setToolTip(
                "Drag up to show more ligand rows. Drag down to enlarge the pocket plot."
            )
            self.pocket_evidence_splitter.installEventFilter(self)
            self.pocket_evidence_splitter.splitterMoved.connect(
                lambda height, _index: self.settings.setValue("review/evidence_graph_height", height)
            )
            evidence_page_layout.addWidget(self.pocket_evidence_splitter, 1)
            self.pocket_evidence_actions = QtWidgets.QFrame()
            evidence_actions = QtWidgets.QVBoxLayout(self.pocket_evidence_actions)
            evidence_actions.setContentsMargins(6, 4, 6, 4)
            evidence_actions.setSpacing(4)
            for control in (self.pocket_evidence_panel.note,
                            self.pocket_evidence_panel.supporting_toggle,
                            self.pocket_evidence_panel.additional_input_toggle,
                            self.pocket_evidence_panel.fragment_filter,
                            self.pocket_evidence_panel.render_2d_button):
                self.pocket_evidence_panel.content_layout.removeWidget(control)
                evidence_actions.addWidget(control)
            self.pocket_evidence_panel.additional_input_toggle.toggled.connect(self._show_additional_input_ligands)
            self.pocket_evidence_panel.fragment_toggle.toggled.connect(self._show_fragment_screening_ligands)
            evidence_page_layout.addWidget(self.pocket_evidence_actions)
            self.pocket_evidence_dock = self._dock(
                "Experimental PDB Evidence", self.pocket_evidence_page,
                QtCore.Qt.DockWidgetArea.RightDockWidgetArea, "pocket_evidence_dock",
            )
            self._build_setup_dock()
            self._build_finalization_dock()
            self._build_screening_dock()
            self._build_screening_results_dock()
            self._build_workflow_navigation_dock()
            self._establish_default_dock_layout()
            # Results Review is shown in the workspace at stage 6.
            self.screening_results_dock.hide()
            self.save_image = save_image_button(self, [
                ('3D PyMOL view', lambda: self.viewer_widget is not None and self.viewer_widget.isVisible(),
                 self._export_current_pymol_image),
                ('Selected 2D interaction diagram — original resolution',
                 lambda: self._export_diagram_path() is not None, self._export_selected_diagram),
                ('Pocket-ranking plot', lambda: bool(self.full_pocket_score_plot.points),
                 lambda: ImageExport(self.full_pocket_score_plot.grab().toImage(),
                     {'kind': 'pocket_ranking_plot', 'study_id': self.study_id,
                      'detector': self.pocket_score_plot.detector}, self._protected_image_sources())),
                ('3D PyMOL view — ray-traced PNG',
                 lambda: self.viewer_widget is not None and self.viewer_widget.isVisible(),
                 lambda: self._export_current_pymol_image(ray=True)),
            ])
            self.view_toolbar.addWidget(self.save_image)
            self._render_results_session_status(self.session.selection)
            self._render_central_selection_status(self.session.selection)
            self.statusBar().showMessage("Selections are proposals until explicitly approved through the application host")

        def _protected_image_sources(self):
            paths = [artifact.path for artifact in self.state.artifacts]
            query = getattr(getattr(self, 'linked_pose_panel', None), 'query', None)
            if query:
                paths.extend((query.diagram, query.ligand, query.receptor, query.interactions))
            return tuple(p for p in paths if p)

        def _export_current_pymol_image(self, *, ray=False):
            return pymol_export(self.viewer_widget, {'study_id': self.study_id}, self._protected_image_sources(), ray=ray)

        def _export_diagram_path(self):
            if getattr(self, '_paired_interaction_window', None) is not None:
                return self.linked_pose_panel.query.diagram
            value = self.interaction_diagram_choice.currentData()
            if value and getattr(self, '_interaction_source_pixmap', None) is not None:
                path = Path(str(value))
                if path.is_file():
                    return path
            query = getattr(getattr(self, 'linked_pose_panel', None), 'query', None)
            return query.diagram if query and query.diagram.is_file() else None

        def _export_selected_diagram(self):
            path = self._export_diagram_path()
            if path is None:
                raise ValueError('Select a retained 2D diagram first.')
            view = pose_view(path)
            if view:
                result = diagram_export(view)
                result.protected_paths += self._protected_image_sources()
                return result
            return ImageExport(QtGui.QImage(str(path)),
                {'kind': 'retained_2d_diagram', 'source': str(path.resolve()), 'study_id': self.study_id},
                self._protected_image_sources() + (path,))


        def _establish_default_dock_layout(self) -> None:
            """Provide a readable three-column baseline before optional saved state."""
            self.resizeDocks(
                [self.workflow_navigation_dock], [self._default_workflow_width],
                QtCore.Qt.Orientation.Horizontal,
            )
            self.resizeDocks(
                [self.study_setup_dock], [self._default_workflow_width],
                QtCore.Qt.Orientation.Horizontal,
            )
            self.resizeDocks(
                [self.workflow_detail_dock, self.pocket_evidence_dock],
                [260, 700], QtCore.Qt.Orientation.Vertical,
            )
            self.resizeDocks(
                [self.pocket_evidence_dock], [self._default_evidence_width],
                QtCore.Qt.Orientation.Horizontal,
            )

        def _build_setup_dock(self) -> None:
            panel = self.study_setup_panel = StudySetupPanel()
            self.input_pdb = panel.input_pdb
            self.output_directory = panel.output_directory
            self.site_mode = panel.site_mode
            self.study_pathway = panel.pathway
            self.control_engine = panel.control_engine
            self.control_tier = panel.control_tier
            self.ligand_resname = panel.ligand_resname
            self.pocket_engine = panel.pocket_engine
            from .input_preview import MoleculeInspectorPanel
            self.molecule_inspector = MoleculeInspectorPanel(self)
            panel.molecule_preview_slot.layout().addWidget(self.molecule_inspector, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
            self.molecule_inspector.bothRequested.connect(self.preview_input_structure)
            self.molecule_inspector.referenceRequested.connect(self.use_inspected_reference)
            self.ligand_resname.currentIndexChanged.connect(self._sync_inspected_reference)
            self.start_preparation_button = panel.prepare_button
            self.cancel_job_button = panel.cancel_button
            panel.chooseInputRequested.connect(self.choose_input_pdb)
            panel.chooseProtocolRequested.connect(self.choose_saved_protocol)
            panel.reviewProtocolRequested.connect(self.review_imported_protocol)
            panel.fetchInputRequested.connect(self.fetch_input_pdb)
            panel.previewInputRequested.connect(self.preview_input_structure)
            panel.previewMoleculeRequested.connect(self.preview_molecule_2d)
            self.input_pdb.textChanged.connect(self._refresh_input_preview_button)
            self.input_pdb.textChanged.connect(self._suggest_study_output_directory)
            self.input_pdb.textChanged.connect(lambda *_args: setattr(self, '_draft_reference_sha256', None))
            self.input_pdb.editingFinished.connect(self.refresh_input_coordinate_evidence)
            self.input_pdb.editingFinished.connect(
                lambda: self.detect_bound_ligands(quiet=True)
                if self.study_pathway.currentData() == "control" else None
            )
            self.study_pathway.currentIndexChanged.connect(
                lambda: self.detect_bound_ligands(quiet=True)
                if self.study_pathway.currentData() == "control" else None
            )
            self.input_pdb.textChanged.connect(self._update_draft_setup_cue)
            self.output_directory.textChanged.connect(self._update_draft_setup_cue)
            self.study_pathway.currentIndexChanged.connect(self._update_draft_setup_cue)
            self.ligand_resname.currentIndexChanged.connect(self._update_draft_setup_cue)
            panel.detectLigandsRequested.connect(self.detect_bound_ligands)
            panel.reviewModelChangesRequested.connect(self.review_receptor_changes)
            panel.chooseOutputRequested.connect(self.choose_output_directory)
            panel.prepareRequested.connect(self.start_preparation)
            panel.cancelRequested.connect(self.cancel_active_job)
            self.study_setup_dock = self._dock("Study Setup", panel, QtCore.Qt.LeftDockWidgetArea, "study_setup_dock")

        def _build_finalization_dock(self) -> None:
            panel = self.protocol_finalization_panel = ProtocolFinalizationPanel()
            panel.change_sites_button.clicked.connect(self.reopen_site_review)
            panel.prepareReviewedRequested.connect(self.prepare_reviewed_receptor)
            panel.reviewModelChangesRequested.connect(self.review_receptor_changes)
            aliases = {
                "final_output_directory": "output_directory", "protocol_engine": "engine",
                "protocol_ph": "ph", "protocol_conformers": "conformers",
                "protocol_seeds": "seeds", "protocol_base_seed": "base_seed",
                "protocol_exhaustiveness": "exhaustiveness", "protocol_modes": "modes",
                "protocol_energy_range": "energy_range", "exploratory_approval": "approval",
                "protocol_ad4_runs":"ad4_runs", "protocol_ad4_heuristic_cap":"ad4_heuristic_cap",
                "finalize_button": "finalize_button", "open_final_report_button": "open_report_button",
                "open_bundle_location_button": "open_bundle_button", "finalization_status": "status",
            }
            for window_name, panel_name in aliases.items():
                setattr(self, window_name, getattr(panel, panel_name))
            panel.chooseOutputRequested.connect(self.choose_final_output_directory)
            panel.finalizeRequested.connect(self.start_protocol_finalization)
            panel.continue_screening_button.clicked.connect(self._continue_after_control)
            panel.control_experimental_contacts.clicked.connect(lambda: self._inspect_control_contacts())
            panel.control_docked_contacts.clicked.connect(lambda: self._inspect_control_contacts(docked=True))
            self._add_report_menu(self.open_final_report_button, self.open_final_report)
            panel.openBundleRequested.connect(self.open_bundle_location)
            panel.approvalChanged.connect(self.refresh)
            panel.engine.currentIndexChanged.connect(lambda _: self.refresh())
            self.protocol_finalization_dock = self._dock("Finalize Reusable Protocol", panel, QtCore.Qt.LeftDockWidgetArea, "protocol_finalization_dock")

        def _build_screening_dock(self) -> None:
            panel = self.screening_setup_panel = ScreeningSetupPanel()
            aliases = {
                "screen_ligands": "ligands", "screen_output": "output",
                "screen_analysis": "analysis", "screen_representatives": "representatives",
                "screen_cluster_rmsd": "cluster_rmsd", "screen_stop_on_error": "stop_on_error",
                "screen_exploratory_approval": "approval", "preview_screening_button": "preview_button",
                "start_screening_button": "run_button", "screening_status": "status",
            }
            for window_name, panel_name in aliases.items():
                setattr(self, window_name, getattr(panel, panel_name))
            self._screening_plan = None
            self._ligand_read_generation = 0
            self._ligand_read_tasks = set()
            panel.library_panel.loadRequested.connect(self.read_screening_library)
            panel.library_panel.columnsApprovalRequested.connect(self.read_screening_library)
            panel.library_panel.sheetRequested.connect(lambda sheet: self.read_screening_library(sheet=sheet))
            panel.library_panel.previewRequested.connect(self.preview_library_record)
            panel.library_panel.bothRequested.connect(self.preview_library_both)
            panel.library_panel.selectionChanged.connect(self._invalidate_screening_plan)
            panel.library_panel.selectionChanged.connect(self._remember_screening_library)
            panel.ligands.textChanged.connect(self._clear_screening_library)
            panel.chooseFileRequested.connect(self.choose_screen_ligand_file)
            panel.chooseDirectoryRequested.connect(self.choose_screen_ligand_directory)
            panel.chooseOutputRequested.connect(self.choose_screen_output)
            panel.previewRequested.connect(self.preview_screening)
            panel.runRequested.connect(self.start_screening)
            panel.another_run_button.clicked.connect(self._dock_more_compounds)
            panel.inputsChanged.connect(self._invalidate_screening_plan)
            panel.approvalChanged.connect(self._update_screening_controls)
            self.screening_dock = self._dock("Locked-Protocol Screening", panel, QtCore.Qt.LeftDockWidgetArea, "locked_protocol_screening_dock")

        def _build_screening_results_dock(self) -> None:
            self.results_review_panel = ResultsReviewPanel(self.poseedit_runtime)
            panel = self.results_review_panel
            panel.set_viewer_presentation(embedded=self.viewer_widget is not None)
            panel.qm_button.clicked.connect(self._calculate_result_qm)
            panel.export_ranked_poses_button.clicked.connect(self._export_ranked_poses)
            # Compatibility aliases keep the existing scientific controller
            # methods stable while the presentation component is extracted.
            self.results_session_status = panel.session_status
            self.screening_results = panel.screening_results
            self.cluster_comparison = panel.cluster_comparison
            self.cluster_comparison.itemSelectionChanged.connect(self._cluster_comparison_selected)
            panel.site_filter.currentIndexChanged.connect(self._result_site_filter_changed)
            self.cluster_comparison.model().layoutChanged.connect(self._apply_result_site_filter)
            self.poseedit_runtime_status = panel.renderer_status
            self.pose_review_mode = panel.review_mode
            self.pose_cluster_filter = panel.cluster_filter
            self.interaction_diagram_choice = panel.diagram_choice
            self.smooth_site_pan = panel.smooth_site_pan
            self.pocket_pan_toggle.setChecked(self.smooth_site_pan.isChecked())
            self.pocket_pan_toggle.toggled.connect(self.smooth_site_pan.setChecked)
            self.smooth_site_pan.toggled.connect(self.pocket_pan_toggle.setChecked)
            self.interaction_diagram_view = panel.diagram_view
            self.interaction_scroll = panel.diagram_scroll
            self.interaction_context = panel.interaction_context
            self.interaction_zoom = panel.interaction_zoom
            self.pose_results = panel.pose_results
            self.open_screen_report_button = panel.open_report_button
            self.dock_more_button = panel.dock_more_button
            self.choose_run_reports_button = panel.choose_run_reports_button
            self.open_pose_session_button = panel.open_pose_session_button
            self.sync_pose_button = panel.sync_pose_button
            self.open_interaction_diagram_button = panel.open_diagram_button
            if self.viewer_widget is not None:
                self.linked_pose_panel.detach_button.installEventFilter(self)
                self.open_interaction_diagram_button.setVisible(not self.linked_pose_panel.detach_button.isVisible())

            self.screening_results.itemSelectionChanged.connect(
                self._screening_result_selection_changed
            )
            # Clicking an already-selected compound must also return from an
            # independently opened report scene to that compound's results.
            self.screening_results.itemClicked.connect(
                lambda _item: self._screening_result_selection_changed()
            )
            self.pose_review_mode.currentIndexChanged.connect(self._pose_review_mode_changed)
            self.pose_cluster_filter.currentIndexChanged.connect(self._apply_pose_cluster_filter)
            self.pose_results.model().layoutChanged.connect(self._apply_pose_cluster_filter)
            self.interaction_diagram_choice.currentIndexChanged.connect(
                self._show_selected_interaction_diagram
            )
            self.interaction_diagram_choice.activated.connect(self._show_selected_interaction_diagram)
            self.interaction_diagram_view.activated.connect(
                self._activate_interaction_ligand
            )
            self.interaction_zoom.currentIndexChanged.connect(self._interaction_zoom_changed)
            self.pose_results.itemSelectionChanged.connect(self._expanded_pose_selection_changed)
            for confidence_table in (self.cluster_comparison, self.pose_results):
                confidence_table.itemClicked.connect(panel.pose_recovery.explain_item)
                confidence_table.itemActivated.connect(panel.pose_recovery.explain_item)
                confidence_table.horizontalHeader().explanationRequested.connect(self.score_help.show_ranking)
            for score_table in (self.screening_results, self.cluster_comparison, self.pose_results):
                self.score_help.connect_table(score_table)
            self.pose_results.itemClicked.connect(self._explain_predicted_affinity)
            self.pose_results.itemActivated.connect(self._explain_predicted_affinity)
            self._add_report_menu(self.open_screen_report_button, self.open_screening_report)
            self._add_study_report_choices(self.open_screen_report_button.menu())
            self.dock_more_button.clicked.connect(self._dock_more_compounds)
            self.choose_run_reports_button.clicked.connect(self.choose_run_reports)
            panel.reference_scores_button.clicked.connect(lambda: self._dock_reference_ligand(reference_panel=True))
            panel.template_guidance_button.clicked.connect(lambda: self._dock_reference_ligand(template_guidance=True))
            self.open_pose_session_button.clicked.connect(self.open_selected_pose_session)
            self.sync_pose_button.clicked.connect(self.sync_selected_pose_to_pymol)
            self.open_interaction_diagram_button.clicked.connect(
                self.open_selected_interaction_diagram
            )
            self.screening_results_dock = self._dock(
                "Results Review", panel,
                QtCore.Qt.RightDockWidgetArea, "screening_results_dock",
            )

        def eventFilter(self, watched, event):
            if watched is getattr(self, 'feedback_card', None) and event.type() == QtCore.QEvent.Type.Resize:
                self._layout_feedback_banner()
            if (watched is getattr(self, 'pymol_controls', None)
                    and event.type() in (QtCore.QEvent.Type.Resize, QtCore.QEvent.Type.LayoutRequest)):
                self._layout_pocket_controls()
            if (watched is getattr(self, 'pocket_evidence_splitter', None)
                    and event.type() == QtCore.QEvent.Type.Resize):
                QtCore.QTimer.singleShot(0, self._fit_pocket_evidence_height)
            linked_panel = getattr(self, 'linked_pose_panel', None)
            if ((watched is getattr(self, 'pose_split', None) and event.type() == QtCore.QEvent.Type.Resize)
                    or (watched is linked_panel and event.type() == QtCore.QEvent.Type.Show)):
                QtCore.QTimer.singleShot(0, self._fit_default_pose_split)
            if linked_panel is not None and watched is linked_panel.detach_button:
                if event.type() == QtCore.QEvent.Type.Show:
                    self.open_interaction_diagram_button.hide()
                elif event.type() == QtCore.QEvent.Type.Hide:
                    self.open_interaction_diagram_button.show()
            return super().eventFilter(watched, event)

        def _layout_pocket_controls(self):
            grid = self.pymol_controls.layout()
            pocket = self.pocket_controls
            widths = [item.sizeHint().width() for index in range(grid.count())
                      if (item := grid.itemAt(index)).widget() is not None
                      and item.widget() is not self.viewer_status and not item.widget().isHidden()]
            pocket_widths = [control.sizeHint().width() for index in range(pocket.count())
                             if (control := pocket.itemAt(index).widget()) is not None and not control.isHidden()]
            pocket_width = sum(pocket_widths) + max(0, len(pocket_widths) - 1) * pocket.spacing()
            needed = pocket_width + sum(widths) + len(widths) * grid.horizontalSpacing()
            row = int(bool(pocket_widths) and needed > self.pymol_controls.contentsRect().width())
            if grid.getItemPosition(grid.indexOf(pocket))[0] != row:
                grid.removeItem(pocket)
                grid.addLayout(pocket, row, 0 if row else 2, 1, 8 if row else 1)

        def _layout_feedback_banner(self):
            """Keep the message and actions on one row when there's room."""
            layout = self.feedback_action_row
            buttons = [layout.itemAt(i).widget() for i in range(layout.count())]
            widths = [button.sizeHint().width() for button in buttons if not button.isHidden()]
            self.feedback_actions.setVisible(bool(widths))
            action_width = sum(widths) + max(0, len(widths) - 1) * layout.spacing()
            margins = self.feedback_card.layout().contentsMargins()
            width = self.feedback_card.contentsRect().width() - margins.left() - margins.right()
            heading_width = self.feedback_heading.fontMetrics().horizontalAdvance(self.feedback_heading.text())
            message_width = heading_width + self.feedback_text.fontMetrics().averageCharWidth() * 19
            directions = QtWidgets.QBoxLayout.Direction
            inline = not widths or width >= message_width + action_width + self.feedback_contents_row.spacing() + 8
            remaining = width - action_width if inline else width
            for row, horizontal in ((self.feedback_contents_row, inline),
                                    (self.feedback_message_row, remaining >= message_width),
                                    (layout, action_width <= width)):
                direction = directions.LeftToRight if horizontal else directions.TopToBottom
                if row.direction() != direction:
                    row.setDirection(direction)

        def _build_study_menu(self) -> None:
            menu = self.menuBar().addMenu("Study")
            self.current_study_action = menu.addAction(f"Current: {self.study_id}")
            self.current_study_action.setEnabled(False)
            menu.addSeparator()
            self.new_study_action = menu.addAction("New study…")
            self.new_study_action.setObjectName("new_study_action")
            self.open_study_action = menu.addAction("Open study…")
            self.open_study_action.setObjectName("open_study_action")
            self.new_study_action.triggered.connect(lambda: self._choose_another_study("create"))
            self.open_study_action.triggered.connect(lambda: self._choose_another_study("open"))
            self._batch_screening_dialog = None
            batch_queue = menu.addAction("Batch screening queue…")
            batch_queue.setObjectName("open_batch_screening_queue")
            batch_queue.triggered.connect(self._show_batch_screening_queue)
            self.restart_setup_action = menu.addAction('Restart study setup…')
            self.restart_setup_action.triggered.connect(self.restart_study_setup)
            self.discard_study_action = menu.addAction('Remove unsaved study…')
            self.discard_study_action.triggered.connect(self.discard_unsaved_study)
            menu.addSeparator()
            self.about_action = menu.addAction('About Docking Universal…')
            self.about_action.setObjectName('about_docking_universal_action')
            self.about_action.setMenuRole(QtGui.QAction.MenuRole.AboutRole)
            from .branding import show_about
            self.about_action.triggered.connect(lambda: show_about(self))

        def _build_help_menu(self) -> None:
            from .mac_assistant import installed_helper

            menu = self.menuBar().addMenu("Help")
            self._screen_help = None
            self._mac_assistant = None
            self._mac_assistant_helper = installed_helper()
            if self._mac_assistant_helper is not None:
                assistant = menu.addAction("Ask Docking Universal (experimental)…")
                assistant.setObjectName("ask_docking_universal_action")
                assistant.triggered.connect(self._open_mac_assistant)
            help_action = menu.addAction("Current screen help…")
            help_action.setObjectName("current_screen_help_action")
            help_action.triggered.connect(self._open_screen_help)
            self._assistant_analysis_directory = self.store.path_for(self.study_id).parent / "assistant-analyses"
            saved_action = menu.addAction("Saved assistant analyses…")
            saved_action.setObjectName("saved_assistant_analyses_action")
            saved_action.setEnabled(self._assistant_analysis_directory.is_dir())
            menu.aboutToShow.connect(
                lambda: saved_action.setEnabled(self._assistant_analysis_directory.is_dir())
            )
            saved_action.triggered.connect(
                lambda: self._open_path(self._assistant_analysis_directory)
            )

        def open_ligand_qm(self, requests, mount, on_result=None):
            from .ligand_charges import LigandChargesPanel
            from ..protocol_finalization import sha256

            try:
                requests = tuple(
                    dict(request, expected_pose_sha256=sha256(request["pose_path"]))
                    if request.get("pose_path") else request for request in requests
                )
            except OSError as exc:
                QtWidgets.QMessageBox.warning(mount, "QM input unavailable", str(exc))
                return
            current = getattr(self, "_ligand_qm_panel", None)
            if current is not None and current.requests != requests and current.busy:
                self.statusBar().showMessage(current.status.text(), 8000)
                if mount.window() is not self:
                    QtWidgets.QMessageBox.information(mount, "QM calculation running", current.status.text())
                return
            if current is not None and current.requests == requests and (
                    current.busy or all(row["status"] == "completed" for row in current.results)):
                if current.parentWidget() is mount:
                    return
                self.release_ligand_qm(current.parentWidget())
                mount.layout().addWidget(current)
                mount.show()
                current.show()
                if on_result is not None:
                    current.result_ready.connect(on_result)
                    for request, result in zip(current.requests, current.results):
                        on_result(request, result)
                return
            if current is not None:
                self.release_ligand_qm(current.parentWidget())
                current.deleteLater()

            python = getattr(self.host_client, "python_executable", None)
            receipt_dir = self.store.path_for(self.study_id).parent / "qm-charges"
            panel = LigandChargesPanel(mount, python, receipt_dir, requests)
            self._ligand_qm_panel = panel
            if on_result is not None:
                panel.result_ready.connect(on_result)
            mount.layout().addWidget(panel)
            mount.show()
            panel.start()

        def release_ligand_qm(self, mount):
            panel = getattr(self, "_ligand_qm_panel", None)
            if panel is None or mount is self or panel.parentWidget() is not mount:
                return
            mount.layout().removeWidget(panel)
            panel.hide()
            panel.setParent(self)
            mount.hide()

        def _calculate_result_qm(self):
            selection = self.session.selection
            if not selection.analysis_root or selection.pose_id is None:
                self.statusBar().showMessage("Select a pose or cluster before calculating QM charges.", 8000)
                return
            root = Path(selection.analysis_root)
            pose = root / "pose_interactions" / f"pose_{selection.pose_id:04d}" / "pose.sdf"
            request = {"label": f"{Path(selection.compound).name if selection.compound else 'Selected ligand'} · pose {selection.pose_id}"}
            if pose.is_file():
                request["pose_path"] = str(pose)
            else:
                request.update(analysis_path=str(root), pose_id=selection.pose_id)
            self.open_ligand_qm([request], self.results_review_panel.qm_mount)

        def _assistant_snapshot(self):
            from .assistant_context import screen_snapshot

            return screen_snapshot(self)

        def _open_mac_assistant(self) -> None:
            from .mac_assistant import MacAssistantDialog

            if self._mac_assistant is None:
                self._mac_assistant = MacAssistantDialog(
                    self._mac_assistant_helper, self._assistant_snapshot, self._open_screen_help, self,
                    selected_results=self._assistant_result_selection,
                    results_summary=self._assistant_result_summary,
                    analysis_directory=self._assistant_analysis_directory,
                    analysis_selection=self._assistant_analysis_selection,
                    analysis_actions={
                        "reference_dock": ("Dock a retained reference ligand", self._dock_reference_ligand),
                    },
                )
                self.session.selectionChanged.connect(self._mac_assistant.update_results_available)
            self._mac_assistant.open_assistant()

        def _assistant_result_selection(self):
            if (getattr(self, "_workflow_target", None) == "screening_results_dock"
                    and self.cluster_comparison.rowCount()):
                return self._selected_screening_compound()
            return None

        def _assistant_analysis_selection(self):
            compound = self._assistant_result_selection()
            selection = self.session.selection
            if (compound and selection.compound == str(compound.resolve()) and selection.analysis_root
                    and getattr(self.host_client, "python_executable", None)):
                return selection
            return None

        def _assistant_result_summary(self):
            from .assistant_context import saved_cluster_summary

            table = self.cluster_comparison
            return saved_cluster_summary(
                item.data(QtCore.Qt.ItemDataRole.UserRole) or {}
                for row in range(table.rowCount()) if (item := table.item(row, 0)) is not None
            )

        def _dock_reference_ligand(self, parent=None, *, reference_panel=False, template_guidance=False) -> bool:
            from ..services.reference_dock import make_plan

            parent = self if parent is None else parent
            title = "Compare pocket reference scores" if reference_panel else "Dock reference ligand (experimental)"
            if template_guidance:
                title = "Template-guided placement (experimental)"
            try:
                if getattr(self.session, "reference_dock_process", None) is not None:
                    raise ValueError("A reference-ligand or template analysis is already running for this study.")
                active = self.store.load(self.study_id).active_job
                if (active and active.status.value == "running") or getattr(self, "_stage_submission_in_progress", False):
                    raise ValueError("Wait for the active scientific job to finish before starting this analysis.")
                compound = self._selected_screening_compound()
                selection = self.session.selection
                if not compound or selection.compound != str(compound.resolve()) or not selection.analysis_root:
                    raise ValueError("Select a screened pose or a cluster in Results review.")
                pose_id = selection.pose_id
                if pose_id is None and not reference_panel:
                    rows = self.cluster_comparison.selectionModel().selectedRows()
                    if len(rows) != 1:
                        raise ValueError("Select one cluster or one pose for the comparison.")
                    row = self.cluster_comparison.item(rows[0].row(), 0).data(QtCore.Qt.ItemDataRole.UserRole)
                    pose_id = row.get("review_pose_id") or row.get("vina_pose_id")
                    if not pose_id:
                        from ..services.pose_interactions import read_pose_inventory
                        poses = read_pose_inventory(Path(selection.analysis_root))
                        pose = min((item for item in poses if item.cluster_id == selection.cluster_id
                                    and item.energy_kcal_per_mol is not None),
                                   key=lambda item: (item.energy_kcal_per_mol, item.pose_id), default=None)
                        pose_id = pose.pose_id if pose else None
                if reference_panel:
                    plan, options = make_plan(compound, Path(selection.analysis_root), None, self.state,
                                              reference_panel=True)
                elif template_guidance:
                    plan, options = make_plan(compound, Path(selection.analysis_root), pose_id, self.state,
                                              template_guidance=True)
                else:
                    plan, options = make_plan(compound, Path(selection.analysis_root), pose_id, self.state)
                python = getattr(self.host_client, "python_executable", None)
                if not python:
                    raise ValueError("The scientific Python host is unavailable.")
            except (OSError, ValueError, KeyError, TypeError) as exc:
                QtWidgets.QMessageBox.information(parent, title, str(exc))
                return False

            if template_guidance:
                plan["references"] = options
            elif reference_panel:
                label = plan["site_label"]
                accepted = QtWidgets.QMessageBox.question(
                    parent, title,
                    f"Dock up to {len(options)} retained ligands in {label} with the screening settings? "
                    "Duplicate ligands are docked once. This additional docking runs one ligand at a time."
                )
                if accepted != QtWidgets.QMessageBox.StandardButton.Yes:
                    return False
                plan["references"] = options
            else:
                label, accepted = QtWidgets.QInputDialog.getItem(
                    parent, title,
                    f"Choose an experimental ligand in {plan['site_label']} to start docking. "
                    f"The comparison uses screened pose {plan['pose_id']} "
                    f"({plan['score']['energy_kcal_per_mol']:.2f} kcal/mol) and the same docking settings.",
                    [option["label"] for option in options], editable=False,
                )
                if not accepted:
                    return False
                plan["reference"] = next(option for option in options if option["label"] == label)
            try:
                self._assistant_analysis_directory.mkdir(parents=True, exist_ok=True)
                prefix = "pocket-reference-scores-" if reference_panel else "reference-dock-"
                if template_guidance:
                    prefix = "template-guidance-"
                directory = Path(tempfile.mkdtemp(prefix=prefix, dir=self._assistant_analysis_directory))
                request = directory / "request.json"
                request.write_text(json.dumps(plan, indent=2) + "\n")
            except OSError as exc:
                QtWidgets.QMessageBox.warning(parent, title, str(exc))
                return False
            process = QtCore.QProcess(self)
            environment = QtCore.QProcessEnvironment()
            for name, value in self.host_client._environment().items():
                environment.insert(name, value)
            process.setProcessEnvironment(environment)
            process.setProcessChannelMode(QtCore.QProcess.ProcessChannelMode.MergedChannels)
            process.setStandardOutputFile(str(directory / "worker.log"), QtCore.QIODevice.OpenModeFlag.Append)
            self.session.reference_dock_process = process
            if template_guidance:
                self.statusBar().showMessage("Comparing retained ligands for shared scaffolds…")
            else:
                subject = f"references in {label}" if reference_panel else f"reference ligand {label}"
                self.statusBar().showMessage(f"Docking {subject}…")
            if parent is self._mac_assistant:
                parent.status.setText(f"Docking reference ligand {label}…")

            def finished(code):
                if self.session.reference_dock_process is not process:
                    return
                if code == 0 and plan.get("mode") == "template_scan":
                    try:
                        if self._choose_guidance_template(parent, title, directory, plan):
                            request.write_text(json.dumps(plan, indent=2) + "\n")
                            self.statusBar().showMessage("Refining template-guided ligand placements…")
                            process.start(str(python), [str(worker), "--request", str(request)])
                            return
                    except (OSError, ValueError, KeyError, TypeError) as exc:
                        QtWidgets.QMessageBox.warning(parent, title, str(exc))
                    self.session.reference_dock_process = None
                    process.deleteLater()
                    return
                self.session.reference_dock_process = None
                process.deleteLater()
                report = directory / "comparison.md"
                if code == 0 and report.is_file():
                    message = "Template-guided analysis saved" if template_guidance else "Reference ligand comparison saved"
                    self.statusBar().showMessage(message, 15000)
                    if parent is self._mac_assistant and not reference_panel:
                        result = json.loads((directory / "comparison.json").read_text(encoding="utf-8"))
                        selected_energy = result["score"]["energy_kcal_per_mol"]
                        reference_energy = result["reference_score"]["energy_kcal_per_mol"]
                        rmsd, contacts = result["reference_rmsd_angstrom"], result["contact_agreement"]
                        rmsd_text = f"{rmsd:.2f} Å" if rmsd is not None else "Unavailable"
                        contact_text = (f"{contacts['matched_count']} of {contacts['reference_count']} experimental contacts"
                                        if contacts is not None else "Unavailable")
                        summary_text = (
                            f"Selected pose score · {selected_energy:.2f} kcal/mol\n"
                            f"Docked reference score · {reference_energy:.2f} kcal/mol\n"
                            f"Experimental reference RMSD · {rmsd_text}\n"
                            f"PLIP contact recovery · {contact_text}"
                        )
                        if parent.show_analysis_result(selection, "reference_dock", summary_text):
                            return
                    dialog = QtWidgets.QDialog(self)
                    dialog.setWindowTitle(title)
                    dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
                    layout = QtWidgets.QVBoxLayout(dialog)
                    summary = QtWidgets.QTextBrowser(dialog)
                    if reference_panel:
                        summary.document().setBaseUrl(QtCore.QUrl.fromLocalFile(str(directory) + "/"))
                    summary.setMarkdown(report.read_text(encoding="utf-8"))
                    sources = {url for guide in GUIDES.values() for _label, url in guide.sources}
                    summary.setOpenLinks(False)
                    summary.anchorClicked.connect(lambda url: QtGui.QDesktopServices.openUrl(url)
                                                  if url.toString() in sources else None)
                    layout.addWidget(summary)
                    folder = QtWidgets.QPushButton("Open analysis folder", dialog)
                    folder.clicked.connect(lambda: self._open_path(directory))
                    layout.addWidget(folder)
                    dialog.resize(850 if reference_panel else 560, 540 if reference_panel else 440)
                    dialog.show()
                else:
                    self.statusBar().showMessage(f"{title} could not complete", 15000)
                    error = directory / "error.txt"
                    detail = error.read_text(encoding="utf-8").strip() if error.is_file() else "The calculation did not finish."
                    QtWidgets.QMessageBox.warning(parent if parent.isVisible() else self, title,
                                                  f"{detail}\n\nDetails in {directory / 'worker.log'}")

            process.finished.connect(lambda code, _status: finished(code))
            process.errorOccurred.connect(
                lambda error: finished(-1) if error == QtCore.QProcess.ProcessError.FailedToStart else None
            )
            worker = Path(__file__).resolve().parents[2] / "docking-universal-reference-dock.py"
            process.start(str(python), [str(worker), "--request", str(request)])
            return True

        def _choose_guidance_template(self, parent, title, directory, plan):
            from hashlib import sha256

            manifest = (directory / "templates.json").read_bytes()
            scan = json.loads(manifest)
            choices = scan["templates"]
            notices = []
            excluded = {}
            for row in scan.get("excluded", []):
                flag = row.get("similarity", {}).get("flag")
                if flag:
                    excluded.setdefault(flag, []).append(row["source"])
            for flag, labels in excluded.items():
                more = f" and {len(labels) - 2} more" if len(labels) > 2 else ""
                notices.append(f"{flag} · excluded · {', '.join(labels[:2])}{more}")
            if any(c.get("similarity", {}).get("flag") for c in choices):
                policy = scan["similarity_policy"]
                notices.append(f"Very high similarity means ≥{policy['min_both_fractions']:.0%} shared scaffold "
                               f"in both ligands or Tanimoto ≥{policy['min_tanimoto']:.2f}.")
                notices.append("A close template can strongly influence the predicted pose.")
            notice = "\n".join(notices)
            if not choices:
                self.statusBar().showMessage("No suitable scaffold in the retained ligand evidence", 15000)
                QtWidgets.QMessageBox.information(
                    parent, title, (notice + "\n\n" if notice else "") +
                    f"No eligible template remains for this pocket.\nScan details saved in {directory}."
                )
                return False
            options = {}
            for choice in choices:
                source = choice["source"]
                alignment = source.get("ca_rmsd_angstrom")
                label = (f"{source['label']} · {choice['core_atoms']} heavy atoms · "
                         f"{choice['query_fraction']:.0%} query / {choice['template_fraction']:.0%} template")
                similarity = choice.get("similarity")
                if similarity:
                    if similarity["flag"]:
                        label = f"{similarity['flag']} · {label}"
                    label += f" · Tanimoto {similarity['tanimoto']:.3f}"
                if alignment is not None:
                    label += f" · Cα RMSD {alignment:.2f} Å"
                options[label] = choice["id"]
            label, accepted = QtWidgets.QInputDialog.getItem(
                parent, title, f"Choose an analogue from {plan['site_label']} for local Vina refinement.\n"
                "The results will be saved alongside the independent docking." + ("\n\n" + notice if notice else ""),
                list(options), editable=False,
            )
            if accepted:
                plan.update(mode="template_refine", template_id=options[label], scan_sha256=sha256(manifest).hexdigest())
            else:
                self.statusBar().showMessage("Template scan saved", 15000)
            return accepted

        def _open_screen_help(self) -> None:
            from .explanations import ExplanationWindow
            from .mac_assistant import show_screen_help

            if self._screen_help is None:
                self._screen_help = ExplanationWindow("Docking Universal help", self)
            show_screen_help(self._screen_help, self._assistant_snapshot())

        def _choose_another_study(self, mode: str) -> None:
            if not self.host_controller.available:
                QtWidgets.QMessageBox.warning(
                    self, "Application host unavailable",
                    "Reconnect the scientific application host before creating or opening a study.",
                )
                return
            from .study_launcher import choose_study
            selected = choose_study(
                self.store, self.host_client, self, mode=mode,
                current_study_id=self.study_id,
            )
            if selected and selected != self.study_id:
                self.studySwitchRequested.emit(selected)

        def _show_batch_screening_queue(self) -> None:
            if not self.host_controller.available:
                self.statusBar().showMessage("Connect the scientific host to open the batch queue.")
                return
            if self._batch_screening_dialog is None:
                from .batch_screening import BatchScreeningDialog
                self._batch_screening_dialog = BatchScreeningDialog(
                    self.host_client, self.study_id, self.screen_ligands.text().strip(), self,
                )
                self._batch_screening_dialog.resultsRequested.connect(self._review_batch_result)
                self._batch_screening_dialog.setupRequested.connect(self._open_batch_receptor_setup)
            self._batch_screening_dialog.show()
            self._batch_screening_dialog.raise_()

        def _open_batch_receptor_setup(self, study_id: str) -> None:
            queue = self._batch_screening_dialog
            current = self.store.load(self.study_id).active_job
            if current and current.status.value == 'running' and not (current.request_id or '').startswith('batch-'):
                queue.notice.setText('Wait for the current study operation to finish before switching studies.')
                return
            queue.close()
            if study_id == self.study_id:
                self.workflow_navigation.setCurrentRow(0)
            else:
                self.studySwitchRequested.emit(study_id)

        def _review_batch_result(self, study_id: str, output: str) -> None:
            queue = self._batch_screening_dialog
            try:
                target = self.store.load(study_id)
                root = Path(output).resolve()
                matches = {path.parent for artifact in target.artifacts
                           if artifact.kind == 'screening_compound_manifest'
                           and (path := Path(artifact.path).resolve()).is_file()
                           and path.parent.parent.parent == root}
            except (OSError, ValueError) as exc:
                queue.notice.setText(f'Could not open the receptor study. {exc}')
                return
            if len(matches) != 1:
                queue.notice.setText('The saved compound result for this job is unavailable.')
                return
            compound = str(matches.pop())
            if study_id == self.study_id:
                self._initial_screening_compound = compound
                self.refresh()
                if not self._focus_screening_compound(compound):
                    queue.notice.setText('The saved compound result for this job is unavailable.')
                    return
                queue.close()
                return
            current = self.store.load(self.study_id).active_job
            if current and current.status.value == 'running' and not (current.request_id or '').startswith('batch-'):
                queue.notice.setText('Wait for the current study operation to finish before switching studies.')
                return
            queue.close()
            self.screeningResultRequested.emit(study_id, compound)

        def _focus_screening_compound(self, compound: str) -> bool:
            selected = self._selected_screening_compound()
            if selected is None or selected.resolve() != Path(compound).resolve():
                return False
            self.screening_results.scrollToItem(self.screening_results.selectedItems()[0])
            self.workflow_navigation.setCurrentRow(5)
            return True

        def _form_settings_group(self) -> str:
            return f"study-drafts/{self.study_id}"

        @staticmethod
        def _restore_combo(combo, value) -> None:
            index = combo.findData(value)
            if index >= 0:
                combo.setCurrentIndex(index)

        def _save_form_values(self) -> None:
            """Save reversible draft inputs, never scientific authorization."""
            if getattr(self, '_leaving_reset_study', False):
                return
            values = {
                "setup/input_pdb": self.input_pdb.text(),
                "setup/output_directory": self.output_directory.text(),
                "setup/site_mode": self.site_mode.currentData(),
                "setup/pathway": self.study_pathway.currentData(),
                "setup/control_engine": self.control_engine.currentData(),
                "setup/control_tier": self.control_tier.currentData(),
                "setup/ligand_resname": self.study_setup_panel.ligand_value(),
                "setup/ligand_identity": json.dumps(self.study_setup_panel.ligand_identity()),
                "setup/reference_source_sha256": self._draft_reference_sha256 or '',
                "setup/pocket_engine_choice": self.pocket_engine.currentData(),
                "setup/predict_with_ligand": self.study_setup_panel.predict_with_ligand.isChecked(),
                "setup/pdb_pocket_evidence": self.study_setup_panel.pdb_search_scope.currentData()
                    if self.study_setup_panel.pdb_evidence.isChecked() else 'off',
                "setup/maximum_ca_rmsd_angstrom": self.study_setup_panel.pdb_backbone_rmsd.value(),
                "final/output_directory": self.final_output_directory.text(),
                "final/engine": self.protocol_engine.currentData(),
                "final/ph": self.protocol_ph.value(),
                "final/conformers": self.protocol_conformers.value(),
                "final/seeds": self.protocol_seeds.value(),
                "final/base_seed": self.protocol_base_seed.value(),
                "final/exhaustiveness": self.protocol_exhaustiveness.value(),
                "final/modes": self.protocol_modes.value(),
                "final/energy_range": self.protocol_energy_range.value(),
                "final/ad4_runs":self.protocol_ad4_runs.value(),
                "final/ad4_heuristic_cap":self.protocol_ad4_heuristic_cap.value(),
                "screen/ligands": self.screen_ligands.text(),
                "screen/output": self.screen_output.text(),
                "screen/analysis": self.screen_analysis.currentData(),
                "screen/representatives": self.screen_representatives.value(),
                "screen/cluster_rmsd": self.screen_cluster_rmsd.value(),
                "screen/stop_on_error": self.screen_stop_on_error.isChecked(),
            }
            self.settings.beginGroup(self._form_settings_group())
            try:
                for key, value in values.items():
                    self.settings.setValue(key, value)
            finally:
                self.settings.endGroup()
            self.settings.sync()

        def _restore_form_values(self) -> None:
            """Restore convenience inputs while requiring fresh approvals."""
            restart_draft = self.state.workflow_data.get('restart_setup_draft') or {}
            self.settings.beginGroup(self._form_settings_group())
            try:
                if not restart_draft and not self.settings.childKeys() and not self.settings.childGroups():
                    return
                if not self.state.workflow_data.get("study_setup"):
                    def setup_value(key, default, value_type=str):
                        return self.settings.value(f'setup/{key}', restart_draft.get(key, default), type=value_type)

                    self.output_directory.setText(
                        setup_value("output_directory", "")
                    )
                    self.input_pdb.setText(setup_value("input_pdb", ""))
                    self._restore_combo(self.site_mode, setup_value("site_mode", "pockets"))
                    self.study_setup_panel.predict_with_ligand.setChecked(
                        setup_value("predict_with_ligand", False, bool)
                    )
                    self._restore_combo(self.study_pathway, setup_value("pathway", "exploratory"))
                    self._restore_combo(self.control_engine, setup_value("control_engine", "vina"))
                    self._restore_combo(self.control_tier, setup_value("control_tier", "quick"))
                    evidence_mode = setup_value("pdb_pocket_evidence", "related-structures")
                    self.study_setup_panel.pdb_evidence.setChecked(evidence_mode != "off")
                    self._restore_combo(self.study_setup_panel.pdb_search_scope, evidence_mode)
                    self.study_setup_panel.pdb_backbone_rmsd.setValue(
                        setup_value("maximum_ca_rmsd_angstrom", 2.5, float))
                    self.ligand_resname.setCurrentText(
                        self.settings.value("setup/ligand_resname", "", type=str)
                    )
                    draft_identity = restart_draft.get('ligand_identity') or {}
                    reference_hash = setup_value('reference_source_sha256', '')
                    if reference_hash:
                        from ..services.molecule_inspection import verify_input
                        try:
                            identity = json.loads(self.settings.value(
                                'setup/ligand_identity', json.dumps(draft_identity), type=str))
                            verify_input({'path': self.input_pdb.text().strip(), 'sha256': reference_hash})
                            self.detect_bound_ligands(quiet=True)
                            index = next(i for i in range(self.ligand_resname.count()) if self.ligand_resname.itemData(i) == identity)
                            self.ligand_resname.setCurrentIndex(index)
                            self._draft_reference_sha256 = reference_hash
                        except (OSError, ValueError, StopIteration, TypeError):
                            self.ligand_resname.setCurrentIndex(-1)
                            self.ligand_resname.setEditText('')
                            self.statusBar().showMessage('The saved reference no longer matches the source. Choose a bound reference again.')
                    # Older drafts recorded the old default just like a manual
                    # choice. Keep saved fpocket choices and migrate old P2Rank
                    # drafts to Automatic unless a new choice has been saved.
                    legacy_detector = self.settings.value("setup/pocket_engine", "auto", type=str)
                    draft_detector = setup_value("pocket_engine_choice",
                                                 "auto" if legacy_detector == "p2rank" else legacy_detector)
                    self._restore_combo(self.pocket_engine, draft_detector)
                self.final_output_directory.setText(
                    self.settings.value("final/output_directory", "", type=str)
                )
                self._restore_combo(
                    self.protocol_engine, self.settings.value("final/engine", "vina", type=str)
                )
                for key, widget, value_type in (
                    ("final/ph", self.protocol_ph, float),
                    ("final/conformers", self.protocol_conformers, int),
                    ("final/seeds", self.protocol_seeds, int),
                    ("final/base_seed", self.protocol_base_seed, int),
                    ("final/exhaustiveness", self.protocol_exhaustiveness, int),
                    ("final/modes", self.protocol_modes, int),
                    ("final/energy_range", self.protocol_energy_range, float),
                    ("final/ad4_runs",self.protocol_ad4_runs,int),
                    ("final/ad4_heuristic_cap",self.protocol_ad4_heuristic_cap,int),
                    ("screen/representatives", self.screen_representatives, int),
                    ("screen/cluster_rmsd", self.screen_cluster_rmsd, float),
                ):
                    stored = self.settings.value(key, None, type=value_type)
                    if stored is not None:
                        widget.setValue(stored)
                self.screen_ligands.setText(
                    self.settings.value("screen/ligands", "", type=str)
                )
                self.screen_output.setText(self.settings.value("screen/output", "", type=str))
                self._restore_combo(
                    self.screen_analysis,
                    self.settings.value("screen/analysis", "representatives", type=str),
                )
                self.screen_stop_on_error.setChecked(
                    self.settings.value("screen/stop_on_error", False, type=bool)
                )
            finally:
                self.settings.endGroup()
            self.exploratory_approval.setChecked(False)
            self.screen_exploratory_approval.setChecked(False)
            self._screening_plan = None

        def _render_results_session_status(self, selection) -> None:
            parts = []
            if selection.compound:
                from ..services.compound_identity import retained_compound_name_for_path
                parts.append("Compound: " + retained_compound_name_for_path(selection.compound))
                run = getattr(self, '_result_run_labels', {}).get(Path(selection.compound))
                if run:
                    parts.append(run)
            if selection.site:
                parts.append(site_display_name(selection.compound, selection.site))
            if selection.cluster_id is not None:
                parts.append(f"cluster {selection.cluster_id}")
            if selection.pose_id is not None:
                parts.append(f"pose {selection.pose_id}")
            elif selection.compound is None:
                parts.append("no pose selected")
            self.results_session_status.setText(" · ".join(parts) or "No compound selected")

        def _render_central_selection_status(self, selection) -> None:
            parts = []
            if selection.compound:
                from ..services.compound_identity import retained_compound_name_for_path
                parts.append(retained_compound_name_for_path(selection.compound))
                run = getattr(self, '_result_run_labels', {}).get(Path(selection.compound))
                if run:
                    parts.append(run)
            if selection.site:
                parts.append(site_display_name(selection.compound, selection.site))
            if selection.cluster_id is not None:
                parts.append(f"cluster {selection.cluster_id}")
            if selection.pose_id is not None:
                parts.append(f"pose {selection.pose_id}")
            self.central_selection_status.setText(
                "Shared selection: " + " · ".join(parts)
                if parts else "No shared structural selection"
            )

        @staticmethod
        def _report_asset_label(path: Path) -> str | None:
            name = path.stem.lower()
            control_labels = {
                "control_panel_a_cluster": "Control pose recovery — cluster landscape",
                "control_panel_b_overlay": "Control pose recovery — 3D overlay",
                "control_panels_ab": "Control pose recovery — landscape and 3D",
                "control_experimental_plip2d": "Control interactions — experimental ligand",
                "control_top_ranked_plip2d": "Control interactions — lowest-energy pose",
                "control_lowest_rmsd_plip2d": "Control interactions — global lowest-RMSD pose",
            }
            if name in control_labels:
                return control_labels[name]
            if name.startswith("control_energy_rank_") and name.endswith("_plip2d"):
                return f"Control interactions — energy rank {name.split('_')[3]}"
            if name.endswith("cavity_panel_a_selection"):
                return "Pocket scores and ranking — Panel A"
            if name.endswith("cavity_panel_b_structure"):
                return "Pocket structural evidence — Panel B"
            if name.endswith("cavity_panels_ab"):
                return "Pocket ranking and structural evidence"
            if name.endswith("cavity_selected_box"):
                return "Selected docking region"
            if "pocket_evidence_site_" in name and name.endswith("_ab_3d"):
                return "Deposited-ligand alignment — Panel A"
            if "pocket_evidence_site_" in name and name.endswith("_ab_2d"):
                return "Deposited-ligand identity — Panel B"
            if "pocket_evidence_site_" in name and name.endswith("_ab"):
                return "Deposited-ligand site evidence"
            if name.endswith("_panels_ab"):
                return "Docking clusters and representative poses"
            if name.endswith("_panel_a_clusters"):
                return "Docking scores and clusters — Panel A"
            if name.endswith("_panel_b_representatives"):
                return "Docking pose representatives — Panel B"
            if name.endswith("_selected_interactions_abc"):
                return "Top-pose interaction diagrams"
            if name.endswith("_top3_3d_snapshots"):
                return "Top three poses in the receptor"
            if name == "representative_plip2d":
                cluster = path.parent.parent.name.removeprefix("cluster_").lstrip("0") or "0"
                return f"Pose interaction diagram — Cluster {cluster}"
            return None


        def _refresh_structure_scenes(self, state: StudyState) -> None:
            """Discover live sessions without decoding any report PNGs.

            Legacy inventories may identify PSEs only through report assets.
            Keep that filename/manifest mapping, not the static image viewer.
            """
            retained = {}

            def add(label, scene, source=None):
                scene = Path(scene)
                if scene.suffix.lower() == '.pse' and scene.is_file():
                    # Distinct docking sites can produce identically named report
                    # panels. Keep their identity visible in the scene menu.
                    source = Path(source) if source else scene
                    site = re.search(r'(?:^|[/_])site_(\d+)(?:[/_]|$)', str(source), re.I)
                    compound = re.search(r'/compounds/([^/]+)/', str(scene))
                    if not compound and not source.stem.lower().startswith('pocket_evidence_site_'):
                        compound = re.match(r'(.+?)_site_\d+_', source.stem, re.I)
                    details = []
                    from ..services.compound_identity import retained_compound_name
                    study_root = next((parent for parent in source.parents if (parent / 'inputs' / 'compound_library_inventory.json').is_file()), None)
                    compound_id = compound.group(1) if compound else None
                    if compound_id is None and study_root is not None:
                        try:
                            inventory = json.loads((study_root / 'inputs' / 'compound_library_inventory.json').read_text())
                            ids = [str(row.get('compound_id') or '') for row in inventory.get('compounds', [])]
                            compound_id = next((identity for identity in sorted(ids, key=len, reverse=True)
                                                if identity and source.stem.startswith(identity + '_')), None)
                        except (OSError, ValueError, AttributeError, TypeError):
                            pass
                    if compound_id:
                        label_name = retained_compound_name(study_root, compound_id) if study_root else compound_id
                        details.append(f"Compound {label_name}")
                    if site:
                        details.append(f"Site {int(site.group(1))}")
                    if details:
                        label += ' — ' + ', '.join(details)
                    retained.setdefault(str(scene.resolve()), label)

            for artifact in state.artifacts:
                path = Path(artifact.path)
                if path.suffix.lower() == '.pse':
                    add(self._report_asset_label(path) or path.stem.replace('_', ' '), path)
                elif artifact.kind in {'scientific_image', 'final_report_figure', 'screening_report_figure'}:
                    label = self._report_asset_label(path) or path.stem.replace('_', ' ')
                    for panel, scene in self._scenes_for_report_asset(path):
                        add(label + ' — ' + panel, scene, source=path)
            control_root = state.workflow_data.get('latest_control_output')
            if control_root:
                for scene in sorted((Path(control_root) / 'report').glob('*.pse')):
                    add(self._report_asset_label(scene) or scene.stem.replace('_', ' '), scene)
            current = self.structure_scene_choice.currentData()
            self.structure_scene_choice.blockSignals(True)
            self.structure_scene_choice.clear()
            for scene, label in sorted(retained.items(), key=lambda item: (item[1], item[0])):
                self.structure_scene_choice.addItem(label, scene)
            index = self.structure_scene_choice.findData(current)
            if index >= 0:
                self.structure_scene_choice.setCurrentIndex(index)
            self.structure_scene_choice.blockSignals(False)
            self._selected_structure_scenes = list(retained)
            selected = self.structure_scene_choice.currentData()
            self._selected_structure_scene = Path(selected) if selected else None
            has_scenes = bool(retained) and getattr(self, '_workflow_target', '') != 'screening_results_dock'
            self.scene_choice_label.setVisible(has_scenes)
            self.structure_scene_choice.setVisible(has_scenes)
            self.viewer_button.setVisible(self.viewer_widget is None and has_scenes)
            self.viewer_button.setEnabled(self.viewer_coordinator is not None and has_scenes)
            self.structural_view.setText(
                "Interactive 3D review\n\nChoose a scene or review a selected pocket in PyMOL. "
                "Static figures are available in the reports. Viewing is not approval."
            )


        def _structure_scene_changed(self, index: int) -> None:
            scene = self.structure_scene_choice.itemData(index) if index >= 0 else None
            self._selected_structure_scene = Path(scene) if scene else None
            if scene and self.viewer_widget is not None:
                self._open_visual_scene(Path(scene))
                self.review_tabs.setCurrentWidget(self.live_page)

        def _review_mode_changed(self, _index: int) -> None:
            """The central review surface is interactive only."""
            embedded = self.viewer_widget is not None
            self.pymol_controls.setVisible(embedded or self.viewer_coordinator is not None)
            self.workspace_context.setVisible(not embedded)
            self.central_selection_status.setVisible(not embedded)
            self.viewer_status.setVisible(not embedded)
            self._size_candidate_table()
            if embedded and not getattr(self, '_linked_pose_active', False):
                self._schedule_initial_candidate_review()

        def _schedule_initial_candidate_review(self, *_args) -> None:
            # Default table highlighting is performed with signals blocked.
            # Replay it only after the window and GL viewport can be displayed;
            # clicking the already-highlighted row must work too.
            if getattr(self, "_initial_candidate_review_pending", False):
                return
            self._initial_candidate_review_pending = True
            QtCore.QTimer.singleShot(0, self._initialize_candidate_review)

        def _initialize_candidate_review(self) -> None:
            self._initial_candidate_review_pending = False
            if (
                not self.isVisible() or self.viewer_widget is None
                or self.viewer_coordinator is None
                or self.review_tabs.currentWidget() is not self.live_page
                or getattr(self, "_workflow_target", None) != "central"
            ):
                return
            if self.viewer_coordinator.connected:
                if not getattr(self, '_site_receptor_framed', False):
                    self._show_removed_residue_locations()
                    if self.all_pockets_toggle.isChecked():
                        self._ensure_pocket_space()
                self._frame_initial_site_receptor()
                return
            candidates = self._selected_candidates()
            if not candidates:
                return
            candidate = candidates[0]
            geometry = candidate.get("evidence", {}).get("geometry", {})
            if any(geometry.get(f"{field}_{axis}") is None
                   for field in ("center", "size") for axis in "xyz"):
                return
            # Draft/simulated studies are not renderable. Do not turn their
            # placeholder rows into an automatic error dialog or launch a
            # companion process. The normal coordinator validates provenance.
            if not any(
                artifact.kind in {"prepared_receptor_structure", "site_review_receptor_structure", "report_view_session"}
                and artifact.sha256 and Path(artifact.path).is_file()
                for artifact in self.state.artifacts
            ):
                return
            if self._connect_structure_review():
                self._candidate_highlight_changed(initial_overview=True)
                self._frame_initial_site_receptor()

        def _frame_initial_site_receptor(self):
            if getattr(self, '_site_receptor_framed', False):
                return
            self._fit_site_receptor()

        def _fit_site_receptor(self):
            frame = getattr(getattr(self.viewer_coordinator, 'adapter', None), 'frame_receptor_overview', None)
            if callable(frame):
                try:
                    self._site_receptor_framed = bool(frame())
                except Exception as exc:
                    self.statusBar().showMessage(f'Could not fit the receptor: {exc}', 6000)

        def _reset_receptor_fit(self):
            was_connected = self.viewer_coordinator.connected
            if self._connect_structure_review():
                if not was_connected:
                    self._apply_site_box_visibility()
                self._fit_site_receptor()

        def _return_detached_structure(self) -> None:
            self._close_interaction_review()
            if self._detached_structure_window is not None:
                self._detached_structure_window.close()

        def _inspect_control_contacts(self, *, docked=False):
            view = control_view(self.state, docked=docked)
            if view is not None:
                self._open_interaction_review(view)

        def _close_interaction_review(self):
            window = getattr(self, "_paired_interaction_window", None)
            if window is not None:
                window.close()

        def _open_interaction_review(self, view):
            import time
            started = time.perf_counter()
            if view is None or self.viewer_widget is None:
                return False
            if getattr(view, 'study_receptor', None):
                from dataclasses import replace
                view = replace(view, observed_receptor_sources=tuple(
                    (artifact.path, artifact.sha256) for artifact in reversed(self.state.artifacts)
                    if artifact.kind == 'normalized_receptor_input' and artifact.sha256))
            existing = getattr(self, "_paired_interaction_window", None)
            if existing is not None and existing.view == view:
                existing.show()
                existing.raise_()
                return True
            return_to_full = bool(getattr(existing, '_return_to_full_pymol', False) or
                                  getattr(getattr(self, '_detached_structure_window', None), '_du_full_pymol', False))
            origin_panel = getattr(getattr(self, '_detached_structure_window', None), 'study_panel', None)
            origin_tab = (origin_panel.tabs.currentIndex() if origin_panel is not None
                          else getattr(existing, '_return_to_full_pymol_tab', None))
            surface_mode, ligand_surface = "off", False
            previous_surface = getattr(existing, "surface", None)
            if previous_surface is not None and existing.view.receptor == view.receptor:
                surface_mode = previous_surface.mode.currentData()
                ligand_surface = previous_surface.ligand_surface.isChecked()
            self._close_interaction_review()
            self.receptor_surface_control.reset()
            self._return_detached_structure()
            if self.linked_pose_panel._detached_window is not None:
                self.linked_pose_panel._detached_window.close()
            adapter = self.viewer_coordinator.adapter
            snapshot = None
            previous_linked = getattr(self, "_linked_pose_active", False)
            try:
                if not self.viewer_coordinator.connected:
                    adapter.launch()
                    self.viewer_coordinator.connected = True
                snapshot = adapter.begin_interaction_review(view)
                panel = self.linked_pose_panel
                sizes = self.pose_split.sizes()
                panel_was_visible = not panel.isHidden()
                inline_view = panel.query
                inline_reference = panel.reference
                inline_comparison = panel.compare.isChecked()
                inline_status = panel.status.text()
                panel.set_pose(view)
                panel.detach_button.hide()
                panel.close_2d_button.hide()
                panel.zoom_controls.show()
                from .interaction_review_window import InteractionReviewWindow
                window = InteractionReviewWindow(view, panel, self.viewer_widget, adapter, self,
                                                 animation_control=self.smooth_site_pan)
                window._return_to_full_pymol = return_to_full
                window._return_to_full_pymol_tab = origin_tab
                if return_to_full:
                    for button in window.findChildren(QtWidgets.QPushButton):
                        if button.text() == 'Return to workspace':
                            button.setText('Return to PyMOL')
                self._paired_interaction_window = window
                choices = [(self.interaction_diagram_choice.itemText(i),
                            self.interaction_diagram_choice.itemData(i))
                           for i in range(self.interaction_diagram_choice.count())]
                def choose_cluster(diagram):
                    index = self.interaction_diagram_choice.findData(diagram)
                    if index >= 0 and index != self.interaction_diagram_choice.currentIndex():
                        # The workspace selection handler switches both 2D and 3D,
                        # and replaces this review with the matching retained view.
                        self.interaction_diagram_choice.setCurrentIndex(index)
                if getattr(self, '_workflow_target', None) == 'protocol_finalization_dock':
                    views_by_diagram = {
                        str(control.diagram): control for docked in (False, True)
                        if (control := control_view(self.state, docked=docked)) is not None
                    }
                    if len(views_by_diagram) > 1:
                        window.set_cluster_choices([(control.label, path) for path, control in views_by_diagram.items()],
                                                   view.diagram,
                                                   lambda path: self._open_interaction_review(views_by_diagram[path]))
                elif choices and self._selected_screening_compound() is not None:
                    window.set_cluster_choices(choices, view.diagram, choose_cluster)
                self._linked_pose_active = True
                restored = {"done": False}
                frame_callback = {"connected": False}

                def restore(*_args):
                    if restored["done"]:
                        return
                    restored["done"] = True
                    if frame_callback["connected"]:
                        self.viewer_widget.frameSwapped.disconnect(first_frame)
                        frame_callback["connected"] = False
                    window.dispose()
                    self.pose_split.insertWidget(0, self.viewer_widget)
                    self.pose_split.insertWidget(1, panel)
                    self.pose_split.setSizes(sizes)
                    if panel_was_visible and inline_view is not None and inline_view.diagram == view.diagram:
                        panel.set_pose(inline_view, inline_reference)
                        panel.compare.setChecked(inline_comparison)
                        panel.status.setText(inline_status)
                    elif panel_was_visible and getattr(self, '_workflow_target', None) == 'screening_results_dock':
                        panel.status.setText(view.label)
                    panel.detach_button.show()
                    panel.set_compact_header(self._compact_result_layout())
                    panel.zoom_controls.hide()
                    panel.fit_diagram()
                    panel.detach_button.setText("Open 2D/3D…")
                    panel.setVisible(panel_was_visible)
                    if panel_was_visible:
                        self.pose_split.setSizes(sizes)
                        QtCore.QTimer.singleShot(0, panel._fit)
                    self.viewer_widget.show()
                    try:
                        adapter.end_interaction_review(snapshot)
                    except Exception as exc:
                        self.viewer_status.setText(f"Study scene could not be restored: {exc}")
                    self._paired_interaction_window = None
                    self._linked_pose_active = previous_linked
                    self._sync_residue_highlight_actions()
                    self._ensure_pocket_space()
                    window.deleteLater()
                    if return_to_full:
                        def return_to_pymol():
                            if (not getattr(self, '_leaving_reset_study', False)
                                    and self._paired_interaction_window is None and self._detached_structure_window is None):
                                self.open_full_pymol()
                                restored_panel = getattr(self._detached_structure_window, 'study_panel', None)
                                if restored_panel is not None and origin_tab is not None:
                                    restored_panel.tabs.setCurrentIndex(origin_tab)
                        QtCore.QTimer.singleShot(0, return_to_pymol)

                window.finished.connect(restore)
                window.showMaximized()
                if window.surface is not None:
                    window.surface.ligand_surface.setChecked(ligand_surface)
                    window.surface.mode.setCurrentIndex(window.surface.mode.findData(surface_mode))
                panel.show()
                self.viewer_widget.show()
                QtCore.QTimer.singleShot(0, panel._fit)
                self._paired_review_latency = {'setup_seconds': time.perf_counter() - started,
                                              'first_frame_seconds': None, 'source': view.label}
                def first_frame():
                    self._paired_review_latency['first_frame_seconds'] = time.perf_counter() - started
                    self.viewer_widget.frameSwapped.disconnect(first_frame)
                    frame_callback["connected"] = False
                if hasattr(self.viewer_widget, 'frameSwapped'):
                    self.viewer_widget.frameSwapped.connect(first_frame)
                    frame_callback["connected"] = True
                return True
            except Exception as exc:
                if snapshot is not None:
                    adapter.end_interaction_review(snapshot)
                self.pose_split.insertWidget(0, self.viewer_widget)
                self.pose_split.insertWidget(1, self.linked_pose_panel)
                self.linked_pose_panel.detach_button.show()
                self.linked_pose_panel.set_compact_header(self._compact_result_layout())
                self.linked_pose_panel.zoom_controls.hide()
                self.linked_pose_panel.fit_diagram()
                self.linked_pose_panel.hide()
                self._paired_interaction_window = None
                self._linked_pose_active = previous_linked
                self.viewer_status.setText(f"Paired 2D/3D review unavailable: {exc}")
                if return_to_full:
                    QtCore.QTimer.singleShot(0, self.open_full_pymol)
                QtWidgets.QMessageBox.warning(self, "2D/3D review unavailable", str(exc))
                return False

        def open_full_pymol(self) -> None:
            """Move the live viewport into upstream PyMOL's complete Qt shell."""
            if self.viewer_widget is None:
                return
            self._close_interaction_review()
            existing = self._detached_structure_window
            if existing is not None:
                if getattr(existing, "_du_full_pymol", False):
                    existing.show()
                    existing.raise_()
                    existing.activateWindow()
                    return
                existing.close()
            if self.linked_pose_panel._detached_window is not None:
                self.linked_pose_panel._detached_window.close()
            from ..viewer.full_pymol import create_full_pymol_window
            sizes = self.pose_split.sizes()

            def restore():
                browser = getattr(self._detached_structure_window, "study_panel", None)
                if browser is not None:
                    browser.dispose()
                self.pose_split.insertWidget(0, self.viewer_widget)
                self.pose_split.setSizes(sizes)
                self.viewer_widget.show()
                self._detached_structure_window = None
                self.review_tabs.setCurrentWidget(self.live_page)
                if self._workflow_target == "central":
                    self._apply_site_box_visibility()
                    self._restore_unselected_pocket_overview()

            try:
                window = create_full_pymol_window(self.viewer_widget, self, restore)
                window._du_full_pymol = True
                self._detached_structure_window = window
                from .full_pymol_study import FullPyMOLStudyPanel
                window.study_panel = FullPyMOLStudyPanel(self)
                if self._workflow_target == "central":
                    self._apply_site_box_visibility()
                dock = QtWidgets.QDockWidget("Study evidence", window)
                dock.setObjectName("full_pymol_study_evidence_dock")
                dock.setFeatures(QtWidgets.QDockWidget.DockWidgetFeature.DockWidgetClosable |
                                 QtWidgets.QDockWidget.DockWidgetFeature.DockWidgetMovable)
                dock.setWidget(window.study_panel)
                window.addDockWidget(QtCore.Qt.DockWidgetArea.LeftDockWidgetArea, dock)
                window.menudict["Display"].addAction(dock.toggleViewAction())
                window.study_dock = dock
                image_menu = window.menuBar().addMenu('Save image…')
                save_action = image_menu.addAction('Current 3D view — OpenGL PNG…')
                save_action.triggered.connect(lambda _checked=False:
                    export_dialog(window, '3D PyMOL view', self._export_current_pymol_image))
                ray_action = image_menu.addAction('Ray-traced 3D PNG…')
                ray_action.triggered.connect(lambda _checked=False:
                    export_dialog(window, 'ray-traced 3D PNG', lambda: self._export_current_pymol_image(ray=True)))
                window.resizeDocks([dock], [360], QtCore.Qt.Orientation.Horizontal)
                window.showMaximized()
                window.raise_()
                window.activateWindow()
                self.viewer_widget.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)
            except Exception as exc:
                if self._detached_structure_window is not None:
                    self._detached_structure_window.close()
                QtWidgets.QMessageBox.warning(self, "Full PyMOL unavailable", str(exc))

        def detach_embedded_viewer(self) -> None:
            """Move the one live embedded engine into a maximized, resizable window."""
            if self.viewer_widget is None or self.live_layout is None:
                return
            self._close_interaction_review()
            if self.linked_pose_panel._detached_window is not None:
                self.linked_pose_panel._detached_window.close()
            existing = self._detached_structure_window
            if existing is not None:
                existing.raise_()
                existing.activateWindow()
                return

            dialog = QtWidgets.QDialog(self, QtCore.Qt.WindowType.Window)
            dialog.setObjectName("detached_embedded_pymol_window")
            dialog.setWindowTitle("Docking Universal — Interactive structure")
            layout = QtWidgets.QVBoxLayout(dialog)
            layout.setContentsMargins(0, 0, 0, 0)
            controls = QtWidgets.QHBoxLayout()
            controls.setContentsMargins(10, 7, 10, 7)
            title = QtWidgets.QLabel(
                "Interactive structure — same live session, scene, and selections"
            )
            title_font = title.font()
            title_font.setBold(True)
            title.setFont(title_font)
            return_button = QtWidgets.QPushButton("Return to workspace")
            return_button.setObjectName("return_embedded_viewer_button")
            controls.addWidget(title, 1)
            controls.addWidget(return_button)
            layout.addLayout(controls)

            split_sizes = self.pose_split.sizes()
            layout.addWidget(self.viewer_widget, 1)
            self._detached_structure_window = dialog

            restored = {"done": False}

            def restore_viewer(*_args) -> None:
                if restored["done"]:
                    return
                restored["done"] = True
                layout.removeWidget(self.viewer_widget)
                self.pose_split.insertWidget(0, self.viewer_widget)
                self.pose_split.setSizes(split_sizes)
                self.viewer_widget.show()
                self._detached_structure_window = None
                self.review_tabs.setCurrentWidget(self.live_page)
                self.raise_()
                self.activateWindow()

            dialog.finished.connect(restore_viewer)
            return_button.clicked.connect(dialog.close)
            QtGui.QShortcut(QtGui.QKeySequence("Escape"), dialog).activated.connect(dialog.close)
            dialog.showMaximized()
            self.viewer_widget.setFocus(QtCore.Qt.FocusReason.OtherFocusReason)


        @staticmethod
        def _scenes_for_report_asset(path: Path | None) -> list[tuple[str, Path]]:
            if path is None:
                return []
            name = path.name
            if name.endswith("_top3_3d_snapshots.png") or name.endswith(
                "_selected_interactions_ABC.png"
            ):
                manifest = (
                    path.with_suffix(".manifest.json")
                    if name.endswith("_top3_3d_snapshots.png")
                    else path.with_name(
                        name.replace(
                            "_selected_interactions_ABC.png",
                            "_top3_3d_snapshots.manifest.json",
                        )
                    )
                )
                try:
                    sources = json.loads(manifest.read_text()).get("sources") or []
                except (OSError, json.JSONDecodeError):
                    sources = []
                scenes = []
                for index, source in enumerate(sources[:3]):
                    candidate = Path(str(source)).with_suffix(".pse")
                    if candidate.is_file():
                        scenes.append((f"Panel {'ABC'[index]}", candidate.resolve()))
                return scenes
            if name == "cavity_panels_AB.png":
                candidate = path.with_name("cavity_panel_B_structure.pse")
            elif name in {"control_panels_AB.png", "control_panel_B_overlay.png"}:
                candidate = path.with_name("control_panel_B_overlay.pse")
            elif "pocket_evidence_site_" in name and name.endswith("_AB.png"):
                candidate = path.with_suffix(".pse")
            elif name.endswith("_panels_AB.png"):
                candidate = path.with_name(name.replace("_panels_AB.png", "_panel_B_representatives.pse"))
            elif name in {"cavity_selected_box.png", "cavity_panel_B_structure.png"}:
                candidate = path.with_suffix(".pse")
            else:
                return []
            return [("3D panel", candidate.resolve())] if candidate.is_file() else []

        @staticmethod
        def _scene_for_report_asset(path: Path | None) -> Path | None:
            scenes = StudyWindow._scenes_for_report_asset(path)
            return scenes[0][1] if len(scenes) == 1 else None


        def _build_workflow_navigation_dock(self) -> None:
            navigation_panel = QtWidgets.QWidget()
            navigation_layout = QtWidgets.QVBoxLayout(navigation_panel)
            navigation_layout.setContentsMargins(8, 8, 8, 8)
            self.next_required_action = QtWidgets.QLabel()
            self.next_required_action.setObjectName("next_required_action")
            self.next_required_action.setWordWrap(True)
            self.next_required_action.setStyleSheet(
                "QLabel { background: #eef5ff; color:#172b3a; border: 1px solid #8bb7e8; "
                "border-radius: 4px; padding: 7px; font-weight: 600; }"
            )
            navigation_layout.addWidget(self.next_required_action)
            self.next_required_action.hide()
            self.active_stage_status = QtWidgets.QLabel("No scientific stage is running")
            self.active_stage_status.setObjectName("active_stage_status")
            self.active_stage_status.setWordWrap(True)
            navigation_layout.addWidget(self.active_stage_status)
            self.active_stage_progress = QtWidgets.QProgressBar()
            self.active_stage_progress.setObjectName("active_stage_progress")
            self.active_stage_progress.setTextVisible(True)
            navigation_layout.addWidget(self.active_stage_progress)
            self.show_complete_logs_button = QtWidgets.QPushButton("Show complete logs")
            self.show_complete_logs_button.clicked.connect(
                lambda: self._set_auxiliary_dock_visible(
                    self.logs_dock, QtCore.Qt.DockWidgetArea.BottomDockWidgetArea, True,
                )
            )
            navigation_layout.addWidget(self.show_complete_logs_button)
            self.show_complete_logs_button.hide()
            self.workflow_navigation = QtWidgets.QListWidget()
            self.workflow_navigation.setObjectName("workflow_navigation")
            steps = (
                ("1  Study setup", "study_setup_dock"),
                ("2  Prepare & detect", "preparation_progress"),
                ("3  Review & decide", "central"),
                ("4  Finalize protocol", "protocol_finalization_dock"),
                ("5  Screen ligands", "locked_protocol_screening_dock"),
                ("6  Results review", "screening_results_dock"),
            )
            for label, target in steps:
                item = QtWidgets.QListWidgetItem(label)
                item.setData(QtCore.Qt.UserRole, target)
                self.workflow_navigation.addItem(item)
            navigation_layout.addWidget(self.workflow_navigation)
            self.workflow_navigation.currentItemChanged.connect(
                lambda current, _previous: self._activate_workflow_target(
                    current.data(QtCore.Qt.UserRole) if current else "central"
                )
            )
            self.workflow_navigation_dock = self._dock(
                "Scientific Workflow", navigation_panel,
                QtCore.Qt.LeftDockWidgetArea, "workflow_navigation_dock",
            )
            self.workflow_navigation_dock.setFeatures(
                QtWidgets.QDockWidget.DockWidgetClosable
                | QtWidgets.QDockWidget.DockWidgetMovable
                | QtWidgets.QDockWidget.DockWidgetFloatable
            )
            self.workflow_action = self._add_auxiliary_dock_action(
                "Scientific workflow", self.workflow_navigation_dock,
                QtCore.Qt.DockWidgetArea.LeftDockWidgetArea,
            )
            self.workflow_action.setToolTip("Show or hide the chronological workflow steps")
            self.view_toolbar.insertAction(self.scientific_detail_action, self.workflow_action)
            self.splitDockWidget(
                self.workflow_navigation_dock, self.study_setup_dock, QtCore.Qt.Vertical,
            )
            self.protocol_finalization_dock.hide()
            self.screening_dock.hide()
            self.workflow_navigation_controller = WorkflowNavigationController({
                "study_setup_dock": self.study_setup_dock,
                "protocol_finalization_dock": self.protocol_finalization_dock,
                "locked_protocol_screening_dock": self.screening_dock,
            })
            self._configure_stable_workflow_surfaces()
            self._stabilize_workflow_rail()
            self.workflow_navigation.setCurrentRow(0)

        def _configure_stable_workflow_surfaces(self) -> None:
            """Use fixed dock shells; stage navigation swaps pages, never dock geometry."""
            self.workflow_stage_stack = QtWidgets.QStackedWidget()
            self.workflow_stage_stack.setObjectName("workflow_stage_stack")
            self.workflow_stage_stack.setMinimumWidth(0)
            self.workflow_stage_stack.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Ignored,
                QtWidgets.QSizePolicy.Policy.Expanding,
            )
            self.workflow_stage_blank = QtWidgets.QWidget()
            blank_layout = QtWidgets.QVBoxLayout(self.workflow_stage_blank)
            blank_message = QtWidgets.QLabel(
                "This stage uses the central scientific-review workspace.\n\n"
                "Review the figures, interactive structure, and retained evidence there."
            )
            blank_message.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            blank_message.setWordWrap(True)
            blank_layout.addWidget(blank_message, 1)
            self.preparation_progress_panel = PreparationProgressPanel()
            self.preparation_progress_panel.cancelRequested.connect(self.cancel_active_job)
            self.preparation_progress_panel.reviewModelChangesRequested.connect(self.review_receptor_changes)
            self.preparation_progress_panel.logsRequested.connect(
                lambda: self._set_auxiliary_dock_visible(
                    self.logs_dock, QtCore.Qt.DockWidgetArea.BottomDockWidgetArea, True,
                )
            )
            self.preparation_progress_panel.artifactsRequested.connect(
                lambda: self._set_auxiliary_dock_visible(
                    self.reports_dock, QtCore.Qt.DockWidgetArea.BottomDockWidgetArea, True,
                )
            )
            for panel in (
                self.study_setup_panel,
                self.preparation_progress_panel,
                self.protocol_finalization_panel,
                self.screening_setup_panel,
                self.workflow_stage_blank,
            ):
                self.workflow_stage_stack.addWidget(panel)
            self.study_setup_dock.setWindowTitle("Workflow Stage")
            self.study_setup_dock.setWidget(QtWidgets.QWidget())
            self.stage_form_scroll = QtWidgets.QScrollArea()
            self.stage_form_scroll.setObjectName("central_stage_form")
            self.stage_form_scroll.setWidgetResizable(True)
            self.stage_form_scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
            self.stage_form_scroll.setWidget(self.workflow_stage_stack)
            self.stage_form_heading = QtWidgets.QLabel("1. Study setup")
            self.stage_form_heading.setStyleSheet("font-size: 18px; font-weight: 600;")
            self.centralWidget().layout().insertWidget(4, self.stage_form_heading)
            self.centralWidget().layout().insertWidget(5, self.stage_form_scroll, 1)
            self.setup_action_bar = QtWidgets.QWidget()
            setup_action_layout = QtWidgets.QHBoxLayout(self.setup_action_bar)
            setup_action_layout.setContentsMargins(0, 0, 0, 0)
            setup_action_layout.addWidget(self.start_preparation_button)
            self.centralWidget().layout().insertWidget(6, self.setup_action_bar)
            self.centralWidget().layout().insertWidget(7, self.screening_setup_panel.action_footer)
            self.protocol_finalization_dock.setWidget(QtWidgets.QWidget())
            self.screening_dock.setWidget(QtWidgets.QWidget())
            self.protocol_finalization_dock.hide()
            self.screening_dock.hide()
            self.study_setup_dock.hide()
            self._workflow_stage_pages = {
                "study_setup_dock": self.study_setup_panel,
                "preparation_progress": self.preparation_progress_panel,
                "protocol_finalization_dock": self.protocol_finalization_panel,
                "locked_protocol_screening_dock": self.screening_setup_panel,
                "central": self.workflow_stage_blank,
                "screening_results_dock": self.workflow_stage_blank,
            }

            self.right_review_stack = QtWidgets.QStackedWidget()
            self.right_review_stack.setObjectName("right_review_stack")
            self.right_review_stack.setMinimumWidth(0)
            self.right_review_stack.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Ignored,
                QtWidgets.QSizePolicy.Policy.Expanding,
            )
            self.right_review_blank = QtWidgets.QWidget()
            self.right_review_stack.addWidget(self.pocket_evidence_page)
            self.right_review_stack.addWidget(self.results_review_panel)
            self.right_review_stack.addWidget(self.right_review_blank)
            self.right_review_stack.currentChanged.connect(
                lambda _index: QtCore.QTimer.singleShot(0, self._fit_pocket_evidence_height)
            )
            self.pocket_evidence_dock.setWindowTitle("Scientific Evidence")
            self.pocket_evidence_dock.setMinimumWidth(320)
            self.pocket_evidence_dock.setWidget(self.right_review_stack)
            self.screening_results_dock.setWidget(QtWidgets.QWidget())
            self.screening_results_dock.hide()
            self.pocket_evidence_dock.show()

        def _fit_pocket_evidence_height(self) -> None:
            splitter = self.pocket_evidence_splitter
            if not splitter.isVisible() or self.pocket_graph_area.isHidden():
                return
            height = splitter.height() - splitter.handleWidth()
            compact = height < 670
            self.pocket_score_plot.set_compact_height(compact)
            self.pocket_evidence_panel.set_compact_height(compact)
            evidence_layout = self.pocket_evidence_panel.content_layout
            margin = 6 if compact else 8
            evidence_layout.setContentsMargins(margin, margin, margin, margin)
            evidence_layout.setSpacing(5 if compact else 8)
            layout = self.pocket_graph_area.layout()
            # The text next to Show all sites can wrap under native controls.
            # Its one-line size hint would push the last key row out of view.
            actions = layout.itemAt(1)
            action_height = max(actions.sizeHint().height(),
                                actions.heightForWidth(self.pocket_graph_area.width()))
            default_height = self.pocket_score_plot.height() + layout.spacing() + action_height
            preferred = self.settings.value("review/evidence_graph_height", default_height, type=int)
            graph_height = min(preferred, height // 2)
            splitter.setSizes([graph_height, height - graph_height])

        def _stabilize_workflow_rail(self) -> None:
            """Keep stage changes from re-scaling the scientific workspace."""
            dock = self.workflow_navigation_dock
            minimum = self.COMPACT_WORKFLOW_WIDTH if self._compact_workspace else self.WORKFLOW_RAIL_MINIMUM_WIDTH
            width = self.COMPACT_WORKFLOW_WIDTH if self._compact_workspace else self._default_workflow_width
            dock.setMinimumWidth(minimum)
            dock.setMaximumWidth(300)
            self.workflow_navigation.setUniformItemSizes(True)
            if not dock.isFloating():
                self.resizeDocks([dock], [width], QtCore.Qt.Orientation.Horizontal)

        def _update_compact_workspace(self) -> None:
            compact = self.viewer_widget is not None and self.width() <= self.COMPACT_WORKSPACE_MAX_WIDTH
            if compact == self._compact_workspace:
                return
            self._compact_workspace = compact
            self._stabilize_workflow_rail()
            evidence = self.pocket_evidence_dock
            if compact and evidence.isVisible() and not evidence.isFloating() and evidence.width() > 400:
                self.resizeDocks([evidence], [400], QtCore.Qt.Orientation.Horizontal)
            self._layout_result_actions()
            QtCore.QTimer.singleShot(0, self._fit_default_pose_split)

        def _remember_pose_split_adjustment(self, *_args):
            self._pose_split_adjusted = True

        def _compact_result_layout(self) -> bool:
            return self._compact_workspace and getattr(self, '_workflow_target', None) == 'screening_results_dock'

        def _fit_default_pose_split(self) -> None:
            if (self._pose_split_adjusted
                    or getattr(self, '_workflow_target', None) != 'screening_results_dock'
                    or not hasattr(self, 'pose_split')
                    or self.pose_split.count() != 2 or not self.linked_pose_panel.isVisible()):
                return
            available = self.pose_split.contentsRect().width() - self.pose_split.handleWidth()
            panel = self.linked_pose_panel
            minimum = max(panel.minimumWidth(), panel.minimumSizeHint().width())
            if available < minimum + self.viewer_widget.minimumWidth():
                return
            diagram = round(available * (.42 if self._compact_workspace else .48))
            # A tall diagram is limited by height. Use its spare width for 3D.
            fitted_width = panel.fitted_query_width()
            if fitted_width is not None:
                diagram = min(diagram, fitted_width)
            diagram = max(minimum, diagram)
            self.pose_split.setSizes([available - diagram, diagram])

        def _layout_result_actions(self) -> None:
            if self.viewer_widget is None:
                return
            grid = self.pymol_controls.layout()
            detach = self.detach_viewer_button
            in_results = getattr(self, '_workflow_target', None) == 'screening_results_dock'
            if self.linked_pose_panel.parentWidget() is self.pose_split:
                self.linked_pose_panel.set_compact_header(self._compact_result_layout())
            if in_results:
                self.workspace_heading.setVisible(not self._compact_workspace)
            in_calculation_row = self.pose_calculation_actions.indexOf(detach) >= 0
            if in_results and self._compact_workspace and not in_calculation_row:
                self.pose_calculation_actions.addWidget(detach)
                detach.show()
            elif (not in_results or not self._compact_workspace) and in_calculation_row:
                grid.addWidget(detach, 0, 4)
                detach.show()

        def _update_preparation_progress_panel(self, state) -> None:
            panel = self.preparation_progress_panel
            jobs = [
                job for job in state.jobs
                if job.stage in {"preparation_and_pocket_detection", "control_validation", 'site_exploration', 'receptor_parameterization'}
            ]
            job = jobs[-1] if jobs else None
            pending_review = any(
                decision.kind == "select_pockets" for decision in state.pending_decisions
            )
            preparation_decision = next((
                decision for decision in state.pending_decisions
                if decision.kind != "select_pockets"
                and decision.continuation.get("checkpoint")
                == "rerun_preparation_with_histidine_template"
            ), None)
            if job is None:
                panel.status.setText(
                    "Preparation has not started. Complete Study setup, then start receptor preparation."
                )
                panel.progress.setRange(0, 100)
                panel.progress.setValue(0)
                panel.progress.setFormat("Not started")
            elif preparation_decision is not None:
                panel.status.setText(
                    "Receptor preparation paused at a required molecular-model decision. "
                    "Open Review preparation decision to inspect the retained evidence and choose "
                    "whether to resume this same preparation stage."
                )
                panel.progress.setRange(0, 100)
                panel.progress.setValue(max(1, int((job.progress or 0.0) * 100)))
                panel.progress.setFormat("Paused — scientific decision required")
            elif pending_review:
                panel.status.setText(
                    'Coordinate-only site exploration completed. Review docking regions first; receptor parameterization has not run.'
                    if (state.workflow_data.get('study_setup') or {}).get('explore_sites_first') else
                    "Preparation and site detection completed. Candidate regions and experimental "
                    "evidence are retained and awaiting scientific review."
                )
                panel.progress.setRange(0, 100)
                panel.progress.setValue(100)
                panel.progress.setFormat("Completed — review required")
            elif job.status.value == "running":
                panel.status.setText(
                    job.progress_message
                    or ("Known-ligand redocking is running…" if job.stage == "control_validation"
                        else "The scientific host is preparing the receptor and detecting candidate sites.")
                )
                if job.progress_total is not None and job.progress_completed is not None:
                    panel.progress.setRange(0, job.progress_total)
                    panel.progress.setValue(job.progress_completed)
                    panel.progress.setFormat(f"Milestones %v/{job.progress_total}")
                else:
                    panel.progress.setRange(0, 0)
                    panel.progress.setFormat("Running")
            else:
                if job.stage == "control_validation" and job.status.value == "completed":
                    approved = state.workflow_data.get("latest_control_status") == "approved"
                    panel.status.setText(
                        "Known-ligand control passed; a validated protocol is ready."
                        if approved else
                        "Known-ligand control finished but did not approve a protocol. Review the control report."
                    )
                else:
                    panel.status.setText(
                        f"Preparation status: {job.status.value.replace('_', ' ')}"
                        + (f" — {job.error}" if job.error else "")
                    )
                panel.progress.setRange(0, 100)
                panel.progress.setValue(100 if job.status.value == "completed" else 0)
                panel.progress.setFormat(job.status.value.replace("_", " ").title())
            panel.cancel_button.setEnabled(bool(job and job.status.value == "running"))

            candidates = state.workflow_data.get("pocket_candidates", [])
            preparation_root = state.workflow_data.get("preparation_root")
            retained = []
            for artifact in state.artifacts:
                if artifact.kind in {
                    "prepared_receptor_structure", "site_review_receptor_structure", "pocket_coordinates", "pocket_evidence",
                    "preliminary_report", "run_log",
                }:
                    retained.append(f"• {artifact.description or artifact.kind}: {Path(artifact.path).name}")
            lines = []
            if preparation_root:
                lines.append(f"Preparation root: {preparation_root}")
            if candidates:
                detectors = sorted({
                    str((candidate.get("evidence") or {}).get("detector", "unknown"))
                    for candidate in candidates
                })
                lines.append(f"Candidate regions: {len(candidates)}")
                lines.append(f"Pocket detector evidence: {', '.join(detectors)}")
            if retained:
                lines.extend(["", "Retained outputs", *retained])
            elif job is not None:
                lines.append("Retained outputs will be listed as the scientific host registers them.")
            panel.summary.setPlainText("\n".join(lines))

        def _setup_next_action(self):
            pathway = self.study_pathway.currentData()
            action = self.start_preparation_button.text()
            if pathway == "reuse":
                return f"Choose a saved protocol and study folder, then click {action}."
            if not Path(self.input_pdb.text().strip()).is_file():
                return "Choose a receptor file, or enter a PDB ID and click Fetch RCSB ID."
            if not self.output_directory.text().strip():
                return "Choose a folder to save the study."
            if pathway == "control" and not self.ligand_resname.currentData():
                return "Choose the deposited ligand that should serve as the experimental reference."
            if pathway == "control":
                return f"Review the reference ligand and control settings, then click {action}."
            return f"Review the input structure and choose how to find docking sites, then click {action}."

        def _update_draft_setup_cue(self, *_args):
            if (self._workflow_phase != ("setup", 0)
                    or getattr(self, "_workflow_target", None) != "study_setup_dock"):
                return
            cue = self._setup_next_action()
            self.next_required_action.setText(f"Next required action\n{cue}")
            self.feedback_text.setText(cue)

        def _screening_next_action(self):
            plan = self._screening_plan
            if not plan:
                return "Choose the ligands to screen and preview the workload before starting."
            if plan.get("exploratory_authorization_required") and not self.screen_exploratory_approval.isChecked():
                return "Review the workload and approve exploratory use before starting screening."
            return f"Review the workload estimate, then click {self.start_screening_button.text()}."

        def _update_workflow_progress(self, state) -> None:
            """Expose lifecycle progress without skipping a scientific decision."""
            pending_pockets = any(item.kind == "select_pockets" for item in state.pending_decisions)
            preparation_started = any(
                job.stage in {"preparation_and_pocket_detection", "control_validation", "site_exploration", "receptor_parameterization"}
                for job in state.jobs
            )
            preparation_done = pending_pockets or bool(state.selected_pocket_ids) or any(
                job.stage in {"preparation_and_pocket_detection", "control_validation"}
                and job.status.value == "completed"
                for job in state.jobs
            )
            setup = state.workflow_data.get("study_setup") or {}
            control_path = setup.get("pathway") == "control"
            preparation_pending = (setup.get("explore_sites_first")
                                   and state.workflow_data.get("receptor_parameterization_status") == "not_started")
            site_first_control = bool((state.workflow_data.get("study_setup") or {}).get("site_review_first"))
            reuse_path = (state.workflow_data.get("study_setup") or {}).get("pathway") == "reuse"
            regions_approved = (
                state.workflow_data.get("latest_control_status") == "approved"
                if control_path and not site_first_control else bool(state.selected_pocket_ids and not pending_pockets)
            )
            has_bundle = any(
                artifact.kind == "protocol_bundle" and Path(artifact.path).is_file()
                for artifact in state.artifacts
            )
            screening_started = bool(
                state.workflow_data.get("latest_screening_output")
                or any(job.stage == "screening" for job in state.jobs)
            )
            screening_done = bool(
                state.workflow_data.get("latest_screening_output")
                and state.workflow_data.get("latest_screening_status") == "completed"
            )
            control_review_ready = has_bundle and validated_control_scope(state.workflow_data)
            revisiting_control = bool(screening_done and control_review_ready
                                      and getattr(self, '_workflow_target', None) == 'protocol_finalization_dock')
            reviewing_control = (
                control_review_ready and not screening_started
                and not (self._workflow_phase == ("control_review", 3)
                         and self.workflow_navigation.currentRow() == 4)
            )
            latest_job = state.jobs[-1] if state.jobs else None
            preparing_review = bool(
                not state.active_job and not state.pending_decisions and not state.selected_pocket_ids
                and state.completion_status.value == 'running'
                and state.workflow_data.get('next_stage') == 'pocket_review'
                and latest_job and latest_job.stage in {'preparation_and_pocket_detection', 'site_exploration'}
                and latest_job.status.value == 'completed')
            evidence_phase = (state.workflow_data.get('pdb_pocket_evidence_progress') or {}).get('phase')
            self.stop_pdb_search_button.setVisible(preparing_review and evidence_phase in {'searching', 'checking', 'stopping'})
            self.stop_pdb_search_button.setEnabled(evidence_phase != 'stopping')
            failed_job = latest_job if latest_job and latest_job.status.value in {
                "failed", "cancelled", "interrupted",
            } else None
            review_failure = None
            if (state.completion_status.value == 'failed' and not failed_job and latest_job
                    and latest_job.stage in {'site_exploration', 'preparation_and_pocket_detection'}):
                review_failure = next((event.explanation for event in reversed(state.events)
                    if event.type.value == 'stage_failed'
                    and event.technical.get('component') == 'ProtocolWorkflowRunner'), None)
            can_retry_site = bool(failed_job and failed_job.stage == 'site_exploration'
                and not state.active_job and not state.pending_decisions
                and not any(job.stage == 'site_exploration' and job.status.value == 'completed' for job in state.jobs)
                and (getattr(self.host_client, 'runtime', {}) or {}).get('retry_site_exploration_supported'))
            can_retry_initial = bool(failed_job and failed_job.stage == 'preparation_and_pocket_detection'
                and not state.active_job and not state.pending_decisions
                and (state.workflow_data.get('study_setup') or {}).get('input_structure_sha256')
                and not any(job.stage == 'preparation_and_pocket_detection' and job.status.value == 'completed' for job in state.jobs)
                and not any(item.get('request_id') == failed_job.request_id
                            for item in state.workflow_data.get('reviewed_receptor_models', []))
                and (getattr(self.host_client, 'runtime', {}) or {}).get('retry_site_exploration_supported'))
            attempts = state.workflow_data.get('receptor_preparation_attempts') or []
            can_retry_preparation = bool(failed_job and failed_job.stage == 'receptor_parameterization'
                and not state.active_job and not state.pending_decisions and attempts
                and not attempts[-1].get('reviewed_model')
                and state.workflow_data.get('receptor_parameterization_status') in {'failed', 'cancelled', 'interrupted'}
                and (getattr(self.host_client, 'runtime', {}) or {}).get('retry_reviewed_preparation_supported'))
            recorded_requests = state.workflow_data.get('restartable_stage_requests') or []
            can_retry_recorded = bool(failed_job and failed_job.stage in {'screening', 'final_report'}
                and not state.active_job and not state.pending_decisions
                and any(item.get('request_id') == failed_job.request_id and item.get('stage') == failed_job.stage
                        for item in recorded_requests)
                and (getattr(self.host_client, 'runtime', {}) or {}).get('retry_recorded_stage_supported'))
            self.retry_site_button.setText('Restart receptor preparation' if can_retry_preparation or can_retry_initial else
                'Restart screening' if can_retry_recorded and failed_job.stage == 'screening' else
                'Restart protocol report' if can_retry_recorded else 'Restart site detection')
            self.retry_site_button.setToolTip('Start a new attempt with the retained scientific choices. Previous output and logs are kept.')
            self.retry_site_button.setVisible(can_retry_site or can_retry_initial or can_retry_preparation or can_retry_recorded)
            self.retry_site_button.setEnabled((can_retry_site or can_retry_initial or can_retry_preparation or can_retry_recorded) and self.host_controller.available)
            restart_supported = bool((getattr(self.host_client, 'runtime', {}) or {}).get('restart_study_setup_supported'))
            starting = any(getattr(self, flag, False) for flag in (
                '_pocket_approval_pending', '_starting_control', '_starting_protocol', '_starting_screening'))
            can_restart = restart_supported and setup_restart_blocker(state) is None
            self.restart_setup_button.setVisible(can_restart and not starting)
            self.restart_setup_button.setEnabled(self.host_controller.available)
            self.restart_setup_action.setEnabled(can_restart and not starting and self.host_controller.available)
            self.discard_study_action.setEnabled(bool(
                restart_supported and setup_restart_blocker(state, require_setup=False) is None
                and not starting and self.host_controller.available))
            can_review_failure = bool(
                failed_job and failed_job.stage == 'receptor_parameterization'
                and failed_job.status.value == 'failed' and not state.active_job
                and regions_approved and not has_bundle
                and state.workflow_data.get('receptor_parameterization_status') == 'failed'
                and (getattr(self.host_client, 'runtime', {}) or {}).get('reviewed_receptor_changes_supported'))
            self.review_preparation_failure_button.setVisible(can_review_failure)
            self.review_preparation_failure_button.setEnabled(can_review_failure and self.host_controller.available)


            labels = (
                "Study setup",
                "Known-ligand control" if control_path else "Prepare & detect",
                "Pose-recovery assessment" if control_path else "Review & decide",
                "Validated protocol" if control_path else "Finalize protocol",
                "Screen ligands",
                "Results review",
            )
            if site_first_control:
                labels = ("Study setup", "Prepare & gather evidence", "Review & decide",
                          "Control & protocol", "Screen ligands", "Results review")
            elif preparation_pending and regions_approved and not has_bundle:
                labels = (*labels[:3], "Prepare reviewed receptor", *labels[4:])
            complete = (
                preparation_started or preparation_done,
                preparation_done,
                regions_approved,
                has_bundle,
                screening_done,
                screening_done,
            )

            available = (
                True,
                preparation_started,
                preparation_done,
                regions_approved,
                has_bundle,
                screening_started,
            )
            if reuse_path:
                labels = ("Saved protocol import", "Preparation (inherited)", "Regions (inherited)",
                          "Protocol settings (locked)", "Screen ligands", "Results review")
                complete = (has_bundle, False, False, False, screening_done, screening_done)
                available = (True, False, False, False, has_bundle, screening_started)

            active_row = 0
            next_action = self._setup_next_action()
            if pending_pockets:
                active_row = 2
                next_action = (
                    "Scientific decision required. Review the evidence, including any deposited ligands, "
                    "pocket ranks, and search boxes, then approve the regions to dock."
                )
                candidates = state.workflow_data.get("pocket_candidates") or []
                if len(candidates) == 1 and (candidates[0].get('evidence') or {}).get('source') == 'input_bound_ligand':
                    from ..pocket_metadata import candidate_display_label
                    label = candidate_display_label(candidates[0])
                    next_action = (
                        f"Scientific decision required. Select {label}, the deposited ligand site. "
                        "Turn on Search boxes to check that it covers the ligand, then approve the region."
                    )
            elif preparing_review:
                active_row = 1
                evidence_progress = state.workflow_data.get('pdb_pocket_evidence_progress') or {}
                if evidence_progress.get('phase') == 'checking':
                    total = evidence_progress.get('total')
                    completed = evidence_progress.get('completed', 0)
                    entry = evidence_progress.get('entry')
                    next_action = (f"Checking related PDB structures: {completed} of {total} reviewed"
                                   + (f" · checking {entry}" if entry else '')
                                   + ('. Limited search; other structures may be missed.'
                                      if (state.workflow_data.get('study_setup') or {}).get('pdb_pocket_evidence') == 'limited-structures'
                                      else '. Large searches can take several minutes.'))
                elif evidence_progress.get('phase') == 'searching':
                    next_action = 'Searching the PDB for related protein structures. Large searches can take several minutes.'
                elif evidence_progress.get('phase') == 'stopping':
                    next_action = 'Stopping after the current structure, then preparing the evidence collected so far.'
                elif evidence_progress.get('phase') == 'finalizing':
                    next_action = 'Preparing the collected evidence for site review; this can take several minutes for large searches.'
                else:
                    next_action = 'Preparing docking-site review and collecting related-structure evidence. Large searches can take several minutes.'
            elif state.active_job:
                stage_rows = {
                    "preparation_and_pocket_detection": 1,
                    "site_exploration": 1,
                    "receptor_parameterization": 3,
                    "control_validation": 3 if site_first_control else 1,
                    "final_report": 3,
                    "screening": 4,
                }
                if state.active_job.stage == 'pose_interaction' and screening_done:
                    active_row = 5
                else:
                    active_row = stage_rows.get(state.active_job.stage, 0)
                next_action = (
                    state.active_job.progress_message
                    or f"Running {state.active_job.stage.replace('_', ' ')}…"
                )
                if state.active_job.stage == 'pose_interaction' and screening_done:
                    next_action = "Generating 2D contacts for the selected pose. You can inspect its 3D view now."
            elif failed_job and not screening_done:
                active_row = {
                    "preparation_and_pocket_detection": 1,
                    "site_exploration": 1,
                    "receptor_parameterization": 3,
                    "control_validation": 3 if site_first_control else 1,
                    "final_report": 3,
                    "screening": 4,
                }.get(failed_job.stage, 0)
                next_action = (
                    f"{failed_job.stage.replace('_', ' ').title()} {failed_job.status.value}. "
                    f"{_failure_summary(state, failed_job)}"
                )
            elif review_failure:
                active_row = 1
                next_action = review_failure
            elif regions_approved and not has_bundle:
                active_row = 3
                next_action = "Review the receptor, approved boxes, and search settings, then finalize the report and protocol."
                if preparation_pending:
                    next_action = "Docking regions approved. Click Prepare receptor to continue to exploratory protocol approval."
                elif site_first_control and not state.workflow_data.get("latest_control_status"):
                    next_action = (
                        "Sites approved. Check which site the experimental ligand can validate, "
                        "then start the known-ligand control."
                    )
                elif site_first_control:
                    next_action = "Review the site-specific control result. Additional or unvalidated sites require explicit exploratory protocol approval."
            elif has_bundle and not screening_started:
                if control_review_ready:
                    active_row = 3
                    next_action = (
                        "Protocol validated. Review the experimental pose recovery, then continue to screening."
                        if reviewing_control else
                        self._screening_next_action()
                    )
                else:
                    active_row = 4
                    next_action = "Protocol finalized. " + self._screening_next_action()
                if reuse_path:
                    next_action = "Saved protocol imported. Choose compounds and preview the workload with the locked receptor and settings."
            elif control_path and state.workflow_data.get("latest_control_status") == "not_approved":
                active_row = 2
                next_action = "Control completed but pose recovery did not pass. Review its report; no validated protocol was issued."
            elif screening_started and not screening_done:
                active_row = 4
                next_action = "Screening is in progress; review retained progress and logs here."
            elif screening_done:
                active_row = 5
                next_action = "Review the retained pose recovery and contacts for this control." if revisiting_control else (
                    "Select a compound and pose. Open 2D/3D for a larger view."
                )
            elif preparation_done:
                active_row = 2
                next_action = "Review the detected regions and their supporting evidence."

            if preparation_pending and regions_approved and not has_bundle and not self.host_controller.available:
                next_action = "Docking regions approved. Reconnect the scientific host, then click Prepare receptor."
            start_error = getattr(self, '_receptor_start_error', None)
            receptor_start_failed = bool(
                start_error and start_error[0] == state.revision and preparation_pending
                and regions_approved and not state.active_job and not failed_job)
            if receptor_start_failed:
                next_action = f'Receptor preparation could not start. {start_error[1]} {next_action}'

            for row, label in enumerate(labels):
                item = self.workflow_navigation.item(row)
                marker = "✓" if complete[row] else ("●" if row == active_row else "○")
                display_label = "Prepare & detect" if label == "Prepare & gather evidence" else label
                item.setText(f"{marker}  {row + 1}  {display_label}")
                flags = item.flags()
                if available[row]:
                    item.setFlags(
                        flags
                        | QtCore.Qt.ItemFlag.ItemIsEnabled
                        | QtCore.Qt.ItemFlag.ItemIsSelectable
                    )
                else:
                    item.setFlags(
                        flags
                        & ~QtCore.Qt.ItemFlag.ItemIsEnabled
                        & ~QtCore.Qt.ItemFlag.ItemIsSelectable
                    )
                status = (
                    "Completed — retained details remain available"
                    if complete[row]
                    else "Current stage"
                    if row == active_row
                    else "Available"
                    if available[row]
                    else "Complete the preceding scientific stage first"
                )
                if reuse_path and row in (1, 2, 3):
                    status = "Inherited unchanged from the saved protocol, not performed in this study. Review the imported record in Study setup."
                item.setToolTip(f"{label}\n{status}")
            phase = (
                "results" if screening_done
                else "control_review" if control_review_ready and not screening_started
                else "screening" if screening_started or has_bundle
                else "finalization" if regions_approved
                else "review" if preparation_done
                else "preparation" if preparation_started
                else "setup"
            )
            navigation_state = (phase, active_row)
            if navigation_state != self._workflow_phase:
                self._workflow_phase = navigation_state
                self.workflow_navigation.setCurrentRow(active_row)
            self.next_required_action.setText(f"Next required action\n{next_action}")
            self._update_preparation_progress_panel(state)
            if pending_pockets:
                feedback_heading = "Scientific decision required"
            elif preparing_review:
                feedback_heading = 'Preparing docking-site review'
            elif state.active_job:
                feedback_heading = "Scientific workflow in progress"
            elif receptor_start_failed:
                feedback_heading = 'Receptor preparation could not start'
            elif failed_job and not screening_done:
                feedback_heading = "Scientific stage did not complete"
            elif review_failure:
                feedback_heading = 'Docking-site review could not start'
            elif screening_done:
                feedback_heading = "Control passed" if revisiting_control else "Screening complete"
            elif (getattr(self, '_workflow_target', None) == 'locked_protocol_screening_dock'
                  and (self._screening_plan or {}).get("exploratory_authorization_required")
                  and not self.screen_exploratory_approval.isChecked()):
                feedback_heading = "Screening approval required"
            elif reviewing_control and not failed_job:
                feedback_heading = "Control passed"
            elif (regions_approved and not has_bundle and not preparation_pending
                  and not (site_first_control and not state.workflow_data.get("latest_control_status"))
                  and not failed_job):
                feedback_heading = "Protocol approval required"
            else:
                feedback_heading = "Next scientific action"
            self.feedback_heading.setText(feedback_heading)
            self.feedback_text.setText(next_action.removeprefix("Scientific decision required. ") if pending_pockets else next_action)
            running = bool(state.active_job and state.active_job.status.value in {"running", "queued"})
            self.running_indicator.setVisible(running or preparing_review)
            self.running_elapsed.setVisible(running)
            if running:
                stage_name = {
                    "preparation_and_pocket_detection": "Preparing receptor and gathering site evidence",
                    "control_validation": "Running known-ligand redocking",
                    "final_report": "Generating report and protocol",
                    "screening": "Screening ligands",
                    "pose_interaction": "Calculating pose interactions",
                }.get(state.active_job.stage, state.active_job.stage.replace("_", " ").capitalize())
                self.feedback_heading.setText(f"RUNNING — {stage_name}")
                self._update_running_elapsed(state)
            feedback_colors = (
                ("#fff1b8", "#c99a16") if pending_pockets or feedback_heading in {
                    "Protocol approval required", "Screening approval required"}
                else ("#dceeff", "#2478bd") if running or preparing_review
                else ("#fff1e8", "#c98963") if receptor_start_failed or review_failure or (failed_job and not screening_done and not state.active_job)
                else ("#e8f6ec", "#64a878") if screening_done
                else ("#eef5ff", "#8bb7e8")
            )
            feedback_style = (
                "QFrame#scientific_feedback_card { "
                f"background:{feedback_colors[0]}; border:1px solid {feedback_colors[1]}; "
                "border-radius:5px; }"
                "QFrame#scientific_feedback_card QLabel {color:#172b3a;background:transparent;}"
            )
            # Progress/log updates can arrive frequently. Reapplying the same
            # stylesheet repolishes child widgets and restarts their animation.
            if self.feedback_card.styleSheet() != feedback_style:
                self.feedback_card.setStyleSheet(feedback_style)
            self._layout_feedback_banner()
            active = state.active_job
            if active and active.stage == 'preparation_and_pocket_detection':
                self._seen_running_preparations.add(active.id)
            if active is None:
                self.active_stage_status.setText('Preparing docking-site review…' if preparing_review else "No scientific stage is running")
                self.active_stage_progress.hide()
            elif active.status.value == "waiting_for_decision":
                self.active_stage_status.setText(
                    f"{active.stage.replace('_', ' ').title()} · waiting for your decision"
                )
                self.active_stage_progress.hide()
            else:
                self.active_stage_status.setText(
                    active.progress_message
                    or f"{active.stage.replace('_', ' ').title()} · {active.status.value}"
                )
                self.active_stage_progress.show()
                if active.progress_total is not None and active.progress_completed is not None:
                    self.active_stage_progress.setRange(0, active.progress_total)
                    self.active_stage_progress.setValue(active.progress_completed)
                    self.active_stage_progress.setFormat(
                        f"Milestones %v/{active.progress_total}" if active.stage != "screening"
                        else f"Outputs %v/{active.progress_total} planned"
                    )
                else:
                    self.active_stage_progress.setRange(0, 0)

        def _activate_workflow_target(self, target: str) -> None:
            previous_target = getattr(self, '_workflow_target', None)
            if target != previous_target:
                self.statusBar().clearMessage()
                if previous_target == 'screening_results_dock':
                    self._results_presentation_deferred = True
                    self._clear_inline_contacts()
            self._workflow_target = target
            if target != previous_target and (target == 'central' or previous_target == 'central'):
                self._show_removed_residue_locations()
            self._update_stage_review_visibility()
            browser = getattr(self._detached_structure_window, "study_panel", None)
            if browser is not None:
                browser.refresh()
            page = self._workflow_stage_pages.get(target, self.workflow_stage_blank)
            self.workflow_stage_stack.setCurrentWidget(page)
            stage_titles = {
                "study_setup_dock": "Study Setup and Preparation",
                "preparation_progress": "Prepare and Detect",
                "protocol_finalization_dock": "Finalize Protocol",
                "locked_protocol_screening_dock": "Screen Ligands",
                "central": "Review and Decide",
                "screening_results_dock": "Results Review",
            }
            self.study_setup_dock.setWindowTitle(
                stage_titles.get(target, "Workflow Stage")
            )
            self.stage_form_heading.setText({
                "study_setup_dock": "1. Study setup",
                "preparation_progress": "2. Prepare and detect",
                "protocol_finalization_dock": "4. Finalize protocol",
                "locked_protocol_screening_dock": "5. Screen ligands",
            }.get(target, ""))
            if target == "protocol_finalization_dock" and (self.state.workflow_data.get("study_setup") or {}).get("site_review_first"):
                self.stage_form_heading.setText("4. Control and protocol")
            if target == "screening_results_dock":
                self.right_review_stack.setCurrentWidget(self.results_review_panel)
                deferred = getattr(self, '_results_presentation_deferred', False)
                self._results_presentation_deferred = False
                if deferred:
                    self._refresh_pending_pose_interaction(self.state)
                if self.screening_results.rowCount() and self._selected_screening_compound() is None:
                    self.screening_results.selectRow(0)
                elif deferred:
                    self._screening_result_selection_changed()
                if self.screening_results_dock.isFloating():
                    self.screening_results_dock.raise_()
                    self.screening_results_dock.activateWindow()
            else:
                if target == "central":
                    self.right_review_stack.setCurrentWidget(self.pocket_evidence_page)
                    if target != previous_target:
                        QtCore.QTimer.singleShot(0, self._offer_experimental_sites)
                    if self.viewer_widget is not None:
                        self.review_tabs.setCurrentWidget(self.live_page)
                        self._schedule_initial_candidate_review()
                    self.centralWidget().setFocus()
                else:
                    self.right_review_stack.setCurrentWidget(self.right_review_blank)
            if self._mac_assistant is not None and self._mac_assistant.isVisible():
                self._mac_assistant.update_results_available()

            if (target != previous_target and getattr(self, '_workflow_phase', None) == ('results', 5)
                    and 'protocol_finalization_dock' in (target, previous_target)):
                self._update_workflow_progress(self.state)

        def _update_stage_review_visibility(self) -> None:
            self._refresh_input_preview_button()
            target = getattr(self, "_workflow_target", "study_setup_dock")
            scene_options = bool(getattr(self, '_selected_structure_scenes', [])) and target != 'screening_results_dock'
            self.scene_choice_label.setVisible(scene_options)
            self.structure_scene_choice.setVisible(scene_options)
            review = target in {"central", "screening_results_dock"}
            pocket_review = target == "central"
            if pocket_review and self.viewer_widget is not None:
                self._schedule_initial_candidate_review()
            controls_layout = self.pymol_controls.layout()
            controls_layout.setColumnStretch(1, int(scene_options or not pocket_review))
            controls_layout.setColumnStretch(2, int(pocket_review and not scene_options))
            if hasattr(self, 'pose_review_controls'):
                self.pose_review_controls.setVisible(target == "screening_results_dock")
            self.review_splitter.setVisible(review)
            for widget in (
                self.workspace_heading, self.review_tabs,
            ):
                widget.setVisible(review)
            embedded = self.viewer_widget is not None and self.review_tabs.currentWidget() is self.live_page
            self.workspace_context.setVisible(review and not embedded)
            self.central_selection_status.setVisible(review and not embedded)
            self.pymol_controls.setVisible(review and (embedded or self.viewer_coordinator is not None))
            self.site_box_toggle.setVisible(pocket_review and self.viewer_coordinator is not None)
            self.pocket_pan_toggle.setVisible(pocket_review and self.viewer_coordinator is not None)
            self.fit_receptor_button.setVisible(pocket_review and callable(
                getattr(getattr(self.viewer_coordinator, 'adapter', None), 'frame_receptor_overview', None)))
            self.hide_pockets_toggle.setVisible(pocket_review and callable(
                getattr(getattr(self.viewer_coordinator, 'adapter', None), 'set_pockets_hidden', None)))
            self.all_pockets_toggle.setVisible(pocket_review and callable(
                getattr(getattr(self.viewer_coordinator, 'adapter', None), 'show_pocket_space', None)))
            self.receptor_surface_control.refresh_context(ligand_review=pocket_review)
            self.candidates.setVisible(pocket_review)
            self.region_approval_controls.setVisible(pocket_review)
            if hasattr(self, "stage_form_scroll"):
                self.stage_form_heading.setVisible(not review)
                self.stage_form_scroll.setVisible(not review)
                self.setup_action_bar.setVisible(target == "study_setup_dock")
                self.screening_setup_panel.action_footer.setVisible(target == "locked_protocol_screening_dock")
                self.study_setup_dock.hide()
                self.pocket_evidence_dock.setVisible(review)
            self.reset_view_button.setVisible(self.reset_view_button.isEnabled())
            self.decision_synopsis_button.setVisible(self.decision_synopsis_button.isEnabled())
            self.full_synopsis_button.setVisible(self.full_synopsis_button.isEnabled())
            self._layout_result_actions()
            self._layout_pocket_controls()

        def _dock(self, title, widget, area, name):
            dock = QtWidgets.QDockWidget(title, self)
            dock.setObjectName(name)
            dock.setAllowedAreas(QtCore.Qt.AllDockWidgetAreas)
            dock.setFeatures(
                QtWidgets.QDockWidget.DockWidgetClosable
                | QtWidgets.QDockWidget.DockWidgetMovable
                | QtWidgets.QDockWidget.DockWidgetFloatable
            )
            dock.setWidget(widget)
            self.addDockWidget(area, dock)
            return dock

        def _add_auxiliary_dock_action(self, label, dock, area):
            action = self.view_toolbar.addAction(label)
            action.setCheckable(True)
            action.setChecked(dock.isVisible())
            action.triggered.connect(
                lambda checked, target=dock, target_area=area:
                self._set_auxiliary_dock_visible(target, target_area, checked)
            )
            dock.visibilityChanged.connect(action.setChecked)
            return action

        def _set_auxiliary_dock_visible(self, dock, area, visible):
            """Toggle diagnostic docks without allowing them to cover the canvas."""
            if not visible:
                dock.hide()
                return
            if dock.isFloating():
                dock.setFloating(False)
            self.addDockWidget(area, dock)
            dock.show()
            dock.raise_()
            if area == QtCore.Qt.DockWidgetArea.BottomDockWidgetArea:
                target = max(150, min(260, self.height() // 3))
                self.resizeDocks([dock], [target], QtCore.Qt.Orientation.Vertical)
            else:
                target = max(240, min(360, self.width() // 4))
                self.resizeDocks([dock], [target], QtCore.Qt.Orientation.Horizontal)

        def _apply_retained_study_setup(self, state) -> None:
            """Render accepted setup from scientific state and lock it in place."""
            setup = state.workflow_data.get("study_setup")
            if not isinstance(setup, dict) and any(
                job.stage == "preparation_and_pocket_detection" for job in state.jobs
            ):
                source = next((
                    artifact for artifact in state.artifacts
                    if artifact.kind == "source_receptor_structure"
                ), None)
                preparation_root = state.workflow_data.get("preparation_root")
                candidates = state.workflow_data.get("pocket_candidates") or []
                detector = next((
                    item.get("evidence", {}).get("detector")
                    for item in candidates
                    if item.get("evidence", {}).get("detector")
                ), "auto")
                evidence = state.workflow_data.get("pdb_pocket_evidence") or {}
                setup = {
                    "input_pdb": source.path if source else "Unavailable in this older record",
                    "working_directory": (
                        str(Path(str(preparation_root)).parent)
                        if preparation_root else "Unavailable in this older record"
                    ),
                    "site_mode": "pockets",
                    "ligand_resname": None,
                    "pocket_engine": detector,
                    "pdb_pocket_evidence": (
                        evidence.get("mode") if evidence.get("mode") in {"related-structures", "limited-structures"} else "off"
                    ),
                    "record_origin": "reconstructed_from_retained_artifacts",
                }
            locked = bool(setup) or any(
                job.stage == "preparation_and_pocket_detection" for job in state.jobs
            )
            self.study_setup_panel.set_locked(locked)
            if not isinstance(setup, dict):
                return
            signature = json.dumps(setup, sort_keys=True, default=str)
            if signature == self._retained_setup_signature:
                return
            self._retained_setup_signature = signature
            if setup.get("pathway") == "reuse":
                self.study_setup_panel.protocol_bundle.setText(str(setup['protocol_bundle']))
                self._restore_combo(self.study_pathway, "reuse")
                imported = state.workflow_data.get('protocol_import') or {}
                from ..reporting import engine_display_name
                self.study_setup_panel.protocol_note.set_content(
                    f"Target: {imported.get('target', 'Not recorded')} · "
                    f"{engine_display_name(imported.get('engine', 'Not recorded'))} · "
                    f"{imported.get('region_count', '?')} locked region(s). "
                    + ('Exploratory: no pose-recovery control.' if imported.get('exploratory_authorization_required')
                       else 'Pose-recovery control recorded.'),
                    f"Imported target: {imported.get('target', 'Not recorded')} · "
                    f"{engine_display_name(imported.get('engine', 'Not recorded'))} · "
                    f"{imported.get('region_count', '?')} locked docking region(s). "
                    "Receptor, regions and settings are inherited unchanged. No preparation was repeated. "
                    + ("Exploratory protocol: no pose-recovery control. "
                       if imported.get('exploratory_authorization_required') else "Pose-recovery control recorded in the saved bundle. ")
                    + "Select compounds in Screen ligands."
                )
                return
            if setup.get("record_origin") == "reconstructed_from_retained_artifacts":
                self.study_setup_panel.lock_notice.setText(
                    "This completed study predates the setup record. Available values were recovered "
                    "from saved study files and are read-only. Create a new study to change them."
                )
            else:
                self.study_setup_panel.lock_notice.setText(
                    "Study setup is locked for this attempt."
                )
            self.input_pdb.setText(str(setup.get("input_structure") or setup.get("input_pdb") or ""))
            from ..services.coordinate_evidence import read_retained_evidence
            metadata_path = setup.get("structure_input_metadata")
            evidence = read_retained_evidence(metadata_path) if metadata_path else None
            self.study_setup_panel.set_coordinate_evidence(evidence)
            self.output_directory.setText(str(setup.get("working_directory") or ""))
            self._restore_combo(self.site_mode, setup.get("site_mode", "pockets"))
            self._restore_combo(self.study_pathway, setup.get("pathway", "exploratory"))
            self._restore_combo(self.control_engine, setup.get("engine", "vina"))
            self._restore_combo(self.control_tier, setup.get("control_tier", "quick"))
            self._restore_combo(self.pocket_engine, setup.get("pocket_engine", "auto"))
            self.study_setup_panel.predict_with_ligand.setChecked(setup.get("predict_pockets_with_ligand", False))
            self.study_setup_panel.pdb_backbone_rmsd.setValue(setup.get("maximum_ca_rmsd_angstrom", 2.0))
            self.study_setup_panel.pdb_evidence.setChecked(
                setup.get("pdb_pocket_evidence", "related-structures") != "off"
            )
            self._restore_combo(self.study_setup_panel.pdb_search_scope,
                                setup.get("pdb_pocket_evidence", "related-structures"))
            resname = str(setup.get("ligand_resname") or "")
            if resname:
                identity = {
                    "resname": resname,
                    "chain_id": str(setup.get("ligand_chain_id") or ""),
                    "residue_number": str(setup.get("ligand_residue_number") or ""),
                    "insertion_code": str(setup.get("ligand_insertion_code") or ""),
                    "altloc": str(setup.get("ligand_altloc") or ""),
                }
                location = ""
                if identity["chain_id"] and identity["residue_number"]:
                    location = (
                        f" — chain {identity['chain_id']}, residue "
                        f"{identity['residue_number']}{identity['insertion_code']}"
                    )
                    if identity["altloc"]:
                        location += f"; altloc {identity['altloc']}"
                self.ligand_resname.clear()
                self.ligand_resname.addItem(f"{resname}{location}", identity)
                self.ligand_resname.setCurrentIndex(0)
            else:
                self.ligand_resname.clear()
            self.study_setup_panel.set_locked(True)

        def _update_running_elapsed(self, state) -> None:
            self._update_screening_elapsed(state)
            if not state.active_job or state.active_job.status.value not in {'running', 'queued'}:
                return
            text = 'Calculation active'
            if state.active_job.started_at:
                try:
                    started = datetime.fromisoformat(state.active_job.started_at.replace('Z', '+00:00'))
                    seconds = max(0, int((datetime.now(timezone.utc) - started).total_seconds()))
                    text += f' · elapsed {seconds // 60}:{seconds % 60:02d}'
                except (ValueError, TypeError):
                    pass
            if self.running_elapsed.text() != text:
                self.running_elapsed.setText(text)

        def _update_screening_elapsed(self, state) -> None:
            from ..job_timing import elapsed_seconds, duration_text
            latest = next((job for job in reversed(state.jobs) if job.stage == 'screening'), None)
            label = self.screening_setup_panel.elapsed
            label.setVisible(latest is not None)
            if latest is None:
                label.clear()
                return
            seconds = elapsed_seconds(latest)
            status = latest.status.value.replace('_', ' ')
            timing = (('Elapsed ' if latest.status.value == 'running' else 'Total run time ')
                      + duration_text(seconds)) if seconds is not None else 'Run time unavailable (timestamps not recorded)'
            text = f'Latest screening {status} · {timing}. Includes preparation, docking, analysis and reporting.'
            if label.text() != text:
                label.setText(text)

        def _refresh_polled_state(self) -> None:
            """Poll authority; unchanged ticks must not rebuild tables or reload poses."""
            if getattr(self, '_stage_submission_in_progress', False):
                return  # preserve STARTING feedback until the host acknowledges
            if getattr(self.viewer_widget, '_du_fast_animation', False):
                # Study reloads run on the GUI thread and can pause camera frames.
                # The next ordinary tick catches up after this short visual pan.
                return
            if getattr(self.viewer_widget, '_du_ray_export_active', False):
                # Native ray tracing holds PyMOL's lock; keep GUI Cancel responsive.
                self._refresh_host_lifecycle()
                self._update_running_elapsed(self.state)
                return
            self.session.refresh()
            host_connected = self._host_connected()
            if (self.session.state.revision != self.state.revision
                    or host_connected != getattr(self, '_polled_host_connection', host_connected)):
                if (host_connected == getattr(self, '_polled_host_connection', host_connected)
                        and self._only_job_progress_changed(self.state, self.session.state)):
                    self.state = self.session.state
                    self.summary.setText(f'Study: {self.state.name}    Workflow: {self.state.workflow}    '
                                         f'Status: {self.state.completion_status.value}    Revision: {self.state.revision}')
                    self._update_workflow_progress(self.state)
                    if self.state.active_job and self.state.active_job.stage == 'screening':
                        self.screening_status.setText(self.state.active_job.progress_message or 'Screening is starting…')
                    return
                self.refresh()
                return
            self._refresh_host_lifecycle()
            self._refresh_viewer_lifecycle()
            self._update_running_elapsed(self.state)

        @staticmethod
        def _only_job_progress_changed(previous, current):
            """Use the light update only when all non-progress state is identical."""
            for name in ('study_id', 'name', 'workflow', 'completion_status', 'scientific_authority',
                         'current_stage', 'selected_pocket_ids', 'decisions', 'approvals', 'artifacts',
                         'events', 'workflow_data', 'created_at'):
                if getattr(previous, name) != getattr(current, name):
                    return False
            if len(previous.jobs) != len(current.jobs):
                return False
            ignored = {'progress', 'progress_phase', 'progress_message', 'progress_completed', 'progress_total'}
            return all({key: value for key, value in vars(old).items() if key not in ignored}
                       == {key: value for key, value in vars(new).items() if key not in ignored}
                       for old, new in zip(previous.jobs, current.jobs))

        def _refresh_viewer_lifecycle(self) -> None:
            if getattr(self.viewer_widget, '_du_ray_export_active', False):
                return
            if self.viewer_coordinator is not None:
                if hasattr(self.viewer_coordinator, 'refresh_health'):
                    self.viewer_coordinator.refresh_health()
                self.session.set_viewer_state(
                    connected=bool(self.viewer_coordinator.connected),
                    report_view_available=bool(self.viewer_coordinator.connected
                        and getattr(self.viewer_coordinator, 'report_view_available', False)),
                    lifecycle=getattr(self.viewer_coordinator, 'status',
                        'connected' if self.viewer_coordinator.connected else 'disconnected'),
                    error=getattr(self.viewer_coordinator, 'last_error', None),
                )

        def refresh(self) -> None:
            self._refresh_host_lifecycle()
            self._restore_screening_library_if_needed()
            self._polled_host_connection = self._host_connected()
            self.session.refresh()
            self.state = self.session.state
            state = self.state
            from ..services.pdb_lookup_status import lookup_status_for_state
            self.pocket_evidence_panel.set_lookup_status(lookup_status_for_state(state))
            self._apply_retained_study_setup(state)
            self._refresh_viewer_lifecycle()
            self.summary.setText(
                f"Study: {state.name}    Workflow: {state.workflow}    "
                f"Status: {state.completion_status.value}    Revision: {state.revision}"
            )
            self._update_workflow_progress(state)
            scene_artifacts = (
                tuple((artifact.kind, artifact.path, artifact.sha256) for artifact in state.artifacts),
                state.workflow_data.get('latest_control_output'),
            )
            if scene_artifacts != self._structure_scene_artifacts:
                self._refresh_structure_scenes(state)
                self._structure_scene_artifacts = scene_artifacts
            policy = state.workflow_data.get("active_automation_policy", {})
            self.automation_banner.setVisible(bool(policy.get("enabled")))
            pending = state.pending_decisions
            # The compact feedback card already covers pocket approval. Keep
            # the full explanation in Review decision, rather than repeating it.
            self.decision_banner.setVisible(bool(pending) and pending[0].kind != 'select_pockets')
            if pending:
                decision = pending[0]
                self.decision_banner.setText(
                    f"DECISION REQUIRED: {decision.prompt}\n{decision.why_stopped}\n"
                    + " ".join(decision.consequences)
                )
            pocket_decision = next((
                decision for decision in pending if decision.kind == "select_pockets"
            ), None)
            self.approve_button.setEnabled(bool(
                self.host_controller.available and pocket_decision
            ))
            self.viewer_button.setEnabled(bool(
                self.viewer_widget is None
                and
                self.viewer_coordinator is not None
                and bool(getattr(self, "_selected_structure_scenes", None))
                and getattr(self.viewer_coordinator, "status", "disconnected") != "connecting"
            ))
            report_view_available = bool(
                self.viewer_coordinator
                and self.viewer_coordinator.connected
                and self.viewer_coordinator.report_view_available
            )
            self.reset_view_button.setEnabled(report_view_available)
            self.decision_synopsis_button.setEnabled(bool(pending))
            self.decision_synopsis_button.setText(
                "Review preparation decision…"
                if pending and pending[0].kind == "select_histidine_template"
                else "Decision synopsis"
            )
            self.full_synopsis_button.setEnabled(any(
                artifact.kind == "preliminary_report" and Path(artifact.path).is_file()
                for artifact in state.artifacts
            ))
            if self.viewer_coordinator is None:
                self.viewer_status.setText("Required structural viewer is not configured")
            active = state.active_job
            # Failed legacy/control preparation has no boxes yet. Its bounded
            # recovery reuses exact model review without changing the retained
            # setup or pretending the coordinate-first control route exists.
            setup = state.workflow_data.get('study_setup') or {}
            runtime = getattr(self.host_client, 'runtime', {}) or {}
            failed_preparation = next((job for job in reversed(state.jobs)
                if job.stage == 'preparation_and_pocket_detection'), None)
            failed_review = bool(
                runtime.get('failed_preparation_model_review_supported')
                and setup and not setup.get('explore_sites_first')
                and setup.get('pathway') != 'reuse'
                and setup.get('input_structure_sha256')
                and failed_preparation and failed_preparation.status.value == 'failed'
                and not any(job.stage == 'preparation_and_pocket_detection' and job.status.value == 'completed'
                            for job in state.jobs)
                and not any(a.kind in {'prepared_receptor', 'protocol_bundle'} for a in state.artifacts)
                and not state.workflow_data.get('latest_control_output'))
            if failed_review and failed_preparation == state.jobs[-1]:
                self.review_preparation_failure_button.setVisible(True)
                self.review_preparation_failure_button.setEnabled(
                    self.host_controller.available and not active and not pending)
            # A failed attempt leaves the user on progress. Keep the existing
            # exact-review action reachable there, with the same host gates as
            # setup; returning to an earlier step must not be required.
            for panel in (self.study_setup_panel, self.preparation_progress_panel):
                panel.review_failed_button.setVisible(failed_review)
                panel.review_failed_button.setEnabled(bool(
                    failed_review and self.host_controller.available and not active and not pending))
            if (failed_review and not active and not pending and self.host_controller.available
                    and failed_preparation.id in self._seen_running_preparations
                    and failed_preparation.id not in self._offered_preparation_reviews):
                self._offered_preparation_reviews.add(failed_preparation.id)
                QtCore.QTimer.singleShot(0, lambda job_id=failed_preparation.id:
                                         self._offer_failed_preparation_review(job_id))
            self.start_preparation_button.setVisible(not failed_review)
            preparation_complete = any(
                job.stage == "preparation_and_pocket_detection" and job.status.value == "completed"
                for job in state.jobs
            )
            self.start_preparation_button.setEnabled(bool(
                self.host_controller.available and not active and not pending and not preparation_complete
                and not state.workflow_data.get("study_setup")
            ))
            self.cancel_job_button.setEnabled(bool(
                self.host_controller.available and active and active.status.value == "running"
            ))
            self.cancel_job_button.setVisible(self.cancel_job_button.isEnabled())
            preparation_root = state.workflow_data.get("preparation_root")
            if preparation_root and not self.final_output_directory.text().strip():
                root = Path(str(preparation_root))
                self.final_output_directory.setText(str(root.parent / f"{state.study_id}_protocol"))
            has_bundle = any(
                artifact.kind == "protocol_bundle" and Path(artifact.path).is_file()
                for artifact in state.artifacts
            )
            final_report = next((
                artifact for artifact in state.artifacts
                if artifact.kind == "final_report" and Path(artifact.path).is_file()
            ), None)
            if final_report is None:
                final_report = next((artifact for artifact in state.artifacts
                                     if artifact.kind == "control_report" and Path(artifact.path).is_file()), None)
            self.open_final_report_button.setText(
                "Open control report" if final_report is not None and final_report.kind == "control_report"
                else "Open protocol report")
            self.open_final_report_button.setToolTip(
                "View the known-ligand control results." if final_report is not None and final_report.kind == "control_report"
                else "View the saved protocol and its supporting evidence.")
            bundle_artifact = next((
                artifact for artifact in state.artifacts
                if artifact.kind == "protocol_bundle" and Path(artifact.path).is_file()
            ), None)
            self.open_final_report_button.setEnabled(final_report is not None)
            self.open_bundle_location_button.setEnabled(bundle_artifact is not None)
            reviewing_control = bundle_artifact is not None and validated_control_scope(state.workflow_data)
            if reviewing_control:
                control_report = self._control_report_path()
                self.open_final_report_button.setText("Open control report")
                self.open_final_report_button.setToolTip("Review the experimental pose comparison and control settings.")
                self.open_final_report_button.setEnabled(control_report is not None or final_report is not None)
            approved_regions = bool(state.selected_pocket_ids and not pending)
            downstream = {'control_validation', 'final_report', 'screening', 'pose_interaction'}
            has_downstream = (any(job.stage in downstream for job in state.jobs)
                or any(a.kind in {'protocol_bundle', 'control_protocol_bundle', 'control_report', 'final_report', 'screening_report'} for a in state.artifacts)
                or bool(state.workflow_data.get('latest_control_status')))
            can_reopen = bool(approved_regions and not active and not has_downstream and not getattr(self, '_starting_control', False) and self.host_controller.available
                and (getattr(self.host_client, 'runtime', {}) or {}).get('reopen_site_review_supported'))
            for button in (self.change_sites_review_button, self.protocol_finalization_panel.change_sites_button):
                button.setVisible(approved_regions and not reviewing_control)
                button.setEnabled(can_reopen)
                button.setToolTip('Return to site review; the earlier approval remains in the study history.' if can_reopen else
                    'Site review can be reopened before downstream calculations or results; otherwise start a separate study.')
            setup = state.workflow_data.get("study_setup") or {}
            needs_control = bool(setup.get("site_review_first") and not state.workflow_data.get("latest_control_status"))
            control_preview, control_error = None, None
            if needs_control and approved_regions:
                from ..services.control_review import reviewed_control_inputs, NoControlSiteSelected
                try:
                    control_preview = reviewed_control_inputs(state)
                except NoControlSiteSelected as exc:
                    needs_control = False
                    control_error = str(exc)
                except ValueError as exc:
                    control_error = str(exc)
            description = "Review and approve sites first. No redocking has run."
            if control_preview:
                from ..pocket_metadata import ligand_only_display_label, region_display_labels
                labels = region_display_labels(control_preview.get('selected_regions') or [])
                extra = [labels.get(label, ligand_only_display_label(label)) for label in control_preview['untested_box_labels']]
                recorded_site = control_preview['tested_box_label']
                tested_site = labels.get(recorded_site, ligand_only_display_label(recorded_site))
                description = (
                    f"Run {setup['engine']} pose recovery for {control_preview['ligand_id']} in "
                    f"{tested_site} using the {setup['control_tier']} tier. "
                    "The reviewed receptor and box are reused; preparation and evidence lookup are not repeated. "
                    + ("Additional selected sites remain exploratory: " + ', '.join(extra) + '. '
                       "After the control, explicitly finalize an exploratory protocol to screen all selected sites."
                       if extra else "A passing control authorizes only this tested site, receptor, engine and settings.")
                    + (" Untested receptor-state variants also remain exploratory: "
                       + ', '.join(control_preview['untested_receptor_states']) + '.'
                       if control_preview['untested_receptor_states'] else '')
                )
            preparation_status = state.workflow_data.get('receptor_parameterization_status')
            site_first = bool(setup.get('explore_sites_first'))
            awaiting_preparation = site_first and preparation_status != 'completed'
            recovery_rows = ()
            control_engine = None
            experimental_contacts = docked_contacts = False
            if reviewing_control:
                result, recovery_rows = control_recovery_evidence(Path(bundle_artifact.path))
                if recovery_rows:
                    from ..services.screening import read_protocol_record
                    try:
                        control_engine = read_protocol_record(Path(bundle_artifact.path)).get('engine')
                    except (OSError, ValueError):
                        pass
                if self.viewer_widget is not None:
                    experimental_contacts = control_view(state) is not None
                    docked_contacts = control_view(state, docked=True) is not None
                description = (
                    f"Control passed. {result + ' ' if result else ''}"
                    "The protocol is validated for the tested receptor, site, engine, and settings."
                )
            self.protocol_finalization_panel.set_control_mode(
                needs_control, description, awaiting_preparation=awaiting_preparation,
                reviewing_control=reviewing_control,
            )
            self.protocol_finalization_panel.set_control_evidence(
                recovery_rows, engine=control_engine, experimental_contacts=experimental_contacts,
                docked_contacts=docked_contacts,
            )
            if (control_preview and not awaiting_preparation and self.host_controller.available
                    and not active and not getattr(self, '_starting_control', False)):
                cue = (f'Review the settings for {tested_site}, then click '
                       f'{self.finalize_button.text()}.')
                self.next_required_action.setText(f'Next required action\n{cue}')
                self.feedback_text.setText(cue)
            if getattr(self, '_workflow_target', None) == 'protocol_finalization_dock' and site_first:
                self.stage_form_heading.setText(
                    '4. Prepare reviewed receptor' if awaiting_preparation else '4. Finalize protocol',
                )
            self.finalize_button.setEnabled(bool(
                self.host_controller.available and approved_regions and not active and not has_bundle and not getattr(self, '_starting_control', False) and not getattr(self, '_starting_protocol', False)
                and (not setup.get('explore_sites_first') or
                     state.workflow_data.get('receptor_parameterization_status') == 'completed')
                and (control_preview if needs_control else self.exploratory_approval.isChecked())
            ))
            self.protocol_finalization_panel.prepare_reviewed_button.setVisible(awaiting_preparation)
            self.protocol_finalization_panel.prepare_reviewed_button.setEnabled(bool(
                site_first and approved_regions and not active and preparation_status == 'not_started'
                and self.host_controller.available))
            review_supported = bool((getattr(self.host_client, 'runtime', {}) or {}).get('reviewed_receptor_changes_supported'))
            self.protocol_finalization_panel.review_model_button.setText(
                'Review preparation failure and model options…' if preparation_status == 'failed'
                else 'Review an explicit receptor-model change…')
            self.protocol_finalization_panel.review_model_button.setVisible(bool(
                site_first and review_supported and preparation_status in {'not_started', 'failed'}))
            self.protocol_finalization_panel.review_model_button.setEnabled(bool(
                approved_regions and not active and not has_bundle and self.host_controller.available
                and preparation_status in {'not_started', 'failed'}))
            if reviewing_control:
                self.finalization_status.setText("")
            elif has_bundle:
                bundle = next(artifact for artifact in state.artifacts if artifact.kind == "protocol_bundle")
                self.finalization_status.setText(f"Reusable protocol complete: {bundle.path}")
            elif active and active.stage == "final_report":
                self.finalization_status.setText("Generating the final report and portable protocol bundle…")
            elif state.jobs and state.jobs[-1].stage == "final_report" and state.jobs[-1].status.value in {
                "failed", "cancelled", "interrupted",
            }:
                self.finalization_status.setText(
                    f"Finalization {state.jobs[-1].status.value}: "
                    f"{state.jobs[-1].error or 'inspect the retained logs before retrying.'}"
                )
            elif site_first and preparation_status != 'completed':
                self.finalization_status.setText(
                    ('Docking regions approved. Reconnect the scientific host to prepare the receptor.'
                     if approved_regions and not self.host_controller.available else
                     'Docking regions approved. Click Prepare receptor to continue to exploratory protocol approval.'
                     if approved_regions else 'Review and approve docking regions to begin receptor preparation.')
                    if preparation_status == 'not_started' else
                    'Receptor preparation is running; reviewed boxes are retained.'
                    if preparation_status == 'running' else
                    'Receptor preparation did not complete. Your approved regions are saved.'
                    + (' ' + _failure_summary(state, state.jobs[-1])
                       if state.jobs and state.jobs[-1].stage == 'receptor_parameterization' else '')
                    + (' Reconnect the scientific host to review the failure.'
                       if not self.host_controller.available else
                       ' Open Review preparation failure and model options to inspect the diagnosis and preview supported changes.'
                       if review_supported else ' See the logs for the preparation diagnosis.'))
            elif approved_regions:
                from ..stage_feedback import control_result_summary
                self.finalization_status.setText(
                    control_error or "Sites approved. Start the disclosed site-specific control when ready."
                    if needs_control else control_error or
                    control_result_summary(state.workflow_data) or
                    "Review the locked settings and explicitly authorize exploratory reuse to finalize."
                )
            if approved_regions and not active and not reviewing_control:
                from ..services.receptor_charge_policy import require_compatible_engine
                prepared = next((Path(a.path) for a in reversed(state.artifacts)
                    if a.kind == 'prepared_receptor' and Path(a.path).is_file()), None)
                if prepared is not None:
                    try:
                        charge_warning = require_compatible_engine(prepared, self.protocol_engine.currentData())
                    except ValueError as error:
                        self.finalization_status.setText(str(error))
                        self.finalize_button.setEnabled(False)
                    else:
                        if charge_warning:
                            before = self.finalization_status.text()
                            self.finalization_status.setText(before + '\n' + charge_warning)
            if bundle_artifact and not self.screen_output.text().strip():
                self.screen_output.setText(str(Path(bundle_artifact.path).parent / f"{state.study_id}_screen"))
            self.preview_screening_button.setEnabled(bool(
                self.host_controller.available and bundle_artifact and not active
                and self.screen_ligands.text().strip() and self.screen_output.text().strip()
            ))
            self._update_screening_controls()
            if active and active.stage == "screening":
                message = active.progress_message or "Screening is starting…"
                self.screening_status.setText(message)
            elif state.workflow_data.get("latest_screening_output"):
                screening_result = state.workflow_data.get("latest_screening_status")
                latest_screen_job = next((
                    job for job in reversed(state.jobs) if job.stage == "screening"
                ), None)
                self.screening_status.setText(
                    f"Latest screening {screening_result}: {state.workflow_data['latest_screening_output']}"
                    + (f" — {latest_screen_job.error or 'Partial outputs retained; inspect the logs.'}"
                       if screening_result != "completed" and latest_screen_job
                       else "")
                )
            self._update_screening_elapsed(state)
            self._render_candidates(state)
            self._offer_experimental_sites()
            self._render_artifacts(state)
            self._render_screening_results(state)
            self._refresh_pending_pose_interaction(state)
            self._render_events()
            self._update_stage_review_visibility()
            self._sync_residue_highlight_actions()
            if self._exit_after_cancel and not active:
                self._exit_after_cancel = False
                QtCore.QTimer.singleShot(0, self.close)

        def _update_site_controls(self) -> None:
            ligand_mode = self.site_mode.currentData() == "ligand" or self.study_pathway.currentData() == "control"
            self.ligand_resname.setEnabled(ligand_mode)

        def reopen_site_review(self, _checked=False) -> None:
            try:
                self.host_controller.reopen_site_review(self.state.revision)
                self.refresh()
                self.workflow_navigation.setCurrentRow(2)
            except Exception as exc:
                QtWidgets.QMessageBox.warning(self, 'Cannot reopen site review', str(exc))

        def restart_study_setup(self, _checked=False) -> None:
            revision = self.state.revision
            answer = QtWidgets.QMessageBox.question(
                self, 'Restart study setup?',
                'Return to Study setup and choose a different pocket search. '
                'This starts a fresh attempt in the same study. Previous files and decisions will be retained in the attempt history.',
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel,
                QtWidgets.QMessageBox.StandardButton.Cancel,
            )
            if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                return
            try:
                self.host_controller.restart_study_setup(revision)
            except Exception as exc:
                QtWidgets.QMessageBox.warning(self, 'Could not restart study setup', str(exc))
                self.refresh()
                return
            self._leave_reset_study()
            self.studySwitchRequested.emit(self.study_id)

        def discard_unsaved_study(self, _checked=False) -> None:
            revision = self.state.revision
            answer = QtWidgets.QMessageBox.question(
                self, 'Remove unsaved study?',
                'Remove this study from the study library? The input structure, previous output files, '
                'and recoverable study record will stay on disk.',
                QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.Cancel,
                QtWidgets.QMessageBox.StandardButton.Cancel,
            )
            if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                return
            try:
                self.host_controller.discard_unsaved_study(revision)
            except Exception as exc:
                QtWidgets.QMessageBox.warning(self, 'Could not remove study', str(exc))
                self.refresh()
                return
            self._leave_reset_study()
            from .study_launcher import choose_study
            selected = choose_study(self.store, self.host_client, self)
            if selected:
                self.studySwitchRequested.emit(selected)
            else:
                self.close()

        def _leave_reset_study(self) -> None:
            self._leaving_reset_study = True
            if self._input_preview_dialog is not None:
                self._input_preview_dialog.close()
            self._return_detached_structure()
            self.refresh_timer.stop()
            self.settings.remove(self._form_settings_group())
            self.settings.sync()

        def _control_reference_pocket(self):
            """Use the same verified input-ligand fit the candidate table shows."""
            setup = self.state.workflow_data.get('study_setup') or {}
            if setup.get('pathway') != 'control' or not setup.get('site_review_first'):
                return None
            from ..pocket_metadata import candidate_pocket_number

            fits = []
            for candidate in getattr(self, '_rendered_pocket_candidates', ()):
                evidence = candidate.get('evidence') or {}
                local = evidence.get('input_ligand_evidence') or {}
                observations = local.get('observations') or []
                clearance = local.get('minimum_face_clearance_angstrom')
                if not (local.get('status') == 'verified' and local.get('all_heavy_atoms_inside')
                        and clearance is not None and clearance >= 0 and observations):
                    continue
                number = candidate_pocket_number(candidate)
                if number is not None or evidence.get('source') == 'input_bound_ligand':
                    fits.append((number or math.inf, candidate, observations[0]['ligand']))
            best = min(fits, default=None, key=lambda item: item[0])
            return (best[1], best[2]) if best else None

        def _offer_experimental_sites(self) -> None:
            decision = next((item for item in self.state.pending_decisions if item.kind == 'select_pockets'), None)
            if decision is None:
                self.select_experimental_sites.hide()
                self._suggested_experimental_sites = ()
                return
            if (not self.isVisible() or getattr(self, '_workflow_target', None) != 'central'
                    or not self.host_controller.available
                    or getattr(self, '_experimental_sites_dialog', None)):
                return
            key = (decision.id, getattr(self, '_candidate_table_fingerprint', None))
            if key == getattr(self, '_experimental_sites_checked', None):
                return
            self._experimental_sites_checked = key
            from ..pocket_sites import experimental_site_choices
            from ..pocket_metadata import candidate_display_labels

            sites = experimental_site_choices(self.state, decision)
            can_approve = decision.maximum_selections is None or len(sites) <= decision.maximum_selections
            self._suggested_experimental_sites = tuple(sites) if can_approve else ()
            self.select_experimental_sites.setVisible(bool(self._suggested_experimental_sites))
            if (len(sites) == 1 and decision.id != getattr(self, '_single_experimental_site_selected', None)
                    and self._selected_candidate_ids() == [self.state.workflow_data['pocket_candidates'][0]['id']]):
                self._single_experimental_site_selected = decision.id
                self._select_candidate_ids(sites)
                self._candidate_highlight_changed()
            self._sync_experimental_site_checkbox()
            if len(sites) < 2 or decision.id == getattr(self, '_experimental_sites_offered', None):
                return
            strongest = max(record[0] for records in sites.values() for record in records)
            preferred = [site for site, records in sites.items() if any(r[0] == strongest for r in records)]
            labels = candidate_display_labels(self.state.workflow_data['pocket_candidates'])

            def evidence_order(record):
                tier, _entry, _ligand, fit = record
                return -tier, fit if fit is not None else math.inf

            reference = self._control_reference_pocket()
            reference_id = reference[0]['id'] if reference else None
            examples = {site: min(records, key=evidence_order) for site, records in sites.items()}
            choices = tuple(sorted(sites, key=lambda site: (site != reference_id, evidence_order(examples[site]))))
            action = 'Dock both' if len(choices) == 2 else 'Dock all evidenced sites'
            prompt = QtWidgets.QMessageBox(self)
            prompt.setObjectName('experimental_sites_prompt')
            prompt.setWindowTitle('Experimental binding sites')
            prompt.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            prompt.setText(f'Experimental ligands support {len(sites)} distinct sites.')
            details = []
            for rank, site in enumerate(choices, 1):
                tier, entry, ligand, fit = examples[site]
                source = ('input structure' if entry == 'Input' else
                          'matching protein' if tier == 2 else 'related protein')
                if entry != 'Input' and fit is not None:
                    source += f', protein alignment {fit:.2f} Å Cα RMSD'
                numbered = f'{rank}. ' if not reference else ''
                details.append(f"{numbered}{labels[site]} · {' / '.join(x for x in (entry, ligand) if x)} ({source})")
            if reference:
                candidate, ligand = reference
                prompt.setText(f"Review {candidate['display_label']} first for the known-ligand control.")
                prompt.setInformativeText(
                    f"The box contains deposited {ligand}. Any additional sites remain exploratory.\n\n"
                    'Experimental ligand evidence by site\n' + '\n'.join(details)
                )
                choices = tuple(dict.fromkeys((candidate['id'], *choices)))
                can_approve = decision.maximum_selections is None or len(choices) <= decision.maximum_selections
                action = 'Approve both sites' if len(choices) == 2 else 'Approve all evidenced sites'
            elif not can_approve:
                recommendation = 'Review the evidence and choose which sites to approve.'
            elif len(preferred) == 1:
                recommendation = f'{labels[preferred[0]]} has stronger evidence from the input or a matching protein. Review all sites to choose your search.'
            else:
                recommendation = f'{action} is recommended when the site for your compound is uncertain.'
            if not reference:
                prompt.setInformativeText('Ranked by experimental evidence\n' + '\n'.join(details) + '\n\n' + recommendation +
                                          '\nResults are reviewed separately for each site. '
                                          'Site approval comes before protocol setup and docking.')
            dock = prompt.addButton(action, QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            dock.setEnabled(can_approve)
            review = prompt.addButton('Review sites', QtWidgets.QMessageBox.ButtonRole.RejectRole)
            prompt.setDefaultButton(review)
            prompt.setEscapeButton(review)
            self._experimental_sites_dialog = prompt
            self._experimental_sites_offered = decision.id

            def finished(_result):
                self._experimental_sites_dialog = None
                clicked = prompt.clickedButton()
                prompt.deleteLater()
                if (self._workflow_target != 'central' or
                        key != (decision.id, self._candidate_table_fingerprint)
                        or not any(item.id == decision.id for item in self.state.pending_decisions)):
                    return
                if clicked is dock and can_approve:
                    self._select_candidate_ids(choices)
                    self.approve_selected_regions()
                elif clicked is review and (reference or can_approve):
                    self._select_candidate_ids((reference[0]['id'],) if reference else choices)
                    self._candidate_highlight_changed()

            prompt.finished.connect(finished)
            prompt.open()

        def _sync_experimental_site_checkbox(self):
            sites = getattr(self, '_suggested_experimental_sites', ())
            self.select_experimental_sites.setChecked(bool(sites) and set(sites).issubset(self._selected_candidate_ids()))

        def _toggle_experimental_sites(self, checked):
            sites = set(getattr(self, '_suggested_experimental_sites', ()))
            if not sites:
                return
            selected = sites if checked else set(self._selected_candidate_ids()) - sites
            self._select_candidate_ids(selected)
            self._candidate_highlight_changed(clear_empty_overlays=True)

        def approve_selected_regions(self, _checked=False, *, dialog_parent=None) -> None:
            dialog_parent = dialog_parent or self
            if getattr(self, '_pocket_approval_pending', False):
                return
            if not self.host_controller.available:
                return
            pending = [item for item in self.state.pending_decisions if item.kind == "select_pockets"]
            selections = self._selected_candidate_ids()
            if not pending or not selections:
                QtWidgets.QMessageBox.warning(dialog_parent, "Selection required", "Select one or more docking regions first.")
                return
            setup = self.state.workflow_data.get("study_setup") or {}
            if setup.get("site_mode") == "ligand" and not all((
                setup.get("ligand_resname"), setup.get("ligand_chain_id"),
                setup.get("ligand_residue_number"),
            )):
                QtWidgets.QMessageBox.warning(
                    dialog_parent,
                    "Exact ligand instance required",
                    "This retained ligand-guided setup identifies only a residue name. "
                    "If the structure contains repeated or symmetry-related instances, its "
                    "box can be centered between sites. Create a new study, detect deposited "
                    "ligands, and select one exact chain/residue instance before preparation.",
                )
                return
            decision_id, rationale, revision = pending[0].id, self.rationale.text().strip(), self.state.revision
            self._pocket_approval_pending = True
            progress = QtWidgets.QProgressDialog('Saving your selected docking regions…', '', 0, 0, dialog_parent)
            progress.setWindowTitle('Saving docking regions')
            progress.setCancelButton(None)
            progress.setMinimumDuration(0)
            progress.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
            progress.show()
            self._pocket_approval_progress = progress
            self._pocket_approval_parent = dialog_parent
            try:
                self.pocketApprovalFinished.disconnect(self._pocket_approval_finished)
            except (TypeError, RuntimeError):
                pass
            self.pocketApprovalFinished.connect(self._pocket_approval_finished)
            def work():
                try:
                    self.host_controller.resolve_pockets(decision_id, selections, rationale, revision)
                    error = None
                except Exception as exc:
                    error = str(exc)
                try:
                    self.pocketApprovalFinished.emit(error)
                except RuntimeError:
                    pass  # The window was closed while the host completed.
            threading.Thread(target=work, name='save-docking-regions', daemon=True).start()

        def _pocket_approval_finished(self, error):
            self._pocket_approval_pending = False
            progress = getattr(self, '_pocket_approval_progress', None)
            if progress is not None:
                progress.close()
                progress.deleteLater()
                self._pocket_approval_progress = None
            if error:
                QtWidgets.QMessageBox.critical(getattr(self, '_pocket_approval_parent', self), 'Could not save docking regions', error)
            self.refresh()

        def choose_input_pdb(self) -> None:
            path, _filter = QtWidgets.QFileDialog.getOpenFileName(
                self, "Choose receptor structure", "",
                "Macromolecular structures (*.cif *.mmcif *.pdb);;PDBx/mmCIF (*.cif *.mmcif);;Legacy PDB (*.pdb)",
            )
            if path:
                self.input_pdb.setText(path)
                self.refresh_input_coordinate_evidence()
                self.detect_bound_ligands(quiet=True)

        def refresh_input_coordinate_evidence(self) -> None:
            from ..services.coordinate_evidence import read_coordinate_evidence
            path = self.input_pdb.text().strip()
            try:
                evidence = read_coordinate_evidence(path) if path else None
            except Exception as exc:
                self.study_setup_panel.set_coordinate_evidence(None)
                self.statusBar().showMessage(f"Could not read deposited structure evidence: {exc}")
                return
            self.study_setup_panel.set_coordinate_evidence(evidence)

        def _refresh_input_preview_button(self) -> None:
            button = self.study_setup_panel.preview_input_button
            adapter = getattr(self.viewer_coordinator, 'adapter', None)
            supported = self.viewer_widget is not None and callable(getattr(adapter, 'begin_input_preview', None))
            source = Path(self.input_pdb.text().strip())
            valid = source.is_file() and source.suffix.lower() in {'.pdb', '.cif', '.mmcif'}
            library_panel = getattr(getattr(self, 'screening_setup_panel', None), 'library_panel', None)
            library = getattr(library_panel, 'library', None)
            inspector = getattr(self, 'molecule_inspector', None)
            if inspector is not None:
                inspector.refresh_sources(self.input_pdb.text().strip(), library)
            valid = valid or bool(library and any(row.get('valid') for row in library.get('records', [])))
            state = getattr(self, 'state', None)
            running = bool(state and state.active_job)
            button.setEnabled(supported and valid and not running)
            button.setToolTip(
                'Input preview requires the embedded PyMOL viewer in this installation.' if not supported else
                'Choose or download a local PDB or mmCIF receptor structure first.' if not valid else
                'Wait for the active scientific stage to finish before previewing the original input.' if running else
                'Inspect the original structure and non-water components locally, before preparation. Viewing does not approve a site.'
            )

        def preview_input_structure(self) -> None:
            self._open_molecule_inspector('both')

        def _open_molecule_inspector(self, view) -> None:
            self._refresh_input_preview_button()
            if self._input_preview_dialog is not None:
                self._input_preview_dialog.raise_()
                return
            from .input_preview import InputStructurePreview
            path = Path(self.input_pdb.text().strip())
            dialog = InputStructurePreview(self, path, initial_view=view)
            self._input_preview_dialog = dialog
            try:
                dialog.show_structure(path)
            except Exception as exc:
                QtWidgets.QMessageBox.warning(self, 'Input preview unavailable', str(exc))

        def preview_molecule_2d(self) -> None:
            self._open_molecule_inspector('both')

        def preview_library_both(self, identifier) -> None:
            self._refresh_input_preview_button()
            inspector = self.molecule_inspector
            inspector.set_library_context(True)
            for index in range(inspector.choices.count()):
                if inspector.choices.itemData(index).get('record_id') == identifier:
                    inspector.choices.setCurrentIndex(index)
                    self._open_molecule_inspector('both')
                    return
            inspector.set_library_context(False)

        def reference_eligibility(self, entry):
            panel = self.study_setup_panel
            if panel._locked or panel.pathway.currentData() == 'reuse':
                return False, 'This study setup is locked. Create a new study to choose a different reference.'
            state = getattr(self, 'state', None)
            if state and state.active_job:
                return False, 'Finish the active scientific stage before changing the bound reference.'
            if not entry or entry.get('origin') != 'input' or entry.get('kind') != 'component':
                return False, 'Choose a deposited component from the loaded receptor to use as the bound reference.'
            if entry.get('modified_polymer'):
                return False, 'This modified residue is part of the receptor and cannot be the bound reference.'
            if Path(entry['path']).resolve() != Path(self.input_pdb.text().strip()).expanduser().resolve():
                return False, 'The reference must belong to the currently loaded receptor.'
            index = self.site_mode.findData('ligand')
            if index < 0 or not self.site_mode.model().item(index).isEnabled():
                return False, 'Ligand-guided site selection is unavailable in this runtime.'
            return True, 'Set this exact deposited molecule as the reference. Your redocking checkbox choice is retained.'

        def use_inspected_reference(self, entry) -> None:
            from ..services.molecule_inspection import verify_input
            from ..services.bound_ligands import detect_bound_ligands
            allowed, reason = self.reference_eligibility(entry)
            try:
                if not allowed:
                    raise ValueError(reason)
                latest = self.store.load(self.study_id)
                if latest.active_job:
                    raise ValueError('The study has an active scientific stage; the reference was not changed.')
                if latest.workflow_data.get('study_setup'):
                    raise ValueError('This receptor setup has already been retained. Create a new study to choose another reference.')
                path = verify_input(entry)
                identities = [instance.identity for candidate in detect_bound_ligands(path)
                              for instance in candidate.instances
                              if instance.resname == entry['resname']
                              and instance.chain_id == (entry['chain'] or '_')
                              and instance.residue_number == entry['residue_number']
                              and instance.insertion_code == entry['insertion_code']]
                if len(identities) != 1:
                    raise ValueError('The selected component does not identify one unambiguous bound reference. Review the deposited instances first.')
                identity = identities[0]
                if self._input_preview_dialog is not None:
                    self._input_preview_dialog.close()
                self.detect_bound_ligands(quiet=True)
                self.site_mode.setCurrentIndex(self.site_mode.findData('ligand'))
                index = next(i for i in range(self.ligand_resname.count()) if self.ligand_resname.itemData(i) == identity)
                self.ligand_resname.setCurrentIndex(index)
                self._draft_reference_sha256 = entry['sha256']
                self._save_form_values()
                self.statusBar().showMessage(f"Bound reference selected: {entry['resname']} {entry['chain']}:{entry['resi']}. Ready for the existing preparation/control workflow.")
            except Exception as exc:
                QtWidgets.QMessageBox.warning(self, 'Bound reference not changed', str(exc))

        def _sync_inspected_reference(self, *_args):
            """Mirror a chosen draft/retained reference into the shared inspector."""
            inspector = getattr(self, 'molecule_inspector', None)
            identity = self.ligand_resname.currentData()
            if inspector is None or not isinstance(identity, dict):
                return
            inspector.select_reference(identity)

        def detect_bound_ligands(self, quiet: bool = False) -> list[str]:
            from ..services.bound_ligands import detect_bound_ligands

            path = Path(self.input_pdb.text().strip())
            if not path.is_file():
                if not quiet:
                    QtWidgets.QMessageBox.warning(
                        self, "Receptor required",
                        "Choose or fetch a receptor structure before detecting deposited ligands.",
                    )
                return []
            previous_data = self.ligand_resname.currentData()
            previous = self.ligand_resname.currentText().strip()
            try:
                candidates = detect_bound_ligands(path)
            except Exception as exc:
                if not quiet:
                    QtWidgets.QMessageBox.critical(self, "Ligand detection failed", str(exc))
                return []
            self.ligand_resname.clear()
            for candidate in candidates:
                for instance in candidate.instances:
                    self.ligand_resname.addItem(instance.label, instance.identity)
            if previous:
                matching = next((i for i in range(self.ligand_resname.count())
                                 if self.ligand_resname.itemData(i) == previous_data), -1)
                if matching >= 0:
                    self.ligand_resname.setCurrentIndex(matching)
            elif self.ligand_resname.count() == 1:
                self.ligand_resname.setCurrentIndex(0)
            else:
                self.ligand_resname.setCurrentIndex(-1)
                self.ligand_resname.setEditText("")
            if candidates and not quiet:
                self.statusBar().showMessage(
                    f"Found {len(candidates)} deposited non-water residue type(s). "
                    "Choose the ligand or cofactor that defines the site.", 12000
                )
            elif not candidates and not quiet:
                QtWidgets.QMessageBox.information(
                    self, "No deposited ligands found",
                    "This structure contains no deposited non-water ligand residues. Use predicted-pocket mode.",
                )
            return [instance.label for candidate in candidates for instance in candidate.instances]

        def _suggest_study_output_directory(self, *_args):
            from ..services.rcsb import canonical_pdb_id

            if self.state.workflow_data.get('study_setup'):
                return
            previous = getattr(self, '_suggested_study_output', None)
            current = self.output_directory.text().strip()
            if current and (not previous or current != previous[1]):
                return
            source = self.input_pdb.text().strip()
            if not source:
                return
            try:
                label = canonical_pdb_id(source)
            except ValueError:
                path = Path(source).expanduser()
                if not path.is_file():
                    return
                try:
                    with path.open(encoding='utf-8', errors='replace') as handle:
                        header = handle.read(16384)
                except OSError:
                    header = ''
                if path.suffix.lower() in {'.cif', '.mmcif'}:
                    entry = re.search(r"(?mi)^_entry\.id[ \t]+['\"]?([0-9][a-z0-9]{3})\b", header)
                    deposited_id = entry.group(1) if entry else ''
                else:
                    first = header.partition('\n')[0]
                    deposited_id = first[62:66].strip() if first.startswith('HEADER') else ''
                try:
                    label = canonical_pdb_id(deposited_id or path.stem)
                except ValueError:
                    label = re.sub(r'[^A-Za-z0-9_-]+', '_', path.stem).strip('_') or 'Structure'
            if previous and previous[0] == label and current:
                return
            documents = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.StandardLocation.DocumentsLocation)
            folder = str(_available_study_folder(Path(documents) if documents else Path.home() / 'Documents',
                                                 label, datetime.now()))
            self._suggested_study_output = (label, folder)
            self.output_directory.setText(folder)

        def fetch_input_pdb(self) -> str | None:
            from ..services.rcsb import canonical_pdb_id, download_pdb_entry

            raw = self.input_pdb.text().strip()
            self._suggest_study_output_directory()
            output_text = self.output_directory.text().strip()
            try:
                pdb_id = canonical_pdb_id(raw)
            except ValueError as exc:
                QtWidgets.QMessageBox.warning(self, "PDB ID required", str(exc))
                return None
            if not output_text:
                QtWidgets.QMessageBox.warning(
                    self, "Output directory required",
                    "Choose a study output directory so the downloaded structure can be retained with the study.",
                )
                return None
            self.statusBar().showMessage(f"Downloading {pdb_id} from the RCSB Protein Data Bank…")
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
            try:
                path = download_pdb_entry(pdb_id, Path(output_text) / "inputs")
            except Exception as exc:
                QtWidgets.QMessageBox.critical(self, "RCSB download failed", str(exc))
                return None
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()
            self.input_pdb.setText(str(path))
            self.refresh_input_coordinate_evidence()
            self.detect_bound_ligands(quiet=True)
            self.statusBar().showMessage(
                f"Downloaded {pdb_id} as retained mmCIF. Review the site-definition options, then prepare the receptor."
            )
            return str(path)

        def choose_output_directory(self) -> None:
            path = QtWidgets.QFileDialog.getExistingDirectory(self, "Choose study output directory")
            if path:
                self.output_directory.setText(path)

        def choose_final_output_directory(self) -> None:
            path = QtWidgets.QFileDialog.getExistingDirectory(
                self, "Choose final protocol output directory",
            )
            if path:
                self.final_output_directory.setText(path)

        def choose_screen_ligand_file(self) -> None:
            path, _filter = QtWidgets.QFileDialog.getOpenFileName(
                self, "Choose compound library", "", "Ligand files (*.sdf *.mol *.csv *.tsv *.xlsx *.SDF *.MOL *.CSV *.TSV *.XLSX);;SMILES tables (*.csv *.tsv *.xlsx *.CSV *.TSV *.XLSX);;SDF libraries (*.sdf *.SDF);;MOL molecules (*.mol *.MOL)",
            )
            if path:
                self.screen_ligands.setText(path)
                if self.host_controller.available:
                    self.read_screening_library()

        def choose_screen_ligand_directory(self) -> None:
            path = QtWidgets.QFileDialog.getExistingDirectory(self, "Choose ligand SDF/MOL folder")
            if path:
                self.screen_ligands.setText(path)
                if self.host_controller.available:
                    self.read_screening_library()

        def choose_screen_output(self) -> None:
            path = QtWidgets.QFileDialog.getExistingDirectory(self, "Choose screening output directory")
            if path:
                self.screen_output.setText(path)

        def prepare_geostd_library(self, input_path: str, output_directory: str) -> str | None:
            """Resolve restraints and any explicitly reviewed PTM template bridge."""
            from ..services.geostd_components import (
                available_library, bundled_minimal_library, default_component_cache,
                download_components, missing_components, network_disclosure,
                modified_polymer_component_ids, reduce2_required_component_ids,
            )
            from ..services.meeko_template_bridge import (
                ccd_network_disclosure, ccd_path, default_ccd_cache,
                download_ccd_components,
            )

            self._prepared_meeko_template_file = None
            try:
                components = reduce2_required_component_ids(Path(input_path))
                modified_components = modified_polymer_component_ids(Path(input_path))
                available = available_library(components)
            except Exception as exc:
                QtWidgets.QMessageBox.critical(
                    self, "Component review failed",
                    f"The retained receptor components could not be reviewed safely: {exc}",
                )
                return None
            cache = default_component_cache()
            reference = available or (cache if cache.is_dir() else bundled_minimal_library())
            requested_geostd = () if available else missing_components(reference, components)

            missing_meeko = ()
            helper = Path(__file__).resolve().parents[2] / "docking-universal-meeko-template-bridge.py"
            scientific_python = getattr(self.host_client, "python_executable", None)
            if modified_components:
                if not scientific_python or not helper.is_file():
                    QtWidgets.QMessageBox.critical(
                        self, "PTM template review unavailable",
                        "The selected scientific Python or Meeko template helper is unavailable. "
                        "Preparation stopped before guessing modified-residue chemistry.",
                    )
                    return None
                inspected = subprocess.run(
                    [str(scientific_python), str(helper), "--list-missing", *modified_components],
                    text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
                )
                if inspected.returncode != 0:
                    QtWidgets.QMessageBox.critical(
                        self, "PTM template review failed",
                        inspected.stderr.strip() or "Meeko template coverage could not be inspected.",
                    )
                    return None
                try:
                    missing_meeko = tuple(json.loads(inspected.stdout)["missing_components"])
                except (KeyError, TypeError, ValueError):
                    QtWidgets.QMessageBox.critical(
                        self, "PTM template review failed",
                        "The scientific template helper returned an invalid coverage record.",
                    )
                    return None

            ccd_cache = default_ccd_cache()
            requested_ccd = tuple(
                component for component in missing_meeko
                if not ccd_path(ccd_cache, component).is_file()
            )
            if requested_geostd or requested_ccd:
                disclosure = {
                    "geostd": network_disclosure(requested_geostd) if requested_geostd else None,
                    "ccd": ccd_network_disclosure(requested_ccd) if requested_ccd else None,
                }
                descriptions = []
                if requested_geostd:
                    descriptions.append(
                        "Reduce2 restraints: " + ", ".join(requested_geostd)
                    )
                if requested_ccd:
                    descriptions.append(
                        "Meeko chemical templates: " + ", ".join(requested_ccd)
                    )
                dialog = QtWidgets.QMessageBox(self)
                dialog.setIcon(QtWidgets.QMessageBox.Icon.Question)
                dialog.setWindowTitle("Missing public chemical definitions")
                dialog.setText("Additional public definitions are required for " + "; ".join(descriptions))
                dialog.setInformativeText(
                    "If approved, Docking Universal will request only the listed public component "
                    "identifiers from the named public repositories. The services also receive "
                    "ordinary connection metadata such as your IP address and request time. "
                    "Receptor coordinates, ligand files, docking boxes, poses, scores, results, "
                    "study names, and reports are not transmitted."
                )
                dialog.setDetailedText(json.dumps(disclosure, indent=2))
                download = dialog.addButton(
                    "Download listed definitions", QtWidgets.QMessageBox.ButtonRole.AcceptRole,
                )
                cancel = dialog.addButton(
                    "Cancel preparation", QtWidgets.QMessageBox.ButtonRole.RejectRole,
                )
                dialog.setDefaultButton(cancel)
                dialog.exec()
                if dialog.clickedButton() is not download:
                    self.statusBar().showMessage(
                        "Preparation cancelled; no component identifier or structure data was shared."
                    )
                    return None

            geostd_library = Path(reference)
            inputs = Path(output_directory) / "inputs"
            inputs.mkdir(parents=True, exist_ok=True)
            QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
            try:
                if requested_geostd:
                    record = download_components(requested_geostd, cache, approved=True)
                    geostd_library = cache
                    (inputs / "geostd-component-provenance.json").write_text(
                        json.dumps(record, indent=2) + "\n"
                    )
                if missing_meeko:
                    ccd_record = download_ccd_components(
                        missing_meeko, ccd_cache, approved=True,
                    )
                    (inputs / "ccd-component-provenance.json").write_text(
                        json.dumps(ccd_record, indent=2) + "\n"
                    )
            except Exception as exc:
                QtWidgets.QMessageBox.critical(
                    self, "Component download failed",
                    f"No receptor coordinates were sent. The public definition step failed: {exc}",
                )
                return None
            finally:
                QtWidgets.QApplication.restoreOverrideCursor()

            if missing_meeko:
                template_file = inputs / "reviewed-meeko-ptm-templates.json"
                audit_file = inputs / "meeko-ptm-template-audit.json"
                QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
                try:
                    generated = subprocess.run(
                        [
                            str(scientific_python), str(helper), *missing_meeko,
                            "--geostd-library", str(geostd_library),
                            "--ccd-cache", str(ccd_cache),
                            "--output-json", str(template_file),
                            "--audit-json", str(audit_file),
                        ],
                        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
                    )
                finally:
                    QtWidgets.QApplication.restoreOverrideCursor()
                if generated.returncode != 0 or not template_file.is_file() or not audit_file.is_file():
                    QtWidgets.QMessageBox.critical(
                        self, "PTM template generation stopped",
                        (
                            generated.stderr.strip()
                            or generated.stdout.strip()
                            or "The deposited modification could not be converted without guessing."
                        ),
                    )
                    return None
                audit = json.loads(audit_file.read_text())
                summaries = []
                for entry in audit.get("components", []):
                    if entry.get("status") != "candidate_validated":
                        continue
                    summaries.append(
                        f"{entry['component_id']} — {entry.get('component_name') or 'unnamed component'}; "
                        f"parent {entry.get('parent_component_id') or 'not deposited'}; "
                        f"formal charge {entry.get('ccd_formal_charge', 'not deposited')}"
                    )
                review = QtWidgets.QMessageBox(self)
                review.setIcon(QtWidgets.QMessageBox.Icon.Warning)
                review.setWindowTitle("Review generated modified-residue template")
                review.setText("A local Meeko template was generated for:\n" + "\n".join(summaries))
                review.setInformativeText(
                    "The candidate preserves the CCD heavy atoms and formal charges and has an "
                    "unambiguous peptide backbone with N- and C-terminal links. Using it changes "
                    "receptor parameterization. It does not prove the biological protonation state; "
                    "review the prepared structure and require target-matched control evidence."
                )
                review.setDetailedText(json.dumps(audit, indent=2))
                use_template = review.addButton(
                    "Use validated local template", QtWidgets.QMessageBox.ButtonRole.AcceptRole,
                )
                stop = review.addButton(
                    "Stop for structural review", QtWidgets.QMessageBox.ButtonRole.RejectRole,
                )
                review.setDefaultButton(stop)
                review.exec()
                if review.clickedButton() is not use_template:
                    self.statusBar().showMessage(
                        "Preparation cancelled; the generated candidate was retained but not used."
                    )
                    return None
                approval = {
                    "schema_name": "docking-universal-meeko-template-approval",
                    "schema_version": 1,
                    "approved_at": datetime.now(timezone.utc).isoformat(),
                    "actor": "desktop-user",
                    "selection": "use_validated_local_template",
                    "components": list(missing_meeko),
                    "template_file": str(template_file.resolve()),
                    "audit_file": str(audit_file.resolve()),
                    "warning_acknowledged": (
                        "Template generation does not establish the biological protonation state; "
                        "prepared-structure review and control evidence remain required."
                    ),
                }
                (inputs / "meeko-ptm-template-approval.json").write_text(
                    json.dumps(approval, indent=2) + "\n"
                )
                self._prepared_meeko_template_file = str(template_file.resolve())

            self.statusBar().showMessage(
                "Public component definitions and any reviewed Meeko PTM template are ready."
            )
            return str(Path(geostd_library).resolve())

        def choose_saved_protocol(self) -> None:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Choose saved docking protocol", "", "Docking Universal protocol (*.duprotocol)")
            if path:
                self.study_setup_panel.protocol_bundle.setText(path)

        def import_saved_protocol(self) -> None:
            from .workflow_panels import ProtocolImportDialog
            try:
                path = self.study_setup_panel.protocol_bundle.text().strip()
                revision = self.state.revision
                self.statusBar().showMessage("Verifying saved protocol and retained input hashes…")
                preview = self.host_controller.inspect_protocol_bundle(path)
                if ProtocolImportDialog(preview, self).exec() != QtWidgets.QDialog.DialogCode.Accepted:
                    return
                self.host_controller.import_protocol_bundle(path, preview['sha256'], revision)
            except Exception as exc:
                QtWidgets.QMessageBox.warning(self, "Protocol import unavailable", str(exc))
            finally:
                self.refresh()

        def review_imported_protocol(self) -> None:
            from .workflow_panels import ProtocolImportDialog
            imported = self.state.workflow_data.get('protocol_import') or {}
            try:
                preview = self.host_controller.inspect_protocol_bundle(imported.get('snapshot', ''))
                if preview['sha256'] != imported.get('sha256'):
                    raise ValueError('Imported protocol changed; screening is unavailable')
                ProtocolImportDialog(preview, self, read_only=True).exec()
            except Exception as exc:
                QtWidgets.QMessageBox.warning(self, "Saved protocol unavailable", str(exc))

        def start_preparation(self) -> None:
            """Paint immediate feedback before component review or host submission."""
            if not self.host_controller.available:
                return
            if self.study_pathway.currentData() == "reuse":
                self.import_saved_protocol()
                return
            self.feedback_heading.setText("STARTING — Preparing receptor and detecting pockets")
            self.feedback_text.setText("Checking receptor components and preparation settings…")
            self.feedback_card.setStyleSheet(
                "QFrame#scientific_feedback_card {background:#dceeff;"
                "border:2px solid #2478bd;border-radius:5px;}"
                "QFrame#scientific_feedback_card QLabel {color:#172b3a;background:transparent;}"
            )
            self.running_indicator.show()
            self.running_elapsed.setText("Preparation requested — please wait")
            self.running_elapsed.show()
            self.start_preparation_button.setEnabled(False)
            self._stage_submission_in_progress = True
            try:
                QtWidgets.QApplication.processEvents(
                    QtCore.QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents
                )
                self._submit_preparation()
            finally:
                self._stage_submission_in_progress = False
                self.refresh()

        def retry_site_detection(self) -> None:
            try:
                if self.state.jobs and self.state.jobs[-1].stage == 'control_validation':
                    self._start_reviewed_control_async(retry=True)
                    return
                elif self.state.jobs and self.state.jobs[-1].stage == 'receptor_parameterization':
                    self.host_controller.prepare_reviewed_receptor(self.state.revision, retry=True)
                elif self.state.jobs and self.state.jobs[-1].stage == 'final_report':
                    self._start_protocol_retry_async()
                    return
                elif self.state.jobs and self.state.jobs[-1].stage == 'screening':
                    self._start_screening_retry_async()
                    return
                else:
                    self.host_controller.retry_site_exploration(self.state.revision)
            except Exception as exc:
                QtWidgets.QMessageBox.critical(self, 'Scientific stage could not restart', str(exc))
            self.refresh()

        def _submit_preparation(self) -> None:
            if not self.host_controller.available:
                return
            input_text = self.input_pdb.text().strip()
            output_text = self.output_directory.text().strip()
            if input_text and not Path(input_text).is_file():
                from ..services.rcsb import PDB_ID
                if PDB_ID.fullmatch(input_text.upper()):
                    downloaded = self.fetch_input_pdb()
                    if not downloaded:
                        return
                    input_text = downloaded
            if (
                not input_text or not Path(input_text).is_file()
                or Path(input_text).suffix.lower() not in {".pdb", ".cif", ".mmcif"}
            ):
                QtWidgets.QMessageBox.warning(
                    self, "Receptor required",
                    "Choose an existing receptor mmCIF/PDB file or enter a four-character RCSB PDB ID.",
                )
                return
            if not output_text:
                QtWidgets.QMessageBox.warning(
                    self, "Output directory required", "Choose a study output directory before starting.",
                )
                return
            if self._draft_reference_sha256 and (self.site_mode.currentData() == 'ligand' or self.study_pathway.currentData() == 'control'):
                from ..services.molecule_inspection import verify_input
                try:
                    verify_input({'path': input_text, 'sha256': self._draft_reference_sha256})
                except ValueError as exc:
                    QtWidgets.QMessageBox.warning(self, 'Choose the reference again', str(exc))
                    return
            ligand_resname = self.study_setup_panel.ligand_value()
            ligand_identity = self.study_setup_panel.ligand_identity()
            site_first = self.study_setup_panel.uses_coordinate_site_review()
            geostd_library = None if site_first else self.prepare_geostd_library(input_text, output_text)
            if not site_first and not geostd_library:
                return
            if self.study_pathway.currentData() == "control":
                if not all((ligand_resname, ligand_identity.get("chain_id"),
                            ligand_identity.get("residue_number"))):
                    QtWidgets.QMessageBox.warning(
                        self, "Exact control ligand required",
                        "Choose a ligand in the molecule list or 3D view, then click Use as bound reference ligand before redocking.",
                    )
                    return
                control_payload = {
                    "input_structure": input_text,
                    "output_directory": output_text,
                    "ligand_resname": ligand_resname,
                    "ligand_chain_id": ligand_identity["chain_id"],
                    "ligand_residue_number": ligand_identity["residue_number"],
                    "ligand_insertion_code": ligand_identity.get("insertion_code", ""),
                    "engine": self.control_engine.currentData(),
                    "control_tier": self.control_tier.currentData(),
                    "geostd_library": geostd_library,
                    "meeko_template_file": self._prepared_meeko_template_file,
                    "pocket_engine": self.pocket_engine.currentData(),
                    "predict_pockets_with_ligand": self.study_setup_panel.predict_with_ligand.isChecked(),
                    "maximum_ca_rmsd_angstrom": self.study_setup_panel.pdb_backbone_rmsd.value(),
                    "pdb_pocket_evidence": (
                        self.study_setup_panel.pdb_search_scope.currentData() if self.study_setup_panel.pdb_evidence.isChecked() else "off"
                    ),
                }
                try:
                    self.host_controller.start_control_validation(control_payload, self.state.revision)
                except Exception as exc:
                    QtWidgets.QMessageBox.critical(self, "Known-ligand control could not start", str(exc))
                self.refresh()
                return
            if self.site_mode.currentData() == "ligand" and not ligand_resname:
                QtWidgets.QMessageBox.warning(
                    self, "Ligand required",
                    "Detect deposited ligands from the receptor and choose the ligand that defines the site.",
                )
                return
            if self.site_mode.currentData() == "ligand" and not all((
                ligand_identity.get("chain_id"), ligand_identity.get("residue_number"),
            )):
                QtWidgets.QMessageBox.warning(
                    self, "Exact ligand instance required",
                    "Detect deposited ligands and choose one exact chain/residue instance. "
                    "A residue name alone may refer to multiple sites and cannot safely define "
                    "one docking box.",
                )
                return
            if self.site_mode.currentData() == 'related_ligands':
                ligand_resname, ligand_identity = '', {}
            payload = {
                "input_pdb": input_text,
                "working_directory": output_text,
                "site_mode": self.site_mode.currentData(),
                "ligand_resname": ligand_resname or None,
                "ligand_chain_id": ligand_identity.get("chain_id") or None,
                "ligand_residue_number": ligand_identity.get("residue_number") or None,
                "ligand_insertion_code": ligand_identity.get("insertion_code", ""),
                "ligand_altloc": ligand_identity.get("altloc", ""),
                "feedback_level": "guided",
                "cavity_mode": 1,
                "max_pockets": 0,  # No count cutoff; review all eligible regions.
                "center_mode": "deepest",
                "centroid_mode": 1,
                "pocket_engine": self.pocket_engine.currentData(),
                "predict_pockets_with_ligand": (self.site_mode.currentData() == "ligand" and
                                                 self.study_setup_panel.predict_with_ligand.isChecked()),
                "geostd_library": geostd_library,
                "meeko_template_file": self._prepared_meeko_template_file,
                "maximum_ca_rmsd_angstrom": self.study_setup_panel.pdb_backbone_rmsd.value(),
                "pdb_pocket_evidence": (
                    self.study_setup_panel.pdb_search_scope.currentData() if self.study_setup_panel.pdb_evidence.isChecked() else "off"
                ),
            }
            if site_first:
                payload['explore_sites_first'] = True
            try:
                self.host_controller.start_preparation(payload, self.state.revision)
            except Exception as exc:
                QtWidgets.QMessageBox.critical(self, "Preparation could not start", str(exc))
            self.refresh()

        def prepare_reviewed_receptor(self):
            self._receptor_start_error = None
            try:
                self.host_controller.prepare_reviewed_receptor(self.state.revision)
            except Exception as exc:
                self._receptor_start_error = (self.state.revision, str(exc))
                QtWidgets.QMessageBox.critical(self, 'Receptor preparation could not start', str(exc))
            self.refresh()

        def review_receptor_changes(self, initial=None):
            from .receptor_model_review import ReceptorModelReviewDialog
            revision = self.state.revision
            try:
                if not isinstance(initial, dict):
                    initial = self.host_controller.preview_receptor_changes(
                        {'exclusions': [], 'alternate_locations': []}, revision)
                initial = dict(initial)
                initial.setdefault('available_preparation_backends',
                    (getattr(self.host_client, 'runtime', {}) or {}).get(
                        'reviewed_receptor_preparation_backends', ['meeko']))
                dialog = ReceptorModelReviewDialog(initial,
                    lambda choices: self.host_controller.preview_receptor_changes(choices, revision), self)
                if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                    navigation = getattr(dialog, 'navigation_request', None)
                    if navigation == 'new_study':
                        self._choose_another_study('create')
                    elif navigation == 'diagnostics':
                        guidance = initial.get('recovery_guidance') or {}
                        self._recovery_diagnostic_context = (self.state.study_id,
                            self.state.jobs[-1].id if self.state.jobs else None, guidance)
                        self._render_artifacts(self.state)
                        self._set_auxiliary_dock_visible(self.logs_dock, QtCore.Qt.DockWidgetArea.BottomDockWidgetArea, True)
                        self._set_auxiliary_dock_visible(self.reports_dock, QtCore.Qt.DockWidgetArea.BottomDockWidgetArea, True)
                    return
                choices, preview_sha256, rationale = dialog.approved_change()
                self.host_controller.prepare_receptor_changes(choices, preview_sha256, rationale, revision)
            except Exception as exc:
                QtWidgets.QMessageBox.critical(self, 'Receptor-model review stopped', str(exc))
            self.refresh()

        def _offer_failed_preparation_review(self, job_id):
            """Offer an explicit review after a newly observed preparation failure."""
            state = self.state
            if (state.active_job or state.pending_decisions or not state.jobs
                    or state.jobs[-1].id != job_id or state.jobs[-1].status.value != 'failed'
                    or not self.host_controller.available):
                return
            try:
                preview = self.host_controller.preview_receptor_changes(
                    {'exclusions': [], 'alternate_locations': []}, state.revision)
            except Exception:
                return  # The retained error and manual review button remain available.
            guidance = preview.get('recovery_guidance') or {}
            if guidance.get('diagnosis_code') not in {
                    'repair_geometry',
                    'unsupported_element', 'unsupported_charge_assignment', 'linked_components',
                    'cofactor_template', 'modified_residue', 'component_template',
                    'residue_template', 'nucleic_acid_template', 'connectivity_construction',
                    'valence_validation', 'missing_component_definitions'}:
                return
            if guidance.get('affected_residues'):
                # Open the checkbox review directly; avoid a redundant warning
                # dialog before the user can actually make a choice.
                self.review_receptor_changes(preview)
                return
            box = QtWidgets.QMessageBox(self)
            box.setWindowTitle('Receptor preparation needs review')
            box.setIcon(QtWidgets.QMessageBox.Icon.Warning)
            affected = guidance.get('affected_components') or []
            findings = guidance.get('summary') or 'Some components could not be prepared.'
            if affected:
                findings += '\n\nReported items:\n' + '\n'.join('• ' + item for item in affected)
            original_error = _failure_summary(state, state.jobs[-1])
            if (guidance.get('diagnosis_code') == 'unsupported_charge_assignment'
                    and 'Receptor preparation failure category:' in original_error):
                findings += '\n\nInitial preparation tool: ' + original_error
            box.setText('Receptor preparation did not complete.\n\n' + findings)
            scoring_note = ''
            if guidance.get('diagnosis_code') == 'unsupported_charge_assignment':
                scoring_note = ('Standard Vina scoring does not use the supplied partial charges; '
                    'AutoDock-GPU uses AD4 scoring, which does. An option to continue with the '
                    'retained receptor for Vina has not yet been enabled.\n\n')
            box.setInformativeText(scoring_note + 'Would you like to review the affected components and possible removals? '
                'Nothing will be removed unless you explicitly select and approve it. '
                'If a removed component falls inside a docking box, it will be flagged during box review.')
            box.setDetailedText(guidance.get('details') or '')
            review = box.addButton('Review components…', QtWidgets.QMessageBox.ButtonRole.AcceptRole)
            box.addButton('Not now', QtWidgets.QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is review and self.state.revision == state.revision:
                self.review_receptor_changes()

        def cancel_active_job(self) -> None:
            if not self.host_controller.available:
                return
            try:
                self.host_controller.cancel_active_job(
                    self.state.revision,
                    self.state.active_job.id if self.state.active_job else None,
                )
            except Exception as exc:
                QtWidgets.QMessageBox.critical(self, "Cancellation could not be requested", str(exc))
            self.refresh()

        def _start_reviewed_control_async(self, *, retry=False):
            if not self.host_controller.available or getattr(self, '_starting_control', False):
                return
            from .ligand_library_panel import LibraryReadTask
            revision = self.state.revision
            task = LibraryReadTask()
            self._control_start_task = task
            self._starting_control = True
            self.finalize_button.setEnabled(False)
            self.retry_site_button.setEnabled(False)
            self.protocol_finalization_panel.change_sites_button.setEnabled(False)
            self.change_sites_review_button.setEnabled(False)
            self.feedback_heading.setText('Restarting known-ligand control' if retry else 'Starting known-ligand control')
            self.feedback_text.setText('Checking the approved site and recording the control job…')
            self.finalization_status.setText('Starting control · checking and saving the reviewed inputs…')
            self.statusBar().showMessage('Starting known-ligand control; please wait…')
            def finished(_result, error):
                self._starting_control = False
                self._control_start_task = None
                task.deleteLater()
                if self.statusBar().currentMessage() == 'Starting known-ligand control; please wait…':
                    self.statusBar().clearMessage()
                self.refresh()
                if error:
                    QtWidgets.QMessageBox.warning(self, 'Control start needs attention',
                        error + '\n\nCheck the study status before trying again.')
            task.finished.connect(finished)
            task.start(lambda: self.host_controller.start_control_validation({'retry': True} if retry else {}, revision))

        def start_protocol_finalization(self) -> None:
            if not self.host_controller.available or getattr(self, '_starting_protocol', False):
                return
            if self.protocol_finalization_panel._control_mode:
                self._start_reviewed_control_async()
                return
            output = self.final_output_directory.text().strip()
            if not output:
                QtWidgets.QMessageBox.warning(
                    self, "Output directory required",
                    "Choose where the final report and portable protocol should be written.",
                )
                return
            if not self.exploratory_approval.isChecked():
                QtWidgets.QMessageBox.warning(
                    self, "Explicit approval required",
                    "Reusable exploratory protocol creation requires explicit approval.",
                )
                return
            payload = {
                "output_directory": output,
                "engine": self.protocol_engine.currentData(),
                "ph": self.protocol_ph.value(),
                "conformers": self.protocol_conformers.value(),
                "seed_count": self.protocol_seeds.value(),
                "base_seed": self.protocol_base_seed.value(),
                "exhaustiveness": self.protocol_exhaustiveness.value(),
                "num_modes": self.protocol_modes.value(),
                "energy_range": self.protocol_energy_range.value(),
                "exploratory_use_approved": True,
            }
            if self.protocol_engine.currentData()=='adgpu':
                payload.update(ad4_runs=self.protocol_ad4_runs.value(),ad4_heuristic_cap=self.protocol_ad4_heuristic_cap.value())
            from .ligand_library_panel import LibraryReadTask
            revision = self.state.revision
            task = LibraryReadTask()
            self._protocol_start_task = task
            self._starting_protocol = True
            self.finalize_button.setEnabled(False)
            self.feedback_heading.setText('Starting protocol creation')
            self.feedback_text.setText('Checking and recording the selected settings…')
            self.finalization_status.setText('Starting protocol creation · please wait…')
            self.statusBar().showMessage('Starting protocol creation; please wait…')
            def finished(_result, error):
                self._starting_protocol = False
                self._protocol_start_task = None
                task.deleteLater()
                self.refresh()
                if error:
                    QtWidgets.QMessageBox.warning(self, 'Protocol creation needs attention',
                        error + '\n\nCheck the study status before trying again.')
            task.finished.connect(finished)
            task.start(lambda: self.host_controller.start_finalization(payload, revision))

        def _start_protocol_retry_async(self):
            if not self.host_controller.available or getattr(self, '_starting_protocol', False):
                return
            from .ligand_library_panel import LibraryReadTask
            revision = self.state.revision
            task = LibraryReadTask()
            self._protocol_start_task = task
            self._starting_protocol = True
            self.retry_site_button.setEnabled(False)
            self.finalize_button.setEnabled(False)
            self.feedback_heading.setText('Restarting protocol creation')
            self.feedback_text.setText('Recording a new attempt with the retained settings…')
            def finished(_result, error):
                self._starting_protocol = False
                self._protocol_start_task = None
                task.deleteLater()
                self.refresh()
                if error:
                    QtWidgets.QMessageBox.warning(self, 'Protocol restart needs attention',
                        error + '\n\nCheck the study status before trying again.')
            task.finished.connect(finished)
            task.start(lambda: self.host_controller.retry_recorded_stage(revision))

        def _continue_after_control(self):
            self.workflow_navigation.setCurrentRow(4)
            self._update_workflow_progress(self.state)

        def open_final_report(self, quality=None) -> None:
            if validated_control_scope(self.state.workflow_data):
                control_report = self._control_report_path()
                if control_report is not None:
                    self._open_or_export_report(control_report, quality)
                    return
            report = next((
                artifact for artifact in self.state.artifacts
                if artifact.kind == "final_report" and Path(artifact.path).is_file()
            ), None)
            if report is None:
                report = next((artifact for artifact in self.state.artifacts
                               if artifact.kind == "control_report" and Path(artifact.path).is_file()), None)
            if report:
                self._open_or_export_report(Path(report.path), quality)

        def open_bundle_location(self) -> None:
            bundle = next((
                artifact for artifact in self.state.artifacts
                if artifact.kind == "protocol_bundle" and Path(artifact.path).is_file()
            ), None)
            if bundle:
                self._open_path(Path(bundle.path).parent)

        def _clear_screening_library(self, *_args):
            self._ligand_read_generation += 1
            self._restoring_screening_library = False
            self.screening_setup_panel.library_panel.clear()
            if Path(self.screen_ligands.text().strip()).suffix.lower() in {'.csv', '.tsv', '.xlsx'}:
                self.screening_setup_panel.library_panel.summary.setText(
                    'SMILES table: click Read/select compounds, then review and approve its columns.')

        def _remember_screening_library(self):
            if getattr(self, '_restoring_screening_library', False):
                return
            panel = self.screening_setup_panel.library_panel
            selection = panel.selection()
            if selection is None:
                return
            record = {'source': self.screen_ligands.text().strip(), 'selection': selection}
            self.settings.setValue(self._form_settings_group() + '/screen/library_selection', json.dumps(record))
            self.settings.setValue(self._form_settings_group() + '/screen/ligands', record['source'])
            self.settings.sync()

        def _restore_screening_library_if_needed(self):
            if getattr(self, '_library_restore_attempted', True) or not self.host_controller.available:
                return
            try:
                record = json.loads(self.settings.value(self._form_settings_group() + '/screen/library_selection', '{}', type=str))
            except (ValueError, TypeError):
                record = {}
            source = self.screen_ligands.text().strip()
            if not isinstance(record.get('selection'), dict):
                record = self._retained_screening_library(source) or {}
                if not source and record.get('source'):
                    source = record['source']
                    self.screen_ligands.setText(source)
            recorded_source = record.get('source')
            if (not source or not recorded_source or
                    Path(source).expanduser().resolve() != Path(recorded_source).expanduser().resolve() or
                    not isinstance(record.get('selection'), dict)):
                return
            self._library_restore_attempted = True
            if not Path(source).exists():
                self.screening_status.setText('The previously loaded compound library is unavailable. Restore or select the source file to review it.')
                return
            selection = record['selection']
            self.read_screening_library(column_mapping=selection.get('column_mapping'), restore_selection=selection)

        def _retained_screening_library(self, source):
            """Recover older runs only when original records can be reverified."""
            from ..services.compound_identity import retained_compound_name
            artifacts = reversed(getattr(self.state, 'artifacts', ()))
            for artifact in artifacts:
                if artifact.kind != 'screening_compound_manifest':
                    continue
                study = Path(artifact.path).parent.parent.parent
                try:
                    data = json.loads((study / 'inputs' / 'compound_library_inventory.json').read_text())
                    rows = data.get('compounds') or []
                    if not rows or any(not row.get('record_id') or not row.get('source_sha256') or not row.get('source') for row in rows):
                        continue
                    sources = {str(Path(row['source']).resolve()) for row in rows}
                    if not source and len(sources) == 1:
                        source = next(iter(sources))
                    source_path = Path(source).expanduser().resolve() if source else None
                    if not source_path or not all(path == str(source_path) or (source_path.is_dir() and Path(path).is_relative_to(source_path)) for path in sources):
                        continue
                    mappings = [row.get('column_mapping') for row in rows if row.get('column_mapping')]
                    if mappings and any(value != mappings[0] for value in mappings):
                        continue
                    names = {row['record_id']: retained_compound_name(study, row['compound_id']) for row in rows}
                    selection = {'record_ids': [row['record_id'] for row in rows],
                                 'name_overrides': names,
                                 '_retained_source_hashes': {row['record_id']: row['source_sha256'] for row in rows}}
                    if mappings:
                        selection['column_mapping'] = mappings[0]
                    return {'source': str(source_path), 'selection': selection}
                except (OSError, ValueError, TypeError, KeyError):
                    continue
            return None

        def _read_library_async(self, operation, callback):
            from .ligand_library_panel import LibraryReadTask
            task = LibraryReadTask()
            self._ligand_read_tasks.add(task)
            generation = self._ligand_read_generation

            def finished(result, error):
                self._ligand_read_tasks.discard(task)
                task.deleteLater()
                if generation == self._ligand_read_generation:
                    callback(result, error)
            task.finished.connect(finished)
            task.start(operation)

        def read_screening_library(self, column_mapping=None, sheet=None, *, restore_selection=None):
            if not self.host_controller.available:
                return
            self._library_restore_attempted = True
            panel = self.screening_setup_panel.library_panel
            source = self.screen_ligands.text().strip()
            if restore_selection is None and panel.library is not None:
                restore_selection = panel.selection()
            self._restoring_screening_library = True
            self._ligand_read_generation += 1
            panel.clear()
            panel.loading = True
            panel.read_button.setEnabled(False)
            panel.summary.setText("Reading compound records locally… This does not start docking.")
            self._update_screening_controls()

            def loaded(library, error):
                nonlocal restore_selection
                self._restoring_screening_library = False
                panel.loading = False
                panel.read_button.setEnabled(True)
                if error:
                    panel.read_error = error
                    panel.summary.setText(f"Library could not be read: {error}")
                    self._update_screening_controls()
                    return
                if restore_selection and restore_selection.get('_retained_source_hashes'):
                    hashes = restore_selection['_retained_source_hashes']
                    actual = {row.get('record_id'): row.get('source_sha256') for row in library.get('records', [])}
                    if all(actual.get(identity) == digest for identity, digest in hashes.items()):
                        restore_selection = {key: value for key, value in restore_selection.items() if key != '_retained_source_hashes'}
                        restore_selection['fingerprint'] = library.get('fingerprint')
                panel.set_library(library, restore_selection=restore_selection)
                if restore_selection and library.get('fingerprint') != restore_selection.get('fingerprint'):
                    self.screening_status.setText('The compound library changed since it was last reviewed. Review and select its records again.')
                    return
                self.screening_status.setText('Review the suggested columns and click Use these columns. This does not start docking.'
                    if not library.get('mapping_approved', True) else
                    "Choose compounds using the Dock checkboxes, then preview the selected workload.")
            options = {}
            if column_mapping is not None:
                options['column_mapping'] = column_mapping
            if sheet is not None:
                options['sheet'] = sheet
            self._read_library_async(lambda: self.host_controller.inspect_ligand_library(source, **options), loaded)

        def preview_library_record(self, identifier):
            panel = self.screening_setup_panel.library_panel
            library = panel.library
            if not library or not self.host_controller.available:
                return
            panel._pixmap = None
            panel.preview.clear()
            panel.preview.setText("Rendering compound structure…")

            def rendered(result, error):
                if panel.current_record_id() != identifier:
                    return
                if error:
                    panel.preview.setText(error)
                    return
                try:
                    panel.set_preview(result)
                except ValueError as exc:
                    panel.preview.setText(str(exc))
            self._read_library_async(lambda: self.host_controller.ligand_record_preview(
                library['source'], library['fingerprint'], identifier,
                **({'column_mapping': library['column_mapping']} if 'column_mapping' in library else {})), rendered)

        def _dock_more_compounds(self):
            previous = self.screen_output.text().strip() or str(self.state.workflow_data.get('latest_screening_output') or '')
            if previous:
                path = Path(previous).expanduser()
                if path.exists():
                    index = 2
                    while path.with_name(f'{path.name}_{index}').exists():
                        index += 1
                    self.screen_output.setText(str(path.with_name(f'{path.name}_{index}')))
            self._screening_plan = None
            for row in range(self.workflow_navigation.count()):
                item = self.workflow_navigation.item(row)
                if item.data(QtCore.Qt.ItemDataRole.UserRole) == 'locked_protocol_screening_dock':
                    self.workflow_navigation.setCurrentRow(row)
                    break
            self.screening_status.setText('Select the same compounds or choose different ones, then preview the workload. This run uses a separate output folder and preserves earlier runs.')
            output = self.screen_output.text().strip()
            notice = self.screening_setup_panel.another_run_notice
            notice.setText('New run ready. Select compounds below, then choose Preview workload and Dock selected compounds.\nOutput folder: ' + output if output else 'Select an output folder for the new run below, then select compounds and preview the workload.')
            notice.show()
            self._update_screening_controls()

        def _toggle_2d_interactions(self, visible):
            if self.viewer_widget is None:
                return
            if not visible:
                self.results_controller.clear()
                self._cluster_interaction_pending = False
                self.linked_pose_panel.hide()
                return
            if self.pose_review_mode.currentData() == 'all_poses':
                self._expanded_pose_selection_changed()
                selected = self.pose_results.selectionModel().selectedRows()
            else:
                self._cluster_comparison_selected()
                selected = self.cluster_comparison.selectionModel().selectedRows()
            if len(selected) <= 1:
                self.linked_pose_panel.show()

        def _set_auto_plip_enabled(self, enabled):
            self._auto_plip_enabled = bool(enabled)
            checkbox = getattr(self, 'auto_plip_main', None)
            if checkbox is not None and checkbox.isChecked() != bool(enabled):
                checkbox.setChecked(bool(enabled))
            detached = getattr(getattr(self, '_detached_structure_window', None), 'study_panel', None)
            other = getattr(detached, 'auto_plip', None)
            if other is not None and other.isChecked() != bool(enabled):
                other.setChecked(bool(enabled))

        def _calculate_selected_plip_main(self):
            table = self.pose_results if self.pose_review_mode.currentData() == 'all_poses' else self.cluster_comparison
            if len(table.selectionModel().selectedRows()) != 1:
                self.statusBar().showMessage('Select one pose or cluster to calculate PLIP.', 8000)
                return
            self._force_plip_for_selection = True
            self.statusBar().showMessage('Preparing PLIP for the selected pose…')
            try:
                if table is self.pose_results:
                    self._expanded_pose_selection_changed()
                else:
                    self._cluster_comparison_selected()
            finally:
                self._force_plip_for_selection = False

        def _toggle_cluster_plip_batch(self):
            batch = getattr(self, '_cluster_plip_batch', None)
            if batch is not None:
                batch['stopped'] = True
                self.batch_plip_main.setEnabled(False)
                self.batch_plip_status.setText('Stopping after the current PLIP calculation…')
                return
            compound = self._selected_screening_compound()
            if compound is None or not self.host_controller.available:
                self.batch_plip_status.setText('Select a compound and connect the application host first.')
                self.batch_plip_status.show()
                return
            poses = self.results_model.poses(compound)
            representatives = {}
            for root, pose in poses:
                key = (Path(root), pose.cluster_id)
                if key not in representatives or (
                    (pose.energy_kcal_per_mol if pose.energy_kcal_per_mol is not None else float('inf'), pose.pose_id)
                    < (representatives[key].energy_kcal_per_mol
                       if representatives[key].energy_kcal_per_mol is not None else float('inf'), representatives[key].pose_id)
                ):
                    representatives[key] = pose
            if not representatives:
                self.batch_plip_status.setText('No cluster representatives are available for this compound.')
                self.batch_plip_status.show()
                return
            energy_representatives = representatives.copy()
            rows = self.results_model.cluster_comparison(compound)
            if any('gnina_pose_id' in row for row in rows):
                wanted = set()
                for row in rows:
                    root, cluster = Path(row['analysis']), int(row['cluster_id'])
                    representative = energy_representatives.get((root, cluster))
                    pose_id = row.get('gnina_pose_id') or (representative.pose_id if representative else None)
                    wanted.add((root, pose_id))
                representatives = {(Path(root), pose.cluster_id): pose for root, pose in poses
                                   if (Path(root), pose.pose_id) in wanted}
            saved = {(Path(item.analysis_root), int(item.cluster_id), item.pose_id)
                     for item in self.results_model.cluster_interactions(self.state, compound)
                     if str(item.cluster_id).isdigit() and item.diagram.is_file()}
            queue = [(root, pose.pose_id, cluster) for (root, cluster), pose in representatives.items()
                     if (root, cluster, pose.pose_id) not in saved
                     and not ((root, cluster, None) in saved
                              and energy_representatives[(root, cluster)].pose_id == pose.pose_id)]
            self._cluster_plip_batch = {'queue': queue, 'total': len(representatives),
                                        'done': len(representatives) - len(queue), 'failed': 0,
                                        'job': None, 'current': None, 'starting': False, 'stopped': False}
            self.batch_plip_main.setText('Stop cluster PLIP queue')
            self.batch_plip_status.setToolTip('')
            self.batch_plip_status.show()
            self.batch_plip_progress.setRange(0, len(representatives))
            self.batch_plip_progress.show()
            self._advance_cluster_plip_batch()

        def _advance_cluster_plip_batch(self):
            batch = getattr(self, '_cluster_plip_batch', None)
            if batch is None or batch['starting']:
                return
            if not self.host_controller.available:
                self._show_cluster_plip_progress(batch)
                self.batch_plip_status.setText(self.batch_plip_status.text() + ' · host disconnected; waiting to reconnect')
                if batch['stopped']:
                    self.batch_plip_status.setText(self.batch_plip_status.text() + ' · queue stopped; current calculation status unknown')
                    self._cluster_plip_batch = None
                    self.batch_plip_main.setText('Calculate PLIP for all clusters')
                    self.batch_plip_main.setEnabled(True)
                    return
                QtCore.QTimer.singleShot(2000, self._advance_cluster_plip_batch)
                return
            if batch['job']:
                job = next((item for item in self.state.jobs if item.id == batch['job']), None)
                if job is None or job.status.value in {'running', 'queued'}:
                    self._show_cluster_plip_progress(batch, 'Calculating')
                    QtCore.QTimer.singleShot(1000, self._advance_cluster_plip_batch)
                    return
                batch['done'] += 1
                if job.status.value != 'completed':
                    batch['failed'] += 1
                batch['job'] = None
                batch['current'] = None
            self._show_cluster_plip_progress(batch)
            if batch['stopped'] or not batch['queue']:
                self.batch_plip_status.setText(self.batch_plip_status.text() + (' · stopped' if batch['stopped'] else ' · finished'))
                self._cluster_plip_batch = None
                self.batch_plip_main.setText('Calculate PLIP for all clusters')
                self.batch_plip_main.setEnabled(True)
                return
            if self.state.active_job:
                self.batch_plip_status.setText(self.batch_plip_status.text() + ' · waiting for the active calculation')
                QtCore.QTimer.singleShot(1000, self._advance_cluster_plip_batch)
                return
            root, pose_id, cluster = batch['queue'].pop(0)
            from .ligand_library_panel import LibraryReadTask
            task = LibraryReadTask()
            self._ligand_read_tasks.add(task)
            batch['starting'] = True
            batch['current'] = (root, pose_id, cluster)
            self._show_cluster_plip_progress(batch, 'Starting')
            revision = self.state.revision
            def started(response, error):
                self._ligand_read_tasks.discard(task)
                task.deleteLater()
                batch['starting'] = False
                result = response.get('result', {}) if isinstance(response, dict) else {}
                if error:
                    detail = str(error).lower()
                    if ('not connected' in detail or 'disconnected' in detail
                            or 'active stage' in detail or 'already running' in detail or 'finishing' in detail
                            or ('revision' in detail and 'changed' in detail)):
                        batch['queue'].insert(0, (root, pose_id, cluster))
                        batch['current'] = None
                    else:
                        batch['failed'] += 1
                        batch['done'] += 1
                        self.batch_plip_status.setToolTip(str(error))
                elif result.get('cached'):
                    batch['done'] += 1
                    batch['current'] = None
                elif result.get('job_id'):
                    batch['job'] = result['job_id']
                else:
                    batch['failed'] += 1
                    batch['done'] += 1
                QtCore.QTimer.singleShot(1000, self._advance_cluster_plip_batch)
            task.finished.connect(started)
            task.start(lambda: self.host_controller.start_pose_interaction(root, pose_id, revision))

        def _show_cluster_plip_progress(self, batch, action=None):
            remaining = batch['total'] - batch['done']
            text = f"Cluster PLIP: {batch['done']} of {batch['total']} processed · {remaining} remaining · {batch['failed']} failed"
            if action and batch.get('current'):
                _root, pose_id, cluster = batch['current']
                text += f' · {action} cluster {cluster} (pose {pose_id})'
            self.batch_plip_status.setText(text)
            self.batch_plip_progress.setValue(batch['done'])

        def _invalidate_screening_plan(self, *_args) -> None:
            if self._screening_plan:
                self.screening_status.setText("Inputs changed. Preview the workload again.")
            self._screening_plan = None
            self._update_screening_controls()

        def _update_screening_controls(self, *_args) -> None:
            if not hasattr(self, "start_screening_button"):
                return
            plan = self._screening_plan or {}
            requires_exploratory = bool(plan.get('exploratory_authorization_required', False))
            self.screen_exploratory_approval.setVisible(requires_exploratory)
            self.screening_setup_panel.inline_explanations['approval'].setVisible(requires_exploratory)
            authorization_ready = (
                not plan.get("exploratory_authorization_required")
                or self.screen_exploratory_approval.isChecked()
            )
            active = getattr(self, "state", None) and self.state.active_job
            ranking = self.screening_setup_panel.pose_ranking
            can_rescore = bool(plan.get("gnina_available") and self.screen_analysis.currentData() != "none")
            can_combine = can_rescore and plan.get("boltz_available", False)
            ranking.model().item(ranking.findData("gnina")).setEnabled(can_rescore)
            ranking.model().item(ranking.findData("consensus")).setEnabled(can_combine)
            if plan:
                preferred = self.screening_setup_panel.preferred_pose_ranking
                index = ranking.findData(preferred)
                if not ranking.model().item(index).isEnabled():
                    index = ranking.findData("gnina" if can_rescore else "engine")
                ranking.setCurrentIndex(index)
            ranking.setEnabled(can_rescore and not active)
            affinity = self.screening_setup_panel.predict_boltz_affinity
            affinity_available = plan.get("boltz_affinity_available", False)
            affinity.setEnabled(can_combine and affinity_available and not active)
            affinity.setToolTip("Runs an extra local model to estimate IC50 for the predicted complex."
                                if affinity_available else "Requires the local Boltz-2 affinity checkpoint.")
            self.screening_setup_panel.another_run_button.setVisible(bool(
                getattr(self, 'state', None) and self.state.workflow_data.get('latest_screening_output')))
            self.screening_setup_panel.another_run_button.setEnabled(not bool(active))
            if hasattr(self, 'dock_more_button'):
                self.dock_more_button.setEnabled(not bool(active))
            library_panel = self.screening_setup_panel.library_panel
            self.start_screening_button.setText("Dock selected compounds" if library_panel.library is not None
                                                else "Run locked-protocol screening")
            library_ready = not library_panel.loading and not library_panel.read_error
            if Path(self.screen_ligands.text().strip()).suffix.lower() in {'.csv', '.tsv', '.xlsx'} and library_panel.library is None:
                library_ready = False
            if library_panel.library is not None:
                library_ready = library_ready and bool(library_panel.selection()['record_ids'])
            self.start_screening_button.setEnabled(bool(plan and authorization_ready and not active and not getattr(self, '_starting_screening', False)
                                                       and library_ready and self.host_controller.available))
            self.preview_screening_button.setEnabled(bool(
                self.host_controller.available and not active and library_ready
                and self.screen_ligands.text().strip() and self.screen_output.text().strip()
                and any(item.kind == 'protocol_bundle' and Path(item.path).is_file()
                        for item in self.state.artifacts)))
            if (not active and getattr(self, "_workflow_target", None) == "locked_protocol_screening_dock"
                    and self._workflow_phase in {("control_review", 3), ("screening", 4)}):
                self._update_workflow_progress(self.state)

        def preview_screening(self) -> None:
            if not self.host_controller.available:
                return
            library_panel = self.screening_setup_panel.library_panel
            if (library_panel.loading or library_panel.read_error
                    or (library_panel.library and not library_panel.library.get('mapping_approved', True))):
                self.screening_status.setText("Finish reading a valid ligand library before previewing the workload.")
                return
            try:
                self._screening_plan = self.host_controller.screening_plan(
                    self.screen_ligands.text().strip(),
                    **({"ligand_selection": self.screening_setup_panel.library_panel.selection()}
                       if self.screening_setup_panel.library_panel.library is not None else {}),
                )
            except Exception as exc:
                self._screening_plan = None
                QtWidgets.QMessageBox.critical(self, "Screening inputs were rejected", str(exc))
                self._update_screening_controls()
                return
            plan = self._screening_plan
            self.screening_setup_panel.set_engine(plan['engine'])
            next_step = (
                "Review the workload and approve exploratory use before starting."
                if plan["exploratory_authorization_required"] else
                "Review the workload, then run screening when ready."
            )
            self.screening_status.setText(
                f"Estimated workload: {plan['total_docking_jobs']} sequential docking searches per chemical state "
                f"({plan['compound_count']} compound(s) × up to {plan['conformers_per_compound']} starting shapes "
                f"× {plan['independent_seed_count']} repeat searches × {plan['docking_site_count']} regions). "
                "The actual count depends on the prepared chemical states and shapes. "
                "Docking has not started. " + next_step
            )
            self.screen_exploratory_approval.setVisible(
                bool(plan["exploratory_authorization_required"])
            )
            self.screening_setup_panel.inline_explanations['approval'].setVisible(
                bool(plan["exploratory_authorization_required"])
            )
            self._update_screening_controls()

        def start_screening(self) -> None:
            if getattr(self.session, "reference_dock_process", None) is not None:
                self.statusBar().showMessage("Wait for the reference ligand comparison before starting another docking run.")
                return
            if not self.host_controller.available or not self._screening_plan or getattr(self, '_starting_screening', False):
                return
            payload = {
                "ligand_source": self.screen_ligands.text().strip(),
                "output_directory": self.screen_output.text().strip(),
                "analysis": self.screen_analysis.currentData(),
                "representatives": self.screen_representatives.value(),
                "cluster_rmsd": self.screen_cluster_rmsd.value(),
                "stop_on_error": self.screen_stop_on_error.isChecked(),
                "exploratory_use_approved": self.screen_exploratory_approval.isChecked(),
            }
            cpu = self.screening_setup_panel.cpu_override()
            if cpu is not None:
                payload['cpu'] = cpu
            ranking = self.screening_setup_panel.pose_ranking
            requested_ranking = ranking.currentData() if ranking.isEnabled() else "engine"
            payload["pose_ranking"] = requested_ranking
            affinity = self.screening_setup_panel.predict_boltz_affinity
            if requested_ranking == "consensus" and affinity.isEnabled() and affinity.isChecked():
                payload["boltz_affinity"] = True
            selection = self.screening_setup_panel.library_panel.selection()
            if selection is not None:
                payload["ligand_selection"] = selection
            self.feedback_heading.setText('STARTING — Screening selected compounds')
            self.feedback_text.setText('Validating the selected compounds and locked protocol before launch…')
            self.screening_status.setText('Screening requested — checking inputs, then preparing ligand states and conformers…')
            self.running_indicator.show()
            self.running_elapsed.setText('Screening requested — please wait')
            self.running_elapsed.show()
            self.start_screening_button.setEnabled(False)
            self._stage_submission_in_progress = True
            self._starting_screening = True
            from .ligand_library_panel import LibraryReadTask
            task = LibraryReadTask()
            self._screening_start_task = task
            revision = self.state.revision
            def finished(_result, error):
                self._stage_submission_in_progress = False
                self._starting_screening = False
                self._screening_start_task = None
                task.deleteLater()
                if not error:
                    self._screening_plan = None
                self.refresh()
                if error:
                    self.screening_status.setText(f'Screening could not start: {error}')
                    QtWidgets.QMessageBox.warning(self, 'Screening could not start',
                        error + '\n\nCheck the study status before trying again.')
            task.finished.connect(finished)
            task.start(lambda: self.host_controller.start_screening(payload, revision))

        def _start_screening_retry_async(self):
            if getattr(self.session, "reference_dock_process", None) is not None:
                self.statusBar().showMessage("Wait for the reference ligand comparison before restarting docking.")
                return
            if not self.host_controller.available or getattr(self, '_starting_screening', False):
                return
            from .ligand_library_panel import LibraryReadTask
            task = LibraryReadTask()
            self._screening_start_task = task
            self._starting_screening = True
            revision = self.state.revision
            self.retry_site_button.setEnabled(False)
            self.feedback_heading.setText('Restarting screening')
            self.feedback_text.setText('Recording a new attempt with the retained settings…')
            def finished(_result, error):
                self._starting_screening = False
                self._screening_start_task = None
                task.deleteLater()
                self.refresh()
                if error:
                    QtWidgets.QMessageBox.warning(self, 'Screening restart needs attention',
                        error + '\n\nCheck the study status before trying again.')
            task.finished.connect(finished)
            task.start(lambda: self.host_controller.retry_recorded_stage(revision))

        def _open_visual_scene(self, scene: Path) -> None:
            self.receptor_surface_control.reset()
            self._close_interaction_review()
            self._evidence_2d_record = None
            self._evidence_2d_view = None
            self._linked_pose_active = False
            self._linked_result_site = None
            self._clear_inline_contacts()
            if self.viewer_widget is not None:
                if getattr(self, 'cluster_contact_controls', None) is not None:
                    self.cluster_contact_controls.hide()
                self.linked_pose_panel.clear_pose("Select a docked pose to view linked 2D interactions.")
                self.linked_pose_panel.hide()
            self._selected_structure_scene = Path(scene)
            self.open_visual_review(resync_pose=False)

        def open_visual_review(self, _checked=False, *, resync_pose=True) -> None:
            if not self.viewer_coordinator:
                return
            reconnecting = getattr(self.viewer_coordinator, "status", None) == "failed"
            self.session.set_viewer_state(
                connected=False, lifecycle="connecting",
                detail=(
                    "Connecting to the local PyMOL companion…"
                    if self._uses_companion_viewer()
                    else "Loading the embedded PyMOL scene…"
                ),
            )
            QtWidgets.QApplication.processEvents()
            try:
                scene = getattr(self, "_selected_structure_scene", None)
                if scene is None:
                    raise ValueError("Select a retained 3D PyMOL scene first")
                if hasattr(self.viewer_coordinator, "set_context"):
                    self.viewer_coordinator.set_context(self.state)
                if reconnecting and hasattr(self.viewer_coordinator, "reconnect"):
                    self.viewer_coordinator.reconnect(self.state)
                self.viewer_coordinator.open_scene(scene)
            except Exception as exc:
                self._viewer_failed(exc)
                QtWidgets.QMessageBox.critical(self, "PyMOL review unavailable", str(exc))
                return
            backend = getattr(self.viewer_coordinator, "backend_name", "PyMOL viewer")
            self.viewer_status.setText(
                f"{backend} connected — visual changes do not imply approval"
            )
            if self.viewer_coordinator.report_view_available:
                self.viewer_status.setText(
                    f"{backend} matches {self.viewer_coordinator.report_view_name} — "
                    "exploration does not imply approval"
                )
            self.reset_view_button.setEnabled(self.viewer_coordinator.report_view_available)
            self.session.set_viewer_state(
                connected=True,
                report_view_available=bool(getattr(self.viewer_coordinator, "report_view_available", False)),
                detail=self.viewer_status.text(),
                lifecycle="connected",
            )
            self._show_embedded_viewer()
            if resync_pose:
                self._resync_current_pose_if_available()

        def stop_pdb_evidence_search(self):
            try:
                self.host_controller.stop_pdb_evidence_search()
                self.stop_pdb_search_button.setEnabled(False)
                self.feedback_text.setText('Stopping after the current structure; preparing the evidence collected so far…')
            except Exception as exc:
                self.feedback_text.setText(f'Could not stop the PDB search: {exc}')

        def _viewer_failed(self, exc: Exception) -> None:
            backend = getattr(self.viewer_coordinator, "backend_name", "PyMOL viewer")
            detail = f"{backend} failed: {exc}"
            self.viewer_status.setText(detail)
            self.session.set_viewer_state(
                connected=False, report_view_available=False, detail=detail,
                lifecycle="failed", error=str(exc),
            )

        def _resync_current_pose_if_available(self) -> bool:
            selection = self.session.selection
            if selection.pose_id is None or not selection.analysis_root:
                return False
            pose = (
                Path(selection.analysis_root) / "pose_interactions"
                / f"pose_{selection.pose_id:04d}" / "pose.sdf"
            )
            if not pose.is_file():
                return False
            return self._sync_pose_if_connected(
                Path(selection.analysis_root), selection.pose_id,
            )

        def reset_report_view(self) -> None:
            if not self.viewer_coordinator:
                return
            try:
                self.viewer_coordinator.reset_report_view()
                self._show_removed_residue_locations()
            except Exception as exc:
                self._viewer_failed(exc)
                QtWidgets.QMessageBox.critical(self, "Report view could not be restored", str(exc))
                return
            self.viewer_status.setText("Restored the exact retained report view")
            self.session.set_viewer_state(
                connected=True, report_view_available=True,
                detail=self.viewer_status.text(),
                lifecycle="connected",
            )

        def show_decision_synopsis(self) -> None:
            pending = self.state.pending_decisions
            if not pending:
                return
            decision = pending[0]
            candidates = self.state.workflow_data.get("pocket_candidates", [])
            selected_values = ()
            if decision.kind == "select_pockets":
                selected_values = tuple(self._selected_candidate_ids())
            evidence = {"candidates": candidates} if candidates else {}
            deposited = decision.payload.get("deposited_mmcif_evidence")
            if deposited:
                evidence["deposited_mmcif_evidence"] = deposited
            dialog = DecisionDialog(
                decision,
                settings=self.settings,
                evidence=evidence,
                selected=selected_values,
                allow_approval=bool(self.host_controller.available),
                parent=self,
            )
            if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return
            try:
                self.host_controller.resolve_decision(
                    decision.id, list(dialog.selected_values()),
                    dialog.rationale.text().strip(), self.state.revision,
                )
            except Exception as exc:
                QtWidgets.QMessageBox.critical(self, "Approval rejected", str(exc))
            self.refresh()

        def show_full_synopsis_report(self) -> None:
            reports = [
                artifact for artifact in self.state.artifacts
                if artifact.kind == "preliminary_report" and Path(artifact.path).is_file()
            ]
            report = next((
                artifact for artifact in reports
                if "preliminary" in Path(artifact.path).name.lower()
                or "pocket" in Path(artifact.path).name.lower()
            ), reports[0] if reports else None)
            if report is None:
                QtWidgets.QMessageBox.warning(
                    self, "Synopsis report unavailable",
                    "The complete pocket-review report has not been generated yet.",
                )
                return
            self._open_path(Path(report.path))

        def _update_hide_pockets(self, hidden):
            self.all_pockets_toggle.setEnabled(not hidden)
            browser = getattr(getattr(self, '_detached_structure_window', None), 'study_panel', None)
            if browser is not None:
                with QtCore.QSignalBlocker(browser.hide_pockets_toggle):
                    browser.hide_pockets_toggle.setChecked(hidden)
            adapter = getattr(self.viewer_coordinator, 'adapter', None)
            self._show_removed_residue_locations()
            update = getattr(adapter, 'set_pockets_hidden', None)
            if callable(update) and self.viewer_coordinator.connected:
                try:
                    update(hidden)
                    if not hidden:
                        self._ensure_pocket_space()
                except (OSError, RuntimeError, ValueError) as exc:
                    self.viewer_status.setText(f'Could not change pocket visibility: {exc}')

        def _show_removed_residue_locations(self, *_args):
            adapter = getattr(self.viewer_coordinator, 'adapter', None)
            show = getattr(adapter, 'show_removed_residue_markers', None)
            markers = []
            connected = callable(show) and self.viewer_coordinator.connected
            focused = (getattr(self, '_workflow_target', None) == 'central'
                       and not self.all_pockets_toggle.isChecked() and not self.hide_pockets_toggle.isChecked()
                       and getattr(self, '_paired_interaction_window', None) is None
                       and not getattr(self, '_linked_pose_active', False))
            if connected and focused:
                candidates = getattr(self, '_rendered_pocket_candidates', [])
                selected = self._selected_candidate_ids()
                if len(selected) == 1:
                    candidate = next((item for item in candidates if str(item['id']) == selected[0]), {})
                    review = (candidate.get('evidence') or {}).get('receptor_model_review') or {}
                    markers = [
                        {'label': f"Removed {residue['residue']} {residue['chain'] or '(blank)'}:{residue['number']}",
                         'position': residue['original_position']}
                        for residue in review.get('residues', [])
                        if residue.get('removed') and residue.get('inside_box')
                        and residue.get('original_position') is not None
                    ]
            self.removed_residue_labels.setVisible(bool(markers))
            browser = getattr(getattr(self, '_detached_structure_window', None), 'study_panel', None)
            detached_labels = getattr(browser, 'removed_residue_labels', None)
            if detached_labels is not None:
                detached_labels.setVisible(bool(markers))
            if not connected or (not markers and not getattr(self, '_removed_residue_locations_shown', False)):
                return
            try:
                show(markers, labels_visible=self.removed_residue_labels.isChecked())
                self._removed_residue_locations_shown = bool(markers)
            except (OSError, RuntimeError, ValueError) as exc:
                self.statusBar().showMessage(f'Could not display removed residue locations: {exc}', 6000)

        def _apply_site_box_visibility(self, *_args):
            self._show_removed_residue_locations()
            adapter = getattr(self.viewer_coordinator, 'adapter', None)
            hide = getattr(adapter, 'set_pockets_hidden', None)
            if self.hide_pockets_toggle.isChecked() and callable(hide) and self.viewer_coordinator.connected:
                try:
                    hide(True)
                except (OSError, RuntimeError, ValueError) as exc:
                    self.viewer_status.setText(f'Could not hide pockets: {exc}')
            browser = getattr(getattr(self, '_detached_structure_window', None), 'study_panel', None)
            if browser is not None:
                browser._update_box_visibility()
                return
            adapter = getattr(self.viewer_coordinator, 'adapter', None)
            update = getattr(adapter, 'set_site_review_visibility', None)
            if not callable(update) or not self.viewer_coordinator.connected:
                return
            try:
                update(has_selection=self.candidates.selectionModel().hasSelection(),
                       show_boxes=self.site_box_toggle.isChecked())
            except (OSError, RuntimeError, ValueError) as exc:
                self.viewer_status.setText(f'Could not change docking-box visibility: {exc}')

        def _restore_unselected_pocket_overview(self, *_args):
            if self.all_pockets_toggle.isChecked() and not self.candidates.selectionModel().hasSelection():
                self._ensure_pocket_space()

        def _update_all_pockets(self, visible):
            if visible:
                try:
                    if not self.viewer_coordinator.connected:
                        self.viewer_coordinator.open(self.state)
                        self._apply_site_box_visibility()
                        self._frame_initial_site_receptor()
                    self._show_embedded_viewer()
                except Exception as exc:
                    self.viewer_status.setText(f'Pocket display could not open: {exc}')
                    return
            elif not self.candidates.selectionModel().hasSelection():
                self._apply_site_box_visibility()
                return
            self._show_removed_residue_locations()
            self._ensure_pocket_space()

        def _focus_single_pocket(self, rows):
            if len(rows) != 1 or not self.all_pockets_toggle.isChecked() or self.hide_pockets_toggle.isChecked():
                return False
            with QtCore.QSignalBlocker(self.all_pockets_toggle):
                self.all_pockets_toggle.setChecked(False)
            return True

        def _candidate_highlight_changed(self, *, clear_empty_overlays=False, initial_overview=False) -> None:
            self._close_interaction_review()
            from ..services.pdb_lookup_status import lookup_status_for_state
            self.pocket_evidence_panel.set_lookup_status(lookup_status_for_state(self.state))
            rows = sorted(self.candidates.selectionModel().selectedRows(), key=lambda row: row.row())
            if not initial_overview:
                self._focus_single_pocket(rows)
            self._update_candidate_review_action()
            if rows or clear_empty_overlays:
                adapter = getattr(self.viewer_coordinator, 'adapter', None)
                clear_overlays = getattr(adapter, 'clear_site_review_overlays', None)
                if callable(clear_overlays):
                    clear_overlays()
                self._linked_pose_active = False
            if not rows:
                self.pocket_score_plot.set_selected(None)
                self.full_pocket_score_plot.set_selected(None)
                self._update_pocket_graph_summary()
                self.pocket_evidence_panel.set_candidate(None)
                self._apply_site_box_visibility()
                if self.all_pockets_toggle.isChecked():
                    self._ensure_pocket_space()
                self.receptor_surface_control.refresh_context()
                self.receptor_surface_control.focus_selection()
                return
            candidates = self._selected_candidates()
            if not candidates:
                return
            candidate = candidates[0]
            if getattr(self, 'cluster_contact_controls', None) is not None:
                self.cluster_contact_controls.hide()
            self.pocket_score_plot.set_selected(candidate['id'])
            self.full_pocket_score_plot.set_selected(candidate['id'])
            self._update_pocket_graph_summary()
            from ..services.preparation_site_issues import candidate_with_model_change_review
            presented = candidate_with_model_change_review(self.state, candidate, include_original_positions=True)
            label = self.pocket_score_plot.display_labels.get(str(candidate['id']))
            self.pocket_evidence_panel.set_candidate(dict(presented, display_label=label))
            if not self.viewer_coordinator:
                return
            if not self.viewer_coordinator.connected:
                self.open_selected_candidate_review()
                return
            try:
                selected_ids = [str(item['id']) for item in candidates]
                if len(selected_ids) > 1:
                    self.viewer_coordinator.show_candidates(self.state, selected_ids)
                else:
                    self.viewer_coordinator.show_candidate(self.state, str(candidate["id"]))
                self._apply_site_box_visibility()
                self._ensure_pocket_space()
                self.receptor_surface_control.refresh_context()
                self.receptor_surface_control.focus_selection()
                self._show_embedded_viewer()
                if len(selected_ids) == 1:
                    self._show_site_representative(candidate)
                    if (candidate.get('evidence') or {}).get('kind') == 'ligand_defined':
                        self._show_selected_site_ligands([candidate])
                else:
                    self._show_selected_site_ligands(candidates)
            except Exception as exc:
                self.viewer_status.setText(f"Candidate display failed: {exc}")

        def _show_selected_site_ligands(self, candidates):
            """Display one retained ligand for each selected ligand-defined site."""
            from ..pocket_metadata import candidate_display_label
            from ..services.molecule_inspection import split_component_observations, ligand_display_role
            records = []
            for candidate in candidates:
                evidence = candidate.get('evidence') or {}
                if evidence.get('kind') != 'ligand_defined':
                    continue
                reference = evidence.get('input_ligand_reference')
                local = evidence.get('input_ligand_evidence') or {}
                related = evidence.get('experimental_ligand_evidence') or {}
                observations, _ = split_component_observations(list(local.get('observations') or []) + list(related.get('observations') or []))
                identity = evidence.get('input_ligand_identity') or {}
                choices = ([(reference, identity.get('resname'))] if reference else []) + [
                    (item.get('aligned_ligand_pdb'), item.get('compound_name') or item.get('ligand_name') or item.get('ligand'))
                    for item in observations if ligand_display_role(item) != 'fragment_screening']
                site_label = self.pocket_score_plot.display_labels.get(str(candidate['id'])) or candidate_display_label(candidate)
                choice = next(((str(Path(value).resolve()),
                                f"{site_label} · {name}" if name and site_label else str(name or site_label))
                               for value, name in choices if value and Path(value).is_file()), None)
                if choice and all(choice[0] != old[0] for old in records):
                    records.append(choice)
            self._selected_ligand_label_records = records
            self.viewer_coordinator.sync_evidence_ligands([path for path, _ in records])

        def _show_site_representative(self, candidate):
            """Select one observation for a site defined by related evidence only."""
            import re
            evidence = candidate.get('evidence') or {}
            group = evidence.get('site_group') or evidence.get('site_group_presentation') or {}
            if (evidence.get('kind') != 'ligand_defined'
                    or evidence.get('source') == 'input_bound_ligand'
                    or any(re.fullmatch(r'P\d+', str(identity)) for identity in group.get('member_ids', []))):
                return
            self.pocket_evidence_panel.select_site_representative()

        def _update_pocket_graph_summary(self):
            shown, total = len(self.pocket_score_plot.points), len(self.pocket_score_plot.all_points)
            visible = {point[0] for point in self.pocket_score_plot.points}
            other_evidence = len(self.pocket_score_plot.experimental_sites - visible)
            selected = self.pocket_score_plot.selected
            top = {point[0] for point in self.pocket_score_plot.all_points[:5]}
            outside_top = bool(selected and selected not in top)
            self.show_selected_site_button.setVisible(outside_top)
            self.show_selected_site_button.setText('Remove selected site' if selected in self.pocket_score_plot.added_site_ids
                                                   else 'Add selected site')
            selected_label = self.pocket_score_plot.display_labels.get(selected, selected)
            selected_note = f' Selected: {selected_label} (in all sites).' if outside_top and selected not in visible else ''
            if other_evidence:
                site_word = 'site has' if other_evidence == 1 else 'sites have'
                self.pocket_graph_summary.setText(
                    f'{other_evidence} other {site_word} possible ligand evidence.' + selected_note)
                self.pocket_graph_summary.setStyleSheet('QLabel {color:#754600; background:#fff1b8; padding:4px;}')
            else:
                if shown == total:
                    summary = '1 site' if total == 1 else f'All {total} sites'
                elif self.pocket_score_plot.added_site_ids:
                    summary = f'{shown} of {total} sites · includes added sites'
                else:
                    summary = f'Top {shown} of {total} sites'
                self.pocket_graph_summary.setText(summary + selected_note)
                self.pocket_graph_summary.setStyleSheet('')

        def _toggle_selected_site_on_graph(self):
            selected = self.pocket_score_plot.selected
            if not selected:
                return
            added = self.pocket_score_plot.added_site_ids
            if selected in added:
                added.remove(selected)
            else:
                added.add(selected)
            self.pocket_score_plot.set_selected(self.pocket_score_plot.selected)
            self._update_pocket_graph_summary()

        def show_full_pocket_graph(self):
            self.full_pocket_graph_dialog.show()
            self.full_pocket_graph_dialog.raise_()
            self.full_pocket_graph_dialog.activateWindow()

        def _center_clicked_candidate(self, item):
            self._center_candidate_row(item.row())

        def _center_candidate_row(self, row):
            if self.candidates.selectionModel().isRowSelected(row):
                candidate = self._candidate_at_row(row)
                if candidate is not None:
                    if self.viewer_coordinator and not self.viewer_coordinator.connected:
                        self.open_selected_candidate_review()
                    self._center_candidate(candidate)

        def _center_candidate(self, candidate):
            from ..pocket_metadata import candidate_pocket_number

            adapter = getattr(self.viewer_coordinator, 'adapter', None)
            if self._focus_single_pocket(self.candidates.selectionModel().selectedRows()):
                self._show_removed_residue_locations()
                self._ensure_pocket_space()
            rank = candidate_pocket_number(candidate)
            animate = self.smooth_site_pan.isChecked()
            center_pocket = getattr(adapter, 'center_pocket', None)
            if rank is not None and callable(center_pocket):
                try:
                    center_pocket(rank, animate=animate)
                    self._site_receptor_framed = True
                    return
                except ValueError:
                    # The recorded region is available before its surface finishes loading.
                    pass
            geometry = (candidate.get('evidence') or {}).get('geometry') or {}
            coordinates = [geometry.get(f'center_{axis}') for axis in 'xyz']
            center_point = getattr(adapter, 'center_review_point', None)
            if callable(center_point) and all(value is not None for value in coordinates):
                try:
                    center_point(coordinates, animate=animate)
                    self._site_receptor_framed = True
                except (OSError, RuntimeError, ValueError) as exc:
                    self.statusBar().showMessage(f'Could not center the selected region: {exc}', 6000)

        def _select_plotted_candidate(self, candidate_id: str) -> None:
            candidate = next((item for item in self.state.workflow_data.get("pocket_candidates", [])
                              if str(item["id"]) == candidate_id), None)
            if candidate is not None:
                self._select_candidate_ids({candidate_id})
                self._candidate_highlight_changed()
                self._center_candidate(candidate)

        def _candidate_id_at_row(self, row):
            item = self.candidates.item(row, 0)
            return item.data(QtCore.Qt.ItemDataRole.UserRole) if item else None

        def _candidate_at_row(self, row):
            identity = self._candidate_id_at_row(row)
            return next((item for item in self.state.workflow_data.get('pocket_candidates', [])
                         if str(item['id']) == identity), None)

        def _selected_candidate_ids(self):
            rows = self.candidates.selectionModel().selectedRows()
            selected = {self._candidate_id_at_row(row.row()) for row in rows}
            return [str(candidate['id']) for candidate in self.state.workflow_data.get('pocket_candidates', [])
                    if str(candidate['id']) in selected]

        def _selected_candidates(self):
            by_id = {str(item['id']): item for item in self.state.workflow_data.get('pocket_candidates', [])}
            return [by_id[identity] for identity in self._selected_candidate_ids() if identity in by_id]

        def _select_candidate_ids(self, identities):
            table = self.candidates
            with QtCore.QSignalBlocker(table):
                table.clearSelection()
                selection = table.selectionModel()
                first = None
                for row in range(table.rowCount()):
                    if self._candidate_id_at_row(row) in identities:
                        index = table.model().index(row, 0)
                        selection.select(index,
                            QtCore.QItemSelectionModel.SelectionFlag.Select | QtCore.QItemSelectionModel.SelectionFlag.Rows)
                        if first is None:
                            first = index
                if first is not None:
                    selection.setCurrentIndex(first, QtCore.QItemSelectionModel.SelectionFlag.NoUpdate)

        def _update_candidate_review_action(self) -> None:
            self._sync_experimental_site_checkbox()
            rows = self.candidates.selectionModel().selectedRows()
            pending = any(decision.kind == 'select_pockets' for decision in self.state.pending_decisions)
            available = bool(self.viewer_coordinator and rows and pending)
            self.candidate_review_button.setEnabled(available)
            combine = len(rows) >= 2 and pending
            self.combine_sites_button.setVisible(combine)
            self.combine_sites_button.setEnabled(combine and self.host_controller.available)
            reference = self._control_reference_pocket() if pending else None
            if reference:
                candidate, ligand = reference
                label = candidate['display_label']
                step = (f'{label} is the highest-ranked predicted pocket that contains deposited {ligand}.'
                        if label.startswith('P') else f'{label} is the box defined by deposited {ligand}.')
                cue = f'{step} Turn on Search boxes to verify, then approve {label} for the control.'
                self.next_required_action.setText(f'Next required action\nScientific decision required. {cue}')
                self.feedback_text.setText(cue)
            # Embedded candidate selection already loads the scene. Keep the
            # explicit launcher only for the companion viewer.
            self.candidate_review_button.setVisible(self.viewer_widget is None)
            if self.viewer_widget is not None:
                self.candidate_review_button.setText(
                    "Review selected region in interactive 3D"
                )
            elif self.viewer_coordinator is not None:
                self.candidate_review_button.setText("Review selected region in PyMOL")
            else:
                self.candidate_review_button.setText("3D review unavailable")

        def combine_selected_sites(self):
            from .site_expansion import SiteExpansionDialog
            if self._site_expansion_dialog is not None:
                self._site_expansion_dialog.raise_()
                self._site_expansion_dialog.activateWindow()
                return
            ids = self._selected_candidate_ids()
            if len(ids) < 2:
                return
            revision = self.state.revision
            adapter = getattr(self.viewer_coordinator, 'adapter', None)

            def show_box(geometry, base_id):
                adapter.show_box([geometry['center_' + a] for a in 'xyz'],
                    [geometry['size_' + a] for a in 'xyz'], color='yellow',
                    source_object_name='candidate_box_' + base_id,
                    redundant_object_names=tuple('candidate_box_' + i for i in ids if i != base_id))

            dialog = SiteExpansionDialog(ids,
                lambda base: self.host_controller.preview_site_expansion(ids, base, revision),
                show_box if adapter is not None and self.viewer_coordinator.connected else None, self)
            self._site_expansion_dialog = dialog

            def apply_box():
                try:
                    self.host_controller.apply_site_expansion(dialog.preview, dialog.rationale.text(), revision)
                except Exception as exc:
                    QtWidgets.QMessageBox.critical(self, 'Site expansion could not be applied', str(exc))

            def finish():
                self._site_expansion_dialog = None
                dialog.deleteLater()
                self.refresh()
                self._candidate_highlight_changed()
            dialog.accepted.connect(apply_box)
            dialog.finished.connect(finish)
            dialog.show()

        def open_selected_candidate_review(self) -> None:
            """Open retained structural evidence without requiring a report figure."""
            candidates = self._selected_candidates()
            if not candidates:
                QtWidgets.QMessageBox.warning(
                    self, "Selection required", "Select a docking-region candidate first.",
                )
                return
            if self.viewer_coordinator is None:
                QtWidgets.QMessageBox.warning(
                    self, "3D review unavailable",
                    "A PyMOL review backend is not configured for this installation.",
                )
                return
            candidate = candidates[0]
            candidate_id = str(candidate.get("id"))
            try:
                if not self.viewer_coordinator.connected:
                    if (
                        getattr(self.viewer_coordinator, "status", None) == "failed"
                        and hasattr(self.viewer_coordinator, "reconnect")
                    ):
                        self.viewer_coordinator.reconnect(self.state)
                    else:
                        self.viewer_coordinator.open(self.state)
                selected_ids = [str(item['id']) for item in candidates]
                if len(selected_ids) > 1:
                    self.viewer_coordinator.show_candidates(self.state, selected_ids)
                else:
                    self.viewer_coordinator.show_candidate(self.state, candidate_id)
                self._apply_site_box_visibility()
                self._ensure_pocket_space()
                self.receptor_surface_control.refresh_context()
                adapter = getattr(self.viewer_coordinator, "adapter", None)
                if (
                    self._uses_companion_viewer() and adapter is not None
                    and hasattr(adapter, "bring_to_front")
                ):
                    self._send_windows_back()
                    QtCore.QTimer.singleShot(200, adapter.bring_to_front)
                else:
                    self._show_embedded_viewer()
                backend = getattr(
                    self.viewer_coordinator, "backend_name", "3D structural viewer",
                )
                self.viewer_status.setText(
                    f"{backend}: reviewing {', '.join(selected_ids)}; viewing does not imply approval"
                )
                self.session.set_viewer_state(
                    connected=True,
                    report_view_available=bool(
                        getattr(self.viewer_coordinator, "report_view_available", False)
                    ),
                    detail=self.viewer_status.text(), lifecycle="connected",
                )
                if len(selected_ids) == 1:
                    self._show_site_representative(candidate)
            except Exception as exc:
                self._viewer_failed(exc)
                QtWidgets.QMessageBox.critical(
                    self, "3D pocket review unavailable", str(exc),
                )

        def _ensure_pocket_space(self):
            """A cached local visualization, independent of approvals/scientific jobs."""
            if self.hide_pockets_toggle.isChecked():
                return
            from ..services.pocket_space import inputs, cached
            import os
            adapter = getattr(self.viewer_coordinator, 'adapter', None)
            if (not hasattr(adapter, 'show_pocket_space')
                    or getattr(self, '_paired_interaction_window', None) is not None
                    or getattr(self, '_linked_pose_active', False)):
                return
            if self.state.active_job and self.state.active_job.status.value in {'running', 'queued'}:
                return
            try:
                record = inputs(self.state)
                if record is None:
                    return
                manifest = cached(record)
                if manifest:
                    self._apply_pocket_space(manifest)
                    return
                process = getattr(self, '_pocket_space_process', None)
                if process and process.state() != QtCore.QProcess.ProcessState.NotRunning:
                    return
                if getattr(self, '_pocket_space_failed_cache', None) == record['cache']:
                    return
                python = getattr(self.host_client, 'python_executable', None)
                if python is None:
                    return
                prefix = Path(python).parent.parent
                prank = Path(os.environ.get('DOCKING_UNIVERSAL_P2RANK_VISUALIZATION') or
                    prefix / 'share/docking-universal/p2rank-2.6-alpha' /
                    ('prank.bat' if os.name == 'nt' else 'prank'))
                if not prank.is_file():
                    self.viewer_status.setText('Pocket-space surface unavailable: install the pinned alpha visualization dependency.')
                    return
                cache = Path(record['cache'])
                cache.mkdir(parents=True, exist_ok=True)
                request = cache / 'request.json'
                request.write_text(json.dumps(record, indent=2))
                process = QtCore.QProcess(self)
                environment = QtCore.QProcessEnvironment()
                for name, value in self.host_client._environment().items():
                    environment.insert(name, value)
                if (prefix / 'lib/jvm').is_dir():
                    environment.insert('JAVA_HOME', str(prefix / 'lib/jvm'))
                process.setProcessEnvironment(environment)
                process.setProcessChannelMode(QtCore.QProcess.ProcessChannelMode.MergedChannels)
                process.setStandardOutputFile(str(cache / 'worker.log'))
                self._pocket_space_process = process
                self.statusBar().showMessage('Generating pocket-space surfaces locally · retained scores and boxes are unchanged…')
                process.finished.connect(lambda code, status: self._pocket_space_finished(record, code))
                process.errorOccurred.connect(lambda error: self._pocket_space_finished(record, -1)
                    if error == QtCore.QProcess.ProcessError.FailedToStart else None)
                worker = Path(__file__).resolve().parents[2] / 'docking-universal-pocket-space.py'
                process.start(str(python), [str(worker), '--request', str(request), '--prank', str(prank)])
            except Exception as exc:
                self.viewer_status.setText(f'Pocket-space surface unavailable: {exc}')

        def _pocket_space_finished(self, record, code):
            from ..services.pocket_space import cached, inputs
            try:
                if code != 0:
                    raise ValueError(f"generation failed; see {Path(record['cache']) / 'worker.log'}")
                if inputs(self.state) != record:
                    return
                manifest = cached(record)
                if manifest is None:
                    raise ValueError('verified grid was not retained')
                if (getattr(self, '_paired_interaction_window', None) is None
                        and not getattr(self, '_linked_pose_active', False)):
                    self._apply_pocket_space(manifest)
            except Exception as exc:
                self._pocket_space_failed_cache = record['cache']
                self.statusBar().showMessage(f'Pocket-space surface unavailable: {exc}', 15000)

        def _apply_pocket_space(self, manifest):
            if self.hide_pockets_toggle.isChecked():
                return
            from .study_viewer import POCKET_COLORS
            from ..pocket_metadata import candidate_pocket_number
            selected = self._selected_candidates()
            if self.all_pockets_toggle.isChecked():
                ranks = sorted(int(rank) for rank in manifest['counts'])
            else:
                if not selected:
                    return
                # Merged ligand-defined sites can retain a displayed pocket rank.
                ranks = list(dict.fromkeys(
                    rank for candidate in selected if (rank := candidate_pocket_number(candidate)) is not None
                ))
            colors = {rank: POCKET_COLORS[(rank - 1) % len(POCKET_COLORS)] for rank in ranks}
            shown = self.viewer_coordinator.adapter.show_pocket_space(manifest, ranks, colors)
            # Attach the label object after the translucent surfaces so PyMOL
            # draws it later in the transparency pass, even for a late grid.
            self._show_removed_residue_locations()
            browser = getattr(getattr(self, '_detached_structure_window', None), 'study_panel', None)
            if browser is not None and browser.ligand_labels.isChecked():
                browser._update_ligand_labels(True)
            labels = ', '.join(f'P{rank}' for rank in ranks if str(rank) in manifest['counts'])
            self.viewer_status.setText(f'Predicted pocket space ({labels}) · approximate grid boundary'
                                       if shown else 'This region has no matched P2Rank pocket-space grid.')
            self.statusBar().showMessage(self.viewer_status.text(), 8000)

        def _show_candidate_evidence_details(self, item) -> None:
            """Open the complete retained record without expanding the navigation table."""
            if item.column() != 3:
                return
            candidate = self._candidate_at_row(item.row())
            if candidate is None:
                return
            from ..pocket_metadata import candidate_display_label
            label = self.pocket_score_plot.display_labels.get(str(candidate['id'])) or candidate_display_label(candidate)
            evidence = candidate.get("evidence") or {}
            digest, _tooltip = self._candidate_evidence_digest(candidate, evidence)

            dialog = QtWidgets.QDialog(self)
            dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.setWindowTitle(f"{label} — complete retained evidence")
            dialog.resize(820, 620)
            layout = QtWidgets.QVBoxLayout(dialog)
            heading = QtWidgets.QLabel(f"<b>{label}</b><br>{digest}")
            heading.setWordWrap(True)
            explanation = QtWidgets.QLabel(
                "This is the complete retained evidence record. Individual deposited-ligand "
                "structures remain selectable in the Experimental PDB Evidence panel."
            )
            explanation.setWordWrap(True)
            content = QtWidgets.QPlainTextEdit()
            content.setReadOnly(True)
            content.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
            content.setPlainText(json.dumps(evidence, indent=2, sort_keys=True))
            close_button = QtWidgets.QPushButton("Close")
            close_button.clicked.connect(dialog.close)
            layout.addWidget(heading)
            layout.addWidget(explanation)
            group = evidence.get('site_group') or evidence.get('site_group_presentation')
            if group:
                from ..pocket_sites import site_group_summary
                sources = QtWidgets.QPlainTextEdit(site_group_summary(group))
                sources.setReadOnly(True)
                sources.setObjectName('site_sources')
                sources.setMaximumHeight(160)
                layout.addWidget(sources)
            layout.addWidget(content, 1)
            layout.addWidget(close_button, 0, QtCore.Qt.AlignmentFlag.AlignRight)
            self._candidate_evidence_dialogs.append(dialog)
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()

        def highlight_evidence_residues(self, residues) -> bool:
            """The same exact-residue review action as in the full PyMOL shell."""
            self._close_interaction_review()
            try:
                adapter = getattr(self.viewer_coordinator, "adapter", None)
                if self.viewer_widget is None or not hasattr(adapter, "highlight_obstruction_residues"):
                    raise ValueError("Residue highlighting requires the embedded PyMOL backend")
                self._show_embedded_viewer()
                if not self._connect_structure_review():
                    return False
                result = adapter.highlight_obstruction_residues(residues)
                self._sync_residue_highlight_actions()
                shown = result.get("highlighted", True) if isinstance(result, dict) else True
                self.viewer_status.setText(f"Residue highlight {'shown' if shown else 'hidden'}. Camera unchanged.")
                self.statusBar().showMessage(self.viewer_status.text(), 6000)
                return True
            except Exception as exc:
                self._sync_residue_highlight_actions()
                self.viewer_status.setText(f"Residue highlight unavailable: {exc}")
                self.statusBar().showMessage(self.viewer_status.text(), 10000)
                return False

        def _sync_residue_highlight_actions(self):
            adapter = getattr(self.viewer_coordinator, "adapter", None)
            self.pocket_evidence_panel.sync_residue_highlight(adapter)
            browser = getattr(self._detached_structure_window, "study_panel", None)
            if browser is not None:
                browser.evidence.sync_residue_highlight(adapter)

        def _connect_structure_review(self) -> bool:
            """Evidence/candidate review does not depend on a report figure."""
            if not self.viewer_coordinator:
                return False
            if self.viewer_coordinator.connected:
                return True
            try:
                if getattr(self.viewer_coordinator, "status", None) == "failed":
                    self.viewer_coordinator.reconnect(self.state)
                else:
                    self.viewer_coordinator.open(self.state)
            except Exception as exc:
                self._viewer_failed(exc)
                return False
            return bool(self.viewer_coordinator.connected)

        def render_evidence_interactions(self, observation):
            from ..services.evidence_interactions import evidence_inputs, evidence_diagram_current
            if self.viewer_widget is None:
                QtWidgets.QMessageBox.information(self, "Embedded viewer required", "Linked experimental 2D review requires the embedded structure viewer.")
                return
            process = getattr(self, "_evidence_2d_process", None)
            if process and process.state() != QtCore.QProcess.ProcessState.NotRunning:
                return
            if self.state.active_job and self.state.active_job.status.value in {"running", "queued"}:
                self.statusBar().showMessage("Wait for the active scientific stage before rendering interactions.")
                return
            try:
                record = evidence_inputs(observation)
                cache = Path(record["cache"])
                if evidence_diagram_current(cache):
                    self._show_evidence_diagram(record)
                    return
                python = getattr(self.host_client, "python_executable", None)
                if not python:
                    raise ValueError("The scientific Python host is unavailable")
                cache.mkdir(parents=True, exist_ok=True)
                record["diagram_only"] = (cache / "result.json").is_file() and all((cache / name).is_file() for name in
                        ("ligand.sdf", "receptor.pdb", "plip/report.xml"))
                request = cache / "request.json"
                request.write_text(json.dumps(record, indent=2))
                process = QtCore.QProcess(self)
                environment = QtCore.QProcessEnvironment()
                for name, value in self.host_client._environment().items():
                    environment.insert(name, value)
                process.setProcessEnvironment(environment)
                process.setProcessChannelMode(QtCore.QProcess.ProcessChannelMode.MergedChannels)
                process.setStandardOutputFile(str(cache / "worker.log"))
                self._evidence_2d_process = process
                self._evidence_2d_record = record
                self.pocket_evidence_panel.rendering_2d = True
                self.pocket_evidence_panel._update_2d_action()
                self.linked_pose_panel.show_loading(f"Rendering 2D interactions for {record['entry']} {record['ligand']}…")
                self._linked_pose_active = True
                self.linked_pose_panel.hide()
                self.statusBar().showMessage(f"Rendering 2D interactions for {record['entry']} {record['ligand']}…")
                self._show_evidence_render_progress(record)
                process.finished.connect(lambda code, status: self._evidence_2d_finished(record, code))
                process.errorOccurred.connect(lambda error: self._evidence_2d_failed_start(record, error))
                worker = Path(__file__).resolve().parents[2] / "docking-universal-evidence-interactions.py"
                arguments = [str(worker), "--request", str(request)]
                if record["diagram_only"]:
                    arguments.append("--diagram-only")
                process.start(str(python), arguments)
            except Exception as exc:
                self._close_evidence_render_progress()
                QtWidgets.QMessageBox.warning(self, "2D interactions unavailable", str(exc))

        def _show_evidence_render_progress(self, record):
            """Visible local computation, not an invented percentage or modal gate."""
            self._close_evidence_render_progress()
            progress = QtWidgets.QProgressDialog(self)
            progress.setWindowTitle("Preparing 2D / 3D interaction review")
            progress.setWindowModality(QtCore.Qt.WindowModality.NonModal)
            progress.setCancelButton(None)
            progress.setRange(0, 0)
            progress.setAutoClose(False)
            progress.setMinimumDuration(0)
            progress.setMinimumWidth(440)
            elapsed = QtCore.QElapsedTimer()
            elapsed.start()
            timer = QtCore.QTimer(progress)
            self._evidence_2d_progress = progress
            self._evidence_2d_progress_timer = timer
            def update():
                if getattr(self, '_evidence_2d_progress', None) is not progress:
                    return
                activity = ("Updating the 2D drawing from retained PLIP contacts; no new analysis.\n"
                            if record.get("diagram_only") else
                            "Calculating PLIP contacts and drawing the 2D diagram locally.\n")
                progress.setLabelText(
                    f"{record['entry']} · {record['ligand']} {record['chain']}:{record['residue']}\n"
                    + activity +
                    f"Elapsed: {elapsed.elapsed() // 1000} s · the paired review opens when ready.")
            timer.timeout.connect(update)
            timer.start(1000)
            update()
            progress.show()

        def _close_evidence_render_progress(self):
            timer = getattr(self, '_evidence_2d_progress_timer', None)
            self._evidence_2d_progress_timer = None
            if timer is not None:
                timer.stop()
            progress = getattr(self, "_evidence_2d_progress", None)
            if progress is not None:
                self._evidence_2d_progress = None
                progress.close()
                progress.deleteLater()

        def _evidence_2d_failed_start(self, record, error):
            if error == QtCore.QProcess.ProcessError.FailedToStart:
                self._evidence_2d_finished(record, -1)

        def _evidence_2d_finished(self, record, code):
            self._close_evidence_render_progress()
            self.pocket_evidence_panel.rendering_2d = False
            self.pocket_evidence_panel._update_2d_action()
            cache = Path(record["cache"])
            if code == 0 and (cache / "result.json").is_file():
                current = self.pocket_evidence_panel.selected_observation() or {}
                aligned = current.get("aligned_ligand_pdb")
                if aligned and Path(aligned).resolve() == Path(record["aligned"]).resolve():
                    self._show_evidence_diagram(record)
                else:
                    self.linked_pose_panel.clear_pose("Diagram cached. Select its observation and click Render 2D interactions to view it.")
            else:
                self.linked_pose_panel.clear_pose(f"2D rendering failed. Details: {cache / 'worker.log'}")
                self.statusBar().showMessage(f"2D rendering failed. See {cache / 'worker.log'}")
                message = self._evidence_render_failure_message(record)
                # Do not enter a nested modal event loop while a worker and its
                # progress timer are finishing on macOS.
                dialog = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Warning,
                    '2D rendering failed', message, QtWidgets.QMessageBox.StandardButton.Ok, self)
                dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
                self._evidence_2d_error_dialog = dialog
                dialog.finished.connect(lambda _result: setattr(self, '_evidence_2d_error_dialog', None))
                dialog.setWindowModality(QtCore.Qt.WindowModality.NonModal)
                dialog.show()

        @staticmethod
        def _evidence_render_failure_message(record):
            cache = Path(record['cache'])
            try:
                log = (cache / 'worker.log').read_text(errors='replace')
                if "Pinned Playwright is missing" in log or "Cannot find module 'playwright'" in log:
                    return ("The contacts were calculated, but the local diagram renderer could not load Playwright. "
                            "Repair the Docking Universal installation to restore 2D diagrams. "
                            f"Details: {cache / 'worker.log'}")
                if 'Deposited ligand atoms do not match CCD chemistry' in log:
                    linked = False
                    for line in Path(record.get('source', '')).read_text(errors='replace').splitlines():
                        if not line.startswith('LINK  '):
                            continue
                        for name, chain, number in ((line[17:20], line[21:22], line[22:27]),
                                                    (line[47:50], line[51:52], line[52:57])):
                            if (name.strip(), chain.strip(), number.strip()) == (
                                    record['ligand'], record['chain'], record['residue']):
                                linked = True
                    if linked:
                        return ('This molecule is covalently linked in the deposited structure, and its atoms differ '
                                'from the standalone chemical definition. Its 2D interactions cannot yet be calculated safely.\n\n'
                                f'Details: {cache / "worker.log"}')
                    return ('The deposited molecule does not match its chemical definition. It may be incomplete or modified; '
                            f'2D interactions could not be calculated safely.\n\nDetails: {cache / "worker.log"}')
            except (OSError, KeyError):
                pass
            return f'2D interactions could not be calculated. Details: {cache / "worker.log"}'

        def _show_evidence_diagram(self, record):
            from .linked_pose_review import PoseView
            from ..services.evidence_interactions import evidence_diagram_path
            cache = Path(record["cache"])
            input_structure = record.get('chemistry_kind') == 'input_mmcif'
            self._evidence_2d_record = record
            self._evidence_2d_view = PoseView(cache / "ligand.sdf", cache / "receptor.pdb",
                evidence_diagram_path(cache), cache / "plip" / "report.xml",
                f"{record['entry']} · {record['ligand']} {record['chain']}:{record['residue']} · "
                + ('input-structure interactions' if input_structure else 'deposited interactions'),
                ligand_name=record['ligand'], coordinate_kind="input_structure" if input_structure else "experimental")
            self._linked_pose_active = True
            self._open_interaction_review(self._evidence_2d_view)
            self.linked_pose_panel.status.setText(
                'Interactions and 3D coordinates come from the original loaded structure.' if input_structure else
                'Interactions and 3D coordinates both come from the original deposited protein and ligand.')

        def center_evidence_ligand(self, path: str, *, animate=None) -> None:
            adapter = getattr(self.viewer_coordinator, 'adapter', None)
            try:
                if adapter is None:
                    raise ValueError('The 3D viewer is unavailable')
                if animate is None:
                    animate = self.smooth_site_pan.isChecked()
                adapter.center_evidence_ligand(path, animate=animate)
                self.viewer_status.setText('Centered on the selected ligand; zoom unchanged')
            except (AttributeError, OSError, ValueError, RuntimeError) as exc:
                self.viewer_status.setText(f'Could not center the ligand: {exc}')

        def show_evidence_ligand(self, path: str) -> None:
            self._close_interaction_review()
            if not self.viewer_coordinator:
                self.viewer_status.setText("PyMOL is not configured for this installation")
                return
            if not self._connect_structure_review():
                self.viewer_status.setText(
                    "Could not connect to PyMOL; the evidence remains selected for review"
                )
                return
            try:
                receptor = next((Path(a.path) for a in self.state.artifacts if a.kind == "prepared_receptor_structure" and Path(a.path).is_file()), None)
                self.viewer_coordinator.show_evidence_ligand(path, receptor)
                adapter = getattr(self.viewer_coordinator, "adapter", None)
                if self._uses_companion_viewer() and adapter is not None and hasattr(adapter, "bring_to_front"):
                    self._send_windows_back()
                    QtCore.QTimer.singleShot(300, adapter.bring_to_front)
                else:
                    self._show_embedded_viewer()
                self.viewer_status.setText("Showing aligned deposited ligand — viewing does not imply approval")
            except Exception as exc:
                self.viewer_status.setText(f"Experimental ligand display failed: {exc}")

        def show_evidence_ligands(self, paths: list[str]) -> None:
            self._close_interaction_review()
            if not paths:
                return
            if not self.viewer_coordinator:
                self.viewer_status.setText("PyMOL is not configured for this installation")
                return
            if not self._connect_structure_review():
                self.viewer_status.setText("Could not connect to PyMOL for evidence comparison")
                return
            try:
                receptor = next((Path(a.path) for a in self.state.artifacts if a.kind == "prepared_receptor_structure" and Path(a.path).is_file()), None)
                self.viewer_coordinator.show_evidence_ligands(paths, receptor)
                adapter = getattr(self.viewer_coordinator, "adapter", None)
                if self._uses_companion_viewer() and adapter is not None and hasattr(adapter, "bring_to_front"):
                    self._send_windows_back()
                    QtCore.QTimer.singleShot(300, adapter.bring_to_front)
                else:
                    self._show_embedded_viewer()
                self.viewer_status.setText(
                    f"Showing {len(paths)} selected deposited ligands in PyMOL — viewing does not imply approval"
                )
            except Exception as exc:
                self.viewer_status.setText(f"Experimental evidence comparison failed: {exc}")

        def sync_evidence_selection(self, paths: list[str]) -> None:
            """Mirror table selection immediately without replacing the report scene."""
            view = getattr(self, "_evidence_2d_view", None)
            record = getattr(self, "_evidence_2d_record", None)
            if getattr(self, "_paired_interaction_window", None) is not None:
                if record and record['aligned'] in paths:
                    return  # polling/unchanged selection cannot replace the source pair
                self._close_interaction_review()
            if record and record['aligned'] not in paths:
                self._evidence_2d_record = None
                self._linked_pose_active = False
                self.linked_pose_panel.hide()
            if view and self.viewer_widget is not None and (record or {}).get('aligned', str(view.ligand)) not in paths:
                self._evidence_2d_view = None
                self._linked_pose_active = False
                self.linked_pose_panel.hide()
            if not self.viewer_coordinator or not self.viewer_coordinator.connected:
                return
            try:
                self.viewer_coordinator.sync_evidence_ligands(paths)
                adapter = getattr(self.viewer_coordinator, "adapter", None)
                if self._uses_companion_viewer() and adapter is not None and hasattr(adapter, "bring_to_front"):
                    # Let the current table event finish before activating the
                    # companion window; otherwise Qt immediately reclaims focus.
                    self._send_windows_back()
                    QtCore.QTimer.singleShot(150, adapter.bring_to_front)
                    QtCore.QTimer.singleShot(500, adapter.bring_to_front)
                    QtCore.QTimer.singleShot(1000, adapter.bring_to_front)
                backend = getattr(self.viewer_coordinator, "backend_name", "PyMOL")
                self.viewer_status.setText(
                    f"{backend} synchronized with {len(paths)} selected evidence observation(s)"
                )
            except Exception as exc:
                self.viewer_status.setText(f"Evidence selection sync failed: {exc}")

        def _show_additional_input_ligands(self, enabled):
            self.pocket_score_plot.include_additional_input_ligands = enabled
            self.pocket_score_plot.set_study(self.state, candidates=getattr(self, '_rendered_pocket_candidates', []))

        def _show_fragment_screening_ligands(self, enabled):
            self.pocket_score_plot.include_fragment_screening = enabled
            self.pocket_score_plot.set_study(self.state, candidates=getattr(self, '_rendered_pocket_candidates', []))

        def _size_candidate_table(self) -> None:
            # The divider controls height; never reset the user's chosen size
            # when candidates are refreshed or the view changes.
            self.candidates.setMinimumHeight(90)

        def _render_candidates(self, state: StudyState) -> None:
            # Polling repaints evidence; only user navigation should reload 3D.
            from ..services.preparation_site_issues import candidate_with_model_change_review
            from ..pocket_metadata import candidate_display_labels
            values = [candidate_with_model_change_review(state, candidate, include_original_positions=True)
                      for candidate in state.workflow_data.get('pocket_candidates', [])]
            labels = candidate_display_labels(values)
            values = [dict(candidate, display_label=labels[str(candidate['id'])]) for candidate in values]
            self._rendered_pocket_candidates = values
            fingerprint = json.dumps({
                "candidates": values,
                "root": state.workflow_data.get("preparation_root"),
            }, sort_keys=True)
            if fingerprint == getattr(self, "_candidate_table_fingerprint", None):
                self._update_candidate_review_action()
                return
            selected = set(self._selected_candidate_ids())
            blocker = QtCore.QSignalBlocker(self.candidates)
            sorting = self.candidates.isSortingEnabled()
            self.candidates.setSortingEnabled(False)
            self.pocket_score_plot.set_study(state, candidates=values)
            self.pocket_score_scroll.setVisible(bool(self.pocket_score_plot.points))
            self.pocket_graph_area.setVisible(bool(self.pocket_score_plot.points))
            self.candidates.setRowCount(len(values))
            # Show short candidate lists in full; selection must not require
            # finding a barely visible scrollbar below the molecular canvas.
            self._size_candidate_table()
            for row, candidate in enumerate(values):
                evidence = candidate.get("evidence", {})
                evidence_text, evidence_tooltip = self._candidate_evidence_digest(
                    candidate, evidence,
                )
                from ..services.molecule_inspection import split_component_observations
                related_record = evidence.get('experimental_ligand_evidence') or {}
                primary = related_record.get('observations') or []
                observed = list(primary) + list((related_record.get('supporting_components') or {}).get('observations') or [])
                possible, supporting = split_component_observations(observed)
                summary = candidate.get('summary', '')
                if (evidence.get('kind') == 'ligand_defined' and supporting and not possible
                        and len(primary) >= int(related_record.get('observation_count') or 0)
                        and not (evidence.get('input_ligand_evidence') or {}).get('observation_count')):
                    summary = 'Supporting-component location; not ligand evidence'
                elif (supporting and not possible and len(primary) >= int(related_record.get('observation_count') or 0)):
                    summary = summary.replace('direct deposited-ligand correspondence recorded',
                                              'supporting components observed (not ligand evidence)')
                columns = (
                    candidate['display_label'], candidate.get("rank", ""),
                    summary,
                    evidence_text,
                )
                for column, value in enumerate(columns):
                    item = numeric_cell(value) if column == 1 else QtWidgets.QTableWidgetItem(str(value))
                    if column == 0:
                        item.setData(QtCore.Qt.ItemDataRole.UserRole, str(candidate['id']))
                    if column == 3:
                        item.setToolTip(evidence_tooltip)
                    if column == 2 and evidence.get('reviewed_incomplete_reference'):
                        item.setToolTip(evidence['reviewed_incomplete_reference']['warning'])
                    self.candidates.setItem(row, column, item)
            self.candidates.setSortingEnabled(sorting)
            header = self.candidates.horizontalHeader()
            header.setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(3, QtWidgets.QHeaderView.ResizeMode.Stretch)
            try:
                self.candidates.itemSelectionChanged.disconnect(self._candidate_highlight_changed)
            except TypeError:
                pass
            self.candidates.itemSelectionChanged.connect(self._candidate_highlight_changed)
            by_id = {str(item['id']): item for item in values}
            selected.intersection_update(by_id)
            if values and not selected:
                # Present the highest-ranked candidate's evidence immediately.
                # Highlighting is only navigation; approval still requires the
                # separate explicit action and rationale audit path.
                selected.add(str(values[0]['id']))
            self._select_candidate_ids(selected)
            current = next(iter(self._selected_candidate_ids()), None)
            self.pocket_evidence_panel.set_candidate(by_id.get(current))
            self.pocket_score_plot.set_selected(current)
            self.full_pocket_score_plot.copy_presentation_from(self.pocket_score_plot)
            has_predicted_scores = (self.pocket_score_plot.detector.lower() in {'p2rank', 'fpocket'}
                                    and any(point[1] is not None for point in self.pocket_score_plot.all_points))
            self.pocket_score_help.setVisible(has_predicted_scores)
            self.full_pocket_score_help.setVisible(has_predicted_scores)
            self.full_pocket_score_plot.resize(max(900, self.full_pocket_score_plot.minimumWidth()), 288)
            self._update_pocket_graph_summary()
            self._update_candidate_review_action()
            self._candidate_table_fingerprint = fingerprint
            del blocker
            self._schedule_initial_candidate_review()

        @staticmethod
        def _candidate_evidence_digest(candidate: dict, evidence: dict) -> tuple[str, str]:
            """Return a decision-sized summary; never serialize nested evidence into the table."""
            parts = []
            details = []
            group = evidence.get('site_group') or evidence.get('site_group_presentation')
            if group:
                from ..pocket_metadata import candidate_display_label
                from ..pocket_sites import site_group_summary, site_prediction_text
                prediction_text = site_prediction_text(group)
                if prediction_text:
                    parts.append(prediction_text)
                parts.append('Sources: ' + ', '.join(group['member_ids'])
                             + '; docking region ' + candidate_display_label(candidate))
                details.append(site_group_summary(group))
            from ..services.molecule_inspection import possible_ligand_conformation
            conformational = possible_ligand_conformation(evidence.get("conformational_site_evidence") or {})
            summary, explanation = conformation_summary(conformational)
            parts.append(summary)
            details.append(explanation)

            local = evidence.get('input_ligand_evidence') or {}
            from ..services.molecule_inspection import split_component_observations
            possible_local, supporting_local = split_component_observations(local.get('observations') or [])
            if possible_local:
                parts.append('Input ligand: ' + ', '.join(row['ligand'] for row in possible_local))
                details.append('The retained ligand from the loaded structure fits this box. This is not independent control validation.')
            clearance = local.get('minimum_face_clearance_angstrom')
            if local.get('status') == 'verified' and clearance is not None:
                if clearance >= 0:
                    parts.append(f'Ligand edge: {clearance:.2f} Å from box face')
                else:
                    parts.append(f'Ligand extends {-clearance:.2f} Å outside box')
                details.append('Distance is measured from retained input ligand heavy atoms to the box faces. '
                               'The input-ligand evidence count also uses a 0.25 Å boundary tolerance.')

            experimental = evidence.get("experimental_ligand_evidence") or {}
            from ..services.molecule_inspection import split_component_observations
            primary = experimental.get('observations') or []
            related = list(primary) + list((experimental.get('supporting_components') or {}).get('observations') or [])
            possible, supporting = split_component_observations(related)
            unknown_count = max(0, int(experimental.get('observation_count') or 0) - len(primary))
            observations = len(possible) + unknown_count
            entries = len({item.get('entry') for item in possible if item.get('entry')}) if related else int(experimental.get('pdb_entry_count') or 0)
            classes = {}
            for item in possible:
                key = item.get('evidence_class') or 'unclassified'
                classes[key] = classes.get(key, 0) + 1
            if not related:
                classes = experimental.get('evidence_class_counts') or {}
            exact = int(classes.get("exact_sequence_match") or 0)
            homolog = int(classes.get("close_structural_homolog") or 0)
            if observations:
                parts.append(f'{observations} possible ligand observations; details incomplete' if unknown_count else
                    f"{observations} ligand observations / {entries} PDBs "
                    + (f"({classes['same_protein']} same protein; {exact} exact; {homolog} homolog)"
                     if classes.get("same_protein") else f"({exact} exact; {homolog} homolog)")
                )
                details.append(
                    "Select this candidate to inspect individual structures in Experimental PDB Evidence."
                )
            if supporting or supporting_local:
                parts.append(f'{len(supporting) + len(supporting_local)} supporting components (not ligand evidence)')
                details.append('Known sugars, cofactors and crystallization agents are retained for inspection but not counted as ligand evidence.')

            current_id = str(candidate.get("id", "")).lstrip("P")
            for item in evidence.get("pocket_equivalences") or []:
                peers = [
                    f"P{value}" for value in item.get("pockets", [])
                    if str(value) != current_id
                ]
                if not peers:
                    continue
                rmsd = item.get("fitted_pocket_atom_rmsd_angstrom")
                rmsd_text = f"; RMSD {rmsd} Å" if isinstance(rmsd, (int, float)) else ""
                parts.append(f"Symmetry-related to {','.join(peers)}{rmsd_text}")

            if not parts:
                parts.append("No retained experimental evidence")
            if not details:
                details.append("Select the candidate to review its retained evidence and geometry.")
            return " · ".join(parts), " ".join(details)

        def _render_artifacts(self, state: StudyState) -> None:
            self.report_list.clear()
            logs = []
            for artifact in state.artifacts:
                if Path(artifact.path).suffix.lower() in {'.png', '.jpg', '.jpeg', '.svg', '.webp', '.tif', '.tiff'}:
                    continue  # Static figures are accessed through reports, not image viewers.
                item = QtWidgets.QListWidgetItem(f"{artifact.kind.replace('_', ' ').capitalize()}: {artifact.path}")
                item.setData(QtCore.Qt.UserRole, artifact.path)
                item.setToolTip("Double-click to open this saved study file")
                self.report_list.addItem(item)
                if "log" in artifact.kind and Path(artifact.path).is_file():
                    logs.append(f"[{artifact.description or artifact.kind}]\n{Path(artifact.path).read_text(errors='replace')}")
            # Early failures may precede artifact registration. The inspected
            # recovery response pins diagnostics to this exact job, without
            # mutating its science/history or borrowing a prior run's files.
            recovery = getattr(self, '_recovery_diagnostic_context', None)
            if recovery and recovery[:2] == (state.study_id, state.jobs[-1].id if state.jobs else None):
                from ..protocol_finalization import sha256
                guidance = recovery[2]
                logs.insert(0, '[Preparation recovery]\n' + guidance.get('summary', '') + '\n' + guidance.get('details', ''))
                registered = {a.path for a in state.artifacts}
                for record in guidance.get('diagnostic_files', []):
                    path = Path(record['path'])
                    try:
                        if sha256(path) != record['sha256']:
                            raise ValueError('file changed after inspection')
                        if str(path) not in registered:
                            item = QtWidgets.QListWidgetItem('Recovery diagnostic: ' + str(path))
                            item.setData(QtCore.Qt.UserRole, str(path))
                            self.report_list.addItem(item)
                        with path.open(errors='replace') as handle:
                            logs.append('[' + path.name + ']\n' + handle.read(200_000))
                    except (OSError, ValueError) as exc:
                        logs.append('[Unverified recovery diagnostic] ' + str(path) + ': ' + str(exc))
            # The widget is bounded; full raw logs remain in their artifacts.
            self.log_view.setPlainText("\n\n".join(logs)[-200_000:])

        def _render_screening_results(self, state: StudyState) -> None:
            selected_compound = self._selected_screening_compound()
            initial = self._initial_screening_compound
            self._initial_screening_compound = None
            if initial is not None:
                selected_compound = Path(initial)
            selected_pose = None
            pose_rows = self.pose_results.selectionModel().selectedRows()
            if pose_rows:
                selected_pose = self.pose_results.item(pose_rows[0].row(), 0).data(QtCore.Qt.UserRole)
            results = self.results_model.compounds(state)
            self.screening_results.blockSignals(True)
            sorting = self.screening_results.isSortingEnabled()
            self.screening_results.setSortingEnabled(False)
            self.screening_results.clearSelection()
            self.screening_results.setRowCount(len(results))
            self._ligand_warnings = {result.path: result.ligand_warning for result in results
                                     if getattr(result, "ligand_warning", "")}
            self._result_run_labels = {result.path: result.run_label for result in results}
            row_height = self.screening_results.verticalHeader().defaultSectionSize()
            header_height = self.screening_results.horizontalHeader().sizeHint().height()
            self.screening_results.setMaximumHeight(min(120, max(70, header_height + row_height * max(1, len(results)) + 8)))
            for row, result in enumerate(results):
                control_approved = str(result.status).casefold() == 'control_approved'
                status = 'Validated settings' if control_approved else result.status
                if result.run_status:
                    status = result.run_status.capitalize()
                values = (
                    result.name, status,
                    result.site_count, result.planned_jobs,
                    result.best_score, result.scoring_function, result.cluster_count, result.run_label,
                )
                for column, value in enumerate(values):
                    item = numeric_cell(value) if column in {2, 3, 4, 6} else QtWidgets.QTableWidgetItem(str(value))
                    item.setData(QtCore.Qt.UserRole, str(result.path))
                    if column == 4:
                        mark_score(item, energy_guide(result.engine), self.screening_results, value)
                    if column == 7:
                        item.setToolTip(str(result.path.parent.parent))
                    if column == 1 and result.run_status:
                        item.setToolTip(f'{result.run_status.capitalize()} · {result.status.replace("_", " ").lower()}')
                    if result.path in self._ligand_warnings and column in (0, 1):
                        item.setToolTip(result.ligand_warning)
                        item.setBackground(QtGui.QColor("#fff1b8"))
                        item.setForeground(QtGui.QColor("#332600"))
                        if column == 1:
                            item.setText(result.ligand_warning.split(" · ", 1)[0] + " · " + str(value))
                    if column == 1 and control_approved:
                        context = 'The experimental control validated the docking settings used here.'
                        item.setToolTip(f'{item.toolTip()}\n{context}'.strip())
                    self.screening_results.setItem(row, column, item)
            self.screening_results.setSortingEnabled(sorting)
            self.screening_results.resizeColumnsToContents()
            if selected_compound is not None:
                selected_path = str(selected_compound)
                for row in range(self.screening_results.rowCount()):
                    result_path = self.screening_results.item(row, 0).data(QtCore.Qt.UserRole)
                    if initial is not None:
                        result_path = str(Path(result_path).resolve())
                    if result_path == selected_path:
                        self.screening_results.selectRow(row)
                        break
            if (initial is None and results and getattr(self, '_workflow_target', None) == 'screening_results_dock'
                    and self._selected_screening_compound() is None):
                self.screening_results.selectRow(0)
            self.screening_results.blockSignals(False)
            self.open_screen_report_button.setEnabled(any(
                artifact.kind == "screening_report" and Path(artifact.path).is_file()
                for artifact in state.artifacts
            ))
            self.open_pose_session_button.setEnabled(any(
                any(path.is_file() for path in result.path.glob("**/*.pse"))
                for result in results
            ))
            self.open_pose_session_button.setVisible(self.viewer_widget is None)
            if getattr(self, '_results_presentation_deferred', False):
                return
            self._pose_selection_to_restore = selected_pose
            self._screening_result_selection_changed()
            self._pose_selection_to_restore = None

        def _selected_screening_compound(self) -> Path | None:
            rows = self.screening_results.selectionModel().selectedRows()
            if not rows:
                return None
            item = self.screening_results.item(rows[0].row(), 0)
            return Path(str(item.data(QtCore.Qt.UserRole))) if item else None

        def _export_ranked_poses(self):
            from ..services.compound_identity import retained_compound_name_for_path
            from ..services.run_reports import screening_run_identities

            compound = self._selected_screening_compound()
            if compound is None:
                return
            rows = self.results_model.ranked_poses(compound)
            if not rows:
                QtWidgets.QMessageBox.warning(self, 'Ranked poses unavailable', 'This compound has no readable retained pose inventory.')
                return
            name = retained_compound_name_for_path(compound)
            run, status = screening_run_identities(self.state).get(compound.parent.parent.resolve(), ('', ''))
            with StringIO(newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=('compound', 'run', 'run_status', *rows[0]))
                writer.writeheader()
                writer.writerows(dict(compound=name, run=run, run_status=status, **row) for row in rows)
                payload = stream.getvalue().encode('utf-8')
            sources = self._protected_image_sources() + tuple(path for path in compound.rglob('*') if path.is_file())
            destination = save_results_export(self, f'{compound.name}-ranked-poses.csv', 'CSV (*.csv)',
                                              lambda: payload, sources)
            if destination is not None:
                self.statusBar().showMessage(f'Saved {len(rows)} poses to {destination}', 8000)

        def _schedule_session_refresh(self, _state) -> None:
            QtCore.QTimer.singleShot(0, self._poll_refresh)

        def _apply_session_viewer_state(self, viewer) -> None:
            """Expose the shared viewer state in every study window."""
            embedded = self.viewer_widget is not None
            backend = (
                getattr(self.viewer_coordinator, "backend_name", "PyMOL")
                if self.viewer_coordinator is not None else "Structural viewer"
            )
            self.viewer_button.setText(
                f"Reconnect {backend}" if viewer.lifecycle == "failed"
                else ("Load selected 3D scene" if embedded else "Open selected 3D scene in PyMOL")
            )
            self.viewer_button.setEnabled(
                not embedded
                and
                self.viewer_coordinator is not None
                and bool(getattr(self, "_selected_structure_scenes", None))
                and viewer.lifecycle != "connecting"
            )
            self.viewer_button.setVisible(
                not embedded and bool(getattr(self, "_selected_structure_scenes", None))
            )
            self.reset_view_button.setEnabled(bool(
                self.viewer_coordinator and viewer.report_view_available
            ))
            if viewer.detail:
                self.viewer_status.setText(viewer.detail)
            elif viewer.connected:
                self.viewer_status.setText(
                    f"{backend} is connected for this study — visual changes do not imply approval"
                )
            elif self.viewer_coordinator is None:
                self.viewer_status.setText(
                    "Structural viewer is unavailable; shared study status is disconnected"
                )
            elif viewer.lifecycle == "connecting":
                self.viewer_status.setText(f"Connecting to {backend}…")
            if viewer.connected:
                location = "embedded workspace" if embedded else "companion window"
                self.structural_view.setText(
                    f"{backend} connected in the {location}\n\n"
                    "The retained report orientation and shared pose selection are active. "
                    "Use Reset to report view after free exploration."
                )
            else:
                self.structural_view.setText(
                    "Live PyMOL structural review\n\n"
                    "Open the retained report view to inspect the structure interactively. "
                    "Exploration never changes approval state."
                )

        def _apply_session_selection(self, selection) -> None:
            """Mirror another window's presentation selection without approval."""
            self._render_results_session_status(selection)
            self._render_central_selection_status(selection)
            self.results_review_panel.qm_button.setEnabled(
                selection.pose_id is not None and bool(selection.analysis_root))
            if self._applying_session_selection:
                return
            self._applying_session_selection = True
            try:
                if selection.compound:
                    for row in range(self.screening_results.rowCount()):
                        item = self.screening_results.item(row, 0)
                        if item and str(Path(str(item.data(QtCore.Qt.UserRole))).resolve()) == selection.compound:
                            self.screening_results.selectRow(row)
                            break
                if selection.pose_id is not None and selection.analysis_root:
                    self.pose_review_mode.setCurrentIndex(
                        self.pose_review_mode.findData("all_poses")
                    )
                    for row in range(self.pose_results.rowCount()):
                        item = self.pose_results.item(row, 0)
                        if item:
                            analysis_value, pose_id = item.data(QtCore.Qt.UserRole)
                            if (str(Path(str(analysis_value)).resolve()) == selection.analysis_root
                                    and int(pose_id) == selection.pose_id):
                                self.pose_results.selectRow(row)
                                break
                elif selection.cluster_id is not None and selection.analysis_root:
                    self.pose_review_mode.setCurrentIndex(
                        self.pose_review_mode.findData("clusters")
                    )
                    compound = Path(selection.compound) if selection.compound else None
                    interactions = (self.results_model.cluster_interactions(self.state, compound)
                                    if compound is not None else ())
                    by_diagram = {item.diagram.resolve(): item for item in interactions}
                    current = self.interaction_diagram_choice.currentIndex()
                    indices = [current] + [i for i in range(self.interaction_diagram_choice.count()) if i != current]
                    for index in (i for i in indices if i >= 0):
                        diagram = Path(str(self.interaction_diagram_choice.itemData(index))).resolve()
                        interaction = by_diagram.get(diagram)
                        if interaction is None:
                            continue
                        try:
                            cluster_id = int(interaction.cluster_id)
                        except (TypeError, ValueError):
                            continue
                        if (str(interaction.analysis_root.resolve()) == selection.analysis_root
                                and cluster_id == selection.cluster_id):
                            self.interaction_diagram_choice.setCurrentIndex(index)
                            break
            finally:
                self._applying_session_selection = False

        @staticmethod
        def _cluster_interaction_metadata(diagram: Path, compound: Path) -> dict:
            value = ResultsReviewModel.cluster_interaction(diagram, compound)
            return {
                "cluster_id": value.cluster_id, "site": value.site,
                "rank": value.rank, "score": value.score,
                "population": value.population,
            }

        @classmethod
        def _cluster_interaction_label(cls, diagram: Path, compound: Path) -> str:
            values = cls._cluster_interaction_metadata(diagram, compound)
            return (
                f"Energy rank {values['rank']} · Cluster {values['cluster_id']} · {values['site']} · "
                f"{values['score']} kcal/mol · {values['population']} poses"
            )

        def _populate_cluster_comparison(self, compound, rows=None, recovery_rows=None) -> dict:
            import math
            from ..services import pose_recovery
            from .pose_recovery import set_confidence_cells, set_confidence_visibility
            from .results_review import NumericTableItem
            table = self.cluster_comparison
            selected_rows = table.selectionModel().selectedRows()
            previous = [table.item(selected.row(), 0).data(QtCore.Qt.ItemDataRole.UserRole)
                        for selected in selected_rows if table.item(selected.row(), 0)]
            if rows is None:
                rows = self.results_model.cluster_comparison(compound) if compound else ()
            from ..services.ligand_similarity import GUIDANCE
            notice = getattr(self, "_ligand_warnings", {}).get(compound, "")
            banner = self.results_review_panel.ligand_warning
            banner.setText(notice)
            banner.setToolTip(GUIDANCE)
            banner.setVisible(bool(notice))
            if recovery_rows is None:
                recovery_rows = pose_recovery.review_rows(compound, rows)
            self.results_review_panel.pose_recovery.show_results(recovery_rows)
            leading = pose_recovery.by_leading_pose(recovery_rows)
            estimates = [leading.get((row['analysis'], str(row.get('gnina_pose_id')))) for row in rows]
            confidence = [pose_recovery.confidence_fields(estimate) for estimate in estimates]
            native_guide = energy_guide(screen_manifest(compound).get('engine')) if compound else 'unrecorded'
            set_confidence_visibility(table, 11, confidence)
            gnina = any('gnina_rank' in row for row in rows)
            all_ranked = gnina and all('gnina_rank' in row for row in rows)
            has_energies = any('gnina_score' not in row and row.get('best_energy_kcal_per_mol') not in (None, '')
                               for row in rows)
            combined = any(row.get('combined_ranking') for row in rows)
            gnina_errors = sorted({row['gnina_error'] for row in rows if 'gnina_error' in row})
            consensus_notes = sorted({row['consensus_note'] for row in rows if row.get('consensus_note')})
            self.results_review_panel.cluster_gnina_available = gnina
            table.horizontalHeaderItem(0).setToolTip('Rank in the cluster review for this site. The heading above the table identifies the ranking method.')
            ranking_guide = 'consensus' if combined else 'gnina'
            set_ranking_score_header(table, 13, has_cnn_scores=gnina,
                                     has_energies=has_energies, cnn_guide=ranking_guide,
                                     energy_guide=native_guide)
            set_header_score_help(table, 9, (ranking_guide,) if gnina else (),
                                  'Highest GNINA CNNscore in the cluster (unitless).')
            for column, field in ((3, 'best_energy_kcal_per_mol'), (4, 'median_energy_kcal_per_mol')):
                recorded = any(row.get(field) not in (None, '') for row in rows)
                set_header_score_help(table, column, (native_guide,) if recorded else (), 'Docking energy (kcal/mol).')
            title = self.results_review_panel.cluster_comparison_label
            title.setText('Cluster comparison · Vina + Boltz-2 consensus' if combined else
                          'Combined ranking unavailable · ranked by GNINA' if all_ranked and consensus_notes else
                          'Cluster comparison · ranked by GNINA' if all_ranked else
                          'Cluster comparison · ranking varies by site' if gnina else
                          'GNINA rescoring incomplete · ranked by Vina' if gnina_errors else
                          'Cluster comparison · green = lowest energy')
            title.setToolTip('\n'.join(gnina_errors + consensus_notes))
            saved_interactions = self.results_model.cluster_interactions(self.state, compound) if compound else ()
            representatives = {}
            for root, pose in (self.results_model.poses(compound) if compound else ()):
                identity = (str(root), str(pose.cluster_id))
                if pose.energy_kcal_per_mol is not None and (
                        identity not in representatives or (pose.energy_kcal_per_mol, pose.pose_id) < representatives[identity]):
                    representatives[identity] = (pose.energy_kcal_per_mol, pose.pose_id)
            gnina_poses = {}
            if gnina:
                for row in rows:
                    if 'gnina_pose_id' not in row:
                        continue
                    identity = (row['analysis'], str(int(row['cluster_id'])))
                    vina_pose_id = representatives.get(identity, (None, None))[1]
                    gnina_poses[identity] = (row['gnina_pose_id'], vina_pose_id)
                    row['review_pose_id'] = row['gnina_pose_id']
                    row['vina_pose_id'] = vina_pose_id
            saved_clusters = set()
            for item in saved_interactions:
                if str(item.cluster_id).isdigit():
                    identity = (str(item.analysis_root), str(int(item.cluster_id)))
                    if identity in gnina_poses:
                        wanted, vina_pose_id = gnina_poses[identity]
                        if (item.pose_id if item.pose_id is not None else vina_pose_id) == wanted:
                            saved_clusters.add(identity)
                    elif item.pose_id is None or (identity in representatives and representatives[identity][1] == item.pose_id):
                        saved_clusters.add(identity)
            lowest = {}
            for row in rows:
                try:
                    score = float(row.get('best_energy_kcal_per_mol'))
                    if math.isfinite(score):
                        lowest[row['site']] = min(score, lowest.get(row['site'], math.inf))
                except (TypeError, ValueError):
                    pass
            ranked_sites = {row['site'] for row in rows if 'gnina_rank' in row}
            sites = {row['site']: row.get('site_label', row['site']) for row in rows}
            site_filter = self.results_review_panel.site_filter
            choices = [('Best pose per site', 'best'), ('All sites', None), *((label, site) for site, label in sites.items())]
            with QtCore.QSignalBlocker(site_filter):
                options = [(site_filter.itemText(i), site_filter.itemData(i)) for i in range(site_filter.count())]
                same_compound = compound == getattr(self, '_site_filter_compound', None)
                selected_filter = site_filter.currentData() if same_compound and options else 'best'
                if options != choices:
                    site_filter.clear()
                    for label, value in choices:
                        site_filter.addItem(label, value)
                site_filter.setCurrentIndex(max(0, site_filter.findData(selected_filter)))
            self._site_filter_compound = compound
            self._multiple_result_sites = len(sites) > 1
            with QtCore.QSignalBlocker(table):
                sorting = table.isSortingEnabled()
                table.setSortingEnabled(False)
                table.setRowCount(len(rows))
                for index, row in enumerate(rows):
                    if row['site'] in ranked_sites:
                        best = str(row.get('gnina_rank')) == '1'
                    else:
                        best = str(row.get('energy_rank')) == '1'
                        if row.get('energy_rank') in (None, '') and row['site'] in lowest:
                            try:
                                best = float(row.get('best_energy_kcal_per_mol')) == lowest[row['site']]
                            except (TypeError, ValueError):
                                pass
                    has_plip = (str(row.get('analysis')), str(int(row['cluster_id']))) in saved_clusters if str(row.get('cluster_id', '')).isdigit() else False
                    boltz_leader = best and row.get('combined_ranking') and row.get('pose_source') == 'boltz2'
                    values = (row.get('gnina_rank', row.get('energy_rank')), row.get('cluster_id'), sites[row['site']],
                              row.get('best_energy_kcal_per_mol'), row.get('median_energy_kcal_per_mol'),
                              row.get('pose_count'), row.get('seed_support'), row.get('conformer_support'),
                              'Saved' if has_plip else 'Not yet',
                              f"{row['gnina_score']:.5f}" if 'gnina_score' in row else None,
                              row.get('energy_rank') if gnina else None)
                    numeric_columns = {0, 1, 3, 4, 5, 6, 7, 9, 10}
                    for column, value in enumerate(values):
                        item = (NumericTableItem if column in numeric_columns else QtWidgets.QTableWidgetItem)(str(value if value not in (None, '') else '—'))
                        if column in numeric_columns:
                            item.setData(QtCore.Qt.ItemDataRole.UserRole + 1, value)
                        if best:
                            item.setBackground(QtGui.QColor('#dff4e6'))
                            item.setForeground(QtGui.QColor('#153b24'))
                            font = item.font()
                            font.setBold(True)
                            item.setFont(font)
                            item.setToolTip('Highest GNINA pose score at this site.' if row['site'] in ranked_sites else
                                            'Lowest docking energy at this site.')
                        if column == 0:
                            item.setData(QtCore.Qt.ItemDataRole.UserRole, row)
                            item.setData(QtCore.Qt.ItemDataRole.UserRole + 3, best)
                            if boltz_leader:
                                item.setText(f'{value}\nBoltz-2')
                                item.setToolTip(f"Consensus rank 1 · review Boltz-2 pose {row['gnina_pose_id']} "
                                                'on its predicted receptor.')
                        if column == 2 and row.get('pose_source') == 'boltz2':
                            item.setToolTip('Boltz-2 pose on its predicted receptor.')
                        if column == 9 and row.get('gnina_affinity_pk') is not None:
                            item.setToolTip(f"GNINA predicted affinity {row['gnina_affinity_pk']:.2f} pK")
                        if column == 8:
                            item.setToolTip('A saved PLIP diagram is available.' if has_plip else 'PLIP interactions have not yet been saved for this cluster.')
                            if has_plip:
                                item.setForeground(QtGui.QColor('#0759a6'))
                                font = item.font()
                                font.setBold(True)
                                item.setFont(font)
                        if column in (3, 4, 9):
                            cnn_guide = 'consensus' if row.get('pose_source') == 'boltz2' else 'gnina'
                            mark_score(item, cnn_guide if column == 9 else native_guide, table, value)
                        table.setItem(index, column, item)
                    set_confidence_cells(table, index, 11, confidence[index], estimates[index])
                    score = row.get('gnina_score', row.get('best_energy_kcal_per_mol'))
                    score_text = f'{score:.3f}' if 'gnina_score' in row else str(score if score not in (None, '') else '—')
                    if gnina and 'gnina_score' not in row and score not in (None, ''):
                        score_text += '\nkcal/mol'
                    compact_score = numeric_cell(score, score_text)
                    compact_score.setToolTip('GNINA CNNscore' if 'gnina_score' in row else 'Docking energy (kcal/mol)')
                    cnn_guide = 'consensus' if row.get('pose_source') == 'boltz2' else 'gnina'
                    mark_score(compact_score, cnn_guide if 'gnina_score' in row else native_guide, table, score)
                    table.setItem(index, 13, compact_score)
                    if any((row.get('analysis'), row.get('cluster_id')) == (old.get('analysis'), old.get('cluster_id')) for old in previous):
                        table.selectionModel().select(table.model().index(index, 0), QtCore.QItemSelectionModel.SelectionFlag.Select | QtCore.QItemSelectionModel.SelectionFlag.Rows)
                table.setSortingEnabled(sorting)
            self._apply_result_site_filter()
            self.results_review_panel.update_result_columns()
            if self._mac_assistant is not None and self._mac_assistant.isVisible():
                self._mac_assistant.update_results_available()
            return gnina_poses

        def _apply_result_site_filter(self):
            mode = self.results_review_panel.site_filter.currentData() if getattr(self, '_multiple_result_sites', False) else None
            table = self.cluster_comparison
            for index in range(table.rowCount()):
                item = table.item(index, 0)
                row = item.data(QtCore.Qt.ItemDataRole.UserRole) if item else None
                if not row:
                    continue
                show = (item.data(QtCore.Qt.ItemDataRole.UserRole + 3) if mode == 'best'
                        else mode is None or row['site'] == mode)
                table.setRowHidden(index, not show)

        def _result_site_filter_changed(self):
            self._apply_result_site_filter()
            table = self.cluster_comparison
            if any(not table.isRowHidden(index.row()) for index in table.selectionModel().selectedRows()):
                return
            row = next((index for index in range(table.rowCount()) if not table.isRowHidden(index)), None)
            if row is not None:
                table.selectRow(row)
            else:
                table.clearSelection()

        def _show_multiple_result_poses(self, selections) -> None:
            self._clear_inline_contacts()
            adapter = getattr(self.viewer_coordinator, 'adapter', None)
            if self.viewer_widget is None or not callable(getattr(adapter, 'show_multiple_review_poses', None)):
                self.statusBar().showMessage('Multiple-pose viewing requires the embedded 3D viewer.', 10000)
                return
            try:
                adapter.show_multiple_review_poses(selections)
            except (OSError, ValueError, RuntimeError) as exc:
                self.statusBar().showMessage('Could not show selected poses: ' + str(exc), 12000)
                return
            self.results_controller.clear()
            self._multi_result_selection_active = True
            self._cluster_interaction_pending = False
            self._linked_pose_active = False
            self.linked_pose_panel.hide()
            self.viewer_widget.show()
            self.statusBar().showMessage(f'Showing {len(selections)} selected poses in 3D.', 8000)

        def _cluster_comparison_selected(self) -> None:
            rows = self.cluster_comparison.selectionModel().selectedRows()
            if not rows:
                self._clear_inline_contacts()
                self.results_controller.clear()
                return
            if len(rows) > 1:
                compound = self._selected_screening_compound()
                poses = self.results_model.poses(compound) if compound else ()
                selections = []
                for selected in rows:
                    value = self.cluster_comparison.item(selected.row(), 0).data(QtCore.Qt.ItemDataRole.UserRole)
                    wanted = value.get('review_pose_id')
                    candidates = [(root, pose) for root, pose in poses
                                  if str(root) == value['analysis'] and pose.cluster_id == int(value['cluster_id'])
                                  and (wanted is None or pose.pose_id == wanted)]
                    if not candidates:
                        self.statusBar().showMessage('A selected cluster has no retained pose to display.', 10000)
                        return
                    root, pose = min(candidates, key=lambda item: (item[1].energy_kcal_per_mol, item[1].pose_id))
                    selections.append((root, pose.pose_id))
                self._show_multiple_result_poses(selections)
                return
            self._multi_result_selection_active = False
            row = self.cluster_comparison.item(rows[0].row(), 0).data(QtCore.Qt.ItemDataRole.UserRole)
            try:
                cluster = int(row['cluster_id'])
            except (KeyError, TypeError, ValueError):
                return
            analysis = Path(row['analysis'])
            compound = self._selected_screening_compound()
            wanted = row.get('review_pose_id')
            candidates = [(root, record) for root, record in self.results_model.poses(compound)
                          if Path(root) == analysis and record.cluster_id == cluster
                          and (wanted is None or record.pose_id == wanted)] if compound else []
            representative = min(candidates, key=lambda item: (item[1].energy_kcal_per_mol, item[1].pose_id))[1] if candidates else None
            saved = {item.diagram: item for item in self.results_model.cluster_interactions(self.state, compound)} if compound else {}
            for index in range(self.interaction_diagram_choice.count()):
                path = Path(str(self.interaction_diagram_choice.itemData(index) or ''))
                item = saved.get(path)
                if not item or item.analysis_root != analysis or int(item.cluster_id) != cluster:
                    continue
                if item.pose_id is None:
                    matches_pose = wanted is None or wanted == row.get('vina_pose_id')
                else:
                    matches_pose = representative and item.pose_id == representative.pose_id
                if matches_pose:
                    self._cluster_interaction_pending = False
                    self.pose_review_mode.setCurrentIndex(self.pose_review_mode.findData('clusters'))
                    self.interaction_diagram_choice.setCurrentIndex(index)
                    self._show_selected_interaction_diagram()
                    return
            if representative is None:
                self.interaction_diagram_choice.setCurrentIndex(-1)
                self._show_selected_interaction_diagram()
                self.interaction_context.setText('No retained pose is available for this cluster.')
                return
            self.pose_review_mode.setCurrentIndex(self.pose_review_mode.findData('clusters'))
            self.session.select_cluster(compound, analysis, cluster, site=row['site'])
            self._cluster_interaction_pending = str(compound)
            score = (f"GNINA {row['gnina_score']:.5f}" if wanted is not None
                     else f'{representative.energy_kcal_per_mol:g} kcal/mol')
            self._request_pose_interaction(analysis, representative.pose_id, cluster,
                                           score, False)

        def _screening_result_selection_changed(self) -> None:
            from ..services.pose_recovery import review_rows

            compound = self._selected_screening_compound()
            if getattr(self, '_cluster_interaction_pending', False) and str(compound) != self._cluster_interaction_pending:
                self._cluster_interaction_pending = False
            cluster_rows = self.results_model.cluster_comparison(compound) if compound else ()
            recovery_rows = review_rows(compound, cluster_rows)
            gnina_poses = self._populate_cluster_comparison(compound, cluster_rows, recovery_rows)
            if not self._applying_session_selection:
                self.session.select_compound(compound)
            table = self.cluster_comparison
            default_lead = None
            if not self._applying_session_selection and not table.selectionModel().selectedRows():
                visible_rows = [(index, table.item(index, 0).data(QtCore.Qt.ItemDataRole.UserRole))
                                for index in range(table.rowCount()) if not table.isRowHidden(index)]
                if len({row['site'] for _, row in visible_rows}) == 1:
                    default_lead = next(((index, row) for index, row in visible_rows if row.get('combined_ranking')
                                         and row.get('gnina_rank') == 1 and row.get('pose_source') == 'boltz2'), None)
            records = []
            lead_diagram = None
            if compound is not None:
                for interaction in self.results_model.cluster_interactions(self.state, compound):
                    identity = (str(interaction.analysis_root), str(interaction.cluster_id).lstrip('0'))
                    if identity in gnina_poses:
                        wanted, vina_pose_id = gnina_poses[identity]
                        if (interaction.pose_id if interaction.pose_id is not None else vina_pose_id) != wanted:
                            continue
                    records.append((interaction.label, str(interaction.diagram)))
                    if default_lead is not None:
                        lead = default_lead[1]
                        if str(interaction.analysis_root) == lead['analysis'] and interaction.pose_id == lead['gnina_pose_id']:
                            lead_diagram = str(interaction.diagram)
            control_root = self.state.workflow_data.get("latest_control_output")
            if control_root:
                for diagram in sorted((Path(control_root) / "report").glob("control_*_plip2d.png")):
                    view = pose_view(diagram)
                    if view is not None:
                        records.append((view.label, str(diagram.resolve())))
            choice = self.interaction_diagram_choice
            existing = [(choice.itemText(i), choice.itemData(i)) for i in range(choice.count())]
            choices_changed = existing != records
            if choices_changed:
                # Polling must not reset a user's cluster or close an open
                # selector. Replace choices only when the retained inputs change.
                selected = choice.currentData()
                blocker = QtCore.QSignalBlocker(choice)
                choice.clear()
                for label, path in records:
                    choice.addItem(label, path)
                restored = choice.findData(selected)
                if restored >= 0:
                    choice.setCurrentIndex(restored)
                del blocker
            if default_lead is not None and self.pose_review_mode.currentData() == 'clusters':
                with QtCore.QSignalBlocker(choice):
                    choice.setCurrentIndex(choice.findData(lead_diagram) if lead_diagram is not None else -1)
            if getattr(self, '_cluster_interaction_pending', False) and self._current_interaction_diagram:
                completed = choice.findData(str(self._current_interaction_diagram))
                if completed >= 0:
                    with QtCore.QSignalBlocker(choice):
                        choice.setCurrentIndex(completed)
                    self._cluster_interaction_pending = False
            self._populate_expanded_pose_results(compound, cluster_rows, recovery_rows)
            self._pose_review_mode_changed()
            if compound is not None and getattr(self, '_workflow_target', None) == 'screening_results_dock':
                table = self.pose_results if self.pose_review_mode.currentData() == 'all_poses' else self.cluster_comparison
                if not any(not table.isRowHidden(index.row()) for index in table.selectionModel().selectedRows()):
                    if default_lead is not None and table is self.cluster_comparison:
                        row = default_lead[0]
                    else:
                        row = next((index for index in range(table.rowCount()) if not table.isRowHidden(index)), None)
                    if row is None:
                        return
                    table.selectRow(row)
                    return
            # Newly registered batch results must become visible for the
            # selected cluster without requiring another calculation click.
            selected = self.cluster_comparison.selectionModel().selectedRows()
            if choices_changed and self.pose_review_mode.currentData() != 'all_poses' and len(selected) == 1:
                row = self.cluster_comparison.item(selected[0].row(), 0).data(QtCore.Qt.ItemDataRole.UserRole)
                matches = [item for item in self.results_model.cluster_interactions(self.state, compound)
                           if str(item.analysis_root) == str(row.get('analysis'))
                           and str(item.cluster_id).lstrip('0') == str(row.get('cluster_id', '')).lstrip('0')]
                if matches:
                    self._cluster_comparison_selected()

        def _pose_review_mode_changed(self, *_args) -> None:
            expanded = self.pose_review_mode.currentData() == "all_poses"
            self.interaction_diagram_choice.hide()
            self.results_review_panel.diagram_choice_label.hide()
            self.cluster_comparison.setVisible(not expanded)
            self.results_review_panel.cluster_comparison_label.setVisible(not expanded)
            self.results_review_panel.site_filter.setVisible(not expanded and getattr(self, '_multiple_result_sites', False))
            self.interaction_context.setVisible(expanded)
            self.pose_results.setVisible(expanded)
            self.pose_cluster_filter.setVisible(expanded)
            selected_table = self.pose_results if expanded else self.cluster_comparison
            if getattr(self, '_multi_result_selection_active', False) and len(selected_table.selectionModel().selectedRows()) > 1:
                return
            self.sync_pose_button.setEnabled(bool(
                expanded and self.viewer_coordinator and self.viewer_coordinator.connected
                and self.pose_results.selectionModel().selectedRows()
            ))
            if expanded:
                self._cluster_interaction_pending = False
                self._linked_pose_active = False
                if getattr(self, 'cluster_contact_controls', None) is not None:
                    self.cluster_contact_controls.hide()
                    adapter = getattr(self.viewer_coordinator, 'adapter', None)
                    if adapter is not None and hasattr(adapter, 'clear_linked_contacts'):
                        adapter.clear_linked_contacts()
                self.interaction_context.setText("Expanded review — select an exact retained pose")
                self._interaction_source_pixmap = None
                self.interaction_diagram_view.clear()
                if not self.pose_results.rowCount():
                    self.interaction_diagram_view.setText(
                        "No retained all-pose inventory is available for this compound."
                    )
                elif not self.pose_results.selectionModel().selectedRows():
                    self.interaction_diagram_view.setText(
                        "Select a retained pose to inspect its exact cluster, score, and interaction view."
                    )
                    if _args and not self._applying_session_selection:
                        self._select_boltz_leader_in_all_poses()
                return
            if getattr(self, '_cluster_interaction_pending', False):
                return
            self.results_controller.clear()
            self.interaction_context.setText("Cluster synopsis")
            self._show_selected_interaction_diagram()

        def _select_boltz_leader_in_all_poses(self):
            selected = self.cluster_comparison.selectionModel().selectedRows()
            if len(selected) != 1:
                return
            cluster = self.cluster_comparison.item(selected[0].row(), 0).data(QtCore.Qt.ItemDataRole.UserRole)
            if not (cluster.get('combined_ranking') and cluster.get('gnina_rank') == 1
                    and cluster.get('pose_source') == 'boltz2'):
                return
            key = (str(cluster['analysis']), cluster['gnina_pose_id'])
            for row in range(self.pose_results.rowCount()):
                item = self.pose_results.item(row, 0)
                if not self.pose_results.isRowHidden(row) and item.data(QtCore.Qt.ItemDataRole.UserRole) == key:
                    self.pose_results.selectRow(row)
                    self.pose_results.scrollToItem(item, QtWidgets.QAbstractItemView.ScrollHint.PositionAtTop)
                    return

        def _populate_expanded_pose_results(self, compound: Path | None, cluster_rows=None, recovery_rows=None) -> None:
            from ..services import pose_recovery
            from .pose_recovery import set_confidence_cells, set_confidence_visibility
            from .results_review import NumericTableItem
            selected_keys = [self.pose_results.item(row.row(), 0).data(QtCore.Qt.ItemDataRole.UserRole)
                             for row in self.pose_results.selectionModel().selectedRows()
                             if self.pose_results.item(row.row(), 0)]
            rows = self.results_model.poses(compound)
            if recovery_rows is None:
                clusters = cluster_rows if cluster_rows is not None else self.results_model.cluster_comparison(compound)
                recovery_rows = pose_recovery.review_rows(compound, clusters) if rows else ()
            leading = pose_recovery.by_leading_pose(recovery_rows)
            self.results_review_panel.export_ranked_poses_button.setEnabled(bool(rows))
            ranked = self.results_model.ranked_poses(compound, inventory=rows, cluster_rows=cluster_rows,
                                                    recovery_rows=recovery_rows) if rows else ()
            ranking = {(row['site_key'], row['pose_id']): row for row in ranked}
            native_guide = energy_guide(screen_manifest(compound).get('engine')) if compound else 'unrecorded'
            set_confidence_visibility(self.pose_results, 14, ranked)
            self.results_review_panel.pose_score_columns = {
                column for column, key in ((11, 'gnina_cnnscore'), (12, 'gnina_predicted_affinity_pk'),
                                           (13, 'boltz2_predicted_site_pic50')) if any(row[key] is not None for row in ranked)
            }
            has_cnn_scores = any(row['gnina_cnnscore'] is not None for row in ranked)
            has_energies = any(row['gnina_cnnscore'] is None and row['energy_kcal_per_mol'] is not None
                               for row in ranked)
            has_boltz_scores = any(row['gnina_cnnscore'] is not None and row['pose_source'] == 'Boltz-2'
                                   for row in ranked)
            ranking_guide = 'consensus' if has_boltz_scores else 'gnina'
            set_ranking_score_header(self.pose_results, 17,
                                     has_cnn_scores=has_cnn_scores, has_energies=has_energies,
                                     cnn_guide=ranking_guide, energy_guide=native_guide)
            set_header_score_help(self.pose_results, 11, (ranking_guide,) if has_cnn_scores else (),
                                  'GNINA CNNscore (unitless). Higher scores rank first in GNINA groups.')
            has_docking_energies = any(row['energy_kcal_per_mol'] is not None for row in ranked)
            set_header_score_help(self.pose_results, 2, (native_guide,) if has_docking_energies else (),
                                  'Docking energy (kcal/mol).')
            saved_poses = set()
            if compound:
                for interaction in self.results_model.cluster_interactions(self.state, compound):
                    pose_id = interaction.pose_id
                    if pose_id is None:
                        try:
                            metadata = json.loads((interaction.analysis_root / f'cluster_{int(interaction.cluster_id):03d}' / 'cluster.json').read_text())
                            pose_id = int(metadata['representative_index']) + 1
                        except (OSError, ValueError, KeyError, TypeError):
                            continue
                    saved_poses.add((str(interaction.analysis_root), pose_id))
            self.pose_results.blockSignals(True)
            sorting = self.pose_results.isSortingEnabled()
            self.pose_results.setSortingEnabled(False)
            self.pose_results.setRowCount(len(rows))
            for row, (analysis, record) in enumerate(rows):
                site = analysis.parent.name if analysis.parent != compound else 'primary site'
                rank = ranking[(site, record.pose_id)]
                cnnscore, gnina_affinity, boltz_affinity = (rank['gnina_cnnscore'], rank['gnina_predicted_affinity_pk'],
                                                          rank['boltz2_predicted_site_pic50'])
                cnn_guide = 'consensus' if rank['pose_source'] == 'Boltz-2' else 'gnina'
                values = (
                    record.pose_id, record.cluster_id,
                    record.score_label if record.energy_kcal_per_mol is not None else '—',
                    "yes" if record.selected_cluster else "no",
                    record.seed if record.seed is not None else "NA",
                    record.conformer or "NA", record.model if record.model is not None else "NA",
                    'Saved' if (str(analysis), record.pose_id) in saved_poses else 'Not yet',
                    rank['site'], rank['rank'] if rank['rank'] is not None else '—', rank['ranking_basis'],
                    f'{cnnscore:.5f}' if cnnscore is not None else '—',
                    f'{gnina_affinity:.2f}' if gnina_affinity is not None else '—',
                    f'{boltz_affinity:.2f}' if boltz_affinity is not None else '—',
                )
                sortable_values = {0: record.pose_id, 1: record.cluster_id, 2: record.energy_kcal_per_mol,
                                   4: record.seed, 6: record.model, 9: rank['rank'], 11: cnnscore,
                                   12: gnina_affinity, 13: boltz_affinity}
                for column, value in enumerate(values):
                    item = (NumericTableItem if column in sortable_values else QtWidgets.QTableWidgetItem)(str(value))
                    if column in sortable_values:
                        item.setData(QtCore.Qt.ItemDataRole.UserRole + 1, sortable_values[column])
                    if column == 2:
                        item.setData(QtCore.Qt.ItemDataRole.UserRole + 2, record.score_label)
                        item.setToolTip(f"{rank['energy_scoring_function']} · {value}"
                                        if rank['energy_scoring_function'] else record.score_label)
                    if column in (9, 10, 11, 12, 13):
                        item.setToolTip(self.pose_results.horizontalHeaderItem(column).toolTip())
                    if column in (12, 13) and sortable_values[column] is not None:
                        font = item.font()
                        font.setUnderline(True)
                        item.setFont(font)
                        item.setForeground(self.pose_results.palette().link())
                        item.setToolTip(item.toolTip() + ' Click for the measured Ki comparison.')
                    if column == 7 and value == 'Saved':
                        item.setForeground(QtGui.QColor('#0759a6'))
                        font = item.font(); font.setBold(True); item.setFont(font)
                    if column in (2, 11):
                        mark_score(item, cnn_guide if column == 11 else native_guide,
                                   self.pose_results, sortable_values[column])
                    item.setData(QtCore.Qt.UserRole, (str(analysis), record.pose_id))
                    self.pose_results.setItem(row, column, item)
                set_confidence_cells(self.pose_results, row, 14, rank,
                                     leading.get((str(analysis), str(record.pose_id))))
                cluster_rank = rank['cluster_review_rank']
                cluster_text = str(cluster_rank) if cluster_rank is not None else '—'
                boltz_leader = str(cluster_rank) == '1' and rank['pose_source'] == 'Boltz-2'
                if boltz_leader:
                    cluster_text += '\nBoltz-2'
                cluster_cell = numeric_cell(cluster_rank, cluster_text)
                cluster_cell.setToolTip(self.pose_results.horizontalHeaderItem(16).toolTip())
                if boltz_leader:
                    cluster_cell.setToolTip('Consensus rank 1 · review this Boltz-2 pose on its predicted receptor.')
                self.pose_results.setItem(row, 16, cluster_cell)
                score = cnnscore if cnnscore is not None else record.energy_kcal_per_mol
                score_text = f'{cnnscore:.3f}' if cnnscore is not None else f'{score:g}' if score is not None else '—'
                if has_cnn_scores and cnnscore is None and score is not None:
                    score_text += '\nkcal/mol'
                score_cell = numeric_cell(score, score_text)
                score_cell.setToolTip(rank['ranking_basis'] + (' (kcal/mol)' if cnnscore is None and score is not None else ''))
                mark_score(score_cell, cnn_guide if cnnscore is not None else native_guide, self.pose_results, score)
                self.pose_results.setItem(row, 17, score_cell)
                self.pose_results.setItem(row, 18, QtWidgets.QTableWidgetItem(rank['pose_source'] or '—'))
            self.pose_results.setSortingEnabled(sorting)
            self.pose_results.blockSignals(False)
            self.pose_results.resizeColumnsToContents()
            restore = getattr(self, "_pose_selection_to_restore", None)
            if selected_keys or restore is not None:
                self.pose_results.blockSignals(True)
                for row in range(self.pose_results.rowCount()):
                    key = self.pose_results.item(row, 0).data(QtCore.Qt.UserRole)
                    if key in selected_keys or key == restore:
                        self.pose_results.selectionModel().select(self.pose_results.model().index(row, 0),
                            QtCore.QItemSelectionModel.SelectionFlag.Select | QtCore.QItemSelectionModel.SelectionFlag.Rows)
                self.pose_results.blockSignals(False)
            clusters = sorted({record.cluster_id for _analysis, record in rows})
            selected_cluster = self.pose_cluster_filter.currentData()
            self.pose_cluster_filter.blockSignals(True)
            self.pose_cluster_filter.clear()
            self.pose_cluster_filter.addItem("All clusters", None)
            for cluster_id in clusters:
                self.pose_cluster_filter.addItem(f"Cluster {cluster_id}", cluster_id)
            index = self.pose_cluster_filter.findData(selected_cluster)
            self.pose_cluster_filter.setCurrentIndex(max(0, index))
            self.pose_cluster_filter.blockSignals(False)
            self._apply_pose_cluster_filter()
            self.results_review_panel.update_result_columns()

        def _explain_predicted_affinity(self, item):
            column = item.column()
            if (column not in (12, 13) or item.text() == '—'
                    or QtWidgets.QApplication.keyboardModifiers() != QtCore.Qt.KeyboardModifier.NoModifier):
                return
            from .explanations import ExplanationWindow
            from .. import affinity_reference

            table = self.pose_results
            site = table.item(item.row(), 8).text()
            pose = table.item(item.row(), 0).text()
            if column == 12:
                estimate = f'{site} · Pose {pose} · GNINA predicted pK {item.text()}'
                meaning = affinity_reference.GNINA_NOTE
            else:
                estimate = f'{site} · Boltz-2 predicted pIC50 {item.text()}'
                meaning = affinity_reference.BOLTZ_NOTE
            if getattr(self, '_affinity_explanation', None) is None:
                self._affinity_explanation = ExplanationWindow('How to read predicted affinity', self)
                chart_path = Path(__file__).resolve().parents[1] / 'data/affinity_15pgdh_ki.png'
                chart = QtGui.QPixmap(str(chart_path))
                if not chart.isNull():
                    chart_label = QtWidgets.QLabel()
                    chart_label.setObjectName('affinity_measured_ki_chart')
                    chart_label.setAccessibleName('GNINA and Boltz-2 predictions versus measured Ki for 43 inhibitors')
                    chart_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
                    chart = chart.scaledToWidth(1280, QtCore.Qt.TransformationMode.SmoothTransformation)
                    chart.setDevicePixelRatio(2)
                    chart_label.setPixmap(chart)
                    self._affinity_explanation.layout().insertWidget(1, chart_label)
                    self._affinity_explanation.resize(690, 680)
            dialog = self._affinity_explanation
            dialog.set_content(
                f'{estimate}\n\n{meaning}\n\n{affinity_reference.PILOT_NOTES}',
                reference=(affinity_reference.PUBLICATION, affinity_reference.PUBLICATION_URL),
            )
            dialog.show()
            dialog.raise_()

        def _apply_pose_cluster_filter(self, *_args) -> None:
            cluster = self.pose_cluster_filter.currentData()
            for row in range(self.pose_results.rowCount()):
                item = self.pose_results.item(row, 1)
                self.pose_results.setRowHidden(row, cluster is not None and item is not None
                                               and int(item.text()) != int(cluster))

        def _expanded_pose_selection_changed(self) -> None:
            if self.pose_review_mode.currentData() != "all_poses":
                return
            selected = self.pose_results.selectionModel().selectedRows()
            if not selected:
                self._clear_inline_contacts()
                self.results_controller.clear()
                return
            if len(selected) > 1:
                selections = [self.pose_results.item(row.row(), 0).data(QtCore.Qt.ItemDataRole.UserRole) for row in selected]
                self._show_multiple_result_poses(selections)
                return
            self._multi_result_selection_active = False
            item = self.pose_results.item(selected[0].row(), 0)
            analysis_value, pose_id = item.data(QtCore.Qt.UserRole)
            analysis = Path(str(analysis_value))
            compound = self._selected_screening_compound()
            mirrored_selection = self._applying_session_selection
            cluster_id = int(self.pose_results.item(selected[0].row(), 1).text())
            if compound is not None and not mirrored_selection:
                site = analysis.parent.name if analysis.parent != compound else 'primary site'
                self.session.select_pose(
                    compound, analysis, cluster_id, int(pose_id), site=site,
                )
            row = selected[0].row()
            score = self.pose_results.item(row, 2)
            self._request_pose_interaction(analysis, int(pose_id), cluster_id,
                                           score.data(QtCore.Qt.ItemDataRole.UserRole + 2) or score.text(),
                                           mirrored_selection)

        def _request_pose_interaction(self, analysis, pose_id, cluster_id, score, mirrored_selection, *, force_plip=False):
            force_plip = force_plip or getattr(self, '_force_plip_for_selection', False)
            show_2d = getattr(self, 'show_2d_interactions', None)
            if show_2d is not None and not show_2d.isChecked() and not force_plip:
                self.results_controller.clear()
                self._cluster_interaction_pending = False
                cached = self.results_model.cached_pose_diagram(analysis, int(pose_id))
                if cached is not None:
                    self._sync_pose_if_connected(analysis, int(pose_id))
                else:
                    self._clear_inline_contacts()
                    adapter = getattr(self.viewer_coordinator, 'adapter', None)
                    if callable(getattr(adapter, 'show_multiple_review_poses', None)):
                        try:
                            adapter.show_multiple_review_poses([(analysis, int(pose_id))])
                        except (OSError, ValueError, RuntimeError) as exc:
                            self.viewer_status.setText(f'Could not display pose {pose_id}: {exc}')
                return
            compound = self._selected_screening_compound()
            decision = self.results_controller.select_pose(
                compound=compound.name if compound else "compound",
                site=analysis.parent.name, analysis_root=analysis, pose_id=int(pose_id),
                mirrored=mirrored_selection, host_available=self.host_controller.available,
                renderer_available=self.poseedit_runtime["status"] == "available",
            )
            key = self.begin_pose_interaction_loading(*decision.key)
            self.interaction_context.setText(
                f"Pose {pose_id} · Cluster {cluster_id} · {score}"
            )
            self.sync_pose_button.setEnabled(bool(
                self.viewer_coordinator and self.viewer_coordinator.connected
            ))
            if decision.action == "cached":
                self.complete_pose_interaction_loading(key, decision.diagram)
                if not mirrored_selection:
                    self._sync_pose_if_connected(analysis, int(pose_id))
            else:
                # The retained docking pose exists independently of PLIP. Show
                # it immediately, including when the analysis host is busy or
                # unavailable, instead of leaving the previous pose on screen.
                adapter = getattr(self.viewer_coordinator, 'adapter', None)
                if self.viewer_widget is not None and callable(getattr(adapter, 'show_multiple_review_poses', None)):
                    try:
                        adapter.show_multiple_review_poses([(analysis, int(pose_id))])
                    except (OSError, ValueError, RuntimeError) as exc:
                        self.viewer_status.setText(f'Could not display pose {pose_id}: {exc}')
                if not getattr(self, '_auto_plip_enabled', True) and not force_plip:
                    message = f'Automatic PLIP calculation is off for pose {pose_id}. Select Calculate PLIP to run it.'
                    self.interaction_diagram_view.setText(message)
                    if self.viewer_widget is not None:
                        self.linked_pose_panel.clear_pose(message)
                    return
                if decision.action == "wait":
                    self.interaction_diagram_view.setText(
                        f"Pose {pose_id} was selected in another window. "
                        "Waiting for its saved interaction files; no duplicate analysis was started."
                    )
                    return
                if decision.action == "host_unavailable":
                    message = f"Pose {pose_id} selected. Connect the application host to generate its local PLIP view."
                    self.interaction_diagram_view.setText(message)
                    if self.viewer_widget is not None:
                        self.linked_pose_panel.clear_pose(message)
                    return
                if decision.action == "renderer_unavailable":
                    message = (
                        f"Pose {pose_id} cannot be rendered yet. "
                        + self.poseedit_runtime["detail"]
                        + ". Run docking-universal runtime-inventory for resolved paths."
                    )
                    self.interaction_diagram_view.setText(message)
                    if self.viewer_widget is not None:
                        self.linked_pose_panel.clear_pose(message)
                    return
                from .ligand_library_panel import LibraryReadTask
                task = LibraryReadTask()
                self._ligand_read_tasks.add(task)
                revision = self.state.revision
                def started(response, error):
                    self._ligand_read_tasks.discard(task)
                    task.deleteLater()
                    if self.results_controller.pending_key != key:
                        return
                    if getattr(self, '_results_presentation_deferred', False):
                        result = response.get('result', {}) if isinstance(response, dict) else {}
                        self._pose_interaction_job_id = result.get('job_id')
                        self._pose_interaction_request_id = result.get('request_id')
                        return
                    if error:
                        detail = str(error).lower()
                        if 'active stage: pose_interaction' in detail or 'previous workflow is finishing its retained-output registration' in detail:
                            message = f'Waiting for the previous PLIP calculation to finish; pose {pose_id} will start automatically.'
                            self.interaction_diagram_view.setText(message)
                            if self.viewer_widget is not None:
                                self.linked_pose_panel.clear_pose(message)
                            def retry_when_available():
                                show_2d = getattr(self, 'show_2d_interactions', None)
                                if (self.results_controller.pending_key == key
                                        and not getattr(self, '_results_presentation_deferred', False)
                                        and (force_plip or getattr(self, '_auto_plip_enabled', True))
                                        and (force_plip or show_2d is None or show_2d.isChecked())):
                                    self._request_pose_interaction(analysis, pose_id, cluster_id, score, mirrored_selection, force_plip=force_plip)
                            QtCore.QTimer.singleShot(2000, retry_when_available)
                            return
                        message = f"Pose {pose_id} interaction analysis could not start: {error}"
                        self.statusBar().showMessage(message, 15000)
                        self.interaction_diagram_view.setText(message)
                        if self.viewer_widget is not None:
                            self.linked_pose_panel.clear_pose(message)
                        return
                    result = response.get('result', {}) if isinstance(response, dict) else {}
                    self._pose_interaction_job_id = result.get('job_id')
                    self._pose_interaction_request_id = result.get('request_id')
                    if result.get('cached') and result.get('diagram'):
                        self.complete_pose_interaction_loading(key, result['diagram'])
                    if result.get('cached') and result.get('diagram'):
                        self._sync_pose_if_connected(analysis, int(pose_id))
                task.finished.connect(started)
                task.start(lambda: self.host_controller.start_pose_interaction(analysis, int(pose_id), revision))

        def _sync_pose_if_connected(self, analysis: Path, pose_id: int) -> bool:
            if self.viewer_widget is not None:
                diagram = self.results_model.cached_pose_diagram(analysis, pose_id)
                if diagram is not None:
                    return self._present_linked_diagram(diagram)
            if not self.viewer_coordinator or not self.viewer_coordinator.connected:
                return False
            try:
                self.viewer_coordinator.show_pose(analysis, pose_id)
            except Exception as exc:
                self._viewer_failed(exc)
                return False
            self.viewer_status.setText(
                f"{getattr(self.viewer_coordinator, 'backend_name', 'PyMOL viewer')} synchronized "
                f"to retained pose {pose_id} — viewing does not imply approval"
            )
            self.session.set_viewer_state(
                connected=True,
                report_view_available=bool(
                    getattr(self.viewer_coordinator, "report_view_available", False)
                ),
                detail=self.viewer_status.text(),
                lifecycle="connected",
            )
            return True

        def sync_selected_pose_to_pymol(self) -> None:
            selected = self.pose_results.selectionModel().selectedRows()
            if not selected:
                QtWidgets.QMessageBox.warning(self, "Pose required", "Select a retained pose first.")
                return
            item = self.pose_results.item(selected[0].row(), 0)
            analysis, pose_id = item.data(QtCore.Qt.UserRole)
            self._sync_pose_if_connected(Path(str(analysis)), int(pose_id))

        def _refresh_pending_pose_interaction(self, state: StudyState) -> None:
            if getattr(self, '_results_presentation_deferred', False):
                return
            artifact = self.results_controller.completed_artifact(state)
            if artifact is not None:
                self.complete_pose_interaction_loading(
                    self.results_controller.pending_key, artifact.path,
                )
                self._pose_interaction_job_id = None
                self._pose_interaction_request_id = None
                self.statusBar().showMessage('PLIP interactions are ready for the selected pose.', 10000)
                return
            job_id = getattr(self, '_pose_interaction_job_id', None)
            request_id = getattr(self, '_pose_interaction_request_id', None)
            job = next((item for item in state.jobs if (job_id and item.id == job_id)
                        or (request_id and item.request_id == request_id)), None)
            if job and job.status.value in {'failed', 'cancelled', 'interrupted'}:
                message = f"2D interaction analysis {job.status.value}: {job.error or 'See Logs for details.'}"
                self.statusBar().showMessage(message, 15000)
                self.interaction_diagram_view.setText(message)
                if self.viewer_widget is not None:
                    self.linked_pose_panel.clear_pose(message)
                self._pose_interaction_job_id = None
                self._pose_interaction_request_id = None

        def _show_selected_interaction_diagram(self, *_args) -> None:
            path_value = self.interaction_diagram_choice.currentData()
            path = Path(str(path_value)) if path_value else None
            available = bool(path and path.is_file())
            compound = self._selected_screening_compound()
            if available and compound is not None and not self._applying_session_selection:
                matching = next((item for item in self.results_model.cluster_interactions(self.state, compound)
                                 if item.diagram == path), None)
                cluster = (matching.analysis_root / f'cluster_{int(matching.cluster_id):03d}'
                           if matching is not None else path.parent.parent)
                try:
                    cluster_id = int(cluster.name.removeprefix("cluster_"))
                except ValueError:
                    cluster_id = None
                if cluster_id is not None:
                    site_dir = cluster.parent.parent
                    site_label = site_dir.name if site_dir.name.startswith('site_') else 'primary site'
                    with QtCore.QSignalBlocker(self.cluster_comparison):
                        for row_index in range(self.cluster_comparison.rowCount()):
                            item = self.cluster_comparison.item(row_index, 0)
                            row_data = item.data(QtCore.Qt.ItemDataRole.UserRole)
                            if row_data.get('analysis') == str(cluster.parent) and str(row_data.get('cluster_id')).lstrip('0') == str(cluster_id):
                                self.cluster_comparison.selectRow(row_index)
                                break
                    self.session.select_cluster(
                        compound, cluster.parent, cluster_id, site=site_label,
                    )
            self._current_interaction_diagram = path if available else None
            self.open_interaction_diagram_button.setEnabled(available)
            self._interaction_source_pixmap = None
            self.interaction_diagram_view.clear()
            if not available:
                self._clear_inline_contacts()
                message = "Select a pose cluster. If it has no saved contacts, click Calculate PLIP for selected pose."
                if getattr(self, 'cluster_contact_controls', None) is not None:
                    self.cluster_contact_controls.hide()
                    if (getattr(self, '_linked_pose_active', False)
                            and getattr(self, '_paired_interaction_window', None) is None
                            and not getattr(self, '_evidence_2d_view', None)):
                        self.viewer_coordinator.adapter.clear_linked_contacts()
                        self._linked_pose_active = False
                if (self.viewer_widget is not None
                        and getattr(self, "_paired_interaction_window", None) is None
                        and not getattr(self, "_evidence_2d_record", None)
                        and not getattr(self, "_evidence_2d_view", None)):
                    self.linked_pose_panel.clear_pose(message)
                self.interaction_diagram_view.setText(message)
                return
            pixmap = QtGui.QPixmap(str(path))
            if pixmap.isNull():
                self._clear_inline_contacts()
                self.interaction_diagram_view.setText(f"Diagram could not be decoded: {path.name}")
                return
            self._display_interaction_pixmap(pixmap)
            if self.viewer_widget is not None:
                self._present_linked_diagram(path)

        def _activate_interaction_ligand(self) -> None:
            """Reveal the linked workspace before selecting the exact displayed ligand."""
            diagram = self._current_interaction_diagram
            if not diagram:
                return
            if self.viewer_widget is None:
                self.interaction_context.setText("Linked 2D/3D review requires the embedded structure viewer.")
                return
            if self._present_linked_diagram(diagram):
                try:
                    self.viewer_coordinator.adapter.center_review_ligand()
                except ValueError as exc:
                    self.interaction_context.setText(str(exc))

        def _present_linked_diagram(self, diagram, *, highlight=False):
            view = pose_view(Path(diagram))
            if view is None:
                self._clear_inline_contacts()
                self.linked_pose_panel.clear_pose("Exact 3D coordinates are unavailable for this diagram.")
                return False
            contacts = getattr(self, 'inline_contacts', None)
            if contacts is not None and getattr(self, '_workflow_target', None) == 'screening_results_dock':
                was_hidden = contacts.isHidden()
                had_rows = bool(contacts.table.rowCount())
                contacts.set_report(view.interactions, view.label, pose=view.ligand)
                has_rows = bool(contacts.table.rowCount())
                if was_hidden or has_rows != had_rows:
                    height = self.result_canvas_split.height()
                    preferred = contacts.minimumSizeHint().height()
                    if has_rows:
                        preferred = self.settings.value('review/contact_height', preferred, type=int)
                    contact_height = min(preferred, max(0, height - self.pose_split.minimumHeight()))
                    self.result_canvas_split.setSizes([height - contact_height, contact_height])
            if (getattr(self, "_linked_pose_active", False)
                    and self.linked_pose_panel.query == view and not highlight):
                return True
            reference = control_view(self.state)
            if reference and reference.receptor.read_bytes() != view.receptor.read_bytes():
                # An unaligned reference must never be overlaid on another receptor.
                reference = None
            self.linked_pose_panel.set_pose(view, reference)
            if not hasattr(self, 'show_2d_interactions') or self.show_2d_interactions.isChecked():
                self.linked_pose_panel.show()
                QtCore.QTimer.singleShot(0, self._fit_default_pose_split)
            return self._highlight_linked_ligand(view, highlight=highlight)

        def _clear_inline_contacts(self):
            contacts = getattr(self, 'inline_contacts', None)
            if contacts is not None:
                contacts.clear()

        def _center_result_contact(self, residue):
            view = self.linked_pose_panel.query
            adapter = getattr(self.viewer_coordinator, 'adapter', None)
            if view is None or getattr(adapter, 'review_pose', None) != Path(view.ligand).resolve():
                self.statusBar().showMessage('Load the selected pose in 3D before centering a contact.', 6000)
                return
            self._center_linked_residue(residue)

        def _center_linked_residue(self, residue):
            """Center a verified 2D residue in the embedded view."""
            if getattr(self, '_paired_interaction_window', None) is not None:
                return  # The full review has its own residue handler.
            try:
                self.viewer_coordinator.adapter.center_contact_residue(residue)
                self.linked_pose_panel.status.setText(
                    f"Centered on {residue['name']} {residue['chain']}:{residue['number']} · zoom unchanged")
            except (AttributeError, ValueError) as exc:
                self.linked_pose_panel.status.setText(f'Could not center the residue: {exc}')

        def _center_linked_pose_view(self, view):
            """Center the clicked diagram's ligand without opening another window."""
            if view is None or getattr(self, '_paired_interaction_window', None) is not None:
                # The full review has its own click handler for this same signal.
                return
            try:
                adapter = self.viewer_coordinator.adapter
                if not self.viewer_coordinator.connected:
                    adapter.launch()
                    self.viewer_coordinator.connected = True
                if getattr(adapter, 'review_pose', None) != Path(view.ligand).resolve():
                    styles, residues = adapter.show_linked_interactions(view)
                    self.cluster_contact_controls.set_contacts(styles, residues)
                    self._linked_pose_active = True
                adapter.center_review_ligand()
                self.linked_pose_panel.status.setText('Centered on the selected ligand · zoom unchanged')
            except Exception as exc:
                self.linked_pose_panel.status.setText(f'Could not center the ligand: {exc}')

        def _highlight_linked_ligand(self, view, *, highlight=True):
            if view == getattr(self, "_evidence_2d_view", None):
                return self._open_interaction_review(view)
            if getattr(self, "_paired_interaction_window", None) is not None:
                return self._open_interaction_review(view)
            if highlight:
                return self._open_interaction_review(view)
            try:
                adapter = self.viewer_coordinator.adapter
                if not self.viewer_coordinator.connected:
                    adapter.launch()
                # Use the exact representative report, not a report-level
                # overview or another cluster's contact record.
                try:
                    if getattr(self, '_detached_structure_window', None):
                        styles, residues = adapter.show_linked_interactions(view, focus_on_new_receptor=False)
                    else:
                        styles, residues = adapter.show_linked_interactions(view)
                    self.cluster_contact_controls.set_contacts(styles, residues)
                except (OSError, ValueError, ET.ParseError) as exc:
                    adapter.clear_linked_contacts()
                    self.cluster_contact_controls.unavailable(f'3D PLIP contacts unavailable for this pose: {exc}')
                self.viewer_coordinator.connected = True
                # A different site on the same receptor may be far from the
                # old camera. Center its recorded box (or its pose if the
                # retained box is unavailable), without changing zoom.
                ligand = Path(view.ligand)
                site_dir = next((p for p in ligand.parents if re.fullmatch(r'site_\d+', p.name)), None)
                site_key = str(site_dir) if site_dir else str(ligand.parent.parent)
                previous_site = getattr(self, '_linked_result_site', None)
                if site_key != previous_site and not getattr(self, '_detached_structure_window', None):
                    animate = previous_site is not None and self.smooth_site_pan.isChecked()
                    centered = False
                    if previous_site is not None and site_dir:
                        try:
                            manifest = json.loads((site_dir.parent / 'screen_manifest.json').read_text())
                            number = int(site_dir.name.split('_')[1])
                            record = next(item for item in manifest['boxes'] if int(item['site_number']) == number)
                            values = {}
                            for line in Path(record['box']).read_text().splitlines():
                                if '=' in line:
                                    key, value = line.split('=', 1)
                                    values[key.strip()] = value.strip()
                            center = [float(values[f'center_{axis}'].strip()) for axis in 'xyz']
                            adapter.center_review_point(center, animate=animate)
                            centered = True
                        except (OSError, ValueError, KeyError, StopIteration, TypeError):
                            pass
                    if not centered:
                        adapter.center_review_ligand(animate=animate)
                    self._linked_result_site = site_key
            except Exception as exc:
                self.linked_pose_panel.status.setText(f"3D ligand could not be displayed: {exc}")
                return False
            self._linked_pose_active = True
            self.linked_pose_panel.status.setText(view.label)
            self._show_embedded_viewer()
            return True

        def _export_ligand_comparison(self):
            from tempfile import TemporaryDirectory
            panel = self.linked_pose_panel
            if panel.query is None or panel.reference is None:
                return
            destination, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Save comparison report", "ligand-comparison.html", "HTML report (*.html)",
            )
            if not destination:
                return
            adapter = self.viewer_coordinator.adapter
            camera = adapter.cmd.get_view()
            shown = adapter.review_pose
            try:
                with TemporaryDirectory(prefix="du-comparison-") as temporary:
                    renders = []
                    for index, item in enumerate((panel.query, panel.reference)):
                        adapter.show_linked_pose(item.ligand, item.receptor,
                                                 ligand_color=getattr(item, "ligand_color", "gray70"))
                        adapter.cmd.set_view(camera)
                        output = Path(temporary) / f"view-{index}.png"
                        adapter.cmd.png(str(output), width=1800, height=1400, ray=1, quiet=1)
                        renders.append(output)
                    write_comparison_report(destination, panel.query, panel.reference, *renders)
                panel.status.setText(f"Comparison report saved: {Path(destination).name}")
            except Exception as exc:
                panel.status.setText(f"Comparison report could not be saved: {exc}")
            finally:
                restore = panel.reference if shown == panel.reference.ligand else panel.query
                adapter.show_linked_pose(restore.ligand, restore.receptor,
                                         ligand_color=getattr(restore, "ligand_color", "gray70"))
                adapter.cmd.set_view(camera)

        def begin_pose_interaction_loading(self, compound: str, site: str, pose_id: int) -> tuple:
            """Clear stale imagery before an exact-pose PLIP request starts."""
            key = (str(compound), str(site), int(pose_id))
            self.results_controller.pending_key = key
            self._pose_interaction_job_id = None
            self._pose_interaction_request_id = None
            self._current_interaction_diagram = None
            self._clear_inline_contacts()
            if self.viewer_widget is not None:
                self.linked_pose_panel.clear_pose(f"Generating 2D interactions for pose {pose_id}…")
                if not hasattr(self, 'show_2d_interactions') or self.show_2d_interactions.isChecked():
                    self.linked_pose_panel.show()
            self._interaction_source_pixmap = None
            self.open_interaction_diagram_button.setEnabled(False)
            self.interaction_diagram_view.clear()
            self.interaction_diagram_view.setText(
                f"Generating PLIP interactions for pose {pose_id}…\n"
                "The 3D pose remains available while this analysis runs."
            )
            return key

        def complete_pose_interaction_loading(self, key: tuple, diagram: Path | str) -> bool:
            """Display a completed diagram only if its pose is still selected."""
            if not self.results_controller.accepts(key):
                return False
            path = Path(diagram)
            pixmap = QtGui.QPixmap(str(path)) if path.is_file() else QtGui.QPixmap()
            self.interaction_diagram_view.clear()
            if pixmap.isNull():
                self.interaction_diagram_view.setText(
                    f"PLIP interaction analysis did not produce a readable diagram for pose {key[2]}."
                )
                self.open_interaction_diagram_button.setEnabled(False)
                return False
            self._display_interaction_pixmap(pixmap)
            self._current_interaction_diagram = path
            if self.viewer_widget is not None:
                self._present_linked_diagram(path)
            self.open_interaction_diagram_button.setEnabled(True)
            return True

        def _display_interaction_pixmap(self, pixmap) -> None:
            self._interaction_source_pixmap = pixmap
            self.interaction_diagram_view.setText("")
            self._interaction_zoom_changed()

        def _interaction_zoom_changed(self, *_args) -> None:
            pixmap = self._interaction_source_pixmap
            if pixmap is None or pixmap.isNull():
                return
            percent = int(self.interaction_zoom.currentData() or 0)
            if percent == 0:
                self.interaction_scroll.setWidgetResizable(True)
                viewport = self.interaction_scroll.viewport().size()
                width = max(520, viewport.width() - 8)
                height = max(320, viewport.height() - 8)
                shown = pixmap.scaled(
                    width, height, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation,
                )
                self.interaction_diagram_view.setPixmap(shown)
                return
            self.interaction_scroll.setWidgetResizable(False)
            shown = pixmap.scaled(
                max(1, pixmap.width() * percent // 100),
                max(1, pixmap.height() * percent // 100),
                QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation,
            )
            self.interaction_diagram_view.setPixmap(shown)
            self.interaction_diagram_view.resize(shown.size())

        def _report_pdf_quality(self):
            return 'high-resolution' if self.settings.value('reports/full_resolution', False, type=bool) else 'compressed'

        def _add_report_menu(self, button, open_report):
            menu = QtWidgets.QMenu(button)
            menu.addAction('Open saved PDF', lambda: open_report())
            menu.addAction('Export PDF', lambda: open_report(self._report_pdf_quality()))
            menu.addSeparator()
            menu.addAction(self._full_resolution_pdf)
            menu.aboutToShow.connect(lambda: self._full_resolution_pdf.setChecked(
                self.settings.value('reports/full_resolution', False, type=bool)
            ))
            button.setMenu(menu)

        def _add_study_report_choices(self, menu):
            before = next(action for action in menu.actions() if action.isSeparator())
            full = QtGui.QAction('Export full study PDF', menu)
            full.triggered.connect(lambda: self.open_screening_report(self._report_pdf_quality(), full_study=True))
            menu.insertAction(before, full)
            control = QtWidgets.QMenu('Control report', menu)
            control.addAction('Open saved PDF', lambda: self.open_control_report())
            control.addAction('Export PDF', lambda: self.open_control_report(self._report_pdf_quality()))
            menu.insertMenu(before, control)
            menu.aboutToShow.connect(lambda: control.menuAction().setVisible(
                self._control_report_path() is not None
            ))

        def _control_report_path(self):
            output = self.state.workflow_data.get("latest_control_output")
            report_folder = (Path(output) / "report").resolve() if output else None
            return next((Path(item.path) for item in reversed(self.state.artifacts)
                         if (item.kind == 'control_report' or
                             (item.kind == 'final_report' and report_folder
                              and Path(item.path).parent.resolve() == report_folder))
                         and Path(item.path).is_file()), None)

        def open_control_report(self, quality=None):
            path = self._control_report_path()
            if path:
                self._open_or_export_report(path, quality)

        def _report_export_runtime(self):
            python = getattr(self.host_client, 'python_executable', None)
            if python is None:
                QtWidgets.QMessageBox.warning(self, 'PDF export unavailable', 'The scientific environment is not connected.')
                return None
            return python, Path(__file__).resolve().parents[2] / 'docking-universal-pdf-report.py'

        def _start_report_export(self, operation):
            from .ligand_library_panel import LibraryReadTask
            task = LibraryReadTask()
            self._ligand_read_tasks.add(task)
            self.statusBar().showMessage('Preparing PDF export…')

            def finished(result, error):
                self._ligand_read_tasks.discard(task)
                task.deleteLater()
                if error:
                    self.statusBar().showMessage('PDF export failed.', 10000)
                    QtWidgets.QMessageBox.warning(self, 'Report unavailable', str(error))
                    return
                self.statusBar().showMessage('PDF export complete.', 10000)
                for path in result:
                    self._open_path(path)

            task.finished.connect(finished)
            task.start(operation)

        def _open_or_export_report(self, source, quality, *, full_study=False):
            if quality is None:
                self._open_path(source)
                return
            from ..services.run_reports import export_report
            runtime = self._report_export_runtime()
            if runtime is None:
                return
            suffix = f'full-study-{quality}' if full_study else quality
            destination, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, 'Export PDF', str(source.with_stem(f'{source.stem}-{suffix}')), 'PDF files (*.pdf)',
            )
            if destination:
                self._start_report_export(lambda: [
                    export_report(source, destination, *runtime, quality, full_study=full_study),
                ])

        def choose_run_reports(self):
            from ..services.run_reports import (
                available_run_reports, combine_run_sections, build_merged_report, export_report, export_run_sections,
            )
            from .run_report_selector import RunReportSelector
            runs = available_run_reports(self.state)
            if not runs:
                QtWidgets.QMessageBox.information(self, 'No screening reports', 'No completed screening reports are available in this project yet.')
                return
            compound = self._selected_screening_compound()
            current = Path(compound).parent.parent.resolve() if compound else None
            dialog = RunReportSelector(runs, current, self, default_quality=self._report_pdf_quality())
            if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return
            selected = dialog.selected_runs()
            mode, quality = dialog.mode.currentData(), dialog.quality.currentData()
            reports = [item['report'] for item in selected]
            if mode == 'individual':
                if quality == 'saved':
                    for report in reports:
                        self._open_path(report)
                    return
                if len(reports) == 1:
                    self._open_or_export_report(reports[0], quality)
                    return
                runtime = self._report_export_runtime()
                if runtime is None:
                    return
                folder = QtWidgets.QFileDialog.getExistingDirectory(self, 'Save individual PDFs', str(Path.home() / 'Documents'))
                if not folder:
                    return
                destinations = [Path(folder) / f'{i:02d}-{report.stem}-{quality}.pdf'
                                for i, report in enumerate(reports, 1)]
                if any(path.exists() for path in destinations):
                    QtWidgets.QMessageBox.warning(self, 'Choose another folder', 'This folder already contains a PDF with one of the export names.')
                    return
                self._start_report_export(lambda: [
                    export_report(report, destination, *runtime, quality)
                    for report, destination in zip(reports, destinations)
                ])
                return
            path, _ = QtWidgets.QFileDialog.getSaveFileName(self, 'Save selected-run report',
                str(Path.home() / 'Documents' / ('combined-screening-report.pdf' if mode == 'merged' else 'screening-run-sections.pdf')), 'PDF files (*.pdf)')
            if not path:
                return
            protected = {item['report'].resolve() for item in runs} | {
                Path(item.path).resolve() for item in self.state.artifacts if item.kind == 'screening_report'}
            if Path(path).expanduser().resolve() in protected:
                QtWidgets.QMessageBox.warning(self, 'Choose a new file', 'A retained run report cannot be overwritten. Choose another filename.')
                return
            if quality == 'saved':
                operation = lambda: [combine_run_sections(reports, path)]
            else:
                runtime = self._report_export_runtime()
                if runtime is None:
                    return
                if mode == 'merged':
                    roots = [item['root'] for item in selected]
                    operation = lambda: [build_merged_report(roots, reports, path, *runtime, quality=quality)]
                else:
                    operation = lambda: [export_run_sections(reports, path, *runtime, quality)]
            self._start_report_export(operation)

        def open_screening_report(self, quality=None, *, full_study=False) -> None:
            reports = [artifact for artifact in self.state.artifacts
                       if artifact.kind == 'screening_report' and Path(artifact.path).is_file()]
            compound = self._selected_screening_compound()
            root = (Path(compound).parent.parent if compound is not None else
                    Path(self.state.workflow_data.get('latest_screening_output') or '.'))
            report = next((item for item in reversed(reports)
                           if Path(item.path).parent.parent.resolve() == root.resolve()), None)
            if report is None and compound is None:
                report = reports[-1] if reports else None
            if report:
                path = Path(report.path)
                try:
                    receipt = json.loads((path.parent / 'compound_display_names.json').read_text())
                    corrected = str(receipt.get('corrected_report') or '')
                    if corrected and Path(corrected).name == corrected and corrected.lower().endswith('.pdf'):
                        replacement = path.parent / corrected
                        if replacement.is_file():
                            path = replacement
                except (OSError, ValueError, AttributeError):
                    pass
                if full_study:
                    self._open_or_export_report(path, quality, full_study=True)
                else:
                    self._open_or_export_report(path, quality)

        def open_selected_pose_session(self) -> None:
            rows = self.screening_results.selectionModel().selectedRows()
            if not rows:
                QtWidgets.QMessageBox.warning(
                    self, "Compound required", "Select a screened compound first.",
                )
                return
            item = self.screening_results.item(rows[0].row(), 0)
            compound = Path(str(item.data(QtCore.Qt.UserRole)))
            session = next((path for path in sorted(compound.glob("**/*.pse")) if path.is_file()), None)
            if session is None:
                QtWidgets.QMessageBox.warning(
                    self, "Pose session unavailable",
                    "No retained PyMOL pose session is available for this compound and analysis level.",
                )
                return
            self._open_path(session)

        def open_selected_interaction_diagram(self) -> None:
            path = self._current_interaction_diagram
            if not path or not path.is_file():
                QtWidgets.QMessageBox.warning(
                    self, "Interaction diagram unavailable",
                    "Select a compound and an available cluster interaction diagram first.",
                )
                return
            view = pose_view(Path(path))
            if view is not None:
                self._open_interaction_review(view)

        def open_artifact(self, item) -> None:
            path = Path(str(item.data(QtCore.Qt.UserRole) or ""))
            if not path.is_file():
                QtWidgets.QMessageBox.warning(self, "Artifact unavailable", f"Artifact does not exist: {path}")
                return
            self._open_path(path)

        def _open_path(self, path: Path) -> None:
            if path.suffix.lower() in {'.png', '.jpg', '.jpeg', '.svg', '.webp', '.tif', '.tiff'}:
                QtWidgets.QMessageBox.information(
                    self, "Figures are in reports",
                    "Open the study report to view static figures. Use the linked 2D/3D review for interactions.",
                )
                return
            if not QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(path.resolve()))):
                QtWidgets.QMessageBox.warning(self, "Artifact could not be opened", str(path))

        def show_scientific_detail(self) -> None:
            self.workflow_detail_dock.show()
            if self.workflow_detail_dock.isFloating():
                self.workflow_detail_dock.raise_()
                self.workflow_detail_dock.activateWindow()

        def _render_events(self, *_args) -> None:
            if not hasattr(self, "state"):
                return
            self.scientific_detail_panel.render(self.state)

        def set_canvas_focus_mode(self, enabled: bool) -> None:
            """Give figures or the live structure the full workspace on demand."""
            for dock in (
                self.workflow_navigation_dock,
                self.study_setup_dock,
                self.pocket_evidence_dock,
            ):
                dock.setVisible(not enabled)
            self.focus_canvas_action.setText(
                "Show workflow panels" if enabled else "Focus canvas"
            )
            if not enabled:
                self._stabilize_workflow_rail()
                self.resizeDocks(
                    [self.pocket_evidence_dock], [self._default_evidence_width],
                    QtCore.Qt.Orientation.Horizontal,
                )

        def _poll_refresh(self) -> None:
            if getattr(self, '_starting_control', False) or getattr(self, '_starting_protocol', False) or getattr(self, '_starting_screening', False):
                return
            self.workspace_controller.poll()

        def _fit_workspace_to_display(self, available=None) -> None:
            """Keep the window frame inside the screen's Qt logical work area."""
            if available is None:
                screen = self.screen()
                if screen is None:
                    return
                available = screen.availableGeometry().size()
            frame = self.frameGeometry().size() - self.size()
            # Before the window is shown, Qt may not know the title bar size.
            width = max(1, available.width() - max(0, frame.width()))
            height = max(1, available.height() - max(28, frame.height()))
            self.setMinimumSize(min(1100, width), min(700, height))
            if not self.isMaximized() and not self.isFullScreen():
                self.resize(min(self.width(), width), min(self.height(), height))

        def _workspace_screen_changed(self, screen) -> None:
            if self._workspace_screen is not screen:
                if self._workspace_screen is not None:
                    try:
                        self._workspace_screen.availableGeometryChanged.disconnect(self._workspace_geometry_changed)
                    except (TypeError, RuntimeError):
                        pass
                self._workspace_screen = screen
                if screen is not None:
                    screen.availableGeometryChanged.connect(self._workspace_geometry_changed)
            self._fit_workspace_to_display()

        def _workspace_geometry_changed(self, geometry) -> None:
            self._fit_workspace_to_display(geometry.size())

        def resizeEvent(self, event) -> None:
            super().resizeEvent(event)
            if hasattr(self, 'workspace_controller'):
                QtCore.QTimer.singleShot(0, self._update_compact_workspace)

        def showEvent(self, event) -> None:
            super().showEvent(event)
            handle = self.windowHandle()
            if handle is not None and self._workspace_handle is not handle:
                self._workspace_handle = handle
                handle.screenChanged.connect(self._workspace_screen_changed)
            self._workspace_screen_changed(self.screen())
            self.workspace_controller.shown()
            QtCore.QTimer.singleShot(0, self._update_compact_workspace)
            QtCore.QTimer.singleShot(0, self._fit_pocket_evidence_height)
            from .branding import hide_macos_services
            QtCore.QTimer.singleShot(0, hide_macos_services)
            QtCore.QTimer.singleShot(0, self._poll_refresh)
            QtCore.QTimer.singleShot(0, self._offer_experimental_sites)
            self._schedule_initial_candidate_review()

        def hideEvent(self, event) -> None:
            super().hideEvent(event)
            # Stop immediately rather than waiting for the next timer tick;
            # a busy event loop can defer that tick after the window is hidden.
            if hasattr(self, 'workspace_controller'):
                self.workspace_controller.closed()

        def close_for_study_switch(self) -> None:
            self._switching_study = True
            try:
                self.close()
            finally:
                self._switching_study = False

        def closeEvent(self, event) -> None:
            if getattr(self, "session", None) and getattr(self.session, "reference_dock_process", None) is not None:
                self.statusBar().showMessage("Wait for the reference ligand comparison to finish before closing.")
                event.ignore()
                return
            if getattr(self, '_pocket_approval_pending', False):
                self.statusBar().showMessage('Docking regions are still saving. Wait for the save before closing.')
                event.ignore()
                return
            if getattr(self, '_starting_control', False) or getattr(self, '_starting_protocol', False) or getattr(self, '_starting_screening', False):
                self.statusBar().showMessage('The workflow is still starting. Wait for its status before closing.')
                event.ignore()
                return
            if self._mac_assistant is not None:
                self._mac_assistant.close()
            if self._screen_help is not None:
                self._screen_help.close()
            if self._site_expansion_dialog is not None:
                self._site_expansion_dialog.close()
            if self._input_preview_dialog is not None:
                self._input_preview_dialog.close()
            self._close_interaction_review()
            panel = getattr(self, "linked_pose_panel", None)
            if panel is not None and panel._detached_window is not None:
                panel._detached_window.close()
            if self._detached_structure_window is not None:
                self._detached_structure_window.close()
            self.workspace_controller.save_layout()
            try:
                latest = self.store.load(self.study_id)
                active = latest.active_job
            except (FileNotFoundError, ValueError):
                latest = None
                active = None
            batch_active = bool(active and active.request_id and active.request_id.startswith("batch-"))
            switching = getattr(self, "_switching_study", False)
            batch_running = not switching and any(
                job.status.value == "running" and job.request_id and job.request_id.startswith("batch-")
                for state in self.store.list_studies() if (job := state.active_job)
            )
            if batch_running or (active and active.status.value == "running" and not (batch_active and switching)):
                if self._exit_after_cancel:
                    event.ignore()
                    return
                message = QtWidgets.QMessageBox(self)
                message.setIcon(QtWidgets.QMessageBox.Warning)
                message.setWindowTitle("Batch docking is still running" if batch_running else "Scientific stage is still running")
                message.setText("Docking Universal cannot continue scientific work in the background yet.")
                message.setInformativeText(
                    "Stopping the running jobs leaves the waiting jobs in the queue." if batch_running
                    else "Cancel the active stage and exit, or return to the run."
                )
                cancel_and_exit = message.addButton(
                    "Stop jobs and exit" if batch_running else "Cancel stage and exit",
                    QtWidgets.QMessageBox.DestructiveRole,
                )
                return_to_run = message.addButton(
                    "Return to run", QtWidgets.QMessageBox.RejectRole,
                )
                message.setDefaultButton(return_to_run)
                message.exec()
                if message.clickedButton() is not cancel_and_exit:
                    event.ignore()
                    return
                try:
                    if batch_running:
                        self.host_client.request(self.study_id, "batch_screening_stop_running", {})
                    else:
                        self.host_controller.cancel_active_job(latest.revision, active.id)
                except Exception as exc:
                    QtWidgets.QMessageBox.critical(self, "Cancellation could not be requested", str(exc))
                    event.ignore()
                    return
                if not batch_running:
                    self._exit_after_cancel = True
                    self.statusBar().showMessage("Cancelling the active stage before exit…")
                    event.ignore()
                    return
            process = getattr(self, "_evidence_2d_process", None)
            if process and process.state() != QtCore.QProcess.ProcessState.NotRunning:
                process.terminate()
                if not process.waitForFinished(5000):
                    process.kill()
                    process.waitForFinished(1000)
            self._close_evidence_render_progress()
            self.receptor_surface_control.stop()
            process = getattr(self, '_pocket_space_process', None)
            if process and process.state() != QtCore.QProcess.ProcessState.NotRunning:
                process.terminate()
                if not process.waitForFinished(5000):
                    process.kill()
                    process.waitForFinished(1000)
            self.workspace_controller.closed()
            self._save_form_values()
            super().closeEvent(event)
else:
    class StudyWindow:  # pragma: no cover
        def __init__(self, *_args, **_kwargs):
            require_qt()
