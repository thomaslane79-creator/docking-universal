"""Local comparisons of a screened compound with retained experimental ligands."""

from collections import Counter
from itertools import combinations, product
from pathlib import Path

CORE_ATOMS = 12
CORE_FRACTION = 0.60
MAX_MATCHES = 16
HIGH_CORE_FRACTION = 0.90
HIGH_TANIMOTO = 0.80
POLICY = {
    "fingerprint": "Morgan radius 2, 2048 bits, neutralized parent without stereochemistry",
    "min_tanimoto": HIGH_TANIMOTO, "min_both_fractions": HIGH_CORE_FRACTION,
}
HEADING = "Experimental ligand matches"
GUIDANCE = ("The screened compound resembles or matches a retained experimental ligand. "
            "Check the reference before interpreting the result as a new finding. "
            f"Very high similarity means a compatible core of at least {CORE_ATOMS} heavy atoms covering "
            f"at least {HIGH_CORE_FRACTION:.0%} of each ligand or a Morgan fingerprint Tanimoto score of at least {HIGH_TANIMOTO:.2f}.")


class InsufficientCore(ValueError):
    """The common scaffold is below the placement threshold."""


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
        raise InsufficientCore("Shared scaffold is too small.")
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


def _ligand_features(molecule, uncharger, generator):
    """Keep prepared identity separate from the benchmark's achiral similarity."""
    from rdkit import Chem
    from rdkit.Chem import rdMolHash
    from rdkit.Chem.MolStandardize import rdMolStandardize

    clean = Chem.Mol(molecule)
    for atom in clean.GetAtoms():
        atom.SetAtomMapNum(0)
    exact = Chem.MolToSmiles(clean, isomericSmiles=True)
    connectivity = Chem.MolToSmiles(uncharger.uncharge(clean), isomericSmiles=False)
    parent = uncharger.uncharge(rdMolStandardize.FragmentParent(clean))
    Chem.RemoveStereochemistry(parent)
    graph = rdMolHash.MolHash(parent, rdMolHash.HashFunction.ElementGraph)
    return exact, connectivity, graph, generator.GetFingerprint(Chem.RemoveHs(parent))


def _similarity(query, template):
    from rdkit import DataStructs

    score = DataStructs.TanimotoSimilarity(query[3], template[3])
    if query[0] == template[0]:
        flag = "Exact match"
    elif query[1] == template[1]:
        flag = "Same normalized connectivity"
    elif query[2] == template[2]:
        flag = "Same heavy-atom connections"
    elif score >= HIGH_TANIMOTO:
        flag = "Very high similarity"
    else:
        flag = ""
    return {"tanimoto": score, "flag": flag, "exclude_from_guidance": query[1] == template[1]}


class LigandCheck:
    """Use the same identity and similarity rules in screening and template review."""

    def __init__(self, query):
        from rdkit.Chem import rdFingerprintGenerator
        from rdkit.Chem.MolStandardize import rdMolStandardize

        self.query = query
        self.uncharger = rdMolStandardize.Uncharger()
        self.generator = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
        self.features = _ligand_features(query, self.uncharger, self.generator)

    def compare(self, template):
        return _similarity(self.features, _ligand_features(template, self.uncharger, self.generator))

    def add_core(self, result, template, core):
        fraction = core / max(self.query.GetNumHeavyAtoms(), template.GetNumHeavyAtoms())
        result["shared_fraction"] = fraction
        if not result["flag"] and fraction >= HIGH_CORE_FRACTION:
            result["flag"] = "Very high similarity"

    def screen(self, template):
        result = self.compare(template)
        if result["flag"]:
            return result
        # Skip costly substructure searches when even a perfect element match
        # cannot reach the shared-core cutoff. This bound cannot reject a hit.
        def elements(mol):
            return Counter(a.GetAtomicNum() for a in mol.GetAtoms() if a.GetAtomicNum() > 1)
        possible = sum((elements(self.query) & elements(template)).values())
        required = HIGH_CORE_FRACTION * max(self.query.GetNumHeavyAtoms(), template.GetNumHeavyAtoms())
        if possible >= max(CORE_ATOMS, required):
            try:
                core, _ = _core_mappings(self.query, template)
            except InsufficientCore:
                pass
            except ValueError as exc:
                result["core_unavailable"] = str(exc)
            else:
                self.add_core(result, template, core)
        return result


