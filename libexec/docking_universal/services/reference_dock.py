"""Plan and record a matched, local reference-ligand docking comparison."""

from itertools import islice
import json
import math
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import xml.etree.ElementTree as ET

from docking_universal_bundle import resolve_locked_path, sha256
from docking_universal_region import parse_box_config
from ..plip_sites import select_binding_site
from ..score_guidance import GUIDES, energy_guide
from ..sdf_io import read_sdf, sdf_writer, write_pdb
from .evidence_interactions import evidence_inputs, materialize_inputs
from .pose_interactions import _set_ligand_pdb_info, _write_complex, read_pose_inventory


RECOVERY_RMSD_ANGSTROM = 2.0
TARGET_MATCHES = {"same_protein", "exact_sequence_match"}
RUNTIME_SETTINGS = ("engine", "engine_version", "exhaustiveness", "num_modes",
                    "energy_range_kcal_per_mol", "cpu")


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _verified(path, digest=None):
    actual = sha256(path)
    if digest and actual != digest:
        raise ValueError(f"Retained file has changed: {path.name}")
    return actual


def _runtime_record(site, seed):
    path = site / f"seed_{seed}" / "docking" / "run_manifest.tsv"
    if not path.is_file():
        return {}
    return dict(line.split("\t", 1) for line in path.read_text().splitlines() if "\t" in line)


def _inside(points, box):
    return bool(points) and all(
        abs(point[index] - box[f"center_{axis}"]) <= box[f"size_{axis}"] / 2 + 0.001
        for point in points for index, axis in enumerate("xyz")
    )


def _pdb_points(path):
    return [tuple(float(line[start:start + 8]) for start in (30, 38, 46))
            for line in path.read_text().splitlines()
            if line.startswith(("ATOM  ", "HETATM")) and line[76:78].strip() not in {"H", "D"}]


def _asset(root, name, artifacts):
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("The retained reference has an invalid relative path")
    path = root / relative
    if not path.is_file():  # Older bundles flattened the evidence assets.
        path = root / relative.name
    digest = artifacts.get(path.resolve())
    return {"path": str(path.resolve()), "sha256": _verified(path, digest)}


def _related_references(protocol_path, protocol, region, box, artifacts, contacts):
    from .molecule_inspection import is_supporting_component_observation

    evidence = protocol.get("pdb_pocket_evidence") or {}
    if not evidence.get("record"):
        return []
    path = resolve_locked_path(protocol_path, evidence["record"])
    _verified(path, evidence.get("record_sha256") or artifacts.get(path))
    box_name = region.get("box_name") or Path(region["box"]).name
    candidates = []
    for row in _read(path).get("evidence", []):
        if (row.get("chain_assignment_ambiguous") or not row.get("ccd_ideal_sdf")
                or is_supporting_component_observation(row)):
            continue
        if not any(item.get("box") == box_name and item.get("cavity_match") is True
                   and item.get("all_heavy_atoms_inside") is True
                   for item in row.get("pocket_relationships", [])):
            continue
        identity = row.get("source_ligand_id", "").split("/")
        if len(identity) != 4:
            continue
        try:
            aligned = _asset(path.parent, row["aligned_ligand_pdb"], artifacts)
            chemistry = _asset(path.parent, row["ccd_ideal_sdf"], artifacts)
            if (contacts is None or contacts.touches_file(aligned["path"])) and _inside(_pdb_points(Path(aligned["path"])), box):
                candidates.append({
                    "label": f"{identity[0]} · {identity[1]} {identity[2]}:{identity[3]}",
                    "identity": identity, "aligned": aligned, "chemistry": chemistry,
                    "evidence_basis": "direct pocket match",
                    "evidence_class": row.get("evidence_class"),
                    "ca_rmsd_angstrom": row.get("ca_rmsd_angstrom"),
                })
        except (OSError, ValueError, KeyError):
            continue
    return sorted(candidates, key=lambda item: (
        item["ca_rmsd_angstrom"] if item["ca_rmsd_angstrom"] is not None else math.inf,
        item["label"],
    ))


