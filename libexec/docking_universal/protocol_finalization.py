"""Validated inputs and deterministic records for protocol finalization."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .state import StudyState


@dataclass(frozen=True)
class FinalizationOutputs:
    protocol: Path
    report: Path
    bundle: Path
    sha256: Mapping[str, str]


@dataclass(frozen=True)
class ProtocolRecordInputs:
    protocol_type: str
    target: str
    site_anchor: str
    evidence_basis: str
    created_utc: str
    engine: str
    software: Mapping[str, Any]
    region_definition: str
    fpocket_selection: str | None
    pocket_evidence: Mapping[str, Any]
    selected_residues: Sequence[str]
    engine_selection: Mapping[str, Any]
    parameters: Mapping[str, Any]
    receptor_pdbqt: Path
    receptor_pdb: Path
    regions: Sequence[Mapping[str, Any]]
    selectable_boxes: Sequence[Mapping[str, Any]]
    docking_box: Mapping[str, Any]
    receptor_preparation: Mapping[str, Any]
    receptor_preparation_summary: str
    cavity_score_threshold_used: float | None
    pocket_review_scene: str | None
    bundle_file_name: str
    pocket_detection: Mapping[str, Any] | None = None
    receptor_state_sensitivity: Mapping[str, Any] | None = None
    target_identity: Mapping[str, Any] | None = None


def build_protocol_record(inputs: ProtocolRecordInputs) -> dict[str, Any]:
    """Build the stable-v1 protocol mapping shared by CLI and GUI clients."""
    if not inputs.regions:
        raise ValueError("A protocol record requires at least one approved docking region")
    from .services.receptor_charge_policy import require_compatible_engine
    charge_warning = require_compatible_engine(inputs.receptor_pdbqt, inputs.engine)
    for variant in ((inputs.receptor_state_sensitivity or {}).get('variants') or {}).values():
        if variant.get('receptor_pdbqt'):
            variant_warning = require_compatible_engine(variant['receptor_pdbqt'], inputs.engine)
            charge_warning = charge_warning or variant_warning
    first = inputs.regions[0]
    from .pocket_metadata import annotate_regions
    detector = (inputs.pocket_detection or {}).get('engine')
    regions = annotate_regions(inputs.regions,detector=detector)
    record = {
        "schema_name": "docking-universal-protocol",
        "schema_version": 1,
        "schema_status": "stable_v1",
        "protocol_type": inputs.protocol_type,
        "target": inputs.target,
        "site_anchor": inputs.site_anchor,
        "evidence_basis": inputs.evidence_basis,
        "screening_authority": "user-confirmed-exploratory-use",
        "created_utc": inputs.created_utc,
        "control_status": "not_performed",
        "unknown_docking_allowed": False,
        "exploratory_screening_allowed": True,
        "engine": inputs.engine,
        "software": dict(inputs.software),
        "region_definition": inputs.region_definition,
        "fpocket_selection": inputs.fpocket_selection,
        "pdb_pocket_evidence": dict(inputs.pocket_evidence),
        "selected_residues": list(inputs.selected_residues),
        "engine_selection": dict(inputs.engine_selection),
        "parameters": dict(inputs.parameters),
        "locked_inputs": {
            "receptor": str(inputs.receptor_pdbqt),
            "receptor_sha256": sha256(inputs.receptor_pdbqt),
            "receptor_pdb": str(inputs.receptor_pdb),
            "box": str(first["box"]),
            "box_sha256": first["box_sha256"],
            "boxes": regions,
        },
        "docking_regions": regions,
        "selectable_docking_boxes": annotate_regions(inputs.selectable_boxes,detector=detector),
        "docking_box": dict(inputs.docking_box),
        "receptor_preparation": dict(inputs.receptor_preparation),
        "receptor_preparation_summary": inputs.receptor_preparation_summary,
        "cavity_score_threshold_used": inputs.cavity_score_threshold_used,
        "pocket_review_scene": inputs.pocket_review_scene,
        "bundle_file_name": inputs.bundle_file_name,
        "scientific_scope": {
            "purpose": "reusable exploratory site definition",
            "does_not_establish": [
                "pose-recovery validation", "binding affinity accuracy", "biological activity",
            ],
        },
    }
    if charge_warning:
        record['receptor_preparation']['charge_warning'] = charge_warning
        record['receptor_preparation_summary'] += ' ' + charge_warning
    if inputs.pocket_detection:
        record["pocket_detection"] = dict(inputs.pocket_detection)
    if inputs.receptor_state_sensitivity:
        record["receptor_state_sensitivity"] = dict(inputs.receptor_state_sensitivity)
    if inputs.target_identity:
        record["target_identity"] = dict(inputs.target_identity)
    if inputs.engine == 'adgpu':
        from .ad4_gpu import grid_geometry, PINNED_ENGINE_SHA256, read_settings
        read_settings(record['parameters'])
        regions=[]
        for region in record['locked_inputs']['boxes']:
            region=dict(region)
            region['ad4_grid']=grid_geometry(region['geometry'])
            regions.append(region)
        record['locked_inputs']['boxes']=regions
        record['docking_regions']=regions
        record['engine_implementation']={'sha256':PINNED_ENGINE_SHA256,'profile':'patched v1.6 Apple OpenCL 128-work-item',
                                         'experimental':True,'scoring_function':'AD4'}
    return record


def build_site_guided_report_manifest(
    protocol: Mapping[str, Any],
    source_structure: Path | str,
    docking_universal_version: str,
    scientific_software: Mapping[str, Any],
) -> dict[str, Any]:
    """Build the existing report manifest without changing report content."""
    return {
        "schema_name": "docking-universal-study",
        "schema_version": 1,
        "workflow": "exploratory",
        "study_name": (
            f"{protocol['target']}_{protocol['protocol_type']}_{protocol['engine']}_"
            f"{str(protocol['created_utc'])[:10]}"
        ),
        "study_status": "EXPLORATORY_NO_CONTROL",
        "completion_status": "COMPLETED",
        "created_utc": protocol["created_utc"],
        "target": protocol["target"],
        "target_source": str(source_structure),
        "target_identity": dict(protocol.get("target_identity") or {}),
        "compound_count": 0,
        "cavity_score_threshold_used": protocol.get("cavity_score_threshold_used"),
        "protocol_type": protocol["protocol_type"],
        "protocol_validation_status": (
            "Exploratory selected-site protocol; a separate control concerns only "
            + str(protocol['related_site_control']['tested_box_label'])
            + ". Untested sites/states are not control-validated."
            if protocol.get('related_site_control') else
            "Site-guided exploratory protocol; not evaluated by bound-ligand control"
        ),
        "related_site_control": dict(protocol.get('related_site_control') or {}),
        "region_definition": protocol["region_definition"],
        "fpocket_selection": protocol.get("fpocket_selection"),
        "pdb_pocket_evidence": protocol["pdb_pocket_evidence"],
        "engine_selection": protocol["engine_selection"],
        "configured_engine": protocol["engine"],
        "configured_engine_version": "recorded when screening runs",
        "bundle_file_name": protocol["bundle_file_name"],
        "configured_docking_parameters": protocol["parameters"],
        "configured_locked_inputs": protocol["locked_inputs"],
        "selected_docking_regions": protocol["docking_regions"],
        "selectable_docking_boxes": protocol["selectable_docking_boxes"],
        "docking_universal_version": docking_universal_version,
        "scientific_software": dict(scientific_software),
        "compounds": [],
    }


def write_protocol_record(path: Path | str, protocol: Mapping[str, Any]) -> Path:
    """Atomically write the stable protocol record used by reports and bundles."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w") as handle:
            json.dump(protocol, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    return destination


def publish_final_outputs(
    protocol_path: Path | str,
    protocol: Mapping[str, Any],
    report_path: Path | str,
    bundle_path: Path | str,
    bundle_root: Path | str,
    bundle_writer: Callable[[Path, Path, Path], Path],
) -> FinalizationOutputs:
    """Publish and verify the three required final protocol artifacts."""
    protocol_file = write_protocol_record(protocol_path, protocol)
    report_file = Path(report_path)
    if not report_file.is_file():
        raise FileNotFoundError(f"Final protocol report was not created: {report_file}")
    bundle_file = Path(bundle_writer(protocol_file, Path(bundle_root), Path(bundle_path)))
    if not bundle_file.is_file():
        raise FileNotFoundError(f"Final protocol bundle was not created: {bundle_file}")
    return FinalizationOutputs(
        protocol_file.resolve(), report_file.resolve(), bundle_file.resolve(),
        {
            "protocol": sha256(protocol_file),
            "report": sha256(report_file),
            "bundle": sha256(bundle_file),
        },
    )

def sha256(path: Path | str) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _box_values(path: Path) -> dict[str, str]:
    values = {}
    for line in path.read_text(errors="replace").splitlines():
        if "=" in line:
            key, value = (item.strip() for item in line.split("=", 1))
            values[key] = value
    return values


@dataclass(frozen=True)
class FinalizationSettings:
    engine: str = "vina"
    ph: float = 7.4
    conformers: int = 3
    seed_count: int = 5
    base_seed: int = 20260808
    exhaustiveness: int = 16
    num_modes: int = 15
    energy_range: float = 8.0
    ad4_runs: int = 20
    ad4_heuristic_cap: int = 12_000_000

    def validate(self) -> None:
        if self.engine not in {"vina", "qvinaw", "adgpu", "gnina"}:
            raise ValueError("Protocol engine must be vina, qvinaw, adgpu or gnina")
        if self.engine == 'adgpu':
            from .ad4_gpu import Ad4Settings
            Ad4Settings(lga_runs=self.ad4_runs,heuristic_cap=self.ad4_heuristic_cap).validate()
        if not all(math.isfinite(value) for value in (self.ph, self.energy_range)):
            raise ValueError("Protocol numeric settings must be finite")
        if not 0 < self.ph <= 14:
            raise ValueError("Protocol pH must be greater than zero and at most 14")
        if min(self.conformers, self.seed_count, self.exhaustiveness, self.num_modes) < 1:
            raise ValueError("Conformers, seeds, exhaustiveness, and modes must be positive")
        if self.energy_range <= 0:
            raise ValueError("Energy range must be positive")

    def protocol_parameters(self) -> dict[str, Any]:
        self.validate()
        parameters = {
            "ph": self.ph,
            "conformers_per_state": self.conformers,
            "ensemble_seed": self.base_seed,
            "forcefield": "mmff94",
            "rmsd_prune_angstrom": 0.75,
            "tautomers_enumerated": True,
            "charge_model": "gasteiger",
            "macrocycle_treatment": (
                "flexible_meeko" if self.engine == "vina" else "rigid_conformer_ensemble"
            ),
            "exhaustiveness": self.exhaustiveness,
            "num_modes": self.num_modes,
            "energy_range_kcal_per_mol": self.energy_range,
            "seeds": [self.base_seed + index for index in range(self.seed_count)],
        }
        if self.engine == 'adgpu':
            from .ad4_gpu import Ad4Settings
            for key in ('exhaustiveness','num_modes','energy_range_kcal_per_mol'):parameters.pop(key)
            parameters['macrocycle_treatment']='unsupported_experimental_ad4'
            parameters['ad4']=Ad4Settings(lga_runs=self.ad4_runs,heuristic_cap=self.ad4_heuristic_cap).to_dict()
        return parameters


def selected_region_records(
    selected_boxes: Sequence[Path | str],
    candidates: Sequence[Mapping[str, Any]],
    *,
    automatic: bool = False,
    fallback_origin: str = "fpocket-or-user-selection",
) -> list[dict[str, Any]]:
    """Create ordered locked-region records from already selected box files."""
    labels = {
        str(Path(candidate["path"]).resolve()): str(candidate["label"])
        for candidate in candidates
    }
    sources = {str(Path(candidate["path"]).resolve()): candidate.get("site_source")
               for candidate in candidates if candidate.get("site_source")}
    records = []
    for index, value in enumerate(selected_boxes, 1):
        path = Path(value).resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Approved docking box does not exist: {path}")
        known = str(path) in labels
        records.append({
            "site_number": index,
            "box_label": labels.get(str(path), f"Site {index}"),
            "box": str(path),
            "box_sha256": sha256(path),
            "box_name": path.name,
            "geometry": {
                key: _box_values(path).get(key, "not recorded")
                for key in ("center_x", "center_y", "center_z", "size_x", "size_y", "size_z")
            },
            "definition_origin": (
                "automatic top-ranked fpocket selection" if automatic and known
                else "user-selected labeled candidate" if known
                else fallback_origin
            ),
        })
        if str(path) in sources:
            records[-1]["site_source"] = sources[str(path)]
    if not records:
        raise ValueError("Protocol finalization requires at least one approved docking region")
    return records


@dataclass(frozen=True)
class ProtocolFinalizationRequest:
    study_id: str
    target: str
    preparation_root: Path
    source_structure: Path
    receptor_pdb: Path
    receptor_pdbqt: Path
    regions: tuple[Mapping[str, Any], ...]
    settings: FinalizationSettings
    approval_id: str
    evidence_revision: int
    output_directory: Path
    exploratory_use_approved: bool
    source_structure_sha256: str | None = None
    receptor_pdb_sha256: str | None = None
    receptor_pdbqt_sha256: str | None = None

    def validate(self) -> None:
        self.settings.validate()
        if not self.approval_id or self.evidence_revision < 1:
            raise ValueError("Finalization requires a persisted approval and evidence revision")
        if not self.exploratory_use_approved:
            raise ValueError("Reusable exploratory protocol creation requires explicit approval")
        if not self.preparation_root.is_dir():
            raise FileNotFoundError(f"Preparation root does not exist: {self.preparation_root}")
        retained_inputs = (
            (self.source_structure, self.source_structure_sha256),
            (self.receptor_pdb, self.receptor_pdb_sha256),
            (self.receptor_pdbqt, self.receptor_pdbqt_sha256),
        )
        for path, expected_sha256 in retained_inputs:
            if not path.is_file():
                raise FileNotFoundError(f"Required finalization input does not exist: {path}")
            if expected_sha256 and sha256(path) != expected_sha256:
                raise ValueError(f"Approved finalization input changed or is missing: {path}")
        if not self.regions:
            raise ValueError("Finalization requires at least one approved region")
        for region in self.regions:
            path = Path(str(region.get("box", "")))
            if not path.is_file() or sha256(path) != region.get("box_sha256"):
                raise ValueError(f"Approved docking region changed or is missing: {path}")
            geometry = region.get("geometry") or {}
            try:
                centers = [float(geometry[f"center_{axis}"]) for axis in "xyz"]
                sizes = [float(geometry[f"size_{axis}"]) for axis in "xyz"]
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"Approved docking region has incomplete geometry: {path}") from exc
            if not all(math.isfinite(value) for value in centers + sizes) or min(sizes) <= 0:
                raise ValueError(f"Approved docking region has invalid geometry: {path}")


