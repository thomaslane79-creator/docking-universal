"""One selectable site for duplicate proposals, with exact source geometries.

This is presentation/decision consolidation, never a new box calculation.
Only hash-verified boxes in the same receptor frame may be grouped. Already
approved studies are immutable; older pending decisions are projected on read
and sealed by the existing explicit approval transaction.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import gzip
import re
from dataclasses import replace
from pathlib import Path

from docking_universal_box_candidates import config_geometry

from .models import record_to_dict
from .pocket_metadata import region_prediction


def _verified_geometry(artifact):
    path = Path(artifact.path)
    if not artifact.sha256 or hashlib.sha256(path.read_bytes()).hexdigest() != artifact.sha256:
        raise ValueError('Retained docking box changed: ' + artifact.id)
    geometry = config_geometry(path)
    if len(geometry) != 6 or not all(math.isfinite(v) for v in geometry.values()) or any(
            geometry['size_' + axis] <= 0 for axis in 'xyz'):
        raise ValueError('Invalid retained docking box: ' + artifact.id)
    return geometry


def volume_overlap(left, right):
    """Intersection as a fraction of each box (not IoU or a center cutoff)."""
    intersection = 1.
    for axis in 'xyz':
        intersection *= max(0., min(left['center_' + axis] + left['size_' + axis] / 2,
                                   right['center_' + axis] + right['size_' + axis] / 2)
                            - max(left['center_' + axis] - left['size_' + axis] / 2,
                                  right['center_' + axis] - right['size_' + axis] / 2))
    return tuple(intersection / math.prod(g['size_' + axis] for axis in 'xyz') for g in (left, right))


def _frame(candidate):
    evidence = candidate.get('evidence') or {}
    # Missing values share the enclosing study's receptor frame. An explicit
    # variant may never be merged with that default or a different variant.
    keys = ('receptor_state', 'receptor_state_id', 'receptor_artifact_id',
            'receptor_sha256', 'coordinate_frame')
    return json.dumps({k: evidence.get(k, candidate.get(k)) for k in keys}, sort_keys=True)


def ligand_coordinates(path):
    """Read one retained PDB ligand's complete finite heavy-atom coordinates."""
    points, identities = [], set()
    for line in Path(path).read_text().splitlines():
        if not line.startswith(('ATOM  ', 'HETATM')):
            continue
        element = line[76:78].strip().upper() or line[12:16].strip().lstrip('0123456789')[:1].upper()
        if element in {'H', 'D'}:
            continue
        identities.add((line[17:20], line[21:27]))
        point = tuple(float(line[i:i+8]) for i in (30, 38, 46))
        if not all(math.isfinite(v) for v in point):
            raise ValueError('Nonfinite experimental ligand coordinates')
        points.append(point)
    if not points or len(identities) != 1:
        raise ValueError('Experimental evidence must identify one complete ligand instance')
    return points


def ligand_fits(points, geometry):
    return all(abs(v - geometry['center_' + axis]) <= geometry['size_' + axis] / 2
               for point in points for axis, v in zip('xyz', point))


_GRID_CACHE = {}


def _verified_pocket_grids(state):
    """Use only the grid bound to the retained receptor and predictions."""
    from .services.pocket_space import inputs, cached
    try:
        record = inputs(state)
        if not record:
            return {}
        manifest_path = Path(record['cache']) / 'manifest.json'
        if not manifest_path.is_file():
            return {}
        grid_path = Path(json.loads(manifest_path.read_text())['grid'])
        key = (str(manifest_path), manifest_path.stat().st_mtime_ns,
               Path(record['receptor']).stat().st_mtime_ns, Path(record['predictions']).stat().st_mtime_ns,
               grid_path.stat().st_mtime_ns, grid_path.stat().st_size)
        if key in _GRID_CACHE:
            return _GRID_CACHE[key]
        manifest = cached(record)
        if not manifest:
            return {}
        points = {}
        with gzip.open(manifest['grid'], 'rt') as handle:
            for line in handle:
                if line.startswith(('ATOM  ', 'HETATM')):
                    rank = int(line[22:26])
                    points.setdefault('P' + str(rank), []).append(
                        tuple(float(line[i:i + 8]) for i in (30, 38, 46)))
        if len(_GRID_CACHE) >= 4:
            _GRID_CACHE.pop(next(iter(_GRID_CACHE)))
        _GRID_CACHE[key] = points
        return points
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _pocket_regions_compatible(left, right, geometries, grids):
    """Shared ligand in large boxes does not establish common pocket space."""
    a, b = left['id'], right['id']
    if not (re.fullmatch(r'P\d+', a) and re.fullmatch(r'P\d+', b)):
        return True
    if grids:
        return bool(grids.get(a) and grids.get(b) and
                    any(ligand_fits([point], geometries[b]) for point in grids[a]) and
                    any(ligand_fits([point], geometries[a]) for point in grids[b]))
    # If a grid has not been generated, reject the obvious case where a
    # predicted pocket's center lies outside the other original box.
    return all(ligand_fits([tuple(geometries[x]['center_' + axis] for axis in 'xyz')], geometries[y])
               for x, y in ((a, b), (b, a)))