def _live_choices(state, box_digest, box, *, reference_panel=False, contacts=None):
    """Use the same retained observations shown in a matching pocket review."""
    from .molecule_inspection import is_supporting_component_observation
    from .pocket_review import candidate_with_input_ligand_evidence

    box_ids = {item.id for item in state.artifacts if item.sha256 == box_digest}
    aligned_assets = {Path(item.path).resolve(): item.sha256 for item in state.artifacts
                      if item.kind == "aligned_ligand" and item.sha256}
    choices = []
    for candidate in state.workflow_data.get("pocket_candidates", []):
        if candidate.get("box_artifact_id") not in box_ids:
            continue
        evidence = candidate_with_input_ligand_evidence(
            state, candidate, include_box_related=not reference_panel
        ).get("evidence") or {}
        local = evidence.get("input_ligand_evidence") or {}
        for observation in (local.get("observations") or []) + (local.get("additional_observations") or []):
            try:
                record = evidence_inputs(observation)
                if _inside(_pdb_points(Path(record["aligned"])), box):
                    choices.append({"label": f"Input · {observation['ligand']}", "input": record,
                                    "original_ligand": observation in (local.get("observations") or [])})
            except (OSError, ValueError):
                continue
        for observation in (evidence.get("experimental_ligand_evidence") or {}).get("observations", []):
            identity = (observation.get("source_ligand_id") or "").split("/")
            if (len(identity) != 4 or is_supporting_component_observation(observation)
                    or (reference_panel and observation.get("chain_assignment_ambiguous"))):
                continue
            aligned = Path(observation.get("aligned_ligand_pdb") or "").resolve()
            if aligned not in aligned_assets:
                continue
            entry, ligand, chain, residue = identity
            chemistry = aligned.parent.parent / "ccd" / f"{ligand}_ideal.sdf"
            try:
                if (not _inside(_pdb_points(aligned), box)
                        or (contacts is not None and not contacts.touches_file(aligned))):
                    continue
                choices.append({
                    "label": f"{entry} · {ligand} {chain}:{residue}", "identity": identity,
                    "aligned": {"path": str(aligned), "sha256": _verified(aligned, aligned_assets[aligned])},
                    "chemistry": {"path": str(chemistry), "sha256": _verified(chemistry)},
                    "evidence_basis": "retained aligned ligand inside the selected box",
                    "evidence_class": observation.get("evidence_class"),
                    "ca_rmsd_angstrom": observation.get("ca_rmsd_angstrom"),
                })
            except (OSError, ValueError):
                continue
    return choices