def approved_regions_from_study(state: StudyState):
    """Resolve hash-verified region approval without granting docking authority."""
    if any(item.kind == "select_pockets" for item in state.pending_decisions):
        raise ValueError("Docking-site review must be approved before continuing")
    decisions = {decision.id: decision for decision in state.decisions}
    approval = next((
        item for item in reversed(state.approvals)
        if decisions.get(item.decision_id) and decisions[item.decision_id].kind == "select_pockets"
    ), None)
    if approval is None:
        raise ValueError("Protocol finalization requires an approved pocket decision")
    if set(approval.selections) != set(state.selected_pocket_ids):
        raise ValueError("Selected regions differ from the persisted scientific approval")
    artifacts = {artifact.id: artifact for artifact in state.artifacts}
    candidates = {item["id"]: item for item in state.workflow_data.get("pocket_candidates", [])}
    selected = []
    labels = []
    for candidate_id in state.selected_pocket_ids:
        candidate = candidates.get(candidate_id)
        if not candidate or candidate.get("box_artifact_id") not in artifacts:
            raise ValueError(f"Approved pocket has no registered docking box: {candidate_id}")
        artifact = artifacts[candidate["box_artifact_id"]]
        selected.append(Path(artifact.path))
        labels.append({"label": candidate.get("label", candidate_id), "path": artifact.path,
                       "site_source": (candidate.get("evidence") or {}).get("source")})
    regions = selected_region_records(selected, labels)
    approved_hashes = {
        item.get("id"): item.get("sha256") for item in approval.evidence.get("artifacts", [])
    }
    for candidate_id, region in zip(state.selected_pocket_ids, regions):
        artifact_id = candidates[candidate_id]["box_artifact_id"]
        if approved_hashes.get(artifact_id) != region["box_sha256"]:
            raise ValueError(f"Approved evidence hash is missing or changed for {candidate_id}")
        group = (candidates[candidate_id].get('evidence') or {}).get('site_group')
        if group:
            approved_group = next((g for g in approval.evidence.get('site_groups', [])
                                   if g.get('representative_id') == candidate_id), None)
            if approved_group != group:
                raise ValueError('Grouped site differs from its explicit approval')
            # Inline source geometries and digests remain portable even when
            # the original workspace paths are unavailable on another machine.
            region['site_group'] = copy.deepcopy(group)
        from .services.preparation_site_issues import candidate_with_model_change_review
        reviewed = candidate_with_model_change_review(state, candidates[candidate_id])
        impact = reviewed.get('evidence', {}).get('receptor_model_review')
        if impact:
            if impact.get('status') == 'model_change_evidence_unverified':
                raise ValueError('Receptor-change box-impact evidence could not be verified: ' + impact['warning'])
            # Keep the exact per-box warning in the portable region record,
            # alongside the source/model history and verified box digest.
            region['receptor_model_review'] = impact
    return regions, approval


