"""Report composition for the optional receptor surface views."""

from .figure_drawing import flatten_image, stroke, text, themed_plot
from .figure_theme import Common, Layout, Surface
from .report_figure_layout import draw_report_panel_heading


def _surface_picture(path):
    from PIL import Image, ImageChops
    with Image.open(path) as source:
        picture = flatten_image(source)
    bounds = ImageChops.difference(picture, Image.new("RGB", picture.size, Common.background)).getbbox()
    if not bounds or min(*bounds[:2], picture.width - bounds[2], picture.height - bounds[3]) < 1:
        raise ValueError("Receptor surface is empty or clipped.")
    return picture.crop(bounds), bounds


def _surface_scale(fig, rect, palette, limit):
    from matplotlib.colors import LinearSegmentedColormap, Normalize
    from matplotlib.colorbar import ColorbarBase
    bar = ColorbarBase(fig.add_axes(rect), cmap=LinearSegmentedColormap.from_list('surface', palette),
                       norm=Normalize(-limit, limit), orientation="horizontal", ticks=[])
    bar.outline.set_visible(False)


def surface_materials(potential, white, mask, span):
    """Antialias the binary mask at mesh scale without filtering either shading pass."""
    import math
    import numpy as np
    from PIL import Image, ImageChops, ImageFilter

    if not math.isfinite(span) or span <= 0:
        raise ValueError("Invalid receptor camera span.")
    field, bounds = _surface_picture(potential)
    with Image.open(white) as light, Image.open(mask) as raw, Image.open(potential) as full:
        if full.size != raw.size or light.size != raw.size or raw.width != raw.height:
            raise ValueError("Receptor shading passes have different viewports.")
        radius = Surface.mask_radius * raw.width / span
        lit = light.crop(bounds).convert("RGB")
        coverage = raw.crop(bounds).convert("L").point(lambda v: 255 if v >= 128 else 0)
    # Normalize over visible protein only. Otherwise the black exterior of
    # the mask creates a colored fringe where white meets the page.
    visible = ImageChops.difference(field, Image.new('RGB', field.size, Common.background))
    visible = visible.convert('L').point(lambda v: 255 if v else 0)
    blur = ImageFilter.GaussianBlur(radius)
    weight = np.asarray(visible.filter(blur), dtype=np.float32)
    fraction = np.asarray(coverage.filter(blur), dtype=np.float32) / np.maximum(1., weight)
    # Retain a narrow antialiased transition centered on 50% coverage.
    alpha = np.clip(.5 + (fraction - .5) * max(1., radius), 0., 1.)
    return Image.composite(lit, field, Image.fromarray((alpha * 255).astype('uint8')))


@themed_plot
def overlay_receptor_properties(potential, white, mask, span, output, box_image=None):
    """Display the PyMOL overlay once. Both keys belong under the surface."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import Patch

    picture = surface_materials(potential, white, mask, span)
    width = Layout.width_inches if box_image else Layout.width_inches / 2
    height = Surface.height_inches
    fig = plt.figure(figsize=(width, height))
    if box_image:
        draw_report_panel_heading(fig, .02, .944, "A", "Docking region", printed_scale=1.)
        draw_report_panel_heading(fig, .52, .944, "B", "Receptor surface", printed_scale=1.)
        left = fig.add_axes((.02, .07, .46, .82))
        left.imshow(plt.imread(str(box_image)), interpolation="lanczos")
        left.axis('off')
        rect = (.52, .225, .46, .675)
    else:
        rect = (.02, .225, .96, .75)
    axes = fig.add_axes(rect)
    axes.imshow(picture, interpolation="lanczos")
    axes.axis('off')
    center = rect[0] + rect[2] / 2
    edge = Surface.potential_limit
    key_width = .78 * rect[2]
    key_left = center - key_width / 2
    _surface_scale(fig, (key_left, .17, key_width, .029), Surface.potential, edge)
    font = text(Surface.key_points, legend=True)
    for x, label, align in ((0, f"−{edge:g}", 'left'), (.5, "Electrostatic potential (kT/e)", 'center'),
                            (1, f"+{edge:g}", 'right')):
        fig.text(key_left + x * key_width, .114, label, ha=align, fontsize=font)
    key = Patch(facecolor=Surface.hydrophobic, edgecolor=Common.secondary, linewidth=stroke(.65),
                label="Hydrophobic residues (Kyte–Doolittle > 0)")
    fig.legend(handles=[key], loc="center", bbox_to_anchor=(center, .049), fontsize=font,
               handlelength=1.12, handletextpad=.6, frameon=False)
    fig.savefig(output, dpi=Surface.dpi, facecolor=Common.background)
    plt.close(fig)


@themed_plot
def combine_receptor_surfaces(potential, hydropathy, output):
    """Two views of one surface, cropped identically with independent, fixed keys."""
    from PIL import ImageChops
    import matplotlib.pyplot as plt

    (a, first_bounds), (b, second_bounds) = map(_surface_picture, (potential, hydropathy))
    pictures = [a, b]
    if first_bounds != second_bounds or not ImageChops.difference(*pictures).getbbox():
        raise ValueError("The receptor maps must show distinct properties from the same view.")
    fig = plt.figure(figsize=(Layout.width_inches, Surface.height_inches))
    for i, (title, palette, limit, labels) in enumerate((
        ("Electrostatic potential", Surface.potential, Surface.potential_limit, ("Negative", "Positive")),
        ("Residue hydrophobicity", Surface.hydropathy, Surface.hydropathy_limit, ("Hydrophilic", "Hydrophobic")),
    )):
        left = .02 + i * .5
        draw_report_panel_heading(fig, left, .944, "AB"[i], title, printed_scale=1.)
        axes = fig.add_axes((left, .195, .46, .7))
        axes.imshow(pictures[i])
        axes.axis("off")
        _surface_scale(fig, (left + .052, .141, .356, .026), palette, limit)
        font = text(Surface.key_points, legend=True)
        for x, alignment, label in ((0, "left", labels[0]), (1, "right", labels[1])):
            value = f"−{limit:g}" if x == 0 else f"+{limit:g}"
            fig.text(left + .052 + x * .356, .087, f"{label} ({value})", fontsize=font, ha=alignment)
        fig.text(left + .23, .087, "0", fontsize=font, ha="center")
        fig.text(left + .23, .022, "Potential (kT/e)" if i == 0 else "Kyte–Doolittle index",
                 fontsize=font, ha="center", color=Common.secondary)
    fig.savefig(output, dpi=Surface.dpi, facecolor=Common.background)
    plt.close(fig)