def make_plan(compound, analysis, pose_id, state=None, *, reference_panel=False, template_guidance=False):
    """Resolve the selected score, pocket, and exact ligand choices before launching."""
    compound, analysis = compound.resolve(), analysis.resolve()
    site = analysis.parent
    if analysis.name != "pose_analysis" or (site != compound and
            (site.parent != compound or not site.name.startswith("site_"))):
        raise ValueError("Select a retained screening pose in this compound")
    manifest = _read(compound / "screen_manifest.json")
    if not manifest.get("protocol") or not manifest.get("protocol_sha256"):
        raise ValueError("This result has no verified locked screening protocol")
    protocol_path = Path(manifest["protocol"])
    protocol_digest = _verified(protocol_path, manifest["protocol_sha256"])
    rows = manifest["boxes"]
    site_number = int(rows[0]["site_number"]) if len(rows) == 1 else int(site.name.removeprefix("site_"))
    screened_box = next((row for row in rows if int(row["site_number"]) == site_number), None)
    protocol = _read(protocol_path)
    locked = protocol["locked_inputs"]
    regions = locked.get("boxes") or [{"site_number": 1, "box": locked["box"], "box_sha256": locked["box_sha256"]}]
    region = next((row for row in regions if int(row["site_number"]) == site_number), None)
    if region is None or screened_box is None or not region.get("box_sha256"):
        raise ValueError("The selected site has no verified locked docking box")
    box_path = resolve_locked_path(protocol_path, region["box"])
    _verified(box_path, region["box_sha256"])
    _verified(Path(screened_box["box"]), region["box_sha256"])
    receptor = resolve_locked_path(protocol_path, locked["receptor_pdb"])
    receptor_digest = _verified(receptor, locked.get("receptor_pdb_sha256"))
    _verified(analysis / "receptor.pdb", receptor_digest)
    receptor_pdbqt = Path(manifest["receptor"])
    _verified(receptor_pdbqt, locked["receptor_sha256"])
    if template_guidance and manifest["engine"] != "vina":
        raise ValueError("Template-guided placement is currently available for studies docked with Vina.")
    cluster = _read(analysis / "clustering_manifest.json")
    if cluster["engine"] != manifest["engine"]:
        raise ValueError("The selected pose's engine differs from its screening manifest")
    inventory = [record for record in read_pose_inventory(analysis)
                 if record.energy_kcal_per_mol is not None and math.isfinite(record.energy_kcal_per_mol)]
    pose = next((record for record in inventory if record.pose_id == pose_id), None)
    if not reference_panel and pose is None:
        raise ValueError("Select a pose with a docking-engine score in kcal/mol")
    cluster_scores = []
    if reference_panel:
        for cluster_id in (1, 2):
            representative = min((record for record in inventory if record.cluster_id == cluster_id),
                                 key=lambda record: (record.energy_kcal_per_mol, record.pose_id), default=None)
            cluster_scores.append(representative.to_dict() if representative else {"cluster_id": cluster_id})
        if not inventory:
            raise ValueError("This site has no retained docking-engine energies")
        # The screening run retains one runtime manifest per seed.
        pose = inventory[0]
    runtime = _runtime_record(site, pose.seed)
    box = parse_box_config(box_path)
    artifacts = {
        resolve_locked_path(protocol_path, file["path"]): file["sha256"]
        for key in ("control_evidence", "protocol_evidence")
        for file in (protocol.get(key) or {}).get("artifacts", [])
    }
    from .ligand_receptor_contacts import receptor_contacts
    contacts = receptor_contacts(receptor)
    choices = _live_choices(
        state, region["box_sha256"], box, reference_panel=reference_panel or template_guidance,
        contacts=contacts if reference_panel or template_guidance else None,
    ) if state is not None else []
    try:
        choices.extend(_related_references(protocol_path, protocol, region, box, artifacts, contacts))
    except FileNotFoundError:
        pass  # A reopened older study may only retain evidence in its original workspace.
    if not template_guidance and not any(option.get("original_ligand") for option in choices):
        retained = [path for path in artifacts if path.parent.name == "00_inputs"
                    and path.suffix.lower() == ".sdf"]
        if len(retained) == 1:
            source = retained[0]
            digest = _verified(source, artifacts[source])
            # The GUI host may not have RDKit. The worker checks exact box
            # containment on the typed coordinates before running anything.
            if region.get("site_source") == "input_bound_ligand" or len(regions) == 1:
                choices.insert(0, {"label": f"Input · {source.stem.removesuffix('_experimental')}",
                                   "typed": {"path": str(source), "sha256": digest}, "original_ligand": True})
    if reference_panel:
        choices = [option for option in choices if option.get("original_ligand") or "input" in option
                   or option.get("evidence_class") in TARGET_MATCHES]
        choices.sort(key=lambda option: (not option.get("original_ligand"), "input" not in option,
                                       option.get("ca_rmsd_angstrom")
                                       if option.get("ca_rmsd_angstrom") is not None else math.inf,
                                       option["label"]))
    if template_guidance:
        if contacts is None:
            raise ValueError("The retained receptor contacts could not be verified.")
        choices = [option for option in choices if "aligned" in option or "input" in option]
    if not choices:
        raise ValueError("This site has no retained experimental ligand with verified coordinates and chemistry")
    plan = {
        "protocol": str(protocol_path), "protocol_sha256": protocol_digest,
        "site_number": site_number, "site_label": region.get("box_label") or f"Site {site_number}",
        "box": str(box_path), "box_sha256": region["box_sha256"],
        "receptor": str(receptor), "receptor_sha256": receptor_digest,
        "analysis": str(analysis), "compound": compound.name, "pose_id": pose_id,
        "score": pose.to_dict(), "pose_source_sha256": _verified(analysis / "all_poses.sdf"),
        "engine": manifest["engine"], "scoring_function": cluster.get("scoring_function") or manifest["engine"],
        "engine_version": runtime.get("engine_version"), "cpu": runtime.get("cpu"),
        "pose_ranking": manifest.get("pose_ranking", "engine"),
        "cluster_rmsd": cluster["cluster_rmsd_angstrom"],
    }
    if reference_panel:
        plan.update(mode="reference_panel", cluster_scores=cluster_scores,
                    pose_inventory_sha256=_verified(analysis / "pose_inventory.csv"),
                    screening_seeds=manifest.get("seeds"), ensemble_parameters=manifest.get("ensemble_parameters"),
                    screening_runtime={str(seed): {key: value for key, value in _runtime_record(site, seed).items()
                                                   if key in RUNTIME_SETTINGS}
                                       for seed in manifest.get("seeds") or []})
    if template_guidance:
        plan.update(mode="template_scan", receptor_pdbqt=str(receptor_pdbqt),
                    receptor_pdbqt_sha256=locked["receptor_sha256"])
    if not reference_panel:
        return plan, list({option["label"]: option for option in choices}.values())
    unique_choices = {}
    for option in choices:
        unique_choices.setdefault(option["label"], option)
    return plan, list(unique_choices.values())