def _references(protocol_path, protocol, boxes):
    """Use the deposited input and verified, contacting, same-box PDB evidence."""
    from docking_universal_bundle import resolve_locked_path
    from docking_universal_region import parse_box_config
    from .ligand_receptor_contacts import receptor_contacts
    from .reference_dock import _related_references, _verified

    artifacts = {
        resolve_locked_path(protocol_path, item["path"]): item["sha256"]
        for section in ("control_evidence", "protocol_evidence")
        for item in (protocol.get(section) or {}).get("artifacts", [])
    }
    for path, digest in artifacts.items():
        if path.parent.name == "00_inputs" and path.suffix.lower() == ".sdf":
            yield "Input", path.stem.removesuffix("_experimental"), path, digest
    if not (protocol.get("pdb_pocket_evidence") or {}).get("record"):
        return
    locked = protocol["locked_inputs"]
    receptor = resolve_locked_path(protocol_path, locked["receptor_pdb"])
    _verified(receptor, locked.get("receptor_pdb_sha256"))
    contacts = receptor_contacts(receptor)
    if contacts is None:
        raise ValueError("Receptor contacts could not be checked.")
    for region in boxes:
        box = parse_box_config(Path(region["box"]))
        site = region.get("box_label") or f"Site {region['site_number']}"
        for item in _related_references(protocol_path, protocol, region, box, artifacts, contacts):
            asset = item["chemistry"]
            yield site, item["label"], Path(asset["path"]), asset["sha256"]


def screen_ligand(ligand, protocol_path, protocol, boxes):
    """Record warnings without changing a score, placement, or run decision."""
    matches, issues, cache = [], [], {}
    check = None
    try:
        from rdkit import Chem
        from ..ligand_parent import docking_parent
        from .reference_dock import _molecule, _verified

        for site, label, path, digest in _references(protocol_path, protocol, boxes):
            if check is None:
                parent, _ = docking_parent(_molecule(ligand))
                check = LigandCheck(Chem.RemoveHs(parent))
            try:
                _verified(path, digest)
                if digest not in cache:
                    template = Chem.RemoveHs(_molecule(path))
                    if len(Chem.GetMolFrags(template)) != 1:
                        raise ValueError("Disconnected reference chemistry")
                    cache[digest] = check.screen(template)
                result = cache[digest]
                if result["flag"]:
                    matches.append(dict(site=site, ligand=label, sha256=digest, **result))
                if result.get("core_unavailable"):
                    issues.append(f"{label} · {result['core_unavailable']}")
            except (ValueError, RuntimeError, OSError) as exc:
                issues.append(f"{label} · {exc}")
    except (OSError, KeyError, TypeError, ImportError, ValueError, RuntimeError) as exc:
        issues.append(str(exc))
    return {"policy": POLICY, "checked": len(cache), "matches": matches, "issues": issues}


def warning_text(check):
    """Compact, consistent list for a table row, the GUI and each export."""
    groups = {}
    for match in (check or {}).get("matches", []):
        label = f"{match['site']} · {match['ligand']}"
        if match["flag"] == "Very high similarity":
            if match.get("shared_fraction") is not None:
                label += f" ({match['shared_fraction']:.1%} shared core)"
            elif match.get("tanimoto") is not None:
                label += f" (Tanimoto {match['tanimoto']:.3f})"
        groups.setdefault(match["flag"], []).append(label)
    lines = []
    for flag in ("Exact match", "Same normalized connectivity", "Same heavy-atom connections", "Very high similarity"):
        labels = groups.get(flag)
        if not labels:
            continue
        unique = list(dict.fromkeys(labels))
        more = f" and {len(unique)-3} more" if len(unique) > 3 else ""
        lines.append(f"{flag} · {', '.join(unique[:3])}{more}")
    return "\n".join(lines)


def report_rows(compounds):
    return [[row.get("compound_name") or row.get("compound_id"), row["ligand_warning"]]
            for row in compounds if row.get("ligand_warning")]
