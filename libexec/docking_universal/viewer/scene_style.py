"""Display-only scene defaults, shared by embedded and full PyMOL."""
import math
import re
import sys

from ..figure_drawing import pymol_color, rgb, stroke, text
from ..figure_theme import Common, Gui, Scene
from ..pocket_metadata import POCKET_COLORS, POCKET_COLOR_RGB

# Older reviews stored PyMOL names. Keep their identifiers and use the same
# color for a box, its surface and its plot marker in both viewer processes.
_LEGACY_COLORS = dict(zip(
    ("red", "marine", "gold", "magenta", "cyan", "orange", "violet", "yellow"), POCKET_COLORS,
))
_LEGACY_COLORS["green"] = Common.evidence
POCKET_RGB = {**POCKET_COLOR_RGB, "du_report_unscored": rgb(Gui.supporting),
              **{key: rgb(color) for key, color in _LEGACY_COLORS.items()}}


def set_pocket_color(cmd, color, selection):
    if color in _LEGACY_COLORS:
        # Avoid redefining built-in colors used by other open objects.
        cmd.color(pymol_color(_LEGACY_COLORS[color]), selection)
        return
    if color in POCKET_RGB:
        cmd.set_color(color, POCKET_RGB[color])
    cmd.color(color, selection)



SELECTED_BOX_RADIUS = stroke(Scene.live_box_radius)


def show_removed_residue_markers(cmd, markers, *, labels_visible=True, previous_float_labels=None):
    """Replace the display-only markers at verified original coordinates."""
    name = 'du_removed_residue_locations'
    positions = [tuple(float(value) for value in item['position']) for item in markers]
    if any(len(pos) != 3 or not all(math.isfinite(value) for value in pos) for pos in positions):
        raise ValueError('Removed residue locations must contain three finite coordinates')
    if name not in cmd.get_names('objects'):
        previous_float_labels = None
    cmd.delete(name)
    if not markers:
        if previous_float_labels is not None:
            cmd.set('float_labels', previous_float_labels)
        return None
    camera = cmd.get_view()
    auto_zoom = cmd.get_setting_int('auto_zoom')
    if previous_float_labels is None:
        previous_float_labels = cmd.get_setting_int('float_labels')
    offsets = ((0, 3.2), (2.7, -3.2), (-2.7, -3.2), (2.7, 3.2), (-2.7, 3.2))
    try:
        cmd.set('auto_zoom', 0)
        for index, (marker, position) in enumerate(zip(markers, positions), start=1):
            cmd.pseudoatom(name, pos=list(position), label=marker['label'], vdw=0.85, resi=str(index),
                           color=Scene.live_marker, state=1)
        cmd.hide('everything', name)
        cmd.show('spheres', name)
        settings = {
            'label_color': pymol_color(Common.ink),
            'label_outline_color': pymol_color(Common.background),
            'label_font_id': 7,
            'label_size': text(Scene.live_marker_label),
            'label_bg_color': pymol_color(Common.background),
            'label_bg_transparency': 0.0,
            'label_bg_outline': 1,
            'label_padding': [0.17, 0.12, 0],
            'label_position': [0, 0, 1],
            'label_connector': 1,
            'label_connector_color': 'gray25',
            'label_connector_width': stroke(1.3),
        }
        for setting, value in settings.items():
            cmd.set(setting, value, name)
        for index in range(1, len(markers) + 1):
            ring, offset_index = divmod(index - 1, len(offsets))
            x, y = offsets[offset_index]
            cmd.set('label_placement_offset', [x, math.copysign(abs(y) + ring * 1.5, y), 2],
                    f'{name} and resi {index}')
        if labels_visible:
            cmd.show('labels', name)
        cmd.set('float_labels', 1 if labels_visible else previous_float_labels)
        cmd.enable(name)
    except Exception:
        cmd.delete(name)
        cmd.set('float_labels', previous_float_labels)
        raise
    finally:
        cmd.set('auto_zoom', auto_zoom)
        cmd.set_view(camera)
    return previous_float_labels


def hide_pocket_objects(cmd, hidden, previous, registered=()):
    """Toggle only pocket objects and remember which ones were enabled."""
    names = set(cmd.get_names('objects'))
    if not hidden:
        for name in previous & names:
            cmd.enable(name)
        return set()

    enabled = set(cmd.get_names('objects', enabled_only=1))
    pockets = {name for name in enabled if name in registered or re.fullmatch(
        r'(?:du_pocket_(?:space_)?\d+|pocket_\d+_cavity|.+_pocket_\d+|cavity_(?:core|ext|pocket)\d+)',
        name, re.IGNORECASE,
    )}
    for name in pockets:
        cmd.disable(name)
    return (previous & names) | pockets


def apply_native_display_scale(widget, *, system=None):
    """A saved headless PSE must not dictate the current screen's GUI scale.

    Qt scales the framebuffer separately. PyMOL also needs its own integer
    display factor for internal object-list text, menus and mouse help. Match
    the upstream Qt widget rule; do not resize the camera or molecular labels.
    """
    ratio = getattr(widget, 'devicePixelRatioF', None)
    if ratio is None:
        return
    value = float(ratio())
    if math.isfinite(value) and value > 0:
        widget.cmd.set('display_scale_factor', max(1, int(value)))
        if ((system or sys.platform) == 'darwin' and value > 1
                and getattr(widget, '_du_full_interface', False)):
            # The native Mac profile supports shaders. Its legacy glBitmap path
            # ignores Retina text scaling, even when control spacing is scaled.
            # Use textured text only while the full interface is borrowed; the
            # full-window lifecycle restores the original renderer on return.
            widget.cmd.set('use_shaders', 1)


def expand_scene_clipping(cmd, extra_bounds=None):
    """Show the complete enabled scene without altering framing or a wider slab.

    PyMOL cannot literally disable depth planes. A full bounding-box diagonal
    gives a rotation-safe slab even when the origin moves within the scene.
    CGOs have no atom extent, so the caller supplies its known box bounds.
    This is an initialization/default operation, not a render-loop override.
    """
    bounds = cmd.get_extent('enabled', state=0)
    if extra_bounds is not None:
        if bounds is None:
            bounds = extra_bounds
        else:
            bounds = [[min(bounds[0][i], extra_bounds[0][i]) for i in range(3)],
                      [max(bounds[1][i], extra_bounds[1][i]) for i in range(3)]]
    if bounds is None:
        return
    camera = list(cmd.get_view())
    values = [*bounds[0], *bounds[1], *camera]
    if not all(math.isfinite(float(v)) for v in values):
        return
    diagonal = math.sqrt(sum((bounds[1][i] - bounds[0][i]) ** 2 for i in range(3)))
    outside = math.sqrt(sum(max(bounds[0][i] - camera[12+i],
                                camera[12+i] - bounds[1][i], 0) ** 2 for i in range(3)))
    radius = diagonal + outside + 6.0  # covers surface probes and stick radii
    depth = -camera[11]
    camera[15] = min(camera[15], depth - radius)
    camera[16] = max(camera[16], depth + radius)
    cmd.set_view(camera)
