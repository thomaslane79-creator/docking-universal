"""Plan and record a matched, local reference-ligand docking comparison."""

from itertools import islice
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

from docking_universal_bundle import resolve_locked_path, sha256
from docking_universal_region import parse_box_config
from ..plip_sites import select_binding_site
from ..sdf_io import read_sdf, sdf_writer, write_pdb
from .evidence_interactions import evidence_inputs, materialize_inputs
from .pose_interactions import _set_ligand_pdb_info, _write_complex, read_pose_inventory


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
                    "ca_rmsd_angstrom": row.get("ca_rmsd_angstrom"),
                })
        except (OSError, ValueError, KeyError):
            continue
    return sorted(candidates, key=lambda item: (
        item["ca_rmsd_angstrom"] if item["ca_rmsd_angstrom"] is not None else math.inf,
        item["label"],
    ))


def _live_choices(state, box_digest, box):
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
        evidence = candidate_with_input_ligand_evidence(state, candidate).get("evidence") or {}
        local = evidence.get("input_ligand_evidence") or {}
        for observation in (local.get("observations") or []) + (local.get("additional_observations") or []):
            try:
                record = evidence_inputs(observation)
                if _inside(_pdb_points(Path(record["aligned"])), box):
                    choices.append({"label": f"Input · {observation['ligand']}", "input": record})
            except (OSError, ValueError):
                continue
        for observation in (evidence.get("experimental_ligand_evidence") or {}).get("observations", []):
            identity = (observation.get("source_ligand_id") or "").split("/")
            if len(identity) != 4 or is_supporting_component_observation(observation):
                continue
            aligned = Path(observation.get("aligned_ligand_pdb") or "").resolve()
            if aligned not in aligned_assets:
                continue
            entry, ligand, chain, residue = identity
            chemistry = aligned.parent.parent / "ccd" / f"{ligand}_ideal.sdf"
            try:
                if not _inside(_pdb_points(aligned), box):
                    continue
                choices.append({
                    "label": f"{entry} · {ligand} {chain}:{residue}", "identity": identity,
                    "aligned": {"path": str(aligned), "sha256": _verified(aligned, aligned_assets[aligned])},
                    "chemistry": {"path": str(chemistry), "sha256": _verified(chemistry)},
                    "evidence_basis": "retained aligned ligand inside the selected box",
                    "ca_rmsd_angstrom": observation.get("ca_rmsd_angstrom"),
                })
            except (OSError, ValueError):
                continue
    return choices


def make_plan(compound, analysis, pose_id, state=None):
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
    _verified(Path(manifest["receptor"]), locked["receptor_sha256"])
    cluster = _read(analysis / "clustering_manifest.json")
    if cluster["engine"] != manifest["engine"]:
        raise ValueError("The selected pose's engine differs from its screening manifest")
    pose = next((record for record in read_pose_inventory(analysis) if record.pose_id == pose_id), None)
    if pose is None or pose.energy_kcal_per_mol is None or not math.isfinite(pose.energy_kcal_per_mol):
        raise ValueError("Select a pose with a docking-engine score in kcal/mol")
    runtime = _runtime_record(site, pose.seed)
    box = parse_box_config(box_path)
    artifacts = {
        resolve_locked_path(protocol_path, file["path"]): file["sha256"]
        for key in ("control_evidence", "protocol_evidence")
        for file in (protocol.get(key) or {}).get("artifacts", [])
    }
    choices = _live_choices(state, region["box_sha256"], box) if state is not None else []
    from .ligand_receptor_contacts import receptor_contacts
    try:
        choices.extend(_related_references(protocol_path, protocol, region, box, artifacts, receptor_contacts(receptor)))
    except FileNotFoundError:
        pass  # A reopened older study may only retain evidence in its original workspace.
    if not any("input" in option for option in choices):
        retained = [path for path in artifacts if path.parent.name == "00_inputs"
                    and path.suffix.lower() == ".sdf"]
        if len(retained) == 1:
            source = retained[0]
            digest = _verified(source, artifacts[source])
            # The GUI host may not have RDKit. The worker checks exact box
            # containment on the typed coordinates before running anything.
            if region.get("site_source") == "input_bound_ligand" or len(regions) == 1:
                choices.insert(0, {"label": f"Input · {source.stem.removesuffix('_experimental')}",
                                   "typed": {"path": str(source), "sha256": digest}})
    if not choices:
        raise ValueError("This site has no retained experimental ligand with verified coordinates and chemistry")
    return {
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
    }, list({option["label"]: option for option in choices}.values())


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


def run_comparison(request, output, scripts):
    """Repeat only the locked site and compare the same reference pose throughout."""
    protocol, box_path, receptor = (Path(request[key]) for key in ("protocol", "box", "receptor"))
    for key, path in (("protocol", protocol), ("box", box_path), ("receptor", receptor)):
        _verified(path, request[f"{key}_sha256"])
    current_sdf = Path(request["analysis"]) / "all_poses.sdf"
    _verified(current_sdf, request["pose_source_sha256"])
    current = _molecule(current_sdf, request["pose_id"])
    reference = _reference(request["reference"], output)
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
    subprocess.run([
        sys.executable, str(scripts / "docking-universal-screen.py"),
        "--protocol", str(protocol), "--protocol-source-name", protocol.name,
        "--site-number", str(request["site_number"]), "--ligand", str(reference_sdf),
        "--out", str(docking), "--receptor-pdb", str(receptor), "--analysis", "summary",
        "--cluster-rmsd", str(request["cluster_rmsd"]), "--pose-ranking", request["pose_ranking"],
        "--non-interactive", "--accept-exploratory-protocol",
    ], check=True, env=environment)
    _verified(receptor, request["receptor_sha256"])
    screening = _read(docking / "screen_manifest.json")
    if screening["protocol_sha256"] != request["protocol_sha256"] or screening["engine"] != request["engine"]:
        raise ValueError("The reference run differs from the selected screening protocol")
    analysis = docking / "pose_analysis"
    reference_pose = min((pose for pose in read_pose_inventory(analysis)
                          if pose.energy_kcal_per_mol is not None and math.isfinite(pose.energy_kcal_per_mol)),
                         key=lambda pose: (pose.energy_kcal_per_mol, pose.pose_id), default=None)
    if reference_pose is None:
        raise ValueError("The reference docking produced no pose with a comparable score")
    runtime = _runtime_record(docking, reference_pose.seed)
    if request["engine_version"] and request["engine_version"] != runtime.get("engine_version"):
        raise ValueError("The docking-engine version differs from the original run. "
                         "The scores were saved in the run folder without a matched comparison.")
    docked = _molecule(analysis / "all_poses.sdf", reference_pose.pose_id)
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
        *([f"\nRMSD method — {rmsd_method}"] if rmsd_method else []),
        *([f"\nRMSD details — {rmsd_error}"] if rmsd_error else []),
        *([f"\nPLIP details — {contact_error}"] if contact_error else []),
    ]) + "\n", encoding="utf-8")
