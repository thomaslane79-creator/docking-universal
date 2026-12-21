"""Passive, independently testable forms for the three workflow stages."""

from __future__ import annotations

from dataclasses import dataclass
import sys

from .qt import QtCore, QtWidgets
from .protocol_help import INLINE_HELP, SETTINGS_HELP, settings_guide_html
from .docking_methods import DOCKING_ENGINES, POSE_RANKING_METHODS, SCREENING_ENGINES, MethodChooser
from .explanations import ExplanationLabel, ExplanationWindow
from .score_help import ScoreHelp, mark_score
from ..score_guidance import energy_guide
from .navigation_table import enable_table_sorting, numeric_cell
from ..reproducibility import DOCKING_REPRODUCIBILITY_NOTICE


REPRODUCIBILITY_SUMMARY = 'Scores and poses can differ across operating systems and software, even with the same seed.'


def _path_row(field, button_text):
    row = QtWidgets.QWidget()
    layout = QtWidgets.QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    button = QtWidgets.QPushButton(button_text)
    layout.addWidget(field)
    layout.addWidget(button)
    return row, button


@dataclass(frozen=True)
class PreparationValues:
    receptor: str
    output_directory: str
    site_mode: str
    ligand_resname: str
    ligand_identity: dict[str, str]
    pocket_engine: str
    pdb_pocket_evidence: str
    pathway: str = "exploratory"
    predict_pockets_with_ligand: bool = False


