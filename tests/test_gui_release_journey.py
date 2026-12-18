"""Protect live GUI acceptance against successful exits that used a fallback."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from validation.real_gui_journey import verify_ranking


class LiveRankingReceiptTests(unittest.TestCase):
    def fixture(self, root, engine, ranking, *, fallback=False, boltz=False):
        ligand = root / "compounds" / "fixture"
        site = ligand / "pose_analysis"
        site.mkdir(parents=True)
        method = "gnina-native" if engine == "gnina" else ranking
        (ligand / "screen_manifest.json").write_text(json.dumps({
            "engine": engine, "pose_ranking": ranking, "site_pose_rankings": [
                {"status": "completed", "method": "engine" if fallback else method,
                 "representatives": [{"source": "vina" if engine == "vina" else engine}], "lead_source": "vina"},
            ],
        }))
        scorer = "GNINA native search CNNscore" if engine == "gnina" else "GNINA default CNN ensemble"
        (site / "gnina_ranking.json").write_text(json.dumps({
            "status": "completed", "scorer": scorer, "pose_scores": {"1": .7},
        }))
        if ranking == "consensus":
            (site / "consensus_ranking.json").write_text(json.dumps({
                "status": "completed", "candidates": [{"method": "boltz2", "cnnscore": .4}] if boltz else [],
            }))
        return site

    def test_each_supported_live_workflow_requires_its_own_engine_receipt(self):
        for engine, ranking in (("gnina", "engine"), ("vina", "gnina"), ("vina", "consensus")):
            with self.subTest(engine=engine, ranking=ranking), TemporaryDirectory() as temporary:
                root = Path(temporary)
                self.fixture(root, engine, ranking, boltz=True)
                results = verify_ranking(root, engine, ranking)
                self.assertEqual(len(results), 1)
                if ranking == "consensus":
                    self.assertEqual(results[0]["boltz_poses_scored"], 1)
                    self.assertEqual(results[0]["lead_source"], "vina")

    def test_live_screening_fallbacks_and_unscored_boltz_poses_need_review(self):
        for mode in ("fallback", "unscored", "missing"):
            with self.subTest(case=mode), TemporaryDirectory() as temporary:
                root = Path(temporary)
                site = self.fixture(root, "vina", "consensus", fallback=mode == "fallback", boltz=mode == "missing")
                if mode == "missing":
                    (site / "gnina_ranking.json").unlink()
                with self.assertRaises(RuntimeError):
                    verify_ranking(root, "vina", "consensus")
