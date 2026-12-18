"""Optional local, single-point quantum charge analysis for an inspected ligand."""

from hashlib import sha256
import json
import os
from pathlib import Path
import sys


def calculate(request):
    from rdkit import Chem
    from rdkit.Chem import AllChem

    from .molecule_inspection import molecule_for_entry
    from ..ligand_parent import docking_parent
    from ..sdf_io import read_sdf

    if request.get("pose_path"):
        path = Path(request["pose_path"])
        molecules = list(read_sdf(path, removeHs=False))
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
    return {
        "method": "DF-RHF/6-31G* with IAO population analysis",
        "pyscf_version": pyscf.__version__,
        "geometry": geometry,
        "geometry_sha256": sha256(Chem.MolToMolBlock(molecule).encode()).hexdigest(),
        "smiles": Chem.MolToSmiles(Chem.RemoveHs(molecule), isomericSmiles=True),
        "formal_charge_e": net_charge,
        "atoms": [
            {"index": atom.GetIdx() + 1, "element": atom.GetSymbol(), "charge_e": float(charges[atom.GetIdx()])}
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