def _molecule(path, position=1):
    molecule = next(islice(read_sdf(path, removeHs=False), position - 1, position), None)
    if molecule is None:
        raise ValueError("The retained pose does not have readable ligand chemistry")
    return molecule


def _write_sdf(path, molecule):
    with sdf_writer(path) as writer:
        writer.write(molecule)


def _reference(choice, output):
    if "typed" in choice:
        source = choice["typed"]
        path = Path(source["path"])
        _verified(path, source["sha256"])
        return _molecule(path)
    if "input" in choice:
        record = choice["input"]
    else:
        for key in ("aligned", "chemistry"):
            asset = choice[key]
            _verified(Path(asset["path"]), asset["sha256"])
        entry, ligand, chain, residue = choice["identity"]
        record = dict(entry=entry, ligand=ligand, chain=chain, residue=residue,
                      source=choice["aligned"]["path"], chemistry=choice["chemistry"]["path"])
    cache = materialize_inputs({**record, "cache": str(output / "typed_evidence")})
    return _molecule(cache / "ligand.sdf")


def _contact_set(scripts, directory, molecule, receptor):
    from rdkit import Chem

    directory.mkdir()
    ligand = directory / "ligand.sdf"
    _write_sdf(ligand, molecule)
    molecule = Chem.Mol(molecule)
    _set_ligand_pdb_info(molecule)
    write_pdb(molecule, directory / "ligand.pdb")
    complex_path = directory / "complex.pdb"
    _write_complex(receptor, directory / "ligand.pdb", complex_path)
    subprocess.run([sys.executable, str(scripts / "docking-universal-interactions.py"), str(complex_path),
                    "--out-dir", str(directory / "plip"), "--ligand-resname", "UNL", "--ligand-chain", "Z",
                    "--ligand-position", "1", "--typed-ligand-sdf", str(ligand), "--skip-native-visuals"], check=True)
    root = ET.parse(directory / "plip" / "report.xml").getroot()
    site = select_binding_site(root, ligand_id="UNL", chain="Z", position="1")
    return {(item.tag, item.findtext("reschain") or "", item.findtext("resnr"), item.findtext("restype"))
            for item in site.findall("interactions/*/*") if item.findtext("resnr") and item.findtext("restype")}


