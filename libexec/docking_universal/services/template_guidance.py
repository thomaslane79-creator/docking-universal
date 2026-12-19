"""Place a screened ligand using an explicitly selected experimental analogue."""

from itertools import combinations, product
import json
import math
import os
from pathlib import Path
import re
import subprocess

from docking_universal_dock import DockOptions, resolve_engine
from docking_universal_region import parse_box_config

from .ligand_receptor_contacts import receptor_contacts
from .reference_dock import _inside, _molecule, _reference, _verified, _verify_study_inputs, _write_sdf


CORE_ATOMS = 12
CORE_FRACTION = 0.60
MAX_MATCHES = 16
SEED = 20260808
STARTS = 8
MAX_CORE_RMSD = 1.25
SEVERE_CONTACT = 1.75
ENERGY = re.compile(r"Estimated Free Energy of Binding\s*:\s*(-?\d+(?:\.\d+)?)")


def _write_json(path, record):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def _core_mappings(query, template):
    from rdkit import Chem
    from rdkit.Chem import rdFMCS

    requirements = rdFMCS.MCSParameters()
    requirements.Timeout = 3
    requirements.AtomTyper = rdFMCS.AtomCompare.CompareElements
    requirements.BondTyper = rdFMCS.BondCompare.CompareOrderExact
    atoms = requirements.AtomCompareParameters
    atoms.MatchChiralTag = atoms.MatchFormalCharge = atoms.MatchIsotope = atoms.RingMatchesRingOnly = True
    bonds = requirements.BondCompareParameters
    bonds.MatchStereo = bonds.RingMatchesRingOnly = bonds.CompleteRingsOnly = bonds.MatchFusedRingsStrict = True
    bonds.MatchFusedRings = True
    match = rdFMCS.FindMCS([query, template], requirements)
    if match.canceled:
        raise ValueError("Shared-scaffold search exceeded its time limit.")
    minimum = max(CORE_ATOMS, CORE_FRACTION * max(query.GetNumHeavyAtoms(), template.GetNumHeavyAtoms()))
    if match.numAtoms < minimum:
        raise ValueError("Shared scaffold is too small.")
    core = Chem.MolFromSmarts(match.smartsString)
    permutations = [mol.GetSubstructMatches(core, useChirality=True, uniquify=False, maxMatches=MAX_MATCHES + 1)
                    for mol in (query, template)]
    if any(not group or len(group) > MAX_MATCHES for group in permutations):
        raise ValueError("The shared scaffold has no unambiguous bounded atom mapping.")
    mappings = {
        tuple(sorted((i, j) for i, j in zip(left, right) if query.GetAtomWithIdx(i).GetAtomicNum() > 1))
        for left, right in product(*permutations)
        if _compatible_mapping(query, template, list(zip(left, right)))
    }
    heavy_count = max(map(len, mappings), default=0)
    if heavy_count < minimum:
        raise ValueError("The shared scaffold has no chemically consistent heavy-atom mapping.")
    return heavy_count, sorted(row for row in mappings if len(row) == heavy_count)


def _compatible_mapping(query, template, pairs):
    # RDKit's MCS SMARTS can contain alternatives. A match to the SMARTS by
    # each molecule does not by itself imply a compatible pair of matches.
    def atom_signature(atom):
        return (atom.GetAtomicNum(), atom.GetIsotope(), atom.GetFormalCharge(), atom.GetIsAromatic(),
                atom.IsInRing(), atom.GetProp("_CIPCode") if atom.HasProp("_CIPCode") else None)

    def bond_signature(bond):
        return (bond.GetBondType(), bond.IsInRing(), bond.GetStereo()) if bond is not None else None

    return all(atom_signature(query.GetAtomWithIdx(i)) == atom_signature(template.GetAtomWithIdx(j))
               for i, j in pairs) and all(
        bond_signature(query.GetBondBetweenAtoms(i, k)) == bond_signature(template.GetBondBetweenAtoms(j, l))
        for (i, j), (k, l) in combinations(pairs, 2)
    )


