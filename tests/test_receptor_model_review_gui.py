import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from docking_universal.gui.qt import QtCore, QtWidgets
from docking_universal.gui.receptor_model_review import ReceptorModelReviewDialog
from docking_universal.gui.workflow_panels import ProtocolFinalizationPanel


class ReceptorModelReviewGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.calls = []
        self.initial = {'residue_inventory': [{'resname': 'ASN', 'chain': 'A', 'number': '10', 'insertion_code': '',
            'label': 'ASN A:10', 'missing_backbone_atom_names': [],
            'alternate_locations': [{'altloc': 'A', 'occupancy_min': .6, 'occupancy_max': .6},
                                    {'altloc': 'B', 'occupancy_min': .4, 'occupancy_max': .4}]}]}
        self.severity = 'warning'
        self.box_review_pending = False
        def preview(choices):
            self.calls.append(choices)
            return {'choices': choices, 'changes': [{'description': 'Exact synthetic model change'}],
                    'severity': self.severity, 'preview_sha256': 'a' * 64, 'removed_atom_count': 1,
                    'box_review_pending': self.box_review_pending,
                    'selected_box_review': [] if self.box_review_pending else [{'label': 'B1', 'residues': [{'residue': 'NAG', 'chain': 'A', 'number': '1',
                        'inside_box': False, 'minimum_distance_to_box_angstrom': 13.44}]}]}
        self.dialog = ReceptorModelReviewDialog(self.initial, preview)
        self.addCleanup(self.dialog.close)

    def test_initial_choices_and_approval_are_empty(self):
        self.assertEqual(self.dialog.choices(), {'exclusions': [], 'alternate_locations': []})
        self.assertFalse(self.dialog.prepare_button.isEnabled())
        self.assertEqual(self.calls, [])
        note = self.dialog.recovery_guidance
        self.assertIn('not recommended', note.text())
        note.show_explanation()
        self.assertIn('No missing residues', self.dialog._help_text.toPlainText())
        self.dialog._help_back.click()

    def test_exact_choices_preview_and_rationale_are_required_before_accept(self):
        self.dialog.exclusions.setPlainText('NAG A 1\nNAG B 1')
        self.dialog.preview_button.click()
        self.assertEqual(len(self.calls), 1)
        self.assertFalse(self.dialog.prepare_button.isEnabled())
        self.dialog.rationale.setText('Review of the exact exploratory exclusions')
        self.dialog.acknowledge.setChecked(True)
        choices, fingerprint, why = self.dialog.approved_change()
        self.assertEqual(len(choices['exclusions']), 2)
        self.assertEqual(fingerprint, 'a' * 64)
        self.assertIn('exploratory', why)
        self.assertIn('13.44 Å', self.dialog.details.toPlainText())

    def test_read_recovery_steps_opens_help_inside_modal_review(self):
        callback = self.dialog._preview_callback
        self.dialog.close()
        self.initial['recovery_guidance'] = {
            'summary': 'Preparation failed.',
            'next_step': 'Review the failure.',
            'details': 'Retained failure detail.',
            'actions': [{'label': 'Review checks', 'target': 'explanation',
                         'instructions': 'Inspect the retained diagnostic files.'}],
        }
        self.dialog = ReceptorModelReviewDialog(self.initial, callback)
        self.dialog.setModal(True)
        self.dialog.show()
        self.dialog.recovery_action_button.click()
        self.app.processEvents()
        self.assertIs(self.dialog._review_pages.currentWidget(), self.dialog._help_page)
        self.assertIn('Inspect the retained diagnostic files.', self.dialog._help_text.toPlainText())
        self.assertIn('Retained failure detail.', self.dialog._help_text.toPlainText())
        self.dialog._help_back.click()
        self.assertIs(self.dialog._review_pages.currentWidget(), self.dialog._review_page)
        self.assertTrue(self.dialog.isVisible())
        self.assertEqual(self.calls, [])

    def test_disabled_repair_option_can_open_inline_help_in_modal_review(self):
        from docking_universal.gui.receptor_model_review import ReviewExplanationLabel

        self.dialog.setModal(True)
        self.dialog.show()
        self.assertFalse(self.dialog.repair_after_exclusions.isEnabled())
        link = next(label for label in self.dialog.findChildren(ReviewExplanationLabel)
                    if label.explanation_title == 'Guarded side-chain repair')
        self.assertTrue(link.isEnabled())
        from PyQt6.QtTest import QTest
        self.dialog._scroll_area.ensureWidgetVisible(link)
        QTest.mouseClick(link.help_button, QtCore.Qt.MouseButton.LeftButton)
        self.assertIs(self.dialog._review_pages.currentWidget(), self.dialog._help_page)
        self.assertIn('Removed residues stay out', self.dialog._help_text.toPlainText())
        self.dialog.reject()  # Escape goes back to the review.
        self.assertIs(self.dialog._review_pages.currentWidget(), self.dialog._review_page)
        self.assertTrue(self.dialog.isVisible())
        self.assertEqual(self.calls, [])

    def test_reported_components_use_unchecked_boxes_and_exact_preview(self):
        callback = self.dialog._preview_callback
        self.dialog.close()
        affected = {k: self.initial['residue_inventory'][0][k]
                    for k in ('resname', 'chain', 'number', 'insertion_code')}
        self.initial['recovery_guidance'] = {'summary': 'A component was reported.',
            'next_step': 'Review the reported component.', 'details': 'Test diagnosis.',
            'affected_residues': [affected], 'prefer_guarded_sidechain_repair': True}
        self.dialog = ReceptorModelReviewDialog(self.initial, callback)
        self.dialog.show()
        self.app.processEvents()
        key, checkbox = self.dialog.reported_exclusions[0]
        self.assertIn('Select any you want to remove', self.dialog.recovery_guidance.text())
        self.assertIn('Check the preview', self.dialog.recovery_guidance.details_text)
        self.assertIn('What to enter, if anything', self.dialog.recovery_guidance.details_text)
        self.assertIn('Test diagnosis.', self.dialog.recovery_guidance.details_text)
        self.assertFalse(self.dialog.recovery_actions.isVisibleTo(self.dialog))
        self.assertFalse(self.dialog.partial_note.isVisibleTo(self.dialog))
        self.assertFalse(self.dialog.method_summary.isVisibleTo(self.dialog))
        self.assertIs(self.dialog.acknowledge.parentWidget(), self.dialog._review_page)
        self.assertTrue(self.dialog.acknowledge.isVisibleTo(self.dialog))
        toggle = next(button for button in self.dialog.findChildren(QtWidgets.QToolButton)
                      if button.text() == 'More options and details…')
        compact_height = self.dialog.height()
        toggle.setChecked(True)
        self.assertGreater(self.dialog.height(), compact_height)
        self.app.processEvents()
        self.assertTrue(self.dialog.partial_note.isVisibleTo(self.dialog))
        self.assertTrue(self.dialog.method_summary.isVisibleTo(self.dialog))
        self.assertTrue(self.dialog.acknowledge.isVisibleTo(self.dialog))
        toggle.setChecked(False)
        self.app.processEvents()
        self.assertEqual(self.dialog.height(), compact_height)
        self.assertFalse(self.dialog.partial_note.isVisibleTo(self.dialog))
        self.assertFalse(checkbox.isChecked())
        self.assertEqual(self.dialog.choices()['exclusions'], [])
        self.assertFalse(self.dialog.repair_after_exclusions.isEnabled())
        self.dialog.findChild(QtWidgets.QPushButton, 'select_all_reported_exclusions').click()
        self.assertTrue(checkbox.isChecked())
        self.assertTrue(self.dialog.repair_after_exclusions.isEnabled())
        self.assertTrue(self.dialog.choices()['repair_after_exclusions'])
        self.assertIn('PDBFixer on remaining residues', self.dialog.repair_after_exclusions.text())
        self.assertFalse(self.dialog.prepare_button.isEnabled())
        self.dialog.findChild(QtWidgets.QPushButton, 'clear_reported_exclusions').click()
        self.assertFalse(checkbox.isChecked())
        self.assertFalse(self.dialog.repair_after_exclusions.isEnabled())
        checkbox.setChecked(True)
        self.assertEqual(self.calls[-1]['exclusions'], [affected])
        self.assertIn('Optional rationale', self.dialog.rationale.placeholderText())
        self.assertFalse(self.dialog.prepare_button.isEnabled())
        self.dialog.acknowledge.setChecked(True)
        choices, _, reason = self.dialog.approved_change()
        self.assertEqual(choices['exclusions'], [affected])
        self.assertIn('reported components', reason)
        checkbox.setChecked(False)
        self.assertEqual(self.dialog.choices()['exclusions'], [])
        self.assertFalse(self.dialog.prepare_button.isEnabled())

    def test_guidance_suggests_an_available_method_and_keeps_tool_names_under_advanced(self):
        self.dialog.close()
        self.initial.update(preparation_backend='meeko', available_preparation_backends=['meeko', 'adfr'],
            recovery_guidance={'summary': 'Standard preparation cannot process cobalt.',
                'next_step': 'Try the alternative method without removing components.',
                'recommended_backend': 'adfr', 'last_backend': 'meeko', 'details': 'Meeko rejected Co. ADFRsuite is a candidate, not a guarantee.'})
        callback = self.dialog._preview_callback
        def preview(choices):
            record = callback(choices)
            record['changes'][0]['kind'] = 'preparation_method_change'
            return record
        self.dialog = ReceptorModelReviewDialog(self.initial, preview)
        self.assertTrue(self.dialog.backend_controls.isHidden())
        self.assertEqual(self.dialog.preparation_backend.currentData(), 'adfr')
        self.assertIn('Alternative preparation', self.dialog.method_summary.text())
        self.assertNotIn('ADFR', self.dialog.method_summary.text())
        self.assertEqual(self.dialog.exclusions.toPlainText(), '')
        self.assertEqual(self.calls, [])
        self.assertFalse(self.dialog.prepare_button.isEnabled())
        self.dialog.preview_button.click()
        self.assertIn('Keep structure', self.dialog.prepare_button.text())
        self.dialog.rationale.setText('Keep all components and test the suggested compatible method')
        self.dialog.acknowledge.setChecked(True)
        self.assertTrue(self.dialog.prepare_button.isEnabled())
        self.assertEqual(self.dialog.approved_change()[0]['preparation_backend'], 'adfr')
        self.assertEqual(self.dialog.approved_change()[0]['exclusions'], [])
        self.dialog.advanced_backend_toggle.click()
        self.assertFalse(self.dialog.backend_controls.isHidden())
        self.dialog.preparation_backend.setCurrentIndex(self.dialog.preparation_backend.findData('meeko'))
        self.assertFalse(self.dialog.prepare_button.isEnabled())

    def test_unavailable_suggestion_and_already_tried_method_are_explained(self):
        self.dialog.close()
        guidance = {'summary': 'Preparation stopped.', 'next_step': 'Review the remaining issues.',
                    'recommended_backend': 'adfr', 'last_backend': 'adfr', 'details': 'Retained attempt failed charge checks.'}
        self.initial.update(preparation_backend='meeko', available_preparation_backends=['meeko'], recovery_guidance=guidance)
        self.dialog = ReceptorModelReviewDialog(self.initial, self.dialog._preview_callback)
        self.assertEqual(self.dialog.preparation_backend.currentData(), 'meeko')
        self.assertIn('unavailable', self.dialog.method_summary.text())
        self.dialog.close()
        self.initial.update(preparation_backend='adfr', available_preparation_backends=['meeko', 'adfr'])
        self.dialog = ReceptorModelReviewDialog(self.initial, self.dialog._preview_callback)
        self.assertIn('already tried', self.dialog.method_summary.text())
        self.assertFalse(self.dialog.prepare_button.isEnabled())

    def test_guided_actions_reach_existing_controls_without_preview_or_approval(self):
        from docking_universal.services.failed_preparation_recovery import _actionable_guidance
        self.dialog.close()
        guidance = _actionable_guidance({'diagnosis_code':'alternate_conformation',
            'summary':'Alternate conformations need review.', 'next_step':'Choose one.',
            'details':'Exact deposited alternatives.', 'last_backend':'meeko'}, {}, ['meeko'])
        self.initial.update(preparation_backend='meeko', recovery_guidance=guidance)
        self.dialog = ReceptorModelReviewDialog(self.initial, self.dialog._preview_callback)
        self.assertEqual(self.dialog.recovery_actions.currentData()['target'], 'alternates')
        self.dialog.recovery_action_button.click()
        self.assertEqual(self.dialog.alternates.cellWidget(0,2).currentData(), '')
        self.assertEqual(self.calls, [])
        self.assertFalse(self.dialog.prepare_button.isEnabled())
        index = next(i for i in range(self.dialog.recovery_actions.count())
                     if self.dialog.recovery_actions.itemData(i)['target']=='new_study')
        self.dialog.recovery_actions.setCurrentIndex(index)
        self.dialog.recovery_action_button.click()
        self.assertEqual(self.dialog.navigation_request, 'new_study')
        self.assertEqual(self.calls, [])

    def test_general_method_candidates_obey_host_availability_and_show_their_limits(self):
        from docking_universal.services.failed_preparation_recovery import _actionable_guidance
        self.dialog.close()
        guidance = _actionable_guidance({'diagnosis_code':'component_template',
            'summary':'Component definition missing.', 'next_step':'Review it.',
            'details':'Observed model.', 'last_backend':'meeko'}, {}, ['meeko'])
        self.initial.update(preparation_backend='meeko', available_preparation_backends=['meeko'],
                            recovery_guidance=guidance)
        callback = self.dialog._preview_callback
        self.dialog = ReceptorModelReviewDialog(self.initial, callback)
        self.assertIsNone(self.dialog._suggested_backend)
        self.assertIn('No untried alternative', self.dialog.recovery_guidance.text())
        self.assertFalse(any(self.dialog.recovery_actions.itemData(i)['target']=='method'
                             for i in range(self.dialog.recovery_actions.count())))
        self.dialog.close()
        self.initial['available_preparation_backends']=['meeko','adfr']
        self.dialog = ReceptorModelReviewDialog(self.initial, callback)
        self.assertEqual(self.dialog.preparation_backend.currentData(), 'adfr')
        self.assertIn('unverified', self.dialog.method_summary.toolTip())
        self.dialog.recovery_action_button.click()
        self.assertFalse(self.dialog.backend_controls.isHidden())
        self.assertFalse(self.dialog.prepare_button.isEnabled())
        self.assertEqual(self.calls, [])
        self.dialog.tool_guide.show_explanation()
        text=self.dialog._help_text.toPlainText()
        self.assertIn('Reduce2',text);self.assertIn('PDB2PQR',text)
        self.dialog._help_back.click()

    def test_every_diagnosis_renders_guided_actions_without_launching_work(self):
        from docking_universal.services.failed_preparation_recovery import _actionable_guidance
        from docking_universal.services.preparation_interventions import RECOVERY_DESCRIPTIONS
        callback=self.dialog._preview_callback
        for code,(summary,next_step) in RECOVERY_DESCRIPTIONS.items():
            with self.subTest(code=code):
                guidance=_actionable_guidance({'diagnosis_code':code,'summary':summary,
                    'next_step':next_step,'details':'Retained evidence','last_backend':'meeko'}, {}, ['meeko'])
                initial=dict(self.initial, preparation_backend='meeko', available_preparation_backends=['meeko','adfr'], recovery_guidance=guidance)
                dialog=ReceptorModelReviewDialog(initial,callback)
                try:
                    self.assertGreater(dialog.recovery_actions.count(),0)
                    for index in range(dialog.recovery_actions.count()):
                        dialog.recovery_actions.setCurrentIndex(index)
                        self.assertTrue(dialog.recovery_action_note.details_text)
                        self.assertTrue(dialog.recovery_action_button.text())
                        if dialog.recovery_actions.currentData()['target']=='exclusions':
                            dialog.recovery_action_button.click()
                            self.assertEqual(dialog.exclusions.toPlainText(),'')
                    self.assertFalse(dialog.prepare_button.isEnabled())
                    self.assertEqual(dialog.exclusions.toPlainText(),'')
                finally:
                    dialog.close()
        self.assertEqual(self.calls,[])

    def test_changing_any_choice_invalidates_the_previous_preview(self):
        self.dialog.exclusions.setPlainText('NAG A 1')
        self.dialog.preview_button.click()
        self.dialog.rationale.setText('Reviewed')
        self.dialog.acknowledge.setChecked(True)
        self.assertTrue(self.dialog.prepare_button.isEnabled())
        self.dialog.alternates.cellWidget(0, 2).setCurrentIndex(2)
        self.assertFalse(self.dialog.prepare_button.isEnabled())
        self.assertFalse(self.dialog.acknowledge.isChecked())
        with self.assertRaises(ValueError):
            self.dialog.approved_change()

    def test_backend_choice_is_explicit_and_requires_new_preview(self):
        self.dialog.close()
        self.initial['available_preparation_backends'] = ['meeko', 'adfr']
        self.dialog = ReceptorModelReviewDialog(self.initial, self.dialog._preview_callback)
        self.addCleanup(self.dialog.close)
        self.assertEqual(self.dialog.preparation_backend.currentData(), 'meeko')
        self.assertNotIn('preparation_backend', self.dialog.choices())
        self.dialog.exclusions.setPlainText('NAG A 1')
        self.dialog.preview_button.click()
        self.dialog.rationale.setText('Exact component and backend reviewed')
        self.dialog.acknowledge.setChecked(True)
        self.assertTrue(self.dialog.prepare_button.isEnabled())
        self.dialog.preparation_backend.setCurrentIndex(1)
        self.assertFalse(self.dialog.prepare_button.isEnabled())
        self.assertFalse(self.dialog.acknowledge.isChecked())
        self.assertEqual(self.dialog.choices()['preparation_backend'], 'adfr')
        self.dialog.preview_button.click()
        self.assertEqual(self.calls[-1]['preparation_backend'], 'adfr')
        self.dialog.acknowledge.setChecked(True)
        self.assertEqual(self.dialog.approved_change()[0]['preparation_backend'], 'adfr')

    def test_unavailable_backend_cannot_be_selected_or_submitted(self):
        self.assertFalse(self.dialog.preparation_backend.model().item(1).isEnabled())
        self.dialog.preparation_backend.setCurrentIndex(1)
        self.dialog.preview_button.click()
        self.assertEqual(self.calls, [])
        self.assertIn('unavailable', self.dialog.details.toPlainText())

    def test_failed_preparation_preview_discloses_pending_box_without_default_exclusions(self):
        self.dialog.close()
        self.box_review_pending = True
        self.initial.update(box_review_pending=True, review_stage='failed_preparation')
        self.initial['residue_inventory'].append({'resname': 'COH', 'chain': 'A', 'number': '602',
            'insertion_code': '', 'label': 'COH A:602', 'missing_backbone_atom_names': [], 'alternate_locations': []})
        self.dialog = ReceptorModelReviewDialog(self.initial, self.dialog._preview_callback)
        self.addCleanup(self.dialog.close)
        self.assertEqual(self.dialog.choices()['exclusions'], [])
        self.assertFalse(self.dialog.box_review_notice.isHidden())
        self.assertNotIn('distances', self.dialog.preview_button.text())
        self.dialog.exclusions.setPlainText('NAG A 1')
        self.dialog.preview_button.click()
        self.assertIn('Docking box not available yet', self.dialog.details.toPlainText())
        self.assertIn('flagged when the box is generated', self.dialog.details.toPlainText())
        self.assertNotIn('COH', str(self.calls))
        self.assertFalse(self.dialog.prepare_button.isEnabled())
        self.assertFalse(self.dialog.candidate_toggle.isHidden())
        self.assertTrue(self.dialog.sidechain_candidate.parentWidget().isHidden())
        self.dialog.candidate_toggle.click()
        self.assertFalse(self.dialog.sidechain_candidate.parentWidget().isHidden())

    def test_standard_amino_acid_exclusion_needs_additional_acknowledgement(self):
        self.severity = 'high'
        self.dialog.exclusions.setPlainText('ASN A 10')
        self.dialog.preview_button.click()
        self.dialog.rationale.setText('Explicit structural review')
        self.dialog.acknowledge.setChecked(True)
        self.assertFalse(self.dialog.prepare_button.isEnabled())
        self.dialog.protein_acknowledge.setChecked(True)
        self.assertTrue(self.dialog.prepare_button.isEnabled())

    def test_invalid_identity_is_reported_without_calling_host_or_mutation(self):
        self.dialog.exclusions.setPlainText('all NAG')
        self.dialog.preview_button.click()
        self.assertEqual(self.calls, [])
        self.assertIn('Preview stopped', self.dialog.details.toPlainText())
        self.assertFalse(self.dialog.prepare_button.isEnabled())

    def test_cancel_has_no_model_authority_and_finalization_action_is_initially_hidden(self):
        self.dialog.reject()
        self.assertEqual(self.calls, [])
        panel = ProtocolFinalizationPanel()
        self.addCleanup(panel.close)
        self.assertTrue(panel.review_model_button.isHidden())
        self.assertIn('previous failures', panel.review_model_button.toolTip())

    def test_candidate_selection_requires_fresh_review_and_does_not_generate_atoms(self):
        self.dialog.sidechain_candidate.setText('/local/reviewed-candidate.json')
        self.assertEqual(self.calls, [])
        self.dialog.preview_button.click()
        self.assertEqual(self.calls[0]['sidechain_candidate'], '/local/reviewed-candidate.json')
        self.dialog.rationale.setText('Exact generated atoms and original observations reviewed')
        self.dialog.acknowledge.setChecked(True)
        self.assertTrue(self.dialog.prepare_button.isEnabled())
        self.dialog.sidechain_candidate.setText('/local/another-candidate.json')
        self.assertFalse(self.dialog.prepare_button.isEnabled())
        self.assertFalse(self.dialog.acknowledge.isChecked())


class FailedPreparationReviewExposureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        from docking_universal.application import StudyController
        from docking_universal.gui.desktop import StudyWindow
        from docking_universal.models import Job, JobStatus
        from docking_universal.state import JsonStudyStore
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source.pdb'
        self.source.write_text('ATOM      1  CA  ALA A   1       1.000   2.000   3.000  1.00 20.00           C\n')
        self.store = JsonStudyStore(self.root / 'studies')
        StudyController(self.store).create_study('failed-control', 'Failed control fixture')
        state = self.store.load('failed-control')
        state.workflow_data['study_setup'] = dict(input_pdb=str(self.source),
            input_structure_sha256='a' * 64, working_directory=str(self.root / 'work'),
            pathway='control', site_review_first=True, site_mode='ligand',
            ligand_resname='ID8', ligand_chain_id='B', ligand_residue_number='602')
        state.jobs = [Job('failed-prep', 'preparation_and_pocket_detection', JobStatus.FAILED,
                          error='Unsupported receptor element')]
        self.store.save(state)
        self.host = SimpleNamespace(connected=True, request=Mock(), runtime={
            'failed_preparation_model_review_supported': True,
            'reviewed_receptor_changes_supported': True,
            'reviewed_receptor_preparation_backends': ['meeko', 'adfr']})
        settings = QtCore.QSettings(str(self.root / 'window.ini'), QtCore.QSettings.IniFormat)
        self.window = StudyWindow(self.store, 'failed-control', settings=settings, host_client=self.host)
        self.addCleanup(self.close_window)

    def close_window(self):
        from docking_universal.models import JobStatus
        state = self.store.load('failed-control')
        for job in state.jobs:
            if job.status == JobStatus.RUNNING:
                job.status = JobStatus.CANCELLED
        self.store.save(state)
        self.window.close()

    def test_failed_control_exposes_review_while_retained_setup_stays_locked(self):
        original = self.store.path_for('failed-control').read_bytes()
        for panel in (self.window.study_setup_panel, self.window.preparation_progress_panel):
            self.assertFalse(panel.review_failed_button.isHidden())
            self.assertTrue(panel.review_failed_button.isEnabled())
        self.assertFalse(self.window.input_pdb.isEnabled())
        self.assertEqual(self.window.study_pathway.currentData(), 'control')
        self.assertTrue(self.window.protocol_finalization_panel.review_model_button.isHidden())
        self.assertEqual(self.store.path_for('failed-control').read_bytes(), original)
        # Opening the retained input may request its read-only molecule preview.
        # It must not start a preparation or apply model changes.
        self.assertTrue(all(call.args[1] == 'molecule_inspection'
                            for call in self.host.request.call_args_list))

    def test_failure_offer_explains_charge_scoring_and_opens_review_only_when_chosen(self):
        from unittest.mock import MagicMock, patch
        guidance = {'diagnosis_code': 'unsupported_charge_assignment',
                    'summary': 'NAG B:607 has an unassigned charge.',
                    'details': 'NAG B:607 O6 is affected.'}
        box = MagicMock()
        review_button = object()
        box.addButton.side_effect = [review_button, object()]
        box.clickedButton.return_value = review_button
        with patch.object(self.window.host_controller, 'preview_receptor_changes',
                          return_value={'recovery_guidance': guidance}), \
             patch('docking_universal.gui.desktop.QtWidgets.QMessageBox', return_value=box), \
             patch.object(self.window, 'review_receptor_changes') as review:
            self.window._offer_failed_preparation_review('failed-prep')
        self.assertIn('NAG B:607', box.setText.call_args.args[0])
        message = box.setInformativeText.call_args.args[0]
        self.assertIn('Standard Vina scoring', message)
        self.assertIn('AutoDock-GPU uses AD4', message)
        self.assertIn('not yet been enabled', message)
        review.assert_called_once_with()

    def test_failure_offer_does_not_suggest_removal_for_runtime_errors(self):
        from unittest.mock import patch
        with patch.object(self.window.host_controller, 'preview_receptor_changes', return_value={
                'recovery_guidance': {'diagnosis_code': 'pocket_runtime'}}), \
             patch('docking_universal.gui.desktop.QtWidgets.QMessageBox') as box:
            self.window._offer_failed_preparation_review('failed-prep')
        box.assert_not_called()

    def test_identified_failure_goes_straight_to_checkbox_review(self):
        from unittest.mock import patch
        preview = {'recovery_guidance': {'diagnosis_code': 'unsupported_element',
            'affected_residues': [dict(resname='COH', chain='A', number='602', insertion_code='')]}}
        with patch.object(self.window.host_controller, 'preview_receptor_changes', return_value=preview), \
             patch.object(self.window, 'review_receptor_changes') as review, \
             patch('docking_universal.gui.desktop.QtWidgets.QMessageBox') as box:
            self.window._offer_failed_preparation_review('failed-prep')
        review.assert_called_once_with(preview)
        box.assert_not_called()

    def test_newly_failed_preparation_schedules_one_offer(self):
        from docking_universal.models import JobStatus
        state = self.store.load('failed-control')
        state.jobs[-1].status = JobStatus.RUNNING
        self.store.save(state)
        self.window.refresh()
        state = self.store.load('failed-control')
        state.jobs[-1].status = JobStatus.FAILED
        self.store.save(state)
        with patch('docking_universal.gui.desktop.QtCore.QTimer.singleShot') as timer:
            self.window.refresh()
            self.window.refresh()
        offers = [call for call in timer.call_args_list
                  if getattr(call.args[1], '__defaults__', None) == ('failed-prep',)]
        self.assertEqual(len(offers), 1)

    def test_running_pending_completed_or_protocol_locked_study_cannot_use_recovery(self):
        from docking_universal.decisions import DecisionOption, DecisionRequired
        from docking_universal.models import ArtifactRecord, Job, JobStatus
        def reset():
            state = self.store.load('failed-control')
            state.jobs = [Job('failed-prep', 'preparation_and_pocket_detection', JobStatus.FAILED)]
            state.decisions = []
            state.artifacts = []
            self.store.save(state)
        state = self.store.load('failed-control')
        state.jobs.append(Job('active', 'control_validation', JobStatus.RUNNING))
        self.store.save(state); self.window.refresh()
        self.assertFalse(self.window.study_setup_panel.review_failed_button.isEnabled())
        self.assertFalse(self.window.preparation_progress_panel.review_failed_button.isEnabled())
        reset()
        state = self.store.load('failed-control')
        state.decisions.append(DecisionRequired('d', 'review', 'Review?', 'Detected', 'Stopped', (),
            (DecisionOption('stop', 'Stop', 'Keep stopped'),)))
        self.store.save(state); self.window.refresh()
        self.assertFalse(self.window.study_setup_panel.review_failed_button.isEnabled())
        self.assertFalse(self.window.preparation_progress_panel.review_failed_button.isEnabled())
        reset()
        state = self.store.load('failed-control')
        state.jobs[0].status = JobStatus.COMPLETED
        self.store.save(state); self.window.refresh()
        self.assertTrue(self.window.study_setup_panel.review_failed_button.isHidden())
        self.assertTrue(self.window.preparation_progress_panel.review_failed_button.isHidden())
        reset()
        state = self.store.load('failed-control')
        state.artifacts.append(ArtifactRecord('locked', 'protocol_bundle', '/retained/protocol.duprotocol'))
        self.store.save(state); self.window.refresh()
        self.assertTrue(self.window.study_setup_panel.review_failed_button.isHidden())
        self.assertTrue(self.window.preparation_progress_panel.review_failed_button.isHidden())

    def test_unsupported_windows_host_does_not_offer_failed_recovery(self):
        from docking_universal.windows_desktop import CAPABILITIES
        self.host.runtime = dict(CAPABILITIES)
        self.window._apply_runtime_capabilities()
        self.window.refresh()
        self.assertTrue(self.window.study_setup_panel.review_failed_button.isHidden())
        self.assertTrue(self.window.preparation_progress_panel.review_failed_button.isHidden())

    def test_cancel_only_inspects_and_explicit_approval_forwards_exact_choices(self):
        preview = {'residue_inventory': [], 'box_review_pending': True, 'review_stage': 'failed_preparation'}
        original = self.store.path_for('failed-control').read_bytes()
        choices = {'exclusions': [dict(resname='NAG', chain='B', number='607', insertion_code='')],
                   'alternate_locations': [], 'preparation_backend': 'adfr'}
        with patch.object(self.window.host_controller, 'preview_receptor_changes', return_value=preview) as inspect, \
             patch.object(self.window.host_controller, 'prepare_receptor_changes') as prepare, \
             patch('docking_universal.gui.receptor_model_review.ReceptorModelReviewDialog') as dialog:
            dialog.return_value.exec.return_value = QtWidgets.QDialog.DialogCode.Rejected
            self.window.preparation_progress_panel.review_failed_button.click()
            inspect.assert_called_once_with({'exclusions': [], 'alternate_locations': []}, self.window.state.revision)
            prepare.assert_not_called()
            self.assertEqual(dialog.call_args.args[0]['available_preparation_backends'], ['meeko', 'adfr'])
            dialog.return_value.exec.return_value = QtWidgets.QDialog.DialogCode.Accepted
            dialog.return_value.approved_change.return_value = (choices, 'b' * 64, 'Exact fixture review')
            self.window.preparation_progress_panel.review_failed_button.click()
            prepare.assert_called_once_with(choices, 'b' * 64, 'Exact fixture review', self.window.state.revision)
        self.assertEqual(self.store.path_for('failed-control').read_bytes(), original)

    def test_guidance_navigation_opens_logs_or_new_study_without_starting_preparation(self):
        original=self.store.path_for('failed-control').read_bytes()
        import hashlib
        diagnostic=self.root/'early-failure.log'
        diagnostic.write_text('A specific unregistered preparation failure\n')
        with patch.object(self.window.host_controller, 'preview_receptor_changes', return_value={
                'residue_inventory':[], 'box_review_pending':True, 'recovery_guidance':{
                    'summary':'Failure needs review','details':'Retained diagnostics',
                    'diagnostic_files':[{'path':str(diagnostic),'sha256':hashlib.sha256(diagnostic.read_bytes()).hexdigest()}]}}), \
             patch.object(self.window.host_controller, 'prepare_receptor_changes') as prepare, \
             patch.object(self.window, '_choose_another_study') as choose, \
             patch.object(self.window, '_set_auxiliary_dock_visible') as show, \
             patch('docking_universal.gui.receptor_model_review.ReceptorModelReviewDialog') as dialog:
            dialog.return_value.exec.return_value=QtWidgets.QDialog.DialogCode.Rejected
            dialog.return_value.navigation_request='diagnostics'
            self.window.review_receptor_changes()
            self.assertEqual(show.call_count,2)
            self.assertIn('specific unregistered preparation failure',self.window.log_view.toPlainText())
            self.assertTrue(any('Recovery diagnostic' in self.window.report_list.item(i).text()
                                for i in range(self.window.report_list.count())))
            diagnostic.write_text('changed after inspection')
            self.window._render_artifacts(self.window.state)
            self.assertIn('file changed after inspection',self.window.log_view.toPlainText())
            dialog.return_value.navigation_request='new_study'
            self.window.review_receptor_changes()
            choose.assert_called_once_with('create')
            prepare.assert_not_called()
        self.assertEqual(self.store.path_for('failed-control').read_bytes(),original)


if __name__ == '__main__':
    unittest.main()
