"""Contact geometry from the exact PLIP report; no new chemical perception."""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from ..plip_sites import retained_binding_site

from ..figure_theme import Contact

STYLES = Contact.styles
# PoseEdit draws these three classes. Paired report figures share its palette.
PAIRED_CONTACT_PREFIXES = {
    'hydrophobic_interaction': 'plip_hydrophobic_',
    'hydrogen_bond': 'plip_hbond_',
    'pi_stack': 'plip_pistack_',
}


REPORT_CONTACT_RESIDUE_COLORS = Contact.residue_colors


@dataclass(frozen=True)
class ContactMeasurement:
    residue: dict
    kind: str
    distances: tuple[tuple[str, float], ...]
    angle: float | None
    donor_atom_id: str = ''
    acceptor_atom_id: str = ''
    protein_role: str = ''


def contact_measurements(path):
    """Expose only measurements recorded for the retained PLIP binding site."""
    def measure(item, name):
        try:
            value = float(item.findtext(name) or '')
        except ValueError:
            return None
        return value if math.isfinite(value) else None

    site = retained_binding_site(ET.parse(path).getroot())
    rows = []
    for item in site.findall('interactions/*/*'):
        kind = item.tag
        if kind not in STYLES:
            continue
        distance_fields = {
            'hydrogen_bond': (('dist_d-a', 'D–A'), ('dist_h-a', 'H–A')),
            'water_bridge': (('dist_d-w', 'D–water'), ('dist_a-w', 'A–water')),
            'pi_stack': (('centdist', 'Centroids'),),
        }.get(kind, (('dist', ''),))
        distances = tuple((label, value) for field, label in distance_fields
                          if (value := measure(item, field)) is not None)
        angle_field = 'angle' if kind == 'pi_stack' else 'don_angle'
        angle = measure(item, angle_field)
        residue = {key: item.findtext(tag) or '' for key, tag in
                   (('chain', 'reschain'), ('number', 'resnr'), ('name', 'restype'))}
        donor = acceptor = protein_role = ''
        if kind == 'hydrogen_bond':
            donor = (item.findtext('donoridx') or '').strip()
            acceptor = (item.findtext('acceptoridx') or '').strip()
            protein_role = {'true': 'Donor', 'false': 'Acceptor'}.get(
                (item.findtext('protisdon') or '').strip().lower(), '')
        rows.append(ContactMeasurement(residue, STYLES[kind][0], distances, angle, donor, acceptor, protein_role))
    return rows


def style_paired_report_contacts(cmd):
    selections = cmd.get_names('selections')
    for prefix, color in zip(
        ('plip_binding_site_chain_', 'plip_contact_residues_chain_'),
        reversed(REPORT_CONTACT_RESIDUE_COLORS),
    ):
        names = [name for name in selections if name.startswith(prefix)]
        if names:
            cmd.set_color(prefix + 'report', [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)])
            cmd.color(prefix + 'report', ' or '.join(names))
    for kind, prefix in PAIRED_CONTACT_PREFIXES.items():
        color = STYLES[kind][1].lstrip('#')
        cmd.set_color(kind, [int(color[i:i + 2], 16) / 255 for i in (0, 2, 4)])
        for name in cmd.get_names('objects'):
            if name.startswith(prefix):
                cmd.color(kind, name)
                if kind == 'hydrogen_bond' and cmd.get_type(name) == 'object:measurement':
                    cmd.set('dash_color', kind, name)
    if 'PLIP_metal' in cmd.get_names('objects'):
        cmd.disable('PLIP_metal')


def contacts(path):
    site = retained_binding_site(ET.parse(path).getroot())
    def coord(item, name):
        node = item.find(name)
        if node is None:
            return None
        point = tuple(float(node.findtext(axis)) for axis in 'xyz')
        if not all(math.isfinite(v) for v in point):
            raise ValueError('Non-finite PLIP contact coordinates')
        return point
    result = []
    for item in site.findall('interactions/*/*'):
        if item.tag not in STYLES:
            continue
        first, second = ('metalcoo', 'targetcoo') if item.tag == 'metal_complex' else ('ligcoo', 'protcoo')
        a, b = coord(item, first), coord(item, second)
        if a is None or b is None:
            continue
        residue = dict(chain=item.findtext('reschain') or '', number=item.findtext('resnr') or '',
                       name=item.findtext('restype') or '')
        water = coord(item, 'watercoo') if item.tag == 'water_bridge' else None
        for start, end in ([(a, water), (water, b)] if water is not None else [(a, b)]):
            result.append(dict(kind=item.tag, residue=residue, start=start, end=end))
    return result
