#!/usr/bin/env python3
"""Generate final report figures directly from retained docking artifacts."""

import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import os
import shutil
import subprocess
from tempfile import TemporaryDirectory
from docking_universal.sdf_io import read_sdf, sdf_writer, read_mol
import sys
from pathlib import Path

from docking_universal.figure_theme import Common, Plot, Scene
from docking_universal.figure_drawing import (
    flatten_image, gap as spacing, image_font, marker_area, pixels, pymol_color, pymol_output_settings,
    rgb as normalized_rgb, stroke, text as font_size, themed_plot, style_molecule,
)
from docking_universal_box_candidates import config_geometry, grouped_fpocket_boxes
from docking_universal.pose_visuals import cluster_color, paired_report_diagram_crop, write_pose_view
from docking_universal.services.reclustering import CURRENT_CLUSTERING_METHOD
from docking_universal.pocket_metadata import POCKET_COLORS, LIGAND_EVIDENCE_GREEN, region_display_label, region_pocket_number


from docking_universal.pose_visuals import RANK_COLOR_HEX as TOP_COLORS, RANK_COLORS, REPORT_POSE_COLORS
from docking_universal.report_figure_layout import (
    combine_cluster_snapshots, combine_docking_cluster_panels, combine_evidence_panels,
    combine_ligand_evidence_panels,
)
from docking_universal.report_figure_style import (
    DOCKING_REGION_STYLE, POSE_OVERLAY_STYLE, read_figure_style, renderer_fingerprint, write_figure_style,
)
EVIDENCE_GREEN = LIGAND_EVIDENCE_GREEN
POCKET_PYMOL_NAMES = ('red', 'marine', 'gold', 'magenta', 'cyan', 'orange', 'violet', 'brown', 'pink', 'slate') + tuple(f'du_pocket_color_{i}' for i in range(11, len(POCKET_COLORS) + 1))


def pocket_color_definitions():
    """Use identical RGB values in plots and every generated PyMOL scene."""
    palette = dict(zip(POCKET_PYMOL_NAMES, POCKET_COLORS))
    palette["green"] = Common.evidence
    palette.update(zip(SITE_PYMOL_COLORS, SITE_HEX_COLORS))
    return [f"set_color {name}, {list(normalized_rgb(color))}" for name, color in palette.items()]


def pocket_engine_name(rows):
    """Return the detector label recorded by a normalized pocket table."""
    engines = {
        str(row.get("pocket_engine", "")).strip().lower()
        for row in rows if str(row.get("pocket_engine", "")).strip()
    }
    if engines == {"p2rank"}:
        return "P2Rank"
    if engines == {"fpocket"} or not engines:
        return "fpocket"
    return "/".join(sorted(engines))


def pocket_score(row):
    """Read the normalized detector score while supporting legacy fpocket tables."""
    return row.get("rank_score", row.get("score"))


def pocket_recovery(group):
    """Read detector-neutral recovery evidence, including legacy studies."""
    return group.get("pocket_recovery") or group.get("fpocket_recovery") or {}


def read_json(path):
    try:
        return json.loads(Path(path).read_text()) if path and Path(path).is_file() else {}
    except (OSError, ValueError, TypeError):
        return {}


def choose_protocol(control):
    candidates = list(control.glob("**/protocol.json")) if control else []
    if not candidates:
        return None

    def rank(path):
        record = read_json(path)
        acceptance = record.get("acceptance", {})
        return (
            int(bool(record.get("unknown_docking_allowed"))),
            int(bool(acceptance.get("sampling_pass") and acceptance.get("ranking_pass") and acceptance.get("seed_requirement_pass"))),
            int(acceptance.get("independent_seed_count", 0) or 0),
        )

    return max(candidates, key=rank)


def discover_control(study):
    for manifest_path in sorted(study.glob("compounds/*/screen_manifest.json")):
        protocol = Path(str(read_json(manifest_path).get("protocol", ""))).expanduser()
        if not protocol.is_file():
            continue
        for parent in protocol.parents:
            if parent.name == "control":
                return parent
    return None


def pymol_executable(requested):
    explicit = Path(requested).expanduser()
    if explicit.is_file():
        return explicit
    found = shutil.which(requested)
    if found:
        return Path(found)
    adjacent = Path(sys.executable).resolve().parent / "pymol"
    return adjacent if adjacent.is_file() else None


def plip_executable():
    candidates = [shutil.which("plip"), Path(sys.executable).resolve().parent / "plip"]
    return next((Path(value).resolve() for value in candidates if value and Path(value).is_file()), None)


def first(root, patterns):
    for pattern in patterns:
        hits = sorted(root.glob(pattern))
        if hits:
            return hits[0]
    return None


def read_key_value_tsv(path):
    values = {}
    if not path:
        return values
    try:
        with Path(path).open(newline="") as handle:
            for row in csv.reader(handle, delimiter="\t"):
                if len(row) >= 2:
                    values[row[0]] = row[1]
    except OSError:
        pass
    return values


def cavity_artifacts(study):
    diagnostics = first(study, [
        "preparation/*_receptor_prep/cavity/pocket_selection_diagnostics.tsv",
        "**/cavity/pocket_selection_diagnostics.tsv",
    ])
    if not diagnostics:
        summary = read_json(study / "report" / "study_summary.json")
        region = next(iter(summary.get("selected_docking_regions") or []), {})
        locked_box = region.get("box") or summary.get("configured_locked_inputs", {}).get("box")
        box = study / Path(str(locked_box or "")).expanduser()
        candidate = box.parent / "pocket_selection_diagnostics.tsv"
        if candidate.is_file():
            diagnostics = candidate
        else:
            receptor_source = Path(str((summary.get('pocket_detection') or {}).get('receptor') or ''))
            if receptor_source.is_absolute() and receptor_source.is_file():
                candidate = receptor_source.parent.parent / 'cavity' / 'pocket_selection_diagnostics.tsv'
                if candidate.is_file():
                    diagnostics = candidate
    if not diagnostics:
        return None, None, None
    manifest = read_key_value_tsv(first(study, [
        "compounds/*/seed_*/docking/run_manifest.tsv", "**/docking/run_manifest.tsv",
    ]))
    selected_config = Path(manifest.get("config", "")).name
    if not selected_config:
        preparation_config = first(diagnostics.parent, ["*_pocket*.conf"])
        selected_config = preparation_config.name if preparation_config else ""
    selected_stem = Path(selected_config).stem if selected_config else ""
    selected_pml = diagnostics.parent / f"{selected_stem}.pml" if selected_stem else None
    if not selected_pml or not selected_pml.is_file():
        selected_pml = first(diagnostics.parent, ["*_pocket*.pml"])
    return diagnostics, selected_config or None, selected_pml


def cavity_receptor(diagnostics, recorded_receptor=None):
    """Resolve the receptor from the protocol, including split preparation layouts."""
    if recorded_receptor and Path(recorded_receptor).is_file():
        return Path(recorded_receptor)
    return first(diagnostics.parent.parent, ["receptor/*.pdb"])


def _selected_pocket_files(selected_rows, selected_configs):
    """Map generated pocket<N> box names to the retained fpocket files."""
    retained = [row for row in selected_rows if row.get("decision") == "selected"]
    retained.sort(key=lambda row: int(row.get("rank_order", 999999)))
    selected = []
    for config in selected_configs or []:
        match = __import__("re").search(r"pocket(\d+)", str(config or ""), __import__("re").I)
        index = int(match.group(1)) - 1 if match else -1
        if 0 <= index < len(retained):
            selected.append((str(config), retained[index].get("pocket_file")))
    return selected


def selected_box_pocket_grid(cavity, receptor, selected_pairs, additional_regions):
    """Find verified P2Rank pocket grids intersecting any selected box."""
    from docking_universal.services.pocket_space import cached
    from docking_universal.pocket_sites import ligand_fits
    geometries = []
    for config, _ in selected_pairs:
        path = Path(config)
        if not path.is_absolute():
            path = Path(cavity) / path
        if path.is_file():
            geometries.append(config_geometry(path))
    for region in additional_regions:
        geometry = region.get('geometry') or {}
        if all(geometry.get(f'{kind}_{axis}') is not None for kind in ('center', 'size') for axis in 'xyz'):
            geometries.append(geometry)
    if not geometries:
        return None, set()
    for path in (Path(cavity) / 'pocket_space_visuals').glob('*/manifest.json'):
        try:
            record = json.loads(path.read_text())
            if Path(record['receptor']).resolve() != Path(receptor).resolve():
                continue
            manifest = cached(record)
            if not manifest:
                continue
            ranks = set()
            with gzip.open(manifest['grid'], 'rt') as handle:
                for line in handle:
                    if not line.startswith(('ATOM  ', 'HETATM')):
                        continue
                    point = tuple(float(line[i:i + 8]) for i in (30, 38, 46))
                    if any(ligand_fits([point], box) for box in geometries):
                        ranks.add(int(line[22:26]))
            return manifest, ranks
        except (OSError, KeyError, ValueError, TypeError):
            continue
    return None, set()


def _displayed_pocket_colors(selected_rows, evidence_site_numbers=()):
    """Assign stable, non-green colors to the ten displayed predictions."""
    retained = [row for row in selected_rows if row.get("decision") == "selected"]
    retained.sort(key=lambda row: int(row.get("rank_order", 999999)))
    display_indexes = set(range(len(retained)))
    return {
        retained[index].get("pocket_file"): POCKET_COLORS[(int(retained[index].get('rank_order') or index + 1) - 1) % len(POCKET_COLORS)]
        for index in sorted(display_indexes)
    }


def _config_geometry(path):
    """Read numeric Vina box geometry from a retained configuration file."""
    values = {}
    try:
        lines = Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return values
    for line in lines:
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        try:
            values[key.strip()] = float(value.strip())
        except ValueError:
            continue
    return values


def _geometry_overlap_fraction(left, right):
    """Return intersection as a fraction of the smaller box volume."""
    intersection = 1.0
    for axis in "xyz":
        left_half = left[f"size_{axis}"] / 2.0
        right_half = right[f"size_{axis}"] / 2.0
        intersection *= max(
            0.0,
            min(left[f"center_{axis}"] + left_half,
                right[f"center_{axis}"] + right_half)
            - max(left[f"center_{axis}"] - left_half,
                  right[f"center_{axis}"] - right_half),
        )
    volumes = [math.prod(box[f"size_{axis}"] for axis in "xyz")
               for box in (left, right)]
    return intersection / min(volumes) if min(volumes) > 0 else 0.0


def _pdb_points(path):
    points = []
    try:
        lines = Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return points
    for line in lines:
        if not line.startswith(("ATOM  ", "HETATM")):
            continue
        try:
            points.append(tuple(float(line[start:start + 8]) for start in (30, 38, 46)))
        except ValueError:
            continue
    return points


def _points_box(points, minimum=26.0, margin=4.0):
    geometry = {}
    for index, axis in enumerate("xyz"):
        low = min(point[index] for point in points)
        high = max(point[index] for point in points)
        geometry[f"center_{axis}"] = (low + high) / 2.0
        geometry[f"size_{axis}"] = max(minimum, high - low + 2.0 * margin)
    return geometry


def displayed_fpocket_box_groups(diagnostics, retained, displayed_colors,
                                  minimum_overlap=0.35,
                                  maximum_dimension=36.0,
                                  maximum_volume=64000.0):
    """Consolidate displayed fpocket proposals into minimal bounded boxes.

    Separate fpocket score points remain visible, but candidates whose existing
    boxes overlap and whose combined cavity atoms fit within the recorded size
    limits share one rendered search box.
    """
    groups = grouped_fpocket_boxes(
        diagnostics, retained, displayed_colors,
        minimum_overlap=minimum_overlap,
        maximum_dimension=maximum_dimension,
        maximum_volume=maximum_volume,
    )
    for group in groups:
        group["color"] = displayed_colors[group["pocket_files"][0]]
    return groups


# Ligand-defined sites and fpocket candidates are separate evidence types, so
# they use separate palettes. A given site or pocket must nevertheless keep
# its assigned color in every report figure where it appears. Ligand-defined
# sites use the same palette as the approved Figure 1 site panels.
SITE_HEX_COLORS = Plot.ligand_sites
SITE_PYMOL_COLORS = ("forest",) + tuple(f"du_site_{i}" for i in range(2, len(SITE_HEX_COLORS) + 1))


def _site_color(site_number):
    """Return the stable PyMOL color assigned to one ligand-defined site."""
    index = max(1, int(site_number or 1)) - 1
    return SITE_PYMOL_COLORS[index % len(SITE_PYMOL_COLORS)]


def pdb_centroid(path):
    """Return the heavy-atom centroid used to place an unobstructed label."""
    coordinates = []
    try:
        lines = Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        if not line.startswith(("ATOM  ", "HETATM")) or line[76:78].strip().upper() == "H":
            continue
        try:
            coordinates.append(tuple(float(line[start:start + 8]) for start in (30, 38, 46)))
        except ValueError:
            continue
    if not coordinates:
        return None
    return tuple(sum(point[axis] for point in coordinates) / len(coordinates) for axis in range(3))


def ligand_artifact_matches_member(path, member):
    """Require an exact PDB/ligand/chain/residue artifact identity match."""
    identity = (
        member.get("entry"), member.get("ligand"),
        member.get("ligand_chain"), member.get("ligand_residue"),
    )
    if any(value in (None, "") for value in identity):
        return False
    expected = "{}_{}_{}_{}.pdb".format(*(str(value) for value in identity))
    return Path(path).is_file() and Path(path).name == expected


def ligand_artifact_inside_box(path, geometry, tolerance=0.25):
    """Confirm that every displayed ligand atom lies inside its recorded box."""
    center = [float(geometry[f"center_{axis}"]) for axis in "xyz"]
    half = [float(geometry[f"size_{axis}"]) / 2.0 + tolerance for axis in "xyz"]
    found = False
    for line in Path(path).read_text(errors="replace").splitlines():
        if not line.startswith(("ATOM  ", "HETATM")):
            continue
        try:
            point = [float(line[i:i + 8]) for i in (30, 38, 46)]
        except ValueError:
            continue
        found = True
        if any(abs(point[i] - center[i]) > half[i] for i in range(3)):
            return False
    return found


def pocket_label_commands(pocket_path, pocket_number, color, receptor_center=None, box_geometry=None):
    """Build color-matched PyMOL commands identifying one pocket surface."""
    center = pdb_centroid(pocket_path)
    if center is None:
        return []
    position = list(center)
    if receptor_center is not None:
        direction = [center[index] - receptor_center[index] for index in range(3)]
        length = math.sqrt(sum(value * value for value in direction))
        if length > 0.01:
            position = [center[index] + 16.0 * direction[index] / length for index in range(3)]
    if box_geometry:
        # Labels are annotations, not contents of the selected box.  If the
        # radial position still falls inside the box, move it to the nearest
        # face plus a small clearance so the box cannot obscure its label.
        try:
            box_center = [float(box_geometry[f"center_{axis}"]) for axis in "xyz"]
            half_size = [float(box_geometry[f"size_{axis}"]) / 2.0 for axis in "xyz"]
            delta = [position[index] - box_center[index] for index in range(3)]
            if all(abs(delta[index]) <= half_size[index] for index in range(3)):
                norm = math.sqrt(sum(value * value for value in delta))
                if norm < 0.01:
                    delta = [center[index] - box_center[index] for index in range(3)]
                    norm = math.sqrt(sum(value * value for value in delta))
                if norm < 0.01:
                    delta = [1.0, 0.0, 0.0]
                    norm = 1.0
                direction = [value / norm for value in delta]
                clearance = max(
                    (half_size[index] + 3.0) / max(abs(direction[index]), 1e-6)
                    for index in range(3)
                )
                position = [box_center[index] + clearance * direction[index] for index in range(3)]
        except (KeyError, TypeError, ValueError):
            pass
    label_object = f"pocket_label_{int(pocket_number)}"
    return [
        f"pseudoatom {label_object}, pos=[{position[0]:.3f},{position[1]:.3f},{position[2]:.3f}]",
        f'label {label_object}, "Pocket {int(pocket_number)}"',
        f"color {color}, {label_object}", f"set label_color, {color}, {label_object}",
        f"set label_size, {font_size(Scene.pocket_label_size):g}, {label_object}",
        f"set label_font_id, {Scene.label_font}, {label_object}",
        f"set label_outline_color, {pymol_color(Common.background)}, {label_object}",
    ]


def approved_region_plot_note(regions):
    notes = []
    for region in regions:
        note = "Approved box " + str(region.get('box_label') or region.get('box_name') or 'unlabeled')
        if region.get('site_source') == 'input_bound_ligand':
            predictions = [str(member.get('label') or member.get('id'))
                           for member in (region.get('site_group') or {}).get('members', [])
                           if member.get('pocket_prediction') and (member.get('label') or member.get('id'))]
            note += (" = input ligand; merged with " + ", ".join(predictions)
                     if predictions else " = input ligand; no prediction score")
        notes.append(note)
    return "\n".join(notes)


