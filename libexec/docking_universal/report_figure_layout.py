"""Production layouts shared by report generation and re-export."""

import csv
import hashlib
import json
from pathlib import Path

from .pocket_metadata import LIGAND_EVIDENCE_GREEN, POCKET_COLORS
from .pose_visuals import RANK_COLOR_HEX as TOP_COLORS, paired_report_diagram_crop
from .report_figure_style import (
    CONTROL_CLUSTER_STYLE, PAIRED_INTERACTION_STYLE, POCKET_OVERVIEW_STYLE,
    SCREENING_CLUSTER_STYLE, write_figure_style,
)


def draw_report_panel_heading(fig, left, top, letter, title, *, printed_scale):
    """Draw matching label and title sizes after the PDF scales each panel."""
    width = fig.get_figwidth()
    fig.text(left, top, letter, fontsize=11 / printed_scale,
             weight='bold', va='baseline', color='#17212b')
    fig.text(left + 16 / (printed_scale * width * 72), top, title,
             fontsize=9 / printed_scale, weight='bold', va='baseline', color='#17212b')


def combine_evidence_panels(panel_a, panel_b, output, retained, visible_indices=None, *,
                            ligand_examples=(), ligand_rings=False):
    """Lay out the cropped images at equal height with a centered pocket key."""
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from PIL import Image, ImageChops

    pictures = []
    for path in (panel_a, panel_b):
        with Image.open(path) as source:
            picture = source.convert('RGB')
        bounds = ImageChops.difference(picture, Image.new('RGB', picture.size, 'white')).getbbox()
        pictures.append(picture.crop(bounds) if bounds else picture)

    indices = visible_indices if visible_indices is not None else list(range(1, min(10, len(retained)) + 1))
    pocket_key_fontsize, pocket_marker_size = 19, 11
    handles = [Line2D([], [], marker='o', color='none', markerfacecolor=POCKET_COLORS[(i-1) % len(POCKET_COLORS)],
                      markeredgecolor='#333333', markersize=pocket_marker_size, label=f'P{i}') for i in indices]
    panel_height, margin, heading = 5.6, .22, .64
    evidence_handles = []
    if ligand_rings:
        evidence_handles.append(Line2D([], [], linestyle='none', marker='o', markerfacecolor='none',
                                       markeredgecolor=LIGAND_EVIDENCE_GREEN, markeredgewidth=1.8,
                                       markersize=10, label='Site with ligand evidence'))
    elif ligand_examples:
        evidence_handles.append(Line2D([], [], color=LIGAND_EVIDENCE_GREEN, linewidth=2.6,
                                       label='Representative evidence ligand'))
    evidence_height = .36 if evidence_handles else 0
    key_height = (.51 if handles else 0) + evidence_height
    # Bound each panel's footprint so a wide structure cannot shrink the whole
    # page figure. imshow fits the full image within the slot at its own aspect.
    plot_aspect, structure_aspect = (picture.width / picture.height for picture in pictures)
    widths = [panel_height * plot_aspect, panel_height * min(1.75, max(.65, structure_aspect))]
    gap = sum(widths) * .085
    width = sum(widths) + 2 * margin + gap
    height = panel_height + heading + key_height + 2 * margin
    fig = plt.figure(figsize=(width, height), facecolor='white')
    left = margin
    printed_scale = min(7 / width, 4.15 / height)
    titles = ('Pocket prediction scores' if handles else 'Pocket predictions',
              'Pocket surfaces' if handles else 'Receptor overview')
    for label, title, picture, panel_width in zip(('A', 'B'), titles, pictures, widths):
        ax = fig.add_axes((left / width, (margin + key_height) / height,
                           panel_width / width, panel_height / height))
        ax.imshow(picture)
        ax.axis('off')
        draw_report_panel_heading(fig, left / width, 1 - (margin + .22) / height,
                                  label, title, printed_scale=printed_scale)
        left += panel_width + gap
    if handles:
        # Measure the single ranked row so even high-numbered pockets fit.
        legend_options = dict(handles=handles, loc='lower center', ncol=len(handles),
                              bbox_to_anchor=(.5, (.02 + evidence_height) / height),
                              borderaxespad=0, frameon=False, columnspacing=1.0,
                              handletextpad=.35)
        legend = fig.legend(fontsize=pocket_key_fontsize, **legend_options)
        fig.canvas.draw()
        available = fig.bbox.width * (width - 2 * margin) / width
        legend_width = legend.get_window_extent().width
        if legend_width > available:
            scale = available / legend_width
            legend.remove()
            for handle in handles:
                handle.set_markersize(pocket_marker_size * scale)
            fig.legend(fontsize=pocket_key_fontsize * scale, **legend_options)
    if evidence_handles:
        evidence_options = dict(handles=evidence_handles, loc='lower center',
                                bbox_to_anchor=(.5, .02 / height), borderaxespad=0, frameon=False,
                                handletextpad=.45)
        evidence_key = fig.legend(fontsize=16, **evidence_options)
        fig.canvas.draw()
        evidence_width = evidence_key.get_window_extent().width
        available = fig.bbox.width * (width - 2 * margin) / width
        if evidence_width > available:
            evidence_key.remove()
            fig.legend(fontsize=16 * available / evidence_width, **evidence_options)
    fig.savefig(output, dpi=240, facecolor='white')
    plt.close(fig)
    write_figure_style(output, POCKET_OVERVIEW_STYLE, visible_pockets=indices, ligand_rings=ligand_rings,
                       ligand_examples=list(ligand_examples),
                       panels_sha256=[hashlib.sha256(path.read_bytes()).hexdigest() for path in (panel_a, panel_b)])
    return True


