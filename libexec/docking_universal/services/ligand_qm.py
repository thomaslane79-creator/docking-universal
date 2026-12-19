"""Optional local, single-point quantum charge analysis for an inspected ligand."""

import base64
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys


def charge_drawing(molecule):
    """Prepare the 2D bond drawing and atom positions in the scientific runtime."""
    from rdkit import Chem
    from rdkit.Chem import rdDepictor
    from rdkit.Chem.Draw import rdMolDraw2D

    molecule = Chem.Mol(molecule)
    rdDepictor.Compute2DCoords(molecule)
    drawer = rdMolDraw2D.MolDraw2DCairo(820, 493)
    options = drawer.drawOptions()
    options.noAtomLabels = True
    options.padding = 0.12
    options.useBWAtomPalette()
    drawer.DrawMolecule(molecule)
    drawer.FinishDrawing()
    centers = [drawer.GetDrawCoords(atom.GetIdx()) for atom in molecule.GetAtoms()]
    bond_lengths = [math.hypot(centers[bond.GetBeginAtomIdx()].x - centers[bond.GetEndAtomIdx()].x,
                               centers[bond.GetBeginAtomIdx()].y - centers[bond.GetEndAtomIdx()].y)
                    for bond in molecule.GetBonds()]
    return {
        "png": base64.b64encode(drawer.GetDrawingText()).decode("ascii"),
        "centers": [[pos.x, pos.y] for pos in centers],
        "atom_radius": min(34, min(bond_lengths, default=100) * 0.34),
    }


def write_ligand_potential_grid(atoms, path):
    """Write the vacuum potential of the QM partial point charges in volts."""
    import numpy as np

    points = np.asarray([atom["xyz"] for atom in atoms], dtype=float)
    charges = np.asarray([atom["charge_e"] for atom in atoms], dtype=float)
    if points.shape != (len(charges), 3) or not len(charges) or not (
            np.isfinite(points).all() and np.isfinite(charges).all()):
        raise ValueError("The QM charges have invalid coordinates or values.")

    origin = points.min(axis=0) - 5.0
    span = points.max(axis=0) + 5.0 - origin
    step = max(0.35, float(span.max()) / 75)
    counts = np.ceil(span / step).astype(int) + 1
    x, y, z = np.ix_(*(start + np.arange(size) * step for start, size in zip(origin, counts)))
    potential = np.zeros(tuple(counts))
    for (a, b, c), charge in zip(points, charges):
        distance2 = (x - a)**2 + (y - b)**2 + (z - c)**2
        # Regularize grid points inside atoms. The displayed surface is farther out.
        potential += (14.399645 * charge) / np.sqrt(np.maximum(distance2, 0.25**2))

    size = " ".join(map(str, counts))
    start = " ".join(f"{value:.9g}" for value in origin)
    with Path(path).open("w", encoding="ascii") as stream:
        stream.write(
            f"object 1 class gridpositions counts {size}\n"
            f"origin {start}\n"
            f"delta {step:.9g} 0 0\ndelta 0 {step:.9g} 0\ndelta 0 0 {step:.9g}\n"
            f"object 2 class gridconnections counts {size}\n"
            f"object 3 class array type double rank 0 items {potential.size} data follows\n"
        )
        np.savetxt(stream, potential.reshape(-1), fmt="%.7g")
        stream.write(
            'attribute "dep" string "positions"\n'
            'object "ligand potential" class field\n'
            'component "positions" value 1\n'
            'component "connections" value 2\n'
            'component "data" value 3\n'
        )


