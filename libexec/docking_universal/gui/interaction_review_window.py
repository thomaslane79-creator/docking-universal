"""Resizable paired review, borrowing the single owned PyMOL viewport."""
from .qt import QtCore, QtGui, QtWidgets
from .linked_pose_review import contact_residues
import xml.etree.ElementTree as ET
from .image_export import save_image_button, diagram_export, pymol_export, paired_export
from .explanations import ExplanationLabel
from .cluster_contacts import ContactTypeControls
from .ligand_charges import ChargePreview, qm_surface_key
from .receptor_surface import ReceptorSurfaceControl
from .results_review import ContactMeasurementsPanel


class InteractionReviewWindow(QtWidgets.QDialog):
    def __init__(self, view, diagram_panel, viewer, adapter, parent=None, *, animation_control=None):
        super().__init__(parent, QtCore.Qt.WindowType.Window)
        self.setObjectName("paired_interaction_review_window")
        self.setWindowTitle("Docking Universal — 2D / 3D interaction review")
        self.resize(1120, 760)
        self.view = view
        self.adapter = adapter
        self.viewer = viewer
        self.diagram_panel = diagram_panel
        self.residue_buttons = {}
        self.contact_type_actions = {}
        layout = QtWidgets.QVBoxLayout(self)
        bar = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel(view.label)
        title.setWordWrap(True)
        bar.addWidget(title, 1)
        self._measurement_dialog = None
        measurements = QtWidgets.QPushButton('Contact measurements…')
        measurements.setEnabled(view.interactions.is_file())
        measurements.clicked.connect(self.show_contact_measurements)
        bar.addWidget(measurements)
        self.save_image = save_image_button(self, [
            ('3D PyMOL view', lambda: viewer.isVisible(),
             lambda: pymol_export(viewer, {'label': view.label,
                 'coordinate_kind': 'experimental' if view.experimental else view.coordinate_kind},
                 (view.diagram, view.ligand, view.receptor, view.interactions))),
            ('3D PyMOL view — ray-traced PNG', lambda: viewer.isVisible(),
             lambda: pymol_export(viewer, {'label': view.label,
                 'coordinate_kind': 'experimental' if view.experimental else view.coordinate_kind},
                 (view.diagram, view.ligand, view.receptor, view.interactions), ray=True)),
            ('2D diagram — original resolution', lambda: view.diagram.is_file(),
             lambda: diagram_export(view)),
            ('2D / 3D panel', lambda: viewer.isVisible() and view.diagram.is_file(),
             lambda: paired_export(view, viewer, self._export_contact_legend())),
            ('2D / 3D panel — ray-traced 3D', lambda: viewer.isVisible() and view.diagram.is_file(),
             lambda: paired_export(view, viewer, self._export_contact_legend(), ray=True)),
        ])
        bar.addWidget(self.save_image)
        self._qm_result = None
        self.qm_mount = QtWidgets.QWidget()
        QtWidgets.QVBoxLayout(self.qm_mount).setContentsMargins(0, 0, 0, 0)
        self.qm_mount.hide()
        if callable(getattr(parent, "open_ligand_qm", None)):
            charges = QtWidgets.QPushButton("Calculate QM charges…")
            charges.setToolTip("Calculate charges for the displayed ligand coordinates. This may take several minutes.")
            charges.clicked.connect(lambda: parent.open_ligand_qm([{
                "label": self.view.label, "pose_path": str(self.view.ligand),
            }], self.qm_mount, self._show_qm_result))
            bar.addWidget(charges)
        close = QtWidgets.QPushButton("Return to workspace")
        close.clicked.connect(self.close)
        bar.addWidget(close)
        layout.addLayout(bar)
        self.cluster_selector = QtWidgets.QComboBox()
        self.cluster_selector.setObjectName('paired_cluster_selector')
        self.cluster_selector.setToolTip('Choose another retained cluster or control interaction view')
        self.cluster_selector.hide()
        layout.addWidget(self.cluster_selector)
        self.basis = ExplanationLabel(
            'Experimental structure, not a docked pose. Both views use the same coordinates.'
            if view.experimental else
            'Loaded structure: both views use the same coordinates. Contacts do not establish affinity.'
            if view.coordinate_kind == 'input_structure' else
            'Docked pose: both views use the same retained coordinates. Contacts do not establish affinity.'
            if view.coordinate_kind == 'docked' else
            'Coordinate source kind unrecorded. Both views use the same coordinates; contacts do not establish affinity.',
            '2D / 3D coordinate source',
            "Experimental structure only — not a docked pose. Both views use the same retained "
            "experimental receptor and ligand coordinates. PLIP contacts are calculated from those "
            "coordinates, not predictions for the study receptor."
            if view.experimental else
            "Docked pose — both views use this exact retained docking pose and receptor. Contacts do not establish affinity."
            if view.coordinate_kind == "docked" else
            "Both views use the same loaded receptor and ligand coordinates. The input structure may not be experimental; contacts do not establish affinity."
            if view.coordinate_kind == 'input_structure' else
            "Both views use the same retained receptor and ligand coordinates. The source kind is not recorded; contacts do not establish affinity.")
        self.basis.setWordWrap(True)
        if getattr(view, 'study_receptor', None):
            self.basis.set_content(
                'Boltz-2 predicted receptor · 2D and 3D use the same predicted complex.',
                'PLIP contacts use the Boltz-2 pose and receptor. The side-chain overlay compares those '
                'coordinates to the retained study receptor. A modeled label marks coordinates with '
                'missing study atoms. Comparative geometry alone cannot establish ligand-induced motion.')
        layout.addWidget(self.basis)
        self.splitter = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        left = QtWidgets.QWidget()
        left_layout = QtWidgets.QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        self.qm_stack = QtWidgets.QStackedWidget()
        self.qm_stack.addWidget(diagram_panel)
        self.qm_picture = ChargePreview()
        self.qm_stack.addWidget(self.qm_picture)
        left_layout.addWidget(self.qm_stack, 1)
        self.qm_2d = QtWidgets.QCheckBox("Show QM charges in 2D")
        self.qm_2d.setObjectName("paired_show_qm_charges_2d")
        self.qm_2d.toggled.connect(self._toggle_qm_2d)
        self.qm_2d.hide()
        left_layout.addWidget(self.qm_2d)
        left_layout.addWidget(self.qm_mount)
        self.splitter.addWidget(left)
        right = QtWidgets.QWidget()
        right_layout = QtWidgets.QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.addWidget(QtWidgets.QLabel("3D · ligand and contacting residues"))
        right_layout.addWidget(viewer, 1)
        options = QtWidgets.QHBoxLayout()
        self.cartoon = QtWidgets.QCheckBox('Protein cartoon')
        self.cartoon.setChecked(True)
        self.cartoon.toggled.connect(adapter.set_review_cartoon_visible)
        options.addWidget(self.cartoon)
        self.contacts = QtWidgets.QCheckBox('PLIP contacts')
        self.contacts.setChecked(True)
        self.contacts.toggled.connect(self.toggle_contacts)
        options.addWidget(self.contacts)
        self.labels = QtWidgets.QCheckBox('Residue labels')
        self.labels.setObjectName('review_residue_labels')
        self.labels.setToolTip('Check to label all visible contact residues; uncheck to clear review labels. Double-click a 3D residue to toggle its label.')
        self.labels.toggled.connect(self.toggle_labels)
        options.addWidget(self.labels)
        self.animate_center = QtWidgets.QCheckBox('Animate centering')
        if animation_control is not None:
            self.animate_center.setChecked(animation_control.isChecked())
            self.animate_center.toggled.connect(animation_control.setChecked)
            animation_control.toggled.connect(self.animate_center.setChecked)
        options.addWidget(self.animate_center)
        self.rotamer_toggle = None
        if getattr(view, 'study_receptor', None):
            self.rotamer_toggle = QtWidgets.QCheckBox('Predicted rotamer changes')
            self.rotamer_toggle.setObjectName('review_predicted_rotamer_changes')
            self.rotamer_toggle.setToolTip(
                'Show nearby side-chain rotamer differences and modeled residues. Select a residue '
                'to overlay its study and Boltz-2 coordinates.')
            self.rotamer_toggle.toggled.connect(self.toggle_rotamers)
            options.addWidget(self.rotamer_toggle)
        options.addStretch()
        self.qm_3d = QtWidgets.QCheckBox("QM charge surface")
        self.qm_3d.setObjectName("paired_show_qm_charges_3d")
        self.qm_3d.setToolTip("Color the ligand surface by the electrostatic potential of its QM point charges.")
        self.qm_3d.toggled.connect(self._toggle_qm_3d)
        self.qm_3d.hide()
        right_layout.addWidget(self.qm_3d)
        self.qm_3d_key = qm_surface_key()
        right_layout.addWidget(self.qm_3d_key)
        self._viewer_tooltip = viewer.toolTip()
        viewer.setToolTip("Click a 3D residue to center on it. Double-click it to show or hide its label.")
        scroll = QtWidgets.QScrollArea()
        self.residue_scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        row = QtWidgets.QWidget()
        buttons_layout = QtWidgets.QHBoxLayout(row)
        buttons_layout.setContentsMargins(4, 2, 4, 2)
        self.status = QtWidgets.QLabel()
        self.status.setWordWrap(True)
        self.surface = None
        if (getattr(parent, "receptor_surface_control", None) is not None
                and callable(getattr(adapter, "show_receptor_surface", None))):
            self.surface = ReceptorSurfaceControl(parent, pose_receptor=view.receptor)
            self.surface.error.connect(self.status.setText)
            right_layout.addWidget(self.surface)
            self.surface.refresh_context(ligand_review=True)
        try:
            residues = contact_residues(view)
        except (OSError, ET.ParseError, ValueError) as exc:
            residues = []
            self.status.setText(f"Residue links unavailable: {exc}")
        self._residues = residues
        failures = []
        for residue in residues:
            key = self.key(residue)
            button = QtWidgets.QCheckBox()
            button.setText(f"{residue['name']} {residue['chain']}:{residue['number']}")
            try:
                adapter.set_contact_residue_visible(residue, True)
                button.setChecked(True)
            except ValueError as exc:
                button.setEnabled(False)
                button.setToolTip(str(exc))
                failures.append(str(exc))
            button.toggled.connect(lambda visible, r=residue: self.toggle_residue(r, visible))
            buttons_layout.addWidget(button)
            self.residue_buttons[key] = button
        buttons_layout.addStretch()
        scroll.setWidget(row)
        # One checkbox row plus its horizontal scrollbar; no oversized margin
        # stealing height from the PyMOL viewport.
        scroll.setFixedHeight(row.sizeHint().height() +
                              self.style().pixelMetric(QtWidgets.QStyle.PixelMetric.PM_ScrollBarExtent) + 4)
        self.splitter.addWidget(right)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([560, 560])
        layout.addWidget(self.splitter, 1)
        layout.addWidget(self.status)
        if failures:
            self.status.setText("Some residue links could not be mapped: " + "; ".join(failures))
        elif residues:
            self.status.setText(f"All {len(residues)} recorded contact residues are shown. Uncheck a residue to hide its sticks.")
        elif not self.status.text():
            self.status.setText("No PLIP contact residues were recorded for this ligand.")
        adapter.focus_interaction_review()
        try:
            styles = adapter.show_review_contacts(view.interactions)
            if isinstance(styles, dict) and styles:
                self._contact_styles = styles
                self.contact_key = ContactTypeControls()
                self.contact_key.set_styles(styles)
                for kind, style in sorted(styles.items()):
                    action = QtGui.QAction(style[0], self)
                    action.setCheckable(True)
                    action.setChecked(True)
                    action.toggled.connect(lambda visible, k=kind: self.toggle_contact_type(k, visible))
                    self.contact_type_actions[kind] = action
                self.contact_key.visibilityChanged.connect(
                    lambda kind, visible: self.contact_type_actions[kind].setChecked(visible))
                self._update_contact_key()
                right_layout.addWidget(self.contact_key)
        except (OSError, ET.ParseError, ValueError) as exc:
            self.contacts.setEnabled(False)
            self.status.setText(f'3D contacts unavailable: {exc}')
        right_layout.addLayout(options)
        if self.rotamer_toggle is not None:
            self.rotamer_changes = None
            self.rotamer_selector = QtWidgets.QComboBox()
            self.rotamer_selector.setObjectName('review_rotamer_residue')
            self.rotamer_selector.setAccessibleName('Compare residue side chains')
            self.rotamer_selector.currentIndexChanged.connect(self.compare_rotamer)
            self.rotamer_selector.hide()
            right_layout.addWidget(self.rotamer_selector)
            self.rotamer_key = QtWidgets.QLabel(
                '<span style="color:#0d8cc7">■</span> Study &nbsp; '
                '<span style="color:#e66914">■</span> Boltz-2 &nbsp; '
                '<span style="color:#9445c7">■</span> Modeled')
            self.rotamer_key.hide()
            right_layout.addWidget(self.rotamer_key)
        right_layout.addWidget(scroll)
        adapter.enable_review_picking()
        if hasattr(viewer, 'residuePicked'):
            viewer.residuePicked.connect(self.clicked_3d_residue)
            viewer.residueDoublePicked.connect(self.double_clicked_3d_residue)
        diagram_panel.query_image.residueActivated.connect(self.clicked_residue)
        diagram_panel.query_image.activated.connect(self.clicked_ligand)
        diagram_panel.status.setText(
            "Click a boxed residue name or the ligand to center in 3D. Double-click a residue in 3D to show or hide its label."
            if getattr(diagram_panel.query_image, 'hit_regions', []) else
            "The diagram has no verified residue links. Click the ligand to center in 3D. Double-click a 3D residue to toggle its label.")

    def set_cluster_choices(self, choices, current_diagram, on_choice):
        """Mirror the workspace's retained cluster/control choices in this review."""
        self.cluster_selector.blockSignals(True)
        self.cluster_selector.clear()
        for label, diagram in choices:
            self.cluster_selector.addItem(label, str(diagram))
        index = self.cluster_selector.findData(str(current_diagram))
        self.cluster_selector.setCurrentIndex(index)
        self.cluster_selector.blockSignals(False)
        self.cluster_selector.setVisible(bool(choices))
        self.cluster_selector.activated.connect(
            lambda index: on_choice(self.cluster_selector.itemData(index)))

    @staticmethod
    def key(residue):
        return residue["chain"], residue["number"], residue["name"]

    def toggle_rotamers(self, visible):
        if not visible:
            self.adapter.clear_rotamer_comparison()
            self.rotamer_selector.hide()
            self.rotamer_key.hide()
            self.status.setText('Predicted rotamer highlights hidden.')
            return
        try:
            if self.rotamer_changes is None:
                from ..services.rotamer_comparison import compare_side_chains
                changes = compare_side_chains(
                    self.view.study_receptor, self.view.receptor, self.view.ligand,
                    observed_sources=self.view.observed_receptor_sources)
                self.rotamer_changes = {':'.join(change.key): change for change in changes}
            blocker = QtCore.QSignalBlocker(self.rotamer_selector)
            self.rotamer_selector.clear()
            self.rotamer_selector.addItem('All flagged residues')
            for key, change in self.rotamer_changes.items():
                self.rotamer_selector.addItem(change.label, key)
            del blocker
            self.rotamer_selector.setVisible(bool(self.rotamer_changes))
            self.rotamer_key.setVisible(bool(self.rotamer_changes))
            self.compare_rotamer(0)
        except (OSError, ValueError, RuntimeError) as exc:
            self.adapter.clear_rotamer_comparison()
            self.rotamer_toggle.setChecked(False)
            self.status.setText(f'Rotamer comparison unavailable. {exc}')

    def compare_rotamer(self, index):
        if index < 0 or not self.rotamer_toggle.isChecked():
            return
        change = self.rotamer_changes.get(self.rotamer_selector.itemData(index))
        if change is None:
            self.adapter.show_rotamer_highlights(self.rotamer_changes.values())
            self.status.setText(
                'Click a highlighted residue to compare its side chains.'
                if self.rotamer_changes else 'No rotamer differences or modeled residues within 5 Å of the pose.')
            return
        try:
            self.adapter.show_rotamer_comparison(change, animate=self.animate_center.isChecked())
            detail = ('Study coordinates are missing or incomplete.'
                      if change.modeled else ', '.join(
                          f'χ{index} {a}° → {b}°' for index, a, b in change.chi_changes))
            self.status.setText(f'{change.label} · {detail}')
        except (ValueError, RuntimeError) as exc:
            self.status.setText(f'Side-chain overlay unavailable. {exc}')

    def _compare_clicked_rotamer(self, residue):
        if self.rotamer_toggle is None or not self.rotamer_toggle.isChecked() or not self.rotamer_changes:
            return False
        key = f"{residue['chain']}:{residue['number']}{residue.get('insertion_code') or ''}"
        change = self.rotamer_changes.get(key)
        if change is None or change.name != residue['name']:
            return False
        index = self.rotamer_selector.findData(key)
        if index == self.rotamer_selector.currentIndex():
            self.compare_rotamer(index)
        else:
            self.rotamer_selector.setCurrentIndex(index)
        return index >= 0

    def _export_contact_legend(self):
        if not self.contacts.isChecked():
            return []
        return [(action.text(), self._contact_styles[kind][1])
                for kind, action in self.contact_type_actions.items() if action.isChecked()]

    def show_contact_measurements(self):
        if self._measurement_dialog is not None:
            self._measurement_dialog.show()
            self._measurement_dialog.raise_()
            return
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle('PLIP contact measurements')
        dialog.resize(660, 400)
        self._measurement_dialog = dialog
        layout = QtWidgets.QVBoxLayout(dialog)
        measurements = ContactMeasurementsPanel(
            dialog, protected_paths=lambda: (self.view.ligand, self.view.receptor, self.view.diagram, self.view.interactions))
        measurements.set_report(self.view.interactions, self.view.label, pose=self.view.ligand)
        measurements.residueActivated.connect(self.clicked_residue)
        measurements.exportSaved.connect(lambda path: self.status.setText(f'Saved {path}'))
        layout.addWidget(measurements)
        close = QtWidgets.QPushButton('Close')
        close.clicked.connect(dialog.close)
        layout.addWidget(close, 0, QtCore.Qt.AlignmentFlag.AlignRight)
        dialog.show()

    def clicked_residue(self, residue):
        if self._compare_clicked_rotamer(residue):
            return
        button = self.residue_buttons.get(self.key(residue))
        if button is not None and button.isEnabled():
            try:
                self.adapter.center_contact_residue(residue, animate=self.animate_center.isChecked())
                self.status.setText(f"Centered on {residue['name']} {residue['chain']}:{residue['number']} · "
                                    "zoom unchanged; checkbox controls visibility" +
                                    (" (sticks remain hidden)" if not button.isChecked() else ""))
            except ValueError as exc:
                self.status.setText(str(exc))
        else:
            self.status.setText("This contact residue cannot be mapped uniquely to the displayed source receptor.")

    def clicked_ligand(self):
        try:
            self.adapter.center_review_ligand(animate=self.animate_center.isChecked())
            self.status.setText("Centered on the matching ligand · zoom and residue visibility unchanged")
        except ValueError as exc:
            self.status.setText(str(exc))

    def clicked_3d_residue(self, residue):
        if residue.get('object') == 'du_review_pose':
            self.clicked_ligand()
            return
        if self._compare_clicked_rotamer(residue):
            return
        try:
            self.adapter.center_contact_residue(residue, animate=self.animate_center.isChecked())
            self.status.setText(f"Centered on {residue['name']} {residue['chain']}:{residue['number']}")
        except ValueError as exc:
            self.status.setText(str(exc))

    def double_clicked_3d_residue(self, residue):
        try:
            shown = self.adapter.toggle_review_residue_label(residue)
            if shown is not None:
                self._sync_label_checkbox()
                self.status.setText(f"{residue['name']} {residue['chain']}:{residue['number']} "
                                    f"label {'shown' if shown else 'hidden'}")
        except ValueError as exc:
            self.status.setText(str(exc))

    def toggle_residue(self, residue, visible):
        try:
            self.adapter.set_contact_residue_visible(residue, visible)
            if not visible or self.labels.isChecked():
                self.adapter.set_review_residue_label(residue, visible)
                self._sync_label_checkbox()
            self.status.setText(f"{residue['name']} {residue['chain']}:{residue['number']} "
                                f"{'shown' if visible else 'hidden'} · camera and diagram zoom unchanged")
        except ValueError as exc:
            button = self.residue_buttons[self.key(residue)]
            blocker = QtCore.QSignalBlocker(button)
            button.setChecked(False)
            del blocker
            self.status.setText(str(exc))

    def _sync_label_checkbox(self):
        blocker = QtCore.QSignalBlocker(self.labels)
        self.labels.setChecked(self.adapter.has_review_residue_labels())
        del blocker

    def toggle_labels(self, visible):
        residues = [r for r in self._residues
                    if self.residue_buttons[self.key(r)].isEnabled()
                    and self.residue_buttons[self.key(r)].isChecked()]
        try:
            self.adapter.set_review_labels_visible(residues, visible)
            self._sync_label_checkbox()
            self.status.setText('3D residue labels ' + ('shown' if self.labels.isChecked() else 'hidden') +
                                ' · camera, contacts and 2D diagram unchanged')
        except ValueError as exc:
            self._sync_label_checkbox()
            self.status.setText(str(exc))

    def toggle_contact_type(self, kind, visible):
        self.adapter.set_review_contact_type_visible(kind, visible)
        self._update_contact_key()
        label = self.contact_type_actions[kind].text()
        self.status.setText(f"{label} {'shown' if visible else 'hidden'} in 3D · "
                           'camera and retained 2D diagram unchanged')

    def _update_contact_key(self):
        self.contact_key.sync_visibility({kind: action.isChecked()
                                          for kind, action in self.contact_type_actions.items()})

    def toggle_contacts(self, visible):
        self.adapter.set_review_contacts_visible(visible)
        if hasattr(self, 'contact_key'):
            self.contact_key.setEnabled(visible)

    def _show_qm_result(self, request, result):
        if result["status"] != "completed" or request.get("pose_path") != str(self.view.ligand):
            return
        self._qm_result = result
        try:
            self.qm_picture.set_result(result)
        except (ValueError, RuntimeError, KeyError, ImportError) as exc:
            self.qm_picture.setText(f"Could not draw the QM charges. {exc}")
        self.qm_2d.show()
        self.qm_2d.setChecked(True)
        self.qm_3d.setVisible(callable(getattr(self.adapter, "set_review_qm_surface", None)))

    def _toggle_qm_2d(self, visible):
        self.qm_stack.setCurrentWidget(self.qm_picture if visible else self.diagram_panel)
        if not visible:
            self.diagram_panel._fit()

    def _toggle_qm_3d(self, visible):
        try:
            result = self._qm_result
            self.adapter.set_review_qm_surface(
                self.view.ligand, result.get("pose_sha256"),
                result["atoms"] if visible else None)
        except (ValueError, OSError, RuntimeError, KeyError, ImportError) as exc:
            with QtCore.QSignalBlocker(self.qm_3d):
                self.qm_3d.setChecked(False)
            self.status.setText(f"Could not display the QM charge surface. {exc}")
            visible = False
        self.qm_3d_key.setVisible(visible)

    def dispose(self):
        if self._measurement_dialog is not None:
            self._measurement_dialog.close()
        if self.surface is not None:
            self.surface.stop()
            self.surface.reset()
        release = getattr(self.parent(), "release_ligand_qm", None)
        if callable(release):
            release(self.qm_mount)
        self.viewer.setToolTip(self._viewer_tooltip)
        if hasattr(self.viewer, 'residuePicked'):
            self.viewer.residuePicked.disconnect(self.clicked_3d_residue)
            self.viewer.residueDoublePicked.disconnect(self.double_clicked_3d_residue)
        self.diagram_panel.query_image.residueActivated.disconnect(self.clicked_residue)
        self.diagram_panel.query_image.activated.disconnect(self.clicked_ligand)