def candidate_ligands(state, candidate, geometry):
    """Verified local/related observations that completely fit their own box."""
    from .services.pocket_review import candidate_with_input_ligand_evidence
    from .services.molecule_inspection import is_supporting_component_observation
    evidence = candidate_with_input_ligand_evidence(state, candidate, boundary_tolerance=0., include_box_related=False)['evidence']
    local = (evidence.get('input_ligand_evidence') or {}).get('observations') or []
    related = (evidence.get('experimental_ligand_evidence') or {}).get('observations') or []
    assets = {str(Path(a.path).resolve()): a for a in state.artifacts}
    records = {}
    for observation in local + related:
        if is_supporting_component_observation(observation):
            continue  # Supporting components do not justify merging ligand-defined sites.
        try:
            path = Path(observation['aligned_ligand_pdb']).resolve()
            asset = assets[str(path)]
            content = path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            if not asset.sha256 or digest != asset.sha256:
                continue
            points = ligand_coordinates(path)
            if not ligand_fits(points, geometry):
                continue
            key = str(observation.get('source_ligand_id') or path) + '/' + digest
            records[key] = {'path': str(path), 'sha256': digest, 'heavy_atom_count': len(points),
                            'observation': copy.deepcopy(observation), 'points': points}
        except (OSError, KeyError, ValueError):
            continue
    return records


def experimental_site_choices(state, decision):
    """Compare distinct, retained binding-site observations for the pending review."""
    from .services.ligand_receptor_contacts import study_receptor_contacts
    from .services.pocket_review import _other_input_ligands

    contacts = study_receptor_contacts(state)
    if contacts is None or len(decision.options) < 2:
        return {}
    candidates = state.workflow_data.get('pocket_candidates') or []
    allowed = {option.value for option in decision.options}
    artifacts = {artifact.id: artifact for artifact in state.artifacts}
    deposited = _other_input_ligands(state, selected=None)
    tiers = {'input_structure': 2, 'same_protein': 2, 'exact_sequence_match': 2,
             'close_structural_homolog': 1}
    by_site = {}
    by_observation = {}
    for candidate in candidates:
        identity = candidate['id']
        if identity not in allowed:
            continue
        try:
            geometry = _verified_geometry(artifacts[candidate['box_artifact_id']])
        except (OSError, KeyError, ValueError):
            continue
        observations = [record['observation'] for record in candidate_ligands(state, candidate, geometry).values()]
        observations.extend(observation for points, observation in deposited if ligand_fits(points, geometry))
        for observation in observations:
            tier = tiers.get(observation.get('evidence_class'))
            path = observation.get('aligned_ligand_pdb')
            if not tier or not path or not contacts.touches_file(path):
                continue
            key = observation.get('source_ligand_id') or path
            by_observation.setdefault(key, set()).add(identity)
            fit = observation.get('ca_rmsd_angstrom')
            if not isinstance(fit, (int, float)) or not math.isfinite(fit) or fit < 0:
                fit = None
            # A deposited observation is in the input frame already.
            if observation.get('evidence_class') == 'input_structure':
                fit = 0.0
            record = (tier, observation.get('entry'), observation.get('ligand'), fit)
            by_site.setdefault(identity, {})[key] = record
    return {site: distinct for site, records in by_site.items()
            if (distinct := tuple(record for key, record in records.items() if len(by_observation[key]) == 1))}


