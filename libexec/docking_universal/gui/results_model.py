"""Read-only projection of retained screening artifacts for GUI presentation."""

from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from ..services.pose_interactions import read_pose_inventory, PoseInteractionPlan, validate_pose_interaction_outputs
from ..services.run_reports import screening_run_identities
from ..reporting import engine_display_name, scoring_function_label
from ..pocket_metadata import region_display_label
from ..pose_visuals import approved_interaction_diagram
from ..state import StudyState


@dataclass(frozen=True)
class CompoundResult:
    path: Path
    name: str
    status: str
    site_count: object
    planned_jobs: object
    best_score: object
    cluster_count: int
    scoring_function: str = "Not recorded"
    ligand_warning: str = ""
    run_label: str = ""
    run_status: str = ""
    engine: str = ""


@dataclass(frozen=True)
class ClusterInteraction:
    diagram: Path
    analysis_root: Path
    cluster_id: str
    site: str
    rank: object
    score: object
    population: object
    pose_id: int | None = None
    gnina_score: float | None = None

    @property
    def label(self) -> str:
        if self.gnina_score is not None:
            return f"Cluster {self.cluster_id} · {self.site} · Boltz-2 · GNINA {self.gnina_score:.5f}"
        return (
            f"Energy rank {self.rank} · Cluster {self.cluster_id} · {self.site} · "
            f"{self.score} kcal/mol · {self.population} poses"
            + (f" · pose {self.pose_id} (on demand)" if self.pose_id is not None else "")
        )

    @property
    def order_key(self) -> tuple:
        try:
            rank = int(self.rank)
        except (TypeError, ValueError):
            rank = 10**9
        try:
            cluster = int(self.cluster_id)
        except (TypeError, ValueError):
            cluster = 10**9
        return self.site, rank, cluster, str(self.diagram)