def _query(request):
    from rdkit import Chem

    analysis = _verify_study_inputs(request)
    saved_pose = Chem.RemoveHs(_molecule(analysis / "all_poses.sdf", request["pose_id"]))
    if saved_pose.GetNumConformers() != 1 or len(Chem.GetMolFrags(saved_pose)) != 1:
        raise ValueError("Select a screened pose with one connected ligand and verified coordinates.")
    return saved_pose


def _heavy_points(molecule):
    conformer = molecule.GetConformer()
    return [tuple(conformer.GetAtomPosition(atom.GetIdx())) for atom in molecule.GetAtoms()
            if atom.GetAtomicNum() > 1]


def scan_templates(request, output):
    """Audit aligned ligand evidence and rank matching cores by bidirectional coverage."""
    from rdkit import Chem
    from rdkit.Chem.MolStandardize import rdMolStandardize

    query = _query(request)
    box = parse_box_config(Path(request["box"]))
    contacts = receptor_contacts(Path(request["receptor"]))
    if contacts is None:
        raise ValueError("The retained receptor contacts could not be verified.")
    uncharger = rdMolStandardize.Uncharger()

    def connectivity(molecule):
        return Chem.MolToSmiles(uncharger.uncharge(molecule), isomericSmiles=False)

    query_graph = connectivity(query)
    choices, skipped = [], []
    for index, source in enumerate(request["references"], 1):
        directory = output / f"template-{index:04d}"
        try:
            template = Chem.RemoveHs(_reference(source, directory))
            if len(Chem.GetMolFrags(template)) != 1 or connectivity(template) == query_graph:
                raise ValueError("Use a single connected ligand with distinct connectivity from the query.")
            points = _heavy_points(template)
            if not _inside(points, box) or not contacts.touches(points):
                raise ValueError("Aligned template must fit the approved box and contact the retained receptor.")
            core, mappings = _core_mappings(query, template)
            directory.mkdir(exist_ok=True)
            template_sdf = directory / "aligned_template.sdf"
            _write_sdf(template_sdf, template)
            choices.append({
                "id": directory.name, "source": source, "template_sha256": _verified(template_sdf),
                "core_atoms": core, "query_fraction": core / query.GetNumHeavyAtoms(),
                "template_fraction": core / template.GetNumHeavyAtoms(), "mappings": mappings,
            })
        except (OSError, ValueError, RuntimeError, KeyError) as exc:
            skipped.append({"source": source["label"], "reason": str(exc)})
    choices.sort(key=lambda row: (
        -min(row["query_fraction"], row["template_fraction"]), -row["core_atoms"],
        row["source"].get("ca_rmsd_angstrom") if row["source"].get("ca_rmsd_angstrom") is not None else math.inf,
        row["source"]["label"],
    ))
    _write_json(output / "templates.json", {"templates": choices, "excluded": skipped})


def _anchor_start(query, template, mappings, seed):
    from rdkit import Chem
    from rdkit.Chem import AllChem, rdMolAlign

    target = template.GetConformer()
    # Choose among symmetric mappings by the fit of an independently generated
    # query conformer. The coordinates of the screened pose never seed this fit.
    molecule = Chem.AddHs(query)
    parameters = AllChem.ETKDGv3()
    parameters.randomSeed = seed
    parameters.maxIterations = 50
    if AllChem.EmbedMolecule(molecule, parameters) != 0:
        raise ValueError("Could not generate a ligand conformer.")
    mapping = min(mappings, key=lambda pairs: rdMolAlign.GetAlignmentTransform(
        molecule, template, atomMap=[tuple(pair) for pair in pairs]
    )[0])
    mapping = [tuple(pair) for pair in mapping]
    rdMolAlign.AlignMol(molecule, template, atomMap=mapping)
    properties = AllChem.MMFFGetMoleculeProperties(molecule)
    field = (AllChem.MMFFGetMoleculeForceField(molecule, properties) if properties is not None
             else AllChem.UFFGetMoleculeForceField(molecule))
    if field is None:
        raise ValueError("The ligand could not be parameterized for scaffold minimization.")
    for query_atom, template_atom in mapping:
        fixed = field.AddExtraPoint(*target.GetAtomPosition(template_atom), fixed=True) - 1
        field.AddDistanceConstraint(query_atom, fixed, 0.0, 0.25, 20.0)
    field.Initialize()
    if field.Minimize(maxIts=800) != 0:
        raise ValueError("Scaffold-constrained ligand minimization did not converge.")
    return molecule, mapping