def consolidate_site_candidates(state, *, approved_ids=()):
    """Return copied candidate records plus a lossless grouping receipt."""
    originals = state.workflow_data.get('pocket_candidates') or []
    if any((c.get('evidence') or {}).get('site_group') for c in originals):
        return originals, None
    artifacts = {a.id: a for a in state.artifacts}
    approved_ids = set(approved_ids)
    geometries, ligands = {}, {}
    grids = _verified_pocket_grids(state)
    for candidate in originals:
        identity = candidate['id']
        try:
            geometries[identity] = _verified_geometry(artifacts[candidate['box_artifact_id']])
        except (OSError, KeyError, ValueError):
            continue  # Missing/unverified assets cannot justify consolidation.
        # A related ligand may be assigned to one candidate while fitting
        # several boxes. Compare every retained observation in the same frame.
        ligands[identity] = candidate_ligands(state, candidate, geometries[identity])

    def relationship(left, right):
        a, b = left['id'], right['id']
        if a not in geometries or b not in geometries or _frame(left) != _frame(right):
            return None
        if a in approved_ids and b in approved_ids:
            return None  # Two historically approved calculation boxes stay identifiable.
        # Two separately reviewed reference anchors retain separate authority.
        if all((c.get('evidence') or {}).get('reviewed_incomplete_reference') for c in (left, right)):
            return None
        fractions = volume_overlap(geometries[a], geometries[b])
        combined = {**(ligands.get(a) or {}), **(ligands.get(b) or {})}
        # Include an observation assigned elsewhere only when it fits both
        # boxes. Ligands belonging to either box still all have to fit both.
        shared = {}
        for other in originals:
            if _frame(other) != _frame(left):
                continue
            for key, record in (ligands.get(other['id']) or {}).items():
                if ligand_fits(record['points'], geometries[a]) and ligand_fits(record['points'], geometries[b]):
                    shared[key] = record
        combined.update(shared)
        complete_ligands = bool(combined) and all(
            ligand_fits(record['points'], geometries[identity])
            for record in combined.values() for identity in (a, b))
        identical_box = geometries[a] == geometries[b]
        if not identical_box and not _pocket_regions_compatible(left, right, geometries, grids):
            return None
        if complete_ligands or identical_box:
            return {'left': a, 'right': b, 'overlap_fractions': list(fractions),
                    'reason': 'both_boxes_contain_all_experimental_ligands' if complete_ligands else 'identical_original_geometry',
                    'ligand_sha256s': sorted({r['sha256'] for r in combined.values()})}
        return None

    groups = []
    # Complete-link grouping prevents an A~B~C chain joining distinct A/C boxes.
    for candidate in originals:
        group = next((g for g in groups if all(relationship(candidate, other) for other in g)), None)
        if group is None:
            groups.append([candidate])
        else:
            group.append(candidate)
    if all(len(group) == 1 for group in groups):
        return originals, None

    candidates, receipts = [], []
    for group in groups:
        if len(group) == 1:
            candidates.append(copy.deepcopy(group[0]))
            continue
        anchors = [c for c in group if (c.get('evidence') or {}).get('reviewed_incomplete_reference')]
        bound = [c for c in group if (c.get('evidence') or {}).get('source') == 'input_bound_ligand']
        exact_bound = [c for c in group if bound and geometries[c['id']] == geometries[bound[0]['id']]]
        approved = [c for c in group if c['id'] in approved_ids]
        representative = (approved or anchors or exact_bound or group)[0]
        chosen = copy.deepcopy(representative)
        members = []
        for member in group:
            artifact = artifacts[member['box_artifact_id']]
            record = copy.deepcopy(member)
            record['box'] = record_to_dict(artifact)
            record['geometry'] = geometries[member['id']]
            prediction = region_prediction({'box': artifact.path, 'box_sha256': artifact.sha256,
                                            'box_label': member['id']})
            if prediction:
                record['pocket_prediction'] = prediction
            members.append(record)
        receipt = {'schema_version': 1, 'representative_id': chosen['id'],
                   'geometry_policy': 'unchanged original box; no averaging or union',
                   'member_ids': [c['id'] for c in group], 'members': members,
                   'relationships': [relationship(a, b) for i, a in enumerate(group) for b in group[i+1:]]}
        combined = {}
        for member in group:
            combined.update(ligands.get(member['id']) or {})
        # Relationships may be supported by observations assigned to another
        # site. Retain those exact verified observations when they fit the
        # representative box, instead of hiding the reason for the grouping.
        shared_hashes = {digest for relationship_record in receipt['relationships']
                         for digest in relationship_record.get('ligand_sha256s', [])}
        member_ids = {member['id'] for member in group}
        for source in originals:
            if source['id'] in member_ids:
                continue
            for key, record in (ligands.get(source['id']) or {}).items():
                if record['sha256'] in shared_hashes and ligand_fits(record['points'], geometries[chosen['id']]):
                    extra = dict(record)
                    extra['observation'] = {**record['observation'],
                        'evidence_role': 'shared_grouping_ligand_in_box',
                        'original_evidence_site': source['id']}
                    combined.setdefault(key, extra)
        receipt['ligands'] = [{k: copy.deepcopy(v) for k, v in record.items() if k != 'points'}
                              for record in combined.values()]
        receipt['sha256'] = hashlib.sha256(json.dumps(receipt, sort_keys=True).encode()).hexdigest()
        evidence = chosen.setdefault('evidence', {})
        evidence['site_group'] = receipt
        conformation = merged_site_conformation(receipt)
        if conformation:
            evidence['conformational_site_evidence'] = conformation
        evidence['automation_eligible'] = all((c.get('evidence') or {}).get('automation_eligible', True) for c in group)
        evidence['requires_homolog_approval'] = any((c.get('evidence') or {}).get('requires_homolog_approval') for c in group)
        # Only an identical original geometry can inherit the bound-site role.
        # Other source evidence stays in members, without being asserted to fit
        # the representative or acquiring its detector score.
        if bound and geometries[chosen['id']] == geometries[bound[0]['id']] and evidence.get('source') != 'input_bound_ligand':
            evidence['input_bound_ligand'] = copy.deepcopy(bound[0]['evidence'])
        related = [r['observation'] for r in combined.values() if r['observation'].get('source') != 'input_structure'
                   and ligand_fits(r['points'], geometries[chosen['id']])]
        if related:
            classes = {}
            for observation in related:
                key = observation.get('evidence_class', 'unclassified')
                classes[key] = classes.get(key, 0) + 1
            evidence['experimental_ligand_evidence'] = dict(observations=related, observation_count=len(related),
                pdb_entry_count=len({r.get('entry') for r in related}), evidence_class_counts=classes)
        chosen['summary'] += '; one site from ' + ', '.join(receipt['member_ids'])
        candidates.append(chosen)
        receipts.append(receipt)
    for rank, candidate in enumerate(candidates, 1):
        candidate['rank'] = rank  # Source ranks remain unchanged in members.
    return candidates, {'schema_version': 1, 'original_candidates': copy.deepcopy(originals),
                        'groups': receipts}


def merged_site_conformation(group):
    """Combine retained comparisons for the group's verified ligand placements.

    This reuses existing comparisons; it does not infer new rotamers or rerun
    an obstruction calculation. Original source comparisons stay in members.
    """
    source_ids = {r['observation'].get('source_ligand_id') for r in (group or {}).get('ligands', [])}
    merged = {}
    warnings = []
    for member in (group or {}).get('members', []):
        record = (member.get('evidence') or {}).get('conformational_site_evidence') or {}
        if record.get('box_decision_warning'):
            warnings.append(record['box_decision_warning'])
        for observation in record.get('observations', []):
            ligands = [r for r in observation.get('ligands', []) if r.get('source_ligand_id') in source_ids]
            if not ligands:
                continue
            base = {k: copy.deepcopy(v) for k, v in observation.items() if k != 'ligands'}
            key = json.dumps(base, sort_keys=True)
            target = merged.setdefault(key, dict(base, ligands=[]))
            for ligand in ligands:
                if ligand not in target['ligands']:
                    target['ligands'].append(copy.deepcopy(ligand))
    if not merged:
        return None
    observations = list(merged.values())
    residues = []
    for observation in observations:
        if any(r.get('consistent_with_side_chain_occlusion') for r in observation['ligands']):
            residue = observation.get('residue')
            if residue and residue not in residues:
                residues.append(residue)
    incompatible = bool(residues or warnings)
    return dict(status='conformationally_incompatible' if incompatible else 'reviewed_no_geometric_incompatibility',
                box_decision_warning=' '.join(dict.fromkeys(warnings)) or None,
                occluding_residues=residues, observation_count=len(observations), observations=observations,
                decision_role='evidence_for_box_review_only')


