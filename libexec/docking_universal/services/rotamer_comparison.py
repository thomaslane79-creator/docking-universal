"""Compare retained side chains in the coordinate frame of a Boltz-2 pose."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..conformational_evidence import CHI_ATOMS, _circular_difference, _dihedral
from ..protocol_finalization import sha256
from ..sdf_io import read_sdf
from .boltz_consensus import RESIDUE_NAMES


NEAR_LIGAND_ANGSTROM = 5.0
MIN_ROTAMER_SHIFT_DEGREES = 45.0
ROTAMER_CENTERS = (-60.0, 60.0, 180.0)
NON_SIDE_CHAIN = {'N', 'C', 'O', 'OXT'}
EXTRA_CHI = {
    'ARG': (('CB', 'CG', 'CD', 'NE'),),
    'LYS': (('CB', 'CG', 'CD', 'CE'), ('CG', 'CD', 'CE', 'NZ')),
    'MET': (('CB', 'CG', 'SD', 'CE'),),
}
EQUIVALENT_TERMINALS = {'VAL': {'CG1': 'CG2'}, 'LEU': {'CD1': 'CD2'}}


@dataclass(frozen=True)
class SideChainChange:
    chain: str
    number: str
    name: str
    modeled: bool
    chi_changes: tuple
    study_atoms: tuple
    boltz_atoms: tuple

    @property
    def key(self):
        return self.chain, self.number

    @property
    def label(self):
        identity = f'{self.name} {self.chain or "blank chain"}:{self.number}'
        return f'{identity} · Modeled' if self.modeled else identity


def _read_protein(path):
    """Read one PDB model and choose a single alternate per residue."""
    residues = {}
    for line in Path(path).read_text().splitlines():
        if line.startswith('ENDMDL'):
            break
        if not line.startswith('ATOM  '):
            continue
        atom_name = line[12:16].strip()
        element = line[76:78].strip() or atom_name.lstrip('0123456789')[:1]
        if element.upper() in {'H', 'D'}:
            continue
        identity = (line[21:22].strip(), line[22:27].strip(), line[17:20].strip())
        alt = line[16:17].strip()
        xyz = np.array([float(line[start:start + 8]) for start in (30, 38, 46)])
        if not np.isfinite(xyz).all():
            raise ValueError('A retained receptor atom has nonfinite coordinates.')
        variants = residues.setdefault(identity, {})
        atoms = variants.setdefault(alt, {})
        if atom_name in atoms:
            raise ValueError('The retained receptor has ambiguous duplicate protein atoms.')
        atoms[atom_name] = (xyz, line)
    protein = {}
    for (chain, number, name), variants in residues.items():
        identity = (chain, number)
        if identity in protein:
            raise ValueError('The retained receptor has ambiguous residue identities.')
        options = [alt for alt in variants if alt]
        major = min(options, key=lambda alt: (
            -sum(float(line[54:60].strip() or 0) for _, line in variants[alt].values())
            / len(variants[alt]), alt,
        ), default='')
        protein[identity] = (RESIDUE_NAMES.get(name, name),
                             {**variants.get('', {}), **variants.get(major, {})})
    return protein


def _verified_observed(study, observed_sources):
    """Use verified deposited coordinates that still match the study frame."""
    for path, expected_hash in observed_sources:
        try:
            if not expected_hash or sha256(Path(path)) != expected_hash:
                continue
            observed = _read_protein(path)
        except (OSError, ValueError):
            continue
        distances = []
        for identity, (name, atoms) in study.items():
            original_name, original = observed.get(identity, (None, {}))
            if name == original_name and 'CA' in atoms and 'CA' in original:
                distances.append(np.linalg.norm(atoms['CA'][0] - original['CA'][0]))
        retained_ca_count = sum('CA' in atoms for _, atoms in study.values())
        if len(distances) >= 6 and sum(d <= .75 for d in distances) >= .9 * retained_ca_count:
            return observed
    return None


def _angle(names, atoms):
    if not all(name in atoms for name in names):
        return None
    points = [atoms[name][0] for name in names]
    segments = np.diff(points, axis=0)
    if any(np.linalg.norm(np.cross(a, b)) < 1e-6 for a, b in zip(segments, segments[1:])):
        return None
    return _dihedral(points)


def _rotamer(angle):
    return min(ROTAMER_CENTERS, key=lambda center: _circular_difference(angle, center))


def _chi_changes(name, study, boltz):
    if name == 'PRO':
        return ()  # A ring-puckering change is a different comparison.
    result = []
    for index, names in enumerate(CHI_ATOMS.get(name, ()) + EXTRA_CHI.get(name, ()), 1):
        reference, predicted = _angle(names, study), _angle(names, boltz)
        if reference is None or predicted is None:
            continue
        alternate_name = EQUIVALENT_TERMINALS.get(name, {}).get(names[-1])
        alternate = _angle((*names[:-1], alternate_name), boltz) if alternate_name else None
        if alternate is not None and _circular_difference(reference, alternate) < _circular_difference(reference, predicted):
            predicted = alternate
        if (_rotamer(reference) != _rotamer(predicted)
                and _circular_difference(reference, predicted) >= MIN_ROTAMER_SHIFT_DEGREES):
            result.append((index, round(reference), round(predicted)))
    return tuple(result)


def _side_chain_records(atoms):
    # Keep the C-alpha connection, but omit the rest of the backbone.
    return tuple(line[:16] + ' ' + line[17:] for key, (_, line) in atoms.items() if key not in NON_SIDE_CHAIN)


def compare_side_chains(study_path, boltz_path, ligand_path, *, observed_sources=()):
    study = _read_protein(study_path)
    boltz = _read_protein(boltz_path)
    observed = _verified_observed(study, observed_sources)
    molecule = next(iter(read_sdf(ligand_path, removeHs=True)), None)
    if molecule is None or not molecule.GetNumConformers() or not study or not boltz:
        raise ValueError('Comparison requires the retained ligand and both protein structures.')
    xyz = molecule.GetConformer().GetPositions()[
        [atom.GetIdx() for atom in molecule.GetAtoms() if atom.GetAtomicNum() > 1]]
    if not len(xyz) or not np.isfinite(xyz).all():
        raise ValueError('The retained pose has no usable heavy-atom coordinates.')
    low, high = xyz.min(axis=0) - NEAR_LIGAND_ANGSTROM, xyz.max(axis=0) + NEAR_LIGAND_ANGSTROM
    changes = []
    for (chain, number), (name, predicted) in boltz.items():
        points = np.array([point for point, _ in predicted.values()])
        nearby = points[np.all((points >= low) & (points <= high), axis=1)]
        if not len(nearby) or not np.any(np.linalg.norm(nearby[:, None] - xyz, axis=-1) <= NEAR_LIGAND_ANGSTROM):
            continue
        study_name, retained = study.get((chain, number), (name, {}))
        if study_name != name:
            continue
        source_name, source = (observed if observed is not None else study).get((chain, number), (name, {}))
        if source_name != name:
            continue
        displayed_study = {atom: value for atom, value in retained.items() if atom in source}
        modeled = bool(set(predicted) - set(source) - {'OXT'})
        differences = () if modeled else _chi_changes(name, displayed_study, predicted)
        if modeled or differences:
            changes.append(SideChainChange(chain, number, name, modeled, differences,
                                          _side_chain_records(displayed_study), _side_chain_records(predicted)))
    return tuple(changes)