def _anchor_rmsd(molecule, template, mapping):
    pose, reference = molecule.GetConformer(), template.GetConformer()
    return math.sqrt(sum(math.dist(pose.GetAtomPosition(i), reference.GetAtomPosition(j)) ** 2
                         for i, j in mapping) / len(mapping))


def _local_vina(engine, request, directory, molecule, seed):
    from meeko import MoleculePreparation, PDBQTMolecule, PDBQTWriterLegacy, RDKitMolCreate

    ligand, result = directory / "start.pdbqt", directory / "refined.pdbqt"
    setup, = MoleculePreparation().prepare(molecule)
    pdbqt, success, message = PDBQTWriterLegacy.write_string(setup)
    if not success:
        raise ValueError(message)
    ligand.write_text(pdbqt, encoding="utf-8")
    command = [*engine.command, "--local_only", "--cpu", "1", "--seed", str(seed),
               "--receptor", request["receptor_pdbqt"], "--config", request["box"],
               "--ligand", str(ligand), "--out", str(result)]
    with (directory / "vina.log").open("w", encoding="utf-8") as log:
        subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=90)
    energy = ENERGY.search((directory / "vina.log").read_text(encoding="utf-8", errors="replace"))
    if not energy or not result.is_file():
        raise ValueError("Vina returned no refined pose and local energy.")
    pose, = RDKitMolCreate.from_pdbqt_mol(PDBQTMolecule(result.read_text(), skip_typing=True))
    return pose, float(energy[1])