@themed_plot
def plot_cavity_selection(
    diagnostics, selected_config, output, selected_configs=None,
    evidence_site_numbers=(), unmatched_ligand_region_labels=(), approved_region_note="",
):
    """Plot prediction scores, keeping approved-region identity separate."""
    import matplotlib.pyplot as plt

    with Path(diagnostics).open(newline="") as handle:
        selected_rows = list(csv.DictReader(handle, delimiter="\t"))
    rows = [row for row in selected_rows if pocket_score(row) not in {None, "", "NA"}]
    if not rows:
        return False
    if selected_configs is None:
        selected_configs = [selected_config]
    selected_pairs = _selected_pocket_files(selected_rows, selected_configs)
    displayed_colors = _displayed_pocket_colors(selected_rows, evidence_site_numbers)
    # Panel A records every eligible cavity candidate using raw fpocket score
    # order. Panel B is intentionally
    # limited to the retained review candidates.
    rows.sort(key=lambda row: int(row.get("rank_order", 999999)))
    rows = rows[:10]
    retained_rows = [row for row in selected_rows if row.get("decision") == "selected"]
    retained_rows.sort(key=lambda row: int(row.get("rank_order", 999999)))
    shared_box_groups = displayed_fpocket_box_groups(
        Path(diagnostics), retained_rows, displayed_colors,
    )
    shared_box_numbers = {
        int(number)
        for group in shared_box_groups if len(group["numbers"]) > 1
        for number in group["numbers"]
    }
    pocket_numbers = {
        row.get("pocket_file"): int(row.get("rank_order", index + 1) or index + 1)
        for index, row in enumerate(retained_rows)
    }
    ranks = [int(row["rank_order"]) for row in rows]
    scores = [float(pocket_score(row)) for row in rows]
    engine = pocket_engine_name(selected_rows)
    colors = [displayed_colors.get(row.get("pocket_file"), Common.other) for row in rows]
    # A taller plot better matches the structural companion panel and keeps
    # labels legible when the A/B/legend composite is placed on a PDF page.
    fig, ax = plt.subplots(figsize=Plot.pocket_size)
    ax.scatter(ranks, scores, c=colors, s=marker_area(105), edgecolor=Common.ink, linewidth=stroke(.6), zorder=3)
    for rank, score, row in zip(ranks, scores, rows):
        pocket_number = pocket_numbers.get(row.get("pocket_file"))
        if pocket_number in set(evidence_site_numbers):
            # A green outer ring is an evidence annotation, not a change to
            # the fpocket score. It denotes full containment of at least one
            # aligned deposited ligand in this candidate's proposed box.
            ax.scatter(
                [rank], [score], s=marker_area(205), facecolors="none",
                edgecolors=Common.evidence, linewidths=stroke(2.6), zorder=4,
            )
        if pocket_number and row.get("pocket_file") in displayed_colors:
            ax.annotate(
                f"P{pocket_number}", (rank, score), xytext=(0, 10),
                textcoords="offset points", ha="center", va="bottom",
                fontsize=font_size(11), fontweight="bold",
                color=displayed_colors[row.get("pocket_file")],
            )
        if pocket_number and pocket_number not in shared_box_numbers and row.get("pocket_file") in displayed_colors:
            color = displayed_colors.get(row.get("pocket_file"), Common.outline)
            ax.annotate(
                f"Box P{pocket_number}", (rank, score), xytext=(0, -18),
                textcoords="offset points", ha="center", va="top",
                fontsize=font_size(10), color=color,
            )
    row_by_display_number = {
        pocket_numbers.get(row.get("pocket_file")): row for row in retained_rows
    }
    for group in shared_box_groups:
        numbers = [int(number) for number in group["numbers"]]
        if len(numbers) < 2:
            continue
        points = [
            (int(row_by_display_number[number]["rank_order"]),
             float(pocket_score(row_by_display_number[number])))
            for number in numbers
            if number in row_by_display_number
            and pocket_score(row_by_display_number[number]) not in {None, "", "NA"}
        ]
        if not points:
            continue
        anchor = (sum(point[0] for point in points) / len(points),
                  sum(point[1] for point in points) / len(points))
        label = "/".join(f"P{number}" for number in numbers)
        ax.annotate(
            f"Shared box {label}", anchor, xytext=(0, -34),
            textcoords="offset points", ha="center", va="top", fontsize=font_size(10),
            color=group["color"], bbox=dict(fc=Common.background, ec=group["color"], alpha=.96),
            arrowprops=dict(arrowstyle="->", color=group["color"]),
        )
    tick_positions = list(ranks)
    tick_labels = [str(rank) for rank in ranks]
    unmatched_x = None
    for offset, region_label in enumerate(unmatched_ligand_region_labels, start=1):
        unmatched_x = max(ranks) + offset
        label_match = __import__("re").match(r"L(\d+)$", str(region_label))
        site_number = int(label_match.group(1)) if label_match else offset
        # Keep the L marker's color identical to the outlined ligand-defined
        # box in Panel B; the X shape still distinguishes it from fpocket dots.
        ligand_color = SITE_HEX_COLORS[(site_number - 1) % len(SITE_HEX_COLORS)]
        ax.scatter(
            [unmatched_x], [0.0], marker="X", s=marker_area(150),
            c=ligand_color, edgecolor=Common.ink, linewidth=stroke(.9), zorder=5,
        )
        ax.annotate(
            str(region_label), (unmatched_x, 0.0), xytext=(0, spacing(9)),
            textcoords="offset points", ha="center", va="bottom",
            fontsize=font_size(9), fontweight="bold", color=ligand_color,
        )
        tick_positions.append(unmatched_x)
        tick_labels.append(str(region_label))
    ax.set_xticks(tick_positions, tick_labels)
    ax.set_xlim(min(ranks) - 0.4, (unmatched_x or max(ranks)) + 0.4)
    # Retained pockets in Panel B must all remain visible in Panel A.  In
    # particular, the highest fpocket score can otherwise sit on or just above
    # Matplotlib's automatic upper boundary and appear to be absent.
    if scores:
        span = max(scores) - min(scores)
        margin = max(0.01, span * 0.12)
        ax.set_ylim(min(scores) - margin, max(scores) + margin)
    ax.set_xlabel(
        f"candidate rank (P# = {engine}; L# = ligand-defined, unscored)",
        fontsize=font_size(Plot.note_size),
    )
    ax.set_ylabel(f"{engine} score", fontsize=font_size(14))
    ax.set_title(
        f"{engine} ranking and structural evidence"
        if selected_pairs else f"{engine} ranking with structural-evidence overlay",
        fontsize=font_size(16),
    )
    ax.grid(alpha=Plot.grid_alpha)
    ax.tick_params(labelsize=font_size(11))
    ligand_evidence_labels = ", ".join(
        f"P{int(number)}" for number in evidence_site_numbers
        if 0 < int(number) <= len(retained_rows)
    )
    shared_box_labels = [
        "/".join(f"P{number}" for number in group["numbers"])
        for group in shared_box_groups if len(group["numbers"]) > 1
    ]
    legend_text = (
        f"Colored P# = retained {engine} predictions\n"
        f"Gray = other {engine} candidates\n"
        + (f"Green ring = ligand correspondence ({ligand_evidence_labels})\n" if ligand_evidence_labels else "")
        + (f"Shared proposed box = {', '.join(shared_box_labels)}\n" if shared_box_labels else "")
        + ("L# X at 0 = ligand-defined box; no detector score" if unmatched_ligand_region_labels else "")
    )
    if approved_region_note:
        legend_text = approved_region_note + "\n" + legend_text
    ax.text(
        .98, .97, legend_text,
        transform=ax.transAxes, ha="right", va="top", fontsize=font_size(10),
        bbox=dict(fc=Common.background, ec="0.6", alpha=.95),
    )
    fig.tight_layout()
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, dpi=Plot.dpi)
    plt.close(fig)
    return True


def render_cavity_scene(scene, output, session, pymol, overview=False):
    """Render a retained cavity-review scene for the scientific report."""
    if not pymol or not scene or not Path(scene).is_file():
        return False
    wrapper = output.with_suffix(".pml")
    output_arg = str(output.resolve()).replace(" ", "\\ ")
    session_arg = str(session.resolve()).replace(" ", "\\ ")
    view_commands = []
    if overview:
        view_commands = [
            f"color {Scene.receptor}, polymer.protein",
            f"set cartoon_transparency, {Scene.overview_transparency}, polymer.protein",
            "hide spheres, cavity_core*",
            "show surface, cavity_core*",
            f"set transparency, {Scene.cavity_transparency}, cavity_core*",
            f"color {pymol_color(Common.ranks[0])}, cavity_core*",
            "hide spheres, *_box*",
            "show sticks, *_box*",
            f"set stick_radius, {stroke(Scene.box_radius):g}, *_box*",
            f"color {pymol_color(Plot.mixed_site)}, *_box*",
            "hide labels, all",
            "orient polymer.protein",
            "zoom polymer.protein, 12",
        ]
    else:
        view_commands = ["zoom all, 4"]
    wrapper.write_text(Path(scene).read_text(errors="replace") + "\n" + "\n".join([
        *pymol_output_settings(),
        "set ray_opaque_background, off", "set depth_cue, 0", *view_commands,
        "hide sticks, (nearby_residues and hydro and neighbor elem C)",
        f"png {output_arg}, {Scene.overlay_pixels[0]}, {Scene.overlay_pixels[1]}, dpi={Scene.overlay_dpi}, ray=1",
        f"save {session_arg}", "quit",
    ]) + "\n")
    result = subprocess.run([str(pymol), "-cq", str(wrapper)], cwd=str(Path(scene).parent), text=True, capture_output=True)
    if result.returncode != 0:
        print(f"Report figure warning: cavity PyMOL render failed: {result.stderr.strip()}", file=sys.stderr)
    if result.returncode == 0 and output.is_file() and overview:
        trim_white_png(output, padding=70)
    return result.returncode == 0 and output.is_file()


def render_all_cavity_candidates(
    diagnostics, selected_config, output, session, pymol, selected_configs=None,
    evidence_site_numbers=(), selected_only=False, ligand_site_group=None,
    ligand_site_groups=(), show_labels=False, additional_selected_regions=(), *, receptor_path=None,
):
    """Show retained pockets and boxes with stable colors across report panels.

    Report images identify pockets through the shared color key, keeping text
    labels out of the molecular view.  Labels remain available only when a
    caller explicitly requests them for a specialized review artifact.
    """
    if not pymol:
        return False
    receptor = cavity_receptor(diagnostics, receptor_path)
    if not receptor:
        return False
    with Path(diagnostics).open(newline="") as handle:
        retained = [row for row in csv.DictReader(handle, delimiter="\t") if row.get("decision") == "selected"]
    retained.sort(key=lambda row: int(row.get("rank_order", 999999)))
    if not retained:
        return False
    pocket_numbers = {row.get("pocket_file"): int(row.get('rank_order') or index + 1) for index, row in enumerate(retained)}
    receptor_center = pdb_centroid(receptor)
    selected_pairs = _selected_pocket_files(
        retained, [selected_config] if selected_configs is None else selected_configs
    )
    selected_by_file = {pocket: config for config, pocket in selected_pairs}
    displayed_colors = _displayed_pocket_colors(retained, evidence_site_numbers)
    grid_manifest, inside_ranks = (selected_box_pocket_grid(diagnostics.parent, receptor, selected_pairs,
                                                            additional_selected_regions)
                                   if selected_only else (None, set()))
    if selected_only:
        retained = [row for row in retained if row.get("pocket_file") in selected_by_file
                    or (grid_manifest and pocket_numbers.get(row.get('pocket_file')) in inside_ranks)]
    else:
        # Show the top ten surfaces for spatial context, while only the first
        # three receive distinguishing colors and proposed-box wireframes.
        retained = retained[:10]
    pymol_colors = dict(zip(POCKET_COLORS, POCKET_PYMOL_NAMES))
    lines = [
        "reinitialize", *pocket_color_definitions(), f'load "{receptor.resolve()}", receptor', "hide everything, all",
        "show cartoon, receptor", f"color {Scene.receptor}, receptor", f"set cartoon_transparency, {Scene.cartoon_transparency}, receptor",
    ]
    if grid_manifest:
        lines += [f'load "{grid_manifest["grid"]}", selected_grid_source',
                  'hide everything, selected_grid_source', 'disable selected_grid_source']
    for row in retained:
        pocket_key = row.get("pocket_file", "")
        pocket = diagnostics.parent / "frozen_pockets" / pocket_key
        if not pocket.is_file():
            continue
        pocket_number = pocket_numbers[pocket_key]
        obj = f"retained_pocket_{pocket_number}"
        color = pymol_colors.get(displayed_colors.get(pocket_key), Scene.nearby)
        source = (f'create {obj}, selected_grid_source and resi {pocket_number}' if grid_manifest
                  else f'load "{pocket.resolve()}", {obj}')
        if grid_manifest:
            color = POCKET_PYMOL_NAMES[(pocket_number - 1) % len(POCKET_PYMOL_NAMES)]
        lines += [
            source, f"hide everything, {obj}",
            *([f'alter {obj}, vdw={float(grid_manifest["display_radius_angstrom"])}', f'rebuild {obj}'] if grid_manifest else []),
            f"show surface, {obj}",
            f"set transparency, {Scene.selected_transparency if selected_only else Scene.cavity_transparency}, {obj}", f"color {color}, {obj}",
        ]
        label_box_geometry = None
        if ligand_site_group and not selected_only:
            label_box_geometry = ligand_site_group.get("box")
        if show_labels:
            lines += pocket_label_commands(pocket, pocket_number, color, receptor_center, label_box_geometry)
        if selected_only and pocket_key in selected_by_file:
            config = selected_by_file[pocket_key]
            box = diagnostics.parent / f"{Path(config).stem}_box.pdb"
            if box.is_file():
                box_obj = f"selected_box_{pocket_number}"
                lines += [
                    f'load "{box.resolve()}", {box_obj}', f"hide everything, {box_obj}", f"show sticks, {box_obj}",
                    f"set stick_radius, {stroke(Scene.box_radius / 2):g}, {box_obj}", f"color {color}, {box_obj}",
                ]
    if selected_only:
        for index, region in enumerate(additional_selected_regions, 1):
            geometry = region.get('geometry') or {}
            members = (region.get('site_group') or {}).get('members') or []
            # Use the first source pocket with an established figure color.
            # Other pockets merged into the site share its selected-box color.
            region_color = next((pymol_colors[displayed_colors[name]] for member in members
                                 for name in [Path(str((member.get('pocket_prediction') or {}).get('pocket_file') or '')).name]
                                 if name in displayed_colors and displayed_colors[name] in pymol_colors), pymol_color(Plot.mixed_site))
            if not all(geometry.get(f'{kind}_{axis}') is not None for kind in ('center', 'size') for axis in 'xyz'):
                raise ValueError('Selected docking region is missing box geometry')
            box_path = output.with_name(f'{output.stem}_additional_{index}_box.pdb')
            write_box_coordinate_file(box_path, geometry)
            obj = f'additional_selected_box_{index}'
            lines += [f'load "{box_path.resolve()}", {obj}', f'hide everything, {obj}',
                      f'show sticks, {obj}', f'set stick_radius, {stroke(Scene.box_radius):g}, {obj}', f'color {region_color}, {obj}']
            for ligand_index, ligand in enumerate((region.get('site_group') or {}).get('ligands') or [], 1):
                observation = ligand.get('observation') or {}
                ligand_path = Path(str(observation.get('aligned_ligand_pdb') or ligand.get('path') or ''))
                if not ligand_path.is_file():
                    continue
                ligand_obj = f'additional_ligand_{index}_{ligand_index}'
                lines += [f'load "{ligand_path.resolve()}", {ligand_obj}',
                          f'hide everything, {ligand_obj}', f'show sticks, {ligand_obj}',
                          f'color green, {ligand_obj}', f'set stick_radius, {stroke(Scene.ligand_radius):g}, {ligand_obj}']
            # A ligand-defined box may have absorbed predicted pockets during
            # site merging. Show those retained surfaces without adding their
            # original boxes or altering the selected box geometry.
            for pocket_index, member in enumerate(() if grid_manifest else members, 1):
                prediction = member.get('pocket_prediction') or {}
                pocket_name = Path(str(prediction.get('pocket_file') or '')).name
                if not pocket_name:
                    continue
                pocket_path = diagnostics.parent / 'frozen_pockets' / pocket_name
                if not pocket_path.is_file():
                    raise ValueError(f'Merged pocket surface is unavailable: {pocket_name}')
                pocket_obj = f'additional_pocket_{index}_{pocket_index}'
                lines += [f'load "{pocket_path.resolve()}", {pocket_obj}', f'hide everything, {pocket_obj}',
                          f'show surface, {pocket_obj}', f'set transparency, {Scene.selected_transparency}, {pocket_obj}',
                          f'color {region_color}, {pocket_obj}']
    if not selected_only:
        # Draw each bounded fpocket search region once. Candidates that occupy
        # the same region keep separate score points/surfaces but share a
        # single box keyed to the higher-ranked member's color.
        for group in displayed_fpocket_box_groups(
                Path(diagnostics), retained, displayed_colors):
            label = "_".join(f"P{number}" for number in group["numbers"])
            box_path = output.with_name(f"{output.stem}_{label}_box.pdb")
            write_box_coordinate_file(box_path, group["geometry"])
            box_object = f"candidate_box_{label}"
            color = pymol_colors[group["color"]]
            lines += [
                f'load "{box_path.resolve()}", {box_object}',
                f"hide everything, {box_object}", f"show sticks, {box_object}",
                f"set stick_radius, {stroke(Scene.box_radius):g}, {box_object}",
                f"set stick_transparency, 0.10, {box_object}",
                f"color {color}, {box_object}",
            ]
    # Ligand-defined regions without fpocket correspondence remain selectable
    # docking hypotheses. Show their complete boxes and identifiers directly
    # in the structural panel so the L# markers on Panel A have spatial meaning.
    if ligand_site_groups and not selected_only:
        required_geometry = {
            f"{field}_{axis}" for field in ("center", "size") for axis in "xyz"
        }
        for fallback_number, group in enumerate(ligand_site_groups, start=1):
            geometry = group.get("box") or {}
            if not required_geometry.issubset(geometry):
                continue
            site_number = int(group.get("site_number", fallback_number) or fallback_number)
            site_label = (group.get("site_identity") or {}).get(
                "canonical_label", f"L{site_number}",
            )
            label_match = __import__("re").match(r"L(\d+)$", str(site_label))
            display_site_number = int(label_match.group(1)) if label_match else site_number
            site_color = _site_color(display_site_number)
            box_path = output.with_name(f"{output.stem}_{site_label}_box.pdb")
            write_box_coordinate_file(box_path, geometry)
            box_object = f"ligand_defined_box_{site_label}"
            lines += [
                f'load "{box_path.resolve()}", {box_object}',
                f"hide everything, {box_object}", f"show sticks, {box_object}",
                f"set stick_radius, {stroke(Scene.ligand_box_radius):g}, {box_object}", f"set stick_transparency, 0.18, {box_object}",
                f"color {site_color}, {box_object}",
            ]
    # With one ligand-defined site, integrate its representative into the main
    # pocket panel.  When it corresponds to a predicted pocket, that pocket's
    # candidate box is the only box: drawing the evidence-derived bounds as a
    # second same-colored box is visually ambiguous and creates an unlisted
    # pseudo-candidate.  Only an unmatched ligand-defined site gets its own box.
    if ligand_site_group:
        matched_number = pocket_recovery(ligand_site_group).get("best_matching_pocket")
        direct_members = [
            member for member in ligand_site_group.get("members", [])
            if str(member.get("matched_cavity")) == str(matched_number)
        ] if matched_number else []
        representative = (
            max(direct_members, key=lambda item: int(item.get("ligand_heavy_atom_count", 0) or 0))
            if direct_members else ligand_site_group.get("representative_ligand") or {}
        )
        evidence_root = diagnostics.parent / "pdb_site_evidence"
        ligand = evidence_root / str(representative.get("aligned_ligand_pdb", ""))
        geometry = ligand_site_group.get("box") or {}
        required_geometry = {
            f"{field}_{axis}" for field in ("center", "size") for axis in "xyz"
        }
        if ligand.is_file() and (selected_only or required_geometry.issubset(geometry)):
            # Use the same color as the fpocket site that supports this
            # ligand-defined region.  The box is therefore identifiable in
            # every panel without adding a separate PyMOL annotation.
            matched_row = next(
                (item for item in retained
                 if pocket_numbers.get(item.get("pocket_file")) == int(matched_number or 0)),
                None,
            )
            site_color = pymol_colors.get(
                displayed_colors.get((matched_row or {}).get("pocket_file")),
                "forest",
            )
            lines += [
                f'load "{ligand.resolve()}", ligand_site_representative',
                "hide everything, ligand_site_representative",
                "show sticks, ligand_site_representative",
                "show spheres, ligand_site_representative",
                "color green, ligand_site_representative",
                f"set stick_radius, {stroke(Scene.evidence_radius):g}, ligand_site_representative",
                f"set sphere_scale, {Scene.evidence_sphere * Common.marker_scale:g}, ligand_site_representative",
                "set stick_transparency, 0.0, ligand_site_representative",
            ]
            if matched_number:
                # Remove the coordinate artifact emitted by older versions.
                # The matched pocket's candidate box is authoritative.
                stale_ligand_box = output.with_name(output.stem + "_ligand_site_box.pdb")
                if stale_ligand_box.is_file():
                    stale_ligand_box.unlink()
            if not selected_only and not matched_number:
                ligand_box = output.with_name(output.stem + "_ligand_site_box.pdb")
                write_box_coordinate_file(ligand_box, geometry)
                lines += [
                    f'load "{ligand_box.resolve()}", ligand_site_box',
                    "hide everything, ligand_site_box", "show sticks, ligand_site_box",
                    # Keep the proposed box distinct from the representative
                    # ligand in the main candidate overview.
                    f"color {site_color}, ligand_site_box", f"set stick_radius, {stroke(Scene.overlay_radius):g}, ligand_site_box",
                ]
    lines += [
        *pymol_output_settings(), "set ray_opaque_background, off", "set depth_cue, 0",
        "hide sticks, (nearby_residues and hydro and neighbor elem C)",
        "orient all" if selected_only else "orient receptor",
        # Include a generous camera margin around every box; a box edge must
        # never be clipped in a report figure.
        # The extra margin and disabled near-plane clipping keep every corner
        # of a selected box in frame across different receptor orientations.
        "set ray_clip_near, 0",
        "zoom all, 20" if selected_only or ligand_site_group else "zoom receptor, 8",
        f"png {output.resolve()}, {Scene.overlay_pixels[0]}, {Scene.overlay_pixels[1]}, dpi={Scene.overlay_dpi}, ray=1",
        f"save {session.resolve()}", "quit",
    ]
    wrapper = output.with_suffix(".pml")
    wrapper.write_text("\n".join(lines) + "\n")
    result = subprocess.run([str(pymol), "-cq", str(wrapper)], text=True, capture_output=True)
    if result.returncode == 0 and output.is_file():
        trim_white_png(output, padding=70)
        return True
    if result.returncode != 0:
        print(f"Report figure warning: all-pocket PyMOL render failed: {result.stderr.strip()}", file=sys.stderr)
    return False


