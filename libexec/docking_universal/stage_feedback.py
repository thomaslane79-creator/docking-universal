"""Observable, GUI-ready milestones for supervised scientific stages.

These probes inspect produced artifacts, never infer scientific success from log text.
The job's terminal status remains authoritative.
"""

from __future__ import annotations

from math import isfinite
from pathlib import Path
from typing import Optional
from .screening_progress import read_screening_progress


Feedback = tuple[str, str, Optional[int], Optional[int]]


def _ready(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def preparation_feedback(root: Path, receptor_pdb: Path, receptor_pdbqt: Path) -> Feedback:
    if any(_ready(path) for path in (root / "preliminary-pocket-review.pdf", *root.glob("*.pdf"))):
        return "report", "Preliminary pocket report is ready; finishing preparation…", 4, 4
    if any(root.glob("cavity/*pocket*.conf")):
        return "pockets", "Docking regions detected; preparing the evidence report…", 3, 4
    if _ready(receptor_pdbqt):
        return "receptor", "Receptor prepared; detecting docking regions…", 2, 4
    if _ready(receptor_pdb):
        return "coordinates", "Receptor coordinates processed; preparing docking atoms…", 1, 4
    return "input", "Reading and validating the receptor structure…", 0, 4


def finalization_feedback(protocol: Path, report: Path, bundle: Path) -> Feedback:
    if _ready(bundle):
        return "bundle", "Portable protocol bundle written; verifying final outputs…", 3, 3
    if _ready(report):
        return "report", "Final report generated; packaging the protocol bundle…", 2, 3
    if _ready(protocol):
        return "protocol", "Approved protocol recorded; generating report figures…", 1, 3
    return "setup", "Building the protocol from approved preparation and regions…", 0, 3


def _docking_output_count(directories) -> int:
    return sum(_ready(path) for directory in directories for path in directory.glob("*.pdbqt"))


def screening_feedback(output: Path, total_docking_jobs: int) -> Feedback:
    # These are advisory worker milestones, never a successful terminal status.
    record = read_screening_progress(output)
    completed = _docking_output_count(
        directory for pattern in ("compounds/*/seed_*/docking", "compounds/*/site_*/seed_*/docking")
        for directory in output.glob(pattern)
    )
    if record:
        phase = record['phase']
        message = record['message'][:600]
        if phase == 'compound':
            identifier = record.get('compound_id')
            # Never follow an arbitrary worker-supplied path outside this run.
            if (isinstance(identifier, str) and identifier not in ('', '.', '..')
                    and Path(identifier).name == identifier
                    and (output / 'compounds' / identifier).resolve().parent == (output / 'compounds').resolve()):
                child = read_screening_progress(output / 'compounds' / identifier)
                phase = child.get('phase', 'ligands')
                message = child.get('message', message)[:600]
            name = ' '.join(str(record.get('compound_name', identifier or 'compound')).split())[:120]
            message = (f"Compound {record.get('compound_index', '?')}/{record.get('compound_total', '?')}: "
                       f"{name} — {message}")
        failures = record.get('failed_compounds', 0)
        if isinstance(failures, int) and failures > 0:
            message += f' {failures} earlier compound(s) failed; retained successes continue.'
        if completed or phase == 'docking':
            message += f' Docking output files written: {completed} (initial plan: {total_docking_jobs}).'
        # State enumeration can change the actual job count. Do not turn the
        # initial estimate or a finished per-compound phase into 100% completion.
        if phase == 'docking' and 0 <= completed < total_docking_jobs:
            return phase, message, completed, total_docking_jobs
        return phase, message, None, None
    reports = output / "report"
    if any(_ready(path) for path in reports.glob("*.pdf")):
        return "report", "Screening report written; registering results…", None, None
    if total_docking_jobs > 0 and completed >= total_docking_jobs:
        return "analysis", "Docking outputs reached the initial plan; additional states or analysis/reporting may still be running…", None, None
    if completed:
        return "docking", f"Docking outputs ready: {completed}/{total_docking_jobs}", completed, total_docking_jobs
    return "ligands", "Preparing ligand conformers and starting docking…", 0, total_docking_jobs


def control_feedback(output: Path) -> Feedback:
    if any(_ready(path) for path in output.glob("*.duprotocol")):
        return "bundle", "Control protocol bundle detected; verifying the final result…", 3, 3
    if _ready(output / "study_manifest.json"):
        return "assessment", "Control docking complete; checking pose recovery and report…", 2, 3
    if any(output.glob("control/**/protocol.json")):
        return "redocking", "Known-ligand redocking complete; evaluating pose recovery…", 1, 3
    docking = list(output.glob("control/04_redocking/*/*/seed_*/docking"))
    written = _docking_output_count(docking)
    if written or any(_ready(directory / marker) for directory in docking
                      for marker in ("run_manifest.tsv", "batch_request.json")):
        # File counts show activity, not valid poses or an approved control.
        # Chemical-state enumeration can enlarge the initial docking plan.
        return ('redocking', f'Known-ligand redocking in progress; {written} output files written. '
                'Pose recovery is not yet assessed.', None, None)
    if _ready(output.parent / 'reviewed_control_inputs.json'):
        return 'preparation', 'Reusing the reviewed receptor and box; preparing the control ligand…', 0, 3
    return "preparation", "Preparing the known complex and starting control redocking…", 0, 3


def control_result_summary(workflow_data: dict) -> str:
    """Describe granted authority from the actual outcome, including old studies."""
    status = workflow_data.get('latest_control_status')
    if status == 'not_approved':
        return ('Control not approved. No validated protocol was created. '
                'Review the control results, or explicitly approve exploratory reuse.')
    if status in {'failed', 'cancelled', 'interrupted'}:
        return (f'Control {status}; no control approval was granted. '
                'Review retained diagnostics before a new attempt. Exploratory reuse requires explicit approval.')
    return str((workflow_data.get('control_site_review') or {}).get('scope_warning') or '')


def validated_control_scope(workflow_data: dict) -> bool:
    setup = workflow_data.get('study_setup') or {}
    scope = workflow_data.get('control_site_review') or {}
    return (
        setup.get('pathway') == 'control'
        and workflow_data.get('latest_control_status') == 'approved'
        and (not setup.get('site_review_first') or bool(scope.get('all_selected_sites_validated')))
    )


def control_recovery_evidence(protocol_bundle: Path) -> tuple[str, tuple]:
    """Read the summary and individual seed measurements from an approved control."""
    from .services.screening import read_protocol_record
    try:
        record = read_protocol_record(protocol_bundle)
    except (OSError, ValueError):
        return '', ()
    if record.get('control_status') != 'approved':
        return '', ()

    def measurement(value, *, nonnegative=False):
        if type(value) in (int, float) and isfinite(value) and (not nonnegative or value >= 0):
            return value
        return None

    rows = []
    for seed in record.get('seed_results') or [record]:
        ranked = seed.get('global_top_ranked_pose') or {}
        sampled = seed.get('global_best_sampled_pose') or {}
        rmsd = measurement(ranked.get('top_score_rmsd_angstrom'), nonnegative=True)
        best = measurement(sampled.get('best_rmsd_angstrom'), nonnegative=True)
        score = measurement(ranked.get('top_score_affinity_kcal_per_mol'))
        if rmsd is not None or best is not None or score is not None:
            rows.append((measurement(seed.get('seed', ranked.get('seed')), nonnegative=True), rmsd, best, score))
    measured = [row[1] for row in rows if row[1] is not None]
    if not measured:
        return '', tuple(rows)
    low, high = f'{min(measured):.2f}', f'{max(measured):.2f}'
    distance = f'was {low} Å' if low == high else f'ranged from {low} to {high} Å'
    seeds = f' across {len(measured)} seeds' if len(measured) > 1 else ''
    result = f'Top-ranked pose RMSD versus experiment {distance}{seeds}.'
    threshold = (record.get('acceptance') or {}).get('threshold_angstrom')
    if type(threshold) in (int, float) and isfinite(threshold) and threshold > 0:
        result += f' RMSD pass threshold ≤ {threshold:g} Å.'
    return result, tuple(rows)
