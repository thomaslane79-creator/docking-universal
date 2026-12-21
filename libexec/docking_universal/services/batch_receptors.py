"""Receptor provenance and editable study drafts for the batch chooser."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
from zipfile import BadZipFile, ZipFile

from docking_universal_bundle import protocol_type

from ..pocket_metadata import region_display_labels
from ..protocol_finalization import sha256
from .protein_identity import read_protein_identity
from .rcsb import canonical_pdb_id, download_pdb_entry
from .screening import read_protocol_record
from .structure_input import SUPPORTED_STRUCTURE_SUFFIXES


def approved_protocol(state):
    if state.workflow_data.get('removed_from_library_at'):
        return None
    first = next((item for item in state.artifacts if item.kind == 'protocol_bundle'), None)
    return first if first and first.sha256 and Path(first.path).is_file() else None


def _coordinate(state, protocol, bundle):
    setup = state.workflow_data.get('study_setup') or {}
    draft = state.workflow_data.get('batch_receptor_draft') or {}
    source = next((item for item in state.artifacts if item.kind == 'source_receptor_structure'
                   and item.sha256 and Path(item.path).is_file()), None)
    local = [(source.path, source.sha256)] if source else []
    local += [(setup.get('input_structure'), setup.get('input_structure_sha256')),
              (draft.get('input'), draft.get('input_sha256'))]
    for path, digest in local:
        if path and digest and Path(path).suffix.lower() in SUPPORTED_STRUCTURE_SUFFIXES and Path(path).is_file():
            return {'path': path, 'sha256': digest, 'basis': draft.get('basis', 'Source coordinates')}
    if bundle:
        coordinate = protocol.get('coordinate_source') or {}
        locked = protocol.get('locked_inputs') or {}
        for name, digest, basis in (
            (coordinate.get('structure'), coordinate.get('structure_sha256'), 'Source coordinates'),
            (locked.get('receptor_pdb'), locked.get('receptor_pdb_sha256'), 'Prepared coordinates'),
        ):
            if name and digest and PurePosixPath(name).suffix.lower() in SUPPORTED_STRUCTURE_SUFFIXES:
                return {'member': name, 'sha256': digest, 'basis': basis, 'bundle': bundle}
    return None


def _coordinates_at(source, destination):
    if not source:
        raise ValueError('The study has no retained coordinate file for a new protocol.')
    if 'path' in source:
        path = Path(source['path'])
        if sha256(path) != source['sha256']:
            raise ValueError('The receptor coordinates changed on disk.')
        result = destination / path.name
        shutil.copyfile(path, result)
    else:
        bundle = source['bundle']
        if sha256(bundle.path) != bundle.sha256:
            raise ValueError('The saved protocol changed on disk.')
        try:
            with ZipFile(bundle.path) as archive:
                manifest = json.loads(archive.read('bundle_manifest.json'))
                name = PurePosixPath(manifest['protocol']).parent / source['member']
                if name.is_absolute() or '..' in name.parts:
                    raise ValueError('The saved coordinate path is invalid.')
                member = archive.getinfo(name.as_posix())
                if member.file_size > 64 * 1024**2:
                    raise ValueError('The retained coordinate file exceeds the local import limit.')
                result = destination / name.name
                with archive.open(member) as stream, result.open('wb') as handle:
                    shutil.copyfileobj(stream, handle)
        except (BadZipFile, KeyError) as exc:
            raise ValueError('The saved protocol has no readable receptor coordinates.') from exc
    if sha256(result) != source['sha256']:
        raise ValueError('Retained receptor coordinates failed verification.')
    return result


def _describe(state, bundle, protocol, source):
    imported = state.workflow_data.get('protocol_import') or {}
    identity = protocol.get('target_identity') or imported.get('target_identity') or {}
    if not identity.get('proteins') and source and 'path' in source:
        identity = read_protein_identity(source['path']) or identity
    proteins = identity.get('proteins') or []
    locked = protocol.get('locked_inputs') or {}
    preparation = protocol.get('receptor_preparation') or {}
    history = (preparation.get('model_change_history') or {}).get('changes') or []
    region_labels = list(region_display_labels(protocol.get('docking_regions') or locked.get('boxes') or []).values())
    if not region_labels and locked.get('box'):
        region_labels.append('1 locked region')
    target = protocol.get('target') or identity.get('structure_id') or state.name
    entry = identity.get('structure_id') or (target if re.fullmatch(r'[0-9][A-Za-z0-9]{3}', target) else '')
    models = preparation.get('coordinate_model') or preparation.get('selected_model')
    chains = sorted({chain for p in proteins for chain in p.get('chains', [])})
    if source and not chains:
        try:
            import gemmi

            with tempfile.TemporaryDirectory() as folder:
                retained = _coordinates_at(source, Path(folder))
                coordinates = gemmi.read_structure(str(retained))
            chains = sorted({chain.name for model in coordinates for chain in model if chain.name})
        except (ImportError, OSError, ValueError, RuntimeError):
            pass
    return {'id': state.study_id, 'name': state.name, 'target': target, 'pdb_id': entry,
            'structure_title': identity.get('structure_title') or '',
            'proteins': sorted({p['name'] for p in proteins if p.get('name')}),
            'target_keys': sorted({(p['name'].casefold(), species.casefold()) for p in proteins if p.get('name')
                                   for species in (p.get('source_species') or [])}),
            'chains': chains,
            'model': str(models) if models is not None else '',
            'changes': [change['description'] for change in history if change.get('description')],
            'warning': (preparation.get('receptor_modification_warning') or {}).get('summary') or '',
            'coordinate_basis': source['basis'] if source else '',
            'coordinate_key': source['sha256'] if source else '',
            'prepared_key': locked.get('receptor_sha256') or '',
            'engine': protocol.get('engine') or '', 'protocol_sha256': bundle.sha256 if bundle else '',
            'protocol_type': protocol_type(protocol) if protocol else '', 'regions': region_labels,
            'date': str(protocol.get('created_utc') or state.updated_at)[:10]}


def sources(store):
    rows = []
    for state in store.list_studies():
        bundle = approved_protocol(state)
        try:
            protocol = read_protocol_record(bundle.path) if bundle else {}
        except ValueError:
            bundle, protocol = None, {}
        source = _coordinate(state, protocol, bundle)
        if bundle or source:
            rows.append(_describe(state, bundle, protocol, source))
    return rows


def _study_source(store, study_id):
    state = store.load(study_id)
    if state.workflow_data.get('removed_from_library_at'):
        raise ValueError('The receptor study was removed from the library.')
    bundle = approved_protocol(state)
    protocol = read_protocol_record(bundle.path) if bundle else {}
    return state, _coordinate(state, protocol, bundle)


def search_related(store, study_id):
    from Bio.SeqUtils import seq1
    import gemmi
    from docking_universal_pocket_evidence import sequence_search

    _, source = _study_source(store, study_id)
    with tempfile.TemporaryDirectory() as folder:
        structure = gemmi.read_structure(str(_coordinates_at(source, Path(folder))))
    if not len(structure):
        raise ValueError('No coordinate model was available for sequence lookup.')
    structure.setup_entities()
    protein_sequences = [seq1(''.join(entity.full_sequence)) for entity in structure.entities
                         if entity.polymer_type in (gemmi.PolymerType.PeptideL, gemmi.PolymerType.PeptideD)
                         and entity.full_sequence]
    chain_sequences = [seq1(''.join(res.name for res in chain.get_polymer())) for chain in structure[0]
                       if chain.get_polymer().check_polymer_type() in (gemmi.PolymerType.PeptideL, gemmi.PolymerType.PeptideD)]
    sequence = max(protein_sequences or chain_sequences, key=len, default='')
    if len(sequence) < 20 or sum(symbol != 'X' for symbol in sequence) < 20:
        raise ValueError('A usable protein sequence could not be read from this receptor.')
    identifiers = sequence_search(sequence, identity_cutoff=.999, rows=30)
    entries = dict.fromkeys(entry.upper() for item in identifiers if (entry := item.split('_', 1)[0])
                            and re.fullmatch(r'[0-9][A-Za-z0-9]{3}', entry))
    return list(entries)


def create_draft(controller, payload, request_id):
    if set(payload) not in ({'source_study_id'}, {'pdb_id'}):
        raise ValueError('Choose one saved receptor or one public PDB structure.')
    parent_id = payload.get('source_study_id')
    if parent_id:
        parent, source = _study_source(controller.store, parent_id)
        label = parent.name
    else:
        label = canonical_pdb_id(payload.get('pdb_id', ''))
        source = None
    suffix = hashlib.sha256(request_id.encode()).hexdigest()[:20]
    study_id = 'batch-receptor-' + suffix
    if controller.store.path_for(study_id).is_file():
        existing = controller.store.load(study_id)
        if existing.workflow_data.get('batch_receptor_draft'):
            return study_id
    folder = controller.store.path_for(study_id).parent
    inputs = folder / 'batch-input'
    inputs.mkdir(parents=True, exist_ok=True)
    path = _coordinates_at(source, inputs) if parent_id else download_pdb_entry(label, inputs)
    digest = sha256(path)
    output = folder / 'study-output'
    output.mkdir(exist_ok=True)
    if not controller.store.path_for(study_id).is_file():
        controller.create_study(study_id, label + ' · New protocol', request_id=request_id)

    def save(state):
        state.workflow_data['restart_setup_draft'] = {'input_pdb': str(path), 'output_directory': str(output)}
        state.workflow_data['batch_receptor_draft'] = {'source_study_id': parent_id, 'input': str(path),
                                                       'input_sha256': digest,
                                                       'basis': source['basis'] if source else 'Source coordinates'}

    controller.store.update(study_id, save)
    return study_id
