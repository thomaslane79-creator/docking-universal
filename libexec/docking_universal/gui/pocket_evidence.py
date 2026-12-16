"""Detachable presentation of experimental evidence for pocket decisions."""

from __future__ import annotations

import json
import html

from .qt import QtCore, QtGui, QtWidgets
from .explanations import ExplanationLabel, ExplanationWindow
from .navigation_table import enable_table_sorting, numeric_cell

from ..pocket_metadata import LIGAND_EVIDENCE_GREEN as LIGAND_EVIDENCE_COLOR
from ..figure_theme import Gui

OBSTRUCTION_COLOR = Gui.obstruction
OBSTRUCTION_BACKGROUND = Gui.obstruction_background


def has_obstruction_warning(conformation: dict) -> bool:
    return bool(conformation.get("box_decision_warning")) or conformation.get("status") == "conformationally_incompatible"


def conformation_summary(conformation: dict) -> tuple[str, str]:
    """Describe the actual ligand-accessibility test, not all rotamer changes."""
    status = conformation.get("status", "not_evaluated")
    if status == "conformationally_incompatible":
        residues = ", ".join(
            f"{item.get('name', 'UNK')}{item.get('number', '?')}{item.get('chain', '')}"
            for item in conformation.get("occluding_residues", [])
        )
        return (
            f"Possible ligand obstruction: {residues or 'review residues'}",
            "The current side chain overlaps an aligned deposited ligand more than the "
            "ligand-bound side chain does. This suggests a possible obstruction, not proof "
            "of flexibility. Review whether rigid docking is appropriate. "
            "This flags protein side-chain overlaps, not all protein or ligand rotamer changes.",
        )
    if status == "reviewed_no_geometric_incompatibility":
        return (
            "No ligand obstruction found",
            "No side-chain obstruction was found in the matched deposited-ligand comparisons. "
            "Side-chain conformations may still differ; this does not validate the docking site.",
        )
    return (
        "Ligand obstruction not evaluated",
        "No matched deposited-ligand comparisons were available for this region's "
        "obstruction test. This does not mean no rotamer differences exist.",
    )


class EvidenceText(QtWidgets.QPlainTextEdit):
    """Scrollable text with a stable viewport, independent of message length."""

    def text(self) -> str:
        return self.toPlainText()

    def setText(self, text: str) -> None:
        self.setPlainText(text)

    def set_conformation_text(self, conformation: dict, *, compact: bool = False) -> None:
        """Repeat the plot's caution key, without exporting text-dependent sizing."""
        summary, explanation = conformation_summary(conformation)
        warning = has_obstruction_warning(conformation)
        heading = f"!  {summary}" if warning else summary
        brief = (
            conformation.get('obstruction_overlay_summary') or "Side-chain overlap only; not proof of flexibility."
            if conformation.get("status") == "conformationally_incompatible" else
            "This does not validate the docking site."
            if conformation.get("status") == "reviewed_no_geometric_incompatibility" else
            "Missing comparisons do not establish absence of differences."
        )
        self.setPlainText(heading if compact else f"{heading}\n{brief}")
        if warning:
            cursor = QtGui.QTextCursor(self.document())
            cursor.select(QtGui.QTextCursor.SelectionType.BlockUnderCursor)
            emphasis = QtGui.QTextCharFormat()
            emphasis.setFontWeight(QtGui.QFont.Weight.Bold)
            emphasis.setFontPointSize(self.font().pointSizeF() + 1)
            cursor.mergeCharFormat(emphasis)
            cursor = QtGui.QTextCursor(self.document())
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.NextCharacter,
                                QtGui.QTextCursor.MoveMode.KeepAnchor)
            symbol = QtGui.QTextCharFormat()
            symbol.setForeground(QtGui.QColor(OBSTRUCTION_COLOR))
            symbol.setFontPointSize(self.font().pointSizeF() + 1)
            cursor.mergeCharFormat(symbol)
        self.setToolTip(f"{heading}\n{explanation}")
        self.set_evidence_style(warning=warning)

    def set_evidence_style(self, *, warning: bool) -> None:
        """Style only the text and scrollbar, not native arrow subcontrols.

        Unscoped padding/background rules also affect macOS scrollbar controls
        and leave an arrow/track border until the first scroll repaint.
        Keep the reserved gutter but use one plain, arrow-free thumb instead.
        """
        background, foreground, thumb = (
            (OBSTRUCTION_BACKGROUND, "#332600", "#aa9256") if warning
            else ("#f2f4f6", "#333333", "#8a9299")
        )
        self.setObjectName("evidence_text")
        self.setStyleSheet(
            f"QPlainTextEdit#evidence_text {{background:{background};color:{foreground};padding:6px;"
            f"border:1px solid {OBSTRUCTION_COLOR if warning else background};border-radius:4px;}}"
            f"QPlainTextEdit#evidence_text QScrollBar:vertical {{background:{background};width:10px;margin:3px 1px;}}"
            f"QPlainTextEdit#evidence_text QScrollBar::handle:vertical {{background:{thumb};min-height:24px;border-radius:4px;}}"
            "QPlainTextEdit#evidence_text QScrollBar::add-line:vertical,"
            "QPlainTextEdit#evidence_text QScrollBar::sub-line:vertical {height:0px;border:none;background:transparent;}"
            "QPlainTextEdit#evidence_text QScrollBar::up-arrow:vertical,"
            "QPlainTextEdit#evidence_text QScrollBar::down-arrow:vertical {width:0px;height:0px;background:transparent;}"
            "QPlainTextEdit#evidence_text QScrollBar::add-page:vertical,"
            "QPlainTextEdit#evidence_text QScrollBar::sub-page:vertical {background:transparent;}"
        )


