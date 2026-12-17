"""Add locally cofolded poses to a screening site's verified GNINA ranking."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from .gnina import RANKING_FILE, _model_coords, _score_batch
from .reclustering import input_hashes, load_retained_records
from ..protocol_finalization import sha256
from ..sdf_io import read_sdf, sdf_writer
from ..tool_commands import locate_script_tool, script_command

CONSENSUS_FILE = "consensus_ranking.json"
CHAINS = "ABCDEFGHIJKLMNOPQRSTUVWXY"
AMINO_ACIDS = frozenset("ACDEFGHIKLMNPQRSTVWY")
RESIDUE_NAMES = {"ASH": "ASP", "GLH": "GLU", "HID": "HIS", "HIE": "HIS", "HIP": "HIS",
                 "CYX": "CYS", "LYN": "LYS"}


@dataclass(frozen=True)
class BoltzRuntime:
    python: Path
    cache: Path
    accelerator: str

    @property
    def affinity_available(self):
        return (self.cache / "boltz2_aff.ckpt").is_file()


def find_boltz() -> BoltzRuntime | None:
    configured = os.environ.get("DOCKING_UNIVERSAL_BOLTZ_PYTHON")
    python = shutil.which(os.path.expanduser(configured)) if configured else None
    if not configured and (launcher := shutil.which("boltz")):
        folder = Path(launcher).parent
        executable = folder.parent / "python.exe" if os.name == "nt" else folder / "python"
        python = shutil.which(str(executable))
    cache = Path(os.environ.get("DOCKING_UNIVERSAL_BOLTZ_CACHE") or
                 os.environ.get("BOLTZ_CACHE") or Path.home() / ".boltz").expanduser()
    accelerator = os.environ.get("DOCKING_UNIVERSAL_BOLTZ_ACCELERATOR", "cpu")
    if (python and accelerator in {"cpu", "gpu", "mps"} and (cache / "boltz2_conf.ckpt").is_file()
            and (cache / "mols").is_dir()):
        return BoltzRuntime(Path(python).absolute(), cache.resolve(), accelerator)
    return None


def read_box(path):
    import numpy as np

    wanted = {f"{kind}_{axis}" for kind in ("center", "size") for axis in "xyz"}
    fields = {}
    for line in path.read_text().splitlines():
        key, _, value = line.split("#", 1)[0].partition("=")
        if key.strip() in wanted:
            fields[key.strip()] = float(value)
    if fields.keys() != wanted or not all(math.isfinite(value) for value in fields.values()):
        raise ValueError("The retained search box has incomplete coordinates")
    center, size = (np.asarray([fields[f"{kind}_{axis}"] for axis in "xyz"]) for kind in ("center", "size"))
    if np.any(size <= 0):
        raise ValueError("The retained search box dimensions must be positive")
    return center, size


def pocket_recipe(receptor, center, size, smiles):
    import gemmi
    import numpy as np

    structure = gemmi.read_structure(str(receptor))
    if len(structure) != 1:
        raise ValueError("Boltz-2 uses one approved receptor model per search")
    chains, residues, locations = [], {}, []
    for chain in structure[0]:
        sequence = []
        for residue in chain:
            name = RESIDUE_NAMES.get(residue.name, residue.name)
            info = gemmi.find_tabulated_residue(name)
            heavy = [np.array(tuple(atom.pos)) for atom in residue if not atom.element.is_hydrogen]
            if not info.is_amino_acid():
                if (not residue.is_water() and heavy
                        and np.any(np.all(np.abs(np.array(heavy) - center) <= size / 2 + 2, axis=1))):
                    raise ValueError(f"Boltz-2 cannot preserve the retained pocket component {residue.name}")
                continue
            if info.one_letter_code not in AMINO_ACIDS:
                raise ValueError(f"Boltz-2 cannot preserve the receptor residue {residue.name}")
            if len(chains) == len(CHAINS) or len(chain.name) > 1:
                raise ValueError("The receptor chain identifiers do not fit the local model export")
            sequence.append(info.one_letter_code)
            key = (CHAINS[len(chains)], len(sequence))
            residues[key] = (chain.name, residue.seqid, name)
            atom = residue.find_atom("CA", "\x00")
            if not atom:
                continue
            ca = np.array(tuple(atom.pos))
            distance = min(float(np.linalg.norm(xyz - center)) for xyz in heavy)
            locations.append((distance, key, ca))
        if sequence:
            chains.append({"protein": {"id": CHAINS[len(chains)], "sequence": "".join(sequence), "msa": "empty"}})
    locations.sort(key=lambda item: (item[0], item[1]))
    if len(locations) < 6:
        raise ValueError("Boltz-2 requires at least six observed pocket C-alpha anchors")
    selected = locations[:6]
    references = [(key, ca) for index, (_, key, ca) in enumerate(locations)
                  if index < len(selected) or np.all(np.abs(ca - center) <= size / 2 + 2)]
    return {
        "version": 1,
        "sequences": [*chains, {"ligand": {"id": "Z", "smiles": smiles}}],
        "constraints": [{"pocket": {"binder": "Z", "contacts": [list(key) for _, key, _ in selected],
                                     "max_distance": 6.0, "force": False}}],
    }, references, residues


def pocket_transform(model, anchors):
    import numpy as np

    observed = dict(anchors)
    pairs = []
    for chain in model:
        for residue in chain:
            key = (chain.name, residue.label_seq or residue.seqid.num)
            atom = residue.find_atom("CA", "\x00")
            if atom and key in observed:
                pairs.append((tuple(atom.pos), observed[key]))
    if len(pairs) < 6:
        raise ValueError("The predicted pocket has fewer than six mapped C-alpha atoms")
    mobile, fixed = (np.asarray(points) for points in zip(*pairs))
    a, b = mobile.mean(axis=0), fixed.mean(axis=0)
    u, _, vt = np.linalg.svd((mobile - a).T @ (fixed - b))
    if np.linalg.det(u @ vt) < 0:
        u[:, -1] *= -1
    rotation = u @ vt
    offset = b - a @ rotation
    rmsd = float(np.sqrt(np.mean(np.sum((mobile @ rotation + offset - fixed)**2, axis=1))))
    return rotation, offset, rmsd


def indexed_bonds(molecule):
    return {(*sorted((bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())), str(bond.GetBondType()))
            for bond in molecule.GetBonds()}


def export_complex(path, graph, prepared_graphs, anchors, residues, receptor, sdf):
    import gemmi
    import numpy as np
    from rdkit import Chem

    model = gemmi.read_structure(str(path))[0]
    if not model.find_chain("Z") or len(model["Z"]) != 1:
        raise ValueError("The prediction must contain exactly one query ligand")
    ligand = model["Z"][0]
    prepared = prepared_graphs[ligand.name]
    molecule = Chem.MolFromSmiles(graph)
    typed = Chem.MolFromSmiles(prepared["smiles"])
    if typed is None or Chem.MolToSmiles(typed) != graph or {tuple(bond) for bond in prepared["bonds"]} != indexed_bonds(molecule):
        raise ValueError("The predicted ligand graph or atom order differs from the prepared state")
    atoms = {atom.name: atom for atom in ligand}
    names = prepared["atom_names"]
    if set(names) != set(atoms) or len(names) != len(atoms):
        raise ValueError("The prediction omitted or changed a ligand atom")

    rotation, offset, pocket_rmsd = pocket_transform(model, anchors)
    conformer = Chem.Conformer(molecule.GetNumAtoms())
    for index, name in enumerate(names):
        atom = atoms[name]
        point = np.array(tuple(atom.pos))
        if atom.element.name.upper() != molecule.GetAtomWithIdx(index).GetSymbol().upper() or not np.isfinite(point).all():
            raise ValueError("The prediction changed a ligand element or returned invalid coordinates")
        conformer.SetAtomPosition(index, point @ rotation + offset)
    molecule.AddConformer(conformer)
    with sdf_writer(sdf) as writer:
        writer.write(molecule)
    decoded = next(iter(read_sdf(sdf, removeHs=True)))
    if decoded is None or Chem.MolToSmiles(decoded) != graph:
        raise ValueError("Predicted 3D geometry changed the retained ligand chemistry")

    protein = gemmi.Structure()
    exported = gemmi.Model("1")
    seen = set()
    for chain in model:
        if chain.name == "Z":
            continue
        if not len(chain):
            raise ValueError("A predicted receptor chain is empty")
        first_key = (chain.name, chain[0].label_seq or chain[0].seqid.num)
        output_chain = gemmi.Chain(residues[first_key][0])
        for residue in chain:
            key = (chain.name, residue.label_seq or residue.seqid.num)
            _, serial, name = residues[key]
            if key in seen or residue.name != name:
                raise ValueError("A predicted receptor residue changed identity")
            seen.add(key)
            residue.seqid = serial
            residue.het_flag = "A"
            for atom in residue:
                atom.pos = gemmi.Position(*(np.array(tuple(atom.pos)) @ rotation + offset))
            output_chain.add_residue(residue.clone())
        exported.add_chain(output_chain)
    if seen != residues.keys():
        raise ValueError("The prediction omitted receptor residues")
    protein.add_model(exported)
    protein.write_minimal_pdb(str(receptor))
    return decoded, pocket_rmsd


def check_geometry(molecule, receptor, center, size):
    """Check ligand geometry, translated site membership and severe overlaps."""
    import gemmi
    import numpy as np
    from rdkit import Chem
    from rdkit.Chem import rdDistGeom
    from scipy.spatial.distance import cdist

    points = molecule.GetConformer().GetPositions()
    if not np.isfinite(points).all() or np.any(np.abs(points - center) > size / 2 + .001):
        raise ValueError("The predicted ligand lies outside the approved docking box")
    bounds = rdDistGeom.GetMoleculeBoundsMatrix(molecule)
    distances = cdist(points, points)
    for bond in molecule.GetBonds():
        left, right = sorted((bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()))
        if not .75 * bounds[right, left] <= distances[left, right] <= 1.25 * bounds[left, right]:
            raise ValueError("The predicted ligand has implausible bond lengths")
    protein = gemmi.read_structure(str(receptor))[0]
    atoms = [a for c in protein for r in c for a in r if not a.element.is_hydrogen
             and np.all(np.abs(np.asarray(tuple(a.pos)) - center) <= size / 2 + 4)]
    if not atoms:
        raise ValueError("The predicted receptor has no heavy atoms near the approved site")
    table = Chem.GetPeriodicTable()
    ligand_radii = np.array([table.GetRvdw(a.GetAtomicNum()) for a in molecule.GetAtoms()])
    protein_radii = np.array([table.GetRvdw(a.element.atomic_number) for a in atoms])
    separations = cdist(points, [tuple(atom.pos) for atom in atoms])
    if np.any(separations < .75 * (ligand_radii[:, None] + protein_radii[None, :])):
        raise ValueError("The predicted ligand has a severe contact with its receptor")


def type_predicted_receptor(receptor, output, log):
    environment = Path(sys.executable).parent
    search = os.pathsep.join((str(environment), str(environment / "Scripts"), os.environ.get("PATH", "")))
    tool = locate_script_tool("mk_prepare_receptor.py", path=search)
    if not tool:
        raise ValueError("Meeko receptor preparation is unavailable for the Boltz-2 poses")
    result = subprocess.run(script_command(tool, "--read_pdb", receptor, "--write_pdbqt", output),
                            stdout=log, stderr=subprocess.STDOUT, timeout=120, check=False)
    if result.returncode or not output.is_file():
        raise ValueError("Meeko could not assign the predicted receptor's docking atom types")
    heavy = sorted(tuple(round(float(line[start:start + 8]) * 1000) for start in (30, 38, 46))
                   for line in receptor.read_text().splitlines() if line.startswith(("ATOM  ", "HETATM"))
                   and line[76:78].strip() not in {"H", "D"})
    if not heavy or _model_coords(output.read_text()) != heavy:
        raise ValueError("Predicted receptor typing did not preserve its heavy atoms")


def gnina_ligand(sdf, molecule, input_format):
    if input_format == "sdf":
        return sdf
    import numpy as np
    from meeko import MoleculePreparation, PDBQTWriterLegacy
    from rdkit import Chem
    from scipy.optimize import linear_sum_assignment
    from scipy.spatial.distance import cdist

    setup, = MoleculePreparation().prepare(Chem.AddHs(molecule, addCoords=True))
    block, ok, error = PDBQTWriterLegacy.write_string(setup)
    if not ok:
        raise ValueError(error)
    actual = np.asarray(_model_coords(block)) / 1000
    expected = molecule.GetConformer().GetPositions()
    if len(actual) != len(expected):
        raise ValueError("Predicted ligand typing changed its heavy-atom count")
    distances = cdist(actual, expected, metric="chebyshev")
    a, b = linear_sum_assignment(distances)
    if np.max(distances[a, b]) > .00051:
        raise ValueError("Predicted ligand typing changed its coordinates")
    path = sdf.with_name(sdf.stem + "-ligand.pdbqt")
    path.write_text(block)
    return path


def promote_boltz(vina, boltz, molecules, cutoff):
    from rdkit.Chem import rdMolAlign

    best = min(boltz, key=lambda row: (-row["cnnscore"], row["model"]), default=None)
    if best is None or best["cnnscore"] <= vina[0]["cnnscore"]:
        return vina
    preferred = molecules[best["pose_id"]]
    representatives = [best]
    for row in vina:
        molecule = molecules[row["pose_id"]]
        if (row["smiles"] != best["smiles"] or
                rdMolAlign.CalcRMS(molecule, preferred, maxMatches=100000) > cutoff):
            representatives.append(row)
    return representatives


def _affinity_result(folder):
    output = folder / "boltz_results_query/predictions/query/affinity_query.json"
    try:
        document = json.loads(output.read_text())
        estimate = document["affinity_pred_value"]
        probability = document["affinity_probability_binary"]
        if (type(estimate) not in (int, float) or not math.isfinite(estimate)
                or type(probability) not in (int, float) or not 0 <= probability <= 1):
            raise ValueError("Invalid affinity estimate or binding probability")
        return {"status": "completed", "affinity_log10_ic50_um": estimate,
                "binding_probability": probability, "source_sha256": sha256(output)}
    except (OSError, KeyError, ValueError) as exc:
        error = folder / "affinity-error.txt"
        return {"status": "unavailable", "message": error.read_text().strip() if error.is_file() else str(exc)}


def rescore_consensus(analysis, box, executable, runtime, vina_ranking, *, predict_affinity=False):
    """Score three Boltz-2 draws and keep the Vina ranking whenever none qualifies."""
    from rdkit import Chem

    failed = (OSError, KeyError, RuntimeError, ValueError, subprocess.SubprocessError)
    analysis = Path(analysis).resolve()
    folder = Path(tempfile.mkdtemp(prefix="boltz-", dir=analysis))
    result = {"schema_version": 1, "status": "failed", "candidate_folder": folder.name}
    if predict_affinity:
        result["boltz_affinity"] = {"status": "unavailable"}
    try:
        if vina_ranking["status"] != "completed":
            raise ValueError("Combined ranking requires the verified GNINA scores for the Vina poses")
        records, hashes = load_retained_records(analysis, "vina")
        ranking_digest = sha256(analysis / RANKING_FILE)
        box_hash = sha256(Path(box))
        executable_hash = sha256(executable)
        if vina_ranking["source_input_sha256"] != hashes or vina_ranking["executable_sha256"] != executable_hash:
            raise ValueError("The GNINA ranking uses different Vina inputs")
        molecules = {index: record["molecule"] for index, record in enumerate(records, 1)}
        vina = [dict(row, method="vina", smiles=Chem.MolToSmiles(molecules[row["pose_id"]]))
                for row in vina_ranking["clusters"]]
        center, size = read_box(Path(box))
        recipe, anchors, residues = pocket_recipe(analysis / "receptor.pdb", center, size, vina[0]["smiles"])
        chemistry = Chem.MolFromSmiles(vina[0]["smiles"])
        can_predict_affinity = (predict_affinity and runtime.affinity_available
                                and chemistry is not None and chemistry.GetNumAtoms() <= 128)
        if can_predict_affinity:
            recipe["properties"] = [{"affinity": {"binder": "Z"}}]
        elif predict_affinity:
            result["boltz_affinity"]["message"] = "Affinity requires the local checkpoint and a supported ligand of at most 128 atoms."
        request = folder / "query.yaml"
        request.write_text(json.dumps(recipe, indent=2) + "\n")
        worker = Path(__file__).resolve().parents[2] / "docking-universal-boltz.py"
        command = [str(runtime.python), str(worker), str(request), "--cache", str(runtime.cache),
                   "--output", str(folder), "--accelerator", runtime.accelerator]
        if can_predict_affinity:
            command.append("--affinity")
        prediction_log = folder / "prediction.log"
        environment = dict(os.environ)
        environment.setdefault("NUMBA_CACHE_DIR", str(folder / "numba-cache"))
        with prediction_log.open("w") as log:
            prediction = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, env=environment,
                                        timeout=7200, check=False)
        if prediction.returncode:
            raise ValueError(f"Boltz-2 exited with code {prediction.returncode}. Details are in {prediction_log}")
        if can_predict_affinity:
            result["boltz_affinity"] = _affinity_result(folder)
        output = folder / "boltz_results_query"
        graph = json.loads((folder / "ligand_graphs.json").read_text())
        candidates, rejections = [], []
        largest_cluster = max(row["cluster_id"] for row in vina)
        for model in range(3):
            rank = model + 1
            stem = f"model-{rank}"
            receptor, sdf = folder / f"{stem}.pdb", folder / f"{stem}.sdf"
            try:
                molecule, alignment = export_complex(
                    output / "predictions/query" / f"query_model_{model}.cif", vina[0]["smiles"],
                    graph, anchors, residues, receptor, sdf,
                )
                check_geometry(molecule, receptor, center, size)
                typed = folder / f"{stem}-receptor.pdbqt"
                with (folder / f"{stem}.score.log").open("w") as log:
                    type_predicted_receptor(receptor, typed, log)
                    ligand = gnina_ligand(sdf, molecule, vina_ranking.get("ligand_format", "pdbqt"))
                    (score,), (affinity,) = _score_batch(
                        executable, typed, [ligand], log, include_affinity=True)
            except failed as exc:
                rejections.append({"model": rank, "message": str(exc)})
                continue
            pose_id = len(records) + rank
            molecules[pose_id] = molecule
            candidates.append({
                "pose_id": pose_id, "cluster_id": largest_cluster + rank, "method": "boltz2",
                "model": rank, "cnnscore": score, "pocket_alignment_rmsd_A": alignment,
                "smiles": vina[0]["smiles"], "ligand_sha256": sha256(sdf),
                "receptor_sha256": sha256(receptor), "typed_receptor_sha256": sha256(typed),
                **({"cnnaffinity_pk": affinity} if affinity is not None else {}),
            })
        cutoff = float(json.loads((analysis / "clustering_manifest.json").read_text())["cluster_rmsd_angstrom"])
        chosen = promote_boltz(vina, candidates, molecules, cutoff)
        if (input_hashes(analysis) != hashes or sha256(analysis / RANKING_FILE) != ranking_digest
                or sha256(Path(box)) != box_hash or sha256(executable) != executable_hash):
            raise ValueError("The retained scores, docking box, or GNINA executable changed during combined ranking")
        result.update(status="completed", source_input_sha256=hashes, gnina_ranking_sha256=ranking_digest,
                      runtime=json.loads((folder / "runtime.json").read_text()),
                      recipe_sha256=sha256(request), box_sha256=box_hash,
                      candidates=candidates, rejected=rejections,
                      clusters=[dict(row, rank=rank) for rank, row in enumerate(chosen, 1)])
    except failed as exc:
        result["message"] = str(exc)
        if predict_affinity and result["boltz_affinity"] == {"status": "unavailable"}:
            result["boltz_affinity"]["message"] = str(exc)
    staged = folder / CONSENSUS_FILE
    staged.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    staged.replace(analysis / CONSENSUS_FILE)
    return result


def candidate_paths(analysis, receipt, row):
    folder = receipt["candidate_folder"]
    if not folder.startswith("boltz-") or Path(folder).name != folder:
        raise ValueError("Invalid retained Boltz-2 candidate directory")
    stem = analysis / folder / f"model-{int(row['model'])}"
    ligand, receptor = stem.with_suffix(".sdf"), stem.with_suffix(".pdb")
    if any(not path.is_file() or analysis.resolve() not in path.resolve().parents
           or sha256(path) != row[key]
           for path, key in ((ligand, "ligand_sha256"), (receptor, "receptor_sha256"))):
        raise ValueError("The retained Boltz-2 ligand or receptor changed")
    return ligand, receptor


def read_consensus(analysis):
    """Use only candidates bound to the same retained Vina inputs and coordinates."""
    path = analysis / CONSENSUS_FILE
    if not path.is_file():
        return None, None
    try:
        receipt = json.loads(path.read_text())
        if receipt["status"] == "failed":
            return None, str(receipt["message"])
        if (receipt["schema_version"] != 1 or receipt["status"] != "completed"
                or sha256(analysis / RANKING_FILE) != receipt["gnina_ranking_sha256"]
                or input_hashes(analysis) != receipt["source_input_sha256"]):
            raise ValueError("The combined ranking no longer matches its retained Vina inputs")
        for row in receipt["candidates"]:
            candidate_paths(analysis, receipt, row)
        if not receipt["candidates"]:
            return None, "No Boltz-2 pose passed screening for this site. Showing the Vina + GNINA ranking."
        return receipt, None
    except (OSError, KeyError, TypeError, ValueError) as exc:
        return None, str(exc)