def site_prediction_sources(group):
    """Expose all detector evidence in a grouped site, preserving its source."""
    result = []
    for member in (group or {}).get('members', []):
        prediction = member.get('pocket_prediction') or member.get('evidence') or {}
        try:
            score = float(prediction.get('score'))
        except (ValueError, TypeError):
            continue
        if math.isfinite(score):
            result.append(dict(source_id=member['id'], detector=prediction.get('detector') or 'Pocket', score=score))
    return result


def site_prediction_text(group):
    return '; '.join(f"{dict(p2rank='P2Rank', fpocket='fpocket').get(p['detector'], p['detector'])} "
                     f"{p['score']:.4g} ({p['source_id']})" for p in site_prediction_sources(group))


def site_display_label(candidate):
    """Use the pocket name while retaining original IDs in source details."""
    from .pocket_metadata import candidate_display_label
    return candidate_display_label(candidate)


def _project_contact_evidence(state):
    """Recheck retained ligand placements for reopened reviews without editing their files."""
    from .services.ligand_receptor_contacts import filter_candidate_evidence, study_receptor_contacts

    candidates = state.workflow_data.get('pocket_candidates') or []
    if not candidates:
        return state
    contacts = study_receptor_contacts(state)
    if contacts is None:
        return state
    selected = set(state.selected_pocket_ids)
    grouping = state.workflow_data.get('pocket_site_grouping') or {}

    def project(candidate):
        projected = filter_candidate_evidence(candidate, contacts)
        evidence = projected.get('evidence') or {}
        related = evidence.get('experimental_ligand_evidence') or {}
        if (candidate['id'] not in selected and evidence.get('kind') == 'ligand_defined'
                and evidence.get('off_receptor_observations_excluded')
                and not (related.get('observations') or
                         (related.get('supporting_components') or {}).get('observations'))):
            return None
        return projected

    originals = {c['id']: project(c) for c in grouping.get('original_candidates') or []}
    removed = {identity for identity, candidate in originals.items() if candidate is None}
    restored = set()
    accepted = []
    for candidate in candidates:
        group = (candidate.get('evidence') or {}).get('site_group') or {}
        members = group.get('member_ids') or []
        if not selected and removed.intersection(members):
            # Keep the original independently supported boxes from a legacy
            # group whose ligand-only member no longer qualifies.
            restored.add(candidate['id'])
            accepted.extend(originals[identity] for identity in members if originals.get(identity) is not None)
        else:
            projected = project(candidate)
            if projected is not None:
                accepted.append(projected)
    if accepted == candidates and not removed:
        return state

    from .decisions import DecisionOption
    result = copy.copy(state)
    result.workflow_data = dict(state.workflow_data)
    result.workflow_data['pocket_candidates'] = accepted
    if grouping and not selected:
        result.workflow_data['pocket_site_grouping'] = {
            **grouping, 'original_candidates': [c for c in originals.values() if c is not None],
            'groups': [g for g in grouping.get('groups', []) if g.get('representative_id') not in restored],
        }
    if source := result.workflow_data.get('pocket_review_source'):
        result.workflow_data['pocket_review_source'] = {**source, 'candidate_count': len(accepted)}
    result.decisions = copy.deepcopy(state.decisions)
    for decision in result.pending_decisions:
        if decision.kind != 'select_pockets':
            continue
        old = {option.value: option for option in decision.options}
        decision.options = tuple(old[c['id']] if c['id'] in old else DecisionOption(
            value=c['id'], label=c.get('label') or c['id'], consequence=c.get('summary', ''),
            automation_eligible=(c.get('evidence') or {}).get('automation_eligible', True),
        ) for c in accepted)
        if decision.maximum_selections is not None:
            decision.maximum_selections = min(decision.maximum_selections, len(accepted))
        decision.detected = f'{len(accepted)} candidate docking regions are available'
        decision.payload['candidate_ids'] = [c['id'] for c in accepted]
    return result


