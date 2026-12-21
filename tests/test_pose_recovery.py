"""No scoring, structure generation, or fitted model libraries required."""
import csv
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from docking_universal.services import pose_recovery as recovery
from docking_universal import recovery_report


def study():
    return dict(workflow="screen", configured_engine="vina", cluster_rmsd_angstrom=1.5,
                configured_docking_parameters=dict(seeds=[7], conformers_per_state=1),
                selected_docking_regions=[
                    dict(site_number=1, box_label="P1", pocket_prediction=dict(detector="p2rank")),
                    dict(site_number=2, box_label="P2", pocket_prediction=dict(detector="p2rank")),
                    dict(site_number=3, box_label="L1", site_source="input_bound_ligand")])


def ranking(method="gnina", site=1):
    return dict(compound="Example <2>", compound_id="example", site=site, status="completed",
                method=method, eligible_boltz_poses=1 if method == "consensus" else 0,
                representatives=[dict(rank=i, pose=10 + i, cluster=9 - i, source="vina",
                                      cnnscore=score, cnnaffinity_pk=8.4)
                                 for i, score in enumerate((.82, .70, .60), 1)])


class PoseRecoveryTests(unittest.TestCase):
    def test_curves_are_frozen_and_ordered(self):
        data = Path(__file__).resolve().parents[1] / "validation/pose_recovery/observations.csv"
        model = recovery._model()
        self.assertEqual(model["data_sha256"], hashlib.sha256(data.read_bytes().replace(b"\r\n", b"\n")).hexdigest())
        with data.open() as f:
            records = list(csv.DictReader(f))
        for site in ("supplied", "predicted"):
            for method in ("gnina", "consensus"):
                arm = model[site][method]
                rows = [r for r in records if r["method"] == method and r["site"] == site]
                self.assertEqual(len(rows), arm["pairs"])
                self.assertEqual(len({r["family"] for r in rows}), arm["families"])
                for curve in arm["curves"].values():
                    self.assertEqual(len(curve["grid"]), 101)
                    for bands in curve["grid"]:
                        for point, lo, hi in bands:
                            self.assertTrue(0 <= point <= 1 and 0 <= lo <= hi <= 1)
                        for first, second, third in zip(*bands):
                            self.assertTrue(first <= second <= third)

    def test_distinct_calibration_for_method_site_and_lead_source(self):
        r = ranking()
        baseline = recovery.estimate(study(), r)
        r["representatives"][0]["cnnaffinity_pk"] = 1
        self.assertEqual(recovery.estimate(study(), r), baseline)
        self.assertEqual(baseline["pairs"], 220)
        self.assertEqual(recovery.estimate(study(), ranking(site=3))["pairs"], 290)
        c = ranking("consensus")
        self.assertEqual(recovery.estimate(study(), c)["pairs"], 103)
        c["site"] = 3
        first = recovery.estimate(study(), c)
        self.assertEqual(first["pairs"], 172)
        c["representatives"][0]["source"] = "boltz2"
        self.assertNotEqual(recovery.estimate(study(), c)["first"], first["first"])

    def test_unsupported_or_stale_never_produce_probabilities(self):
        for context, site in [(dict(study(), workflow="control"), ranking()),
                              (dict(study(), cluster_rmsd_angstrom=2), ranking()),
                              (dict(study(), configured_engine="adgpu"), ranking()),
                              (study(), ranking("gnina-native")), (study(), ranking(site=2)),
                              (study(), dict(ranking(), status="failed")),
                              (study(), dict(ranking(), representatives=[]))]:
            self.assertEqual(recovery.estimate(context, site)["status"], "unavailable")
        for value in (None, -1, 9, float("nan"), 1.0):
            r = ranking()
            r["representatives"][0]["cnnscore"] = value
            self.assertEqual(recovery.estimate(study(), r)["status"], "unavailable")
        r = ranking()
        r["representatives"][1]["cluster"] = 8
        self.assertEqual(recovery.estimate(study(), r)["status"], "unavailable")
        with tempfile.TemporaryDirectory() as d:
            rows = recovery.report_rows(dict(study(), site_pose_rankings=[ranking()]), d)
            self.assertEqual(rows[0]["reason"], recovery.NO_RESULT)
        self.assertEqual(recovery_report.introduction(dict(workflow="control"), []), recovery.CONTROL)

    def test_visible_depth_and_single_intro(self):
        estimates = []
        for k in (1, 2, 3):
            site = ranking()
            site["representatives"] = site["representatives"][:k]
            estimates.extend(recovery.report_rows(dict(study(), site_pose_rankings=[site])))
        self.assertEqual(recovery.columns(estimates[0])[-1], "—")
        self.assertEqual(len({r["first"]["estimate"] for r in estimates}), 1)
        self.assertEqual(sorted(r["any"]["estimate"] for r in estimates),
                         [r["any"]["estimate"] for r in estimates])
        self.assertEqual(recovery.benchmark_text(estimates).count("220 eligible pairs"), 1)
        html = recovery_report.html_table(estimates)
        self.assertNotIn("eligible pairs", html)
        self.assertEqual(html.count("<svg"), 5)
        self.assertEqual(html.count("<summary>Explain this estimate</summary>"), 5)
        self.assertIn("Pose 11.", html)
        self.assertIn("Example &lt;2&gt;", html)
        self.assertIn("11, 12, 13", html)

    def test_reopened_ranking_must_match_the_displayed_ids(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cp = root / "compounds/example"
            (cp / "pose_analysis").mkdir(parents=True)
            (root / "study_manifest.json").write_text(json.dumps(study()))
            (cp / "screen_manifest.json").write_text(json.dumps(dict(
                docking_site_count=1, site_pose_rankings=[ranking()])))
            (cp / "pose_analysis/clustering_manifest.json").write_text(json.dumps(dict(
                engine="vina", chemical_state_count=1, cluster_rmsd_angstrom=1.5)))
            rows = [dict(analysis=str(cp / "pose_analysis"), gnina_rank=p["rank"], cluster_id=p["cluster"],
                         gnina_pose_id=p["pose"], gnina_score=p["cnnscore"]) for p in ranking()["representatives"]]
            self.assertEqual(recovery.review_rows(cp, rows)[0]["status"], "estimated")
            rows[0]["gnina_pose_id"] = 44
            self.assertEqual(recovery.review_rows(cp, rows)[0]["status"], "unavailable")

    def test_export_attaches_distinct_endpoints_to_the_calibrated_site_leader(self):
        from docking_universal.gui.results_model import ResultsReviewModel
        from docking_universal.services.pose_interactions import PoseReviewRecord

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            compound = root / 'compounds/example'
            analyses = [compound / f'site_{i}' / 'pose_analysis' for i in (1, 2)]
            for analysis in analyses:
                analysis.mkdir(parents=True)
                (analysis / 'clustering_manifest.json').write_text(json.dumps(dict(
                    engine='vina', chemical_state_count=1, cluster_rmsd_angstrom=1.5)))
            (root / 'study_manifest.json').write_text(json.dumps(study()))
            ranks = [ranking(site=1), ranking(site=2)]
            manifest = dict(engine='vina', docking_site_count=2, site_pose_rankings=ranks)
            screen = compound / 'screen_manifest.json'
            screen.write_text(json.dumps(manifest))
            clusters = [dict(analysis=str(analysis), gnina_rank=pose['rank'], cluster_id=pose['cluster'],
                             gnina_pose_id=pose['pose'], gnina_score=pose['cnnscore'])
                        for analysis, site in zip(analyses, ranks) for pose in site['representatives']]
            inventory = [(analysis, PoseReviewRecord(i, 19 - i, -9.0, 7, 'state', 1, True))
                         for analysis in analyses for i in (11, 12, 13)]

            def exported():
                with patch('docking_universal.services.gnina.read_pose_ranking', return_value=({}, None)):
                    return {(r['site_key'], r['pose_id']): r for r in ResultsReviewModel.ranked_poses(
                        compound, inventory=inventory, cluster_rows=clusters)}

            rows = exported()
            estimated = recovery.estimate(study(), ranks[0])
            lead = rows[('site_1', 11)]
            for endpoint, band in (('first_pose', estimated['first']), ('any_top3', estimated['any'])):
                self.assertEqual(lead[f'{endpoint}_match_probability'], band['estimate'])
                self.assertEqual(lead[f'{endpoint}_match_ci95_low'], band['low'])
                self.assertEqual(lead[f'{endpoint}_match_ci95_high'], band['high'])
            self.assertEqual(lead['calibrated_top3_pose_ids'], '11, 12, 13')
            for identity in (('site_1', 12), ('site_2', 11)):
                self.assertIsNone(rows[identity]['first_pose_match_probability'])
                self.assertIsNone(rows[identity]['any_top3_match_probability'])

            ranks[0]['representatives'].pop()
            screen.write_text(json.dumps(manifest))
            lead = exported()[('site_1', 11)]
            self.assertEqual(lead['first_pose_match_probability'], estimated['first']['estimate'])
            self.assertIsNone(lead['any_top3_match_probability'])
            self.assertIsNone(lead['calibrated_top3_pose_ids'])
