"""Shared local receptor surface calculation for structural review and reports."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

from .figure_drawing import pymol_color, pymol_output_settings, rgb
from .figure_theme import Surface

MAP_VERSION = "amber-apbs-lpbe-1"
MAP_FILES = ("receptor.pqr", "potential.dx")

# Residue hydropathy, Kyte & Doolittle (1982), doi:10.1016/0022-2836(82)90515-0.
HYDROPATHY = {
    'ALA': 1.8, 'ARG': -4.5, 'ASN': -3.5, 'ASP': -3.5, 'CYS': 2.5,
    'GLN': -3.5, 'GLU': -3.5, 'GLY': -.4, 'HIS': -3.2, 'ILE': 4.5,
    'LEU': 3.8, 'LYS': -3.9, 'MET': 1.9, 'PHE': 2.8, 'PRO': -1.6,
    'SER': -.8, 'THR': -.7, 'TRP': -.9, 'TYR': -1.3, 'VAL': 4.2,
}
HYDROPHOBIC_RESIDUES = "+".join(name for name, value in HYDROPATHY.items() if value > 0)


def hydropathy_color(value):
    start, neutral, end = map(rgb, Surface.hydropathy)
    fraction = min(1., abs(value) / Surface.hydropathy_limit)
    return [v + fraction * (c - v) for v, c in zip(neutral, start if value < 0 else end)]


def surface_scene(grid, combined):
    """Change only the coloring, leaving the molecular surface and camera fixed."""
    edge = Surface.potential_limit
    n = Surface.panel_pixels
    settings = [*pymol_output_settings(), 'set ray_opaque_background, on', 'set auto_zoom, off',
                'set orthoscopic, on', 'set depth_cue, off', 'set surface_quality, 2',
                'set ray_color_ramps, on',
                *(f'set {key}, {value}' for key, value in Surface.lighting.items()),
                'load receptor.pqr, protein_map', 'hide everything, all', 'remove hydro',
                # Orient using the same input as the box. Mapping-only atoms can
                # otherwise flip a near-symmetric receptor by 180 degrees.
                'show surface, protein_map', 'load input.pdb, camera_ref', 'hide everything, camera_ref',
                'orient camera_ref', 'delete camera_ref', 'zoom protein_map, 8, complete=1',
                f'load {grid.name}, field_map', 'python', 'from pymol import cmd',
                f'cmd.ramp_new("esp_scale", "field_map", [-{edge}, 0, {edge}], '
                f'{[list(rgb(c)) for c in Surface.potential]!r})', 'python end',
                'set surface_color, esp_scale, protein_map', 'disable esp_scale',
                f'png potential.png, {n}, {n}, dpi={Surface.dpi}, ray=1',
                'set surface_color, -1, protein_map']
    if combined:
        # Two shading passes and an unlit, depth-tested residue mask use the
        # identical geometry. Save the orthographic span to convert Å to pixels.
        settings.extend(['python', 'from math import radians, tan',
                         'span = 2 * abs(cmd.get_view()[11]) * tan(radians(cmd.get_setting_float("field_of_view")) / 2)',
                         'with open("span.txt", "w") as stream: stream.write(str(span))', 'python end',
                         f'set surface_color, {pymol_color(Surface.hydrophobic)}, protein_map',
                         'rebuild protein_map', f'png white.png, {n}, {n}, dpi={Surface.dpi}, ray=1',
                         'set surface_color, -1, protein_map', 'set ray_trace_mode, 0',
                         'bg_color black', 'set antialias, 0', 'set ambient, 1', 'set direct, 0',
                         'set reflect, 0', 'set specular, 0', 'color black, protein_map',
                         f'color white, protein_map and resn {HYDROPHOBIC_RESIDUES}', 'rebuild protein_map',
                         f'png mask.png, {n}, {n}, dpi={Surface.dpi}, ray=1'])
    else:
        for name, value in HYDROPATHY.items():
            settings.extend([f'set_color kd_{name}, {hydropathy_color(value)}',
                             f'color kd_{name}, protein_map and resn {name}'])
        settings.extend(['rebuild protein_map', f'png hydropathy.png, {n}, {n}, dpi={Surface.dpi}, ray=1'])
    return '\n'.join([*settings, 'quit', ''])


def verified_receptor(protocol, protocol_path, study, summary):
    """Use the fixed receptor from this report, never a nearby PDB by name."""
    locked = (protocol or {}).get('locked_inputs') or {}
    if not locked and summary.get('region_verification_error'):
        raise ValueError("The saved study's configured receptor and search box could not be verified.")
    base = Path(protocol_path).parent if protocol_path else Path(study)
    if not locked:
        locked = summary.get('configured_locked_inputs') or {}
        base = Path(study)
    path = base / (locked.get('receptor_pdb') or '')
    digest = locked.get('receptor_pdb_sha256')
    if not path.is_file() or not digest:
        raise ValueError("The saved study has no verifiable receptor PDB for surface maps.")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("The saved receptor has changed since protocol approval.")
    return data


def _coordinates(lines, *, pqr=False):
    """Track receptor identity, position, explicit hydrogens and terminal residues."""
    atoms, ends, hydrogens, charges = {}, {}, 0, []
    for line in lines:
        if line.startswith(('HETATM', 'MODEL ')):
            raise ValueError("Surface maps require a single standard protein without extra components.")
        if not line.startswith('ATOM  '):
            continue
        name, residue, chain, seq = line[12:16].strip(), line[17:20], line[21], line[22:26].strip()
        if residue not in HYDROPATHY or line[16] != ' ' or line[26] != ' ':
            raise ValueError(f"Unsupported residue, insertion or alternate location at {residue} {chain}{seq}.")
        point = tuple(float(line[i:i+8]) for i in (30, 38, 46))
        if not all(map(math.isfinite, point)):
            raise ValueError("Nonfinite receptor coordinate.")
        hydrogen = name.lstrip('0123456789').startswith(('H', 'D'))
        if pqr:
            charge, radius = map(float, line[54:].split())
            if not all(map(math.isfinite, (charge, radius))) or radius < 0 or (radius == 0 and not hydrogen):
                raise ValueError("Incomplete PQR charge or radius assignment.")
            charges.append(charge)
        if hydrogen:
            hydrogens += 1
            continue
        key = chain, seq, residue, name
        if key in atoms:
            raise ValueError("Duplicate receptor atom identity.")
        atoms[key] = point
        ends[chain] = key[:3]
    if not atoms:
        raise ValueError("No standard protein atoms found.")
    if pqr and (not any(charges) or abs(sum(charges) - round(sum(charges))) > .001):
        raise ValueError("PQR charge assignment did not pass the net charge check.")
    return atoms, set(ends.values()), hydrogens, round(sum(charges), 5)


def _check_copy(original, prepared):
    before, ends, initial_h, _ = original
    after, _, map_h, charge = prepared
    if any(after.get(key) != point for key, point in before.items()):
        raise ValueError("PDB2PQR removed, renamed or moved an original heavy atom.")
    extra = after.keys() - before.keys()
    if any(atom != 'OXT' or (chain, seq, residue) not in ends for chain, seq, residue, atom in extra):
        raise ValueError("PDB2PQR added nonterminal heavy atoms.")
    return dict(heavy_atoms_verified=len(before), original_hydrogens=initial_h, map_hydrogens=map_h,
                net_charge=charge, terminal_oxygens=[f'{residue} {chain.strip()}{seq}'
                    for chain, seq, residue, _ in sorted(extra)])


def _solver_input(points):
    # Keep a solvent margin and bound the solve to one 129^3 grid per level.
    lengths = [math.ceil(max(axis) - min(axis)) + 20 for axis in zip(*points)]
    if max(lengths) > 128:
        raise ValueError("The receptor exceeds the 1 Å spacing limit for the report grid.")
    fine = ' '.join(map(str, lengths))
    coarse = ' '.join(str(2 * length) for length in lengths)
    return f"""read
  mol pqr receptor.pqr
