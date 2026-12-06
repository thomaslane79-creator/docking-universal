"""Keep a charge-limited receptor bound to standard Vina scoring."""
from hashlib import sha256
from pathlib import Path

MARKER = b'REMARK DOCKING_UNIVERSAL VINA_ONLY MISSING_GASTEIGER_PARAMETERS'
CHARGE_REASON = 'ADFR reported missing Gasteiger parameters'
WARNING = ('Some receptor partial charges could not be calculated. Standard Vina scoring '
           'ignores these charge values. This receptor is restricted to standard Vina scoring.')
BLOCK = ('AD4 scoring is blocked because it uses partial charges for electrostatics and '
         'desolvation, and the receptor exporter could not calculate some charges. '
         'Select standard AutoDock Vina or prepare a receptor with complete charges.')


def accept_charge_only_export(report, receptor):
    """Mark an otherwise verified export without changing any atom record."""
    if report['reasons'] != [CHARGE_REASON] or not report['missing_charge_parameters']:
        return False
    path = Path(receptor)
    original = path.read_bytes()
    if sha256(original).hexdigest() != report['output_sha256']:
        raise ValueError('Receptor export changed after its atom inventory audit.')
    marked = MARKER + b'\n' + original
    temporary = path.with_suffix('.pdbqt.charge-policy.tmp')
    temporary.write_bytes(marked)
    temporary.replace(path)
    report['unmarked_output_sha256'] = report['output_sha256']
    report['output_sha256'] = sha256(marked).hexdigest()
    report['scoring_compatibility'] = {
        'allowed_engines': ['vina'], 'status': 'accepted_for_standard_vina',
        'reason': CHARGE_REASON, 'warning': WARNING, 'ad4_block_reason': BLOCK,
    }
    return True


def receptor_charge_warning(receptor):
    """Read the restriction from the artifact that is hashed into protocols."""
    with Path(receptor).open('rb') as handle:
        for line in handle:
            if line.rstrip(b'\r\n') == MARKER:
                return WARNING
    return None


def require_compatible_engine(receptor, engine):
    warning = receptor_charge_warning(receptor)
    if warning and engine != 'vina':
        if engine in {'adgpu', 'ad4'}:
            raise ValueError(BLOCK)
        raise ValueError(warning + ' Select AutoDock Vina for this receptor.')
    return warning
