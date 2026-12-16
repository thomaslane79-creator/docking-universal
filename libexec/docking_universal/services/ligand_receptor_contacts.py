"""Require transferred ligand evidence to contact receptor atoms in the input frame."""

from __future__ import annotations

from functools import lru_cache
from itertools import product
from math import dist, floor, isfinite
from pathlib import Path

CONTACT_DISTANCE_ANGSTROM = 4.0
_NEIGHBORS = tuple(product((-1, 0, 1), repeat=3))
_RECEPTOR_KINDS = ("prepared_receptor_structure", "site_review_receptor_structure", "normalized_receptor_input")


def _cell(point):
    return tuple(floor(value / CONTACT_DISTANCE_ANGSTROM) for value in point)


class ReceptorContacts:
    """Index retained polymer heavy atoms for repeated local contact checks."""

    def __init__(self, pdb_text):
        lines = pdb_text.splitlines()
        modified = {(line[16:17], line[18:23].strip()) for line in lines if line.startswith("MODRES")}
        self._cells = {}
        for line in lines:
            if line.startswith("ENDMDL"):
                break
            if not (line.startswith("ATOM  ") or (
                line.startswith("HETATM") and (line[21:22], line[22:27].strip()) in modified
            )):
                continue
            element = line[76:78].strip().upper() or line[12:16].strip().lstrip("0123456789")[:1].upper()
            if element in {"H", "D"}:
                continue
            try:
                point = tuple(float(line[start:start + 8]) for start in (30, 38, 46))
            except ValueError:
                continue
            if all(isfinite(value) for value in point):
                self._cells.setdefault(_cell(point), []).append(point)

    def touches(self, points):
        for point in points:
            if not all(isfinite(value) for value in point):
                continue
            x, y, z = _cell(point)
            for dx, dy, dz in _NEIGHBORS:
                if any(dist(point, atom) <= CONTACT_DISTANCE_ANGSTROM
                       for atom in self._cells.get((x + dx, y + dy, z + dz), ())):
                    return True
        return False

    @property
    def has_polymer_atoms(self):
        return bool(self._cells)

    def touches_file(self, path):
        try:
            path = Path(path).resolve()
            info = path.stat()
            return _file_contact(self, path, info.st_mtime_ns, info.st_size)
        except (OSError, TypeError, ValueError):
            return False


@lru_cache(maxsize=4096)
def _file_contact(contacts, path, _modified, _size):
    from ..pocket_sites import ligand_coordinates

    return contacts.touches(ligand_coordinates(path))


@lru_cache(maxsize=8)
def _read_receptor(path, _modified, _size):
    return ReceptorContacts(path.read_text(errors="replace"))


def receptor_contacts(path):
    if path:
        try:
            path = Path(path).resolve()
            info = path.stat()
            contacts = _read_receptor(path, info.st_mtime_ns, info.st_size)
            return contacts if contacts.has_polymer_atoms else None
        except (OSError, ValueError):
            pass
    return None


def study_receptor_contacts(state):
    artifacts = getattr(state, "artifacts", ())
    for kind in _RECEPTOR_KINDS:
        for artifact in reversed(artifacts):
            if artifact.kind == kind:
                contacts = receptor_contacts(artifact.path)
                if contacts is not None:
                    return contacts
    return None


def filter_observations(contacts, observations):
    if contacts is None:
        return observations
    return [item for item in observations if contacts.touches_file(item.get("aligned_ligand_pdb"))]


def filter_candidate_evidence(candidate, contacts):
    """Project older evidence onto the displayed receptor without changing saved files."""
    evidence = candidate.get("evidence") or {}
    record = evidence.get("experimental_ligand_evidence")
    if not record or contacts is None:
        return candidate
    observations = record.get("observations") or []
    supporting = record.get("supporting_components") or {}
    components = supporting.get("observations") or []
    retained = filter_observations(contacts, observations)
    retained_components = filter_observations(contacts, components)
    if len(retained) == len(observations) and len(retained_components) == len(components):
        return candidate
    counts = {}
    for item in retained:
        category = item.get("evidence_class") or "unclassified"
        counts[category] = counts.get(category, 0) + 1
    rmsds = [item["ca_rmsd_angstrom"] for item in retained if isinstance(item.get("ca_rmsd_angstrom"), (float, int))]
    filtered = {
        **record, "observations": retained, "observation_count": len(retained),
        "pdb_entry_count": len({item["entry"] for item in retained if item.get("entry")}),
        "ligand_count": len({item["ligand"] for item in retained if item.get("ligand")}),
        "evidence_class_counts": counts, "minimum_ca_rmsd_angstrom": min(rmsds, default=None),
        "maximum_ca_rmsd_angstrom": max(rmsds, default=None),
        "supporting_components": {**supporting, "observations": retained_components,
                                  "observation_count": len(retained_components)},
    }
    return {**candidate, "evidence": {**evidence, "experimental_ligand_evidence": filtered,
                                     "off_receptor_observations_excluded":
                                         len(observations) + len(components) - len(retained) - len(retained_components)}}


def filter_retained_evidence(record, evidence_root, contacts):
    """Validate older evidence records before reusing their existing site geometries."""
    if contacts is None or not record:
        return record
    evidence_root = Path(evidence_root)

    def touches(row):
        value = row.get("aligned_ligand_pdb")
        if not isinstance(value, (str, Path)) or not value:
            return False
        path = evidence_root / value
        if not path.is_file() and not Path(value).is_absolute():
            # Portable protocol bundles may flatten files into their evidence folder.
            path = evidence_root / Path(value).name
        return contacts.touches_file(path)

    groups = []
    for group in record.get("ligand_site_groups") or []:
        members = group.get("members") or []
        retained = [item for item in members if touches(item)]
        if not retained:
            continue
        if len(retained) == len(members):
            groups.append(group)
            continue
        reduced = {**group, "members": retained, "member_count": len(retained)}
        if not touches(group.get("representative_ligand") or {}):
            reduced["representative_ligand"] = max(retained, key=lambda item: item.get("ligand_heavy_atom_count") or 0)
        matches = {}
        for item in retained:
            pocket = item.get("matched_cavity")
            if pocket is not None:
                matches[str(pocket)] = matches.get(str(pocket), 0) + 1
        reduced["matched_cavity_counts"] = matches
        for key in ("pocket_recovery", "fpocket_recovery"):
            recovery = group.get(key)
            if recovery and str(recovery.get("best_matching_pocket")) not in matches:
                reduced[key] = {**recovery, "best_matching_pocket": None, "status": "not_recovered",
                                "supporting_pose_fraction": 0.0}
        groups.append(reduced)
    return {**record, "evidence": [row for row in record.get("evidence") or [] if touches(row)],
            "ligand_site_groups": groups}
