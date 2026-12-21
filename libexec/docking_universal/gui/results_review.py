"""Reusable presentation surface for retained docking and interaction results."""

from __future__ import annotations

import csv
from io import StringIO
from pathlib import Path
import re
from xml.etree.ElementTree import ParseError

try:
    from .qt import QtCore, QtGui, QtWidgets
    from .explanations import ExplanationLabel
    from .navigation_table import NumericTableItem, enable_table_sorting, numeric_cell
    from .score_help import ScoreHeader
except ImportError as exc:  # pragma: no cover - diagnosed by desktop runtime inventory
    QtCore = QtWidgets = None
    QT_IMPORT_ERROR = exc
else:
    QT_IMPORT_ERROR = None


if QtWidgets is not None:
    def save_results_export(parent, name, file_filter, content, protected_paths):
        filename, _ = QtWidgets.QFileDialog.getSaveFileName(parent, 'Export pose evidence', name, file_filter)
        if not filename:
            return None
        try:
            destination = Path(filename).resolve()
            if destination in {Path(source).resolve() for source in protected_paths if source}:
                raise ValueError('Choose a new filename to protect the retained study files.')
            payload = content()
            output = QtCore.QSaveFile(str(destination))
            if not output.open(QtCore.QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(output.errorString())
            if output.write(payload) != len(payload) or not output.commit():
                raise OSError(output.errorString())
        except (OSError, ValueError) as exc:
            QtWidgets.QMessageBox.warning(parent, 'Export could not be saved', str(exc))
            return None
        return destination


    class InteractionDiagramLabel(QtWidgets.QLabel):
        """Clickable PLIP diagram surface for 2D-to-3D pose synchronization."""

        activated = QtCore.pyqtSignal()

        def mousePressEvent(self, event):
            if event.button() == QtCore.Qt.MouseButton.LeftButton:
                self.activated.emit()
            super().mousePressEvent(event)

    class ContactMeasurementsPanel(QtWidgets.QWidget):
        """Show the retained PLIP measurements for one exact pose."""

        residueActivated = QtCore.pyqtSignal(dict)
        exportSaved = QtCore.pyqtSignal(str)

        def __init__(self, parent=None, *, compact=False, protected_paths=None):
            super().__init__(parent)
            self._report_key = None
            self._compact = compact
            self._protected_paths = protected_paths or tuple
            self._pose = None
            self._expanded_contact = None
            layout = QtWidgets.QVBoxLayout(self)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(4)
            header = QtWidgets.QHBoxLayout()
            self.heading = QtWidgets.QLabel()
            self.heading.setWordWrap(True)
            header.addWidget(self.heading, 1)
            self.kind = QtWidgets.QComboBox()
            self.kind.setAccessibleName('Filter PLIP contacts by interaction type')
            self.kind.currentIndexChanged.connect(self._filter_rows)
            header.addWidget(self.kind)
            self.export_button = QtWidgets.QToolButton()
            self.export_button.setText('Export')
            self.export_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
            menu = QtWidgets.QMenu(self.export_button)
            self.export_pose_action = menu.addAction('Save displayed pose…')
            self.export_pose_action.triggered.connect(self._export_pose)
            self.export_contacts_action = menu.addAction('Export visible contacts as CSV…')
            self.export_contacts_action.triggered.connect(self._export_contacts)
            self.export_button.setMenu(menu)
            self.export_button.hide()
            header.addWidget(self.export_button)
            layout.addLayout(header)
            self.table = QtWidgets.QTableWidget(0, 5)
            self.table.setObjectName('plip_contact_measurements')
            self.table.setHorizontalHeaderLabels(('Residue', 'Interaction', 'Distance (Å)', 'Angle (°)', 'Details'))
            self.table.setColumnHidden(4, True)
            header_view = self.table.horizontalHeader()
            header_view.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
            header_view.setSectionResizeMode(2, QtWidgets.QHeaderView.ResizeMode.Stretch)
            header_view.sectionResized.connect(self._contact_column_resized)
            self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
            self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
            self.table.setToolTip('Click a row to center its residue in 3D. D = donor, H = hydrogen, A = acceptor.')
            self.table.cellClicked.connect(lambda row, _: self.residueActivated.emit(
                self.table.item(row, 0).data(QtCore.Qt.ItemDataRole.UserRole)))
            enable_table_sorting(self.table)
            self.table.model().layoutChanged.connect(self._filter_rows)
            layout.addWidget(self.table)

        def clear(self):
            self._report_key = None
            self._pose = None
            self._expanded_contact = None
            self.table.setRowCount(0)
            with QtCore.QSignalBlocker(self.kind):
                self.kind.clear()
            self.hide()

        def set_report(self, path, label, *, pose=None):
            from ..viewer.plip_contacts import contact_measurements

            path = Path(path)
            pose = Path(pose) if pose is not None else None
            self._export_stem = re.sub(r'[^A-Za-z0-9_-]+', '_', label).strip('_') or 'pose'
            try:
                stat = path.stat()
            except OSError:
                self.clear()
                self._show_empty('PLIP contact measurements are unavailable for this pose.')
                self._set_export_source(pose)
                return
            key = (path, label, stat.st_mtime_ns, stat.st_size, pose)
            if key == self._report_key:
                return
            try:
                rows = contact_measurements(path)
            except (OSError, ValueError, ParseError):
                self.clear()
                self._show_empty('The retained PLIP report could not be read.')
                self._set_export_source(pose)
                return
            self._report_key = key
            self._expanded_contact = None
            if not rows:
                self.table.setRowCount(0)
                self._show_empty('No PLIP contacts recorded for this pose.')
                self._set_export_source(pose)
                return

            previous_kind = self.kind.currentData()
            self.heading.setText(f'PLIP contacts · {label}')
            table = self.table
            table.setSortingEnabled(False)
            table.clearSelection()
            table.setRowCount(0)
            table.setRowCount(len(rows))
            show_atom_details = False
            for index, measurement in enumerate(rows):
                residue, kind = measurement.residue, measurement.kind
                distances, angle = measurement.distances, measurement.angle
                residue_cell = QtWidgets.QTableWidgetItem(f"{residue['name']} {residue['chain']}:{residue['number']}")
                residue_cell.setData(QtCore.Qt.ItemDataRole.UserRole, residue)
                residue_cell.setData(QtCore.Qt.ItemDataRole.UserRole + 1, measurement)
                table.setItem(index, 0, residue_cell)
                table.setItem(index, 1, QtWidgets.QTableWidgetItem(kind))
                distance = ' · '.join(f'{name} {value:.2f}'.strip() for name, value in distances)
                table.setItem(index, 2, numeric_cell(distances[0][1] if distances else None, distance or '—'))
                angle_cell = numeric_cell(angle, f'{angle:.1f}' if angle is not None else '—')
                angle_cell.setToolTip('Ring-plane angle' if kind == 'π–π stacking' else 'Donor angle')
                table.setItem(index, 3, angle_cell)
                if measurement.donor_atom_id or measurement.acceptor_atom_id:
                    show_atom_details = True
                    atoms = QtWidgets.QToolButton()
                    atoms.setText('Atoms')
                    atoms.setMaximumHeight(table.verticalHeader().defaultSectionSize())
                    atoms.setAccessibleName(f'Show or hide atom details for {residue_cell.text()}')
                    atoms.setToolTip('Show the donor and acceptor atom IDs recorded by PLIP.')
                    atoms.setCheckable(True)
                    atoms.toggled.connect(lambda checked, contact=residue_cell: self._toggle_atoms(contact, checked))
                    table.setCellWidget(index, 4, atoms)
            table.setColumnHidden(4, not show_atom_details)
            table.setSortingEnabled(True)
            kinds = sorted({row.kind for row in rows})
            with QtCore.QSignalBlocker(self.kind):
                self.kind.clear()
                self.kind.addItem('All contact types', None)
                for kind in kinds:
                    self.kind.addItem(kind, kind)
                self.kind.setCurrentIndex(max(0, self.kind.findData(previous_kind)))
            self.kind.setVisible(len(kinds) > 1)
            self._filter_rows()
            self._set_export_source(pose)
            table.show()
            self.show()

        def _show_empty(self, message):
            self.heading.setText(message)
            self.kind.hide()
            self.table.hide()
            self.show()

        def _filter_rows(self):
            kind = self.kind.currentData()
            table = self.table
            visible = 0
            for row in range(table.rowCount()):
                item = table.item(row, 1)
                show = kind is None or (item is not None and item.text() == kind)
                table.setRowHidden(row, not show)
                if not show and self._expanded_contact is not None and self._expanded_contact.row() == row:
                    table.cellWidget(row, 4).setChecked(False)
                self._size_contact_row(row)
                visible += int(show)
            if self._compact:
                table.setMinimumHeight(table.horizontalHeader().sizeHint().height() + 4
                                       + table.verticalHeader().defaultSectionSize() * min(visible, 3))

        def _size_contact_row(self, row):
            table = self.table
            label = table.cellWidget(row, 1)
            height = table.verticalHeader().defaultSectionSize()
            table.setRowHeight(row, max(height, label.heightForWidth(table.columnWidth(1)) + 6) if label else height)

        def _contact_column_resized(self, column, *_args):
            if column == 1 and self._expanded_contact is not None:
                self._size_contact_row(self._expanded_contact.row())

        def _toggle_atoms(self, contact, checked):
            table = self.table
            row = contact.row()
            table.cellWidget(row, 4).setText('Hide' if checked else 'Atoms')
            if not checked:
                self._expanded_contact = None
                table.removeCellWidget(row, 1)
                self._size_contact_row(row)
                return
            if self._expanded_contact is not None:
                table.cellWidget(self._expanded_contact.row(), 4).setChecked(False)
            self._expanded_contact = contact
            measurement = contact.data(QtCore.Qt.ItemDataRole.UserRole + 1)
            donor = measurement.donor_atom_id or '—'
            acceptor = measurement.acceptor_atom_id or '—'
            if measurement.protein_role == 'Donor':
                donor, acceptor = f'{donor} (protein)', f'{acceptor} (ligand)'
            elif measurement.protein_role == 'Acceptor':
                donor, acceptor = f'{donor} (ligand)', f'{acceptor} (protein)'
            note = '\nProtein role unavailable' if not measurement.protein_role else ''
            label = QtWidgets.QLabel(f'{measurement.kind}\nDonor {donor}\nAcceptor {acceptor}{note}')
            label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            label.setMargin(4)
            label.setWordWrap(True)
            label.setBackgroundRole(QtGui.QPalette.ColorRole.Base)
            label.setAutoFillBackground(True)
            label.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            label.setToolTip('These are atom IDs in the PLIP input complex.')
            table.setCellWidget(row, 1, label)
            self._size_contact_row(row)
            table.scrollToItem(contact, QtWidgets.QAbstractItemView.ScrollHint.EnsureVisible)

        def _set_export_source(self, pose):
            self._pose = pose if pose is not None and pose.is_file() else None
            self.export_pose_action.setEnabled(self._pose is not None)
            self.export_contacts_action.setEnabled(bool(self.table.rowCount()))
            self.export_button.setVisible(self._pose is not None or bool(self.table.rowCount()))

        def _export_pose(self):
            if self._pose is not None:
                suffix = self._pose.suffix
                self._save_export(self._export_stem + suffix, f'Pose (*{suffix})', self._pose.read_bytes)

        def _export_contacts(self):
            stream = StringIO(newline='')
            writer = csv.writer(stream)
            writer.writerow(('residue', 'chain', 'residue_number', 'interaction',
                             'distance_angstrom', 'distance_basis', 'second_distance_angstrom',
                             'second_distance_basis', 'angle_degrees', 'donor_atom_id', 'acceptor_atom_id',
                             'protein_role'))
            for index in range(self.table.rowCount()):
                if self.table.isRowHidden(index):
                    continue
                item = self.table.item(index, 0)
                measurement = item.data(QtCore.Qt.ItemDataRole.UserRole + 1)
                residue = measurement.residue
                first, second = (measurement.distances + (('', None), ('', None)))[:2]
                writer.writerow((residue['name'], residue['chain'], residue['number'],
                                 measurement.kind, first[1], first[0], second[1], second[0], measurement.angle,
                                 measurement.donor_atom_id, measurement.acceptor_atom_id, measurement.protein_role))
            self._save_export(self._export_stem + '-contacts.csv', 'CSV (*.csv)',
                              lambda: stream.getvalue().encode('utf-8'))

        def _save_export(self, name, file_filter, content):
            sources = [*self._protected_paths(), self._pose]
            if self._report_key is not None:
                sources.append(self._report_key[0])
            destination = save_results_export(self, name, file_filter, content, sources)
            if destination is not None:
                self.exportSaved.emit(str(destination))

    class ResultsReviewPanel(QtWidgets.QScrollArea):
        """Own results-review widgets without owning scientific workflow state."""

        def __init__(self, renderer_status: dict, parent=None):
            super().__init__(parent)
            self.setObjectName("results_review_panel")
            # A hidden results page must not dictate the minimum height of
            # the entire evidence dock. Scroll only this page when needed.
            self.setWidgetResizable(True)
            self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
            content = QtWidgets.QWidget()
            self.setWidget(content)
            layout = QtWidgets.QVBoxLayout(content)

            session_row = QtWidgets.QHBoxLayout()
            self.session_status = QtWidgets.QLabel("No compound selected")
            self.session_status.setObjectName("results_session_status")
            self.session_status.setToolTip(
                "This recoverable selection is shared with every view of this study; it is not an approval."
            )
            session_row.addWidget(self.session_status, 1)

            warning = QtWidgets.QLabel(
                "Docking scores rank computational poses; they do not establish affinity or biological activity."
            )
            warning.setObjectName("results_scientific_warning")
            warning.setWordWrap(True)
            warning.setStyleSheet("background:#fff1b8;color:#332600;padding:6px")

            self.screening_results = QtWidgets.QTableWidget(0, 8)
            self.screening_results.setHorizontalHeaderLabels((
                "Compound", "Status", "Sites", "Planned jobs", "Best energy (kcal/mol)",
                "Scoring function", "Clusters", "Run",
            ))
            self.screening_results.horizontalHeaderItem(4).setToolTip(
                "Lowest retained estimated binding energy for this compound, not a measured affinity."
            )
            self.screening_results.horizontalHeaderItem(5).setToolTip(
                "Recorded energy model: Vina for AutoDock Vina/QuickVina-W, AD4 for AutoDock-GPU. "
                "The two scales are not interchangeable. Missing historical identities are not guessed."
            )
            self.screening_results.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
            self.screening_results.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
            self.screening_results.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
            self.screening_results.setHorizontalScrollMode(
                QtWidgets.QAbstractItemView.ScrollMode.ScrollPerPixel
            )
            screening_header = self.screening_results.horizontalHeader()
            screening_header.moveSection(screening_header.visualIndex(7), 1)
            screening_header.setSectionResizeMode(
                QtWidgets.QHeaderView.ResizeMode.ResizeToContents
            )
            screening_header.setStretchLastSection(True)
            enable_table_sorting(self.screening_results)

            from .pose_recovery import add_confidence_headers
            self.cluster_comparison = QtWidgets.QTableWidget(0, 14)
            self.cluster_comparison.setHorizontalHeader(ScoreHeader(self.cluster_comparison))
            self.cluster_comparison.setObjectName('cluster_comparison_table')
            self.cluster_comparison.setHorizontalHeaderLabels((
                'Rank', 'Cluster', 'Site', 'Best energy\nkcal/mol', 'Median energy\nkcal/mol',
                'Poses', 'Seeds', 'Starting shapes', 'PLIP', 'GNINA CNNscore', 'Vina rank',
            ))
            add_confidence_headers(self.cluster_comparison, 11)
            self.cluster_comparison.setHorizontalHeaderItem(13, QtWidgets.QTableWidgetItem('Score'))
            self.cluster_comparison.setColumnHidden(11, True)
            self.cluster_comparison.setColumnHidden(12, True)
            self.cluster_comparison.setColumnHidden(9, True)
            self.cluster_comparison.setColumnHidden(10, True)
            cluster_header = self.cluster_comparison.horizontalHeader()
            for visual, logical in enumerate((2, 0, 13, 11, 12, 1, 9, 10, 3, 4, 5, 6, 7, 8)):
                cluster_header.moveSection(cluster_header.visualIndex(logical), visual)
            self.cluster_comparison.horizontalHeaderItem(9).setToolTip(
                "Highest GNINA pose score in the cluster. Select the cluster to see that pose."
            )
            self.cluster_comparison.horizontalHeaderItem(10).setToolTip(
                "Rank by the lowest Vina energy in this cluster, within its docking site."
            )
            self.cluster_comparison.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
            self.cluster_comparison.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
            self.cluster_comparison.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
            enable_table_sorting(self.cluster_comparison)
            self.cluster_comparison.sortItems(0, QtCore.Qt.SortOrder.AscendingOrder)
            self.cluster_comparison.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
            self.cluster_comparison.horizontalHeader().setStretchLastSection(True)
            self.cluster_comparison.setToolTip('Compare retained pose clusters. Ctrl/Cmd-click or Shift-click to overlay several; the 2D panel is hidden for a multiple selection. Click column headings to sort.')
            # Tables scroll internally; empty rows should not occupy the
            # structural review and interaction-diagram area.
            self.screening_results.setMinimumHeight(70)
            self.screening_results.setMaximumHeight(120)
            self.cluster_comparison.setMinimumHeight(75)
            self.cluster_comparison.setMaximumHeight(220)

            interaction_note = ExplanationLabel(
                'Select a row to view or calculate its PLIP contacts.',
                'Reading docking results and interactions',
                "Cluster comparison columns:\n"
                "Rank: ordering within the docking site. Vina uses lower energies. "
                "When GNINA scores are available, the GNINA rank uses higher pose scores.\n"
                "Cluster: the identifier for a group of similar docked poses.\n"
                "Site: the docking region where the poses were generated.\n"
                "Best energy: the lowest docking score among poses in the cluster.\n"
                "Median energy: the middle score after sorting the cluster's pose scores; for an even number, the upper middle score is used.\n"
                "Poses: how many retained docked poses are in the cluster.\n"
                "Seeds: how many distinct random-seed searches contributed poses to the cluster.\n"
                "Starting shapes: how many distinct prepared ligand conformations contributed poses to the cluster. A starting shape is not itself a docked pose.\n"
                "PLIP: whether a saved interaction diagram is available for the cluster's representative pose.\n\n"
                "The run initially prepares PLIP diagrams for the requested number of lowest-energy clusters. "
                "Other clusters can be calculated on demand, and saved interactions are reused. "
                "More seeds or starting shapes supporting a cluster do not prove that its pose is correct. "
                "Docking scores and predicted contacts do not establish binding affinity. Vina and AD4 use different "
                "energy scales and should not be combined into one ranking. All-pose review shows retained alternatives."
            )
            interaction_note.setObjectName("results_interaction_note")
            interaction_note.setWordWrap(True)

            self.renderer_status = QtWidgets.QLabel()
            self.renderer_status.setObjectName("poseedit_runtime_status")
            self.renderer_status.setWordWrap(True)
            if renderer_status["status"] == "available":
                self.renderer_status.setText("Local interaction renderer ready")
                self.renderer_status.setStyleSheet("color:#176b35")
                self.renderer_status.hide()
                interaction_note.set_content(interaction_note.summary_text,
                                             interaction_note.details_text + '\n\nLocal interaction renderer ready.')
            else:
                self.renderer_status.setText(
                    "Local interaction renderer unavailable — "
                    + ", ".join(renderer_status["missing"])
                )
                self.renderer_status.setStyleSheet("color:#8b1e1e")

            self.review_mode = QtWidgets.QComboBox()
            self.review_mode.setObjectName("pose_review_mode")
            self.review_mode.addItem("Clusters", "clusters")
            self.review_mode.addItem("All poses", "all_poses")
            self.review_mode.hide()
            self.review_mode_buttons = QtWidgets.QWidget()
            mode_layout = QtWidgets.QHBoxLayout(self.review_mode_buttons)
            mode_layout.setContentsMargins(0, 0, 0, 0)
            self.clusters_mode = QtWidgets.QRadioButton('Clusters')
            self.poses_mode = QtWidgets.QRadioButton('All poses')
            mode_layout.addWidget(self.clusters_mode)
            mode_layout.addWidget(self.poses_mode)
            mode_layout.addStretch(1)
            self.detailed_columns = QtWidgets.QCheckBox('Details')
            self.detailed_columns.setToolTip('Show additional result columns, including pose source rank and affinity. CSV exports always include all fields.')
            mode_layout.addWidget(self.detailed_columns)
            self.export_ranked_poses_button = QtWidgets.QPushButton('Export poses…')
            self.export_ranked_poses_button.setObjectName('export_ranked_poses_button')
            self.export_ranked_poses_button.setToolTip(
                'Export the full ranked pose list for the selected compound as CSV. Ranking is within each site and scoring model.'
            )
            self.export_ranked_poses_button.setEnabled(False)
            mode_layout.addWidget(self.export_ranked_poses_button)
            self.clusters_mode.setChecked(True)
            self.clusters_mode.toggled.connect(lambda checked: self.review_mode.setCurrentIndex(0) if checked else None)
            self.poses_mode.toggled.connect(lambda checked: self.review_mode.setCurrentIndex(1) if checked else None)
            self.review_mode.currentIndexChanged.connect(lambda index: self.clusters_mode.setChecked(True) if index == 0 else self.poses_mode.setChecked(True))
            self.cluster_filter = QtWidgets.QComboBox()
            self.cluster_filter.setObjectName("pose_cluster_filter")
            self.cluster_filter.addItem("All clusters", None)
            self.cluster_filter.setVisible(False)
            self.diagram_choice = QtWidgets.QComboBox()
            self.diagram_choice.setObjectName("interaction_diagram_choice")
            self.diagram_choice.setToolTip('Saved interaction diagrams. Select another cluster in the comparison table to generate its interactions.')
            self.diagram_choice.setAccessibleName('Saved interaction diagrams')
            self.diagram_choice_label = QtWidgets.QLabel('Saved interaction diagrams')
            self.diagram_choice_label.setBuddy(self.diagram_choice)
            self.diagram_choice.hide()
            self.diagram_choice_label.hide()

            self.diagram_view = InteractionDiagramLabel(
                "Select a screened compound to review its retained PLIP diagrams."
            )
            self.diagram_view.setObjectName("interaction_diagram_view")
            self.diagram_view.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            self.diagram_view.setWordWrap(True)
            self.diagram_view.setMinimumHeight(220)
            self.diagram_view.setFrameShape(QtWidgets.QFrame.Shape.StyledPanel)
            self.diagram_view.setToolTip(
                "Click the ligand diagram to highlight the matching retained pose in the 3D viewer."
            )
            self.diagram_scroll = QtWidgets.QScrollArea()
            self.diagram_scroll.setObjectName("interaction_diagram_scroll")
            self.diagram_scroll.setWidgetResizable(True)
            self.diagram_scroll.setWidget(self.diagram_view)
            self.diagram_scroll.setMinimumHeight(240)

            zoom_row = QtWidgets.QHBoxLayout()
            self.interaction_context = QtWidgets.QLabel("No pose selected")
            self.interaction_context.setObjectName("interaction_pose_context")
            self.interaction_zoom = QtWidgets.QComboBox()
            self.interaction_zoom.setObjectName("interaction_zoom")
            for label, value in (("Fit", 0), ("50%", 50), ("100%", 100), ("200%", 200)):
                self.interaction_zoom.addItem(label, value)
            zoom_row.addWidget(self.interaction_context, 1)
            self.interaction_zoom_label = QtWidgets.QLabel("Diagram zoom:")
            zoom_row.addWidget(self.interaction_zoom_label)
            zoom_row.addWidget(self.interaction_zoom)

            self.pose_results = QtWidgets.QTableWidget(0, 19)
            self.pose_results.setHorizontalHeader(ScoreHeader(self.pose_results))
            self.pose_results.setObjectName("expanded_pose_results")
            enable_table_sorting(self.pose_results)
            self.pose_results.sortItems(0, QtCore.Qt.SortOrder.AscendingOrder)
            self.pose_results.setHorizontalHeaderLabels((
                "Pose", "Cluster", "Docking energy\nkcal/mol", "Representative", "Seed", "Conformer", "Model", "PLIP",
                "Site", "Source rank", "Ranks by", "GNINA CNNscore", "GNINA predicted pK", "Boltz-2 predicted site pIC50",
            ))
            add_confidence_headers(self.pose_results, 14)
            self.pose_results.setHorizontalHeaderItem(16, QtWidgets.QTableWidgetItem('Cluster\nrank'))
            self.pose_results.setHorizontalHeaderItem(17, QtWidgets.QTableWidgetItem('Score'))
            self.pose_results.setHorizontalHeaderItem(18, QtWidgets.QTableWidgetItem('Pose source'))
            self.pose_results.setColumnHidden(14, True)
            self.pose_results.setColumnHidden(15, True)
            header = self.pose_results.horizontalHeader()
            for visual, logical in enumerate((0, 8, 16, 17, 14, 15, 18, 9, 10, 11, 2, 12, 13, 1, 3, 4, 5, 6, 7)):
                header.moveSection(header.visualIndex(logical), visual)
            for column, tooltip in {
                2: 'Docking energy in kcal/mol from the configured engine, such as Vina.',
                9: 'Pose rank within this site and pose source. Vina and Boltz-2 poses can each have a source rank of 1.',
                10: 'The score used to rank the poses in this group.',
                11: 'Unitless GNINA pose-ranking score. Higher scores rank first in GNINA groups.',
                12: 'GNINA predicted affinity for this pose on its scored receptor, in pK units. This estimate is separate from the ranking score.',
                13: 'Boltz-2 predicted pIC50 from the separate affinity pass for this ligand and site. The same site estimate applies to the rows shown for that site.',
                16: 'Rank in the cluster review for this site. Only the representative pose in each ranked cluster receives this rank.',
            }.items():
                self.pose_results.horizontalHeaderItem(column).setToolTip(tooltip)
            self.pose_results.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
            self.pose_results.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
            self.pose_results.setToolTip('Ctrl/Cmd-click or Shift-click to overlay several poses. Click column headings to sort.')
            self.pose_results.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
            self.pose_results.setVisible(False)
            for table in (self.cluster_comparison, self.pose_results):
                vertical = table.verticalHeader()
                vertical.setMinimumSectionSize(vertical.defaultSectionSize())
                vertical.setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
            self.cluster_gnina_available = False
            self.pose_score_columns = set()
            self.detailed_columns.toggled.connect(self.update_result_columns)
            self.update_result_columns()

            buttons = QtWidgets.QGridLayout()
            self.open_report_button = QtWidgets.QPushButton("Open screening report")
            self.dock_more_button = QtWidgets.QPushButton('Start another docking run…')
            self.dock_more_button.setToolTip('Dock the same compounds again or select different compounds using this project’s approved protocol.')
            self.choose_run_reports_button = QtWidgets.QPushButton('Choose runs for reports…')
            self.dock_more_button.setToolTip('Screen additional compounds using this project’s retained protocol in a separate results folder.')
            self.open_pose_session_button = QtWidgets.QPushButton("Open selected pose session")
            self.sync_pose_button = QtWidgets.QPushButton("Show selected pose in PyMOL")
            self.sync_pose_button.setObjectName("sync_selected_pose_button")
            self.sync_pose_button.setEnabled(False)
            self.open_diagram_button = QtWidgets.QPushButton("Open 2D/3D review")
            self.open_diagram_button.setObjectName("open_interaction_diagram_button")
            self.reference_scores_button = QtWidgets.QPushButton("Compare pocket reference scores…")
            self.reference_scores_button.setObjectName("compare_pocket_reference_scores_button")
            self.reference_scores_button.setToolTip(
                "Dock the original ligand and unique same-pocket PDB ligands with the current study settings."
            )
            self.template_guidance_button = QtWidgets.QPushButton("Try template-guided placement…")
            self.template_guidance_button.setObjectName("try_template_guidance_button")
            self.template_guidance_button.setToolTip(
                "Compare the selected Vina ligand with retained PDB ligands. Review exact matches and "
                "very similar analogues before choosing a template for experimental refinement."
            )
            buttons.addWidget(self.dock_more_button, 2, 0, 1, 2)
            buttons.addWidget(self.choose_run_reports_button, 3, 0, 1, 2)
            buttons.addWidget(self.open_pose_session_button, 0, 1)
            buttons.addWidget(self.sync_pose_button, 1, 0)
            buttons.addWidget(self.open_diagram_button, 1, 1)
            buttons.addWidget(self.reference_scores_button, 4, 0, 1, 2)
            self.qm_button = QtWidgets.QPushButton("Calculate QM charges…")
            self.qm_button.setToolTip("Calculate local quantum partial charges for the selected pose. This may take several minutes.")
            self.qm_button.setEnabled(False)
            buttons.addWidget(self.qm_button, 5, 0, 1, 2)
            buttons.addWidget(self.template_guidance_button, 6, 0, 1, 2)
            self.qm_mount = QtWidgets.QWidget()
            QtWidgets.QVBoxLayout(self.qm_mount).setContentsMargins(0, 0, 0, 0)
            self.qm_mount.hide()
            buttons.addWidget(self.qm_mount, 6, 0, 1, 2)

            layout.addLayout(session_row)
            layout.addWidget(self.open_report_button, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
            layout.addWidget(warning)
            summary_label = QtWidgets.QLabel('Compound summary · all clusters')
            summary_label.setToolTip('One row per compound. Best energy is the lowest score across its retained poses; changing clusters does not change this summary.')
            layout.addWidget(summary_label)
            layout.addWidget(self.screening_results)
            self.ligand_warning = QtWidgets.QLabel()
            self.ligand_warning.setObjectName("experimental_ligand_warning")
            self.ligand_warning.setWordWrap(True)
            self.ligand_warning.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            self.ligand_warning.setStyleSheet(warning.styleSheet())
            self.ligand_warning.hide()
            layout.addWidget(self.ligand_warning)
            layout.addWidget(self.review_mode)
            layout.addWidget(self.review_mode_buttons)
            selection_hint = QtWidgets.QLabel('Ctrl/Cmd-click to compare poses.')
            selection_hint.setWordWrap(True)
            selection_hint.setToolTip('Click a heading to sort. Shift-click linked score headings to sort by score.')
            layout.addWidget(selection_hint)
            self.cluster_comparison_label = QtWidgets.QLabel('Cluster comparison · green = lowest energy')
            self.site_filter = QtWidgets.QComboBox()
            self.site_filter.setObjectName('results_site_filter')
            self.site_filter.setAccessibleName('Docking site results')
            self.site_filter.hide()
            from .pose_recovery import RecoveryPanel
            self.pose_recovery = RecoveryPanel()
            layout.addWidget(self.pose_recovery)
            layout.addWidget(self.cluster_comparison_label)
            layout.addWidget(self.site_filter)
            layout.addWidget(self.cluster_comparison)
            layout.addWidget(self.cluster_filter)
            layout.addWidget(self.pose_results)
            layout.addSpacing(8)
            layout.addWidget(interaction_note)
            layout.addWidget(self.renderer_status)
            layout.addWidget(self.diagram_choice_label)
            layout.addWidget(self.diagram_choice)
            self.smooth_site_pan = QtWidgets.QCheckBox("Animate movement between sites")
            self.smooth_site_pan.setObjectName("animate_site_changes")
            self.smooth_site_pan.setChecked(True)
            self.smooth_site_pan.setToolTip("Uncheck to move immediately between docking sites.")
            layout.addWidget(self.smooth_site_pan)
            layout.addLayout(zoom_row)
            layout.addWidget(self.diagram_scroll)
            layout.addLayout(buttons)

        def update_result_columns(self, *_args):
            detailed = self.detailed_columns.isChecked()
            for column in (3, 4, 5, 6):
                self.screening_results.setColumnHidden(column, not detailed)
            for column in range(1, 11):
                if column != 2:
                    self.cluster_comparison.setColumnHidden(column, not detailed or (
                        column in (9, 10) and not self.cluster_gnina_available))
            self.cluster_comparison.setColumnHidden(13, detailed)
            for column in (*range(1, 8), 9, 10, 11, 12, 13, 18):
                self.pose_results.setColumnHidden(column, not detailed or (
                    11 <= column <= 13 and column not in self.pose_score_columns))
            self.pose_results.setColumnHidden(17, detailed)
            for table, widths, confidence in (
                (self.cluster_comparison, {0: 80, 2: 48, 13: 64}, (11, 12)),
                (self.pose_results, {0: 48, 8: 40, 16: 60, 17: 64}, (14, 15)),
            ):
                header = table.horizontalHeader()
                resize_mode = QtWidgets.QHeaderView.ResizeMode
                header.setStretchLastSection(False)
                if detailed:
                    header.setSectionResizeMode(resize_mode.ResizeToContents)
                else:
                    for column, width in widths.items():
                        header.setSectionResizeMode(column, resize_mode.Fixed)
                        header.resizeSection(column, width)
                    for column in confidence:
                        header.setSectionResizeMode(column, resize_mode.Stretch)
            for table in (self.screening_results, self.cluster_comparison, self.pose_results):
                if _args:
                    table.horizontalScrollBar().setValue(0)
                if detailed or table is self.screening_results:
                    table.resizeColumnsToContents()

        def set_viewer_presentation(self, *, embedded: bool) -> None:
            """Keep external-session actions out of the embedded-viewer workflow."""
            self.smooth_site_pan.setVisible(embedded)
            self.open_pose_session_button.setVisible(not embedded)
            # Embedded pose selection already updates the structure directly.
            # The companion viewer retains the manual synchronization action.
            self.sync_pose_button.setVisible(not embedded)
            self.diagram_scroll.setVisible(not embedded)
            self.interaction_zoom.setVisible(not embedded)
            self.interaction_zoom_label.setVisible(not embedded)
            self.sync_pose_button.setText(
                "Show selected pose in interactive structure"
                if embedded else "Show selected pose in PyMOL"
            )
else:
    class ResultsReviewPanel:  # pragma: no cover
        def __init__(self, *_args, **_kwargs):
            raise RuntimeError(f"The selected PyQt6 runtime is unavailable: {QT_IMPORT_ERROR}")