def _agreement(scripts, output, reference, docked, receptor):
    if any(line.startswith(("ATOM  ", "HETATM")) and line[21:27] == "Z   1 "
           for line in receptor.read_text().splitlines()):
        raise ValueError("The receptor uses the reserved PLIP ligand identity Z:1")
    expected = _contact_set(scripts, output / "experimental_contacts", reference, receptor)
    observed = _contact_set(scripts, output / "docked_contacts", docked, receptor)
    common = expected & observed
    return {"reference_count": len(expected), "docked_count": len(observed), "matched_count": len(common),
            "reference_fraction": len(common) / len(expected) if expected else None,
            "f1": 2 * len(common) / (len(expected) + len(observed)) if expected or observed else None,
            "matched": sorted(common), "missing": sorted(expected - observed), "extra": sorted(observed - expected)}


def _reference_rmsd(docked, reference):
    """Measure receptor-frame RMSD after verifying chemical and stereo identity."""
    from rdkit import Chem
    from rdkit.Chem import rdMolAlign
    from rdkit.Chem.MolStandardize import rdMolStandardize

    mobile, target = Chem.RemoveHs(docked), Chem.RemoveHs(reference)
    if Chem.MolToSmiles(mobile) != Chem.MolToSmiles(target):
        uncharger = rdMolStandardize.Uncharger()
        tautomers = rdMolStandardize.TautomerEnumerator()
        mobile, target = (tautomers.Canonicalize(uncharger.uncharge(mol)) for mol in (mobile, target))
        if Chem.MolToSmiles(mobile) != Chem.MolToSmiles(target):
            raise ValueError("Docked and experimental chemistry or stereochemistry differ")
        method = "protonation- and tautomer-normalized, symmetry-aware heavy atoms, no ligand fitting"
    else:
        method = "symmetry-aware heavy atoms, no ligand fitting"
    return rdMolAlign.CalcRMS(mobile, target, maxMatches=100000), method


def _dock_reference(request, output, scripts, reference):
    protocol, box_path, receptor = (Path(request[key]) for key in ("protocol", "box", "receptor"))
    conformer = reference.GetConformer()
    points = [tuple(conformer.GetAtomPosition(atom.GetIdx())) for atom in reference.GetAtoms() if atom.GetAtomicNum() > 1]
    if not _inside(points, parse_box_config(box_path)):
        raise ValueError("The experimental reference does not fit entirely inside this locked box")
    reference_sdf = output / "reference_experimental.sdf"
    _write_sdf(reference_sdf, reference)
    docking = output / "reference_screen"
    environment = os.environ.copy()
    if (request.get("cpu") or "").isdigit():
        environment["DOCKING_UNIVERSAL_CPU"] = request["cpu"]
    elif request.get("cpu") == "engine_default":
        environment.pop("DOCKING_UNIVERSAL_CPU", None)
    subprocess.run([
        sys.executable, str(scripts / "docking-universal-screen.py"),
        "--protocol", str(protocol), "--protocol-source-name", protocol.name,
        "--site-number", str(request["site_number"]), "--ligand", str(reference_sdf),
        "--out", str(docking), "--receptor-pdb", str(receptor), "--analysis", "summary",
        "--cluster-rmsd", str(request["cluster_rmsd"]), "--pose-ranking", request["pose_ranking"],
        "--non-interactive", "--accept-exploratory-protocol",
    ], check=True, env=environment)
    _verified(receptor, request["receptor_sha256"])
    return _read_reference_docking(request, docking)


