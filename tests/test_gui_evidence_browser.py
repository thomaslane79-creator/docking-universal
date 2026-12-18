"""Click the real evidence action through Qt, the worker, and the installed browser."""

import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock

from docking_universal.application import StudyController
from docking_universal.gui.desktop import StudyWindow
from docking_universal.gui.host_client import ApplicationHostClient
from docking_universal.gui.qt import QtCore, QtWidgets
from docking_universal.models import PocketCandidate
from docking_universal.services.evidence_interactions import evidence_diagram_current, evidence_inputs
from docking_universal.state import JsonStudyStore


@unittest.skipUnless(os.environ.get("DOCKING_UNIVERSAL_TEST_EVIDENCE_BROWSER") == "1",
                     "run the real browser gate with the pinned installed local browser")
class EvidenceBrowserClickTests(unittest.TestCase):
    def test_review_evidence_click_renders_and_opens_a_verified_diagram(self):
        from PyQt6.QtTest import QTest
        from PyQt6 import sip
        from rdkit import Chem
        from rdkit.Chem import AllChem

        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        root = Path(self.enterContext(TemporaryDirectory(prefix="du-evidence-click-")))
        state = JsonStudyStore(root / "runs")
        controller = StudyController(state)
        controller.create_study("browser", "Browser click fixture")
        controller.start_simulated_pocket_review("browser", [
            PocketCandidate("P1", "Fixture pocket", 1, "box-1", "Held-out evidence", {"score": .7}),
        ])
        libexec = Path(__file__).resolve().parents[1] / "libexec"
        client = ApplicationHostClient(root / "runs", libexec / "docking-universal-application-host.py",
                                       python_executable=os.environ.get("DOCKING_UNIVERSAL_TEST_SCIENTIFIC_PYTHON",
                                                                        sys.executable))
        settings = QtCore.QSettings(str(root / "window.ini"), QtCore.QSettings.Format.IniFormat)
        window = StudyWindow(state, "browser", settings=settings, host_client=client,
                             viewer_coordinator=Mock(connected=True, status="connected", report_view_available=False),
                             viewer_widget=QtWidgets.QFrame())
        # Keep the settings object alive through closeEvent if a subtest fails.
        self.addCleanup(lambda settings=settings: None if sip.isdeleted(window) else window.close())
        window.refresh_timer.stop()
        window.resize(1300, 920)
        window.show()
        app.processEvents()
        panel = window.pocket_evidence_panel
        original = state.path_for("browser").read_bytes()
        ligand = Chem.AddHs(Chem.MolFromSmiles("CCO"))
        self.assertEqual(AllChem.EmbedMolecule(ligand, randomSeed=42), 0)
        receptor = (
            "ATOM      1  N   ALA A   1       2.700   1.200   0.000  1.00 20.00           N  \n"
            "ATOM      2  CA  ALA A   1       3.800   0.300   0.000  1.00 20.00           C  \n"
            "ATOM      3  C   ALA A   1       5.100   1.000   0.000  1.00 20.00           C  \n"
            "ATOM      4  O   ALA A   1       5.200   2.200   0.000  1.00 20.00           O  \n"
            "ATOM      5  CB  ALA A   1       3.700  -0.800   1.100  1.00 20.00           C  \n"
        )
        deposited_ligand = [line[:17] + "LIG A   9 " + line[27:]
                            for line in Chem.MolToPDBBlock(ligand).splitlines() if line.startswith("HETATM")]
        names = [line[12:16].strip() for line in deposited_ligand]
        fresh = os.environ.get("DOCKING_UNIVERSAL_TEST_FRESH_EVIDENCE") == "1"
        xml = ('<report><bindingsite id="1"><identifiers><hetid>UNL</hetid><chain>Z</chain>'
               '<position>1</position></identifiers><interactions/></bindingsite></report>')
        for kind in ("related", "deposited"):
            with self.subTest(kind=kind):
                folder = root / kind
                aligned = folder / "aligned_ligands/ligand.pdb"
                aligned.parent.mkdir(parents=True)
                aligned.write_text(Chem.MolToPDBBlock(ligand))
                source = folder / "structural_ensemble/source_structures/1ABC.pdb"
                source.parent.mkdir(parents=True)
                source.write_text(receptor + "\n".join(deposited_ligand) + "\nEND\n")
                observation = {"source_ligand_id": "1ABC/LIG/A/9", "aligned_ligand_pdb": str(aligned)}
                if kind == "related":
                    related_ligand = Chem.RemoveHs(ligand)
                    aligned.write_text(Chem.MolToPDBBlock(related_ligand))
                    chemistry = folder / "ccd/LIG_ideal.sdf"
                    chemistry.parent.mkdir()
                    with Chem.SDWriter(str(chemistry)) as writer:
                        writer.write(related_ligand)
                else:
                    chemistry = folder / "component.cif"
                    atoms = ["loop_", "_chem_comp_atom.comp_id", "_chem_comp_atom.atom_id",
                             "_chem_comp_atom.type_symbol", "_chem_comp_atom.charge"]
                    atoms.extend(f"LIG {name} {atom.GetSymbol()} 0" for name, atom in zip(names, ligand.GetAtoms()))
                    bonds = ["loop_", "_chem_comp_bond.comp_id", "_chem_comp_bond.atom_id_1",
                             "_chem_comp_bond.atom_id_2", "_chem_comp_bond.value_order"]
                    bonds.extend(f"LIG {names[bond.GetBeginAtomIdx()]} {names[bond.GetEndAtomIdx()]} SING"
                                 for bond in ligand.GetBonds())
                    chemistry.write_text("\n".join(("data_LIG", *atoms, *bonds, "")))
                    observation.update(source="input_structure", deposited_source=str(source),
                                       component_source=str(chemistry),
                                       deposited_source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                                       component_source_sha256=hashlib.sha256(chemistry.read_bytes()).hexdigest(),
                                       ligand_sha256=hashlib.sha256(aligned.read_bytes()).hexdigest())
                record = evidence_inputs(observation)
                cache = Path(record["cache"])
                if not fresh:
                    (cache / "plip").mkdir(parents=True)
                    (cache / "receptor.pdb").write_text(receptor + "END\n")
                    with Chem.SDWriter(str(cache / "ligand.sdf")) as writer:
                        writer.write(ligand)
                    (cache / "plip/report.xml").write_text(xml)
                    (cache / "result.json").write_text(json.dumps(record))
                panel.set_candidate({"id": "P1", "evidence": {
                    "experimental_ligand_evidence": {"observations": [observation]},
                }})
                item = panel.table.item(0, 0)
                self.assertIsNotNone(item)
                panel.table.scrollToItem(item)
                app.processEvents()
                QTest.mouseClick(panel.table.viewport(), QtCore.Qt.MouseButton.LeftButton,
                                 pos=panel.table.visualItemRect(item).center())
                self.assertTrue(panel.render_2d_button.isEnabled())
                QTest.mouseClick(panel.render_2d_button, QtCore.Qt.MouseButton.LeftButton)
                deadline = time.monotonic() + 65
                while panel.rendering_2d and time.monotonic() < deadline:
                    QTest.qWait(25)
                log = cache / "worker.log"
                self.assertTrue(evidence_diagram_current(cache), log.read_text() if log.exists() else "worker did not start")
                saved = json.loads((cache / "result.json").read_text())
                self.assertEqual(saved["contacts_reused"], not fresh)
                if fresh:
                    self.assertTrue(list(cache.glob("plip_attempt_*/report.xml")))
                self.assertIsNone(getattr(window, "_evidence_2d_error_dialog", None))
                review = getattr(window, "_paired_interaction_window", None)
                self.assertIsNotNone(review, window.statusBar().currentMessage())
                self.assertTrue(review.isVisible())
                self.assertTrue(review.view.diagram.read_bytes().startswith(b"\x89PNG"))
                review.close()
                app.processEvents()
        self.assertEqual(state.path_for("browser").read_bytes(), original)