def run_template_guidance(request, output):
    """Generate and refine plausible poses while preserving the independent result."""
    from rdkit import Chem
    from rdkit.Chem import rdMolAlign
    from scipy.spatial import cKDTree

    query = _query(request)
    independent_pose = Chem.Mol(query)
    query.RemoveAllConformers()
    choices_file = output / "templates.json"
    _verified(choices_file, request["scan_sha256"])
    choices = json.loads(choices_file.read_text(encoding="utf-8"))["templates"]
    choice = next((row for row in choices if row["id"] == request["template_id"]), None)
    if choice is None:
        raise ValueError("Select a template from the verified scaffold scan.")
    path = output / choice["id"] / "aligned_template.sdf"
    _verified(path, choice["template_sha256"])
    template = _molecule(path)
    _verified(Path(request["receptor_pdbqt"]), request["receptor_pdbqt_sha256"])
    engine = resolve_engine(DockOptions(), os.environ)
    version = subprocess.run([*engine.command, "--version"], capture_output=True, text=True, check=True, timeout=30)
    box = parse_box_config(Path(request["box"]))
    receptor = Path(request["receptor"])
    receptor_points = [
        tuple(float(line[offset:offset + 8]) for offset in (30, 38, 46))
        for line in receptor.read_text().splitlines()
        if line.startswith(("ATOM  ", "HETATM"))
        and (line[76:78].strip().upper() or line[12:16].strip().lstrip("0123456789")[:1].upper()) not in {"H", "D"}
    ]
    tree = cKDTree(receptor_points)
    contact_check = receptor_contacts(receptor)
    if contact_check is None:
        raise ValueError("The retained receptor contacts could not be verified.")
    poses, rejected = [], []
    query_identity = Chem.MolToSmiles(query)
    for index in range(1, STARTS + 1):
        directory = output / f"start-{index:02d}"
        directory.mkdir()
        try:
            start, mapping = _anchor_start(query, template, choice["mappings"], SEED + index)
            _write_sdf(directory / "start.sdf", start)
            if not _inside(_heavy_points(start), box) or _anchor_rmsd(start, template, mapping) > MAX_CORE_RMSD:
                raise ValueError("Initial placement does not fit the approved box or the shared scaffold.")
            pose, score = _local_vina(engine, request, directory, start, SEED + index)
            pose = Chem.RemoveHs(pose)
            if Chem.MolToSmiles(pose) != query_identity:
                raise ValueError("The refined pose changed the prepared ligand identity.")
            # PDBQT export can restore a different atom order. Use the full
            # query-to-export graph mapping and keep the best equivalent fit.
            equivalent = pose.GetSubstructMatches(query, useChirality=True, uniquify=False, maxMatches=128)
            core_rmsd = min(_anchor_rmsd(pose, template, [(match[i], j) for i, j in mapping])
                            for match in equivalent)
            points = _heavy_points(pose)
            separation = float(tree.query(points)[0].min())
            if core_rmsd > MAX_CORE_RMSD or not _inside(points, box) or not contact_check.touches(points):
                raise ValueError("Refined pose moved away from the template or the approved pocket.")
            if separation < SEVERE_CONTACT:
                raise ValueError("Refined pose has a severe receptor overlap.")
            candidate = directory / "refined.sdf"
            _write_sdf(candidate, pose)
            poses.append({"file": str(candidate.relative_to(output)), "start": index, "vina_local_energy": score,
                          "core_rmsd_angstrom": core_rmsd, "nearest_receptor_atom_angstrom": separation,
                          "mapping": mapping})
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            rejected.append({"start": index, "reason": str(exc)})
    poses.sort(key=lambda row: (row["vina_local_energy"], row["start"]))
    _query(request)
    _verified(Path(request["receptor_pdbqt"]), request["receptor_pdbqt_sha256"])
    _verified(path, choice["template_sha256"])
    _write_sdf(output / "independent_pose.sdf", independent_pose)
    pose_distance = None
    if poses:
        winner = _molecule(output / poses[0]["file"])
        pose_distance = rdMolAlign.CalcRMS(winner, independent_pose, maxMatches=10000)
        _write_sdf(output / "template_guided_pose.sdf", winner)
    _write_json(output / "comparison.json", {
        "schema_version": 1, **request, "template": choice, "candidates": poses,
        "rejected": rejected, "vina_version": (version.stdout or version.stderr).strip(),
        "rmsd_to_independent_pose_angstrom": pose_distance,
        "seed": SEED, "starts": STARTS, "core_rmsd_limit_angstrom": MAX_CORE_RMSD,
        "minimum_receptor_separation_angstrom": SEVERE_CONTACT,
    })
    report = [
        "# Template-guided placement (experimental)", "",
        f"Pocket {request['site_label']} · Template **{choice['source']['label']}**",
        f"Shared scaffold covers {choice['core_atoms']} heavy atoms "
        f"({choice['query_fraction']:.0%} of the query, {choice['template_fraction']:.0%} of the template).",
        "",
        f"{len(poses)} of {STARTS} placements passed the scaffold, box and receptor checks.",
    ]
    if poses:
        best = poses[0]
        report.extend([
            f"Best local Vina energy **{best['vina_local_energy']:.2f} kcal/mol** · "
            f"shared-scaffold RMSD **{best['core_rmsd_angstrom']:.2f} Å**.",
            f"Distance from selected independent pose **{pose_distance:.2f} Å RMSD** in the same receptor frame.",
            "The analysis folder contains the template, selected independent pose and refined query pose as SDFs.",
        ])
    report.extend(["", "The existing cluster ranking and any control redocking are independent of this analysis."])
    (output / "comparison.md").write_text("\n".join(report) + "\n", encoding="utf-8")