class EvidenceSelectionTable(QtWidgets.QTableWidget):
    """A second plain click hides a viewed ligand; modifiers retain Qt semantics."""

    def __init__(self, rows, columns, parent=None):
        super().__init__(rows, columns, parent)
        # Let the table frame supply the palette background. An opaque viewport
        # lets Qt copy old row pixels when it scrolls beside the OpenGL canvas.
        self.setBackgroundRole(QtGui.QPalette.ColorRole.Base)
        self.setAutoFillBackground(True)
        self.viewport().setAutoFillBackground(False)
        self.viewport().setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent, False)

    def mousePressEvent(self, event):
        index = self.indexAt(event.position().toPoint())
        self._hiding_row = bool(
            event.button() == QtCore.Qt.MouseButton.LeftButton
            and event.modifiers() == QtCore.Qt.KeyboardModifier.NoModifier
            and index.isValid() and self.selectionModel().isRowSelected(index.row())
        )
        if self._hiding_row:
            self.selectionModel().select(index,
                QtCore.QItemSelectionModel.SelectionFlag.Deselect
                | QtCore.QItemSelectionModel.SelectionFlag.Rows)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if getattr(self, '_hiding_row', False):
            self._hiding_row = False
            event.accept()
            return
        super().mouseReleaseEvent(event)