def _read_reference_docking(request, docking):
    screening = _read(docking / "screen_manifest.json")
    if screening["protocol_sha256"] != request["protocol_sha256"] or screening["engine"] != request["engine"]:
        raise ValueError("The reference run differs from the selected screening protocol")
    for plan_key, actual_key in (("screening_seeds", "seeds"), ("ensemble_parameters", "ensemble_parameters")):
        if request.get(plan_key) is not None and screening.get(actual_key) != request[plan_key]:
            raise ValueError("The reference run differs from the selected screening settings")
    for seed in screening["seeds"]:
        expected = request.get("screening_runtime", {}).get(str(seed)) or {}
        if request.get("engine_version") and "engine_version" not in expected:
            expected = {**expected, "engine_version": request["engine_version"]}
        actual = _runtime_record(docking, seed)
        if any(actual.get(key) != value for key, value in expected.items()):
            raise ValueError(f"The docking runtime settings differ from the original run for seed {seed}. "
                             "The scores were saved in the run folder without a matched comparison.")
    analysis = docking / "pose_analysis"
    poses = sorted((pose for pose in read_pose_inventory(analysis)
                    if pose.energy_kcal_per_mol is not None and math.isfinite(pose.energy_kcal_per_mol)),
                   key=lambda pose: (pose.energy_kcal_per_mol, pose.pose_id))
    if not poses:
        raise ValueError("The reference docking produced no pose with a comparable score")
    return analysis, poses


def _verify_study_inputs(request):
    for key in ("protocol", "box", "receptor"):
        _verified(Path(request[key]), request[f"{key}_sha256"])
    analysis = Path(request["analysis"])
    _verified(analysis / "all_poses.sdf", request["pose_source_sha256"])
    if request.get("pose_inventory_sha256"):
        _verified(analysis / "pose_inventory.csv", request["pose_inventory_sha256"])
    return analysis


def run_comparison(request, output, scripts):
    """Repeat only the locked site and compare the same reference pose throughout."""
    analysis = _verify_study_inputs(request)
    current = _molecule(analysis / "all_poses.sdf", request["pose_id"])
    reference = _reference(request["reference"], output)
    reference_analysis, poses = _dock_reference(request, output, scripts, reference)
    reference_pose = poses[0]
    receptor = Path(request["receptor"])
    docked = _molecule(reference_analysis / "all_poses.sdf", reference_pose.pose_id)
    _write_sdf(output / "reference_docked.sdf", docked)
    _write_sdf(output / "screened_pose.sdf", current)

    rmsd, rmsd_method, rmsd_error = None, None, None
    try:
        rmsd, rmsd_method = _reference_rmsd(docked, reference)
    except (RuntimeError, ValueError) as exc:
        rmsd_error = f"Heavy-atom mapping unavailable: {exc}"
    contacts, contact_error = None, None
    try:
        contacts = _agreement(scripts, output, reference, docked, receptor)
    except (OSError, ValueError, ET.ParseError, subprocess.SubprocessError) as exc:
        contact_error = str(exc)

    result = {
        **request, "schema_version": 1, "experimental": True, "reference_score": reference_pose.to_dict(),
        "reference_rmsd_angstrom": rmsd, "reference_rmsd_method": rmsd_method,
        "reference_rmsd_error": rmsd_error,
        "contact_agreement": contacts, "contact_error": contact_error,
    }
    (output / "comparison.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    score_lines = [
        f"- {request['compound']}, selected pose {request['pose_id']} (cluster {request['score']['cluster_id']})"
        f" — **{request['score']['energy_kcal_per_mol']:.2f} kcal/mol**",
        f"- {request['reference']['label']}, lowest {request['scoring_function']} score"
        f" (pose {reference_pose.pose_id}, cluster {reference_pose.cluster_id})"
        f" — **{reference_pose.energy_kcal_per_mol:.2f} kcal/mol**",
    ]
    contact_text = "Unavailable"
    if contacts is not None:
        contact_text = (f"{contacts['matched_count']} of {contacts['reference_count']} experimental contacts recovered"
                        f", {contacts['docked_count']} contacts in the docked pose")
        if contacts["reference_fraction"] is not None:
            contact_text += f" ({contacts['reference_fraction']:.0%} reference contact recall)"
    rmsd_text = f"{rmsd:.2f} Å" if rmsd is not None else "Unavailable"
    (output / "comparison.md").write_text("\n".join([
        "# Reference ligand docking (experimental)", "",
        f"Pocket **{request['site_label']}**, using the retained receptor and settings from the screening run.",
        "", *score_lines, "",
        f"- Experimental reference heavy-atom RMSD in the receptor frame — **{rmsd_text}**",
        f"- PLIP interaction agreement for the reference — **{contact_text}**",
        "", "Both reference checks use the pose that supplied the reference score. PLIP compares unique"
        " residue and interaction-type pairs on the selected receptor, including hydrophobic contacts.",
        "Docking scores are model estimates and do not establish measured binding affinity.",
        "", GUIDES[energy_guide(request.get("engine"))].markdown(),
        *([f"\nRMSD method — {rmsd_method}"] if rmsd_method else []),
        *([f"\nRMSD details — {rmsd_error}"] if rmsd_error else []),
        *([f"\nPLIP details — {contact_error}"] if contact_error else []),
    ]) + "\n", encoding="utf-8")