def request_from_study(
    state: StudyState,
    settings: FinalizationSettings,
    output_directory: Path | str,
    *,
    exploratory_use_approved: bool,
) -> ProtocolFinalizationRequest:
    """Build a finalization request only from persisted approved study state."""
    if ((state.workflow_data.get('study_setup') or {}).get('explore_sites_first')
            and state.workflow_data.get('receptor_parameterization_status') != 'completed'):
        raise ValueError('Docking regions are reviewable, but the receptor is not parameterized for docking')
    regions, approval = approved_regions_from_study(state)

    def artifact_record(kind: str):
        record = next((item for item in state.artifacts if item.kind == kind), None)
        if record is None:
            raise ValueError(f"Study has no registered {kind} artifact")
        path = Path(record.path)
        if not path.is_file() or (record.sha256 and sha256(path) != record.sha256):
            raise ValueError(f"Registered {kind} artifact changed or is missing")
        return record

    source_record = artifact_record("source_receptor_structure")
    receptor_pdb_record = artifact_record("prepared_receptor_structure")
    receptor_pdbqt_record = artifact_record("prepared_receptor")
    if any(a.kind == 'receptor_model_history' for a in state.artifacts):
        history_artifact = artifact_record('receptor_model_history')
        from .services.receptor_model_history import validate_history
        history = validate_history(json.loads(Path(history_artifact.path).read_text()), receptor_pdbqt_record.sha256)
        if history.get('review_record_sha256'):
            review = next((a for a in state.artifacts if a.kind == 'reviewed_receptor_model'
                           and a.sha256 == history['review_record_sha256']), None)
            if not review or not Path(review.path).is_file() or sha256(review.path) != review.sha256:
                raise ValueError('Reviewed receptor-change approval is missing or changed')

    preparation_root = state.workflow_data.get("preparation_root")
    if not preparation_root:
        raise ValueError("Study has no registered preparation root")
    request = ProtocolFinalizationRequest(
        study_id=state.study_id,
        target=Path(receptor_pdb_record.path).stem,
        preparation_root=Path(str(preparation_root)),
        source_structure=Path(source_record.path),
        receptor_pdb=Path(receptor_pdb_record.path),
        receptor_pdbqt=Path(receptor_pdbqt_record.path),
        regions=tuple(regions), settings=settings, approval_id=approval.id,
        evidence_revision=int(approval.evidence.get("study_revision", 0)),
        output_directory=Path(output_directory),
        exploratory_use_approved=exploratory_use_approved,
        source_structure_sha256=source_record.sha256,
        receptor_pdb_sha256=receptor_pdb_record.sha256,
        receptor_pdbqt_sha256=receptor_pdbqt_record.sha256,
    )
    request.validate()
    return request
