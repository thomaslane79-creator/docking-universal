"""Read-only, per-site estimates from cross-docking known binders.

Only presentation uses these curves. No selection or scoring code depends on them.
The kth endpoint is cumulative, never a probability for pose k in isolation.
"""
from __future__ import annotations

from functools import lru_cache
import json
import math
from pathlib import Path

from ..pocket_metadata import region_display_label, region_pocket_number
from ..score_guidance import BOLTZ, GNINA, POSEX
from .gnina import POSE_RANKING_LABELS

VERSION = "pose_recovery_v1"
MODEL = Path(__file__).resolve().parents[1] / "data" / (VERSION + ".json")
HEADING = "Chance of matching the experimental pose"
CONTEXT_TITLE = "How to read pose confidence"
LIMIT = ("These estimates describe known binders. They cannot tell whether a compound binds "
         "or how tightly it binds.")
CONDITIONS = {"predicted": "P2Rank’s first pocket", "supplied": "PoseX-CD, supplied ligand site"}
NO_METHOD = "No calibration for this ranking method."
NO_SITE = "No calibration for this site selection."
NO_RESULT = "No verified ranked poses."
CONTROL = "The control compares poses directly with the experimental ligand. Use its measured RMSD."
NO_RANKING = "Pose confidence is unavailable for this run. It requires a calibrated ranking and site."


@lru_cache(maxsize=1)
def _model():
    data = json.loads(MODEL.read_text(encoding="utf-8"))
    if data["schema"] != 1 or data["draws"] != 2000:
        raise ValueError("Unknown pose recovery model")
    return data


def _condition(summary, region):
    # The first selected site can be P2 or a user-defined box. Never infer
    # P2Rank rank from the order of the selected regions or a filename.
    detector = (summary.get("pocket_detection") or {})
    prediction = (region.get("pocket_prediction") or {})
    if region_pocket_number(region) is None and (region.get("site_source") == "input_bound_ligand" or (
            detector.get("site_definition") == "input_bound_ligand"
            and len(summary.get("selected_docking_regions") or []) == 1)):
        return "supplied"
    if (region_pocket_number(region) == 1 and prediction.get("detector") == "p2rank"
            and detector.get("engine", "p2rank") == "p2rank"):
        return "predicted"
    return None


def _interpolate(curve, score, depth):
    position = score * 100
    i = min(int(position), 99)
    pair = curve["grid"][i:i + 2]
    point, low, high = [round(a + (position - i) * (b - a), 6)
                        for a, b in zip(pair[0][depth - 1], pair[1][depth - 1])]
    if not (0 <= low <= high <= 1 and 0 <= point <= 1):
        raise ValueError("Invalid interval")
    return dict(estimate=point, low=low, high=high)


def estimate(summary, site):
    """Evaluate only a complete, ordered prefix of a supported saved ranking."""
    def unavailable(reason):
        return dict(status="unavailable", reason=reason)

    if summary.get("workflow") == "control":
        return unavailable(CONTROL)
    method = site.get("method")
    if site.get("status") not in ("completed", "fallback"):
        return unavailable(NO_RESULT)
    if (summary.get("configured_engine") != "vina" or method not in ("gnina", "consensus")
            or (site.get("status") == "fallback" and method != "gnina")):
        return unavailable(NO_METHOD)
    settings = summary.get("configured_docking_parameters") or {}
    seeds = settings.get("seeds")
    if not isinstance(seeds, (list, tuple)) or len(seeds) != 1 or settings.get("conformers_per_state") != 1:
        return unavailable("Calibration covers one seed and one starting conformer.")
    if summary.get("cluster_rmsd_angstrom") != 1.5:
        return unavailable("Calibration requires 1.5 Å clustering.")
    if method == "consensus" and (type(site.get("eligible_boltz_poses")) is not int
                                  or not 1 <= site["eligible_boltz_poses"] <= 3):
        return unavailable("No eligible Boltz-2 pose was recorded.")
    regions = [r for r in summary.get("selected_docking_regions") or []
               if str(r.get("site_number")) == str(site.get("site"))]
    condition = _condition(summary, regions[0]) if len(regions) == 1 else None
    if condition is None:
        return unavailable(NO_SITE)
    poses = (site.get("representatives") or [])[:3]
    if not poses:
        return unavailable(NO_RESULT)
    for index, pose in enumerate(poses, 1):
        if not isinstance(pose, dict):
            return unavailable(NO_RESULT)
        score = pose.get("cnnscore")
        if (pose.get("rank") != index or type(score) not in (int, float)
                or not 0 <= score <= 1 or not math.isfinite(score)
                or not pose.get("pose") or not pose.get("cluster")
                or (pose.get("source") != "vina" and not (
                    method == "consensus" and index == 1 and pose.get("source") == "boltz2"))
                or (index > 1 and score > poses[index - 2]["cnnscore"])):
            return unavailable(NO_RESULT)
    if any(len({str(p[key]) for p in poses}) != len(poses) for key in ("pose", "cluster")):
        return unavailable(NO_RESULT)
    lead, depth = poses[0], len(poses)
    source, score = lead["source"], lead["cnnscore"]
    try:
        model = _model()
        panel = model[condition][method]
        curve = panel["curves"][source]
        lower, upper = curve["domain"]
        if not lower <= score <= upper:
            return unavailable("Lead score outside the calibration range.")
        first = _interpolate(curve, score, 1)
        any_pose = _interpolate(curve, score, depth)
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        return unavailable("Pose calibration data unavailable.")
    return dict(status="estimated", version=VERSION, data_sha256=model["data_sha256"],
                condition=condition, method=method, pairs=panel["pairs"], families=panel["families"],
                region=region_display_label(regions[0]), source=source, score=score,
                poses=[p["pose"] for p in poses], depth=depth, first=first, any=any_pose)


