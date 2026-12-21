import unittest
try:
    from docking_universal.gui.qt import QtCore, QtWidgets
    from PyQt6 import QtTest
    from docking_universal.gui.pose_recovery import RecoveryPanel, Interval
except ImportError as exc:
    raise unittest.SkipTest("Qt is required for panel tests") from exc
from docking_universal.services import pose_recovery as recovery
from tests.test_pose_recovery import ranking, study


class RecoveryPanelTests(unittest.TestCase):
    def test_reopen_and_switch_sites_without_stale_intervals(self):
        self.app = app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        panel = RecoveryPanel()
        self.addCleanup(panel.close)
        applicable = recovery.report_rows(dict(study(), site_pose_rankings=[ranking("consensus")]))
        unsupported = recovery.report_rows(dict(study(), site_pose_rankings=[ranking(site=2)]))
        for result in (applicable, unsupported, applicable, []):
            panel.show_results(result)
            app.processEvents()
            visible = [child for child in panel.findChildren(Interval) if child.isVisible()]
            self.assertEqual(len(visible), 2 if result == applicable else 0)
            self.assertEqual(panel.explanation.isVisible(), bool(visible))
            if visible:
                self.assertEqual(panel.grid.rowCount(), 3)
                self.assertIn("Any of top 3 (11, 12, 13)", panel.grid.itemAtPosition(2, 0).widget().text())
                self.assertIn("known binders", panel.toolTip())
                self.assertFalse(panel.grab().isNull())
        self.assertTrue(panel.isHidden())

    def test_explain_opens_and_updates_benchmark_for_selected_run(self):
        self.app = app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        panel = RecoveryPanel()
        self.addCleanup(panel.close)
        first = recovery.report_rows(dict(study(), site_pose_rankings=[ranking("consensus")]))
        second = recovery.report_rows(dict(study(), site_pose_rankings=[ranking("gnina")]))
        panel.show_results(first)
        app.processEvents()
        QtTest.QTest.keyClick(panel.explanation, QtCore.Qt.Key.Key_Return)
        dialog = panel.explanation.explanation_window
        self.addCleanup(dialog.close)
        self.assertTrue(dialog.isVisible())
        text = dialog.content.toPlainText()
        self.assertIn("The capped line is the 95% confidence interval", text)
        self.assertIn("Any of top 3 refers to at least one match", text)
        self.assertIn(recovery.benchmark_text(first), text)
        self.assertEqual(dialog.chart.result, first[0])
        self.assertEqual([depth for depth, _samples in dialog.chart.samples], [1, 3])
        self.assertFalse(dialog.chart.grab().isNull())
        panel.show_results(second)
        self.assertIs(panel.explanation.explanation_window, dialog)
        self.assertIn(recovery.benchmark_text(second), dialog.content.toPlainText())
        self.assertEqual(dialog.chart.result, second[0])

        dialog.close()
        app.processEvents()
        top3 = panel.grid.itemAtPosition(2, 2).widget()
        QtTest.QTest.mouseClick(top3, QtCore.Qt.MouseButton.LeftButton)
        self.assertEqual(dialog.chart.endpoint, "any")
        self.assertEqual([depth for depth, _samples in dialog.chart.samples], [3])
        self.assertIn("Poses 11, 12, 13 in rank order", dialog.score.text())
        table = QtWidgets.QTableWidget(1, 2)
        from docking_universal.gui.pose_recovery import add_confidence_headers, set_confidence_cells
        add_confidence_headers(table, 0)
        set_confidence_cells(table, 0, 0, recovery.confidence_fields(second[0]), second[0])
        panel.explain_item(table.item(0, 0))
        self.assertEqual(dialog.chart.endpoint, "first")
        self.assertEqual([depth for depth, _samples in dialog.chart.samples], [1])
        self.assertIn("Pose 11.", dialog.score.text())