class PocketEvidencePanel(QtWidgets.QScrollArea):
    ligandRequested = QtCore.pyqtSignal(str)
    ligandCenterRequested = QtCore.pyqtSignal(str)
    ligandsRequested = QtCore.pyqtSignal(list)
    selectionChanged = QtCore.pyqtSignal(list)
    interactionsRequested = QtCore.pyqtSignal(dict)
    residuesRequested = QtCore.pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("pocket_evidence_panel")
        self.setWidgetResizable(True)
        # Reserve the gutter even when one candidate has less evidence. A
        # disappearing scrollbar changes wrapping and propagates layout hints.
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        content = QtWidgets.QWidget()
        self.setWidget(content)
        # QScrollArea enables autofill when it takes the widget. Keep the
        # moving content transparent so Qt repaints it within the viewport.
        content.setAutoFillBackground(False)
        self.paint_scope = self
        layout = QtWidgets.QVBoxLayout(content)
        layout.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetMinimumSize)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        self.content_layout = layout
        self.evidence_header = QtWidgets.QWidget()
        header_layout = QtWidgets.QHBoxLayout(self.evidence_header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(6)
        self.evidence_symbol = QtWidgets.QLabel()
        self.evidence_symbol.setFixedSize(20, 20)
        ratio = self.devicePixelRatioF()
        ring = QtGui.QPixmap(round(20 * ratio), round(20 * ratio))
        ring.setDevicePixelRatio(ratio)
        ring.fill(QtCore.Qt.GlobalColor.transparent)
        painter = QtGui.QPainter(ring)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setPen(QtGui.QPen(QtGui.QColor(LIGAND_EVIDENCE_COLOR), 2.5))
        painter.drawEllipse(QtCore.QRectF(3, 3, 14, 14))
        painter.end()
        self.evidence_symbol.setPixmap(ring)
        self.evidence_title = QtWidgets.QLabel("Ligand evidence")
        title_font = self.evidence_title.font()
        title_font.setBold(True)
        self.evidence_title.setFont(title_font)
        self.evidence_title.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        header_layout.addWidget(self.evidence_symbol)
        header_layout.addWidget(self.evidence_title, 1)
        self.evidence_header.setFixedHeight(max(20, self.evidence_title.fontMetrics().lineSpacing()))
        self.evidence_header.setToolTip(
            "The green ring marks a selected input ligand or a possible ligand from a related structure; "
            "Transferred ligands qualify only if a heavy atom is within 4 Å of the input receptor. "
            "unknown roles remain visible. A gray dashed ring marks only known supporting components. "
            "These are display groups, not a determination of biological activity. "
            "The table distinguishes the input-structure ligand from observations in related protein structures, "
            "not newly docked poses from this run. Input coordinates alone do not establish experimental validation. "
            "This evidence does not approve a docking region."
        )
        self.heading = QtWidgets.QLabel("Select a docking-box candidate to inspect its evidence.")
        self.heading.setWordWrap(True)
        self.heading.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self.heading.setMinimumHeight(self.heading.fontMetrics().lineSpacing() * 2)
        self.evidence_summary = QtWidgets.QFrame()
        self.evidence_summary.setObjectName("ligand_evidence_summary")
        self.evidence_summary.setStyleSheet(
            f"QFrame#ligand_evidence_summary {{background:#effaf4;border:1px solid {LIGAND_EVIDENCE_COLOR};border-radius:4px;}}"
            "QFrame#ligand_evidence_summary QLabel {color:#1d3b2a;background:transparent;border:none;}"
        )
        summary_layout = QtWidgets.QHBoxLayout(self.evidence_summary)
        summary_layout.setContentsMargins(8, 7, 8, 7)
        self.lookup_status = ExplanationLabel('', 'Public PDB lookup coverage', '')
        self.lookup_status.setWordWrap(True)
        self.lookup_status.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Minimum)
        self.lookup_status.setMinimumHeight(self.lookup_status.fontMetrics().lineSpacing() * 2 + 12)
        self.lookup_status.hide()
        layout.addWidget(self.lookup_status)
        self.preparation_issues = QtWidgets.QPlainTextEdit()
        self.preparation_issues.setObjectName('box_receptor_preparation_issues')
        self.preparation_issues.setReadOnly(True)
        self.preparation_issues.setFixedHeight(self.fontMetrics().lineSpacing() * 2 + 22)
        self.preparation_issues.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self.preparation_row = QtWidgets.QWidget()
        preparation_layout = QtWidgets.QHBoxLayout(self.preparation_row)
        preparation_layout.setContentsMargins(0, 0, 0, 0)
        preparation_layout.setSpacing(6)
        preparation_layout.addWidget(self.preparation_issues, 1)
        self.preparation_details_button = QtWidgets.QPushButton('Receptor changes…')
        self.preparation_details_button.setObjectName('receptor_change_details')
        self.preparation_details_button.clicked.connect(self.show_preparation_details)
        preparation_layout.addWidget(self.preparation_details_button)
        self.preparation_row.hide()
        layout.addWidget(self.preparation_row)
        self._preparation_details_window = None
        self._preparation_detail_text = ''
        summary_layout.setSpacing(4)
        self._fit_evidence_title()
        summary_layout.addWidget(self.evidence_header)
        summary_layout.addWidget(self.heading, 1)
        self.evidence_summary.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self.evidence_summary.setMinimumHeight(max(self.evidence_header.height(), self.heading.minimumHeight()) + 14)
        self.warning = EvidenceText()
        self.warning.setReadOnly(True)
        self.warning.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.warning.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
            | QtCore.Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.warning.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        self.warning.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self.warning.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.warning.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.warning.set_evidence_style(warning=True)
        # A text viewport does not export QLabel's text-dependent height-for-
        # width to the outer dock. Only its contents scroll, never the panels.
        self.warning_scroll = self.warning
        self.warning_scroll.setFixedHeight(self.warning.fontMetrics().lineSpacing() * 3 + 16)
        self._embedded_presentation = False
        self._obstructing_residues = []
        self._residue_highlighted = False
        self._guide_window = None
        self._obstruction_details_window = None
        self._conformation = {}
        self.highlight_obstruction_button = QtWidgets.QPushButton("Highlight obstructing residues")
        self.highlight_obstruction_button.setObjectName("highlight_evidence_residues_button")
        self.highlight_obstruction_button.setCheckable(True)
        self.highlight_obstruction_button.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        self.highlight_obstruction_button.setToolTip(
            "Click to show the recorded residue(s); click again to remove this highlight. "
            "Keeps camera and colors unchanged; does not change docking inputs. "
            "This warning identifies possible obstruction, not every rotamer change."
        )
        self.highlight_obstruction_button.clicked.connect(self._request_residues)
        # Reserve a stable row so P1/P2 navigation cannot move the evidence
        # table when only one candidate has a residue-highlight action.
        self.highlight_row = QtWidgets.QWidget()
        highlight_layout = QtWidgets.QHBoxLayout(self.highlight_row)
        highlight_layout.setContentsMargins(0, 0, 0, 0)
        highlight_layout.setSpacing(4)
        highlight_layout.addWidget(self.highlight_obstruction_button)
        self.guide_button = QtWidgets.QPushButton("Guide…")
        self.guide_button.setToolTip("Walk through pocket, ligand and residue evidence review")
        self.guide_button.clicked.connect(self.show_review_guide)
        highlight_layout.addStretch()
        self.obstruction_details_button = QtWidgets.QPushButton("Details…")
        self.obstruction_details_button.setToolTip("How the obstruction rule works and what this candidate's evidence shows")
        self.obstruction_details_button.clicked.connect(self.show_obstruction_details)
        highlight_layout.addWidget(self.obstruction_details_button)
        highlight_layout.addWidget(self.guide_button)
        self.highlight_row.setFixedHeight(self.guide_button.sizeHint().height())
        self.highlight_row.hide()
        self.highlight_obstruction_button.hide()
        self.table = EvidenceSelectionTable(0, 6)
        self.table.setHorizontalHeaderLabels(("Class", "PDB", "Ligand", "Cα RMSD (Å)", "Identity", "Coverage"))
        self._normal_row_height = self.table.verticalHeader().defaultSectionSize()
        self.table.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Ignored)
        self.set_compact_height(False)
        enable_table_sorting(self.table)
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setToolTip('Click to show or hide a ligand. Double-click to center it without changing zoom.')
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        # Column geometry belongs to the panel, not the selected candidate's
        # row contents. Empty evidence must not pull headings/text leftwards.
        self.table.horizontalHeader().setSectionResizeMode(QtWidgets.QHeaderView.ResizeMode.Fixed)
        metrics = self.table.fontMetrics()
        for column, sample in enumerate((
            "close structural homolog", "2R8N", "Ligand", "Cα RMSD (Å)", "Identity", "Coverage",
        )):
            self.table.setColumnWidth(column, metrics.horizontalAdvance(sample) + 24)
        self.note = ExplanationLabel(
            'Double-click an observation to view its ligand. Viewing does not approve a region.',
            'Viewing experimental ligand evidence',
            "Double-click an observation to show its aligned deposited ligand in PyMOL. "
            "Experimental correspondence supports a decision; it does not approve a box."
        )
        self.note.setWordWrap(True)
        self.note.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        self.compare_button = QtWidgets.QPushButton("Show selected observations in PyMOL")
        self.compare_button.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self.compare_button.setEnabled(False)
        self.compare_button.clicked.connect(self._request_selected_ligands)
        self.render_2d_button = QtWidgets.QPushButton("Render 2D interactions")
        self.render_2d_button.setEnabled(False)
        self.render_2d_button.setToolTip("Calculate interactions in the original deposited structure using retained local chemistry.")
        self.render_2d_button.clicked.connect(self._request_interactions)
        layout.addWidget(self.warning_scroll)
        layout.addWidget(self.highlight_row)
        layout.addWidget(self.evidence_summary)
        layout.addWidget(self.table, 1)
        self.supporting_toggle = QtWidgets.QCheckBox('Show supporting components')
        self.supporting_toggle.setObjectName('show_supporting_evidence_components')
        self.supporting_toggle.setToolTip('Show sugars, cofactors and common crystallization agents as supporting components, not ligand evidence.')
        self.supporting_toggle.toggled.connect(self._refresh_supporting_components)
        self.supporting_toggle.hide()
        layout.addWidget(self.supporting_toggle)
        self.additional_input_toggle = QtWidgets.QCheckBox('Other input ligands inside this box')
        self.additional_input_toggle.hide()
        self.additional_input_toggle.setToolTip(
            'Adds other ligands from the loaded structure that fit inside the selected docking box. '
            'Click an added row in the evidence list to show the ligand in 3D.'
        )
        self.additional_input_toggle.toggled.connect(self._refresh_supporting_components)
        layout.addWidget(self.additional_input_toggle)
        self.fragment_filter = QtWidgets.QWidget()
        self.fragment_filter.hide()
        fragment_layout = QtWidgets.QVBoxLayout(self.fragment_filter)
        fragment_layout.setContentsMargins(0, 0, 0, 0)
        fragment_layout.setSpacing(2)
        self.fragment_toggle = QtWidgets.QCheckBox('Include fragments from related PDB entries')
        fragment_help = QtWidgets.QLabel(
            'The count is for this site. A ligand qualifies if the PDB structure title names it '
            'and either the structure or publication title contains “fragment”.'
        )
        fragment_help.setWordWrap(True)
        fragment_help.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        self.fragment_toggle.setAccessibleDescription(fragment_help.text())
        self.fragment_toggle.toggled.connect(self._refresh_supporting_components)
        fragment_layout.addWidget(self.fragment_toggle)
        fragment_layout.addWidget(fragment_help)
        layout.addWidget(self.fragment_filter)
        layout.addWidget(self.compare_button)
        layout.addWidget(self.render_2d_button)
        layout.addWidget(self.note)
        self.table.itemDoubleClicked.connect(self._request_ligand)
        self.table.itemSelectionChanged.connect(self._selection_changed)

    def _fit_evidence_title(self) -> None:
        # Leave the remaining width for the wrapped counts, even on narrow docks.
        title = self.evidence_title
        self.evidence_header.setFixedWidth(title.fontMetrics().horizontalAdvance(title.text()) + 26)

    def set_compact_height(self, compact: bool) -> None:
        # Keep two readable rows, the column headings and the horizontal scrollbar.
        if getattr(self, '_compact_height', None) == compact:
            return
        self._compact_height = compact
        header = self.table.verticalHeader()
        row = self.table.fontMetrics().height() + 8 if compact else self._normal_row_height
        header.setDefaultSectionSize(row)
        self.table.setWordWrap(not compact)
        self.table.setMinimumHeight(self.table.horizontalHeader().sizeHint().height()
                                    + 2 * header.defaultSectionSize()
                                    + self.table.horizontalScrollBar().sizeHint().height()
                                    + 2 * self.table.frameWidth())

    def set_viewer_presentation(self, *, embedded: bool) -> None:
        """Live selection needs no load button; keep it for the companion fallback."""
        self._embedded_presentation = embedded
        self.compare_button.setVisible(not embedded)
        self.highlight_row.setVisible(embedded)
        self._update_residue_action()
        if embedded:
            self.note.setText(
                "Click to show or hide a ligand. Ctrl/Cmd-click selects several."
            )
        else:
            self.note.setText(
                "Double-click an observation to view its ligand. Viewing does not approve a region."
            )
            self.compare_button.setText("Show selected observations in PyMOL")

    def set_candidate(self, candidate: dict | None) -> None:
        evidence = (candidate or {}).get('evidence') or {}
        conformation = evidence.get('conformational_site_evidence') or {}
        observations = conformation.get('observations') or []
        if len(observations) > 1000:
            # Study-state revisions supply new immutable evidence objects. Avoid
            # serializing tens of thousands of comparisons for each repaint;
            # small/legacy records keep the full content fingerprint below.
            compact = dict(candidate)
            reduced = dict(evidence)
            reduced['conformational_site_evidence'] = {
                'object': id(conformation), 'observations': id(observations),
                'count': len(observations), 'status': conformation.get('status'),
                'warning': conformation.get('box_decision_warning'),
                'occluding_residues': conformation.get('occluding_residues'),
            }
            for key in ('site_group', 'site_group_presentation'):
                if key in reduced:
                    reduced[key] = {'object': id(reduced[key])}
            compact['evidence'] = reduced
            fingerprint = json.dumps(compact, sort_keys=True)
        else:
            fingerprint = json.dumps(candidate, sort_keys=True)
        if fingerprint == getattr(self, "_candidate_fingerprint", None):
            return
        # Replace a candidate as one paint transaction, not a sequence of
        # empty table, new text, resized columns, and filled table frames.
        self._display_candidate = candidate
        self._repaint_candidate()
        self._candidate_fingerprint = fingerprint

    def _refresh_supporting_components(self, *_):
        self._repaint_candidate()

    def _repaint_candidate(self):
        # In the main window the fixed action footer is outside this scroll
        # area. Repaint the table and footer as one update when options change.
        scope = self.paint_scope
        updates_enabled = scope.updatesEnabled()
        if updates_enabled:
            scope.setUpdatesEnabled(False)
        try:
            self._render_candidate(getattr(self, '_display_candidate', None))
        finally:
            if updates_enabled:
                scope.setUpdatesEnabled(True)

    def select_site_representative(self):
        """Show one retained observation for an evidence-defined site on entry."""
        if self._selected_paths():
            return False
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).data(QtCore.Qt.ItemDataRole.UserRole):
                self.table.selectRow(row)
                return True
        return False

    def set_lookup_status(self, record):
        fingerprint = json.dumps(record, sort_keys=True)
        if fingerprint == getattr(self, '_lookup_status_fingerprint', None):
            return
        self._lookup_status_fingerprint = fingerprint
        from ..services.pdb_lookup_status import lookup_notice
        text, warning = lookup_notice(record)
        summary = (
            'Local-only evidence: public PDB search is off.' if record.get('mode') == 'off' else
            'PDB search failed. Evidence could not be checked; this does not mean none exists.'
            if record.get('status') in {'unavailable', 'failed'} else
            'PDB lookup incomplete: some structures could not be retrieved; evidence may be missing.'
            if (record.get('coverage') or {}).get('failed_entry_count') else
            'PDB search completed: no qualifying observations found in the structures searched.'
            if record.get('status') == 'completed' and (record.get('coverage') or {}).get('observation_count') == 0 else
            'PDB search completed; result counts are unavailable.' if text else '')
        detail = record.get('detail') or record.get('error') or ''
        self.lookup_status.set_content(summary, text + ('\n\nDetails: ' + str(detail) if detail else ''))
        self.lookup_status.setVisible(bool(text))
        self.lookup_status.setToolTip(text + ('\n\nDetails: ' + str(detail) if detail else ''))
        self.lookup_status.setStyleSheet(
            'QLabel {background:#fff1b8;color:#392600;border:1px solid #a85b00;padding:5px;border-radius:4px;}'
            if warning else
            'QLabel {background:#edf5ff;color:#173a5e;border:1px solid #8bb7e8;padding:5px;border-radius:4px;}'
        )

    def _render_candidate(self, candidate: dict | None) -> None:
        scroll_position = self.verticalScrollBar().value()
        previous_paths = self._selected_paths()
        blocker = QtCore.QSignalBlocker(self.table)
        evidence = (candidate or {}).get("evidence", {})
        issues = evidence.get('receptor_model_review') or evidence.get('receptor_preparation_review') or {}
        lines = [issues['warning']] if issues.get('warning') else []
        removed_inside = [row for row in issues.get('residues', [])
                          if row.get('removed') and row.get('inside_box')]
        if removed_inside:
            names = ', '.join(f"{row['residue']} {row['chain'] or '(blank)'}:{row['number']}"
                              for row in removed_inside)
            lines.insert(0, f'WARNING: Removed from the receptor: {names}. '
                'At least one atom from these components was originally inside this docking box. '
                'Docking will not include interactions with them.')
        self.preparation_issues.setStyleSheet(
            'QPlainTextEdit {background:#fff1e8; color:#382014; border:1px solid #b65d2b;}'
            if removed_inside else '')
        reference_review = evidence.get('reviewed_incomplete_reference') or {}
        if reference_review:
            lines.insert(0, reference_review['warning'])
        if issues.get('category'):
            lines.append(issues['category'])
        if issues.get('scientific_concern'):
            lines.append(issues['scientific_concern'])
        for row in issues.get('residues', []):
            distance = row['minimum_distance_to_box_angstrom']
            location = 'inside this box' if row['inside_box'] else f'{distance:.2f} Å from this box'
            label = f"{row['residue']} {row['chain'] or '(blank)'}:{row['number']}"
            lines.append(f"Removed {label} — original location {location}" if row.get('removed')
                         else f"{label} — {location}")
        if any(row.get('removed') and row.get('inside_box') and row.get('original_position') is not None
               for row in issues.get('residues', [])):
            lines.append('Purple markers identify removals inside this docking box when you focus on this pocket in 3D.')
        if issues and not issues.get('residues'):
            lines.append('Distances to this box are not retained; the model-change warning still applies.'
                         if evidence.get('receptor_model_review') else
                         'No backend-named residue could be located in the deposited coordinates; inspect the retained preparation logs.')
        self._preparation_detail_text = '\n'.join(lines)
        if self._preparation_details_window is not None:
            self._preparation_details_window.set_content(self._preparation_detail_text)
        if evidence.get('receptor_model_review') and not reference_review:
            if removed_inside:
                names = ', '.join(f"{r['residue']} {r['chain'] or '(blank)'}:{r['number']}" for r in removed_inside)
                summary = f'Removed from receptor: {names} (inside this box). Docking excludes them.'
            elif issues.get('status') == 'model_change_evidence_unverified':
                summary = 'Receptor changes could not be verified. Review the details.'
            elif issues.get('changes_inside_box'):
                summary = 'Receptor changes affect this box. Review the details.'
            else:
                summary = 'Receptor changes were recorded. Review their locations in the details.'
            self.preparation_issues.setPlainText(summary)
        else:
            self.preparation_issues.setPlainText(self._preparation_detail_text)
        self.preparation_issues.setToolTip(self.preparation_issues.toPlainText())
        self.preparation_row.setVisible(bool(issues or reference_review))
        experimental = evidence.get("experimental_ligand_evidence") or {}
        local = evidence.get('input_ligand_evidence') or {}
        from ..services.molecule_inspection import split_component_observations
        extra_input = local.get('additional_observations') or []
        self.additional_input_toggle.setText(f'Other input ligands inside this box ({len(extra_input)})')
        self.additional_input_toggle.setVisible(bool(extra_input))
        local_all = list(local.get('observations') or [])
        if self.additional_input_toggle.isChecked():
            local_all.extend(extra_input)
        related_primary = list(experimental.get('observations') or [])
        related_all = related_primary + list((experimental.get('supporting_components') or {}).get('observations') or [])
        local_possible, local_supporting = split_component_observations(local_all)
        related_possible, related_supporting = split_component_observations(related_all)
        from ..services.molecule_inspection import ligand_display_role
        fragments = [item for item in related_possible if ligand_display_role(item) == 'fragment_screening']
        related_possible = [item for item in related_possible if ligand_display_role(item) != 'fragment_screening']
        self.fragment_toggle.setText(f'Include fragments from related PDB entries ({len(fragments)})')
        self.fragment_filter.setVisible(bool(fragments))
        if self.fragment_toggle.isChecked():
            related_possible += fragments
        supporting = local_supporting + related_supporting
        self.supporting_toggle.setText(f'Show supporting components ({len(supporting)})')
        self.supporting_toggle.setVisible(bool(supporting))
        # Source-group observations outside this exact docking box are not
        # evidence for the box. Their provenance remains in site details.
        obstructing_overlays = evidence.get('obstruction_only_observations') or []
        observations = (local_possible + related_possible + obstructing_overlays
                        + (supporting if self.supporting_toggle.isChecked() else []))
        local_count = len(local_possible) + max(0, int(local.get('observation_count') or 0) - len(local_all))
        related_count = len(related_possible) + max(0, int(experimental.get('observation_count') or 0) - len(related_primary))
        from ..pocket_metadata import candidate_display_label
        label = candidate_display_label(candidate) if candidate else "No candidate"
        classes = {}
        for item in related_possible:
            key = item.get('evidence_class') or 'unclassified'
            classes[key] = classes.get(key, 0) + 1
        if not related_all:
            classes = experimental.get('evidence_class_counts') or {}
        self.heading.setText(
            f"{label}: {local_count} input ligand · {related_count} related observations" if local else
            f"{label}: {related_count} observations · "
            f"{len({item.get('entry') for item in related_possible if item.get('entry')}) if related_all else experimental.get('pdb_entry_count', 0)} PDB entries")
        if supporting:
            noun = 'component' if len(supporting) == 1 else 'components'
            self.heading.setText(self.heading.text() + f' · {len(supporting)} supporting {noun}')
        supporting_only = bool(supporting and not (local_count or related_count))
        self.evidence_title.setText('Supporting components' if supporting_only else 'Ligand evidence')
        self._fit_evidence_title()
        self.evidence_summary.setStyleSheet(
            'QFrame#ligand_evidence_summary {background:#f1f3f5;border:1px solid #66727d;border-radius:4px;}'
            'QFrame#ligand_evidence_summary QLabel {color:#26343d;background:transparent;border:none;}'
            if supporting_only else
            f'QFrame#ligand_evidence_summary {{background:#effaf4;border:1px solid {LIGAND_EVIDENCE_COLOR};border-radius:4px;}}'
            'QFrame#ligand_evidence_summary QLabel {color:#1d3b2a;background:transparent;border:none;}'
        )
        ratio = self.devicePixelRatioF()
        ring = QtGui.QPixmap(round(20 * ratio), round(20 * ratio))
        ring.setDevicePixelRatio(ratio)
        ring.fill(QtCore.Qt.GlobalColor.transparent)
        painter = QtGui.QPainter(ring)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        pen = QtGui.QPen(QtGui.QColor('#66727d' if supporting_only else LIGAND_EVIDENCE_COLOR), 2.5)
        if supporting_only:
            pen.setStyle(QtCore.Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.drawEllipse(QtCore.QRectF(3, 3, 14, 14))
        painter.end()
        self.evidence_symbol.setPixmap(ring)
        self.heading.setToolTip(self.heading.text() +
            f" · same protein {classes.get('same_protein', 0)} · exact {classes.get('exact_sequence_match', 0)} · homolog {classes.get('close_structural_homolog', 0)}")
        self.note.set_content(self.note.summary_text,
            self.evidence_header.toolTip() + '\n\n' + self.heading.toolTip() +
            ('\n\nInput ligand: all retained heavy atoms must fit this box (0.25 Å boundary tolerance). '
             'This is evidence from the loaded structure, not independent validation. '
             + str(local.get('detail') or '') if local else '') +
            '\n\nSelecting observations updates the 3D view; deselecting hides them. '
            'Experimental correspondence supports a decision; it does not approve a docking region.')
        group = evidence.get('site_group') or evidence.get('site_group_presentation')
        if group:
            from ..pocket_sites import site_group_summary
            self.heading.setToolTip(self.heading.toolTip() + '\n' + site_group_summary(group))
            self.note.set_content(self.note.summary_text,
                                  self.note.details_text + '\n\n' + site_group_summary(group))
        from ..services.molecule_inspection import possible_ligand_conformation
        conformation = possible_ligand_conformation(evidence.get("conformational_site_evidence") or {})
        if obstructing_overlays:
            names = list(dict.fromkeys(f"{row.get('entry', '')} / {row.get('ligand', '')}"
                                       for row in obstructing_overlays))
            label = ', '.join(names[:2])
            if len(names) > 2:
                label += f' and {len(names) - 2} more'
            conformation = {**conformation, 'obstruction_overlay_summary': f'Transferred overlay clashes: {label}.'}
        self._conformation = conformation
        self.obstruction_details_button.setEnabled(bool(conformation))
        if self._obstruction_details_window is not None:
            self._obstruction_details_window.close()
        self._obstructing_residues = conformation.get("occluding_residues") or []
        self._residue_highlighted = False
        self._update_residue_action()
        self.warning.set_conformation_text(conformation)
        self.warning_scroll.verticalScrollBar().setValue(0)
        sorting = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        self.table.clearSelection()
        self.table.setRowCount(len(observations))
        numeric_fields = ('ca_rmsd_angstrom', 'sequence_identity', 'query_coverage')
        for row, item in enumerate(observations):
            values = (
                'supporting component' if item in supporting else str(item.get("evidence_class", "")).replace("_", " "), item.get("entry", ""),
                item.get("ligand", ""), self._number(item.get("ca_rmsd_angstrom"), 3),
                self._percent(item.get("sequence_identity")), self._percent(item.get("query_coverage")),
            )
            for column, value in enumerate(values):
                cell = (numeric_cell(item.get(numeric_fields[column - 3]), str(value)) if column >= 3
                        else QtWidgets.QTableWidgetItem(str(value)))
                role = item.get('evidence_role')
                if role == 'obstructing_overlay':
                    cell.setToolTip(f"Overlay from {item['original_evidence_site']} flagged under "
                                    f"{item['predicted_pocket']} because it overlaps receptor side chains.")
                    if column == 0:
                        cell.setText('Obstructing overlay')
                if role == 'input ligand inside docking box; not proof of a predicted pocket':
                    cell.setToolTip('This ligand is present in the input structure and fits in this docking box. '
                                    'Box containment alone does not establish that it occupies a predicted pocket.')
                    if column == 0:
                        cell.setText(str(value) + ' · inside selected box')
                if role == 'related_ligand_in_box':
                    cell.setToolTip('The aligned experimental ligand fits inside this docking box. '
                                    'It was originally associated with ' + str(item.get('original_evidence_site') or 'another site') +
                                    '; box containment does not prove that it occupies the selected predicted pocket.')
                    if column == 0:
                        cell.setText(str(value) + ' · inside selected box')
                if role in {'shared_grouping_ligand_in_box', 'shared_grouping_ligand_outside_box'}:
                    inside = role == 'shared_grouping_ligand_in_box'
                    cell.setToolTip(('Inside the selected docking box. ' if inside else 'Outside the selected docking box. ')
                                    + 'This aligned experimental ligand supported grouping of '
                                    + ', '.join(item.get('supporting_relationships') or ['source boxes'])
                                    + '; it was originally assigned to ' + str(item.get('original_evidence_site') or 'another site')
                                    + '. Box containment alone does not prove it occupies each predicted pocket.')
                    if column == 0:
                        cell.setText(str(value) + (' · inside selected box' if inside else ' · group only, outside box'))
                if column == 0 and item in related_possible:
                    if ligand_display_role(item) == 'fragment_screening':
                        cell.setText(cell.text() + ' · fragment')
                        cell.setToolTip((cell.toolTip() + '\n' if cell.toolTip() else '') + 'Deposited structure and publication titles identify this molecule as a fragment. '
                                        'A fragment binding observation does not by itself establish inhibition.')
                    else:
                        cell.setText(cell.text() + ' · role unknown')
                        cell.setToolTip((cell.toolTip() + '\n' if cell.toolTip() else '') + 'The retained metadata does not establish this compound’s biological role.')
                cell.setData(QtCore.Qt.ItemDataRole.UserRole, item.get("aligned_ligand_pdb"))
                if column == 0:
                    cell.setData(QtCore.Qt.ItemDataRole.UserRole + 1, item)
                self.table.setItem(row, column, cell)
        self.table.setSortingEnabled(sorting)
        paths = set(previous_paths)
        selection = self.table.selectionModel()
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).data(QtCore.Qt.ItemDataRole.UserRole) in paths:
                selection.select(self.table.model().index(row, 0),
                    QtCore.QItemSelectionModel.SelectionFlag.Select | QtCore.QItemSelectionModel.SelectionFlag.Rows)
        del blocker
        self.compare_button.setEnabled(bool(self._selected_paths()))
        self._update_2d_action()
        if paths != set(self._selected_paths()):
            self._selection_changed()
        self.verticalScrollBar().setValue(scroll_position)

    @staticmethod
    def _number(value, decimals):
        return f"{value:.{decimals}f}" if isinstance(value, (int, float)) else "—"

    def show_preparation_details(self):
        if self._preparation_details_window is None:
            self._preparation_details_window = ExplanationWindow('Receptor changes and box distances', self.window())
        self._preparation_details_window.set_content(self._preparation_detail_text)
        self._preparation_details_window.show()
        self._preparation_details_window.raise_()

    def _update_residue_action(self):
        available = bool(self._embedded_presentation and self._obstructing_residues)
        self.highlight_obstruction_button.setVisible(available)
        self.highlight_obstruction_button.setEnabled(available)
        labels = ", ".join(f"{r.get('name', '')}{r.get('number', '')}{r.get('chain', '')}"
                           for r in self._obstructing_residues)
        self.highlight_obstruction_button.setChecked(available and self._residue_highlighted)
        prefix = "Hide " if self._residue_highlighted else "Highlight "
        self.highlight_obstruction_button.setText(
            f"{prefix}{labels}" if labels and len(labels) <= 15 else
            ("Hide highlight" if self._residue_highlighted else "Highlight residues")
        )

    def sync_residue_highlight(self, adapter):
        method = getattr(adapter, "is_obstruction_highlighted", None)
        self._residue_highlighted = bool(callable(method) and method(self._obstructing_residues) is True)
        self._update_residue_action()

    def show_review_guide(self):
        if self._guide_window is not None:
            self._guide_window.show()
            self._guide_window.raise_()
            self._guide_window.activateWindow()
            return
        dialog = QtWidgets.QDialog(self.window())
        dialog.setWindowTitle("Structural evidence review — walkthrough")
        dialog.resize(620, 520)
        layout = QtWidgets.QVBoxLayout(dialog)
        content = QtWidgets.QTextBrowser()
        source = ("Return to Docking Universal to select one evidence observation and use "
                  "<b>Render 2D interactions</b>." if getattr(self, "_detached_guide", False) else
                  "Select one evidence observation, then use <b>Render 2D interactions</b>.")
        labels = html.escape(", ".join(f"{r.get('name', '')}{r.get('number', '')}{r.get('chain', '')}"
                                      for r in self._obstructing_residues))
        content.setHtml(
            "<h2>Review a docking region</h2><p>This guide is optional. Viewing does not approve a region.</p>"
            "<h3>1. Choose a candidate</h3><p>Use the pocket graph or table in the main window, or "
            "the Docking region selector in full PyMOL. A detector score ranks predicted pockets; "
            "it is not binding affinity. Green rings mark possible ligands; gray dashed rings mark known supporting components.</p>"
            "<h3>2. Overlay ligand evidence</h3><p>Select an observation in the PDB/ligand table to "
            "show its aligned ligand in the current protein. Ctrl-click (Cmd-click on Mac) selects "
            "several; deselect a row to hide that ligand. These are experimental observations, "
            "not newly docked predictions.</p>"
            "<h3>3. Inspect the reported side chain</h3><p>When available, click <b>Highlight "
            + (labels or "the reported residue") + "</b> to show its side chain as sticks, without atom-selection markers. "
            "Click again to remove this highlight. The camera and protein colors stay unchanged. "
            "ASP30A means aspartate (ASP), residue 30, chain A. A possible obstruction is a "
            "recorded overlap with an aligned ligand—not proof of flexibility or an instruction "
            "to change the receptor. This box reports <b>protein side-chain obstruction</b>, "
            "not every changed protein rotamer and not ligand rotamers. The recorded geometric "
            "rule requires a current minimum side-chain–ligand distance below 2.0 Å and at "
            "least 0.5 Å more clearance in the aligned ligand-bound structure. Other side-chain "
            "differences are recorded separately in the conformational-evidence study file. "
            "These geometric comparisons are evidence, not proof that flexible docking is needed.</p>"
            "<h3>4. Read the interaction diagram</h3><p>" + source +
            " The diagram describes calculated <b>protein–ligand contacts in the original "
            "deposited structure</b>, not all residue–residue interactions or proven affinity. "
            "Use Fit or explicit zoom for readability. Diagram clicks currently highlight "
            "the ligand; residue-label click toggles are not implemented yet.</p>"
            "<h3>5. Make the region decision</h3><p>Return to the main window and explicitly "
            "approve the selected docking region(s), with an optional decision note. Selecting "
            "ligands, highlighting residues, or editing the exploratory PyMOL view does not "
            "alter pipeline inputs or grant approval. Static figures are included in the "
            "generated reports; interactive structure and interaction review stay in the workspace.</p>"
        )
        layout.addWidget(content, 1)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(dialog.close)
        layout.addWidget(close, 0, QtCore.Qt.AlignmentFlag.AlignRight)
        self._guide_window = dialog
        dialog.show()

    def _request_residues(self):
        if self._embedded_presentation and self._obstructing_residues:
            self.residuesRequested.emit(list(self._obstructing_residues))

    def show_obstruction_details(self):
        if self._obstruction_details_window is not None:
            self._obstruction_details_window.show()
            self._obstruction_details_window.raise_()
            return
        dialog = QtWidgets.QDialog(self.window())
        dialog.setWindowTitle("Possible ligand obstruction — evidence and limits")
        dialog.resize(670, 470)
        layout = QtWidgets.QVBoxLayout(dialog)
        text = QtWidgets.QTextBrowser()
        summary, explanation = conformation_summary(self._conformation)
        paragraphs = [
            f"<h3>{html.escape(summary)}</h3><p>{html.escape(explanation)}</p>",
            "<h3>What triggers the warning?</h3><p>The comparison uses the current receptor "
            "and an aligned, experimentally ligand-bound structure. A residue is flagged when "
            "its minimum side-chain–ligand distance is <b>below 2.0 Å</b> in the current receptor "
            "and the corresponding source side chain has <b>at least 0.5 Å more clearance</b>.</p>",
            "<p>This is a geometric screening rule, not an energy calculation or a complete "
            "van der Waals clash analysis. It does not list all changed protein rotamers, "
            "analyse ligand rotamers, or establish that flexible docking is required. Missing "
            "comparisons mean <b>not evaluated</b>, not absence of conformational differences.</p>",
            "<h3>Evidence for this region</h3>",
        ]
        rows = []
        for observation in self._conformation.get("observations", []):
            residue = observation.get("residue") or {}
            label = f"{residue.get('name', '?')}{residue.get('number', '?')}{residue.get('chain', '')}"
            for ligand in observation.get("ligands", []):
                if not ligand.get("consistent_with_side_chain_occlusion"):
                    continue
                current = ligand.get("current_side_chain_minimum_distance_angstrom")
                bound = ligand.get("bound_side_chain_minimum_distance_angstrom")
                rows.append("<li>" + html.escape(
                    f"{label} · {ligand.get('source_ligand_id') or observation.get('entry', '?')}: "
                    f"current {current if current is not None else 'not recorded'} Å; "
                    f"source {bound if bound is not None else 'not recorded'} Å") + "</li>")
        paragraphs.append("<ul>" + "".join(rows) + "</ul>" if rows else
                          "<p>No per-ligand obstruction distances are recorded for this region.</p>")
        paragraphs.append("<p>Other conformational differences are retained in the separate "
                          "<b>conformational evidence</b> study file. They include available side-chain "
                          "angle/displacement comparisons and backbone displacement. Viewing this "
                          "information does not change the receptor or approve a region.</p>")
        text.setHtml("".join(paragraphs))
        layout.addWidget(text)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(dialog.close)
        layout.addWidget(close, 0, QtCore.Qt.AlignmentFlag.AlignRight)
        self._obstruction_details_window = dialog
        dialog.finished.connect(lambda: setattr(self, "_obstruction_details_window", None))
        dialog.finished.connect(dialog.deleteLater)
        dialog.show()

    @staticmethod
    def _percent(value):
        return f"{100 * value:.1f}%" if isinstance(value, (int, float)) else "—"

    def _request_ligand(self, item) -> None:
        path = item.data(QtCore.Qt.ItemDataRole.UserRole)
        if path:
            index = self.table.model().index(item.row(), 0)
            if not self.table.selectionModel().isRowSelected(item.row()):
                self.table.selectionModel().select(index, QtCore.QItemSelectionModel.SelectionFlag.Select | QtCore.QItemSelectionModel.SelectionFlag.Rows)
            self.ligandCenterRequested.emit(str(path))

    def _selected_paths(self) -> list[str]:
        paths = []
        for row in sorted({index.row() for index in self.table.selectionModel().selectedRows()}):
            item = self.table.item(row, 0)
            path = item.data(QtCore.Qt.ItemDataRole.UserRole) if item else None
            if path:
                paths.append(str(path))
        return paths

    def _request_selected_ligands(self) -> None:
        paths = self._selected_paths()
        if paths:
            self.ligandsRequested.emit(paths)

    def _selection_changed(self) -> None:
        paths = self._selected_paths()
        self.compare_button.setEnabled(bool(paths))
        self._update_2d_action()
        self.selectionChanged.emit(paths)

    def selected_observation(self):
        rows = self.table.selectionModel().selectedRows()
        if len(rows) != 1:
            return None
        item = self.table.item(rows[0].row(), 0)
        return item.data(QtCore.Qt.ItemDataRole.UserRole + 1) if item else None

    def _update_2d_action(self):
        from ..services.evidence_interactions import evidence_inputs
        self.render_2d_button.setText(
            "Rendering 2D interactions…" if getattr(self, "rendering_2d", False)
            else "Render 2D interactions"
        )
        try:
            evidence_inputs(self.selected_observation() or {})
        except (ValueError, OSError) as exc:
            self.render_2d_button.setEnabled(False)
            self.render_2d_button.setToolTip(str(exc))
        else:
            self.render_2d_button.setEnabled(not getattr(self, "rendering_2d", False))
            self.render_2d_button.setToolTip("Interactions from the original deposited protein and ligand; calculated locally.")

    def _request_interactions(self):
        observation = self.selected_observation()
        if observation:
            self.interactionsRequested.emit(observation)