def _compare_recovery(analysis, poses, reference):
    molecules = list(read_sdf(analysis / "all_poses.sdf", removeHs=False))
    best_rmsd, best_error, top_rmsd = None, None, None
    for rank, pose in enumerate(poses, 1):
        try:
            molecule = molecules[pose.pose_id - 1]
            if molecule is None:
                raise ValueError("The retained pose has no readable ligand chemistry")
            rmsd, method = _reference_rmsd(molecule, reference)
            if not math.isfinite(rmsd):
                raise ValueError("Heavy-atom RMSD is nonfinite")
        except (IndexError, RuntimeError, ValueError) as exc:
            best_error = str(exc)
            continue
        if rank == 1:
            top_rmsd = rmsd
        best_rmsd = rmsd if best_rmsd is None else min(best_rmsd, rmsd)
        if rmsd <= RECOVERY_RMSD_ANGSTROM:
            return {"status": "Recovered" if rank == 1 else "Recovered below top score",
                    "score": pose.energy_kcal_per_mol, "pose_id": pose.pose_id, "energy_rank": rank,
                    "rmsd_angstrom": rmsd, "rmsd_method": method, "top_pose_rmsd_angstrom": top_rmsd}
    return {"status": "Failed recovery" if best_rmsd is not None else "Recovery unverified",
            "best_sampled_rmsd_angstrom": best_rmsd, "top_pose_rmsd_angstrom": top_rmsd, "detail": best_error}


def _score_position(score, bounds):
    if score is None:
        return "Score unavailable"
    if bounds is None:
        return "No recovered reference scores"
    if bounds["count"] == 1:
        return f"{score - bounds['median']:+.2f} kcal/mol vs. reference"
    if score < bounds["minimum"]:
        return "More favorable than reference range"
    if score > bounds["maximum"]:
        return "Less favorable than reference range"
    return "Within reference range"


def _cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ").replace("\r", " ")


def _measurement(value):
    return f"{value:.2f}" if value is not None else "—"