def _group_pending_site_review(state):
    """Project related candidates onto their existing selectable boxes."""
    decisions = [d for d in state.pending_decisions if d.kind == 'select_pockets']
    if not decisions or state.selected_pocket_ids:
        return state
    state = _project_contact_evidence(state)
    decisions = [d for d in state.pending_decisions if d.kind == 'select_pockets']
    # Older pending reviews may already contain a persisted grouping made
    # before pocket-space grids were checked. Restore the exact original
    # candidates for any group that those grids disprove. Approved studies
    # never pass this branch and their historical decisions remain intact.
    grouping = state.workflow_data.get('pocket_site_grouping') or {}
    originals = {c['id']: c for c in grouping.get('original_candidates') or []}
    grids = _verified_pocket_grids(state) if originals else {}
    if grids:
        artifacts = {a.id: a for a in state.artifacts}
        rejected = {}
        for candidate in state.workflow_data.get('pocket_candidates') or []:
            group = (candidate.get('evidence') or {}).get('site_group') or {}
            members = [originals[i] for i in group.get('member_ids', []) if i in originals]
            try:
                geometries = {c['id']: _verified_geometry(artifacts[c['box_artifact_id']]) for c in members}
                partitions = []
                for member in members:
                    part = next((p for p in partitions if all(
                        _pocket_regions_compatible(member, other, geometries, grids) for other in p)), None)
                    if part is None:
                        partitions.append([member])
                    else:
                        part.append(member)
                if len(partitions) > 1:
                    rejected[candidate['id']] = partitions
            except (OSError, ValueError, KeyError):
                continue
        if rejected:
            from .decisions import DecisionOption
            result = copy.copy(state)
            result.workflow_data = dict(state.workflow_data)
            result.decisions = copy.deepcopy(state.decisions)
            expanded = []
            revised_groups = []
            for candidate in state.workflow_data['pocket_candidates']:
                if candidate['id'] in rejected:
                    original_group = candidate['evidence']['site_group']
                    for part in rejected[candidate['id']]:
                        if len(part) == 1:
                            expanded.append(part[0])
                            continue
                        ids = [member['id'] for member in part]
                        group = dict(original_group)
                        group['representative_id'] = ids[0]
                        group['member_ids'] = ids
                        group['members'] = [m for m in original_group['members'] if m['id'] in ids]
                        group['relationships'] = [r for r in original_group['relationships']
                                                  if r['left'] in ids and r['right'] in ids]
                        group['ligands'] = []
                        geometry = _verified_geometry(artifacts[part[0]['box_artifact_id']])
                        for ligand in original_group.get('ligands', []):
                            try:
                                if ligand_fits(ligand_coordinates(ligand['path']), geometry):
                                    group['ligands'].append(ligand)
                            except (OSError, ValueError, KeyError):
                                continue
                        group.pop('sha256', None)
                        group['sha256'] = hashlib.sha256(json.dumps(group, sort_keys=True).encode()).hexdigest()
                        chosen = dict(part[0])
                        chosen['evidence'] = dict(chosen.get('evidence') or {})
                        chosen['evidence']['site_group'] = group
                        conformation = merged_site_conformation(group)
                        if conformation:
                            chosen['evidence']['conformational_site_evidence'] = conformation
                        chosen['summary'] += '; one site from ' + ', '.join(ids)
                        expanded.append(chosen)
                        revised_groups.append(group)
                else:
                    expanded.append(candidate)
            result.workflow_data['pocket_candidates'] = expanded
            updated_grouping = dict(grouping)
            updated_grouping['groups'] = [g for g in grouping.get('groups', []) if g.get('representative_id') not in rejected] + revised_groups
            result.workflow_data['pocket_site_grouping'] = updated_grouping
            for decision in result.pending_decisions:
                if decision.kind != 'select_pockets':
                    continue
                old = {o.value: o for o in decision.options}
                decision.options = tuple(replace(old[c['id']], consequence=c['summary']) if c['id'] in old else
                    DecisionOption(value=c['id'], label=c.get('label') or c['id'], consequence=c.get('summary', ''),
                                   automation_eligible=(c.get('evidence') or {}).get('automation_eligible', True))
                    for c in expanded)
                decision.maximum_selections = len(expanded)
                decision.detected = f'{len(expanded)} candidate docking regions are available'
                decision.payload['candidate_ids'] = [c['id'] for c in expanded]
            return result
    candidates, receipt = consolidate_site_candidates(state)
    if receipt is None:
        return state
    result = copy.deepcopy(state)
    result.workflow_data['pocket_candidates'] = candidates
    receipt['original_decisions'] = [record_to_dict(d) for d in decisions]
    result.workflow_data['pocket_site_grouping'] = receipt
    source = result.workflow_data.get('pocket_review_source')
    if source:
        source['candidate_count'] = len(candidates)
    for decision in result.pending_decisions:
        if decision.kind != 'select_pockets':
            continue
        options = {o.value: o for o in decision.options}
        decision.options = tuple(replace(options[c['id']], consequence=c['summary'],
            automation_eligible=(c.get('evidence') or {}).get('automation_eligible', True)) for c in candidates)
        decision.maximum_selections = min(decision.maximum_selections or len(candidates), len(candidates))
        decision.detected = f'{len(candidates)} candidate docking regions are available'
        decision.payload['candidate_ids'] = [c['id'] for c in candidates]
    return result


