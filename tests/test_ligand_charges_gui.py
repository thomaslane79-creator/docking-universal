"""Exercise the SDF-to-charge drawing path with a deterministic scientific response."""

import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from PyQt6 import sip
from PyQt6.QtTest import QTest

from docking_universal.application import StudyController
from docking_universal.gui.desktop import StudyWindow
from docking_universal.gui.ligand_charges import LigandChargesPanel
from docking_universal.gui.qt import QtCore, QtWidgets
from docking_universal.state import JsonStudyStore
from docking_universal.services.ligand_qm import charge_drawing

try:
    from rdkit import Chem
except ImportError:
    Chem = None


@unittest.skipUnless(Chem, "compound preview requires RDKit")
class LigandChargesGuiTests(unittest.TestCase):
    def test_loaded_sdf_shows_progress_and_reuses_the_2d_preview(self):
        application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        store = JsonStudyStore(root / "studies")
        StudyController(store).create_study("qm", "QM drawing")
        settings = QtCore.QSettings(str(root / "window.ini"), QtCore.QSettings.Format.IniFormat)
        window = StudyWindow(store, "qm", settings=settings)
        self.addCleanup(lambda: None if sip.isdeleted(window) else window.close())
        window.refresh_timer.stop()
        window.show()
        inspector = window.molecule_inspector
        inspector.show()
        application.processEvents()

        def wait_until(condition):
            deadline = time.monotonic() + 10
            while not condition() and time.monotonic() < deadline:
                QTest.qWait(20)
            self.assertTrue(condition())

        molecule = Chem.AddHs(Chem.MolFromSmiles("CCO"))
        path = root / "ethanol.sdf"
        with Chem.SDWriter(str(path)) as writer:
            writer.write(molecule)
        inspector.load_file(str(path))
        wait_until(lambda: inspector.picture.picture is not None)
        result = {"status": "completed", "method": "QM test output", "geometry": "Fixture",
                  "formal_charge_e": 0, "drawing": charge_drawing(molecule),
                  "atoms": [{"index": atom.GetIdx() + 1, "element": atom.GetSymbol(),
                             "charge_e": -0.4 if atom.GetAtomicNum() == 8 else 0.05}
                            for atom in molecule.GetAtoms()]}

        def local_fixture(*args):
            panel = LigandChargesPanel(*args)
            panel.process.setProgram(sys.executable)
            panel.process.setArguments(["-c", "import sys, time; sys.stdin.read(); "
                                              "time.sleep(1.25); print(" + repr(json.dumps(result)) + ")"])
            return panel

        with patch("docking_universal.gui.ligand_charges.LigandChargesPanel", local_fixture):
            QTest.mouseClick(inspector.qm_button, QtCore.Qt.MouseButton.LeftButton)
        panel = window._ligand_qm_panel
        self.assertIs(panel.parentWidget(), inspector.qm_mount)
        self.assertTrue(panel.busy)
        self.assertFalse(panel.progress.isHidden())
        self.assertIn("Calculating QM charges", panel.status.text())
        wait_until(lambda: not panel.busy)

        self.assertTrue(panel.progress.isHidden())
        self.assertNotEqual(panel.time.text(), "0:00")
        self.assertIs(inspector.picture_stack.currentWidget(), inspector.qm_picture)
        self.assertFalse(inspector.qm_picture.picture.isNull())
        self.assertEqual(json.loads(panel.receipt.read_text())["results"][0]["atoms"], result["atoms"])
        panel.details.click()
        self.assertIn("-0.4000", panel.output.toPlainText())
        QTest.mouseClick(inspector.qm_display, QtCore.Qt.MouseButton.LeftButton,
                         pos=QtCore.QPoint(8, inspector.qm_display.height() // 2))
        self.assertIs(inspector.picture_stack.currentWidget(), inspector.picture)