class StudySetupPanel(QtWidgets.QWidget):
    chooseProtocolRequested = QtCore.pyqtSignal()
    reviewProtocolRequested = QtCore.pyqtSignal()
    chooseInputRequested = QtCore.pyqtSignal()
    fetchInputRequested = QtCore.pyqtSignal()
    detectLigandsRequested = QtCore.pyqtSignal()
    previewInputRequested = QtCore.pyqtSignal()
    previewMoleculeRequested = QtCore.pyqtSignal()
    chooseOutputRequested = QtCore.pyqtSignal()
    prepareRequested = QtCore.pyqtSignal()
    cancelRequested = QtCore.pyqtSignal()
    reviewModelChangesRequested = QtCore.pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("study_setup_panel")
        self._locked = False
        self._native_control_supported = True
        self._native_ligand_prediction_supported = True
        form = QtWidgets.QFormLayout(self)
        self._form = form
        self.input_pdb = QtWidgets.QLineEdit()
        self.input_pdb.setPlaceholderText("Local .cif/.mmCIF/.pdb path or RCSB ID, e.g. 2R8N")
        self.output_directory = QtWidgets.QLineEdit()
        self.output_directory.setPlaceholderText("Choose where this study will be saved")
        form.setFieldGrowthPolicy(QtWidgets.QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setRowWrapPolicy(QtWidgets.QFormLayout.RowWrapPolicy.WrapLongRows)
        self.pathway = QtWidgets.QComboBox(self)
        self.pathway.addItem("Exploratory — no redocking control", "exploratory")
        self.pathway.addItem("Redock experimental ligand — recommended when available", "control")
        self.pathway.addItem("Use a saved protocol", "reuse")
        self.pathway.setToolTip(
            "Redocking is recommended when a suitable experimental bound ligand is available: "
            "it checks whether the protocol can recover that known pose. "
            "Leave redocking unchecked to save a protocol without this control; it remains explicitly exploratory and unvalidated by pose recovery."
        )
        # Keep the stable serialized pathway for the controller, not a visible
        # menu of combinations. Independent analysis options own the visible UI.
        self.pathway.hide()
        self.study_source = QtWidgets.QComboBox()
        self.study_source.addItem("New study from a structure", "structure")
        self.study_source.addItem("Use a saved protocol", "reuse")
        self.redock_ligand = QtWidgets.QCheckBox("Redock experimental ligand (recommended when available)")
        self.redock_ligand.setObjectName("redock_experimental_ligand")
        self.redock_ligand.setToolTip(self.pathway.toolTip())
        self.redock_note = ExplanationLabel('', 'Experimental pose recovery', self.pathway.toolTip() +
            '\n\nTests recovery of the selected experimental ligand after site review. '
            'Evidence lookup and additional-pocket prediction are separate choices.')
        self.protocol_bundle = QtWidgets.QLineEdit()
        self.protocol_bundle.setPlaceholderText("Choose a saved .duprotocol bundle")
        protocol_row, protocol_button = _path_row(self.protocol_bundle, "Browse…")
        self.protocol_note = ExplanationLabel(
            'Reuse the saved receptor, regions and settings. Review before importing.',
            'Using a saved protocol',
            "Reuse the saved receptor, docking regions, program and settings without preparing them again. "
            "Review the verified bundle before importing. Exploratory protocols remain exploratory; "
            "importing is not a new pose-recovery control. Select compounds in Screen ligands next."
        )
        self.protocol_note.setWordWrap(True)
        self.review_protocol_button = QtWidgets.QPushButton("Review imported settings…")
        self.review_protocol_button.clicked.connect(self.reviewProtocolRequested)
        protocol_button.clicked.connect(self.chooseProtocolRequested)
        self.site_mode = QtWidgets.QComboBox()
        self.site_mode.addItem("Predicted pockets", "pockets")
        self.site_mode.addItem("Selected bound ligand", "ligand")
        self.site_mode.addItem("Related PDB ligands only", "related_ligands")
        self.site_guidance_note = ExplanationLabel(
            'Starting point only. Review and approve one or more docking regions.',
            'Choosing docking regions',
            "Use a selected bound ligand when you want to examine its known site. "
            "Related PDB ligands can suggest sites when your input has no suitable ligand. "
            "Run pocket prediction when you want to look for additional sites on the prepared receptor.\n\n"
            "Review the evidence and approve the regions you want to dock. "
            "A broad box can cover more than one plausible placement."
        )
        self.site_guidance_note.setWordWrap(True)
        self.site_mode.setToolTip(self.site_guidance_note.details_text)
        self.pocket_engine = QtWidgets.QComboBox()
        self.pocket_engine.addItem("Automatic capability selection", "auto")
        self.pocket_engine.addItem("P2Rank — primary", "p2rank")
        self.pocket_engine.addItem("fpocket — fallback", "fpocket")
        self.predict_with_ligand = QtWidgets.QCheckBox("Predict additional pockets")
        self.predict_with_ligand.setToolTip(
            "Runs the selected pocket detector (Automatic prefers P2Rank) on the prepared receptor without the ligand. "
            "The exact bound-ligand site remains available separately, without an invented prediction score. "
            "Recommended for reviewing alternative sites, but not required to use the known ligand site. "
            "Leave unchecked to skip prediction: related-structure ligand locations still provide selectable boxes. "
            "Review and choose one or more regions before docking. Prediction is local; public-PDB lookup is independent."
        )
        self.predict_with_ligand.toggled.connect(self._update_mode)
        self.control_engine = MethodChooser(
            DOCKING_ENGINES, "Comparing docking engines", "Compare engines…",
            context="Redock a known ligand to check whether this engine and its settings recover the experimental pose.",
        )
        self.control_engine.note.setObjectName("control_explain_engine")
        self.control_tier = QtWidgets.QComboBox()
        for label, value in (
            ("Standard control (5 seeds)", "quick"), ("Repeatability (5 seeds)", "repeatability"),
            ("Broader search", "broader"), ("More conformers", "conformers"),
            ("Robust sampling", "robust"),
        ):
            self.control_tier.addItem(label, value)
        self.control_tier.setToolTip('Each control runs at least five independent seeds so it can meet the approval requirement. AutoDock-GPU uses 20 genetic runs per seed for standard and repeatability, 40 for broader and more-conformers, and 60 for robust sampling. Vina exhaustiveness does not apply to AD4.')
        self.pdb_evidence = QtWidgets.QCheckBox(
            "Search related public PDB structures (recommended; internet required)"
        )
        self.pdb_evidence.setChecked(True)
        self.pdb_evidence.setToolTip(
            "Sends the receptor protein sequence to RCSB PDB; no receptor coordinates, docked pose or screening ligand is shared. "
            "Recommended for finding other experimentally observed ligand sites. "
            "Uncheck for local-only evidence review. This controls evidence lookup only; structure and chemistry downloads are separate."
        )
        self.pdb_search_scope = QtWidgets.QComboBox()
        self.pdb_search_scope.addItem('All matching structures', 'related-structures')
        self.pdb_search_scope.addItem('First 50 matching structures · faster, incomplete', 'limited-structures')
        self.pdb_search_scope.setToolTip('A limited search may miss relevant ligand evidence.')
        self.pdb_backbone_rmsd = QtWidgets.QDoubleSpinBox()
        self.pdb_backbone_rmsd.setRange(0.1, 20.0)
        self.pdb_backbone_rmsd.setDecimals(2)
        self.pdb_backbone_rmsd.setSingleStep(0.1)
        self.pdb_backbone_rmsd.setSuffix(' Å')
        self.pdb_backbone_rmsd.setValue(2.5)
        rmsd_explanation = (
            "The app aligns each matching PDB chain to the receptor and measures the root-mean-square "
            "distance between paired Cα backbone atoms, in ångströms. Even chains with the same "
            "sequence can have different 3D conformations.\n\n"
            "A lower cutoff requires a closer structural match. A higher cutoff lets more structures "
            "through to ligand-evidence review and may help identify the general site. "
            "The default for new GUI studies is 2.50 Å. This setting applies to the backbone match. "
            "Docked-pose RMSD is a separate measurement."
        )
        self.pdb_backbone_rmsd.setToolTip('Maximum Cα backbone RMSD for related PDB structures.')
        self.pdb_backbone_rmsd_help = ExplanationLabel(
            '', 'Maximum backbone RMSD', rmsd_explanation,
        )
        self.pdb_backbone_rmsd_help.setAccessibleName('Explain maximum backbone RMSD')
        self.pdb_backbone_rmsd_help.setObjectName('pdb_backbone_rmsd_help')
        self.pdb_backbone_rmsd_help.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Preferred,
        )
        self.pdb_evidence_note = ExplanationLabel(
            '', 'Public PDB evidence and privacy',
            self.pdb_evidence.toolTip() + '\n\n' + rmsd_explanation,
        )
        self.pdb_evidence_note.setToolTip(self.pdb_evidence.toolTip())
        self.pdb_evidence.toggled.connect(self._update_evidence_note)
        self._update_evidence_note()
        self.ligand_resname = QtWidgets.QComboBox()
        self.ligand_resname.setEditable(True)
        self.ligand_resname.setPlaceholderText("Detect from the selected structure or enter a residue name")
        self.deposited_evidence = QtWidgets.QLabel(
            "Choose a PDBx/mmCIF structure to review deposited assembly and ligand evidence."
        )
        self.deposited_evidence.setWordWrap(True)
        self.deposited_evidence.setObjectName("deposited_coordinate_evidence")
        self.deposited_evidence.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.deposited_evidence_details = QtWidgets.QPushButton("Full deposited evidence…")
        self.deposited_evidence_details.setEnabled(False)
        self.deposited_evidence_details.hide()
        self._coordinate_evidence_record = None
        self._deposited_evidence_window = None
        input_row, input_button = _path_row(self.input_pdb, "Browse…")
        self.fetch_button = QtWidgets.QPushButton("Fetch RCSB ID")
        self.fetch_button.setObjectName("fetch_rcsb_pdb_button")
        input_row.layout().addWidget(self.fetch_button)
        self.preview_input_button = QtWidgets.QPushButton("Inspect molecules in 3D…")
        self.preview_input_button.setObjectName("preview_input_structure_button")
        self.preview_input_button.setEnabled(False)
        self.preview_input_button.setToolTip("Choose or download a receptor structure to preview its original coordinates.")
        self.preview_input_button.clicked.connect(self.previewInputRequested)
        self.preview_molecule_button = QtWidgets.QPushButton("Inspect molecules in 2D…")
        self.preview_molecule_button.setObjectName("preview_molecule_2d_button")
        self.preview_molecule_button.setToolTip("Draw a local SDF/MOL file or SMILES without a PDB lookup or changing study inputs.")
        self.preview_molecule_button.clicked.connect(self.previewMoleculeRequested)
        self.preview_options = QtWidgets.QWidget()
        preview_layout = QtWidgets.QHBoxLayout(self.preview_options)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        preview_layout.addWidget(self.preview_input_button)
        preview_layout.addWidget(self.preview_molecule_button)
        output_row, output_button = _path_row(self.output_directory, "Browse…")
        ligand_row = QtWidgets.QWidget()
        ligand_layout = QtWidgets.QHBoxLayout(ligand_row)
        ligand_layout.setContentsMargins(0, 0, 0, 0)
        ligand_layout.addWidget(self.ligand_resname)
        self.detect_ligands_button = QtWidgets.QPushButton("Detect from structure")
        self.detect_ligands_button.setObjectName("detect_bound_ligands_button")
        ligand_layout.addWidget(self.detect_ligands_button)
        self.prepare_button = QtWidgets.QPushButton("Prepare receptor and detect pockets")
        self.prepare_button.setObjectName("start_preparation_button")
        self.cancel_button = QtWidgets.QPushButton("Cancel active stage")
        self.cancel_button.setObjectName("cancel_job_button")
        self.cancel_button.hide()
        self.review_failed_button = QtWidgets.QPushButton('Review unsupported components…')
        self.review_failed_button.setObjectName('review_failed_preparation_components_button')
        self.review_failed_button.setToolTip(
            'Preview exact exclusions, alternate locations and the preparation backend before retrying. '
            'No component is selected for removal automatically. The original input and retained control settings stay recorded; '
            'changes and their location relative to generated docking boxes remain flagged.')
        self.review_failed_button.hide()
        buttons = QtWidgets.QVBoxLayout()
        buttons.addWidget(self.prepare_button)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.review_failed_button)
        self.lock_notice = QtWidgets.QLabel(
            "This setup is part of the retained study record. Create a new study to change it."
        )
        self.lock_notice.setWordWrap(True)
        self.lock_notice.setStyleSheet(
            "padding: 7px; background: palette(alternate-base); font-weight: 600;"
        )
        self.lock_notice.hide()
        form.addRow(self.lock_notice)
        form.addRow("Receptor structure", input_row)
        form.addRow("Study output directory", output_row)
        form.addRow(self.preview_options)
        self.molecule_preview_slot = QtWidgets.QWidget()
        slot_layout = QtWidgets.QVBoxLayout(self.molecule_preview_slot)
        slot_layout.setContentsMargins(0, 0, 0, 0)
        form.addRow(self.molecule_preview_slot)
        form.addRow("Deposited structure", self.deposited_evidence)
        form.addRow("", self.deposited_evidence_details)
        form.addRow("Study source", self.study_source)
        form.addRow("Pose-recovery check", self.redock_ligand)
        form.addRow(self.redock_note)
        form.addRow("Saved protocol", protocol_row)
        form.addRow(self.protocol_note)
        form.addRow(self.review_protocol_button)
        form.addRow("Starting point for site review", self.site_mode)
        form.addRow(self.site_guidance_note)
        form.addRow("Pocket detector", self.pocket_engine)
        form.addRow("Additional site discovery", self.predict_with_ligand)
        form.addRow("Experimental evidence", self.pdb_evidence)
        form.addRow("Search scope", self.pdb_search_scope)
        self.pdb_backbone_rmsd_row = QtWidgets.QWidget()
        rmsd_row = QtWidgets.QHBoxLayout(self.pdb_backbone_rmsd_row)
        rmsd_row.setContentsMargins(0, 0, 0, 0)
        rmsd_row.setSpacing(10)
        rmsd_row.addWidget(self.pdb_backbone_rmsd)
        rmsd_row.addWidget(self.pdb_backbone_rmsd_help)
        rmsd_row.addStretch(1)
        rmsd_label = QtWidgets.QLabel('Maximum backbone RMSD')
        rmsd_label.setBuddy(self.pdb_backbone_rmsd)
        form.addRow(rmsd_label, self.pdb_backbone_rmsd_row)
        form.addRow(self.pdb_evidence_note)
        form.addRow("Bound ligand", ligand_row)
        form.addRow("Control docking engine", self.control_engine)
        form.addRow(self.control_engine.note)
        form.addRow("Initial control sampling", self.control_tier)
        self.reproducibility_notice = ExplanationLabel(REPRODUCIBILITY_SUMMARY,
            'Comparing docking runs across systems', DOCKING_REPRODUCIBILITY_NOTICE)
        self.reproducibility_notice.setObjectName('control_reproducibility_notice')
        self.reproducibility_notice.setWordWrap(True)
        form.addRow(self.reproducibility_notice)
        form.addRow(buttons)
        QtWidgets.QWidget.setTabOrder(self.input_pdb, input_button)
        QtWidgets.QWidget.setTabOrder(input_button, self.fetch_button)
        QtWidgets.QWidget.setTabOrder(self.fetch_button, self.output_directory)
        QtWidgets.QWidget.setTabOrder(self.output_directory, output_button)
        input_button.clicked.connect(self.chooseInputRequested)
        self.fetch_button.clicked.connect(self.fetchInputRequested)
        self.detect_ligands_button.clicked.connect(self.detectLigandsRequested)
        output_button.clicked.connect(self.chooseOutputRequested)
        self.prepare_button.clicked.connect(self.prepareRequested)
        self.cancel_button.clicked.connect(self.cancelRequested)
        self.review_failed_button.clicked.connect(self.reviewModelChangesRequested)
        self.site_mode.currentIndexChanged.connect(self._update_mode)
        self.pocket_engine.currentIndexChanged.connect(self._update_mode)
        self.pathway.currentIndexChanged.connect(self._update_mode)
        self.study_source.currentIndexChanged.connect(self._source_changed)
        self.redock_ligand.toggled.connect(self._redocking_changed)
        self.deposited_evidence_details.clicked.connect(self.show_deposited_evidence_details)
        self.output_directory.textChanged.connect(self._update_download_availability)
        self._update_download_availability()
        self._update_mode()

    def _update_download_availability(self):
        ready = bool(self.output_directory.text().strip()) and not self._locked
        self.fetch_button.setEnabled(ready)
        self.fetch_button.setToolTip(
            "Download the structure into this study’s inputs folder."
            if ready else "Enter a PDB ID to suggest an output folder."
        )

    def _source_changed(self):
        pathway = "reuse" if self.study_source.currentData() == "reuse" else (
            "control" if self.redock_ligand.isChecked() else "exploratory"
        )
        self.pathway.setCurrentIndex(self.pathway.findData(pathway))

    def _redocking_changed(self):
        if self.study_source.currentData() != "reuse":
            pathway = "control" if self.redock_ligand.isChecked() else "exploratory"
            self.pathway.setCurrentIndex(self.pathway.findData(pathway))

    def _update_evidence_note(self):
        self.pdb_search_scope.setEnabled(self.pdb_evidence.isChecked() and not getattr(self, '_locked', False))
        self.pdb_backbone_rmsd.setEnabled(self.pdb_search_scope.isEnabled())
        self.pdb_evidence_note.setText(
            "Sends the receptor protein sequence to RCSB PDB. Uncheck for local-only evidence."
            if self.pdb_evidence.isChecked() else
            "Local-only evidence: public PDB search is off; additional evidence may be missing."
        )

    def set_coordinate_evidence(self, record) -> None:
        from ..services.coordinate_evidence import evidence_summary, evidence_lines

        self._coordinate_evidence_record = record
        self.deposited_evidence_details.setEnabled(bool(record))
        # QFormLayout hides rows by taking their items out of active layout.
        # Showing only the button leaves it unmanaged at its default geometry
        # (a large overlapping rectangle on macOS). Restore the whole row.
        self._form.setRowVisible(
            self.deposited_evidence_details,
            bool(record) and self.pathway.currentData() != "reuse",
        )
        if record:
            summary = evidence_summary(record)
            polymers = sum(item.get('type') == 'polymer' for item in summary['chain_entities'])
            chains = f'{polymers} polymer chains' if summary['chain_entities'] else 'Chain count unrecorded'
            assemblies = len(summary['assemblies'])
            self.deposited_evidence.setText(
                f"{chains} · {len(summary['ligands'])} annotated ligand/additive instances · "
                f"{assemblies} assembly annotation{'s' if assemblies != 1 else ''}. Supplied coordinates only.")
            if self._deposited_evidence_window is not None:
                self._deposited_evidence_window.set_content('\n\n'.join(evidence_lines(record, detailed=True)))
        else:
            self.deposited_evidence.setText(
                "Load or download a structure above to review its assembly and deposited components."
            )
            if self._deposited_evidence_window is not None:
                self._deposited_evidence_window.close()

    def show_deposited_evidence_details(self) -> None:
        if not self._coordinate_evidence_record:
            return
        from ..services.coordinate_evidence import evidence_lines

        if self._deposited_evidence_window is None:
            self._deposited_evidence_window = ExplanationWindow('Deposited structure evidence', self)
        dialog = self._deposited_evidence_window
        dialog.set_content("\n\n".join(evidence_lines(self._coordinate_evidence_record, detailed=True)))
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def set_locked(self, locked: bool) -> None:
        self._locked = locked
        self.lock_notice.setVisible(locked)
        for widget in (
            self.input_pdb, self.output_directory, self.site_mode,
            self.pathway, self.study_source, self.redock_ligand,
            self.pocket_engine, self.predict_with_ligand, self.pdb_evidence, self.ligand_resname,
            self.control_engine, self.control_tier,
            self.protocol_bundle,
            self.detect_ligands_button, self.fetch_button, self.prepare_button,
        ):
            widget.setEnabled(not locked)
        # Browse buttons live in row containers; disabling the complete panel
        # would also hide retained values from keyboard selection/copying.
        for button in self.findChildren(QtWidgets.QPushButton):
            if self.molecule_preview_slot.isAncestorOf(button):
                continue  # Read-only inspection has its own reference-action gate.
            if (button not in (self.cancel_button, self.preview_input_button, self.preview_molecule_button)
                    and button.window() == self.window()):
                button.setEnabled(not locked)
        self.deposited_evidence_details.setEnabled(bool(self._coordinate_evidence_record))
        self.review_protocol_button.setEnabled(locked)
        self._update_mode()
        self._update_download_availability()

    def set_native_capabilities(self, runtime) -> None:
        self._native_control_supported = runtime.get("known_ligand_control_supported", True)
        self._native_ligand_prediction_supported = "ligand" in runtime.get("supported_site_modes", ["pockets", "ligand"])
        if not self._native_control_supported:
            self.redock_ligand.setToolTip("Known-ligand control is awaiting native Windows acceptance; it is not silently replaced by exploratory docking.")
        self._update_mode()

    def _update_mode(self):
        reuse = self.pathway.currentData() == "reuse"
        control = self.pathway.currentData() == "control"
        # Restoring a locked/older study must synchronize the checkboxes without
        # emitting a fresh scientific request or changing its retained choices.
        with QtCore.QSignalBlocker(self.study_source):
            self.study_source.setCurrentIndex(self.study_source.findData("reuse" if reuse else "structure"))
        if not reuse:
            with QtCore.QSignalBlocker(self.redock_ligand):
                self.redock_ligand.setChecked(control)
        if control:
            with QtCore.QSignalBlocker(self.site_mode):
                self.site_mode.setCurrentIndex(self.site_mode.findData("ligand"))
        self._form.setRowVisible(self.redock_ligand, not reuse)
        self._form.setRowVisible(self.redock_note, not reuse)
        self.redock_ligand.setEnabled(not reuse and not self._locked and self._native_control_supported)
        self.redock_note.setText(
            "Tests recovery of the selected experimental pose after site review."
            if control else
            "Exploratory protocol: no experimental pose-recovery control."
        )
        related_only = not reuse and not control and self.site_mode.currentData() == 'related_ligands'
        related_index = self.site_mode.findData('related_ligands')
        self.site_mode.model().item(related_index).setEnabled(getattr(self, '_coordinate_review_supported', False))
        if related_only:
            self.pdb_evidence.setChecked(True)
        ligand_site = not reuse and (control or self.site_mode.currentData() == "ligand")
        self._form.setRowVisible(self.protocol_bundle.parentWidget(), reuse)
        self._form.setRowVisible(self.protocol_note, reuse)
        self._form.setRowVisible(self.review_protocol_button, reuse and self._locked)
        for widget in (self.output_directory.parentWidget(), self.input_pdb.parentWidget(),
                       self.deposited_evidence):
            self._form.setRowVisible(widget, not reuse)
        self._form.setRowVisible(self.deposited_evidence_details, not reuse and bool(self._coordinate_evidence_record))
        self._form.setRowVisible(self.preview_options, False)
        self._form.setRowVisible(self.molecule_preview_slot, not reuse)
        self._form.setRowVisible(self.site_mode, not control and not reuse)
        self._form.setRowVisible(self.site_guidance_note, not reuse)
        self.site_guidance_note.set_content(
            "The deposited reference ligand identifies the first site to review. You can approve one or more regions."
            if control else "Starting point only. Review and approve one or more docking regions.",
            self.site_guidance_note.details_text,
        )
        self._form.setRowVisible(self.predict_with_ligand, ligand_site)
        prediction = not related_only and (not ligand_site or self.predict_with_ligand.isChecked())
        self._form.setRowVisible(self.pocket_engine, not reuse and prediction)
        for widget in (self.pdb_evidence, self.pdb_search_scope,
                       self.pdb_backbone_rmsd_row, self.pdb_evidence_note):
            self._form.setRowVisible(widget, not reuse)
        for widget in (self.control_engine, self.control_engine.note, self.control_tier):
            self._form.setRowVisible(widget, control)
        self._form.setRowVisible(self.reproducibility_notice, control)
        # The visual molecule inspector owns selection. Keep this exact-identity
        # field for existing draft/control serialization, without a second menu.
        self._form.setRowVisible(self.ligand_resname.parentWidget(), False)
        self.site_mode.setEnabled(not control and not self._locked)
        self.pdb_search_scope.setEnabled(not reuse and self.pdb_evidence.isChecked() and not self._locked)
        self.pdb_backbone_rmsd.setEnabled(self.pdb_search_scope.isEnabled())
        self.pocket_engine.setEnabled(not reuse and prediction and not self._locked)
        self.predict_with_ligand.setEnabled(ligand_site and not self._locked and self._native_ligand_prediction_supported)
        self.pdb_evidence.setEnabled(not reuse and not related_only and not self._locked)
        self.control_engine.setEnabled(control and not self._locked)
        self.control_tier.setEnabled(control and not self._locked)
        self.ligand_resname.setEnabled(ligand_site and not self._locked)
        self.detect_ligands_button.setEnabled(ligand_site and not self._locked)
        self.prepare_button.setText(
            "Review and import protocol" if reuse else
            "Prepare and review sites before control" if control else
            'Find and review docking regions' if self.uses_coordinate_site_review() else
            "Prepare receptor and detect pockets"
        )

    def uses_coordinate_site_review(self):
        if not getattr(self, '_coordinate_review_supported', False) or self.pathway.currentData() == 'control':
            return False
        if self.site_mode.currentData() == 'related_ligands':
            return True
        if self.site_mode.currentData() == 'ligand' and not self.predict_with_ligand.isChecked():
            return True
        detector = self.pocket_engine.currentData()
        return detector == 'p2rank' or (detector == 'auto' and getattr(self, '_coordinate_p2rank_available', True))

    def ligand_value(self):
        data = self.ligand_resname.currentData()
        if isinstance(data, dict):
            return str(data.get("resname", "")).strip().upper()
        return str(data).strip() if data else self.ligand_resname.currentText().strip().upper()

    def ligand_identity(self):
        data = self.ligand_resname.currentData()
        return dict(data) if isinstance(data, dict) else {}

    def values(self):
        return PreparationValues(
            self.input_pdb.text().strip(), self.output_directory.text().strip(),
            self.site_mode.currentData(), self.ligand_value(),
            self.ligand_identity(),
            self.pocket_engine.currentData(),
            self.pdb_search_scope.currentData() if self.pdb_evidence.isChecked() else "off",
            self.pathway.currentData(),
            self.predict_with_ligand.isChecked() and (self.pathway.currentData() == "control" or self.site_mode.currentData() == "ligand"),
        )