def run_reference_panel(request, output, scripts):
    """Dock one example per exact ligand identity and compare recovered poses."""
    from rdkit import Chem
    from rdkit.Chem.MolStandardize import rdMolStandardize

    _verify_study_inputs(request)
    box = parse_box_config(Path(request["box"]))
    # Different PDB component codes can describe the same molecule. Preserve
    # stereochemistry while ignoring differences in formal protonation.
    uncharger = rdMolStandardize.Uncharger()
    references, seen = [], {}
    for index, choice in enumerate(request["references"], 1):
        directory = output / f"reference-{index:04d}"
        directory.mkdir()
        row = {"label": choice["label"], "original_ligand": bool(choice.get("original_ligand")),
               "folder": directory.name, "aliases": []}
        print(f"Reference {index}/{len(request['references'])}: {row['label']}", flush=True)
        try:
            reference = _reference(choice, directory)
            conformer = reference.GetConformer()
            points = [tuple(conformer.GetAtomPosition(atom.GetIdx())) for atom in reference.GetAtoms()
                      if atom.GetAtomicNum() > 1]
            if not _inside(points, box):
                raise ValueError("The deposited heavy atoms extend outside the locked docking box")
            identity = Chem.MolToSmiles(uncharger.uncharge(Chem.RemoveHs(reference)), isomericSmiles=True)
            if identity in seen:
                seen[identity]["aliases"].append(row["label"])
                continue
            seen[identity] = row
            row["chemical_identity"] = identity
        except (OSError, KeyError, ValueError, RuntimeError) as exc:
            row.update(status="Reference preparation failed", detail=str(exc))
        else:
            try:
                analysis, poses = _dock_reference(request, directory, scripts, reference)
                row["lowest_sampled_score"] = poses[0].energy_kcal_per_mol
                row.update(_compare_recovery(analysis, poses, reference))
            except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                row.update(status="Reference docking failed", detail=str(exc))
        references.append(row)

    _verify_study_inputs(request)
    values = [row["score"] for row in references if "score" in row]
    bounds = ({"count": len(values), "minimum": min(values), "maximum": max(values), "median": median(values)}
              if values else None)
    clusters = [{**row, "position": _score_position(row.get("energy_kcal_per_mol"), bounds)}
                for row in request["cluster_scores"]]
    result = {**request, "schema_version": 1, "recovery_threshold_angstrom": RECOVERY_RMSD_ANGSTROM,
              "reference_results": references, "reference_range": bounds, "cluster_scores": clusters}
    (output / "comparison.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if bounds and bounds["count"] > 1:
        span = (f"Recovered reference scores span **{bounds['minimum']:.2f} to {bounds['maximum']:.2f} kcal/mol**"
                f" (median {bounds['median']:.2f}, {bounds['count']} unique ligands).")
    elif bounds:
        span = f"One reference recovered at **{bounds['median']:.2f} kcal/mol**."
    else:
        span = "No experimentally observed pose was recovered with a comparable score."
    lines = [
        "# Pocket reference score comparison", "",
        f"Pocket **{_cell(request['site_label'])}** · {_cell(request['scoring_function'])} docking scores.", "",
        span, "", "| Study cluster | Best docking score (kcal/mol) | Position |",
        "| --- | ---: | --- |",
        *(f"| Cluster {row['cluster_id']} | {_measurement(row.get('energy_kcal_per_mol'))} | {row['position']} |"
          for row in clusters),
        "", "| Experimental reference | Recovery | RMSD (Å) | Recovered score (kcal/mol) | Lowest sampled score |",
        "| --- | --- | ---: | ---: | ---: |",
    ]
    if values:
        from ..figure_drawing import reference_score_plot

        try:
            reference_score_plot(output / "score-range.png", values, clusters, request["scoring_function"])
            lines[6:6] = ["![Pocket reference scores](score-range.png)", ""]
        except (ImportError, OSError, ValueError) as exc:
            print(f"Pocket reference plot unavailable: {exc}", file=sys.stderr)
    for row in references:
        label = _cell(row["label"]) + (" (original ligand)" if row["original_ligand"] else "")
        rmsd = _measurement(row.get("rmsd_angstrom", row.get("best_sampled_rmsd_angstrom")))
        status = row["status"]
        if row.get("energy_rank", 0) > 1:
            status += f" (pose rank {row['energy_rank']})"
        lines.append(f"| {label} | {status} | {rmsd} | {_measurement(row.get('score'))}"
                     f" | {_measurement(row.get('lowest_sampled_score'))} |")
    if not any(row["original_ligand"] for row in references):
        lines.extend(("", "This pocket has no retained original ligand. The comparison uses related PDB ligands."))
    lines.extend((
        "", f"Recovery requires heavy-atom RMSD ≤ {RECOVERY_RMSD_ANGSTROM:g} Å in the receptor frame.",
        "The reference range uses the lowest docking score that recovers each ligand's experimental pose.",
        "The cluster scores use the docking engine's energy values. Pose confidence is a separate score.",
        "Use the known-binder scores for context. Measuring a new ligand's binding still requires an assay.",
        "", GUIDES[energy_guide(request.get("engine"))].markdown(),
    ))
    details = [f"- {_cell(row['label'])} — {_cell(row['detail'])}" for row in references if row.get("detail")]
    if details:
        lines.extend(("", "## Recovery details", "", *details))
    (output / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