def calculate(request):
    from rdkit import Chem
    from rdkit.Chem import AllChem

    from .molecule_inspection import molecule_for_entry
    from ..ligand_parent import docking_parent
    from ..sdf_io import read_sdf

    pose_digest = None
    if request.get("pose_path"):
        path = Path(request["pose_path"])
        pose_digest = sha256(path.read_bytes()).hexdigest()
        if request.get("expected_pose_sha256", pose_digest) != pose_digest:
            raise ValueError("The selected pose changed before the calculation started.")
        molecules = list(read_sdf(path, removeHs=False))
        if sha256(path.read_bytes()).hexdigest() != pose_digest:
            raise ValueError("The selected pose changed while the calculation was setting up.")
        if len(molecules) != 1 or molecules[0] is None:
            raise ValueError("The selected pose could not be read as one molecule.")
        molecule, geometry = molecules[0], "Retained ligand coordinates"
    elif request.get("analysis_path"):
        path = Path(request["analysis_path"]) / "all_poses.sdf"
        molecule = next((mol for index, mol in enumerate(read_sdf(path, removeHs=False), 1)
                         if index == request["pose_id"]), None)
        if molecule is None:
            raise ValueError("The selected pose does not have readable saved coordinates.")
        geometry = "Retained docked pose"
    else:
        entry = request["entry"]
        if entry.get("kind") == "whole":
            raise ValueError("Select an individual molecule.")
        molecule = molecule_for_entry(entry)
        if entry.get("origin") != "input":
            molecule, _ = docking_parent(molecule)
        geometry = "Supplied coordinates"

    if len(Chem.GetMolFrags(molecule)) != 1:
        raise ValueError("QM charge calculation requires a connected molecule.")
    if request.get("entry", {}).get("origin") == "input":
        # Component drawings can contain chemically defined but unresolved atoms.
        molecule.RemoveAllConformers()
    if molecule.GetNumConformers() and molecule.GetConformer().Is3D():
        molecule = Chem.AddHs(molecule, addCoords=True)
    else:
        if request.get("pose_path") or request.get("analysis_path"):
            raise ValueError("The retained pose does not have 3D coordinates.")
        molecule = Chem.AddHs(molecule)
        params = AllChem.ETKDGv3()
        params.randomSeed = 20261217
        if AllChem.EmbedMolecule(molecule, params) < 0:
            raise ValueError("A 3D conformer could not be generated for QM analysis.")
        if AllChem.MMFFHasAllMoleculeParams(molecule):
            AllChem.MMFFOptimizeMolecule(molecule)
            geometry = "Generated ETKDG conformer, optimized with MMFF94"
        elif AllChem.UFFHasAllMoleculeParams(molecule):
            AllChem.UFFOptimizeMolecule(molecule)
            geometry = "Generated ETKDG conformer, optimized with UFF"
        else:
            geometry = "Generated ETKDG conformer"

    if molecule.GetNumAtoms() > 160:
        raise ValueError("This local QM method supports at most 160 atoms, including hydrogens.")
    net_charge = Chem.GetFormalCharge(molecule)
    if sum(atom.GetAtomicNum() for atom in molecule.GetAtoms()) % 2 != net_charge % 2 or any(
        atom.GetNumRadicalElectrons() for atom in molecule.GetAtoms()
    ):
        raise ValueError("The local QM method requires a closed-shell molecule.")

    dependency_path = os.environ.get("DOCKING_UNIVERSAL_QM_PATH")
    if dependency_path:
        sys.path.insert(0, dependency_path)
    try:
        import numpy as np
        import pyscf
        from pyscf import gto, lo, scf
    except ImportError as exc:
        raise RuntimeError("QM charges require PySCF in the scientific Python environment.") from exc

    xyz = molecule.GetConformer().GetPositions()
    if not np.isfinite(xyz).all():
        raise ValueError("The selected coordinates contain invalid values.")
    pyscf.lib.num_threads(1)
    atoms = [(atom.GetSymbol(), xyz[atom.GetIdx()]) for atom in molecule.GetAtoms()]
    system = gto.M(atom=atoms, unit="Angstrom", basis="6-31g*", charge=net_charge, spin=0,
                   verbose=0, max_memory=640)
    hf = scf.RHF(system).density_fit(auxbasis="def2-universal-jkfit")
    hf.conv_tol = 1e-9
    hf.kernel()
    if not hf.converged:
        raise RuntimeError("The quantum calculation did not converge.")
    iaos = lo.iao.iao(system, hf.mo_coeff[:, hf.mo_occ > 0])
    iaos = lo.orth.vec_lowdin(iaos, hf.get_ovlp())
    _, charges = lo.iao.fast_iao_mullikan_pop(system, hf.make_rdm1(), iaos, verbose=0)
    if not np.isfinite(charges).all() or abs(charges.sum() - net_charge) > 1e-6:
        raise RuntimeError("The computed charges did not sum to the molecule's formal charge.")
    mol_block = Chem.MolToMolBlock(molecule)
    try:
        drawing = charge_drawing(molecule)
    except (RuntimeError, ValueError, ImportError) as exc:
        drawing = {"error": str(exc)}
    return {
        "drawing": drawing,
        "method": "DF-RHF/6-31G* with IAO population analysis",
        "pyscf_version": pyscf.__version__,
        "geometry": geometry,
        "geometry_sha256": sha256(mol_block.encode()).hexdigest(),
        "mol_block": mol_block,
        "pose_sha256": pose_digest,
        "smiles": Chem.MolToSmiles(Chem.RemoveHs(molecule), isomericSmiles=True),
        "formal_charge_e": net_charge,
        "atoms": [
            {"index": atom.GetIdx() + 1, "element": atom.GetSymbol(),
             "xyz": xyz[atom.GetIdx()].tolist(), "charge_e": float(charges[atom.GetIdx()])}
            for atom in molecule.GetAtoms()
        ],
    }


def main():
    try:
        request = json.load(sys.stdin)
        print(json.dumps({"status": "completed", **calculate(request)}, allow_nan=False))
    except Exception as exc:
        print(json.dumps({"status": "failed", "message": str(exc)}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