class ProtocolImportDialog(QtWidgets.QDialog):
    """Read-only settings review; accepting imports, never starts screening."""

    def __init__(self, preview, parent=None, *, read_only=False):
        super().__init__(parent)
        from ..reporting import protocol_summary_rows
        from ..services.protein_identity import target_identity_text
        from docking_universal_bundle import protocol_type_label
        self.setObjectName("protocol_import_review")
        self.setWindowTitle("Review saved protocol")
        self.resize(720, 560)
        layout = QtWidgets.QVBoxLayout(self)
        identity = preview.get('target_identity') or {}
        target, species = target_identity_text(identity, str(preview['target']))
        title = QtWidgets.QLabel(target)
        title.setWordWrap(True)
        layout.addWidget(title)
        if identity.get('proteins'):
            organism = QtWidgets.QLabel("Source species: " + species)
            organism.setWordWrap(True)
            layout.addWidget(organism)
        authority = QtWidgets.QLabel(protocol_type_label(preview['protocol_type']) +
            f" · {preview['region_count']} locked docking region(s)")
        layout.addWidget(authority)
        note = ExplanationLabel(
            'Exploratory protocol: no passed pose-recovery control. Screening requires explicit approval.'
            if preview['exploratory_authorization_required'] else
            'Passed pose-recovery control retained. Import does not repeat or extend that test.',
            'What protocol import preserves',
            "Import keeps the saved receptor, regions, docking program and settings unchanged. "
            "It does not prepare the receptor or start docking. " +
            ("This is exploratory: it has not passed a bound-ligand pose-recovery control. "
             "Screening will require your explicit exploratory-use approval."
             if preview['exploratory_authorization_required'] else
             "The bundle records a passed pose-recovery control; import does not repeat or extend that test.")
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        rows = protocol_summary_rows(preview['engine'], {}, preview['parameters'])
        table = QtWidgets.QTableWidget(len(rows) - 1, 2)
        table.setHorizontalHeaderLabels(rows[0])
        table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        for row, values in enumerate(rows[1:]):
            for column, value in enumerate(values):
                table.setItem(row, column, numeric_cell(value) if column == 1 else QtWidgets.QTableWidgetItem(str(value)))
        enable_table_sorting(table)
        layout.addWidget(table, 1)
        verification = ExplanationLabel(
            f"{preview['verified_files']} files verified. Import saves a study-owned copy.",
            'Protocol file verification',
            f"Verified {preview['verified_files']} retained files. A study-owned copy is saved on import. "
            "Integrity checks detect changed files; they do not establish scientific correctness."
        )
        verification.setWordWrap(True)
        layout.addWidget(verification)
        if preview.get('site_reference_warning'):
            warning = QtWidgets.QPlainTextEdit()
            warning.setObjectName('protocol_site_reference_warning')
            warning.setReadOnly(True)
            warning.setPlainText('Reviewed incomplete site reference\n' + preview['site_reference_warning'])
            warning.setFixedHeight(warning.fontMetrics().lineSpacing() * 5 + 16)
            warning.setStyleSheet('QPlainTextEdit {background:#fff1b8;color:#392600;border:1px solid #a85b00;}')
            layout.addWidget(warning)
        if preview.get('receptor_modification_warning'):
            record = preview['receptor_modification_warning']
            summary = (record.get('summary') or 'Recorded receptor changes require review of the retained inventory.'
                       if isinstance(record, dict) else str(record))
            high = isinstance(record, dict) and record.get('severity') == 'high'
            warning = QtWidgets.QPlainTextEdit()
            warning.setObjectName('protocol_model_change_warning')
            warning.setReadOnly(True)
            warning.setPlainText(('High-severity receptor-model warning' if high else 'Receptor-model warning') + '\n' + summary)
            warning.setFixedHeight(warning.fontMetrics().lineSpacing() * 5 + 16)
            warning.setStyleSheet('QPlainTextEdit {background:#fff1b8;color:#392600;border:1px solid #a85b00;}'
                                 if not high else 'QPlainTextEdit {background:#fff0f0;color:#651919;border:1px solid #a52222;}')
            warning.setToolTip('The complete model-change inventory remains in the imported bundle. Import does not validate the altered model or approve screening.')
            layout.addWidget(warning)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Close if read_only else
            QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        if not read_only:
            buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Ok).setText("Import saved protocol")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class PreparationProgressPanel(QtWidgets.QWidget):
    """Readable live/retained account of receptor preparation and site detection."""

    cancelRequested = QtCore.pyqtSignal()
    logsRequested = QtCore.pyqtSignal()
    artifactsRequested = QtCore.pyqtSignal()
    reviewModelChangesRequested = QtCore.pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("preparation_progress_panel")
        layout = QtWidgets.QVBoxLayout(self)
        self.heading = QtWidgets.QLabel("Prepare the receptor and gather site evidence")
        self.heading.setStyleSheet("font-size: 16px; font-weight: 700;")
        self.status = QtWidgets.QLabel("Preparation has not started.")
        self.status.setWordWrap(True)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setFormat("Not started")
        self.operations = ExplanationLabel(
            'Prepare the receptor, find sites and gather evidence; then pause for review.',
            'What preparation does',
            "This stage validates the selected structure, prepares the receptor, runs the "
            "selected pocket detector, constructs docking boxes, and gathers related-structure "
            "evidence before pausing for scientific review."
        )
        self.operations.setWordWrap(True)
        self.summary = QtWidgets.QPlainTextEdit()
        self.summary.setReadOnly(True)
        self.summary.setPlaceholderText("Retained preparation outputs will appear here.")
        buttons = QtWidgets.QHBoxLayout()
        self.cancel_button = QtWidgets.QPushButton("Cancel preparation")
        self.review_failed_button = QtWidgets.QPushButton('Review unsupported components…')
        self.review_failed_button.setObjectName('review_failed_preparation_from_progress')
        self.review_failed_button.setToolTip('Preview exact receptor changes before approving a new preparation attempt.')
        self.review_failed_button.hide()
        self.logs_button = QtWidgets.QPushButton("Show complete logs")
        self.artifacts_button = QtWidgets.QPushButton("Show study files")
        self.artifacts_button.setToolTip("Show saved reports, structures, logs and protocol files for this study")
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.review_failed_button)
        buttons.addStretch(1)
        buttons.addWidget(self.logs_button)
        buttons.addWidget(self.artifacts_button)
        layout.addWidget(self.heading)
        layout.addWidget(self.status)
        layout.addWidget(self.progress)
        layout.addWidget(self.operations)
        layout.addWidget(self.summary, 1)
        layout.addLayout(buttons)
        self.cancel_button.clicked.connect(self.cancelRequested)
        self.review_failed_button.clicked.connect(self.reviewModelChangesRequested)
        self.logs_button.clicked.connect(self.logsRequested)
        self.artifacts_button.clicked.connect(self.artifactsRequested)