def _project_obstructing_overlay_sites(state):
    """Keep an obstructing overlay with the predicted site it overlaps."""
    from .services.molecule_inspection import possible_ligand_conformation
    from .services.pocket_review import candidate_with_input_ligand_evidence

    candidates = state.workflow_data.get('pocket_candidates') or []
    ligand_sites = [
        row for row in candidates
        if (evidence := row.get('evidence') or {}).get('kind') == 'ligand_defined'
        and not any(evidence.get(key) for key in ('source', 'site_group', 'reviewed_incomplete_reference'))
        and (evidence.get('conformational_site_evidence') or {}).get('status') == 'conformationally_incompatible'
    ]
    if not ligand_sites:
        return state
    artifacts = {a.id: a for a in state.artifacts}

    def verified_box(candidate):
        try:
            return _verified_geometry(artifacts[candidate['box_artifact_id']])
        except (OSError, KeyError, ValueError):
            return None

    def input_ligand_sha(candidate):
        projected = candidate_with_input_ligand_evidence(
            state, candidate, boundary_tolerance=0., include_box_related=False)
        local = (projected['evidence'].get('input_ligand_evidence') or {})
        return local.get('ligand_sha256') if local.get('all_heavy_atoms_inside') else None

    predictions = []
    for candidate in candidates:
        group = (candidate.get('evidence') or {}).get('site_group') or {}
        for member in group.get('members') or [candidate]:
            if not re.fullmatch(r'P\d+', member['id']):
                continue
            box = verified_box(member)
            bound_sha = input_ligand_sha(member) if box else None
            if bound_sha and (member is candidate or input_ligand_sha(candidate) == bound_sha):
                predictions.append((candidate['id'], member['id'], _frame(member), box, bound_sha))
    if not predictions:
        return state

    removed = set()
    overlays = {}
    comparisons = {}
    for candidate in ligand_sites:
        evidence = candidate['evidence']
        related = evidence.get('experimental_ligand_evidence') or {}
        observations = related.get('observations') or []
        if not observations or (related.get('supporting_components') or {}).get('observations'):
            continue
        source_ids = {row.get('source_ligand_id') for row in observations}
        conformation = evidence['conformational_site_evidence']
        clashes = []
        for row in conformation.get('observations') or []:
            ligands = [ligand for ligand in row.get('ligands') or []
                       if ligand.get('consistent_with_side_chain_occlusion')
                       and ligand.get('source_ligand_id') in source_ids]
            if ligands:
                clashes.append({**row, 'ligands': ligands})
        if None in source_ids or source_ids != {ligand['source_ligand_id']
                                               for row in clashes for ligand in row['ligands']}:
            continue
        geometry = verified_box(candidate)
        bound_sha = input_ligand_sha(candidate) if geometry else None
        if not bound_sha:
            continue
        verified = [ligand for ligand in candidate_ligands(state, candidate, geometry).values()
                    if ligand['observation'].get('source_ligand_id') in source_ids]
        if len(verified) != len(observations):
            continue
        centers = [tuple(sum(axis) / len(axis) for axis in zip(*ligand['points'])) for ligand in verified]
        matching = [(target, pocket) for target, pocket, frame, box, digest in predictions
                    if target != candidate['id'] and frame == _frame(candidate) and digest == bound_sha
                    and ligand_fits(centers, box)]
        # A shared bound ligand and a unique predicted region are both required.
        if len(matching) != 1:
            continue
        target, pocket = matching[0]
        removed.add(candidate['id'])
        overlays.setdefault(target, []).extend(
            {**row, 'evidence_role': 'obstructing_overlay', 'original_evidence_site': candidate['id'],
             'source_box_artifact_id': candidate['box_artifact_id'], 'predicted_pocket': pocket}
            for row in observations)
        comparisons.setdefault(target, []).extend(clashes)
    if not removed:
        return state

    result = copy.copy(state)
    result.workflow_data = dict(state.workflow_data)
    result.workflow_data['pocket_candidates'] = retained = []
    for candidate in candidates:
        identity = candidate['id']
        if identity in removed:
            continue
        if identity in overlays:
            evidence = {**candidate['evidence'], 'obstruction_only_observations': overlays[identity]}
            existing = evidence.get('conformational_site_evidence') or {}
            evidence['conformational_site_evidence'] = possible_ligand_conformation({
                **existing, 'status': 'conformationally_incompatible',
                'observations': list(existing.get('observations') or []) + comparisons[identity],
                'box_decision_warning': 'A transferred ligand clashes with the current receptor near this pocket.',
            })
            candidate = {**candidate, 'evidence': evidence}
        retained.append(candidate)
    if source := result.workflow_data.get('pocket_review_source'):
        result.workflow_data['pocket_review_source'] = {**source, 'candidate_count': len(retained)}
    result.decisions = copy.deepcopy(state.decisions)
    for decision in result.pending_decisions:
        if decision.kind == 'select_pockets':
            decision.options = tuple(option for option in decision.options if option.value not in removed)
            if decision.maximum_selections is not None:
                decision.maximum_selections = min(decision.maximum_selections, len(decision.options))
            decision.detected = f'{len(decision.options)} candidate docking regions are available'
            decision.payload['candidate_ids'] = [option.value for option in decision.options]
    return result


def project_pending_site_review(state):
    """Show authoritative pending choices for both presentation and approval."""
    projected = _group_pending_site_review(state)
    if not projected.selected_pocket_ids and any(d.kind == 'select_pockets' for d in projected.pending_decisions):
        return _project_obstructing_overlay_sites(projected)
    return projected


def site_review_presentation(state):
    """Group the visible existing-run sites while preserving approved science.

    Historical presentation metadata deliberately has a different key from a
    newly approved grouping receipt. Protocol construction must still read the
    original approval and its exact chosen geometry, with no invented receipt.
    """
    if any(d.kind == 'select_pockets' for d in state.pending_decisions):
        return project_pending_site_review(state)
    state = _project_contact_evidence(state)
    if not state.selected_pocket_ids:
        return state
    candidates, receipt = consolidate_site_candidates(state, approved_ids=state.selected_pocket_ids)
    if receipt is None:
        return state
    result = copy.deepcopy(state)
    for candidate in candidates:
        evidence = candidate.get('evidence') or {}
        if evidence.get('site_group'):
            evidence['site_group_presentation'] = evidence.pop('site_group')
    result.workflow_data['pocket_candidates'] = candidates
    result.workflow_data['pocket_site_presentation'] = receipt
    return result


