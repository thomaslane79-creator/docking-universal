"""Contact geometry from the exact PLIP report; no new chemical perception."""
import math
import xml.etree.ElementTree as ET
from ..plip_sites import retained_binding_site

# The first three colors match the retained 2D renderer legend.
STYLES = {
    'hydrogen_bond': ('Hydrogen bond', '#477ec7', True),
    'hydrophobic_interaction': ('Hydrophobic contact', '#009b49', False),
    'pi_stack': ('π–π stacking', '#33cccc', True),
    'salt_bridge': ('Salt bridge', '#d89200', True),
    'pi_cation_interaction': ('π–cation', '#b46bd3', True),
    'water_bridge': ('Water bridge', '#749dff', True),
    'halogen_bond': ('Halogen bond', '#ce55bd', True),
    'metal_complex': ('Metal coordination', '#777777', True),
}


# PoseEdit draws these three classes. Paired report figures share its palette.
PAIRED_CONTACT_PREFIXES = {
    'hydrophobic_interaction': 'plip_hydrophobic_',
    'hydrogen_bond': 'plip_hbond_',
    'pi_stack': 'plip_pistack_',
}


REPORT_CONTACT_RESIDUE_COLORS = ('#743bb5', '#8c9aa8')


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