class ProtocolFinalizationPanel(QtWidgets.QWidget):
    prepareReviewedRequested = QtCore.pyqtSignal()
    reviewModelChangesRequested = QtCore.pyqtSignal()
    chooseOutputRequested = QtCore.pyqtSignal()
    finalizeRequested = QtCore.pyqtSignal()
    openReportRequested = QtCore.pyqtSignal()
    openBundleRequested = QtCore.pyqtSignal()
    approvalChanged = QtCore.pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("protocol_finalization_panel")
        form = QtWidgets.QFormLayout(self)
        form.setFormAlignment(QtCore.Qt.AlignmentFlag.AlignTop)
        self._settings_guide = None
        self._control_mode = False
        self._awaiting_preparation = False
        self._reviewing_control = False
        self.introduction = QtWidgets.QLabel('Save a reusable protocol; this does not dock ligands now.')
        self.introduction.setWordWrap(True)
        self.change_sites_button = QtWidgets.QPushButton('Change approved docking sites')
        self.change_sites_button.setObjectName('change_approved_sites_button')
        self.change_sites_button.setToolTip('Return to site review. The previous approval remains in the study history.')
        self.change_sites_button.hide()
        self.guide_button = QtWidgets.QPushButton('Settings guide…')
        self.guide_button.setObjectName('protocol_settings_guide')
        self.guide_button.clicked.connect(lambda: self.show_settings_guide())
        introduction_row = QtWidgets.QHBoxLayout()
        introduction_row.addWidget(self.introduction, 1)
        introduction_row.addWidget(self.guide_button, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        form.addRow(introduction_row)
        form.addRow(self.change_sites_button)
        self.prepare_reviewed_button = QtWidgets.QPushButton('Prepare receptor')
        self.prepare_reviewed_button.setObjectName('prepare_reviewed_receptor_button')
        self.prepare_reviewed_button.setToolTip(
            'Pocket discovery uses coordinates, not force-field parameters. This next step attempts strict '
            'receptor preparation without predicting pockets again. A failure leaves your sites available for review; '
            'it never authorizes omission or repair of residues.')
        self.prepare_reviewed_button.clicked.connect(self.prepareReviewedRequested)
        self.prepare_reviewed_button.hide()
        form.addRow(self.prepare_reviewed_button)
        self.review_model_button = QtWidgets.QPushButton('Review an explicit receptor-model change…')
        self.review_model_button.setObjectName('review_receptor_model_changes_button')
        self.review_model_button.setToolTip('Preview exact component exclusions or alternate locations before a new strict preparation attempt. '
                                          'The original input, previous failures, reviewed boxes and model-change warnings are retained.')
        self.review_model_button.clicked.connect(self.reviewModelChangesRequested)
        self.review_model_button.hide()
        form.addRow(self.review_model_button)
        self.output_directory = QtWidgets.QLineEdit()
        output_row, output_button = _path_row(self.output_directory, "Browse…")
        self.engine = MethodChooser(SCREENING_ENGINES, "Comparing docking engines", "Compare engines…")
        self.ph = QtWidgets.QDoubleSpinBox(); self.ph.setRange(.1, 14); self.ph.setValue(7.4); self.ph.setDecimals(2)
        self.conformers = QtWidgets.QSpinBox(); self.conformers.setRange(1, 100); self.conformers.setValue(3)
        self.seeds = QtWidgets.QSpinBox(); self.seeds.setRange(1, 100); self.seeds.setValue(5)
        self.base_seed = QtWidgets.QSpinBox(); self.base_seed.setRange(0, 2_147_483_647); self.base_seed.setValue(20260808)
        self.exhaustiveness = QtWidgets.QSpinBox(); self.exhaustiveness.setRange(1, 4096); self.exhaustiveness.setValue(16)
        self.modes = QtWidgets.QSpinBox(); self.modes.setRange(1, 100); self.modes.setValue(15)
        self.energy_range = QtWidgets.QDoubleSpinBox(); self.energy_range.setRange(.1, 100); self.energy_range.setValue(8)
        self.ad4_runs = QtWidgets.QSpinBox(); self.ad4_runs.setRange(1,100); self.ad4_runs.setValue(20)
        self.ad4_heuristic_cap = QtWidgets.QSpinBox(); self.ad4_heuristic_cap.setRange(1000,100_000_000); self.ad4_heuristic_cap.setValue(12_000_000)
        self.approval = QtWidgets.QCheckBox("Approve exploratory use")
        self.approval.setObjectName("exploratory_protocol_approval")
        self.finalize_button = QtWidgets.QPushButton("Create reusable protocol and report"); self.finalize_button.setObjectName("start_protocol_finalization_button")
        self.open_report_button = QtWidgets.QPushButton("Open protocol report")
        self.open_bundle_button = QtWidgets.QPushButton("Open bundle location")
        actions = QtWidgets.QHBoxLayout(); actions.addWidget(self.open_report_button); actions.addWidget(self.open_bundle_button)
        self.status = QtWidgets.QLabel("Approve docking regions before finalizing the reusable protocol."); self.status.setWordWrap(True)
        self.help_buttons = {}
        self.inline_explanations = {}
        self._field_rows = {}
        self.settings_fields = QtWidgets.QWidget()
        settings_grid = QtWidgets.QGridLayout(self.settings_fields)
        settings_grid.setContentsMargins(0, 0, 0, 0)
        settings_grid.setColumnStretch(2, 1)
        settings_grid.setHorizontalSpacing(20)
        form.addRow(self.settings_fields)
        for key, widget in (('output_directory', output_row), ('engine', self.engine), ('ph', self.ph),
                            ('conformers', self.conformers), ('seeds', self.seeds), ('base_seed', self.base_seed),
                            ('exhaustiveness', self.exhaustiveness), ('modes', self.modes), ('energy_range', self.energy_range),
                            ('ad4_runs',self.ad4_runs),('ad4_heuristic_cap',self.ad4_heuristic_cap)):
            title, short, detail = SETTINGS_HELP[key]
            label_row = QtWidgets.QWidget()
            label_layout = QtWidgets.QHBoxLayout(label_row)
            label_layout.setContentsMargins(0, 0, 0, 0)
            label = QtWidgets.QLabel(title)
            label.setWordWrap(True)
            label.setBuddy(getattr(self, key))
            help_button = self._help_button(key)
            label_layout.addWidget(label)
            label_layout.addWidget(help_button)
            label_row.setMaximumWidth(250)
            widget.setMaximumWidth(300 if key == 'output_directory' else 190 if key == 'engine' else 140)
            if key == 'engine':
                explanation = self.engine.note
            else:
                explanation = QtWidgets.QLabel(INLINE_HELP[key])
                explanation.setWordWrap(True)
                explanation.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse |
                                                   QtCore.Qt.TextInteractionFlag.TextSelectableByKeyboard)
            explanation.setObjectName('protocol_explain_' + key)
            row = len(self.inline_explanations)
            settings_grid.addWidget(label_row, row, 0, QtCore.Qt.AlignmentFlag.AlignTop)
            settings_grid.addWidget(widget, row, 1, QtCore.Qt.AlignmentFlag.AlignTop)
            settings_grid.addWidget(explanation, row, 2)
            self.inline_explanations[key] = explanation
            self._field_rows[key]=(label_row,widget,explanation)
            field = getattr(self, key)
            if key != 'engine':
                field.setToolTip(short)
                field.setAccessibleDescription(short + ' ' + detail)
            field.setWhatsThis(short + '\n\n' + detail)
        self.workload_hint = QtWidgets.QLabel()
        self.workload_hint.setWordWrap(True)
        form.addRow(self.workload_hint)
        for field in (self.conformers, self.seeds, self.modes,self.ad4_runs):
            field.valueChanged.connect(self._update_workload_hint)
        self._update_workload_hint()
        self.approval_controls = QtWidgets.QWidget()
        approval_help = QtWidgets.QHBoxLayout(self.approval_controls)
        approval_help.setContentsMargins(0, 0, 0, 0)
        approval_help.addWidget(self.approval)
        approval_help.addWidget(self._help_button('approval'))
        approval_explanation = QtWidgets.QLabel(INLINE_HELP['approval'])
        approval_explanation.setObjectName('protocol_explain_approval')
        approval_explanation.setWordWrap(True)
        approval_help.addWidget(approval_explanation, 1)
        self.inline_explanations['approval'] = approval_explanation
        self.approval.setToolTip(SETTINGS_HELP['approval'][1])
        self.approval.setAccessibleDescription(SETTINGS_HELP['approval'][2])
        form.addRow(self.approval_controls); form.addRow(self.finalize_button)
        self.control_evidence = QtWidgets.QWidget()
        self.control_evidence.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Maximum)
        evidence = QtWidgets.QVBoxLayout(self.control_evidence)
        evidence.setContentsMargins(0, 0, 0, 0)
        self.control_seeds_label = QtWidgets.QLabel('Pose recovery by seed')
        evidence.addWidget(self.control_seeds_label)
        self.control_seed_table = QtWidgets.QTableWidget(0, 4)
        self.control_seed_table.setObjectName('control_seed_recovery_table')
        self.control_seed_table.setHorizontalHeaderLabels((
            'Seed', 'First pose RMSD (Å)', 'Best sampled RMSD (Å)', 'First pose score (kcal/mol)',
        ))
        self.control_seed_table.setToolTip(
            'RMSD is measured against the deposited pose. Best sampled RMSD can come from a different pose than the first-ranked score.')
        self.control_seed_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.control_seed_table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.control_seed_table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Stretch)
        enable_table_sorting(self.control_seed_table)
        self.control_score_help = ScoreHelp(self)
        self.control_score_help.connect_table(self.control_seed_table)
        evidence.addWidget(self.control_seed_table)
        self.control_contact_actions = QtWidgets.QWidget()
        contact_actions = QtWidgets.QHBoxLayout(self.control_contact_actions)
        contact_actions.setContentsMargins(0, 0, 0, 0)
        self.control_experimental_contacts = QtWidgets.QPushButton('Inspect deposited contacts…')
        self.control_docked_contacts = QtWidgets.QPushButton('Inspect lowest-energy pose contacts…')
        for button in (self.control_experimental_contacts, self.control_docked_contacts):
            contact_actions.addWidget(button)
        contact_actions.addStretch(1)
        evidence.addWidget(self.control_contact_actions)
        self._seed_rows = ()
        self.control_evidence.hide()
        form.addRow(self.control_evidence)
        form.addRow(actions); form.addRow(self.status)
        self.continue_screening_button = QtWidgets.QPushButton('Continue to screening')
        self.continue_screening_button.setObjectName('continue_screening_after_control')
        self.continue_screening_button.hide()
        form.addRow(self.continue_screening_button)
        output_button.clicked.connect(self.chooseOutputRequested); self.finalize_button.clicked.connect(self.finalizeRequested); self.open_report_button.clicked.connect(self.openReportRequested); self.open_bundle_button.clicked.connect(self.openBundleRequested); self.approval.toggled.connect(self.approvalChanged)
        self.engine.currentIndexChanged.connect(self._update_engine_fields)
        self._update_engine_fields()

    def set_control_evidence(self, rows, *, engine=None, experimental_contacts=False, docked_contacts=False):
        table = self.control_seed_table
        if (rows, engine) != self._seed_rows:
            self._seed_rows = rows, engine
            sorted_rows = table.isSortingEnabled()
            table.setSortingEnabled(False)
            table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                for column, value in enumerate(row):
                    label = '—' if value is None else f'{value:.0f}' if column == 0 else f'{value:.2f}'
                    item = numeric_cell(value, label)
                    if column == 3:
                        mark_score(item, energy_guide(engine), table, value)
                    table.setItem(index, column, item)
            table.setSortingEnabled(sorted_rows)
            table.setFixedHeight(table.horizontalHeader().sizeHint().height()
                                 + table.verticalHeader().defaultSectionSize() * min(len(rows), 6) + 4)
        table.setVisible(bool(rows))
        self.control_seeds_label.setVisible(bool(rows))
        self.control_experimental_contacts.setVisible(experimental_contacts)
        self.control_docked_contacts.setVisible(docked_contacts)
        self.control_contact_actions.setVisible(bool(experimental_contacts or docked_contacts))
        self.control_evidence.setVisible(bool(rows or experimental_contacts or docked_contacts))

    def _update_engine_fields(self):
        is_ad4=self.engine.currentData()=='adgpu'
        for key,widgets in self._field_rows.items():
            if key.startswith('ad4_') or key in ('exhaustiveness','modes','energy_range'):
                visible=is_ad4 if key.startswith('ad4_') else not is_ad4
                for widget in widgets:widget.setVisible(visible)
        if self._control_mode or self._awaiting_preparation or self._reviewing_control:
            for widgets in self._field_rows.values():
                for widget in widgets: widget.hide()
        self._update_workload_hint()

    def set_control_mode(self, active, description="", *, awaiting_preparation=False, reviewing_control=False):
        """Present the control launch or its completed result in stage four."""
        self._control_mode = bool(active)
        self._awaiting_preparation = awaiting_preparation
        self._reviewing_control = reviewing_control
        show_settings = not (active or awaiting_preparation or reviewing_control)
        self.settings_fields.setVisible(show_settings)
        self.approval_controls.setVisible(show_settings)
        for widgets in self._field_rows.values():
            for widget in widgets: widget.setVisible(show_settings)
        for widget in (self.approval, self.help_buttons['approval'],
                       self.inline_explanations['approval'], self.guide_button, self.workload_hint):
            widget.setVisible(show_settings)
        self.finalize_button.setVisible(not awaiting_preparation and not reviewing_control)
        self.continue_screening_button.setVisible(reviewing_control)
        self.introduction.setText(
            "Prepare the receptor using the reviewed docking regions. Protocol settings become available after preparation."
            if awaiting_preparation else description if active or reviewing_control else
            'Save a reusable protocol; this does not dock ligands now.')
        self.finalize_button.setText("Run reviewed known-ligand control" if active else "Create reusable protocol and report")
        if show_settings:
            self._update_engine_fields()

    def _help_button(self, key):
        button = QtWidgets.QToolButton()
        button.setText('?')
        button.setAccessibleName('Explain ' + SETTINGS_HELP[key][0])
        button.setToolTip('Explain ' + SETTINGS_HELP[key][0])
        button.setFixedSize(22, 22)
        button.clicked.connect(lambda: self.show_settings_guide(key))
        self.help_buttons[key] = button
        return button

    def _update_workload_hint(self):
        if self.engine.currentData()=='adgpu':
            self.workload_hint.setText(
                f'Per chemical state and approved site: up to {self.conformers.value()*self.seeds.value()} GPU repeats '
                f'({self.conformers.value()} shapes × {self.seeds.value()} seeds); {self.ad4_runs.value()} winners per repeat. '
                'Macrocycles/metals are unsupported.')
            return
        self.workload_hint.setText(
            f'Per chemical state and approved site: up to {self.conformers.value() * self.seeds.value()} docking runs '
            f'({self.conformers.value()} shapes × {self.seeds.value()} repeats); at most {self.modes.value()} poses per run.')

    def show_settings_guide(self, key=''):
        if self._settings_guide is None:
            self._settings_guide = QtWidgets.QDialog(self, QtCore.Qt.WindowType.Window)
            self._settings_guide.setWindowTitle('Protocol settings guide')
            self._settings_guide.resize(660, 620)
            layout = QtWidgets.QVBoxLayout(self._settings_guide)
            self._guide_text = QtWidgets.QTextBrowser()
            self._guide_text.setOpenExternalLinks(True)
            layout.addWidget(self._guide_text)
            close = QtWidgets.QPushButton('Close')
            close.clicked.connect(self._settings_guide.close)
            layout.addWidget(close)
        values = {name: getattr(self, name).value() for name in
                  ('ph', 'conformers', 'seeds', 'base_seed', 'exhaustiveness', 'modes', 'energy_range','ad4_runs','ad4_heuristic_cap')}
        values.update(output_directory=self.output_directory.text() or 'Not chosen',
                      engine=self.engine.currentText(), engine_key=self.engine.currentData(),
                      engine_guide=self.engine.note.details_text,
                      approval='Approved' if self.approval.isChecked() else 'Not approved')
        self._guide_text.setHtml(settings_guide_html(values))
        self._settings_guide.show()
        if key:
            self._guide_text.scrollToAnchor(key)
        self._settings_guide.raise_()