def verify_site_group_approval(state, selections):
    """Reject changed files before an explicit selection can seal the group."""
    artifacts = {a.id: a for a in state.artifacts}
    for candidate in state.workflow_data.get('pocket_candidates') or []:
        if candidate['id'] not in selections:
            continue
        artifact = artifacts.get(candidate.get('box_artifact_id'))
        if artifact is not None:
            _verified_geometry(artifact)
        group = (candidate.get('evidence') or {}).get('site_group')
        if not group:
            continue
        for member in group['members']:
            retained = artifacts[member['box_artifact_id']]
            if retained.sha256 != member['box']['sha256'] or _verified_geometry(retained) != member['geometry']:
                raise ValueError('Grouped site source changed: ' + member['id'])
        for ligand in group.get('ligands', []):
            if hashlib.sha256(Path(ligand['path']).read_bytes()).hexdigest() != ligand['sha256']:
                raise ValueError('Grouped experimental ligand changed')


def site_group_summary(group):
    """Small, readable source list for the existing expanded evidence window."""
    expanded = group.get('geometry_policy') == 'explicitly reviewed ligand-covering expansion'
    lines = [f"One site from {', '.join(group['member_ids'])}.",
             f"Docking uses the {'reviewed expanded' if expanded else 'unchanged'} {group['representative_id']} box."]
    for member in group['members']:
        prediction = member.get('pocket_prediction') or {}
        evidence = member.get('evidence') or {}
        score = prediction.get('score', evidence.get('score'))
        detector = prediction.get('detector', evidence.get('detector', ''))
        lines.append(f"{member['id']}: {detector + ' score ' + str(score) if score is not None else 'unscored'}; "
                     + member.get('summary', ''))
    lines.append('Source scores describe their original detector boxes, not the selected box or binding affinity.')
    return '\n'.join(lines)


def preview_site_expansion(state, candidate_ids, base_id):
    """Calculate a proposal only: extend a selected original box around ligands.

    Four Å per ligand face matches the existing bound-ligand box policy. No
    original face moves inward. Display every resulting dimension; 'small' is
    the user's judgement, never a hidden automatic size/overlap cutoff.
    """
    state = project_pending_site_review(state)
    if state.selected_pocket_ids or not any(d.kind == 'select_pockets' for d in state.pending_decisions):
        raise ValueError('Only an unapproved pending site review can be expanded')
    ids = list(candidate_ids)
    if len(ids) < 2 or len(set(ids)) != len(ids) or base_id not in ids:
        raise ValueError('Select at least two sites and one starting box')
    candidates = {c['id']: c for c in state.workflow_data.get('pocket_candidates', [])}
    selected = [candidates[i] for i in ids]
    verify_site_group_approval(state, ids)
    if len({_frame(c) for c in selected}) != 1:
        raise ValueError('Cannot combine different receptor states or coordinate frames')
    if any((c.get('evidence') or {}).get('reviewed_incomplete_reference') for c in selected):
        raise ValueError('A reviewed incomplete reference is tied to its exact original box; start a separate site review to change it')
    artifacts = {a.id: a for a in state.artifacts}
    geometries = {c['id']: _verified_geometry(artifacts[c['box_artifact_id']]) for c in selected}
    ligands = {}
    for candidate in selected:
        records = candidate_ligands(state, candidate, geometries[candidate['id']])
        if not records:
            raise ValueError(candidate['id'] + ' has no hash-verified complete experimental ligand. Regenerate its retained evidence before combining sites.')
        ligands.update(records)
    base = geometries[base_id]
    geometry, faces = {}, {}
    for coordinate, axis in enumerate('xyz'):
        values = [p[coordinate] for ligand in ligands.values() for p in ligand['points']]
        old_low = base['center_' + axis] - base['size_' + axis] / 2
        old_high = base['center_' + axis] + base['size_' + axis] / 2
        low, high = min(old_low, min(values) - 4.), max(old_high, max(values) + 4.)
        # Symmetric outward rounding preserves both faces when the engine
        # configuration is serialized with its established 0.001 Å precision.
        center = round((low + high) / 2, 3)
        size = math.ceil(2 * max(center - low, high - center) * 1000 - 1e-9) / 1000
        geometry['center_' + axis], geometry['size_' + axis] = center, size
        faces[axis] = {'lower_extension_angstrom': round(old_low - (center - size/2), 4),
                       'upper_extension_angstrom': round(center + size/2 - old_high, 4)}
    preview = {'schema_version': 1, 'candidate_ids': ids, 'base_id': base_id,
               'study_revision': state.revision, 'original_geometry': base, 'geometry': geometry,
               'face_extensions': faces, 'ligand_margin_angstrom': 4.,
               'boxes': [record_to_dict(artifacts[c['box_artifact_id']]) for c in selected],
               'ligands': [{k: copy.deepcopy(v) for k, v in ligand.items() if k != 'points'} for ligand in ligands.values()]}
    from .services.preparation_site_issues import candidate_with_model_change_review
    reviewed = candidate_with_model_change_review(state, candidates[base_id], geometry_override=geometry)
    preview['receptor_model_review'] = (reviewed.get('evidence') or {}).get('receptor_model_review')
    preview['preview_sha256'] = hashlib.sha256(json.dumps(preview, sort_keys=True).encode()).hexdigest()
    return preview


