"""Exercise enabled workflow choices through their Qt mouse event paths."""

import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtTest import QTest

from docking_universal.gui.qt import QtCore, QtWidgets
from docking_universal.gui.results_review import ResultsReviewPanel
from docking_universal.gui.workflow_panels import ProtocolFinalizationPanel, ScreeningSetupPanel, StudySetupPanel
from validation.real_gui_journey import choose_option


class WorkflowOptionClickTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def click_choice(self, combo, row):
        choose_option(self.app, combo, row, combo.itemText(row))

    def exercise_choices(self, name, combo):
        self.assertTrue(combo.isEnabled(), name)
        def enabled(row):
            index = combo.model().index(row, combo.modelColumn(), combo.rootModelIndex())
            return bool(combo.model().flags(index) & QtCore.Qt.ItemFlag.ItemIsEnabled)
        choices = [row for row in range(combo.count()) if enabled(row)]
        self.assertTrue(choices, name)
        selected = combo.currentIndex()
        for row in choices:
            with self.subTest(control=name, option=combo.itemText(row)):
                self.click_choice(combo, row)
        if selected in choices and combo.currentIndex() != selected:
            self.click_choice(combo, selected)

    def show(self, panel):
        self.addCleanup(panel.close)
        panel.resize(1120, 920)
        panel.show()
        self.app.processEvents()

    def switch_both_ways(self, button):
        self.assertTrue(button.isEnabled(), button.text())
        original = button.isChecked()
        point = QtCore.QPoint(8, button.height() // 2)
        for expected in (not original, original):
            with self.subTest(control=button.text(), checked=expected):
                QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton, pos=point)
                self.app.processEvents()
                self.assertEqual(button.isChecked(), expected, button.text())

    def test_setup_and_protocol_choices_with_available_engines(self):
        with patch("docking_universal.ad4_gpu.available", return_value=True), \
                patch("docking_universal.gui.docking_methods.find_gnina", return_value=Path("/fixture/gnina")):
            setup = StudySetupPanel()
            finalization = ProtocolFinalizationPanel()
        setup._coordinate_review_supported = True
        setup._update_mode()
        self.show(setup)
        self.exercise_choices("Study source", setup.study_source)
        self.exercise_choices("Starting point for site review", setup.site_mode)
        self.exercise_choices("Pocket detector", setup.pocket_engine)
        self.switch_both_ways(setup.pdb_evidence)
        if not setup.pdb_evidence.isChecked():
            setup.pdb_evidence.click()
        self.exercise_choices("Public PDB search scope", setup.pdb_search_scope)
        self.switch_both_ways(setup.redock_ligand)
        if not setup.redock_ligand.isChecked():
            setup.redock_ligand.click()
        self.switch_both_ways(setup.predict_with_ligand)
        self.exercise_choices("Control engine", setup.control_engine)
        self.exercise_choices("Control sampling", setup.control_tier)
        self.show(finalization)
        finalization.set_control_mode(False)
        self.exercise_choices("Protocol engine", finalization.engine)
        for row in range(finalization.engine.count()):
            if not finalization.engine.model().item(row).isEnabled():
                continue
            self.click_choice(finalization.engine, row)
            for field, button in finalization.help_buttons.items():
                if button.isVisible():
                    with self.subTest(engine=finalization.engine.currentData(), help=field):
                        QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton)
                        self.app.processEvents()
                        self.assertTrue(finalization._settings_guide.isVisible())
                        finalization._settings_guide.close()

    def test_screening_choices_and_toggles(self):
        panel = ScreeningSetupPanel()
        self.show(panel)
        self.exercise_choices("Analysis", panel.analysis)
        panel.pose_ranking.setEnabled(True)  # A valid saved protocol and local ranking runtimes.
        self.exercise_choices("Pose ranking", panel.pose_ranking)
        self.exercise_choices("Clustering preset", panel.cluster_preset)
        self.exercise_choices("CPU mode", panel.cpu)
        self.switch_both_ways(panel.stop_on_error)
        self.click_choice(panel.pose_ranking, panel.pose_ranking.findData("consensus"))
        self.assertTrue(panel.predict_boltz_affinity.isVisible())
        self.switch_both_ways(panel.predict_boltz_affinity)

    def test_results_review_choices(self):
        panel = ResultsReviewPanel({"status": "available"})
        self.show(panel)
        for option, button in (("all_poses", panel.poses_mode), ("clusters", panel.clusters_mode)):
            with self.subTest(control="Results view", option=option):
                QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton,
                                 pos=QtCore.QPoint(8, button.height() // 2))
                self.assertEqual(panel.review_mode.currentData(), option)
        self.exercise_choices("Diagram zoom", panel.interaction_zoom)
        panel.set_viewer_presentation(embedded=True)
        self.switch_both_ways(panel.smooth_site_pan)