class ScreeningSetupPanel(QtWidgets.QWidget):
    chooseFileRequested = QtCore.pyqtSignal(); chooseDirectoryRequested = QtCore.pyqtSignal(); chooseOutputRequested = QtCore.pyqtSignal()
    previewRequested = QtCore.pyqtSignal(); runRequested = QtCore.pyqtSignal(); inputsChanged = QtCore.pyqtSignal(); approvalChanged = QtCore.pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("screening_setup_panel")
        form = QtWidgets.QFormLayout(self)
        self.ligands = QtWidgets.QLineEdit(); ligand_row = QtWidgets.QWidget(); ll = QtWidgets.QHBoxLayout(ligand_row); ll.setContentsMargins(0,0,0,0); ll.addWidget(self.ligands)
        file_button = QtWidgets.QPushButton("File…"); directory_button = QtWidgets.QPushButton("Folder…"); ll.addWidget(file_button); ll.addWidget(directory_button)
        file_button.setToolTip("Choose SDF/MOL or a CSV, TSV or XLSX SMILES table. Review and approve table columns before selecting compounds.")
        self.ligands.setPlaceholderText("SDF/MOL, CSV/TSV/XLSX SMILES table, or SDF/MOL folder")
        self.output = QtWidgets.QLineEdit(); output_row, output_button = _path_row(self.output, "Browse…")
        self.analysis = QtWidgets.QComboBox(); self.analysis.addItem("Representative poses + interactions", "representatives"); self.analysis.addItem("Cluster summary only", "summary"); self.analysis.addItem("Docking outputs only", "none")
        self.representatives = QtWidgets.QSpinBox(); self.representatives.setRange(1,100); self.representatives.setValue(3)
        self.cluster_rmsd = QtWidgets.QDoubleSpinBox(); self.cluster_rmsd.setRange(.1,20); self.cluster_rmsd.setValue(1.5); self.cluster_rmsd.setSuffix(" Å")
        self.cluster_preset = QtWidgets.QComboBox()
        self.cluster_preset.setObjectName('screening_cluster_preset')
        for title, cutoff in (('Tight (1.0 Å)', 1.0), ('Default (1.5 Å)', 1.5),
                              ('Loose (2.0 Å)', 2.0), ('Custom — edit cutoff', None)):
            self.cluster_preset.addItem(title, cutoff)
        self.cluster_preset.setCurrentIndex(1)
        self.cluster_rmsd.setObjectName('screening_cluster_cutoff')
        cluster_row = QtWidgets.QWidget()
        cluster_layout = QtWidgets.QHBoxLayout(cluster_row)
        cluster_layout.setContentsMargins(0, 0, 0, 0)
        cluster_layout.addWidget(self.cluster_preset, 1)
        cluster_layout.addWidget(self.cluster_rmsd)
        self.cpu = QtWidgets.QComboBox()
        self.cpu.setObjectName('screening_cpu_mode')
        self.cpu.addItem('Application default (recommended)', 'default')
        self.cpu.addItem('Automatic — engine decides', 'automatic')
        self.cpu.addItem('Custom thread count', 'custom')
        self.cpu_count = QtWidgets.QSpinBox()
        self.cpu_count.setObjectName('screening_cpu_count')
        self.cpu_count.setRange(1, 1024)
        self.cpu_count.setValue(8)
        self.cpu_count.setSuffix(' threads')
        self.cpu_count.setToolTip('Threads per docking search, not simultaneous compounds. Counts above eight are allowed but may not be faster.')
        self.cpu_count.hide()
        self._engine = 'vina'
        cpu_row = QtWidgets.QWidget()
        cpu_layout = QtWidgets.QVBoxLayout(cpu_row)
        cpu_layout.setContentsMargins(0, 0, 0, 0)
        cpu_layout.addWidget(self.cpu)
        cpu_layout.addWidget(self.cpu_count)
        self.stop_on_error = QtWidgets.QCheckBox("Stop the library after the first failed compound")
        self.approval = QtWidgets.QCheckBox("I authorize screening with this exploratory protocol"); self.approval.setObjectName("exploratory_screening_approval")
        self.preview_button = QtWidgets.QPushButton("Preview workload")
        self.preview_button.setToolTip('Estimate jobs before launch. Full chemistry validation occurs when screening starts.')
        self.run_button = QtWidgets.QPushButton("Run locked-protocol screening"); self.run_button.setObjectName("start_locked_screening_button")
        self.status = QtWidgets.QLabel("Finalize a reusable protocol, then select ligands and preview the workload."); self.status.setWordWrap(True)
        self.elapsed = QtWidgets.QLabel()
        self.elapsed.setObjectName('screening_elapsed_summary')
        self.elapsed.setWordWrap(True)
        self.elapsed.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse |
                                             QtCore.Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.elapsed.hide()
        form.addRow(self.elapsed)
        self.another_run_button = QtWidgets.QPushButton('Start another docking run…')
        self.another_run_button.setToolTip('Use the same compounds again or choose different compounds. Earlier runs are preserved.')
        self.another_run_button.hide()
        form.addRow(self.another_run_button)
        self.another_run_notice = QtWidgets.QLabel()
        self.another_run_notice.setWordWrap(True)
        self.another_run_notice.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.another_run_notice.hide()
        form.addRow(self.another_run_notice)
        form.addRow("Compound library", ligand_row)
        from .ligand_library_panel import LigandLibraryPanel
        self.library_panel = LigandLibraryPanel()
        form.addRow(self.library_panel)
        # A grid gives wrapping help its own height without making spin boxes
        # expand across the workspace or disturbing the molecule preview.
        settings_grid = QtWidgets.QGridLayout()
        settings_grid.setColumnStretch(2, 1)
        settings_grid.setHorizontalSpacing(20)
        self.inline_explanations = {}
        brief = {
            'output': 'Save this run’s results here; the protocol stays locked.',
            'analysis': 'Choose output detail; docking search is unchanged.',
            'cpu': 'Threads per search. More threads can be slower; compounds run sequentially.',
            'representatives': 'Lowest-energy pose groups per compound to review in detail.',
            'cluster_rmsd': 'Smaller cutoff separates more groups; larger merges more. This is not an accuracy score.',
            'stop_on_error': 'Unchecked: continue other compounds and report failures.',
            'approval': 'Authorization does not validate hits or binding affinity.',
        }
        for row, (key, title, widget, explanation) in enumerate((
                ('output', 'Screening output', output_row,
                 'Folder for this screening run and its results; the locked protocol is not overwritten.'),
                ('analysis', 'Analysis', self.analysis,
                 'Choose detailed representative views, cluster tables only, or docking outputs only. This does not change the docking search.'),
                ('cpu', 'Docking CPU threads', cpu_row,
                 'Default: Vina uses up to 8 threads on Apple Silicon, unless an environment or saved box setting overrides it; other systems/programs keep engine automatic. Automatic lets the engine choose (0). Custom sets a count for this screen only and overrides those settings. More threads can be slower; 8 was a good balance in our Mac tests, not a universal optimum. This does not change search effort or run compounds simultaneously.'),
                ('representatives', 'Representative clusters', self.representatives,
                 'How many lowest-energy pose groups per compound receive detailed output. Each representative is its group’s lowest-energy pose; this is not a compound or total-pose limit.'),
                ('cluster_rmsd', 'Pose-clustering RMSD', cluster_row,
                 'Tight (1.0 Å) separates more pose groups; Default (1.5 Å) is the usual setting; Loose (2.0 Å) merges more. Custom: edit the number. Group similar poses using symmetry-aware heavy-atom RMSD in the protein’s coordinate frame, without realignment. This is not RMSD to an experimental pose or a measure of accuracy. Applies to the next screening analysis; changing it does not regroup completed results.'),
        )):
            label = QtWidgets.QLabel(title)
            label.setBuddy(getattr(self, key))
            label.setWordWrap(True)
            widget.setMaximumWidth(330 if key in ('output', 'analysis', 'cpu', 'cluster_rmsd') else 140)
            note = ExplanationLabel(brief[key], title, explanation)
            note.setObjectName('screening_explain_' + key)
            note.setWordWrap(True)
            settings_grid.addWidget(label, row, 0, QtCore.Qt.AlignmentFlag.AlignTop)
            settings_grid.addWidget(widget, row, 1, QtCore.Qt.AlignmentFlag.AlignTop)
            settings_grid.addWidget(note, row, 2)
            self.inline_explanations[key] = note
            field = getattr(self, key)
            field.setToolTip(explanation)
            field.setAccessibleDescription(explanation)
            if key == 'cluster_rmsd':
                self.cluster_preset.setToolTip(explanation)
                self.cluster_preset.setAccessibleDescription(explanation)
        self.pose_ranking = MethodChooser(
            POSE_RANKING_METHODS, "Choosing a pose ranking", "Compare rankings…",
            context="When rankings disagree, compare contacts, clashes and receptor changes across distinct clusters.",
        )
        self.pose_ranking.setObjectName("screening_pose_ranking")
        self.preferred_pose_ranking = "gnina"
        self.pose_ranking.activated.connect(
            lambda: setattr(self, "preferred_pose_ranking", self.pose_ranking.currentData())
        )
        self.pose_ranking.setEnabled(False)
        self.pose_ranking.setMaximumWidth(330)
        self.pose_ranking_note = self.pose_ranking.note
        self.pose_ranking_note.setObjectName("screening_explain_pose_ranking")
        ranking_label = QtWidgets.QLabel("Pose ranking")
        ranking_label.setBuddy(self.pose_ranking)
        ranking_row = settings_grid.rowCount()
        settings_grid.addWidget(ranking_label, ranking_row, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        settings_grid.addWidget(self.pose_ranking, ranking_row, 1, QtCore.Qt.AlignmentFlag.AlignTop)
        settings_grid.addWidget(self.pose_ranking_note, ranking_row, 2)
        self.predict_boltz_affinity = QtWidgets.QCheckBox("Also predict Boltz-2 affinity")
        self.predict_boltz_affinity.setObjectName("screening_boltz_affinity")
        self.predict_boltz_affinity.setToolTip("Runs an extra local model to estimate IC50 for the predicted complex.")
        settings_grid.addWidget(self.predict_boltz_affinity, ranking_row + 1, 1, 1, 2)
        self.predict_boltz_affinity.hide()
        self.pose_ranking.currentIndexChanged.connect(
            lambda: self.predict_boltz_affinity.setVisible(self.pose_ranking.currentData() == "consensus")
        )
        form.addRow(settings_grid)
        for key, widget, explanation in (
                ('stop_on_error', self.stop_on_error,
                 'Unchecked: continue other compounds and keep successful results; failures are still reported.'),
                ('approval', self.approval,
                 'A control may cover only some selected sites. Untested regions and receptor states remain exploratory. Authorization does not validate hits or binding affinity.')):
            note = ExplanationLabel(brief[key], widget.text(), explanation)
            note.setObjectName('screening_explain_' + key)
            note.setWordWrap(True)
            self.inline_explanations[key] = note
            if key != 'approval':
                form.addRow(widget)
                form.addRow(note)
            widget.setToolTip(explanation)
            widget.setAccessibleDescription(explanation)
        # Authorization is shown only after the workload identifies an
        # exploratory protocol; the initial state is not a warning.
        self.approval.hide()
        self.inline_explanations['approval'].hide()
        self._cpu_default_help = self.cpu.toolTip()
        self._cpu_default_summary = brief['cpu']
        self.reproducibility_notice = ExplanationLabel(REPRODUCIBILITY_SUMMARY,
            'Comparing docking runs across systems', DOCKING_REPRODUCIBILITY_NOTICE)
        self.reproducibility_notice.setObjectName('screening_reproducibility_notice')
        self.reproducibility_notice.setWordWrap(True)
        form.addRow(self.reproducibility_notice)
        self.action_footer = QtWidgets.QWidget()
        footer = QtWidgets.QVBoxLayout(self.action_footer)
        footer.setContentsMargins(0, 0, 0, 0)
        footer.addWidget(self.status)
        footer.addWidget(self.approval)
        footer.addWidget(self.inline_explanations['approval'])
        actions = QtWidgets.QHBoxLayout()
        actions.addWidget(self.preview_button)
        actions.addWidget(self.run_button)
        footer.addLayout(actions)
        form.addRow(self.action_footer)
        file_button.clicked.connect(self.chooseFileRequested); directory_button.clicked.connect(self.chooseDirectoryRequested); output_button.clicked.connect(self.chooseOutputRequested); self.preview_button.clicked.connect(self.previewRequested); self.run_button.clicked.connect(self.runRequested); self.approval.toggled.connect(self.approvalChanged)
        self.ligands.textChanged.connect(self.inputsChanged); self.output.textChanged.connect(self.inputsChanged); self.analysis.currentIndexChanged.connect(self.inputsChanged); self.representatives.valueChanged.connect(self.inputsChanged); self.cluster_rmsd.valueChanged.connect(self.inputsChanged)
        self.cpu.currentIndexChanged.connect(self._cpu_mode_changed)
        self.cpu_count.valueChanged.connect(self.inputsChanged)
        self.cluster_preset.currentIndexChanged.connect(self._cluster_preset_changed)
        self.cluster_rmsd.valueChanged.connect(self._cluster_cutoff_changed)

    def _cluster_preset_changed(self, *_args):
        cutoff = self.cluster_preset.currentData()
        if cutoff is not None:
            self.cluster_rmsd.setValue(cutoff)

    def _cluster_cutoff_changed(self, cutoff):
        # The saved numeric value remains authoritative, including old/custom
        # cutoffs. A category is presentation, never a second scientific setting.
        index = next((i for i in range(3)
                      if abs(cutoff - self.cluster_preset.itemData(i)) < 1e-9), 3)
        previous = self.cluster_preset.blockSignals(True)
        try:
            self.cluster_preset.setCurrentIndex(index)
        finally:
            self.cluster_preset.blockSignals(previous)

    def _cpu_mode_changed(self, *_args):
        self.cpu_count.setVisible(self._engine != 'adgpu' and self.cpu.currentData() == 'custom')
        self.inputsChanged.emit()

    def set_engine(self, engine):
        """Do not imply CPU thread controls tune an OpenCL GPU search."""
        self._engine = engine
        ad4 = engine == 'adgpu'
        self.cpu.setEnabled(not ad4)
        self.cpu_count.setVisible(not ad4 and self.cpu.currentData() == 'custom')
        details = (
            'AutoDock-GPU uses the Apple GPU and runs compounds sequentially.'
            if ad4 else
            'Native Windows QuickVina-W uses one CPU worker to contain reproduced parallel-worker heap-corruption crashes. '
            'Default selects one worker; explicit automatic or multi-worker settings are rejected before search. '
            'The selected CPU setting is recorded with the results.'
            if engine == 'qvinaw' and sys.platform == 'win32' else self._cpu_default_help)
        summary = ('CPU thread settings are not applied to AutoDock-GPU.' if ad4 else
                   'Windows QuickVina-W requires 1 worker. Automatic and multi-worker settings are rejected.'
                   if engine == 'qvinaw' and sys.platform == 'win32' else self._cpu_default_summary)
        self.inline_explanations['cpu'].set_content(summary, details)
        self.cpu.setToolTip(details)
        self.cpu.setAccessibleDescription(details)

    def cpu_override(self):
        """None inherits policy; zero is explicitly engine automatic."""
        if self._engine == 'adgpu':
            return None
        mode = self.cpu.currentData()
        return self.cpu_count.value() if mode == 'custom' else 0 if mode == 'automatic' else None