def render_ligand_identity(image_path, ligand_sdf, ligand_id):
    """Render an unobstructed CCD-derived 2D identity panel."""
    try:
        from PIL import Image
        from rdkit import Chem
        from rdkit.Chem import Draw
        from rdkit.Chem import rdDepictor
        molecule = read_mol(ligand_sdf, removeHs=True)
        if molecule is None:
            return False
        # CCD ideal SDFs can retain nonplanar coordinates. Generate a fresh
        # planar depiction so stereochemistry is legible without distorting
        # the molecular graph used as the identity authority.
        rdDepictor.Compute2DCoords(molecule, clearConfs=True)
        canvas = Image.new("RGB", (1000, 900), Common.background)
        molecule_image = Draw.MolToImage(molecule, size=(920, 820), options=style_molecule(Draw.MolDrawOptions())).convert("RGB")
        canvas.paste(molecule_image, (40, 40))
        canvas.save(image_path, dpi=(Plot.dpi,) * 2)
        trim_white_png(image_path, padding=70)
        return True
    except (ImportError, OSError, ValueError):
        return False


def supporting_ligand_rows(record, pocket_number):
    """Return only ligands that match the cavity and fit completely in its box."""
    from docking_universal.services.molecule_inspection import is_supporting_component_observation
    supporting = []
    for row in record.get("evidence", []):
        if is_supporting_component_observation(row):
            continue
        if any(
            int(item.get("pocket_number", -1)) == pocket_number
            and bool(item.get("cavity_match", False))
            and bool(item.get("all_heavy_atoms_inside", False))
            for item in row.get("pocket_relationships", [])
        ):
            supporting.append(row)
    return supporting


def build_pocket_evidence_figure(diagnostics, selected_config, output, pymol, pocket_color="red", *, receptor_path=None):
    """Pair a close 3D pocket/ligand view with a separate 2D identity panel."""
    if not pymol:
        return False
    match = __import__("re").search(r"pocket(\d+)", selected_config or "", __import__("re").I)
    pocket_number = int(match.group(1)) if match else 1
    record = read_json(diagnostics.parent / "pdb_site_evidence" / "pdb_ligand_site_evidence.json")
    supporting = supporting_ligand_rows(record, pocket_number)
    representative = max(
        supporting,
        key=lambda row: (int(row.get("ligand_heavy_atom_count", 0)), row.get("ligand", "")),
        default=None,
    )
    if not representative:
        return False
    evidence_root = diagnostics.parent / "pdb_site_evidence"
    ligand = evidence_root / representative.get("aligned_ligand_pdb", "")
    sdf = evidence_root / representative.get("ccd_ideal_sdf", "")
    receptor = cavity_receptor(diagnostics, receptor_path)
    with Path(diagnostics).open(newline="") as handle:
        retained = [row for row in csv.DictReader(handle, delimiter="\t") if row.get("decision") == "selected"]
    retained.sort(key=lambda row: int(row.get("rank_order", 999999)))
    pocket_row = retained[pocket_number - 1] if pocket_number <= len(retained) else retained[0]
    pocket = diagnostics.parent / "frozen_pockets" / pocket_row.get("pocket_file", "")
    if not receptor or not ligand.is_file() or not pocket.is_file():
        return False
    panel_3d = output.with_name(output.stem + "_3D.png")
    panel_2d = output.with_name(output.stem + "_2D.png")
    pml = output.with_suffix(".pml")
    session = output.with_suffix(".pse")
    lines = [
        "reinitialize", *pocket_color_definitions(), f'load "{receptor.resolve()}", receptor',
        f'load "{pocket.resolve()}", selected_pocket',
        f'load "{ligand.resolve()}", supporting_ligand',
        "hide everything, all", "show cartoon, receptor", f"color {Scene.receptor}, receptor",
        f"set cartoon_transparency, {Scene.detail_transparency}, receptor",
        "show surface, selected_pocket",
        f"color {pocket_color}, selected_pocket", f"set transparency, {Scene.detail_transparency}, selected_pocket",
        "show sticks, supporting_ligand", f"color {Scene.supporting_ligand}, supporting_ligand",
        f"set stick_radius, {stroke(Scene.ligand_radius):g}, supporting_ligand",
    ]
    lines += [
        *pymol_output_settings(), "set ray_opaque_background, off", "set depth_cue, 0",
        "orient (selected_pocket or supporting_ligand)", "zoom (selected_pocket or supporting_ligand), 5",
        f"png {panel_3d.resolve()}, {Scene.pocket_detail_pixels[0]}, {Scene.pocket_detail_pixels[1]}, dpi={Scene.detail_dpi}, ray=1",
        f"save {session.resolve()}", "quit",
    ]
    pml.write_text("\n".join(lines) + "\n")
    result = subprocess.run([str(pymol), "-cq", str(pml)], text=True, capture_output=True)
    if result.returncode != 0 or not panel_3d.is_file() or not sdf.is_file():
        return False
    trim_white_png(panel_3d, padding=80)
    if not render_ligand_identity(panel_2d, sdf, representative.get("ligand", "ligand")):
        return False
    combine_ligand_evidence_panels(panel_3d, panel_2d, output)
    return output.is_file()


def write_box_coordinate_file(path, geometry):
    """Write a connected-corner PDB used only to render a proposed box."""
    center = [float(geometry[f"center_{axis}"]) for axis in "xyz"]
    half = [float(geometry[f"size_{axis}"]) / 2.0 for axis in "xyz"]
    corners = [
        (center[0] + sx * half[0], center[1] + sy * half[1], center[2] + sz * half[2])
        for sx, sy, sz in ((-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),
                           (-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1))
    ]
    edges = ((1,2),(2,3),(3,4),(4,1),(5,6),(6,7),(7,8),(8,5),(1,5),(2,6),(3,7),(4,8))
    lines = [f"HETATM{index:5d}  C   BOX A{index:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00  0.00           C"
             for index, (x, y, z) in enumerate(corners, 1)]
    lines += [f"CONECT{left:5d}{right:5d}" for left, right in edges]
    Path(path).write_text("\n".join(lines + ["END"]) + "\n")


def ligand_site_group_deserves_figure(group):
    """Promote only structurally interpretable site evidence to a full figure.

    A remote singleton with no fpocket correspondence remains scientifically
    relevant as an audit-table observation, but a receptor-free box around one
    ligand is not informative enough to consume a standalone report figure.
    """
    return (
        int(group.get("member_count", len(group.get("members", []))) or 0) > 1
        or bool(group.get("matched_cavity_counts"))
    )


def build_ligand_site_group_figure(diagnostics, group, output, pymol):
    """Render one representative ligand for a spatial group and its box."""
    if not pymol or not group.get("members") or not group.get("box"):
        return False
    receptor = first(diagnostics.parent.parent, ["receptor/*.pdb"])
    evidence_root = diagnostics.parent / "pdb_site_evidence"
    if not receptor:
        return False
    receptor_center = pdb_centroid(receptor)
    ligand_candidates = []
    for member in group["members"]:
        recorded_path = evidence_root / str(member.get("aligned_ligand_pdb", ""))
        if not ligand_artifact_matches_member(recorded_path, member):
            continue
        if not ligand_artifact_inside_box(recorded_path, group["box"]):
            continue
        heavy_atoms = int(member.get("ligand_heavy_atom_count", 0) or 0)
        if not heavy_atoms:
            heavy_atoms = sum(
                line.startswith(("ATOM  ", "HETATM"))
                for line in recorded_path.read_text(errors="replace").splitlines()
            )
        ligand_candidates.append((recorded_path, member, heavy_atoms))
    if not ligand_candidates:
        return False
    ligand, representative, _ = max(
        ligand_candidates,
        key=lambda item: (
            item[2], item[1].get("ligand", ""), item[1].get("entry", ""),
            item[1].get("ligand_chain", ""), item[1].get("ligand_residue", ""),
        ),
    )
    box = output.with_name(output.stem + "_box.pdb")
    write_box_coordinate_file(box, group["box"])
    pml = output.with_suffix(".pml")
    lines = ["reinitialize", *pocket_color_definitions(),
             f'load "{receptor.resolve()}", receptor',
             "hide everything, all", "show cartoon, receptor", f"color {Scene.receptor}, receptor",
             f"set cartoon_transparency, {Scene.detail_transparency}, receptor",
             # Make ray-traced cavity surfaces visibly translucent rather than
             # merely assigning an object transparency value that can still
             # read as opaque under the default ray settings.
             "set transparency_mode, 1", "set ray_transparency_contrast, 0.25",
             "set ray_transparency_oblique, 0.0"]
    site_number = int(group.get("site_number", 1) or 1)
    site_color = _site_color(site_number)
    lines += [f'load "{ligand.resolve()}", representative_ligand',
              "show sticks, representative_ligand",
              f"color {site_color}, representative_ligand",
              f"set stick_radius, {stroke(Scene.ligand_radius):g}, representative_ligand"]
    # fpocket remains an independent geometric hypothesis. Show every cavity
    # that corresponds to at least one ligand in this spatial group as a
    # translucent surface so the deposited ligands remain visible through it.
    with Path(diagnostics).open(newline="") as handle:
        retained = [row for row in csv.DictReader(handle, delimiter="\t") if row.get("decision") == "selected"]
    retained.sort(key=lambda row: int(row.get("rank_order", 999999)))
    for pocket_number in sorted(int(number) for number in (group.get("matched_cavity_counts") or {})):
        if pocket_number < 1 or pocket_number > len(retained):
            continue
        pocket = diagnostics.parent / "frozen_pockets" / retained[pocket_number - 1].get("pocket_file", "")
        if not pocket.is_file():
            continue
        pocket_object = f"fpocket_{pocket_number}"
        pocket_color = POCKET_PYMOL_NAMES[(pocket_number - 1) % len(POCKET_PYMOL_NAMES)]
        lines += [
            f'load "{pocket.resolve()}", {pocket_object}', f"hide everything, {pocket_object}",
            f"show surface, {pocket_object}", f"color {pocket_color}, {pocket_object}",
            f"set transparency, {Scene.group_transparency}, {pocket_object}",
        ]
        lines += pocket_label_commands(
            pocket, pocket_number, pocket_color, receptor_center, group.get("box"),
        )
    lines += [f'load "{box.resolve()}", proposed_box', "hide everything, proposed_box",
              "show sticks, proposed_box", f"set stick_radius, {stroke(Scene.proposed_box_radius):g}, proposed_box", "set stick_transparency, 0.18, proposed_box",
              f"color {site_color}, proposed_box",
              *pymol_output_settings(), "set ray_opaque_background, off", "set depth_cue, 0",
              # Preserve the receptor-frame orientation used by the site
              # overview and cavity figures so colors and spatial positions
              # can be compared directly across report pages.
              "orient receptor", "zoom all, 14",
              f"png {output.resolve()}, {Scene.ligand_detail_pixels[0]}, {Scene.ligand_detail_pixels[1]}, dpi={Scene.detail_dpi}, ray=1", "quit"]
    pml.write_text("\n".join(lines) + "\n")
    result = subprocess.run([str(pymol), "-cq", str(pml)], text=True, capture_output=True)
    if result.returncode != 0 or not output.is_file():
        return False
    trim_white_png(output, padding=90)
    return True


def overview_evidence(diagnostics, retained, groups, selected_regions, *, receptor=None, evidence_root=None):
    """Map retained ligand observations to a site, without inventing matches.

    The stored ligand-defined identifier is kept in the source record.  When a
    group contains a pocket, the displayed identity is that pocket; L labels
    are reserved for ligand-only groups.
    """
    import re
    from docking_universal.services.ligand_receptor_contacts import receptor_contacts

    contacts = receptor_contacts(receptor)
    by_file = {Path(str(row.get('pocket_file', ''))).name: i
               for i, row in enumerate(retained, 1)}
    sites = []
    evidence_root = evidence_root or (diagnostics.parent / 'pdb_site_evidence')

    def add(label, path, description, member_numbers=()):
        path = Path(path) if path else None
        existing = next((item for item in sites if item['label'] == label), None)
        observation = {'path': path, 'description': description}
        if existing:
            existing['observations'].append(observation)
            existing['member_numbers'] = sorted(set(existing['member_numbers']) | set(member_numbers))
        else:
            sites.append({'label': label, 'observations': [observation],
                          'member_numbers': list(member_numbers)})

    unmatched = 0
    for region in selected_regions:
        if region.get('site_source') != 'input_bound_ligand':
            continue
        group = region.get('site_group') or {}
        numbers = sorted({by_file[name] for member in group.get('members', [])
                          for name in [Path(str((member.get('pocket_prediction') or {}).get('pocket_file') or '')).name]
                          if name in by_file})
        if numbers:
            label = f'P{numbers[0]}'
        else:
            unmatched += 1
            label = region_display_label(region) if region.get('box_label') else f'L{unmatched}'
        ligands = group.get('ligands') or []
        for ligand in ligands:
            obs = ligand.get('observation') or {}
            path = obs.get('aligned_ligand_pdb') or ligand.get('path')
            if contacts is not None and obs.get('source') != 'input_structure' and not contacts.touches_file(path):
                continue
            name = str(obs.get('ligand') or 'Input ligand')
            add(label, path, name, numbers)
        if not ligands:
            add(label, None, 'Input ligand coordinates unavailable', numbers)

    for group in groups:
        recovery = pocket_recovery(group)
        number = recovery.get('best_matching_pocket')
        match = re.search(r'(\d+)', str(number or ''))
        source_name = f'pocket{int(match.group(1))}_atm.pdb' if match else ''
        index = by_file.get(source_name)
        if index:
            label = f'P{index}'
        else:
            unmatched += 1
            canonical = str((group.get('site_identity') or {}).get('canonical_label') or '')
            ligand_label = re.fullmatch(r'[BL](\d+)', canonical)
            label = f'L{ligand_label[1]}' if ligand_label else f'L{unmatched}'
        representative = group.get('representative_ligand') or {}
        if not representative:
            representative = next(iter(group.get('members') or []), {})
        relative = representative.get('aligned_ligand_pdb')
        path = evidence_root / relative if relative else None
        if path and not path.is_file() and not Path(relative).is_absolute():
            path = evidence_root / Path(relative).name
        source = str(representative.get('entry') or 'Related structure')
        ligand = str(representative.get('ligand') or 'ligand')
        add(label, path, f'{ligand} ({source})', [index] if index else [])
    return sites


