"""Preview two exact deposited conformations before creating receptor models."""
from copy import deepcopy
from pathlib import Path

from .preparation_site_issues import for_box
from .receptor_model_review import digest, identity, inspect_source_data, label, preview_changes


def preview_alternate_comparison(source, residue, primary, choices, *, context, regions):
    """Return two reviewed derivatives and the exact per-box receptor states.

    Regions are the already verified box labels and geometries supplied by the
    orchestration layer. No coordinates or job files are written by this preview.
    """
    data = Path(source).read_bytes()
    _, _, atoms, _ = inspect_source_data(data)
    key = identity(residue)
    records = atoms.get(key, [])
    locations = sorted({record[16:17].strip() for record in records} - {''})
    if len(locations) != 2 or primary not in locations:
        raise ValueError('Choose a primary location from exactly two deposited alternatives')
    if choices.get('sidechain_candidate'):
        raise ValueError('A side-chain candidate must be reviewed separately for each conformation')

    states = (primary, next(alt for alt in locations if alt != primary))
    coordinates = {}
    for alt in ('', *states):
        coordinates[alt] = [
            tuple(float(record[start:start + 8]) for start in (30, 38, 46))
            for record in records
            if record[16:17].strip() == alt and record[76:78].strip().upper() not in {'H', 'D'}
        ]
    if any(not coordinates[alt] for alt in states):
        raise ValueError('Both alternatives must contain deposited heavy atoms')

    models = {}
    for alt in states:
        variant = deepcopy(choices)
        variant['alternate_locations'] = [
            entry for entry in variant.get('alternate_locations', []) if identity(entry) != key
        ] + [{**residue, 'altloc': alt}]
        preview, derivative = preview_changes(source, variant, context=context)
        if preview['source_sha256'] != digest(data):
            raise ValueError('Source coordinates changed while comparing conformations')
        models[alt] = {'preview': preview, 'derivative': derivative}

    rows = []
    evidence = {'residue': key[0], 'chain': key[1], 'number': key[2] + key[3],
                'coordinates': [xyz for points in coordinates.values() for xyz in points]}
    for region in regions:
        impact = for_box({'residues': [evidence]}, region['geometry'])['residues'][0]
        rows.append({'box_label': region['box_label'], **impact,
                     'states': list(states if impact['inside_box'] else states[:1])})
    return {'residue': label(key), 'primary_state': primary, 'states': list(states),
            'coordinates': coordinates, 'models': models, 'boxes': rows,
            'affected_boxes': [row['box_label'] for row in rows if row['inside_box']],
            'box_review_pending': not rows}