def apply_site_expansion(controller, study_id, candidate_ids, base_id, preview_sha256,
                         rationale, actor, expected_revision, request_id=None):
    """Stage one reviewed box in the existing pending decision; grant no approval."""
    from .decisions import DecisionOption
    from .models import ArtifactRecord
    from .state import RevisionConflictError
    from docking_universal_region import write_box_files
    state = controller.get_study(study_id)
    prior = next((r for r in state.workflow_data.get('site_expansion_history', [])
                  if request_id and r.get('request_id') == request_id), None)
    if prior:
        return prior
    if state.revision != expected_revision:
        raise RevisionConflictError('Study changed before the box expansion review')
    if not str(rationale or '').strip():
        raise ValueError('Record why these ligands should share a docking site')
    preview = preview_site_expansion(state, candidate_ids, base_id)
    if preview['preview_sha256'] != preview_sha256:
        raise ValueError('Site expansion preview changed; review the new proposal')
    projected = project_pending_site_review(state)
    candidates = projected.workflow_data['pocket_candidates']
    selected = [c for c in candidates if c['id'] in candidate_ids]
    all_ids = {c['id'] for c in candidates}
    number = next(n for n in range(1, len(candidates) + 2) if 'E' + str(n) not in all_ids)
    identity = 'E' + str(number)
    path = controller.store.path_for(study_id).parent / 'site-boxes' / (identity + '-' + preview_sha256[:16] + '.conf')
    write_box_files(path, preview['geometry'])
    artifact = ArtifactRecord('expanded-site-' + preview_sha256[:16], 'docking_box', str(path.resolve()),
                              hashlib.sha256(path.read_bytes()).hexdigest(), 'User-reviewed ligand-covering box expansion')
    if config_geometry(path) != preview['geometry']:
        raise ValueError('Written expansion differs from its reviewed geometry')
    sources = {a.id: a for a in state.artifacts}
    members = []
    for candidate in selected:
        old_group = (candidate.get('evidence') or {}).get('site_group')
        if old_group:
            members.extend(copy.deepcopy(old_group['members']))
        else:
            member = copy.deepcopy(candidate)
            member['box'] = record_to_dict(sources[candidate['box_artifact_id']])
            member['geometry'] = _verified_geometry(sources[candidate['box_artifact_id']])
            prediction = region_prediction({'box': member['box']['path'], 'box_sha256': member['box']['sha256'],
                                            'box_label': candidate['id']})
            if prediction:
                member['pocket_prediction'] = prediction
            members.append(member)
    group = {'schema_version': 1, 'representative_id': identity,
             'geometry_policy': 'explicitly reviewed ligand-covering expansion',
             'member_ids': [m['id'] for m in members], 'members': members, 'ligands': preview['ligands'],
             'relationships': [{'reason': 'user_reviewed_ligand_expansion', 'preview_sha256': preview_sha256}]}
    group['expansion_review'] = {'preview': copy.deepcopy(preview), 'actor': str(actor),
                                'rationale': str(rationale).strip(), 'grants_approval': False}
    group['sha256'] = hashlib.sha256(json.dumps(group, sort_keys=True).encode()).hexdigest()
    combined = {'id': identity, 'label': identity, 'rank': min(c['rank'] for c in selected),
                'box_artifact_id': artifact.id, 'summary': 'Reviewed ligand-covering site from ' + ', '.join(candidate_ids),
                'evidence': {'kind': 'ligand_defined', 'source': 'reviewed_ligand_expansion',
                             'geometry': preview['geometry'], 'automation_eligible': False, 'site_group': group}}
    for key in ('receptor_state', 'receptor_state_id', 'receptor_artifact_id', 'receptor_sha256', 'coordinate_frame'):
        value = (selected[0].get('evidence') or {}).get(key, selected[0].get(key))
        if value is not None:
            combined['evidence'][key] = copy.deepcopy(value)
    related = [r['observation'] for r in preview['ligands'] if r['observation'].get('source') != 'input_structure']
    if related:
        classes = {}
        for row in related:
            key = row.get('evidence_class', 'unclassified'); classes[key] = classes.get(key, 0) + 1
        combined['evidence']['experimental_ligand_evidence'] = dict(observations=related, observation_count=len(related),
            pdb_entry_count=len({r.get('entry') for r in related}), evidence_class_counts=classes)
    receipt = dict(preview=preview, candidate_id=identity, actor=str(actor), rationale=str(rationale).strip(),
                   request_id=request_id, original_candidates=copy.deepcopy(candidates), grants_approval=False)

    def commit(current):
        # Recheck every bound input inside the transaction, including files
        # changed without a study revision while the dialog was open.
        if preview_site_expansion(current, candidate_ids, base_id)['preview_sha256'] != preview_sha256:
            raise ValueError('Site expansion inputs changed during review')
        projected_current = project_pending_site_review(current)
        current.workflow_data = projected_current.workflow_data
        current.decisions = projected_current.decisions
        rows = []
        for candidate in candidates:
            if candidate['id'] in candidate_ids:
                if not any(c['id'] == identity for c in rows):
                    rows.append(combined)
            else:
                rows.append(copy.deepcopy(candidate))
        for rank, candidate in enumerate(rows, 1):
            candidate['rank'] = rank
        current.workflow_data['pocket_candidates'] = rows
        current.workflow_data.setdefault('site_expansion_history', []).append(receipt)
        if current.workflow_data.get('pocket_review_source'):
            current.workflow_data['pocket_review_source']['candidate_count'] = len(rows)
        current.artifacts.append(artifact)
        for decision in current.pending_decisions:
            if decision.kind != 'select_pockets':
                continue
            options = {o.value: o for o in decision.options}
            decision.options = tuple(DecisionOption(identity, identity, combined['summary'], automation_eligible=False)
                if c['id'] == identity else options[c['id']] for c in rows)
            decision.maximum_selections = min(decision.maximum_selections or len(rows), len(rows))
            decision.payload['candidate_ids'] = [c['id'] for c in rows]
            decision.detected = f'{len(rows)} candidate docking regions are available'
            decision.artifact_ids += (artifact.id,)
        verify_site_group_approval(current, [identity])
        return receipt
    _, result = controller.store.update(study_id, commit, expected_revision=expected_revision)
    return result