def representative_overview_ligands(sites, selected_regions, visible_indices):
    """Use one drawable example per pocket with evidence.

    Overview observations put the deposited input ligand first. Related
    groups retain their evidence ranking, which favors same-protein and
    exact-sequence observations before group size.
    """
    eligible = {f'P{index}' for index in visible_indices}
    eligible.update(region_display_label(region) for region in selected_regions)
    examples = {}
    for site in sites:
        label = site['label']
        if label in eligible:
            example = next((obs for obs in site['observations'] if obs['path'] and obs['path'].is_file()), None)
            if example is not None:
                examples[label] = example
    return examples


def overview_visible_indices(retained, sites, selected_regions=()):
    """Keep top ten plus any selected or ligand-supported pocket, in rank order."""
    import re
    wanted = set(range(1, min(10, len(retained)) + 1))
    labels = [site['label'] for site in sites]
    labels += [str(region.get('box_label') or '') for region in selected_regions]
    for label in labels:
        match = re.fullmatch(r'P(\d+)', label, re.I)
        if match and 1 <= int(match.group(1)) <= len(retained):
            wanted.add(int(match.group(1)))
    return sorted(wanted)


@themed_plot
def plot_evidence_overview(diagnostics, retained, sites, output, visible_indices=None):
    """Render scored predictions and explicitly unscored ligand-only sites."""
    import matplotlib.pyplot as plt
    indices = visible_indices if visible_indices is not None else overview_visible_indices(retained, sites)
    scored = [(i, retained[i-1], float(pocket_score(retained[i-1]))) for i in indices
              for row in [retained[i-1]]
              if pocket_score(row) not in (None, '', 'NA')]
    unmatched = [site for site in sites if site['label'].startswith('L')]
    if not scored and not unmatched:
        return False
    engine = pocket_engine_name(retained) if retained else None
    fig, ax = plt.subplots(figsize=Plot.pocket_size)
    plot_label_size = Plot.tick_size
    for position, (index, row, score) in enumerate(scored, 1):
        ax.scatter(position, score, s=marker_area(Plot.pocket_area), c=POCKET_COLORS[(index-1) % len(POCKET_COLORS)],
                   edgecolors=Common.axis, linewidths=stroke(Plot.edge_width), zorder=3)
        if any(site['label'] == f'P{index}' for site in sites):
            ax.scatter(position, score, s=marker_area(Plot.ring_area), facecolors='none', edgecolors=EVIDENCE_GREEN,
                       linewidths=stroke(Plot.ring_width), zorder=4)
        ax.annotate(f'{score:.1f}', (position, score), xytext=(0, spacing(14)), textcoords='offset points',
                    ha='center', fontsize=font_size(Plot.pocket_score_size))
    positions = list(range(1, len(scored) + 1))
    labels = [f'P{item[0]}' for item in scored]
    # Ligand-only sites are labeled in the structural panel. They do not
    # belong on a numeric score axis, including at its zero baseline.
    if scored:
        max_score = max(value for _, _, value in scored)
        min_score = min(value for _, _, value in scored)
        ax.set_ylim(min(0, min_score - abs(max_score)*.08), max_score + max(1, abs(max_score)*.18))
    else:
        ax.set_ylim(0, 1)
        ax.set_yticks([])
        ax.text(.5, .55, 'No scored pocket predictions', transform=ax.transAxes,
                ha='center', va='center', fontsize=font_size(Plot.axis_size - 1))
    ax.set_xlim(.3, max([1] + positions) + .7)
    ax.set_xticks(positions, labels, rotation=45 if len(labels) > 12 else 0)
    ax.set_ylabel(f'{engine} score' if engine else 'Pocket score', fontsize=font_size(Plot.axis_size - 1))
    ax.tick_params(axis='x', labelsize=font_size(plot_label_size - 1))
    ax.tick_params(axis='y', labelsize=font_size(plot_label_size))
    ax.grid(axis='y', color=Plot.pocket_grid)
    ax.set_axisbelow(True)
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    fig.subplots_adjust(**Plot.pocket_margins)
    fig.savefig(output, dpi=Plot.dpi, facecolor=Common.background)
    plt.close(fig)
    return True