def _retained_match(study, site):
    """Do not put a new confidence interval on a stale or changed result."""
    from .gnina import read_ranking
    from .boltz_consensus import read_consensus
    cid = site.get("compound_id")
    if not cid or Path(cid).name != cid or cid in (".", ".."):
        return False
    compound = Path(study) / "compounds" / cid
    try:
        number = int(site["site"])
        analysis = compound / "pose_analysis"
        if not analysis.is_dir():
            analysis = compound / f"site_{number}" / "pose_analysis"
        manifest = json.loads((analysis / "clustering_manifest.json").read_text())
        if (manifest.get("engine") != "vina" or manifest.get("cluster_rmsd_angstrom") != 1.5
                or manifest.get("chemical_state_count", 1) != 1):
            return False
        scored, error = read_ranking(analysis)
        if error or not scored:
            return False
        if site["method"] == "consensus":
            receipt, error = read_consensus(analysis)
            if error or not receipt or len(receipt["candidates"]) != site["eligible_boltz_poses"]:
                return False
            ranked = receipt["clusters"]
        else:
            ranked = sorted(scored.values(), key=lambda r: r["rank"])
        prefix = site["representatives"][:3]
        return len(ranked) >= len(prefix) and all(
            (r["rank"], r["pose_id"], r["cluster_id"], r["cnnscore"], r.get("method", "vina")) ==
            (p["rank"], p["pose"], p["cluster"], p["cnnscore"], p["source"])
            for r, p in zip(ranked, prefix))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False


def report_rows(summary, study=None):
    """Also project old retained summaries when exporting without a new run."""
    rows = []
    for site in summary.get("site_pose_rankings") or []:
        result = estimate(summary, site)
        if result["status"] == "estimated" and study and not _retained_match(study, site):
            result = dict(status="unavailable", reason=NO_RESULT)
        rows.append(dict(result, compound=site.get("compound", site.get("compound_id", "")),
                         site=site.get("site")))
    return rows


def panels_for(rows):
    return sorted({(r["condition"], r["method"], r["pairs"], r["families"])
                     for r in rows if r["status"] == "estimated"})


def benchmark_text(rows):
    return describe_panels(panels_for(rows))

def calibration_references(panels):
    if not panels:
        return ()
    links = [GNINA]
    if any(method == "consensus" for _, method, _, _ in panels):
        links.append(BOLTZ)
    if any(site == "supplied" for site, _, _, _ in panels):
        links.append(POSEX)
    if any(site == "predicted" for site, _, _, _ in panels):
        links.append(("RCSB PDB · experimental reference structures", "https://www.rcsb.org/"))
    return tuple(links)


def describe_panels(panels):
    if not panels:
        return ""
    cohorts = " ".join(
        f"{POSE_RANKING_LABELS[method]} ({CONDITIONS[condition]}) used {pairs} eligible pairs from {families} protein families."
        for condition, method, pairs, families in panels)
    return ("A match requires a physically valid pose within 2 Å heavy-atom RMSD of experiment. "
            "The shortlist succeeds if any listed pose matches. " + LIMIT + " "
            "Docking Universal fit these preliminary estimates to its cross-docking benchmarks "
            "using the leading GNINA score and pose source. "
            + cohorts + " The 95% intervals show how estimates varied across 2,000 refits "
            "resampling protein families. Accuracy may differ on new targets.")


def format_band(band):
    return f"{band['estimate']:.0%} ({band['low']:.0%}–{band['high']:.0%})"


def calibration_basis(row):
    source = "Boltz-2" if row["source"] == "boltz2" else "Vina"
    return (f"{source} lead · GNINA CNNscore {row['score']:.3f}\n"
            f"{POSE_RANKING_LABELS[row['method']]} · {CONDITIONS[row['condition']]}")


