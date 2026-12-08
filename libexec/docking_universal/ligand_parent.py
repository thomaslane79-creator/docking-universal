"""Select a single docking compound before 3D generation or atom mapping."""
from functools import lru_cache
import re


@lru_cache(maxsize=1)
def _salt_queries():
    from rdkit.Chem.SaltRemover import SaltRemover
    # Match a complete disconnected fragment. A bonded group is part of the
    # ligand even when it resembles a counterion.
    return tuple(SaltRemover().salts)


def docking_parent(molecule):
    """Return one connected parent and an audit of any discarded fragments."""
    from rdkit import Chem

    fragments = Chem.GetMolFrags(molecule, asMols=True)
    parent = molecule
    removed = []
    if len(fragments) > 1:
        candidates = []
        for fragment in fragments:
            heavy = Chem.RemoveHs(fragment)
            if any(query.GetNumAtoms() == heavy.GetNumAtoms()
                   and heavy.HasSubstructMatch(query) for query in _salt_queries()):
                removed.append({'smiles': Chem.MolToSmiles(heavy),
                                'heavy_atoms': heavy.GetNumHeavyAtoms()})
            else:
                candidates.append(fragment)
        if len(candidates) != 1:
            raise ValueError('Cannot identify one docking compound after removing recognized salts. '
                             'Separate the components into individual ligand records and retry.')
        parent = candidates[0]
        for name, value in molecule.GetPropsAsDict(includePrivate=True, includeComputed=False).items():
            parent.SetProp(name, str(value))

    audit = {'input_heavy_atoms': molecule.GetNumHeavyAtoms(),
             'parent_heavy_atoms': parent.GetNumHeavyAtoms(),
             'removed_fragments': removed}
    return parent, audit


def salt_summary(audit):
    removed = audit['removed_fragments']
    if not removed:
        return ''
    return (f"Removed {len(removed)} disconnected salt fragment(s). "
            f"Heavy atoms: {audit['input_heavy_atoms']} input, "
            f"{audit['parent_heavy_atoms']} in the docking parent.")


def verify_state_scaffold(parent, state, state_number):
    """Use the surviving atom-map IDs to verify atoms and heavy connectivity."""
    def graph(molecule):
        atoms = {a.GetIdx(): (a.GetAtomMapNum(), a.GetAtomicNum(), a.GetIsotope())
                 for a in molecule.GetAtoms() if a.GetAtomicNum() > 1}
        elements = {mapping: (element, isotope) for mapping, element, isotope in atoms.values()}
        bonds = {tuple(sorted((atoms[b.GetBeginAtomIdx()][0], atoms[b.GetEndAtomIdx()][0])))
                 for b in molecule.GetBonds()
                 if b.GetBeginAtomIdx() in atoms and b.GetEndAtomIdx() in atoms}
        return len(atoms), elements, bonds

    expected, parent_atoms, parent_bonds = graph(parent)
    observed, state_atoms, state_bonds = graph(state)
    if observed != expected:
        raise ValueError(f'Chemical state {state_number} has {observed} heavy atoms; '
                         f'the docking parent has {expected}. Docking was not started.')
    if len(state_atoms) == observed and state_atoms == parent_atoms and state_bonds == parent_bonds:
        return
    # MolScrub's reaction templates can replace atoms and drop map labels.
    # Match heavy connectivity without using bond orders, which can change
    # during tautomer enumeration. Constrain every map label that survived.
    from rdkit import Chem

    def scaffold(molecule, query):
        result = Chem.RWMol()
        indices = {}
        originals = []
        for atom in molecule.GetAtoms():
            if atom.GetAtomicNum() <= 1:
                continue
            element, atom_map = atom.GetAtomicNum(), atom.GetAtomMapNum()
            if query:
                label = str(atom_map) if atom_map else ''
                node = Chem.AtomFromSmarts(f'[{label}#{element}]')
            else:
                node = Chem.Atom(element)
                node.SetIsotope(atom_map)
            indices[atom.GetIdx()] = result.AddAtom(node)
            originals.append(atom)
        for bond in molecule.GetBonds():
            first, second = bond.GetBeginAtomIdx(), bond.GetEndAtomIdx()
            if first in indices and second in indices:
                result.AddBond(indices[first], indices[second], Chem.BondType.SINGLE)
        return result, originals

    target, parent_originals = scaffold(parent, False)
    query, state_originals = scaffold(state, True)
    if target.GetNumBonds() == query.GetNumBonds():
        for match in target.GetSubstructMatches(query, uniquify=False):
            if all(atom.GetIsotope() == parent_originals[index].GetIsotope()
                   for atom, index in zip(state_originals, match)):
                for atom, index in zip(state_originals, match):
                    atom.SetAtomMapNum(parent_originals[index].GetAtomMapNum())
                return
    raise ValueError(f'Chemical state {state_number} does not preserve the docking parent '
                     'heavy-atom mapping and connectivity. Docking was not started.')


def pdbqt_heavy_atom_count(pdbqt):
    """Exclude hydrogen and Meeko's nonphysical macrocycle glue atoms."""
    count = 0
    for line in pdbqt.splitlines():
        if line.startswith(('ATOM  ', 'HETATM')):
            atom_type = line[77:].strip()
            if not atom_type:
                raise ValueError('A ligand PDBQT atom has no docking atom type.')
            if atom_type not in {'H', 'HD', 'HS'} and not re.fullmatch(r'G[0-9]+', atom_type):
                count += 1
    return count