def draw_pocket_evidence_callouts(output, markers):
    """Place compact labels just outside the receptor, using the actual ligand silhouettes."""
    from PIL import Image, ImageChops, ImageDraw

    with Image.open(output) as source:
        structure = flatten_image(source)
    bounds = ImageChops.difference(structure, Image.new('RGB', structure.size, Common.background)).getbbox()
    if bounds is None:
        return False
    structure = structure.crop(bounds)
    font = image_font(max(38, round(structure.height * .04)))
    padding, gap = spacing(14), spacing(20)
    bands = [[], []]
    for label, marker in markers:
        if not marker.is_file():
            return False
        with Image.open(marker) as source:
            image = flatten_image(source)
        extent = ImageChops.difference(image, Image.new('RGB', image.size, Common.background)).getbbox()
        if extent is None:
            return False
        x = (extent[0] + extent[2]) // 2 - bounds[0]
        y = (extent[1] + extent[3]) // 2 - bounds[1]
        left, top, right, bottom = font.getbbox(label)
        width = right - left + padding * 2
        bands[y >= structure.height / 2].append((x, y, label, width, left, top, bottom))

    width = max([structure.width] + [item[3] for band in bands for item in band]) + 2 * gap
    rows = [[], []]
    for band, band_rows in zip(bands, rows):
        for item in sorted(band):
            if not band_rows or sum(entry[3] + gap for entry in band_rows[-1]) + item[3] + 2 * gap > width:
                band_rows.append([])
            band_rows[-1].append(item)
    row_height = sum(font.getmetrics()) + 2 * padding + gap
    top_space = gap + len(rows[0]) * row_height
    height = top_space + structure.height + gap + len(rows[1]) * row_height
    image = Image.new('RGB', (width, height), Common.background)
    origin_x = (width - structure.width) // 2
    image.paste(structure, (origin_x, top_space))
    draw = ImageDraw.Draw(image)
    boxes = []
    for below, band_rows in enumerate(rows):
        for i, row in enumerate(band_rows):
            y = (top_space + structure.height + gap + i * row_height if below
                 else top_space - (i + 1) * row_height)
            left_edge = gap
            remaining = sum(item[3] + gap for item in row)
            for x, target_y, label, box_width, text_left, text_top, text_bottom in row:
                left = min(width - remaining, max(left_edge, origin_x + x - box_width // 2))
                box = (left, y, left + box_width, y + text_bottom - text_top + 2 * padding)
                target = (origin_x + x, top_space + target_y)
                draw.line(((left + box_width // 2, box[1 if below else 3]), target),
                          fill=Common.background, width=pixels(11))
                draw.line(((left + box_width // 2, box[1 if below else 3]), target),
                          fill=EVIDENCE_GREEN, width=pixels(4))
                boxes.append((box, label, (left + padding - text_left, y + padding - text_top)))
                left_edge = box[2] + gap
                remaining -= box_width + gap
    for box, label, position in boxes:
        draw.rounded_rectangle(box, radius=spacing(11), fill=Common.background, outline=EVIDENCE_GREEN, width=pixels(3))
        draw.text(position, label, font=font, fill=Scene.evidence_label_color)
    image.save(output, dpi=(Plot.dpi,) * 2)
    return True


def render_evidence_overview(diagnostics, retained, examples, output, session, pymol, receptor_path=None,
                             visible_indices=None):
    """Render pocket surfaces and representatives in their retained coordinate frame."""
    if not pymol:
        return False
    receptor = cavity_receptor(diagnostics, receptor_path)
    if not receptor:
        return False
    lines = ['reinitialize', f'load "{receptor.resolve()}", receptor', 'hide everything, all',
             'show cartoon, receptor', f'color {Scene.receptor}, receptor', f'set cartoon_transparency, {Scene.cartoon_transparency}, receptor']
    indices = visible_indices if visible_indices is not None else overview_visible_indices(retained, [])
    transparency = Scene.evidence_transparency if examples else Scene.surface_transparency
    for layer, index in enumerate(indices):
        row = retained[index-1]
        pocket = diagnostics.parent / 'frozen_pockets' / str(row.get('pocket_file') or '')
        if not pocket.is_file():
            continue
        color = POCKET_COLORS[(index-1) % len(POCKET_COLORS)]
        rgb = [int(color[j:j+2], 16) / 255 for j in (1, 3, 5)]
        # Pockets can share lining atoms. Slightly separate coincident
        # rendered surfaces in depth without moving any atoms.
        offset = 0.08 * layer / max(1, len(indices) - 1)
        lines += [f'set_color du_pocket_{index}, [{rgb[0]:.4f},{rgb[1]:.4f},{rgb[2]:.4f}]',
                  f'load "{pocket.resolve()}", du_pocket_{index}',
                  f'hide everything, du_pocket_{index}',
                  f'alter du_pocket_{index}, vdw=vdw+{offset:.5f}',
                  f'show surface, du_pocket_{index}',
                  f'color du_pocket_{index}, du_pocket_{index}', f'set transparency, {transparency}, du_pocket_{index}']
    rgb = [int(EVIDENCE_GREEN[j:j + 2], 16) / 255 for j in (1, 3, 5)]
    lines += [f'set_color du_evidence_green, {rgb}']
    for index, obs in enumerate(examples.values(), 1):
        obj = f'du_evidence_ligand_{index}'
        lines += [f'load "{obs["path"].resolve()}", {obj}', f'hide everything, {obj}',
                  f'show sticks, {obj}', f'show spheres, {obj}', f'color du_evidence_green, {obj}',
                  f'set stick_radius, {stroke(Scene.evidence_radius):g}, {obj}', f'set sphere_scale, {Scene.evidence_sphere * Common.marker_scale:g}, {obj}']
    lines += [*pymol_output_settings(), 'set ray_opaque_background, on', 'set depth_cue, 0',
              'orient receptor', 'zoom all, 6', 'set ray_clip_near, 0',
              'python', 'from pymol import cmd',
              f'cmd.png({str(output.resolve())!r}, {Scene.panel_pixels[0]}, {Scene.panel_pixels[1]}, dpi={Plot.dpi}, ray=1)',
              f'cmd.save({str(session.resolve())!r})', 'python end']
    markers = []
    for index, (label, obs) in enumerate(examples.items(), 1):
        marker = output.with_name(f'{output.stem}_marker_{index}.png')
        marker.unlink(missing_ok=True)
        markers.append((f"{label} · {obs['description']}", marker))
        lines += ['disable all', f'enable du_evidence_ligand_{index}', 'python',
                  f'cmd.png({str(marker.resolve())!r}, {Scene.panel_pixels[0]}, {Scene.panel_pixels[1]}, dpi={Plot.dpi}, ray=1)', 'python end']
    lines.append('quit')
    wrapper = output.with_suffix('.pml')
    wrapper.write_text('\n'.join(lines) + '\n')
    result = subprocess.run([str(pymol), '-cq', str(wrapper)], text=True, capture_output=True)
    if result.returncode or not output.is_file():
        print(f'Report figure warning: evidence overview failed: {result.stderr.strip()}', file=sys.stderr)
        return False
    if markers:
        try:
            if not draw_pocket_evidence_callouts(output, markers):
                print('Report figure warning: could not locate the evidence ligands for their callouts.', file=sys.stderr)
                return False
        finally:
            for _, marker in markers:
                marker.unlink(missing_ok=True)
    trim_white_png(output, padding=50)
    return True


def pocket_surface_legend(diagnostics, retained, displayed_colors):
    """Describe exactly the pocket surfaces drawn in the overview."""
    visible = [(index, row) for index, row in enumerate(retained[:10], start=1)
               if (diagnostics.parent / 'frozen_pockets' / row.get('pocket_file', '')).is_file()]
    entries = [(f"Cavity P{int(row.get('rank_order', index) or index)}",
                displayed_colors[row['pocket_file']], 'surface')
               for index, row in visible if row.get('pocket_file') in displayed_colors]
    if any(row.get('pocket_file') not in displayed_colors for _, row in visible):
        entries.append(('Other pockets', Plot.other_pockets, 'surface'))
    return entries


def render_ligand_only_selected_boxes(receptor, regions, output, pymol):
    """Show the actual approved geometry when no pocket detector was run."""
    if not pymol or not regions:
        return False
    lines = ['reinitialize', *pocket_color_definitions(), f'load "{receptor.resolve()}", receptor',
             'hide everything, all', 'show cartoon, receptor', f'color {Scene.receptor}, receptor']
    rendered = 0
    for index, region in enumerate(regions, 1):
        geometry = region.get('geometry') or {}
        try:
            values = {f'{part}_{axis}': float(geometry[f'{part}_{axis}'])
                      for part in ('center', 'size') for axis in 'xyz'}
        except (KeyError, TypeError, ValueError):
            continue
        box = output.with_name(f'{output.stem}_{index}_box.pdb')
        write_box_coordinate_file(box, values)
        obj = f'selected_box_{index}'
        color = region.get('report_box_color', POCKET_PYMOL_NAMES[(index - 1) % len(POCKET_PYMOL_NAMES)])
        lines += [f'load "{box.resolve()}", {obj}', f'hide everything, {obj}',
                  f'show sticks, {obj}', f'color {color}, {obj}',
                  f'set stick_radius, {stroke(Scene.box_radius):g}, {obj}']
        for ligand in (region.get('site_group') or {}).get('ligands') or []:
            obs = ligand.get('observation') or {}
            path = Path(str(obs.get('aligned_ligand_pdb') or ligand.get('path') or ''))
            if path.is_file():
                name = f'selected_ligand_{index}'
                lines += [f'load "{path.resolve()}", {name}', f'hide everything, {name}',
                          f'show sticks, {name}', f'color green, {name}', f'set stick_radius, {stroke(Scene.ligand_radius):g}, {name}']
                break
        rendered += 1
    if not rendered:
        return False
    lines += [*pymol_output_settings(), 'set ray_opaque_background, on', 'orient receptor', 'zoom all, 12',
              'python', 'from pymol import cmd',
              f'cmd.png({str(output.resolve())!r}, {Scene.panel_pixels[0]}, {Scene.panel_pixels[1]}, dpi={Plot.dpi}, ray=1)',
              f'cmd.save({str(output.with_suffix(".pse").resolve())!r})', 'python end', 'quit']
    wrapper = output.with_suffix('.pml')
    wrapper.write_text('\n'.join(lines) + '\n')
    result = subprocess.run([str(pymol), '-cq', str(wrapper)], text=True, capture_output=True)
    if result.returncode or not output.is_file():
        return False
    trim_white_png(output, padding=50)
    write_figure_style(output, DOCKING_REGION_STYLE)
    return True


def render_locked_screening_regions(summary, output, pymol, *, skip_retained=True):
    """Render verified approved boxes when the protocol has no saved region image."""
    protocol_path = Path(str(summary.get("approved_protocol") or ""))
    protocol = read_json(protocol_path)
    locked = protocol.get("locked_inputs") or {}

    def verified_file(path, digest):
        if not path or not digest:
            return None
        candidate = protocol_path.parent / path
        try:
            return candidate if hashlib.sha256(candidate.read_bytes()).hexdigest() == digest else None
        except OSError:
            return None

    if skip_retained:
        references = protocol.get("report_reference_figures") or {}
        retained, receipt = (references.get(name) or {} for name in (
            "selected_docking_boxes", "selected_docking_boxes_metadata"))
        figure = verified_file(retained.get("path"), retained.get("sha256"))
        metadata = verified_file(receipt.get("path"), receipt.get("sha256"))
        if figure and metadata and read_figure_style(figure, DOCKING_REGION_STYLE, metadata):
            return False
    receptor = verified_file(locked.get("receptor_pdb"), locked.get("receptor_pdb_sha256"))
    if receptor is None:
        return False
    regions = protocol.get("docking_regions") or locked.get("boxes") or []
    no_detector = (protocol.get("pocket_detection") or {}).get("engine") == "none"
    render_regions = []
    for index, region in enumerate(regions):
        box = verified_file(region.get("box"), region.get("box_sha256"))
        if box is None:
            return False
        geometry = config_geometry(box)
        if any(not math.isfinite(geometry.get(f'{part}_{axis}', math.nan))
               for part in ('center', 'size') for axis in 'xyz'):
            return False
        if any(geometry[f'size_{axis}'] <= 0 for axis in 'xyz'):
            return False
        number = region_pocket_number(region)
        color_index = (number - 1) if number is not None else index
        color = (POCKET_PYMOL_NAMES[color_index % len(POCKET_PYMOL_NAMES)]
                 if number is not None or no_detector else pymol_color(Plot.mixed_site))
        render_regions.append({**region, "geometry": geometry, "report_box_color": color})
    return render_ligand_only_selected_boxes(receptor, render_regions, output, pymol)


def render_distinct_control_regions(summary, control, report, pymol):
    """Keep a separate record of control search boxes that differ from screening."""
    output = report / 'control_tested_docking_regions.png'
    output.unlink(missing_ok=True)
    control_protocol = choose_protocol(control)
    if not control_protocol:
        return []
    screening = read_json(Path(str(summary.get('approved_protocol') or '')))
    redocking = read_json(control_protocol)

    def signature(protocol):
        locked = protocol.get('locked_inputs') or {}
        regions = protocol.get('docking_regions') or locked.get('boxes') or [locked]
        boxes = [region.get('box_sha256') for region in regions]
        receptor = locked.get('receptor_pdb_sha256')
        return (receptor, tuple(sorted(boxes))) if receptor and all(boxes) else None

    screen_signature, control_signature = signature(screening), signature(redocking)
    if screen_signature and control_signature and screen_signature != control_signature:
        if render_locked_screening_regions({'approved_protocol': str(control_protocol)}, output, pymol,
                                           skip_retained=False):
            return [str(output)]
    return []


def build_cavity_figures(study, pymol, *, output=None):
    """Build cavity figures solely from retained preparation evidence."""
    from docking_universal.services.ligand_receptor_contacts import filter_retained_evidence, receptor_contacts

    def evidence_directory(evidence, diagnostic_path):
        record = evidence.get('record')
        path = study / record if record else None
        return path.parent if path and path.is_file() else diagnostic_path.parent / 'pdb_site_evidence'

    diagnostics, selected_config, scene = cavity_artifacts(study)
    if not diagnostics:
        # A ligand-defined site can exist without a detector run or any
        # prediction table. Produce an explicitly unscored evidence overview.
        report = output or study / 'report'
        summary = read_json(study / 'report' / 'study_summary.json')
        regions = summary.get('selected_docking_regions') or []
        evidence = summary.get('pdb_pocket_evidence') or {}
        receptor_name = (summary.get('configured_locked_inputs') or {}).get('receptor_pdb')
        receptor = Path(receptor_name) if receptor_name else first(study, ['**/receptor/*.pdb'])
        box_name = next((r.get('box') for r in regions if r.get('box')), None)
        if not receptor or not receptor.is_file() or not box_name:
            return []
        from docking_universal.services.molecule_inspection import split_ligand_site_groups
        diagnostic_location = Path(box_name).parent / 'pocket_selection_diagnostics.tsv'
        evidence_root = evidence_directory(evidence, diagnostic_location)
        evidence = filter_retained_evidence(evidence, evidence_root, receptor_contacts(receptor))
        groups, _ = split_ligand_site_groups(evidence.get('ligand_site_groups') or [])
        sites = overview_evidence(diagnostic_location, [], groups, regions, receptor=receptor, evidence_root=evidence_root)
        report.mkdir(parents=True, exist_ok=True)
        a = report / 'cavity_panel_A_selection.png'
        b = report / 'cavity_panel_B_structure.png'
        combined = report / 'cavity_panels_AB.png'
        examples = representative_overview_ligands(sites, regions, [])
        legend_examples = [f"{label} · {obs['description']}" for label, obs in examples.items()]
        if (plot_evidence_overview(diagnostic_location, [], sites, a)
                and render_evidence_overview(diagnostic_location, [], examples, b,
                                             report / 'cavity_panel_B_structure.pse', pymol, receptor)
                and combine_evidence_panels(a, b, combined, [], ligand_examples=legend_examples)):
            outputs = [str(a), str(b), str(combined)]
            selected = report / 'cavity_selected_box.png'
            if render_ligand_only_selected_boxes(receptor, regions, selected, pymol):
                outputs.append(str(selected))
            return outputs
        return []
    report = output or study / "report"
    report.mkdir(parents=True, exist_ok=True)
    outputs = []
    summary = read_json(study / "report" / "study_summary.json")
    recorded_receptor = (summary.get("configured_locked_inputs") or {}).get("receptor_pdb")
    selected_regions = summary.get("selected_docking_regions") or []
    selected_configs = [
        region.get("box_name") or Path(str(region.get("box", ""))).name
        for region in selected_regions
        if region.get("box_name") or region.get("box")
    ]
    if not selected_configs and summary.get("report_purpose") != "pocket-review":
        selected_configs = [selected_config]
    pocket_evidence = summary.get("pdb_pocket_evidence") or {}
    evidence_summary = pocket_evidence.get("summary") or {}
    receptor = cavity_receptor(diagnostics, recorded_receptor)
    contacts = receptor_contacts(receptor)
    evidence_root = evidence_directory(pocket_evidence, diagnostics)
    pocket_evidence = filter_retained_evidence(pocket_evidence, evidence_root, contacts)
    from docking_universal.services.molecule_inspection import split_ligand_site_groups
    ligand_site_groups, _ = split_ligand_site_groups(pocket_evidence.get("ligand_site_groups") or [])
    supported_numbers = {str(number) for group in ligand_site_groups for number in [
        (group.get('pocket_recovery') or group.get('fpocket_recovery') or {}).get('best_matching_pocket')]
        if number is not None}
    evidence_site_numbers = sorted(
        int(number) for number, item in evidence_summary.items()
        if str(number).isdigit() and str(number) in supported_numbers and int(item.get("contained_ligands", 0)) > 0
    )
    selected_site_numbers = []
    for config_name in selected_configs:
        match = __import__("re").search(r"pocket(\d+)", str(config_name), __import__("re").I)
        if match:
            selected_site_numbers.append(int(match.group(1)))
    display_site_numbers = sorted(set(evidence_site_numbers + selected_site_numbers))
    with Path(diagnostics).open(newline="") as handle:
        diagnostic_rows = list(csv.DictReader(handle, delimiter="\t"))
    # Related-structure recovery stores the original fpocket number (for
    # example, pocket 6), whereas the plot labels retained candidates by
    # their post-filter display order (P1, P2, ...). Translate the recovered
    # pocket numbers so Figure 2 marks the actual ligand-supported candidates.
    retained_for_display = [
        row for row in diagnostic_rows if row.get("decision") == "selected"
    ]
    retained_for_display.sort(key=lambda row: int(row.get("rank_order", 999999)))
    recovered_pocket_numbers = []
    for group in ligand_site_groups:
        recovery = pocket_recovery(group)
        # Any explicit cavity correspondence makes this one combined site.
        # The supporting-pose fraction communicates strength; it must not be
        # drawn again as an independent L# region merely because fewer than
        # half of a spatial group's observations received a unique match.
        if not recovery.get("best_matching_pocket"):
            continue
        match = __import__("re").search(r"pocket(\d+)", str(recovery.get("best_matching_pocket") or ""), __import__("re").I)
        if not match:
            # The evidence record may store the numeric pocket directly.
            number = recovery.get("best_matching_pocket")
            if str(number).isdigit():
                match = __import__("re").match(r"(\d+)", str(number))
        if not match:
            continue
        source_name = f"pocket{int(match.group(1))}_atm.pdb"
        for display_index, row in enumerate(retained_for_display, start=1):
            if Path(str(row.get("pocket_file", ""))).name == source_name:
                recovered_pocket_numbers.append(
                    int(row.get("rank_order", display_index) or display_index)
                )
                break
    evidence_site_numbers = sorted(set(evidence_site_numbers + recovered_pocket_numbers))
    display_site_numbers = sorted(set(evidence_site_numbers + selected_site_numbers))
    displayed_colors = _displayed_pocket_colors(diagnostic_rows, display_site_numbers)
    retained_rows = [row for row in diagnostic_rows if row.get("decision") == "selected"]
    retained_rows.sort(key=lambda row: int(row.get("rank_order", 999999)))
    pymol_colors = dict(zip(POCKET_COLORS, POCKET_PYMOL_NAMES))
    panel_a = report / "cavity_panel_A_selection.png"
    unmatched_ligand_region_labels = [
        (group.get("site_identity") or {}).get(
            "canonical_label", f"L{group.get('site_number', index + 1)}",
        )
        for index, group in enumerate(ligand_site_groups)
        if (group.get("site_identity") or {}).get(
            "is_separate_from_predicted_pocket",
            group.get("site_identity", {}).get("is_separate_from_fpocket", pocket_recovery(group).get("status") == "not_recovered"),
        )
    ]
    selected_paths = {str(region.get('box') or region.get('box_name') or '') for region in selected_regions}
    candidate_evidence = list(selected_regions) + [
        region for region in summary.get('selectable_docking_boxes') or []
        if str(region.get('box') or region.get('box_name') or '') not in selected_paths
        and region.get('site_group')
    ]
    overview_sites = overview_evidence(diagnostics, retained_for_display, ligand_site_groups, candidate_evidence,
                                       receptor=receptor, evidence_root=evidence_root)
    visible_indices = overview_visible_indices(retained_for_display, overview_sites, selected_regions)
    panel_a_rendered = plot_evidence_overview(diagnostics, retained_for_display, overview_sites, panel_a, visible_indices)
    if panel_a_rendered:
        outputs.append(str(panel_a))
    panel_b = report / "cavity_panel_B_structure.png"
    selected_ligand_site_group = (
        (pocket_evidence.get("user_evidence_decision") or {}).get("selected_ligand_site_group")
    )
    if selected_ligand_site_group:
        selected_ligand_site_group = next(iter(filter_retained_evidence(
            {'ligand_site_groups': [selected_ligand_site_group]}, evidence_root, contacts
        )['ligand_site_groups']), None)
    if selected_ligand_site_group:
        selected_groups, _ = split_ligand_site_groups([selected_ligand_site_group])
        selected_ligand_site_group = selected_groups[0] if selected_groups else None
    single_ligand_site_group = (
        selected_ligand_site_group or ligand_site_groups[0]
        if len(ligand_site_groups) == 1 else None
    )
    unmatched_ligand_site_groups = [
        group for group in ligand_site_groups
        if (group.get("site_identity") or {}).get(
            "is_separate_from_predicted_pocket",
            group.get("site_identity", {}).get("is_separate_from_fpocket", pocket_recovery(group).get("status") == "not_recovered"),
        )
    ]
    examples = representative_overview_ligands(overview_sites, selected_regions, visible_indices)
    legend_examples = [f"{label} · {obs['description']}" for label, obs in examples.items()]
    panel_b_rendered = render_evidence_overview(diagnostics, retained_for_display, examples, panel_b,
                                                report / 'cavity_panel_B_structure.pse', pymol,
                                                receptor_path=recorded_receptor, visible_indices=visible_indices)
    if panel_b_rendered:
        outputs.append(str(panel_b))
    # Keep selected regions and their boxes in a dedicated figure so the
    # multi-pocket comparison remains unobstructed.
    selected_box = report / "cavity_selected_box.png"
    fpocket_selected_configs = [
        config for config in selected_configs
        if __import__("re").search(r"pocket\d+", str(config), __import__("re").I)
    ]
    additional_selected_regions = [region for region in selected_regions
        if not __import__('re').search(r'pocket\d+', str(region.get('box_name') or region.get('box') or ''), __import__('re').I)]
    selected_evidence_group = None
    if selected_configs:
        selected_match = __import__("re").search(
            r"pocket(\d+)", str(selected_configs[0]), __import__("re").I,
        )
        if selected_match:
            selected_number = selected_match.group(1)
            selected_evidence_group = next((
                group for group in ligand_site_groups
                if str(pocket_recovery(group).get("best_matching_pocket"))
                == selected_number
            ), None)
    if (fpocket_selected_configs or additional_selected_regions) and render_all_cavity_candidates(
        diagnostics, selected_config, selected_box, report / "cavity_selected_box.pse",
        pymol, fpocket_selected_configs, display_site_numbers, selected_only=True,
        ligand_site_group=selected_evidence_group, show_labels=False,
        additional_selected_regions=additional_selected_regions, receptor_path=recorded_receptor,
    ):
        write_figure_style(selected_box, DOCKING_REGION_STYLE)
        outputs.append(str(selected_box))
    elif selected_box.is_file():
        # A ligand-defined site is already visualized with its aligned ligands,
        # complete box, and corresponding fpocket surfaces. A receptor-only
        # placeholder is both redundant and scientifically uninformative.
        selected_box.unlink()
    combined = report / "cavity_panels_AB.png"
    if panel_a_rendered and panel_b_rendered:
        ligand_rings = any(site['label'] == f'P{index}' and pocket_score(retained_for_display[index-1])
                           not in (None, '', 'NA') for site in overview_sites for index in visible_indices)
        combine_evidence_panels(panel_a, panel_b, combined, retained_for_display, visible_indices,
                                ligand_examples=legend_examples, ligand_rings=ligand_rings)
        outputs.append(str(combined))
    evidence_configs = [
        f"{Path(selected_config).stem.rsplit('_pocket', 1)[0]}_pocket{number}.conf"
        for number in evidence_site_numbers
    ]
    figure_configs = list(dict.fromkeys(selected_configs + evidence_configs))
    for fallback_number, config_name in enumerate(figure_configs, start=1):
        match = __import__("re").search(r"pocket(\d+)", str(config_name), __import__("re").I)
        site_number = int(match.group(1)) if match else fallback_number
        evidence_figure = report / f"pocket_evidence_site_{site_number}_AB.png"
        pocket_file = retained_rows[site_number - 1].get("pocket_file") if 0 < site_number <= len(retained_rows) else ""
        pocket_color = pymol_colors.get(displayed_colors.get(pocket_file), Scene.unspecified_pocket)
        if build_pocket_evidence_figure(diagnostics, config_name, evidence_figure, pymol, pocket_color,
                                        receptor_path=recorded_receptor):
            outputs.append(str(evidence_figure))
    # One ligand-defined site is incorporated directly into Panel B above.
    # Multiple sites are compared in the overview below.  Standalone per-site
    # images duplicate those primary figures, so remove artifacts left by an
    # earlier rendering pass rather than allowing them into a regenerated report.
    for group in ligand_site_groups:
        group_number = int(group.get("site_number", 1))
        group_figure = report / f"ligand_site_group_{group_number}.png"
        for stale in (group_figure, group_figure.with_suffix(".pml"),
                      group_figure.with_name(group_figure.stem + "_box.pdb")):
            if stale.is_file():
                stale.unlink()
    return outputs


def ensure_control_clusters(control, protocol_path):
    """Recover reportable control clusters without rerunning docking."""
    output = control / "report" / "control_pose_analysis"
    if (output / "cluster_summary.csv").is_file():
        return output
    protocol = read_json(protocol_path)
    receptor_pdbqt = Path(str(protocol.get("locked_inputs", {}).get("receptor", "")))
    receptor = receptor_pdbqt.with_suffix(".pdb")
    if not receptor.is_file():
        receptor = first(control, ["01_preparation/*_receptor_prep/receptor/*.pdb", "**/receptor.pdb"])
    if not receptor or not receptor.is_file():
        return None
    script = Path(__file__).with_name("docking-universal-cluster-poses.py")
    command = [
        sys.executable, str(script), "--comparison-root", str(protocol_path.parent),
        "--receptor", str(receptor), "--out", str(output),
        "--engine", protocol.get("engine") or "vina",
        # Clustering granularity is not the experimental recovery threshold.
        "--cluster-rmsd", "1.5",
        "--representatives", "20",
    ]
    result = subprocess.run(command, text=True, capture_output=True)
    if result.returncode != 0:
        print(f"Report figure warning: control clustering failed: {result.stderr.strip()}", file=sys.stderr)
        return None
    return output


def cluster_rows(analysis):
    path = analysis / "cluster_summary.csv"
    if not path.is_file():
        return []
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    return sorted(rows, key=lambda row: int(row.get("energy_rank", 999999)))


def rmsd_between(reference, molecule):
    from rdkit import Chem
    from rdkit.Chem import rdMolAlign

    reference = Chem.RemoveHs(reference)
    molecule = Chem.RemoveHs(molecule)
    if reference.GetNumAtoms() != molecule.GetNumAtoms():
        return float("nan")
    return rdMolAlign.CalcRMS(molecule, reference, maxMatches=100000)


def read_molecule(path):
    from rdkit import Chem

    path = Path(path)
    if not path.is_file():
        return None
    return next((mol for mol in read_sdf(path, removeHs=False) if mol), None)


def same_retained_pose(first_path, second_path):
    """Require matching chemistry and receptor-frame geometry, without fitting."""
    from rdkit import Chem
    try:
        a, b = read_molecule(first_path), read_molecule(second_path)
        if a is None or b is None:
            return False
        if Chem.MolToSmiles(Chem.RemoveHs(a)) != Chem.MolToSmiles(Chem.RemoveHs(b)):
            return False
        distance = rmsd_between(a, b)
        return math.isfinite(distance) and distance < .001
    except (OSError, RuntimeError, ValueError):
        return False


def retained_cluster_representatives(analysis):
    """Recover every lowest-energy cluster member from retained pose artifacts."""
    from rdkit import Chem

    representatives = {}
    inventory_path = analysis / "pose_inventory.csv"
    all_poses_path = analysis / "all_poses.sdf"
    if not inventory_path.is_file() or not all_poses_path.is_file():
        return representatives
    with inventory_path.open(newline="") as handle:
        inventory = list(csv.DictReader(handle))
    best_by_cluster = {}
    for row in inventory:
        try:
            cluster_id = int(row["cluster_id"])
            energy = float(row["energy_kcal_per_mol"])
            pose_id = int(row["pose_id"])
        except (KeyError, TypeError, ValueError):
            continue
        previous = best_by_cluster.get(cluster_id)
        if previous is None or energy < previous[0]:
            best_by_cluster[cluster_id] = (energy, pose_id)
    molecules = list(read_sdf(all_poses_path, removeHs=False))
    for cluster_id, (_, pose_id) in best_by_cluster.items():
        if 1 <= pose_id <= len(molecules) and molecules[pose_id - 1] is not None:
            representatives[cluster_id] = molecules[pose_id - 1]
    return representatives


def materialize_cluster_representatives(analysis, rows, report, compound_id):
    """Return report-local SDFs for selected clusters, recovering pruned files.

    Compact workflows may retain interaction files for fewer than three
    clusters, even though ``all_poses.sdf`` still retains every clustered pose.
    The report's A/B figure must nevertheless show the same selected clusters
    as Panel A, so recover their representatives into the report directory.
    """
    recovered = None
    paths = []
    for row in rows[:3]:
        try:
            cluster_id = int(row["cluster_id"])
        except (KeyError, TypeError, ValueError):
            continue
        source = analysis / f"cluster_{cluster_id:03d}" / "representative.sdf"
        if source.is_file():
            paths.append(source)
            continue
        if recovered is None:
            recovered = retained_cluster_representatives(analysis)
        molecule = recovered.get(cluster_id)
        if molecule is None:
            continue
        destination = report / f"{compound_id}_cluster_{cluster_id:03d}_representative.sdf"
        writer = sdf_writer(destination)
        writer.write(molecule)
        writer.close()
        paths.append(destination)
    return paths


def control_pose_points(analysis, reference):
    """Evaluate every retained control pose, never just cluster representatives."""
    import math
    from rdkit import Chem

    inventory = analysis / "pose_inventory.csv"
    poses = analysis / "all_poses.sdf"
    if not inventory.is_file() or not poses.is_file():
        raise ValueError("All-pose control figure requires retained inventory and all_poses.sdf")
    with inventory.open(newline="") as handle:
        records = list(csv.DictReader(handle))
    molecules = list(read_sdf(poses, removeHs=False))
    points, excluded, seen = [], [], set()
    for row in records:
        try:
            pose_id = int(row["pose_id"])
            if pose_id in seen:
                raise ValueError(f"Duplicate retained pose ID: {pose_id}")
            seen.add(pose_id)
            if not 1 <= pose_id <= len(molecules) or molecules[pose_id - 1] is None:
                raise ValueError("Unreadable or missing retained pose geometry")
            score = float(row["energy_kcal_per_mol"])
            rmsd = float(rmsd_between(reference, molecules[pose_id - 1]))
            if not math.isfinite(score) or not math.isfinite(rmsd):
                raise ValueError("Non-finite score or experimental RMSD")
            points.append({"pose_id": pose_id, "cluster_id": row.get("cluster_id", ""),
                           "seed": row.get("seed", ""), "conformer": row.get("conformer", ""),
                           "model": row.get("model", ""), "energy_kcal_per_mol": score,
                           "rmsd_angstrom": rmsd})
        except (KeyError, TypeError, ValueError, RuntimeError) as error:
            excluded.append({"pose_id": row.get("pose_id"), "cluster_id": row.get("cluster_id"), "reason": str(error)})
    return points, {"inventory_count": len(records), "plotted_count": len(points), "excluded": excluded}


def control_cluster_points(analysis, reference):
    """One point per cluster: independent energy and crystal-RMSD minima.

    A point summarizes a cluster, not necessarily one realizable pose. Retain
    both winning pose IDs and each winner's other metric in the audit table.
    """
    from collections import defaultdict

    poses, audit = control_pose_points(analysis, reference)
    groups = defaultdict(list)
    invalid_clusters = {str(row.get("cluster_id", "")) for row in audit["excluded"]}
    for pose in poses:
        try:
            cid = int(pose["cluster_id"])
            if cid < 1:
                raise ValueError("Cluster ID must be positive")
            groups[cid].append(pose)
        except (TypeError, ValueError) as error:
            audit["excluded"].append({"pose_id": pose["pose_id"], "cluster_id": pose["cluster_id"],
                                      "reason": f"Invalid cluster assignment: {error}"})
    points = []
    for cid, members in groups.items():
        # Missing members could contain either minimum. Do not falsely claim
        # an exact cluster minimum from only its evaluable members.
        if str(cid) in invalid_clusters:
            continue
        energy_pose = min(members, key=lambda pose: (pose["energy_kcal_per_mol"], pose["pose_id"]))
        rmsd_pose = min(members, key=lambda pose: (pose["rmsd_angstrom"], pose["pose_id"]))
        points.append({"cluster_id": cid, "pose_count": len(members),
            "best_energy_kcal_per_mol": energy_pose["energy_kcal_per_mol"],
            "rmsd_angstrom": rmsd_pose["rmsd_angstrom"],
            "lowest_energy_pose_id": energy_pose["pose_id"],
            "lowest_energy_pose_rmsd_angstrom": energy_pose["rmsd_angstrom"],
            "lowest_rmsd_pose_id": rmsd_pose["pose_id"],
            "lowest_rmsd_pose_energy_kcal_per_mol": rmsd_pose["energy_kcal_per_mol"],
            "minima_from_same_pose": energy_pose["pose_id"] == rmsd_pose["pose_id"]})
    points.sort(key=lambda point: (point["best_energy_kcal_per_mol"], point["cluster_id"]))
    for rank, point in enumerate(points, 1):
        point["energy_rank"] = rank
    closest_pose = min(poses, key=lambda pose: (pose["rmsd_angstrom"], pose["energy_kcal_per_mol"], pose["pose_id"])) if poses else None
    audit.update(closest_to_crystal_pose=closest_pose,
                 evaluated_pose_count=len(poses), plotted_count=len(points),
                 plotted_pose_count=sum(point["pose_count"] for point in points),
                 excluded_cluster_ids=sorted(invalid_clusters),
                 plot_scope="all_retained_control_clusters_independent_minima",
                 point_meaning="one cluster; minimum energy and minimum experimental RMSD may come from different poses")
    return points, audit


def cluster_population_area(pose_count):
    return marker_area(30 + 160 * math.log(max(1, int(pose_count)), 16))


@themed_plot
def plot_control_clusters(analysis, output, reference_sdf, control_label):
    """Plot cluster minima; leave all-pose plotting as a separate diagnostic."""
    clustering = read_json(analysis / "clustering_manifest.json")
    if not isinstance(clustering, dict) or clustering.get("method") != CURRENT_CLUSTERING_METHOD:
        raise ValueError(
            "The saved control clusters do not record the current clustering method. "
            "Recluster the retained poses with the current representative-based method "
            "before exporting the report."
        )
    import matplotlib.pyplot as plt

    reference = read_molecule(reference_sdf)
    if reference is None:
        return False
    try:
        points, audit = control_cluster_points(analysis, reference)
    except (ValueError, OSError) as error:
        print(f"Report figure warning: {error}", file=sys.stderr)
        return False
    if not points:
        return False
    displayed = points[:20]  # Top twenty cluster summaries plus the actual closest pose.
    closest_pose = audit["closest_to_crystal_pose"]
    cutoff = clustering.get("cluster_rmsd_angstrom")
    audit["clustering_method"] = clustering["method"]
    top = displayed[0]
    displayed_ids = {point["cluster_id"] for point in displayed}
    for point in points:
        point["displayed_in_plot"] = point["cluster_id"] in displayed_ids
    audit.update(reference=str(Path(reference_sdf).resolve()),
        rmsd_method="symmetry-aware heavy-atom RMSD in receptor frame; no fitting",
        cluster_rmsd_angstrom=cutoff, lowest_energy_cluster_id=top["cluster_id"],
        closest_to_crystal_pose_id=closest_pose["pose_id"],
        highlight_scope="three lowest-energy displayed clusters",
        highlight_style="energy_rank_colors",
        lowest_rmsd_highlight=None,
        highlighted_cluster_ids=[point["cluster_id"] for point in displayed[:3]],
        point_size="30 + 160 * log16(pose_count); marker area in points squared",
        marker_area_scale=Common.marker_scale ** 2,
        all_evaluable_cluster_count=len(points),
        all_evaluable_cluster_pose_count=audit["plotted_pose_count"],
        plotted_count=len(displayed), plotted_pose_count=sum(point["pose_count"] for point in displayed),
        plotted_cluster_ids=[point["cluster_id"] for point in displayed],
        plot_scope="top20_control_clusters_independent_minima",
        selection="top 20 clusters by lowest cluster energy, then cluster ID",
        csv_scope="all_evaluable_control_clusters",
        score_cutoff=None, rmsd_cutoff=None, cluster_limit=20)
    fig, ax = plt.subplots(figsize=Plot.cluster_size)
    xs = [point["best_energy_kcal_per_mol"] for point in displayed]
    ys = [point["rmsd_angstrom"] for point in displayed]
    colors = list(TOP_COLORS[:min(3, len(displayed))]) + [Common.other] * max(0, len(displayed) - 3)
    closest_fill = next((color for point, color in zip(displayed[:3], TOP_COLORS)
                         if str(point["cluster_id"]) == str(closest_pose["cluster_id"])), Common.other)
    audit["closest_pose_marker_fill"] = closest_fill
    audit["closest_pose_marker_outline"] = Plot.closest
    audit["closest_pose_marker_white_gap_points"] = 3.0
    ax.scatter(xs, ys, s=[cluster_population_area(point["pose_count"]) for point in displayed],
               c=colors, marker="o", edgecolor=Common.ink, linewidth=stroke(Plot.edge_width), alpha=.9)
    ax.set_xlabel("Estimated binding energy (kcal/mol)", fontsize=font_size(Plot.axis_size))
    ax.set_ylabel("Experimental RMSD (Å)", fontsize=font_size(Plot.axis_size))
    x_range = xs
    xpad, ypad = max(.15, (max(x_range) - min(x_range)) * .07), max(.25, max(ys) * .04)
    ax.set_xlim(min(x_range) - xpad, max(x_range) + xpad)
    ax.set_ylim(-ypad, max(ys) + ypad)
    ax.set_yticks([tick for tick in ax.get_yticks() if tick >= 0])
    ax.axhline(0, color=Plot.baseline, linewidth=stroke(.8), zorder=0)
    ax.grid(alpha=Plot.grid_alpha)
    ax.set_axisbelow(True)
    ax.tick_params(labelsize=font_size(Plot.tick_size))
    fig.subplots_adjust(**Plot.cluster_margins)
    fig.savefig(output, dpi=Plot.dpi)
    plt.close(fig)
    with output.with_suffix(".csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(points[0]))
        writer.writeheader()
        writer.writerows(points)
    output.with_suffix(".json").write_text(json.dumps(audit, indent=2) + "\n")
    return True


@themed_plot
def plot_control_poses(analysis, output, reference_sdf, control_label):
    """Full retained-pose landscape with independent sampling/ranking markers."""
    import matplotlib.pyplot as plt

    reference = read_molecule(reference_sdf)
    if reference is None:
        return False
    try:
        points, audit = control_pose_points(analysis, reference)
    except (ValueError, OSError) as error:
        print(f"Report figure warning: {error}", file=sys.stderr)
        return False
    if not points:
        return False
    top = min(points, key=lambda point: point["energy_kcal_per_mol"])
    best = min(points, key=lambda point: point["rmsd_angstrom"])
    audit.update(plot_scope="all_retained_control_poses", reference=str(Path(reference_sdf).resolve()),
                 rmsd_method="symmetry-aware heavy-atom RMSD in receptor frame; no fitting",
                 lowest_score_pose_id=top["pose_id"], closest_to_crystal_pose_id=best["pose_id"],
                 score_cutoff=None, rmsd_cutoff=None, cluster_limit=None)
    fig, ax = plt.subplots(figsize=Plot.control_pose_size)
    ax.scatter([point["energy_kcal_per_mol"] for point in points],
               [point["rmsd_angstrom"] for point in points],
               s=marker_area(22), c=Plot.unranked_pose, alpha=.5, edgecolor="none", label=f"All retained poses ({len(points)})")
    ax.scatter(top["energy_kcal_per_mol"], top["rmsd_angstrom"], s=marker_area(78), marker="o",
               c=Common.ranks[0], edgecolor=Common.ink, zorder=4,
               label=f"Lowest energy: {top['energy_kcal_per_mol']:.2f} kcal/mol; {top['rmsd_angstrom']:.2f} Å")
    ax.scatter(best["energy_kcal_per_mol"], best["rmsd_angstrom"], s=(math.sqrt(marker_area(78)) + stroke(Plot.edge_width + 6 + 1.8))**2,
               facecolors=Common.background, edgecolors=Plot.closest, linewidths=stroke(1.8), zorder=5)
    ax.scatter(best["energy_kcal_per_mol"], best["rmsd_angstrom"], s=marker_area(78),
               c=Common.ranks[0] if best is top else Common.other, edgecolor=Common.ink, linewidth=stroke(Plot.edge_width), zorder=6)
    from matplotlib.lines import Line2D
    handles, labels = ax.get_legend_handles_labels()
    handles.append(Line2D([], [], linestyle="none", marker="o", markerfacecolor=Common.background,
                          markeredgecolor=Plot.closest, markeredgewidth=stroke(1.8), markersize=12 * Common.marker_scale))
    labels.append(f"Global lowest experimental RMSD: {best['rmsd_angstrom']:.2f} Å; {best['energy_kcal_per_mol']:.2f} kcal/mol")
    ax.set_xlabel("Estimated binding energy (kcal/mol)", fontsize=font_size(Plot.note_size))
    ax.set_ylabel(f"Experimental {control_label} heavy-atom RMSD (Å)\nReceptor frame; no fitting", fontsize=font_size(12))
    ax.set_title(f"{control_label}: all-pose diagnostic", fontsize=font_size(16))
    # Place the legend outside the data area so no pose is obscured by it.
    ax.legend(handles, labels, loc="upper left", bbox_to_anchor=(0, -.17), frameon=False, fontsize=font_size(11, legend=True))
    x = [point["energy_kcal_per_mol"] for point in points]
    y = [point["rmsd_angstrom"] for point in points]
    xpad = max(.15, (max(x)-min(x))*.07)
    ypad = max(.25, max(y)*.07)
    ax.set_xlim(min(x)-xpad, max(x)+xpad)
    ax.set_ylim(-ypad, max(y)+ypad)
    ax.set_yticks([tick for tick in ax.get_yticks() if tick >= 0])
    ax.axhline(0, color=Plot.baseline, linewidth=stroke(.8), zorder=0)
    ax.tick_params(labelsize=font_size(12))
    ax.grid(alpha=Plot.grid_alpha)
    if audit["excluded"]:
        fig.text(.14, .015, f"{len(audit['excluded'])} unevaluable records excluded; reasons retained in figure audit.", fontsize=font_size(10))
    fig.tight_layout(rect=[.08, .10, .99, .98])
    fig.savefig(output, dpi=Plot.dpi)
    plt.close(fig)
    with output.with_suffix(".csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[*points[0], "lowest_score", "closest_to_crystal"])
        writer.writeheader()
        for point in points:
            writer.writerow(dict(point, lowest_score=point is top, closest_to_crystal=point is best))
    output.with_suffix(".json").write_text(json.dumps(audit, indent=2) + "\n")
    return True


@themed_plot
def plot_clusters(analysis, output, reference_sdf=None, control_label=None):
    """Plot retained pose clusters with score, population, and structural distance."""
    import math
    import matplotlib.pyplot as plt

    if control_label:
        # Never label distance from another docked pose as crystal recovery.
        if not reference_sdf:
            print("Report figure warning: experimental reference missing for control landscape", file=sys.stderr)
            return False
        return plot_control_clusters(analysis, output, reference_sdf, control_label)

    rows = cluster_rows(analysis)[:20]
    retained = None
    entries = []
    for row in rows:
        cid = int(row["cluster_id"])
        molecule = read_molecule(analysis / f"cluster_{cid:03d}" / "representative.sdf")
        if molecule is None:
            if retained is None:
                retained = retained_cluster_representatives(analysis)
            molecule = retained.get(cid)
        if molecule:
            entries.append((row, molecule))
    if not entries:
        return False

    reference = read_molecule(reference_sdf) if reference_sdf else entries[0][1]
    if reference is None:
        return False
    energies = [float(row["best_energy_kcal_per_mol"]) for row, _ in entries]
    rmsds = []
    for _, molecule in entries:
        try:
            value = rmsd_between(reference, molecule)
        except (RuntimeError, ValueError):
            value = float("nan")
        rmsds.append(value)
    # Preserve global energy rank across chemical states. A missing RMSD has
    # its own categorical strip, never a fabricated distance or a new rank.
    valid_energy = [i for i, value in enumerate(energies) if math.isfinite(value)]
    if len(valid_energy) != len(entries):
        print("Report figure warning: nonfinite cluster energies prevent a complete ranked plot", file=sys.stderr)
        return False
    evaluated = [i for i, value in enumerate(rmsds) if math.isfinite(value)]
    unavailable = [i for i, value in enumerate(rmsds) if not math.isfinite(value)]
    if not evaluated:
        return False
    # A fixed reference keeps the same pose count visually comparable across sites.
    sizes = [cluster_population_area(row.get("pose_count", 1)) for row, _ in entries]
    colors = [TOP_COLORS[int(row.get('energy_rank', i + 1)) - 1]
              if 1 <= int(row.get('energy_rank', i + 1)) <= 3 else Common.other
              for i, (row, _) in enumerate(entries)]
    if unavailable:
        fig, (ax, unknown_ax) = plt.subplots(2, 1, sharex=True, figsize=Plot.cluster_size,
            gridspec_kw={'height_ratios': [5, 1], 'hspace': .09})
        unknown_ax.scatter([energies[i] for i in unavailable], [0] * len(unavailable),
                          s=[sizes[i] for i in unavailable], c=[colors[i] for i in unavailable],
                          edgecolor=Common.ink, linewidth=stroke(Plot.edge_width), alpha=.9)
        unknown_ax.set_ylim(-1, 1)
        unknown_ax.set_yticks([])
        unknown_ax.set_ylabel('RMSD\nunavailable', fontsize=font_size(11))
        unknown_ax.set_xlabel('Estimated binding energy (kcal/mol)', fontsize=font_size(Plot.axis_size))
        unknown_ax.tick_params(labelsize=font_size(Plot.tick_size))
        unknown_ax.grid(axis='x', alpha=Plot.grid_alpha)
        unknown_ax.text(.99, .88, 'N/A strip: no RMSD assigned', transform=unknown_ax.transAxes,
                        ha='right', va='top', fontsize=font_size(10))
    else:
        fig, ax = plt.subplots(figsize=Plot.cluster_size)
        ax.set_xlabel('Estimated binding energy (kcal/mol)', fontsize=font_size(Plot.axis_size))
    ax.scatter([energies[i] for i in evaluated], [rmsds[i] for i in evaluated],
               s=[sizes[i] for i in evaluated], c=[colors[i] for i in evaluated],
               edgecolor=Common.ink, linewidth=stroke(Plot.edge_width), alpha=.9)
    ax.set_ylabel("No-fit heavy-atom RMSD (Å)", fontsize=font_size(Plot.axis_size))
    ax.annotate(
        "Point area shows cluster population (log scale). Gray points are other clusters.",
        xy=(.5, 1), xycoords="axes fraction", xytext=(0, spacing(9)),
        textcoords="offset points", ha="center", va="bottom",
        fontsize=font_size(Plot.note_size), color=Common.secondary,
    )
    # RMSD cannot be negative, but a small display margin below zero keeps an
    # exact 0 A reference point fully visible instead of clipping it against
    # the lower plot boundary. Keep the labeled ticks scientifically valid.
    max_rmsd = max(rmsds[i] for i in evaluated)
    margin = max(.25, max_rmsd * .045)
    upper = max_rmsd + margin
    ax.set_ylim(-margin, upper)
    ax.set_yticks([tick for tick in ax.get_yticks() if 0 <= tick <= upper])
    ax.axhline(0, color=Plot.baseline, linewidth=stroke(.8), zorder=0)
    ax.tick_params(labelsize=font_size(Plot.tick_size))
    ax.grid(alpha=Plot.grid_alpha)
    fig.subplots_adjust(**Plot.cluster_margins)
    fig.savefig(output, dpi=Plot.dpi)
    plt.close(fig)
    # Keep all ranked entries, including the explicitly unvalued N/A strip.
    with output.with_suffix(".csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "energy_rank", "cluster_id", "best_energy_kcal_per_mol",
            "rmsd_angstrom", "pose_count", "rmsd_status",
        ])
        writer.writeheader()
        for (row, _), rmsd in zip(entries, rmsds):
            writer.writerow({
                "energy_rank": row.get("energy_rank", ""),
                "cluster_id": row.get("cluster_id", ""),
                "best_energy_kcal_per_mol": row.get("best_energy_kcal_per_mol", ""),
                "rmsd_angstrom": f"{rmsd:.6f}" if math.isfinite(rmsd) else 'NA',
                "pose_count": row.get("pose_count", ""),
                "rmsd_status": 'evaluated' if math.isfinite(rmsd) else 'unavailable',
            })
    return True


def render_overlay(receptor, ligands, colors, output, session, pymol, ligand_surfaces=False, *,
                   retained=None):
    """Render selected poses in one receptor frame for structural comparison."""
    ligands, colors = list(ligands), list(colors)
    if not receptor or not ligands or not Path(receptor).is_file() or any(not Path(path).is_file() for path in ligands):
        return False
    inputs = {
        "coordinates_sha256": [hashlib.sha256(Path(path).read_bytes()).hexdigest()
                               for path in (receptor, *ligands)],
        "colors": colors,
        "ligand_surfaces": ligand_surfaces,
    }
    if retained and read_figure_style(retained, POSE_OVERLAY_STYLE).get("inputs") == inputs:
        if retained.resolve() != output.resolve():
            shutil.copy2(retained, output)
            shutil.copy2(retained.with_suffix(".metadata.json"), output.with_suffix(".metadata.json"))
        return True
    if not pymol:
        return False
    pml = output.with_suffix(".pml")
    objects = []
    lines = [
        "reinitialize", f'load "{Path(receptor).resolve()}", receptor', "hide everything, all",
        "remove (receptor and polymer.protein and hydro and neighbor elem C)",
    ]
    for index, (ligand, color) in enumerate(zip(ligands, colors), start=1):
        obj = f"report_ligand_{index}"
        objects.append(obj)
        if color in REPORT_POSE_COLORS:
            hex_color = REPORT_POSE_COLORS[color]
            rgb = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
            color = f"du_report_ligand_{index}"
            lines.append(f"set_color {color}, {rgb}")
        lines += [f'load "{Path(ligand).resolve()}", {obj}', f"color {color}, {obj} and elem C", f"util.cnc {obj}"]
        if ligand_surfaces:
            lines += [f"show surface, {obj}", f"set transparency, {Scene.overlay_transparency}, {obj}"]
        else:
            lines += [f"show sticks, {obj}"]
    selection = " or ".join(objects)
    lines += [
        f"select nearby_residues, byres (receptor within 5 of ({selection}))",
        "show sticks, nearby_residues", f"color {Scene.nearby}, nearby_residues",
        # Keep the pocket readable without changing the receptor used for
        # docking or interaction analysis. Polar hydrogens remain visible.
        "hide sticks, (nearby_residues and hydro and neighbor elem C)",
        f"set stick_radius, {stroke(Scene.overlay_radius):g}", "set ray_opaque_background, off", *pymol_output_settings(),
        f"orient {selection}", f"zoom {selection}, 8",
        "python", "from pymol import cmd",
        f"cmd.png({str(output.resolve())!r}, {Scene.overlay_pixels[0]}, {Scene.overlay_pixels[1]}, dpi={Scene.overlay_dpi}, ray=1)",
        f"cmd.save({str(session.resolve())!r})", "python end", "quit",
    ]
    recipe = "\n".join(lines) + "\n"
    pml.write_text(recipe)
    # PyMOL can exit successfully without writing a PNG. Verify a newly
    # produced file before replacing the saved panel and stamping its receipt.
    with TemporaryDirectory(prefix=".du-overlay-", dir=output.parent) as temporary:
        staged = Path(temporary) / output.name
        staged_recipe = staged.with_suffix(".pml")
        staged_recipe.write_text(recipe.replace(f'cmd.png({str(output.resolve())!r},',
                                                f'cmd.png({str(staged.resolve())!r},'))
        result = subprocess.run([str(pymol), "-cq", str(staged_recipe)], text=True, capture_output=True)
        if result.returncode or not staged.is_file():
            print(f"Report figure warning: PyMOL render failed: {result.stderr.strip() or 'no new image'}", file=sys.stderr)
            return False
        staged.replace(output)
    write_figure_style(output, POSE_OVERLAY_STYLE, inputs=inputs)
    return True


def trim_white_png(path, padding=45):
    """Crop empty margins while retaining consistent report-panel padding."""
    from PIL import Image, ImageChops

    padding = spacing(padding)
    with Image.open(path) as source:
        image = flatten_image(source)
    bbox = ImageChops.difference(image, Image.new("RGB", image.size, Common.background)).getbbox()
    if not bbox:
        return
    bbox = (
        max(0, bbox[0] - padding), max(0, bbox[1] - padding),
        min(image.width, bbox[2] + padding), min(image.height, bbox[3] + padding),
    )
    image.crop(bbox).save(path, dpi=(Scene.trim_dpi,) * 2)


def render_poseedit_plip2d(interactions, ligand_sdf, output, ligand_id=None, alignment_reference=None, *, log_directory=None):
    """Build the current interaction diagram from retained PLIP contacts."""
    from docking_universal.runtime_inventory import discover_poseedit_runtime
    from docking_universal.poseedit_renderer import LAYOUT_REVISION

    report_xml = interactions / "report.xml"
    receptor = first(interactions, ["complex_protonated.pdb", "plipfixed*.pdb", "*.pdb"])
    renderer = Path(__file__).with_name("docking-universal-render-poseedit.py")
    if not report_xml.is_file() or not ligand_sdf.is_file() or not receptor or not renderer.is_file():
        return False
    log_directory = log_directory or interactions
    runtime = discover_poseedit_runtime()
    if runtime["status"] != "available":
        (log_directory / "plip2d.log").write_text(
            "Approved PoseEdit-style renderer unavailable: " + runtime["detail"] + "\n"
        )
        return False
    existing = read_json(output.with_suffix(".manifest.json"))
    dependencies = (report_xml, ligand_sdf, receptor, renderer)
    if (output.is_file() and existing.get("renderer_policy") == "approved-poseedit-local-v1"
            and existing.get("layout_revision") == LAYOUT_REVISION
            and existing.get("renderer_sha256") == renderer_fingerprint("diagram")
            and existing.get("ligand_carbon_color") is None
            and existing.get('alignment_reference_sha256') == (hashlib.sha256(alignment_reference.read_bytes()).hexdigest() if alignment_reference else None)
            and output.stat().st_mtime >= max(path.stat().st_mtime for path in dependencies)):
        return True
    components = runtime["components"]
    command = [
        sys.executable, str(renderer), "--ligand", str(ligand_sdf),
        "--receptor", str(receptor), "--plip-xml", str(report_xml),
        "--output", str(output), "--scale", "3",
        "--renderer-policy", "approved-poseedit-local-v1",
        "--node", components["node"]["path"], "--chrome", components["chrome"]["path"],
    ]
    if ligand_id:
        command.extend(("--ligand-id", str(ligand_id)))
    if alignment_reference:
        command.extend(("--alignment-reference", str(alignment_reference)))
    result = subprocess.run(command, text=True, capture_output=True)
    base_command = list(command)
    previous_spacing = 15
    for spacing in (20, 25, 30):
        if not result.returncode or 'collision-free unambiguous layout' not in result.stderr:
            break
        # A bounded display-only retry, not different PLIP calls or chemistry.
        # Keep the failed attempt and its audits rather than hiding its failure.
        (log_directory / f'plip2d.approved-spacing-{previous_spacing}.log').write_text(
            f'RETURN CODE: {result.returncode}\n{result.stdout}\n{result.stderr}')
        for suffix in ('.collision-audit.json', '.packing-audit.json', '.crop-audit.json'):
            audit = Path(str(output) + suffix)
            if audit.is_file():
                shutil.copy2(audit, Path(str(output) + f'.spacing-{previous_spacing}' + suffix))
        command = base_command + ['--ligand-spacing', str(spacing)]
        result = subprocess.run(command, text=True, capture_output=True)
        previous_spacing = spacing
    (log_directory / "plip2d.log").write_text(
        f"RENDERER: approved-poseedit-local-v1\nCOMMAND: {' '.join(command)}\n"
        f"RETURN CODE: {result.returncode}\n\nSTDOUT:\n{result.stdout}\n\nSTDERR:\n{result.stderr}\n"
    )
    if result.returncode != 0 or not output.is_file():
        print(f"Report figure warning: approved local interaction renderer failed for {interactions}", file=sys.stderr)
        return False
    return read_json(output.with_suffix(".manifest.json")).get("renderer_policy") == "approved-poseedit-local-v1"


def ensure_control_interactions(control, protocol, protocol_path, plip):
    """Return experimental/top/best control interaction sources, creating the
    lowest-RMSD PLIP analysis from retained artifacts when it is absent."""
    experimental = control / "02_experimental_pose" / "interactions"
    experimental_sdf = first(control, ["00_inputs/*_experimental.sdf"])
    # Use the exact experimental ligand recorded by PLIP, including its
    # chain and residue number; complexes can contain multiple copies.
    ligand_filter = read_json(experimental / "run_manifest.json").get("ligand_filter") or {}
    identity = [str(ligand_filter.get(key) or "").strip() for key in ("resname", "chain", "position")]
    experimental_id = ":".join(identity) if all(identity) else None
    selected_root = protocol_path.parent / "selected_visuals"
    top = selected_root / "top_ranked_interactions"
    top_comparison = Path(str(protocol.get("global_top_ranked_pose", {}).get("summary", ""))).parent
    best_comparison = Path(str(protocol.get("global_best_sampled_pose", {}).get("summary", ""))).parent
    top_sdf = top_comparison / "top_score_pose.sdf"
    best_sdf = best_comparison / "best_rmsd_pose.sdf"
    best = selected_root / "best_sampled_interactions"
    if not (best / "report.xml").is_file() and plip and (best_comparison / "best_rmsd_complex.pdb").is_file() and best_sdf.is_file() and not best.exists():
        script = Path(__file__).with_name("docking-universal-interactions.py")
        command = [
            sys.executable, str(script), str(best_comparison / "best_rmsd_complex.pdb"),
            "--out-dir", str(best), "--plip-command", str(plip), "--skip-native-visuals",
            "--typed-ligand-sdf", str(best_sdf),
            "--ligand-resname", "UNL", "--ligand-chain", "Z", "--ligand-position", "1",
        ]
        result = subprocess.run(command, text=True, capture_output=True)
        if result.returncode != 0:
            print(f"Report figure warning: lowest-RMSD control PLIP analysis failed: {result.stderr.strip()}", file=sys.stderr)
    return [
        ("experimental", experimental, experimental_sdf, experimental_id),
        ("top_ranked", top, top_sdf, "UNL:Z:1"),
        ("lowest_rmsd", best, best_sdf, "UNL:Z:1"),
    ]


def control_cluster_figure(analysis, reference, output, pymol, *, retained_report=None):
    """Use one control plot and overlay recipe for every report export."""
    panel_a = output / "control_panel_A_cluster.png"
    label = reference.stem.removesuffix("_experimental")
    if not plot_clusters(analysis, panel_a, reference_sdf=reference, control_label=label):
        return None

    panel_b = output / "control_panel_B_overlay.png"
    ligands, colors, overlay_audit = control_overlay_poses(analysis, panel_a, output)
    combined = None
    if ligands and render_overlay(
        analysis / "receptor.pdb", [reference, *ligands], ["magenta", *colors], panel_b,
        panel_b.with_suffix(".pse"), pymol, retained=(retained_report or output) / panel_b.name,
    ):
        panel_b.with_suffix(".manifest.json").write_text(json.dumps(overlay_audit, indent=2) + "\n")
        combined = output / "control_panels_AB.png"
        combine_docking_cluster_panels(panel_a, panel_b, combined, control=True)
    return panel_a, combined, ligands, overlay_audit


def build_control_figures(control, protocol_path, pymol, plip):
    """Build pose-recovery and interaction figures for a retained control."""
    protocol = read_json(protocol_path)
    report = control / "report"
    report.mkdir(parents=True, exist_ok=True)
    analysis = ensure_control_clusters(control, protocol_path)
    reference = first(control, ["00_inputs/*_experimental.sdf", "**/crystal_ligand.sdf"])
    if not analysis or not reference:
        return []
    landscape = control_cluster_figure(analysis, reference, report, pymol)
    if not landscape:
        return []

    panel_a, combined, ligands, overlay_audit = landscape
    receptor = analysis / "receptor.pdb"
    if combined is None and (report / "control_panels_AB.png").is_file():
        raise ValueError("The current control landscape requires a 3D pose overlay.")
    outputs = [str(panel_a)]
    if combined:
        outputs.extend((str(report / "control_panel_B_overlay.png"), str(combined)))
    control_sources = ensure_control_interactions(control, protocol, protocol_path, plip)
    for label, interactions, ligand_sdf, ligand_id in control_sources:
        if label not in ("experimental", "lowest_rmsd"):
            continue
        if not interactions or not ligand_sdf:
            continue
        diagram = report / f"control_{label}_plip2d.png"
        # Source identity, not energy/rank coincidence, connects the diagram to
        # the exact actual pose in the global landscape and 3D overlay.
        identity = next((item for item, path in zip(overlay_audit.get("poses", []), ligands)
                         if same_retained_pose(ligand_sdf, path)), None)
        if render_poseedit_plip2d(interactions, ligand_sdf, diagram, ligand_id=ligand_id):
            color = "magenta" if label == "experimental" else identity["color"] if identity else "gray70"
            title = {"experimental": "Experimental control ligand", "top_ranked": "Lowest-energy control pose",
                     "lowest_rmsd": "Global lowest experimental-RMSD pose"}[label]
            write_pose_view(diagram, ligand_sdf, receptor, interactions / "report.xml", title, color,
                            coordinate_kind="experimental" if label == "experimental" else "docked",
                            role=label, pose_id=identity["pose_id"] if identity else None)
            outputs.append(str(diagram))
    # Preserve the experimental/lowest-energy/closest A/B/C presentation, and
    # also retain exact individual diagrams for every top-three representative.
    with panel_a.with_suffix(".csv").open(newline="") as source:
        selected_rows = list(csv.DictReader(source))[:3]
    for rank, row in enumerate(selected_rows, 1):
        cluster = analysis / f"cluster_{int(row['cluster_id']):03d}"
        pose_id = int(row["lowest_energy_pose_id"])
        ligand_sdf = report / f"control_overlay_pose_{pose_id:04d}.sdf"
        interactions = cluster / "interactions"
        complex_path = cluster / "complex.pdb"
        if not same_retained_pose(cluster / "representative.sdf", ligand_sdf):
            # Generic clustering and the control chart can choose different
            # poses on an energy tie. Reuse PLIP only for the chart's exact pose.
            retained = next((path for label, path, sdf, _ in control_sources
                             if label != "experimental" and (path / "report.xml").is_file()
                             and same_retained_pose(sdf, ligand_sdf)), None)
            if retained is not None:
                interactions = retained
            else:
                from docking_universal.services.pose_interactions import materialize_pose_interaction_inputs
                _, cache = materialize_pose_interaction_inputs(analysis, pose_id)
                if not same_retained_pose(cache / "pose.sdf", ligand_sdf):
                    raise ValueError(f"Control rank {rank} does not match retained pose {pose_id}")
                interactions = cache / "interactions"
                complex_path = cache / "complex.pdb"
        if not (interactions / "report.xml").is_file() and not interactions.exists() and plip and complex_path.is_file():
            result = subprocess.run([
                sys.executable, str(Path(__file__).with_name("docking-universal-interactions.py")),
                str(complex_path), "--out-dir", str(interactions),
                "--plip-command", str(plip), "--skip-native-visuals", "--typed-ligand-sdf", str(ligand_sdf),
                "--ligand-resname", "UNL", "--ligand-chain", "Z", "--ligand-position", "1",
            ], text=True, capture_output=True)
            if result.returncode:
                print(f"Report figure warning: control rank {rank} PLIP failed: {result.stderr.strip()}", file=sys.stderr)
        diagram = report / f"control_energy_rank_{rank}_plip2d.png"
        if (interactions / "report.xml").is_file() and render_poseedit_plip2d(interactions, ligand_sdf, diagram, ligand_id="UNL:Z:1"):
            write_pose_view(diagram, ligand_sdf, receptor, interactions / "report.xml",
                            f"Control energy rank {rank} · Cluster {row['cluster_id']}",
                            RANK_COLORS[rank-1], role=f"energy_rank_{rank}", cluster_id=row["cluster_id"], pose_id=pose_id)
            outputs.append(str(diagram))
    outputs.extend(build_control_paired_views(control, pymol, include_all=True))
    return outputs


def refresh_control_landscape(control, output, pymol=None):
    """Recreate the control landscape through the shared figure builder."""
    report = Path(control) / "report"
    overlay = report / "control_panel_B_overlay.png"
    analysis = report / "control_pose_analysis"
    if not (analysis / "cluster_summary.csv").is_file():
        if overlay.is_file() or (report / "control_panels_AB.png").is_file() or (report / "control_panel_A_cluster.png").is_file():
            raise ValueError("The retained pose clusters are missing for the control landscape.")
        return
    reference = first(control, ["00_inputs/*_experimental.sdf", "**/crystal_ligand.sdf"])
    output.mkdir(parents=True, exist_ok=True)
    landscape = (control_cluster_figure(analysis, reference, output, pymol or pymol_executable("pymol"),
                                        retained_report=report) if reference else None)
    if landscape is None:
        raise ValueError("Current control landscape could not be regenerated from the retained poses.")
    _, combined, _, _ = landscape
    if combined is None:
        raise ValueError("The control's 3D panel could not be rendered from the retained poses.")


def build_control_paired_views(control, pymol, output=None, *, include_all=False, include_energy_comparison=True):
    """Render the experimental reference and requested control pose views."""
    from docking_universal.pose_visuals import read_pose_view
    report = Path(control) / 'report'
    target = output or report
    target.mkdir(parents=True, exist_ok=True)
    receipt = target / 'control_paired_interactions.json'
    reference = read_pose_view(report / 'control_experimental_plip2d.png')
    if not pymol or not reference or reference['coordinate_kind'] != 'experimental':
        receipt.unlink(missing_ok=True)
        return []
    views = [('experimental', 'Experimental reference', reference, None, None)]
    ranks, poses = {}, []
    if include_all:
        best = read_pose_view(report / 'control_lowest_rmsd_plip2d.png')
        if not best:
            receipt.unlink(missing_ok=True)
            return []
        chart = target / 'control_panel_A_cluster.json'
        chart_root = target if chart.is_file() else report
        closest = read_json(chart_root / chart.name)['closest_to_crystal_pose']
        with (chart_root / 'control_panel_A_cluster.csv').open(newline='') as handle:
            rows = list(csv.DictReader(handle))
        ranks = {row['cluster_id']: int(row['energy_rank']) for row in rows}
        first_cluster = rows[0]['cluster_id']
        first_pose = int(rows[0]['lowest_energy_pose_id'])
        best_pose = int(closest['pose_id'])
        closest_cluster = str(closest['cluster_id'])
        best_label = 'Lowest-RMSD control pose'
        if first_cluster == closest_cluster:
            best_label = ('Lowest-energy and lowest-RMSD control pose' if first_pose == best_pose
                          else 'Lowest-energy cluster · Lowest-RMSD pose')
        elif include_energy_comparison:
            lowest_energy = read_pose_view(report / 'control_energy_rank_1_plip2d.png')
            if not lowest_energy:
                raise ValueError("The lowest-energy control pose has no retained interaction diagram.")
            views.append(('energy_rank_1', 'Lowest-energy control pose', lowest_energy, first_cluster, first_pose))
        views.append(('lowest_rmsd', best_label, best, closest_cluster, best_pose))
        poses = list(read_sdf(report / 'control_pose_analysis' / 'all_poses.sdf', removeHs=False))
    outputs, entries = [], []
    for index, (role, heading, view, cluster, pose_id) in enumerate(views, 1):
        scenes = sorted(view['interactions'].parent.glob('*_plip_all_in_one.pml'))
        if len(scenes) != 1:
            raise ValueError(f"{heading} has no unique retained interaction scene.")
        ligand_id = 'UNL:Z:1'
        if pose_id is not None:
            actual = read_molecule(view['ligand'])
            if actual is None or not rmsd_between(poses[pose_id - 1], actual) < .001:
                raise ValueError(f"The saved interaction diagram does not match pose {pose_id}.")
            rank = ranks[cluster]
            color = TOP_COLORS[rank - 1] if 1 <= rank <= 3 else Plot.other_clusters
            heading = f'Cluster {cluster} · {heading}'
        else:
            filter_record = read_json(view['interactions'].parent / 'run_manifest.json').get('ligand_filter') or {}
            fields = [str(filter_record.get(key) or '').strip() for key in ('resname', 'chain', 'position')]
            if not all(fields):
                raise ValueError("The experimental control ligand identity was not retained.")
            ligand_id = ':'.join(fields)
            color = REPORT_POSE_COLORS['magenta']
        diagram = target / f'control_paired_{role}_2d.png'
        scene = target / f'control_paired_{role}_3d.png'
        render_paired_contact_views(scenes[0], view['ligand'], reference['ligand'], diagram, scene,
                                    color, pymol, ligand_id=ligand_id, log_directory=output)
        entries.append({'role': role, 'heading': heading, 'cluster_id': cluster, 'energy_rank': index,
                        'color': color, 'scene': str(scene), 'diagram': str(diagram),
                        'scene_sha256': hashlib.sha256(scene.read_bytes()).hexdigest(),
                        'diagram_sha256': hashlib.sha256(diagram.read_bytes()).hexdigest()})
        outputs.extend((str(scene), str(diagram)))
    receipt.write_text(json.dumps({'schema': 'docking-universal-paired-control-v1', 'pairs': entries}, indent=2) + '\n')
    return [*outputs, str(receipt)]


def control_overlay_poses(analysis, panel_a, report):
    """Show one lowest-energy representative for each of the top clusters."""
    from rdkit import Chem

    audit = read_json(panel_a.with_suffix(".json"))
    with panel_a.with_suffix(".csv").open(newline="") as handle:
        rows = [row for row in csv.DictReader(handle) if row["displayed_in_plot"] == "True"]
    selected = [{"pose_id": int(row["lowest_energy_pose_id"]), "cluster_id": int(row["cluster_id"]),
                 "role": f"energy_rank_{rank}", "color": color}
                for rank, (row, color) in enumerate(zip(rows[:3], RANK_COLORS), 1)]
    closest = audit["closest_to_crystal_pose"]
    molecules = list(read_sdf(analysis / "all_poses.sdf", removeHs=False))
    paths = []
    for row in selected:
        molecule = molecules[row["pose_id"] - 1]
        if molecule is None:
            raise ValueError("Control overlay pose is unreadable")
        path = report / f"control_overlay_pose_{row['pose_id']:04d}.sdf"
        with sdf_writer(path) as writer:
            writer.write(molecule)
        paths.append(path)
    return paths, [row["color"] for row in selected], {
        "selection": "one lowest-energy representative per top-three energy-ranked cluster",
        "experimental_color": "magenta", "poses": selected,
        "closest_to_crystal_pose": closest,
    }


def compound_cluster_analyses(compound):
    direct = compound / "pose_analysis"
    if cluster_rows(direct):
        return [(compound.name, direct)]
    analyses = []
    for site in sorted(
        compound.glob("site_*"),
        key=lambda path: int(path.name.split("_", 1)[1])
        if path.name.split("_", 1)[1].isdigit() else 10**9,
    ):
        analysis = site / "pose_analysis"
        if cluster_rows(analysis):
            analyses.append((f"{compound.name}_{site.name}", analysis))
    return analyses


def screening_cluster_figure(analysis, rows, asset_id, output, pymol, *, retained_report=None):
    """Use the same plot and 3D overlay for new reports and re-exports."""
    panel_a = output / f"{asset_id}_panel_A_clusters.png"
    if not plot_clusters(analysis, panel_a):
        raise ValueError(f"Current docking plot could not be generated for {asset_id}.")
    receptor = analysis / "receptor.pdb"
    panel_b = output / f"{asset_id}_panel_B_representatives.png"
    if retained_report and not receptor.is_file():
        raise ValueError(f"Retained 3D cluster representatives are missing for {asset_id}.")
    ligands = materialize_cluster_representatives(analysis, rows, output, asset_id)
    options = {"retained": retained_report / panel_b.name} if retained_report else {}
    if not render_overlay(receptor, ligands, RANK_COLORS, panel_b,
                          panel_b.with_suffix(".pse"), pymol, **options):
        raise ValueError(f"Current 3D cluster representatives could not be generated for {asset_id}.")
    combined = output / f"{asset_id}_panels_AB.png"
    combine_docking_cluster_panels(panel_a, panel_b, combined)
    return panel_a, panel_b, combined


def refresh_docking_report_figures(study, output, pymol=None):
    """Update older layouts without recomputing docking or PLIP contacts."""
    output.mkdir(parents=True, exist_ok=True)
    report = study / "report"
    pymol = pymol or pymol_executable("pymol")
    required_pairs = required_docking_pairs(study)
    for compound in sorted((study / "compounds").glob("*")):
        for asset_id, analysis in compound_cluster_analyses(compound):
            screening_cluster_figure(analysis, cluster_rows(analysis), asset_id, output,
                                     pymol, retained_report=report)
            manifest_name = f'{asset_id}_paired_interactions.json'
            manifest = read_json(report / manifest_name)
            saved = {int(pair['cluster_id']): pair for pair in manifest.get('pairs', [])}
            pairs = []
            for pair in docking_pair_specs(analysis, required_pairs, saved):
                previous = saved.get(pair['cluster_id'], {})
                if previous.get('color') == pair['color']:
                    pair.update(scene=previous.get('scene'), diagram=previous.get('diagram'))
                pairs.append(refresh_docking_pair(analysis, pair, output / asset_id, pymol))
            if pairs:
                (output / manifest_name).write_text(json.dumps({
                    'schema': 'docking-universal-paired-interactions-v1', 'pairs': pairs,
                }))



def render_paired_contact_views(pml, ligand, reference, diagram, scene, color, pymol, *,
                                ligand_id=None, log_directory=None):
    """Render both views with the same approved contact palette and ligand identity."""
    if not (pymol and reference.is_file() and ligand.is_file() and pml.is_file()):
        raise ValueError(f"Current paired render requires the retained scene and ligand coordinates: {pml}")
    load_lines = [line[5:].rsplit(', typed_ligand', 1)[0].strip().strip('"')
                  for line in pml.read_text().splitlines()
                  if line.startswith('load ') and line.endswith(', typed_ligand')]
    if len(load_lines) != 1 or not same_retained_pose(Path(load_lines[0]), ligand):
        raise ValueError(f"Retained scene does not identify the matching ligand: {pml}")
    if not render_poseedit_plip2d(pml.parent, ligand, diagram, ligand_id=ligand_id,
                                alignment_reference=reference, log_directory=log_directory):
        raise ValueError(f"Current 2D interaction rendering failed for {pml.parent}")
    command = [sys.executable, str(Path(__file__).with_name('docking-universal-render3d.py')),
               str(pml), '--out', str(scene), '--contact-residue-labels',
               '--ligand-color', color, '--pymol', str(pymol)]
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode or paired_report_diagram_crop(scene, diagram) is None:
        raise ValueError(f"Current shared-legend rendering failed for {pml}: {result.stderr.strip()}")


def docking_pair_paths(analysis, cluster_id):
    from rdkit import Chem

    cluster = analysis / f"cluster_{int(cluster_id):03d}"
    ligand = cluster / 'representative.sdf'
    molecule = read_molecule(ligand)
    if molecule is None:
        raise ValueError(f"Retained representative cannot be read for 2D alignment: {ligand}")
    identity = Chem.MolToSmiles(Chem.RemoveHs(molecule), isomericSmiles=True)
    # The displayed representatives can belong to different chemical states.
    # Align each to the highest-ranked displayed pose of the same chemistry.
    for row in cluster_rows(analysis)[:3]:
        reference = analysis / f"cluster_{int(row['cluster_id']):03d}" / 'representative.sdf'
        if reference == ligand:
            break
        reference_molecule = read_molecule(reference)
        if (reference_molecule is not None
                and Chem.MolToSmiles(Chem.RemoveHs(reference_molecule), isomericSmiles=True) == identity):
            return cluster, reference
    return cluster, ligand


def required_docking_pairs(study):
    manifest = read_json(study / 'study_manifest.json')
    return int(manifest.get('representatives') or 0) if manifest.get('analysis') == 'representatives' else 0


def docking_pair_specs(analysis, required_count=0, recorded=()):
    for rank, row in enumerate(cluster_rows(analysis)[:3], 1):
        cluster_id = int(row['cluster_id'])
        cluster = analysis / f'cluster_{cluster_id:03d}'
        if (cluster / 'interactions' / 'report.xml').is_file():
            yield {'cluster_id': cluster_id, 'energy_rank': rank,
                   'score': row.get('best_energy_kcal_per_mol'), 'color': TOP_COLORS[rank - 1]}
        elif rank <= required_count or cluster_id in recorded:
            raise ValueError(f"Retained PLIP evidence is missing for {cluster}.")


def refresh_docking_pair(analysis, pair, output, pymol):
    diagram = Path(pair['diagram']) if pair.get('diagram') else None
    if (pair.get('scene') and diagram and paired_report_diagram_crop(pair['scene'], diagram) is not None
            and read_json(diagram.with_suffix('.manifest.json')).get('ligand_carbon_color') is None):
        return pair
    cluster, reference = docking_pair_paths(analysis, pair['cluster_id'])
    scratch = output / cluster.name
    scratch.mkdir(parents=True, exist_ok=True)
    diagram, scene = scratch / 'diagram.png', scratch / 'scene.png'
    render_paired_contact_views(
        cluster / 'interactions' / 'complex_plip_all_in_one.pml',
        cluster / 'representative.sdf', reference, diagram, scene, pair['color'],
        pymol, log_directory=scratch,
    )
    return {**pair, 'scene': str(scene), 'diagram': str(diagram)}


def build_compound_figures(study, pymol):
    """Build cluster and interaction figures independently for each compound."""
    outputs = []
    report = study / "report"
    report.mkdir(parents=True, exist_ok=True)
    required_pairs = required_docking_pairs(study)
    for compound in sorted((study / "compounds").glob("*")):
        for asset_id, analysis in compound_cluster_analyses(compound):
            rows = cluster_rows(analysis)
            selected = rows[:3]
            panels = screening_cluster_figure(analysis, selected, asset_id, report, pymol)
            outputs.extend(str(path) for path in panels if path.is_file())
            snapshots = report / f"{asset_id}_top3_3d_snapshots.png"
            if combine_cluster_snapshots(analysis, selected, snapshots):
                outputs.append(str(snapshots))
            paired = []
            for pair in docking_pair_specs(analysis, required_pairs):
                cluster_id = pair['cluster_id']
                cluster, reference = docking_pair_paths(analysis, cluster_id)
                interactions = cluster / 'interactions'
                diagram = interactions / "representative_plip2d.png"
                rendered = report / f'{asset_id}_paired_cluster_{cluster_id:03d}_3d.png'
                render_paired_contact_views(
                    interactions / 'complex_plip_all_in_one.pml', cluster / 'representative.sdf',
                    reference, diagram, rendered, pair['color'], pymol,
                )
                paired.append({**pair, 'scene': str(rendered), 'diagram': str(diagram)})
                outputs.extend((str(diagram), str(rendered)))
            receipt = report / f'{asset_id}_paired_interactions.json'
            if paired:
                included = {item['cluster_id'] for item in paired}
                missing = [int(row['cluster_id']) for row in selected if int(row['cluster_id']) not in included]
                receipt.write_text(json.dumps({'schema': 'docking-universal-paired-interactions-v1',
                                               'pairs': paired, 'missing_clusters': missing}, indent=2) + '\n')
                outputs.append(str(receipt))
            else:
                receipt.unlink(missing_ok=True)
    return outputs


def main():
    """Generate every applicable report figure from a completed study folder."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path)
    parser.add_argument("--control", type=Path)
    parser.add_argument("--pymol", default="pymol")
    parser.add_argument("--refresh-docking-figures", type=Path, metavar="OUTPUT_DIRECTORY")
    parser.add_argument("--include-control-pairs", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    study = args.study.expanduser().resolve()
    study_summary = read_json(study / "report" / "study_summary.json")
    related_record = (study_summary.get("related_site_control") or {}).get("record")
    related_control = Path(related_record).parent / "control" / "control" if related_record else None
    if related_control and not related_control.is_dir():
        related_control = None
    is_screening = (study / 'compounds').is_dir()
    pymol = pymol_executable(args.pymol)
    if args.refresh_docking_figures is not None:
        refresh_docking_report_figures(study, args.refresh_docking_figures, pymol)
        if is_screening:
            render_locked_screening_regions(study_summary, args.refresh_docking_figures / 'screening_docking_regions.png', pymol)
        retained_control = related_control or args.control
        if (cavity_artifacts(study)[0] or study_summary.get("report_purpose") == "pocket-review"
                or (study / "report" / "cavity_panels_AB.png").is_file()):
            build_cavity_figures(study, pymol, output=args.refresh_docking_figures)
        if retained_control and (args.include_control_pairs or not is_screening):
            refresh_control_landscape(retained_control, args.refresh_docking_figures, pymol)
            if is_screening:
                render_distinct_control_regions(study_summary, retained_control, args.refresh_docking_figures, pymol)
        if retained_control:
            build_control_paired_views(retained_control, pymol,
                                       output=args.refresh_docking_figures,
                                       include_all=args.include_control_pairs or not is_screening,
                                       include_energy_comparison=not is_screening)
        return 0
    workflow_is_exploratory = (
        study_summary.get("workflow") == "exploratory"
        or study_summary.get("study_status") == "EXPLORATORY_NO_CONTROL"
    )
    control = args.control.expanduser().resolve() if args.control and not workflow_is_exploratory else (None if workflow_is_exploratory else discover_control(study))
    plip = plip_executable()
    outputs = build_compound_figures(study, pymol)
    if is_screening:
        box_figure = study / 'report' / 'screening_docking_regions.png'
        if render_locked_screening_regions(study_summary, box_figure, pymol):
            outputs.append(str(box_figure))
    if not control or cavity_artifacts(study)[0]:
        outputs.extend(build_cavity_figures(study, pymol))
    if is_screening:
        retained_control = related_control or control
        if retained_control:
            if args.include_control_pairs:
                refresh_control_landscape(retained_control, study / 'report', pymol)
                outputs.extend(render_distinct_control_regions(study_summary, retained_control, study / 'report', pymol))
            outputs.extend(build_control_paired_views(retained_control, pymol, output=study / 'report',
                                                      include_all=args.include_control_pairs,
                                                      include_energy_comparison=False))
    else:
        if related_control and related_control != control:
            refresh_control_landscape(related_control, study / 'report', pymol)
            outputs.extend(build_control_paired_views(related_control, pymol, output=study / 'report',
                                                      include_all=True))
        protocol = choose_protocol(control) if control else None
        if control and protocol:
            outputs.extend(build_control_figures(control, protocol, pymol, plip))
    interaction_manifests = [
        read_json(path) for path in study.glob(
            "compounds/*/pose_analysis/cluster_*/interactions/representative_plip2d.manifest.json"
        )
    ]
    renderer_policies = sorted({
        item["renderer_policy"] for item in interaction_manifests
        if item.get("renderer_policy") == "approved-poseedit-local-v1"
    })
    manifest = {
        "schema_name": "docking-universal-report-figures", "schema_version": 2,
        "study": str(study), "control": str(control) if control else None,
        "pymol": str(pymol) if pymol else None,
        "plip": str(plip) if plip else None,
        "interaction_diagram_renderer": (
            renderer_policies[0] if len(renderer_policies) == 1 else renderer_policies
        ) if renderer_policies else None,
        "outputs": outputs,
    }
    report = study / "report"
    report.mkdir(parents=True, exist_ok=True)
    (report / "report_figure_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Report figures: {len(outputs)} artifacts")


if __name__ == "__main__":
    main()