class ResultsReviewModel:
    """Parse retained files without Qt, host calls, viewer calls, or mutations."""

    @staticmethod
    def compounds(state: StudyState) -> tuple[CompoundResult, ...]:
        manifests = sorted(
            Path(item.path) for item in state.artifacts
            if item.kind == "screening_compound_manifest" and Path(item.path).is_file()
        )
        results = []
        runs = screening_run_identities(state)
        for manifest_path in manifests:
            try:
                manifest = json.loads(manifest_path.read_text())
            except (OSError, json.JSONDecodeError):
                manifest = {}
            compound = manifest_path.parent
            scores = []
            score_path = compound / "all_scores.csv"
            if score_path.is_file():
                try:
                    with score_path.open(newline="") as handle:
                        for row in csv.DictReader(handle):
                            value = row.get("affinity_kcal_per_mol") or row.get("affinity") or row.get("score")
                            if value not in {None, ""}:
                                scores.append(float(value))
                except (OSError, ValueError):
                    scores = []
            clusters = 0
            for summary in compound.glob("**/cluster_summary.csv"):
                try:
                    with summary.open(newline="") as handle:
                        clusters += sum(1 for _row in csv.DictReader(handle))
                except OSError:
                    pass
            from ..services.compound_identity import retained_compound_name_for_path
            from ..services.ligand_similarity import warning_text
            results.append(CompoundResult(
                compound, retained_compound_name_for_path(compound),
                manifest.get("completion_status") or manifest.get("run_status") or "retained",
                manifest.get("docking_site_count", "NA"),
                manifest.get("docking_job_count", "NA"),
                min(scores) if scores else "NA", clusters,
                scoring_function_label(manifest.get("engine")),
                warning_text(manifest.get("ligand_similarity")),
                *runs.get(compound.parent.parent.resolve(), ('', '')),
                engine=manifest.get("engine") or "",
            ))
        return tuple(results)

    @staticmethod
    def cluster_comparison(compound: Path) -> tuple[dict, ...]:
        """Return every retained cluster, including those without diagrams."""
        from ..services.boltz_consensus import read_consensus
        from ..services.gnina import read_ranking

        labels = site_labels(compound, screen_manifest(compound))
        rows = []
        for summary in sorted(Path(compound).glob('**/cluster_summary.csv')):
            analysis = summary.parent
            site = analysis.parent.name if analysis.parent != Path(compound) else 'primary site'
            scored, error = read_ranking(analysis)
            consensus, consensus_error = read_consensus(analysis)
            try:
                with summary.open(newline='') as handle:
                    base = {}
                    for row in csv.DictReader(handle):
                        values = {**row, 'site': site, 'site_label': labels.get(site, site.replace('site_', 'Site ')),
                                  'analysis': str(analysis)}
                        rank = scored.get(row.get('cluster_id'))
                        if rank:
                            values.update(gnina_rank=rank["rank"], gnina_score=rank["cnnscore"],
                                          gnina_pose_id=rank["pose_id"], gnina_affinity_pk=rank.get("cnnaffinity_pk"))
                        if error:
                            values["gnina_error"] = error
                        if consensus_error:
                            values["consensus_note"] = consensus_error
                        base[row["cluster_id"]] = values
                    if not consensus:
                        rows.extend(base.values())
                        continue
                    for selection in consensus["clusters"]:
                        identity = str(selection["cluster_id"])
                        values = base.get(identity, {"cluster_id": identity, "site": site,
                                                     "site_label": labels.get(site, site.replace('site_', 'Site ')),
                                                     "analysis": str(analysis), "pose_count": 1})
                        rows.append(dict(values, gnina_rank=selection["rank"], gnina_score=selection["cnnscore"],
                                         gnina_pose_id=selection["pose_id"], combined_ranking=True,
                                         pose_source=selection["method"],
                                         gnina_affinity_pk=selection.get("cnnaffinity_pk")))
            except OSError:
                continue
        def ordering(row):
            try:
                rank = int(row.get('gnina_rank') or row.get('energy_rank') or 999999)
            except ValueError:
                rank = 999999
            return (str(row['site']), rank)
        return tuple(sorted(rows, key=ordering))

    @staticmethod
    def cluster_interaction(diagram: Path, compound: Path) -> ClusterInteraction:
        cluster = diagram.parent.parent
        analysis = cluster.parent
        cluster_id = cluster.name.removeprefix("cluster_")
        key = analysis.parent.name if analysis.parent != compound else 'primary site'
        site = site_display_name(compound, key)
        values = {}
        summary = analysis / "cluster_summary.csv"
        if summary.is_file():
            try:
                with summary.open(newline="") as handle:
                    values = next((
                        row for row in csv.DictReader(handle)
                        if str(row.get("cluster_id", "")).lstrip("0") == cluster_id.lstrip("0")
                    ), {})
            except OSError:
                pass
        return ClusterInteraction(
            diagram, analysis, cluster_id, site,
            values.get("energy_rank") or "?",
            values.get("best_energy_kcal_per_mol") or "NA",
            values.get("pose_count") or values.get("count") or "NA",
        )

    @classmethod
    def cluster_interactions(
        cls, state: StudyState, compound: Path,
    ) -> tuple[ClusterInteraction, ...]:
        values = list(
            cls.cluster_interaction(Path(item.path), compound)
            for item in state.artifacts
            if item.kind == "screening_interaction_diagram"
            and compound in Path(item.path).parents and approved_interaction_diagram(item.path)
        )
        for item in state.artifacts:
            if item.kind != 'pose_interaction_diagram' or not approved_interaction_diagram(item.path):
                continue
            metadata = item.metadata or {}
            analysis = Path(str(metadata.get('analysis_root') or ''))
            if compound not in analysis.parents:
                continue
            try:
                cluster_id, pose_id = int(metadata['cluster_id']), int(metadata['pose_id'])
            except (KeyError, TypeError, ValueError):
                continue
            placeholder = analysis / f'cluster_{cluster_id:03d}' / 'interactions' / 'diagram.png'
            cluster = cls.cluster_interaction(placeholder, compound)
            values.append(ClusterInteraction(Path(item.path), analysis, cluster.cluster_id, cluster.site,
                                             cluster.rank, metadata.get('score', 'NA'), cluster.population, pose_id,
                                             metadata.get('gnina_score')))
        # A worker can finish writing a valid result before the host disconnects
        # while registering it. Recover such results directly from the cache.
        existing = {item.diagram.resolve() for item in values}
        for analysis, record in cls.poses(compound):
            cache = analysis / 'pose_interactions' / f'pose_{record.pose_id:04d}'
            diagram = cache / 'interaction_diagram.png'
            if not approved_interaction_diagram(diagram) or diagram.resolve() in existing:
                continue
            plan = PoseInteractionPlan(record, cache, (), diagram, cache / 'plip' / 'report.xml',
                                       cache / 'interaction_manifest.json', True)
            try:
                validate_pose_interaction_outputs(plan)
            except (OSError, ValueError):
                continue
            placeholder = analysis / f'cluster_{record.cluster_id:03d}' / 'interactions' / 'diagram.png'
            cluster = cls.cluster_interaction(placeholder, compound)
            values.append(ClusterInteraction(diagram, analysis, cluster.cluster_id, cluster.site,
                                             cluster.rank, str(record.energy_kcal_per_mol), cluster.population, record.pose_id,
                                             record.gnina_score))
            existing.add(diagram.resolve())
        return tuple(sorted(values, key=lambda item: item.order_key))

    @staticmethod
    def poses(compound: Path | None) -> tuple:
        rows = []
        if compound is not None:
            for inventory in sorted(compound.glob("**/pose_analysis/pose_inventory.csv")):
                try:
                    rows.extend((inventory.parent, record) for record in read_pose_inventory(inventory.parent))
                except (OSError, ValueError):
                    continue
        return tuple(rows)

    @classmethod
    def ranked_poses(cls, compound: Path, *, inventory=None, cluster_rows=None, recovery_rows=None) -> tuple[dict, ...]:
        """Rank every retained pose within its site and scoring model."""
        from ..services.gnina import read_pose_ranking
        from ..services import pose_recovery

        manifest = screen_manifest(compound)
        engine = manifest.get('engine')
        energy_label = scoring_function_label(engine)
        labels = site_labels(compound, manifest)
        boxes = manifest.get('boxes') or []
        site_keys = {str(box['site_number']): 'primary site' if len(boxes) == 1 else f"site_{box['site_number']}"
                     for box in boxes if isinstance(box, dict) and 'site_number' in box}
        site_affinities = {}
        for ranking in manifest.get('site_pose_rankings') or []:
            if not isinstance(ranking, dict):
                continue
            affinity = ranking.get('boltz_affinity')
            if isinstance(affinity, dict) and affinity.get('status') == 'completed':
                estimate = affinity.get('affinity_log10_ic50_um')
                site = site_keys.get(str(ranking.get('site')))
                if site and type(estimate) in (int, float) and math.isfinite(estimate):
                    site_affinities[site] = 6 - estimate
        clusters = defaultdict(list)
        if cluster_rows is None:
            cluster_rows = cls.cluster_comparison(compound)
        if recovery_rows is None:
            recovery_rows = pose_recovery.review_rows(compound, cluster_rows)
        confidence = pose_recovery.by_leading_pose(recovery_rows)
        for row in cluster_rows:
            clusters[Path(row['analysis'])].append(row)
        by_analysis = defaultdict(list)
        for analysis, pose in cls.poses(compound) if inventory is None else inventory:
            by_analysis[analysis].append(pose)

        export = []
        for analysis, poses in by_analysis.items():
            site = analysis.parent.name if analysis.parent != compound else 'primary site'
            site_clusters = clusters[analysis]
            fallback_label = labels.get(site, site.replace('site_', 'Site '))
            site_label = site_clusters[0].get('site_label', fallback_label) if site_clusters else fallback_label
            energy_best = {}
            for pose in poses:
                energy = pose.energy_kcal_per_mol
                if energy is not None and math.isfinite(energy):
                    candidate = (energy, pose.pose_id)
                    energy_best[pose.cluster_id] = min(energy_best.get(pose.cluster_id, candidate), candidate)
            reviewed = {}
            for row in site_clusters:
                representative = row.get('gnina_pose_id')
                rank = row.get('gnina_rank')
                if representative is None and str(row['cluster_id']).isdigit():
                    best = energy_best.get(int(row['cluster_id']))
                    if best is not None:
                        representative, rank = best[1], row.get('energy_rank')
                if representative is not None:
                    reviewed[representative] = rank
            receipt, _ = read_pose_ranking(analysis)
            scores = receipt.get('pose_scores', ())
            affinities = receipt.get('pose_affinities_pk') or ()
            groups = defaultdict(list)
            for pose in poses:
                energy = pose.energy_kcal_per_mol
                if energy is None:
                    basis = 'Boltz-2 · GNINA CNNscore'
                    cnnscore = pose.gnina_score
                    affinity = pose.gnina_affinity_pk
                elif 0 < pose.pose_id <= len(scores):
                    basis = 'GNINA CNNscore'
                    cnnscore = scores[pose.pose_id - 1]
                    affinity = affinities[pose.pose_id - 1] if affinities else None
                else:
                    basis = f'{energy_label} energy' if engine else 'Docking energy (scoring function unavailable)'
                    cnnscore = affinity = None
                score = -cnnscore if cnnscore is not None else energy
                sortable = score if score is not None and math.isfinite(score) else math.inf
                groups[basis].append((sortable, pose.pose_id, dict(
                    site=site_label, site_key=site, ranking_basis=basis, pose_id=pose.pose_id,
                    rank_scope='Within site and pose source',
                    pose_source=('Boltz-2' if energy is None else engine_display_name(engine) if engine else ''),
                    cluster_id=pose.cluster_id, cluster_review_rank=reviewed.get(pose.pose_id),
                    energy_kcal_per_mol=energy if energy is not None and math.isfinite(energy) else None,
                    energy_scoring_function=energy_label if energy is not None else '',
                    gnina_cnnscore=cnnscore,
                    gnina_predicted_affinity_pk=(affinity if type(affinity) in (int, float) and math.isfinite(affinity) else None),
                    boltz2_predicted_site_pic50=site_affinities.get(site),
                    seed=pose.seed, conformer=pose.conformer, model=pose.model,
                    selected_cluster='yes' if pose.selected_cluster else 'no',
                    **pose_recovery.confidence_fields(confidence.get((str(analysis), str(pose.pose_id)))),
                )))
            for ranked in groups.values():
                for rank, (score, _, row) in enumerate(sorted(ranked, key=lambda row: row[:2]), 1):
                    export.append(dict(rank=rank if math.isfinite(score) else None, **row))
        return tuple(export)

    @staticmethod
    def cached_pose_diagram(analysis: Path, pose_id: int) -> Path | None:
        cache = analysis / "pose_interactions" / f"pose_{pose_id:04d}"
        diagram = cache / "interaction_diagram.png"
        return diagram if approved_interaction_diagram(diagram) else None


def screen_manifest(compound):
    try:
        data = json.loads((Path(compound) / 'screen_manifest.json').read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def site_labels(compound, manifest):
    boxes = manifest.get('boxes') or []
    try:
        study = json.loads((Path(compound).parent.parent / 'study_manifest.json').read_text())
        recorded = {str(region['site_number']): region_display_label(region)
                    for region in study.get('selected_docking_regions') or ()}
    except (OSError, ValueError, AttributeError, KeyError, TypeError):
        recorded = {}
    return {('primary site' if len(boxes) == 1 else f"site_{box['site_number']}"):
            (box.get('display_label') or recorded.get(str(box['site_number'])) or f"Site {box['site_number']}")
            for box in boxes if isinstance(box, dict) and 'site_number' in box}


def site_display_name(compound, site):
    if not compound:
        return str(site).replace('site_', 'Site ')
    return site_labels(compound, screen_manifest(compound)).get(site, str(site).replace('site_', 'Site '))