def endpoint_description(row, endpoint):
    """Identify the precise endpoint and retained poses behind a displayed estimate."""
    if endpoint == "first":
        label = "First pose"
        poses = f"Pose {row['poses'][0]}"
    else:
        label = f"Any of top {row['depth']}"
        poses = "Poses " + ", ".join(map(str, row["poses"])) + " in rank order"
    return (f"{row['region']} · {label} {format_band(row[endpoint])}. {poses}. "
            + calibration_basis(row).replace("\n", ". ") + ".")


def calibration_samples(result):
    """Project the fitted bands used for an estimate over the observed score range."""
    model = _model()
    curve = model[result["condition"]][result["method"]]["curves"][result["source"]]
    low, high = curve["domain"]
    scores = [low, *(i / 100 for i in range(1, 100) if low < i / 100 < high), high]
    return [(depth, [(score, _interpolate(curve, score, depth)) for score in scores])
            for depth in sorted({1, result["depth"]})]


def by_leading_pose(rows):
    return {(row['analysis'], str(row['poses'][0])): row for row in rows if row['status'] == 'estimated'}


def confidence_fields(row=None):
    """Flatten the calibrated endpoints for the leading cluster representative."""
    row = row or {}
    top_three = row.get('depth') == 3
    fields = dict(
        pose_confidence_calibration=row.get('version'),
        pose_confidence_ranking_method=row.get('method'),
        pose_confidence_given_binder=True if row else None,
        pose_match_rmsd_threshold_angstrom=2.0 if row else None,
        calibrated_top3_pose_ids=', '.join(map(str, row['poses'])) if top_three else None,
        pose_confidence_context=calibration_basis(row).replace("\n", ". ") if row else None,
    )
    for endpoint, band in (('first_pose', row.get('first', {})),
                           ('any_top3', row['any'] if top_three else {})):
        fields[f'{endpoint}_match_probability'] = band.get('estimate')
        for bound in ('low', 'high'):
            fields[f'{endpoint}_match_ci95_{bound}'] = band.get(bound)
    return fields


def columns(row):
    """Never display a second chance for a single available pose."""
    if row["status"] != "estimated":
        return [row["compound"], f"Site {row['site']}", "—", row["reason"], "—"]
    return [row["compound"], row["region"], ", ".join(map(str, row["poses"])),
            format_band(row["first"]), format_band(row["any"]) if row["depth"] > 1 else "—"]


HEADERS = ["Ligand", "Site", "Pose IDs in rank order", "First pose (95% CI)", "Any listed (95% CI)"]


def review_rows(compound, clusters):
    """Join a saved screen to the verified ranking actually visible in review."""
    if not compound or not clusters:
        return []
    compound = Path(compound)
    try:
        summary = json.loads((compound.parent.parent / "study_manifest.json").read_text())
        screen = json.loads((compound / "screen_manifest.json").read_text())
        sites = screen.get("site_pose_rankings") or []
        labels = {str(box['site_number']): box.get('display_label') for box in screen.get('boxes') or ()}
        results = []
        for site in sites:
            prefix = (site.get("representatives") or [])[:3]
            folder = compound if screen.get("docking_site_count") == 1 else compound / f"site_{site['site']}"
            visible = [r for r in clusters if Path(r["analysis"]) == folder / "pose_analysis"]
            if not visible:
                continue
            match = len(visible) >= len(prefix) and all(
                r.get("gnina_rank") == p["rank"] and str(r["cluster_id"]) == str(p["cluster"])
                and r.get("gnina_pose_id") == p["pose"] and r.get("gnina_score") == p["cnnscore"]
                and r.get("pose_source", "vina") == p["source"]
                and bool(r.get("combined_ranking")) == (site["method"] == "consensus")
                for r, p in zip(visible, prefix))
            value = estimate(summary, site)
            if value["status"] == "estimated":
                manifest = json.loads((folder / "pose_analysis" / "clustering_manifest.json").read_text())
                match = (match and manifest.get("engine") == "vina"
                         and manifest.get("cluster_rmsd_angstrom") == 1.5
                         and manifest.get("chemical_state_count", 1) == 1)
            if value["status"] == "estimated" and not match:
                value = dict(status="unavailable", reason=NO_RESULT)
            if value["status"] != "estimated" and labels.get(str(site['site'])):
                value['region'] = labels[str(site['site'])]
            results.append(dict(value, site=site["site"], analysis=str(folder / 'pose_analysis')))
        return results or [dict(status="unavailable", reason=NO_RANKING)]
    except (OSError, TypeError, ValueError, KeyError, AttributeError):
        return [dict(status="unavailable", reason=NO_RESULT)]
