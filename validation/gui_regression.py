"""Record functional GUI clicks, failures, and skips under real offscreen Qt."""
import argparse
import json
import os
from pathlib import Path
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "libexec"), str(ROOT)]

CORE = (
    "test_pdb_lookup_status", "test_pocket_sites", "test_active_study_session", "test_desktop_workspace",
    "test_pocket_plot", "test_pocket_evidence", "test_study_viewer", "test_linked_pose_review", "test_cluster_contacts",
    "test_embedded_pymol_adapter", "test_protocol_finalization", "test_workflow_panels",
    "test_gui_evidence_browser", "test_ligand_charges_gui", "test_gui_option_clicks", "test_gui_release_journey", "test_pose_recovery_gui", "test_run_reports",
)
EXTENDED = (
    "test_gui_full_journey", "test_gui_protocol_import", "test_study_launcher", "test_receptor_model_review_gui",
    "test_site_reference_review_gui", "test_system_gui_library", "test_ligand_library_panel",
    "test_control_gui_authority", "test_image_export",
)


class ReportedResult(unittest.TextTestResult):
    def __init__(self, stream, descriptions, verbosity, *, record):
        super().__init__(stream, descriptions, verbosity)
        self.record = record

    def startTest(self, test):
        super().startTest(test)
        self.record("started", test)

    def addSuccess(self, test):
        super().addSuccess(test)
        self.record("passed", test)

    def addFailure(self, test, error):
        super().addFailure(test, error)
        self.record("failed", test, str(error[1]))

    def addError(self, test, error):
        super().addError(test, error)
        self.record("error", test, str(error[1]))

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.record("skipped", test, reason)

    def addSubTest(self, test, subtest, error):
        super().addSubTest(test, subtest, error)
        self.record("option_passed" if error is None else "option_failed", subtest,
                    None if error is None else str(error[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extended", action="store_true", help="Exercise the full fixture workflow and review suite")
    parser.add_argument("--live-evidence", action="store_true", help="Require the real browser and evidence worker")
    parser.add_argument("--fresh-evidence", action="store_true", help="Also require the scientific worker to calculate contacts from scratch")
    parser.add_argument("--report", type=Path, help="Save the summary plus a crash-resilient event log beside it")
    parser.add_argument("--engine-result", action="append", default=[], metavar="PROFILE=SCREEN_FOLDER",
                        help="Verify a saved gnina-dock, vina-gnina or boltz-gnina result without starting another run")
    args = parser.parse_args()
    profiles = {"gnina-dock": ("gnina", "engine"), "vina-gnina": ("vina", "gnina"),
                "boltz-gnina": ("vina", "consensus")}
    engine_checks = []
    for argument in args.engine_result:
        name, _, folder = argument.partition("=")
        if name not in profiles or not folder:
            parser.error(f"Expected PROFILE=SCREEN_FOLDER, with PROFILE among {', '.join(profiles)}")
        engine_checks.append((name, Path(folder)))
    if args.live_evidence or args.fresh_evidence:
        os.environ["DOCKING_UNIVERSAL_TEST_EVIDENCE_BROWSER"] = "1"
    if args.fresh_evidence:
        os.environ["DOCKING_UNIVERSAL_TEST_FRESH_EVIDENCE"] = "1"
    # The fixture host starts in a temporary study and imports this checkout.
    inherited = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = os.pathsep.join(filter(None, (str(ROOT / "libexec"), inherited)))

    events_path = args.report.with_suffix(".jsonl") if args.report else None
    if events_path:
        events_path.parent.mkdir(parents=True, exist_ok=True)
        events_path.write_text("")
    events = []

    def record(outcome, test, detail=None):
        item = {"event": outcome, "test": test.id() if hasattr(test, "id") else str(test)}
        if detail:
            item["detail"] = detail
        events.append(item)
        if events_path:
            with events_path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(item, ensure_ascii=False) + "\n")

    def publish(state, count=0):
        if args.report:
            pending = args.report.with_suffix(".partial")
            pending.write_text(json.dumps({
                "status": state, "tests_run": count,
                "live_evidence_requested": os.environ.get("DOCKING_UNIVERSAL_TEST_EVIDENCE_BROWSER") == "1",
                "fresh_evidence_requested": args.fresh_evidence,
                "events": events,
            }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            pending.replace(args.report)

    try:
        # A missing Qt/runtime requirement must fail before collection.
        from docking_universal.gui.qt import QtWidgets
        import gemmi, rdkit, PIL, reportlab
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        modules = (*CORE, *EXTENDED) if args.extended else CORE
        suite = unittest.defaultTestLoader.loadTestsFromNames(["tests." + name for name in modules])

        def result_class(*parameters):
            return ReportedResult(*parameters, record=record)

        result = unittest.TextTestRunner(verbosity=1, resultclass=result_class).run(suite)
        app.processEvents()
        from validation.real_gui_journey import verify_ranking
        engines_passed = True
        for name, folder in engine_checks:
            try:
                receipts = verify_ranking(folder, *profiles[name])
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                record("engine_failed", name, str(exc))
                engines_passed = False
            else:
                record("engine_verified", name, json.dumps(receipts))
        passed = result.wasSuccessful() and engines_passed
        publish("passed" if passed else "needs review", result.testsRun)
        return 0 if passed else 1
    except Exception as exc:
        record("error", "GUI test setup or runner", f"{type(exc).__name__}: {exc}")
        publish("needs review")
        raise


if __name__ == "__main__":
    raise SystemExit(main())