def recompose_pocket_overview(panel_a, panel_b, metadata, output):
    """Apply the current layout to a verified pair of retained pocket panels."""
    if not (panel_a and panel_b and metadata):
        return False
    try:
        recipe = json.loads(metadata.read_text())
        panel_hashes = [hashlib.sha256(path.read_bytes()).hexdigest() for path in (panel_a, panel_b)]
        if (recipe.get('figure_style') != POCKET_OVERVIEW_STYLE
                or recipe.get('panels_sha256') != panel_hashes):
            return False
        visible = recipe['visible_pockets']
        rings, examples = recipe['ligand_rings'], recipe['ligand_examples']
    except (OSError, ValueError, KeyError, AttributeError):
        return False
    return combine_evidence_panels(panel_a, panel_b, output, [], visible,
                                   ligand_examples=examples, ligand_rings=rings)


def combine_docking_cluster_panels(panel_a, panel_b, output, *, control=False):
    """Use the report width for paired docking panels and a shared cluster key."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from PIL import Image, ImageChops

    panels = []
    for path in (panel_a, panel_b):
        with Image.open(path) as source:
            layer = source.convert("RGBA")
        white = Image.new("RGBA", layer.size, "white")
        picture = Image.alpha_composite(white, layer).convert("RGB")
        bounds = ImageChops.difference(picture, white.convert("RGB")).getbbox()
        panels.append(picture.crop(bounds) if bounds else picture)

    with panel_a.with_suffix(".csv").open(newline="") as source:
        top_clusters = [row for row in csv.DictReader(source)
                        if row["energy_rank"] in ("1", "2", "3")]

    canvas_height = 8.15
    fig = plt.figure(figsize=(16, canvas_height), facecolor="white")
    panel_bottoms = []
    for picture, slot, heading_left, letter, title in (
        (panels[0], (.022, .143, .495, .770), .022, "A",
         "Control pose clusters" if control else "Docked pose clusters"),
        (panels[1], (.575, .171, .385, .714), .555, "B",
         "Lowest-energy representatives" if control else "Cluster representatives"),
    ):
        draw_report_panel_heading(fig, heading_left, .941, letter, title, printed_scale=7 / 16)
        axes = fig.add_axes(slot, anchor="C")
        axes.imshow(picture)
        axes.set_axis_off()
        axes.apply_aspect()
        panel_bottoms.append(axes.get_position().y0)

    legend_top = min(panel_bottoms) - .022
    column_width = .33
    for row in top_clusters:
        rank = int(row["energy_rank"])
        x = .022 + (rank - 1) * column_width
        rmsd = row["rmsd_angstrom"]
        distance = "RMSD N/A" if rmsd == "NA" else f"{float(rmsd):.2f} Å RMSD"
        fig.text(x, legend_top, "●", color=TOP_COLORS[rank - 1], fontsize=15, va="top")
        population = int(row["pose_count"])
        label = f"Cluster {row['cluster_id']} ({population} {'pose' if population == 1 else 'poses'})"
        fig.text(x + .021, legend_top, label,
                 fontsize=16, weight="bold", va="top")
        fig.text(x + .021, legend_top - .040, f"{float(row['best_energy_kcal_per_mol']):.2f} kcal/mol  ·  {distance}",
                 fontsize=15, va="top")
    footer_depth = .095
    if control:
        fig.text(.5, legend_top - .080, "Energy and RMSD minima can come from different poses.",
                 ha="center", va="top", fontsize=14, color="#465560")
        footer_depth = .118
    from matplotlib.transforms import Bbox

    fig.savefig(output, dpi=240, facecolor="white", bbox_inches=Bbox.from_extents(0, (legend_top - footer_depth) * canvas_height, 16, canvas_height))
    plt.close(fig)
    write_figure_style(output, CONTROL_CLUSTER_STYLE if control else SCREENING_CLUSTER_STYLE)
    return True


def paired_plip_contact_kinds(diagram, *, manifest=None, plip_xml=None):
    """Distinguish a verified empty ligand site from missing contact evidence."""
    import xml.etree.ElementTree as ET
    from docking_universal.plip_sites import retained_binding_site

    try:
        xml = json.loads(Path(manifest or Path(diagram).with_suffix('.manifest.json')).read_text()).get('plip_xml')
    except (OSError, ValueError, AttributeError):
        return None
    xml = plip_xml or xml
    if xml:
        try:
            site = retained_binding_site(ET.parse(xml).getroot())
            interactions = site.find('interactions')
            if interactions is not None:
                return {contact.tag for contact in interactions.findall('*/*')}
        except (OSError, ValueError, ET.ParseError):
            pass
    return None


def paired_contact_figure_note(diagram, **evidence):
    if paired_plip_contact_kinds(diagram, **evidence) == set():
        return 'PLIP detected no contacts for this representative.'
    return 'The shared key identifies displayed residues and interaction types.'


def retained_control_pair(report, role):
    """Read one exact pair recorded by the shared control renderer."""
    try:
        receipt = json.loads((report / 'control_paired_interactions.json').read_text())
        if receipt.get('schema') != 'docking-universal-paired-control-v1':
            return None
        pair = next((item for item in receipt['pairs'] if item.get('role') == role), None)
        if pair and all(
            hashlib.sha256(Path(pair[key]).read_bytes()).hexdigest() == pair.get(key + '_sha256')
            for key in ('scene', 'diagram')
        ):
            return pair
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        pass
    return None


def experimental_reference_files(report):
    """Return the verified experimental pair and its portable contact records."""
    pair = retained_control_pair(report, 'experimental')
    if not pair or paired_report_diagram_crop(pair['scene'], pair['diagram']) is None:
        return {}
    diagram = Path(pair['diagram'])
    metadata = diagram.with_suffix('.manifest.json')
    if paired_plip_contact_kinds(diagram, manifest=metadata) is None:
        return {}
    xml = Path(json.loads(metadata.read_text())['plip_xml'])
    return {'control_experimental_2d': diagram, 'control_experimental_2d_metadata': metadata,
            'control_experimental_3d': Path(pair['scene']), 'control_experimental_plip_xml': xml}


def keep_report_headings(story):
    """Keep headings with the first visible content of each report section."""
    from reportlab.platypus import KeepTogether, PageBreak, Paragraph, Spacer
    following = None
    gaps = []
    for item in reversed(story):
        if isinstance(item, Spacer):
            gaps.append(item)
            continue
        if isinstance(item, Paragraph) and item.getKeepWithNext():
            if following is None or isinstance(following, PageBreak):
                item.keepWithNext = False
            else:
                for gap in gaps:
                    gap.keepWithNext = True
        gaps.clear()
        following = item
    # ReportLab can split an outer keep-with-next group at an inner
    # KeepTogether, leaving the heading behind when the figure advances.
    # Give the heading, artwork, and caption a single page-fit decision.
    flowables = []
    leading = []
    for item in story:
        if item.getKeepWithNext():
            leading.append(item)
            continue
        if leading and isinstance(item, KeepTogether):
            flowables.append(KeepTogether([*leading, *item._content], maxHeight=item._maxHeight))
        else:
            flowables.extend(leading)
            flowables.append(item)
        leading.clear()
    flowables.extend(leading)
    return flowables


def combine_paired_interaction(pair, output, *, screening_control_reference=False):
    """Place one verified 3D scene and its matching 2D diagram together."""
    from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps
    scene, diagram = Path(pair['scene']), Path(pair['diagram'])
    manifest = pair.get('diagram_manifest')
    artwork = paired_report_diagram_crop(scene, diagram, manifest=manifest)
    kinds = paired_plip_contact_kinds(diagram, manifest=manifest, plip_xml=pair.get('plip_xml'))
    if artwork is None or kinds is None:
        return False
    try:
        metadata = json.loads(Path(manifest or diagram.with_suffix('.manifest.json')).read_text())
        if metadata.get('ligand_carbon_color') is not None:
            return False
    except (OSError, ValueError, AttributeError):
        return False
    from docking_universal.viewer.plip_contacts import (PAIRED_CONTACT_PREFIXES,
                                                         REPORT_CONTACT_RESIDUE_COLORS, STYLES)

    panels = []
    for source in (scene, diagram):
        with Image.open(source) as original:
            picture = original.convert('RGB')
        if source == diagram:
            picture = picture.crop((0, 0, picture.width, round(picture.height * artwork)))
        bounds = ImageChops.difference(picture, Image.new('RGB', picture.size, 'white')).getbbox()
        if bounds:
            picture = picture.crop((max(0, bounds[0]-20), max(0, bounds[1]-20),
                                    min(picture.width, bounds[2]+20), min(picture.height, bounds[3]+20)))
        panels.append(picture)
    panel_width = 1125
    scene_panel = ImageOps.contain(panels[0], (panel_width, 810), Image.Resampling.LANCZOS)
    # Keep the interaction diagram subordinate to the 3D structure.
    diagram_panel = ImageOps.contain(
        panels[1], (round(panel_width * 0.85), round(scene_panel.height * 0.85)),
        Image.Resampling.LANCZOS,
    )
    panels = (scene_panel, diagram_panel)
    diagram_column = 55 + panel_width + 40
    panel_lefts = (55 + (panel_width - scene_panel.width) // 2,
                   diagram_column + (panel_width - diagram_panel.width) // 2)
    panel_height = max(picture.height for picture in panels)
    legend_y = 170 + panel_height + 43
    no_contacts = kinds == set()
    contact_colors = [(STYLES[kind][0], STYLES[kind][1])
                      for kind in PAIRED_CONTACT_PREFIXES if kind in kinds]
    height = legend_y + 51
    canvas = Image.new('RGB', (2400, height), 'white')
    draw = ImageDraw.Draw(canvas)
    font_path = Path('/System/Library/Fonts/Helvetica.ttc')
    def font(size):
        return ImageFont.truetype(str(font_path), size) if font_path.is_file() else ImageFont.load_default()
    rank = int(pair.get('energy_rank', 1))
    if not screening_control_reference:
        color = pair['color']
        draw.rounded_rectangle((15, 15, 2385, height - 15), radius=38, outline=color, width=10)
        draw.rounded_rectangle((65, 42, 125, 102), radius=9, fill=color)
        draw.text((95, 72), 'ABC'[rank-1], fill='white', font=font(42), anchor='mm')
    heading = pair.get('heading') or f"Energy rank {rank}  ·  Cluster {pair['cluster_id']}  ·  {pair.get('score') or 'N/A'} kcal/mol"
    draw.text((65 if screening_control_reference else 150, 42), heading, fill='#1c2b38', font=font(52))
    panel_titles = ('3D · pose and nearby residues', '2D · PLIP detected no contacts') if no_contacts else (
        '3D · pose and contacting residues', '2D · PLIP interactions',
    )
    for title, picture, left in zip(panel_titles, panels, panel_lefts):
        draw.text((left + picture.width // 2, 120), title, fill='#334a5a',
                  font=font(38), anchor='mt')
    canvas.paste(scene_panel, (panel_lefts[0], 170 + (panel_height - scene_panel.height) // 2))
    # Center the visible diagram strokes in the artwork row. Sparse labels and
    # bonds at the edges can pull the bounding box away from the molecule.
    ink = ImageOps.invert(diagram_panel.convert('L'))
    ink = ink.resize((128, 128), Image.Resampling.BOX)
    weights = list(ink.resize((1, 128), Image.Resampling.BOX).tobytes())
    total_ink = sum(weights)
    diagram_center = diagram_panel.height / 2
    if total_ink:
        diagram_center = diagram_panel.height * sum(
            (y + 0.5) * weight for y, weight in enumerate(weights)
        ) / (128 * total_ink)
    diagram_offset = round(panel_height / 2 - diagram_center)
    diagram_offset = min(max(0, diagram_offset), panel_height - diagram_panel.height)
    canvas.paste(diagram_panel, (panel_lefts[1], 170 + diagram_offset))
    residue_colors = REPORT_CONTACT_RESIDUE_COLORS
    items = [('3D residues:', None, False)]
    if not no_contacts:
        items.append(('PLIP contact', residue_colors[0], False))
    items.append(('Binding-site residue' if no_contacts else 'Other binding-site residue', residue_colors[1], False))
    if contact_colors:
        items.append(('Contact lines:', None, False))
        items.extend((label, line_color, True) for label, line_color in contact_colors)
    legend_font = font(34)
    gap = 24
    width_for_icons = sum(42 if swatch else 0 for _, swatch, _ in items)
    width_for_text = sum(draw.textlength(label, font=legend_font) for label, _, _ in items)
    space_for_text = canvas.width - 140 - width_for_icons - gap * (len(items) - 1)
    if width_for_text > space_for_text:
        legend_font = font(int(34 * space_for_text / width_for_text))
    total_width = (width_for_icons + gap * (len(items) - 1)
                   + sum(round(draw.textlength(label, font=legend_font)) for label, _, _ in items))
    x = (canvas.width - total_width) // 2
    for label, swatch, dashed in items:
        if swatch and dashed:
            for offset in (0, 18):
                draw.rounded_rectangle((x + offset, legend_y - 3, x + offset + 13,
                                        legend_y + 3), radius=2, fill=swatch, outline='#333333')
        elif swatch:
            draw.rectangle((x, legend_y - 12, x + 25, legend_y + 12), fill=swatch)
        if swatch:
            x += 42
        draw.text((x, legend_y), label, fill='#243744', font=legend_font, anchor='lm')
        x += round(draw.textlength(label, font=legend_font)) + gap

    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output, dpi=(220, 220))
    write_figure_style(output, PAIRED_INTERACTION_STYLE)
    return True


def combine_ligand_evidence_panels(panel_a, panel_b, output):
    """Compose a labeled pair of interaction images."""
    from PIL import Image, ImageChops, ImageDraw, ImageFont

    a = Image.open(panel_a).convert("RGB")
    b = Image.open(panel_b).convert("RGB")
    bbox = ImageChops.difference(b, Image.new("RGB", b.size, "white")).getbbox()
    if bbox:
        # Keep only a narrow visual margin around the receptor.  The source
        # render's former wide margin made the protein appear misaligned even
        # when the composite frames had identical bounds.
        pad = 30
        b = b.crop((max(0, bbox[0]-pad), max(0, bbox[1]-pad), min(b.width, bbox[2]+pad), min(b.height, bbox[3]+pad)))
    canvas_w, canvas_h = 4800, 2400
    margin, gap, label_h = 70, 60, 150
    left_w, legend_col_w = 1800, 480
    right_w = canvas_w - 2 * margin - 2 * gap - left_w - legend_col_w

    def fit(image, width, height):
        ratio = min(width / image.width, height / image.height)
        return image.resize((int(image.width * ratio), int(image.height * ratio)), Image.Resampling.LANCZOS)

    a = fit(a, left_w, canvas_h - 2 * margin - label_h)
    b = fit(b, right_w - 80, 1600)
    canvas = Image.new("RGB", (canvas_w, canvas_h), "white")
    group_height = max(a.height, b.height)
    a_x = margin + (left_w - a.width) // 2
    a_y = margin + label_h + (group_height - a.height) // 2
    b_x = margin + left_w + gap + (right_w - b.width) // 2
    b_y = margin + label_h + (group_height - b.height) // 2
    canvas.paste(a, (a_x, a_y))
    canvas.paste(b, (b_x, b_y))
    draw = ImageDraw.Draw(canvas)
    font_path = Path("/System/Library/Fonts/Helvetica.ttc")
    font = ImageFont.truetype(str(font_path), 80) if font_path.is_file() else ImageFont.load_default()
    label_y = max(36, min(a_y, b_y) - 115)
    draw.text((margin, label_y), "A", fill="black", font=font)
    draw.text((b_x, label_y), "B", fill="black", font=font)
    content = ImageChops.difference(canvas, Image.new("RGB", canvas.size, "white")).getbbox()
    if content:
        canvas = canvas.crop((max(0, content[0] - 35), 0, min(canvas.width, content[2] + 35),
                              min(canvas.height, content[3] + 70)))
    canvas.save(output, quality=95, dpi=(440, 440))
    return True


def combine_cluster_snapshots(analysis, rows, output):
    """Build a compact, consistently labeled figure from up to three 3D renders."""
    from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps

    colors = TOP_COLORS
    entries = []
    for index, row in enumerate(rows[:3]):
        try:
            cluster_id = int(row["cluster_id"])
        except (KeyError, TypeError, ValueError):
            continue
        source = analysis / f"cluster_{cluster_id:03d}" / "interactions" / "complex_plip_all_in_one.png"
        if source.is_file():
            entries.append((row, source, colors[index]))
    if not entries:
        return False

    font_path = Path("/System/Library/Fonts/Helvetica.ttc")
    label_font = ImageFont.truetype(str(font_path), 168) if font_path.is_file() else ImageFont.load_default()
    caption_font = ImageFont.truetype(str(font_path), 120) if font_path.is_file() else ImageFont.load_default()
    cell_w, image_h = 3600, 2400
    if len(entries) == 1:
        canvas_w, canvas_h = 2800, 1940
        positions = [(350, 140)]
        cell_w, image_h = 2100, 1320
    elif len(entries) == 2:
        canvas_w, canvas_h = 7544, 2780
        positions = [(20, 60), (3860, 60)]
    else:
        # Three selected clusters need enough area for inspection.  Put two
        # panels across the top and the third beneath them rather than making
        # three unreadably narrow horizontal thumbnails.
        # The 16 px border expands each 1800 px panel to 1832 px.  Use the
        # same 88 px frame-to-frame spacing horizontally and vertically.
        canvas_w, canvas_h = 7544, 5440
        image_h = 2400
        positions = [(20, 60), (3860, 60), (1940, 2700)]
    canvas = Image.new("RGB", (canvas_w, canvas_h), "white")
    draw = ImageDraw.Draw(canvas)
    panel_letters = "ABC"
    sources = []
    for index, ((row, source, color), (x, y)) in enumerate(zip(entries, positions)):
        snapshot = Image.open(source).convert("RGB")
        content = ImageChops.difference(snapshot, Image.new("RGB", snapshot.size, "white")).getbbox()
        if content:
            pad = 64
            snapshot = snapshot.crop((
                max(0, content[0] - pad), max(0, content[1] - pad),
                min(snapshot.width, content[2] + pad), min(snapshot.height, content[3] + pad),
            ))
        # Retain the complete labeled snapshot. Filling a wider panel with
        # ImageOps.fit crops top/bottom callouts even though the PyMOL PNG is
        # intact. White-only trimming above keeps the framing compact.
        inner_w = int((cell_w - 72) * 0.92)
        # Reserve a clear header inside the border for the panel letter.
        header_h = 260
        inner_h = int((image_h - header_h - 48) * 0.92)
        snapshot = ImageOps.contain(
            snapshot, (inner_w, inner_h),
            method=Image.Resampling.LANCZOS,
        )
        frame = Image.new("RGB", (cell_w, image_h), "white")
        frame.paste(snapshot, ((cell_w - snapshot.width) // 2,
                               header_h + (image_h - header_h - snapshot.height) // 2))
        frame = ImageOps.expand(frame, border=32, fill="white")
        frame_draw = ImageDraw.Draw(frame)
        frame_draw.rounded_rectangle((16, 16, frame.width - 17, frame.height - 17),
                                     radius=120, outline=color, width=32)
        canvas.paste(frame, (x, y))
        draw.text((x + 144, y + 100), panel_letters[index], fill=color, font=label_font)
        score = row.get("best_energy_kcal_per_mol", "NA")
        caption = f"Energy rank {row.get('energy_rank', index + 1)} | Cluster {row.get('cluster_id', 'NA')} | Energy {score} kcal/mol"
        bounds = draw.textbbox((0, 0), caption, font=caption_font)
        draw.text((x + (cell_w - (bounds[2] - bounds[0])) / 2, y + image_h + 96), caption, fill=color, font=caption_font)
        sources.append(str(source.resolve()))
    output.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output, dpi=(440, 440))
    output.with_suffix(".manifest.json").write_text(json.dumps({
        "schema_name": "docking-universal-top-cluster-snapshots", "schema_version": 1,
        "selection": "up to three lowest-energy distinct clusters",
        "snapshot_count": len(entries), "sources": sources,
        "color_order": list(colors[:len(entries)]),
    }, indent=2) + "\n")
    return True