end
elec
  mg-auto
  dime 129 129 129
  cglen {coarse}
  fglen {fine}
  cgcent mol 1
  fgcent mol 1
  mol 1
  lpbe
  bcfl sdh
  pdie 2
  sdie 78.54
  srfm smol
  chgm spl2
  srad 1.4
  swin 0.3
  sdens 10
  temp 298.15
  ion charge 1 conc 0.15 radius 2.0
  ion charge -1 conc 0.15 radius 2.0
  calcenergy no
  calcforce no
  write pot dx potential
end
quit
"""


def _executable(name):
    """Prefer the scientific host, with an optional separate APBS environment."""
    if name == 'apbs' and os.environ.get('DOCKING_UNIVERSAL_APBS'):
        path = Path(os.environ['DOCKING_UNIVERSAL_APBS']).expanduser()
        if not path.is_file():
            raise ValueError("The configured APBS executable does not exist.")
        return str(path.resolve())
    prefixes = [Path(sys.prefix)]
    if name == 'apbs':
        prefixes.append(Path(sys.prefix).parent / 'docking-universal-apbs')
    paths = [str(prefix / folder) for prefix in prefixes for folder in ('bin', 'Scripts', 'Library/bin')]
    tool = shutil.which(name, path=os.pathsep.join(paths)) or shutil.which(name)
    if not tool:
        raise ValueError(f"{name} is unavailable in the scientific environment.")
    return tool


def _run(tool, args, work):
    try:
        result = subprocess.run([_executable(tool), *args], cwd=work, text=True, errors='replace',
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180,
                                env={**os.environ, 'OMP_NUM_THREADS': '1'})
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"{tool} timed out creating the surface maps.") from exc
    if result.returncode or 'Traceback (most recent call last)' in result.stdout:
        raise ValueError(f"{tool} failed to create the receptor surfaces. {result.stdout[-350:]}")
    return result.stdout


def _sha(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def calculate_receptor_map(data, work):
    """Prepare a separate PQR, audit retained heavy atoms, and solve one APBS grid."""
    original = data.decode('ascii', errors='replace').splitlines()
    inventory = _coordinates(original)
    # Crystal headers can contain incomplete fields. The receptor atom
    # records and chain breaks are copied exactly.
    records = [line for line in original if line.startswith(('ATOM  ', 'TER'))]
    (work / 'input.pdb').write_text('\n'.join([*records, 'END', '']))
    args = ['--ff=AMBER', '--nodebump', '--noopt', '--keep-chain', 'input.pdb', 'receptor.pqr']
    log = _run('pdb2pqr', args, work)
    pqr = work / 'receptor.pqr'
    prepared = _coordinates(pqr.read_text().splitlines(), pqr=True)
    metadata = _check_copy(inventory, prepared)
    deck = _solver_input(prepared[0].values())
    (work / 'potential.in').write_text(deck)
    solve = _run('apbs', ['potential.in'], work)
    grids = [path for path in work.glob('potential*.dx') if path.stat().st_size]
    if len(grids) != 1:
        raise ValueError("APBS did not produce one complete potential grid.")
    grid = work / 'potential.dx'
    if grids[0] != grid:
        grids[0].replace(grid)
    pqr_version = re.search(r'PDB2PQR v([\d.]+)', log)
    apbs_version = re.search(r'Version APBS ([\d.]+)', solve)
    metadata.update(version=MAP_VERSION, receptor_sha256=hashlib.sha256(data).hexdigest(),
                    pqr_sha256=_sha(pqr), grid_sha256=_sha(grid),
                    pdb2pqr_args=args, apbs_input=deck, hydropathy='Kyte-Doolittle (1982)',
                    pdb2pqr=pqr_version[1] if pqr_version else 'unknown',
                    apbs=apbs_version[1] if apbs_version else 'unknown',
                    potential_limit=Surface.potential_limit, hydropathy_limit=Surface.hydropathy_limit)
    return metadata


def retained_receptor_map(cache, receptor_sha256):
    """Read a complete, hash-verified map belonging to the requested receptor."""
    cache = Path(cache)
    try:
        record = json.loads((cache / 'manifest.json').read_text())
        if (record['version'] != MAP_VERSION or record['receptor_sha256'] != receptor_sha256
                or not re.fullmatch(r'map-[a-f0-9]{32}', record['directory'])):
            return None
        directory = cache / record['directory']
        pqr, grid = (directory / name for name in MAP_FILES)
        if (directory.is_symlink() or any(path.is_symlink() for path in (pqr, grid))
                or _sha(pqr) != record['pqr_sha256'] or _sha(grid) != record['grid_sha256']):
            return None
        return dict(record, pqr=str(pqr), grid=str(grid))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def build_receptor_map(source, receptor_sha256, cache):
    """Publish a complete mapping bundle after verifying its registered source."""
    data = Path(source).read_bytes()
    if hashlib.sha256(data).hexdigest() != receptor_sha256:
        raise ValueError("The receptor no longer matches the retained structure.")
    cache = Path(cache)
    if retained := retained_receptor_map(cache, receptor_sha256):
        return retained
    cache.mkdir(parents=True, exist_ok=True)
    directory = cache / f'map-{uuid4().hex}'
    with tempfile.TemporaryDirectory(prefix='prepare-', dir=cache) as temporary:
        work = Path(temporary)
        metadata = calculate_receptor_map(data, work)
        if _sha(source) != receptor_sha256:
            raise ValueError("The receptor changed while generating its surface map.")
        bundle = work / directory.name
        bundle.mkdir()
        for name in MAP_FILES:
            (work / name).replace(bundle / name)
        record = dict(metadata, directory=directory.name)
        manifest = work / 'manifest.json'
        manifest.write_text(json.dumps(record, indent=2) + '\n')
        bundle.rename(directory)
        manifest.replace(cache / 'manifest.json')
    return dict(record, pqr=str(directory / MAP_FILES[0]), grid=str(directory / MAP_FILES[1]))


def render_receptor_surfaces(data, output, *, combined, box_image=None):
    """Build both maps locally. Persist only the final figure and its audit."""
    from .receptor_surface_figure import combine_receptor_surfaces, overlay_receptor_properties

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='du-surfaces-') as directory:
        work = Path(directory)
        metadata = calculate_receptor_map(data, work)
        grid = work / 'potential.dx'
        (work / 'surface.pml').write_text(surface_scene(grid, combined))
        _run('pymol', ['-cq', 'surface.pml'], work)
        if combined:
            span = float((work / 'span.txt').read_text())
            overlay_receptor_properties(work / 'potential.png', work / 'white.png', work / 'mask.png',
                                        span, output, box_image)
            metadata.update(mask_edge_radius_angstrom=Surface.mask_radius, view_width_angstrom=span)
        else:
            combine_receptor_surfaces(work / 'potential.png', work / 'hydropathy.png', output)
        metadata.update(hydropathy_display='white replaces potential for positive hydropathy' if combined else 'continuous',
                        sha256=hashlib.sha256(output.read_bytes()).hexdigest())
        output.with_suffix('.metadata.json').write_text(json.dumps(metadata, indent=2) + '\n')
        return metadata


def surface_caption(metadata, combined):
    """Keep the interpretive model and its differences visible in the PDF."""
    if combined:
        note = ("White marks hydrophobic residues (Kyte–Doolittle index > 0). "
                "The remaining surface shows APBS electrostatic potential, with gray at zero.")
    else:
        note = ("(A) APBS electrostatic potential. (B) Kyte–Doolittle residue hydropathy. "
                "Both views use the same orientation and scale.")
    extra = metadata['terminal_oxygens']
    if extra:
        note += " Terminal oxygen added for mapping only at " + ", ".join(extra) + "."
    return note + " Docking uses the retained receptor and scoring settings."


def add_surface_methods(provenance, metadata):
    if not metadata:
        return
    provenance['receptor_surfaces'] = metadata
    provenance['software'].extend([
        {'role': 'Surface charges and radii', 'software': 'PDB2PQR (AMBER)', 'version': metadata['pdb2pqr']},
        {'role': 'Electrostatic potential', 'software': 'APBS', 'version': metadata['apbs']},
    ])
    provenance['references'].extend([
        {'citation': 'Jurrus E et al. Improvements to the APBS biomolecular solvation software suite. Protein Sci. 2018.',
         'url': 'https://doi.org/10.1002/pro.3280'},
        {'citation': 'Kyte J, Doolittle RF. A simple method for displaying the hydropathic character of a protein. J Mol Biol. 1982.',
         'url': 'https://doi.org/10.1016/0022-2836(82)90515-0'},
    ])
