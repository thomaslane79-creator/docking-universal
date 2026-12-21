#!/usr/bin/env python3
"""Generate the polished Docking Universal PDF from completed run artifacts."""
import argparse, csv, hashlib, json, re, subprocess, sys
from importlib import metadata
from pathlib import Path
from html import escape
from contextlib import ExitStack
from tempfile import TemporaryDirectory

from docking_universal_bundle import (CONTROL_VALIDATED, LIGAND_GUIDED_EXPLORATORY,
                                      SITE_GUIDED_EXPLORATORY,
                                      build_receptor_modification_warning, protocol_type)
from docking_universal.pose_visuals import RANK_COLOR_HEX, approved_interaction_diagram
from docking_universal import affinity_reference, score_guidance
from docking_universal.reporting import (engine_display_name, scoring_function_label,
    engine_parameter_rows, protocol_summary_rows, compound_overview_rows)
from docking_universal.pocket_metadata import (
    ligand_only_display_label, region_display_label, region_display_labels, region_prediction,
    region_pocket_number, POCKET_COLORS,
)
from docking_universal.figure_theme import Common, Layout, Plot
from docking_universal.figure_drawing import add_report_figure_styles, flatten_image, gap as figure_gap
from docking_universal.report_figure_style import (
    CONTROL_CLUSTER_STYLE, DOCKING_REGION_STYLE, POCKET_OVERVIEW_STYLE, SCREENING_CLUSTER_STYLE,
    checked_cluster_figure, read_figure_style,
)

from docking_universal.report_figure_layout import (
    combine_paired_interaction, paired_contact_figure_note, paired_plip_contact_kinds,
    keep_report_headings, recompose_pocket_overview, retained_control_pair,
)

def selected_box_legend(protocol):
    """Describe colors only when retained metadata establishes their meaning."""
    regions = protocol.get('docking_regions') or []
    no_detector = (protocol.get('pocket_detection') or {}).get('engine') == 'none'
    names = Plot.pocket_names
    labels = region_display_labels(regions)
    entries = []
    for index, region in enumerate(regions, 1):
        label = labels.get(str(region.get('box_label')), region_display_label(region))
        number = region_pocket_number(region)
        if number is not None:
            color_index = (number - 1) % len(POCKET_COLORS)
        elif no_detector:
            color_index = (index - 1) % len(POCKET_COLORS)
        else:
            # Older mixed-site figures used orange for a ligand-only box.
            entries.append(('orange', Plot.mixed_site, label))
            continue
        entries.append((names[color_index] if color_index < len(names) else f'pocket {number or index} color', POCKET_COLORS[color_index], label))
    return entries

def first(root, patterns):
    for pattern in patterns:
        hits = sorted(root.glob(pattern))
        if hits:
            return hits[0]
    return None

def read_json(path, default=None):
    try:
        return json.loads(path.read_text()) if path else (default or {})
    except (OSError, ValueError, TypeError):
        return default or {}


def report_version_label(software, version):
    """Keep release dates out of visible version labels; retain raw provenance."""
    value = str(version)
    if software == "QuickVina-W":
        value = re.sub(r"\s+\(\d{1,2} [A-Za-z]{3}, \d{4}\)", "", value)
    return value


def control_cluster_table_rows(clusters):
    """List both independent minima for every retained control cluster."""
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph

    label_style = ParagraphStyle("ControlClusterCell", fontSize=8, leading=10)
    rows = [["Cluster", "Lowest energy", "Lowest RMSD"]]
    for row in clusters:
        rank = int(row.get("energy_rank") or 0)
        color = RANK_COLOR_HEX[rank - 1] if 1 <= rank <= 3 else "#4b5563"
        label = Paragraph(f'<font color="{color}">Cluster {escape(str(row["cluster_id"]))}</font>', label_style)
        rows.append([label, f"{float(row['best_energy_kcal_per_mol']):.2f} kcal/mol",
                     f"{float(row['rmsd_angstrom']):.2f} Å"])
    return rows


def control_diagrams_share_cluster(clusters, measured):
    """Group the two minima only when the global closest pose is accounted for."""
    if not clusters or measured.get('lowest_rmsd_angstrom') is None:
        return False
    try:
        top = min(clusters, key=lambda row: float(row['best_energy_kcal_per_mol']))
        best = min(clusters, key=lambda row: float(row['rmsd_angstrom']))
        return (abs(float(best['rmsd_angstrom']) - float(measured['lowest_rmsd_angstrom'])) < .001
                and str(top.get('cluster_id')) == str(best.get('cluster_id')))
    except (KeyError, TypeError, ValueError):
        return False


def report_target_identity(study, summary, protocol, protocol_path, receptor_source):
    """Prefer a portable snapshot; otherwise read only this target's input."""
    from docking_universal.services.protein_identity import read_protein_identity
    retained_identity = {}
    for record in (protocol, summary):
        identity = record.get("target_identity") or {}
        if any(protein.get("name") for protein in identity.get("proteins") or []):
            return identity
        if identity.get("structure_title") and not retained_identity:
            retained_identity = identity
    coordinate = protocol.get("coordinate_source") or {}
    evidence = coordinate.get("evidence") or {}
    candidates = []
    if coordinate.get("structure"):
        path = Path(coordinate["structure"])
        if not path.is_absolute() and protocol_path:
            path = protocol_path.parent / path
        # Never read a changed coordinate source as if it were the retained one.
        expected = coordinate.get("structure_sha256")
        if path.is_file() and (not expected or sha256(path) == expected):
            candidates.append(path)
    if not candidates and not coordinate:
        source_input = summary.get("target_source") or summary.get("experimental_complex")
        if source_input:
            source_path = Path(source_input)
            candidates.append(source_path if source_path.is_absolute() else study / source_path)
        if receptor_source:
            receptor = Path(receptor_source)
            source = receptor.parent.parent / "source" / "structure.cif"
            if receptor.parent.name == "receptor":
                candidates.append(source)
            candidates.append(receptor.with_suffix(".pdb") if receptor.suffix == ".pdbqt" else receptor)
        # receptor_source already identifies the chosen input. Do not scan for
        # another protein or borrow identity from related-structure evidence.
    for path in candidates:
        identity = read_protein_identity(path, evidence=evidence)
        if any(protein.get("name") for protein in identity.get("proteins") or []):
            return identity
        if identity.get("structure_title") and not retained_identity:
            retained_identity = identity
    return retained_identity or read_protein_identity(evidence=evidence)

def experimental_ligand_label(pair, protocol, protocol_path, control_ligand=None):
    """Name the depicted ligand from its retained component metadata."""
    diagram = Path(pair['diagram'])
    diagram_metadata = read_json(Path(pair.get('diagram_manifest') or diagram.with_suffix('.manifest.json')))
    ligand = diagram_metadata.get('ligand')
    ligand_metadata = read_json(Path(ligand).with_suffix('.manifest.json')) if ligand else {}
    code = str(ligand_metadata.get('ligand_id') or control_ligand or '').split(':', 1)[0].strip().upper()
    if code == 'UNL' or not re.fullmatch(r'[A-Z0-9]{1,5}', code):
        return ''
    ccd = ligand_metadata.get('ccd') or {}
    name = str(ccd.get('name') or '').strip() if str(ccd.get('id') or '').upper() == code else ''
    coordinate = protocol.get('coordinate_source') or {}
    source = coordinate.get('structure')
    if not name and source:
        source = Path(source)
        if not source.is_absolute() and protocol_path:
            source = protocol_path.parent / source
        expected = coordinate.get('structure_sha256')
        if source.suffix.lower() in {'.cif', '.mmcif'} and source.is_file() and expected:
            try:
                if sha256(source) == expected:
                    import gemmi
                    block = gemmi.cif.read_file(str(source)).sole_block()
                    name = next((gemmi.cif.as_string(row[1]) for row in block.find('_chem_comp.', ['id', 'name'])
                                 if gemmi.cif.as_string(row[0]).upper() == code), '')
            except (ImportError, OSError, ValueError, RuntimeError):
                pass
    if len(name) > 4 and name.isalpha() and name.isupper():
        name = name.capitalize()
    return f'{name} ({code})' if name and name.upper() != code else code


def control_landscape_description(panel, experimental_label):
    """Describe actual retained plot scope, including older cluster-only assets."""
    audit = read_json(Path(panel).with_suffix(".json")) if panel else {}
    if str(audit.get("point_size", "")).startswith("30 + 160 * log16("):
        count = audit["plotted_count"]
        cutoff = audit.get("cluster_rmsd_angstrom")
        method = f" at a {cutoff:g} Å clustering cutoff" if isinstance(cutoff, (int, float)) else ""
        return (f"{count} control clusters{method}. Experimental {experimental_label} RMSD is calculated "
                "in the receptor frame using symmetry-aware heavy-atom matching.")
    if audit.get("plot_scope") in {"all_retained_control_clusters_independent_minima",
                                   "top20_control_clusters_independent_minima",
                                   "top20_control_clusters_plus_global_lowest_rmsd_pose"}:
        count = audit.get("plotted_count", "all evaluable")
        cutoff = audit.get("cluster_rmsd_angstrom")
        method = f" at a {cutoff:g} Å clustering cutoff" if isinstance(cutoff, (int, float)) else ""
        exclusions = audit.get("excluded", [])
        warning = " Clusters with unevaluable members were excluded; reasons are retained in the figure audit." if exclusions else ""
        limited = audit.get("plot_scope") == "top20_control_clusters_independent_minima"
        selection = (" Display is limited to the top 20 clusters by lowest energy; all evaluable clusters "
                     "are retained in the CSV with their display status."
                     if limited else " No top-cluster, energy or RMSD display cutoff is applied.")
        if audit.get("plot_scope") == "top20_control_clusters_plus_global_lowest_rmsd_pose":
            selection = (" Display includes the top 20 clusters by lowest energy plus the globally "
                         "lowest-RMSD evaluable pose at its own binding energy, even if its cluster is not displayed; all evaluable clusters "
                         "are retained in the CSV with their display status.")
        if audit.get("highlight_style") == "energy_rank_colors":
            markers = ("Circle size reflects the number of docked poses in the cluster, not distinct compounds. "
                       "Red, blue, and gold identify the three lowest-energy clusters in order; "
                       "other displayed clusters are gray. Color does not rank experimental RMSD.")
            if audit.get("lowest_rmsd_highlight"):
                markers += (" The green circle is one actual globally lowest-RMSD evaluable pose, not a cluster "
                            "summary. Its coordinates are that pose's own energy and experimental RMSD; its size represents one pose. "
                            "Its fill follows its cluster's top-three energy color, otherwise gray.")
        else:
            # Previously retained images still contain the old shape markers.
            markers = ("Point size reflects cluster population. The red diamond marks the lowest-energy cluster "
                       "and the blue star the lowest-RMSD displayed cluster, not necessarily among all clusters.")
        return (f"{count} control pose clusters{method}. Each cluster point gives the lowest energy and lowest "
                f"experimental {experimental_label} RMSD within that cluster, independently. These minima "
                "may belong to different poses; the point is a cluster summary, not necessarily one pose. "
                "RMSD is symmetry-aware heavy-atom distance in the receptor frame without fitting. "
                + markers + selection + warning)
    if audit.get("plot_scope") == "all_retained_control_poses":
        count = audit.get("plotted_count", "all evaluable")
        excluded = len(audit.get("excluded", []))
        warning = f" {excluded} unevaluable records were excluded; reasons are retained in the figure audit." if excluded else ""
        return (f"Docking score versus symmetry-aware, no-fit heavy-atom RMSD to experimental {experimental_label} "
                f"for {count} retained poses in the receptor coordinate frame. Every gray point is one pose, "
                "not a cluster representative. The red diamond marks the lowest score and the blue star "
                "the closest-to-crystal pose, independently; neither score nor RMSD filtering is applied." + warning)
    return (f"Control-cluster docking score versus symmetry-aware, no-fit heavy-atom RMSD to experimental {experimental_label} "
            "in the receptor coordinate frame. This legacy figure shows lowest-energy representatives "
            "of the top 20 clusters. Each plotted RMSD belongs to that energy representative, not "
            "necessarily the cluster's minimum RMSD; closer-to-crystal poses can occur within the same cluster.")

def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()

def control_ab_description(report, experimental_label):
    description = control_landscape_description(report / "control_panel_A_cluster.png", experimental_label)
    return ("(A) " + description + " (B) Lowest-energy pose from each highlighted cluster and the experimental ligand (magenta).")


def control_overlay_description(panel):
    audit = read_json(Path(panel).with_suffix(".manifest.json")) if panel else {}
    if audit.get("poses"):
        if audit.get("selection", "").startswith("one lowest-energy representative"):
            return ("The experimental ligand and the lowest-energy pose from each highlighted cluster "
                    "are shown with receptor residues within 5 Å.")
        return ("Experimental ligand (magenta), the three lowest-energy cluster representatives "
                "(red, blue, gold), and the actual globally lowest-RMSD pose, superimposed "
                "in the receptor frame. The closest pose keeps its cluster's top-three energy color, "
                "otherwise green. A pose serving both roles is shown once. "
                "Receptor residues within 5 A of the displayed ligands are gray.")
    return ("Experimental ligand (magenta), lowest-energy pose (red), and lowest-RMSD pose (blue) "
            "superimposed in the receptor frame; receptor residues within 5 A of the displayed ligands are gray.")

def package_version():
    script_dir = Path(__file__).resolve().parent
    for version_file in (script_dir / "VERSION", script_dir.parent / "VERSION"):
        try:
            return version_file.read_text().strip()
        except OSError:
            pass
    return "unknown"

def read_key_value_tsv(path):
    data = {}
    if not path:
        return data
    try:
        with path.open(newline="") as handle:
            for row in csv.reader(handle, delimiter="\t"):
                if len(row) >= 2:
                    data[row[0]] = row[1]
    except OSError:
        pass
    return data

def read_tsv_rows(path):
    try:
        with path.open(newline="") as handle:
            return list(csv.DictReader(handle, delimiter="\t"))
    except (OSError, TypeError):
        return []

def read_fpocket_descriptors(cavity_dir):
    """Parse retained fpocket descriptors without recomputing pocket rankings."""
    import re
    info = first(cavity_dir, ["**/*_info.txt"])
    if not info:
        return {}
    records, pocket = {}, None
    for line in info.read_text(errors="replace").splitlines():
        match = re.match(r"\s*Pocket\s+(\d+)\s*:", line)
        if match:
            pocket = f"pocket{match.group(1)}_atm.pdb"
            records[pocket] = {}
            continue
        if not pocket or ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        normalized = {"Druggability Score": "druggability_score", "Volume": "volume_angstrom3"}.get(key)
        if normalized:
            try:
                records[pocket][normalized] = float(value)
            except ValueError:
                pass
    return records

def read_box_dimensions(config_path):
    values = {}
    try:
        for line in config_path.read_text(errors="replace").splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() in {"size_x", "size_y", "size_z"}:
                try:
                    values[key.strip()] = float(value.strip())
                except ValueError:
                    continue
    except OSError:
        return None
    dimensions = [values.get(key) for key in ("size_x", "size_y", "size_z")]
    if any(value is None for value in dimensions):
        return None
    return dimensions

def read_box_center(config_path):
    values = {}
    try:
        for line in config_path.read_text(errors="replace").splitlines():
            key, separator, value = line.partition("=")
            if separator and key.strip() in {"center_x", "center_y", "center_z"}:
                values[key.strip()] = float(value.strip())
    except OSError:
        return None
    center = [values.get(key) for key in ("center_x", "center_y", "center_z")]
    return None if any(value is None for value in center) else center

def display_compound_name(name, source=None):
    import re
    value = str(name or "").strip()
    value = re.sub(r"(?i)\s+pubchem(?:\s+\d+)?$", "", value).strip()
    if value and not value.isdigit():
        return value
    stem = Path(str(source or "")).stem
    descriptive = re.sub(r"(?i)_pubchem(?:_?\d+)?$", "", stem).replace("_", " ").strip()
    return descriptive.title() if descriptive and not descriptive.isdigit() else (value or "Ligand")

def report_compound_name(study, compound, inventory_row):
    cid = str(compound.get('compound_id') or '')
    from docking_universal.services.compound_identity import retained_compound_name
    retained = retained_compound_name(study, cid)
    explicit = compound.get('user_display_name') or inventory_row.get('user_display_name')
    if retained != cid:
        return retained
    if explicit:
        return str(explicit).strip()
    return display_compound_name(compound.get('compound_name') or inventory_row.get('compound_name') or cid,
                                 inventory_row.get('source'))

def compound_result_records(study, compounds, ligand_names):
    """Read the retained cluster result independently for every ligand."""
    records = []
    for index, compound in enumerate(compounds):
        cid = str(compound.get("compound_id", ""))
        name = (
            ligand_names[index]
            if index < len(ligand_names)
            else display_compound_name(compound.get("compound_name"), cid)
        )
        compound_root = study / "compounds" / cid
        direct = compound_root / "pose_analysis"
        analysis_sites = [(None, direct)] if (direct / "cluster_summary.csv").is_file() else []
        if not analysis_sites:
            analysis_sites = [
                (site.name, site / "pose_analysis")
                for site in sorted(
                    compound_root.glob("site_*"),
                    key=lambda path: int(path.name.split("_", 1)[1])
                    if path.name.split("_", 1)[1].isdigit() else 10**9,
                )
                if (site / "pose_analysis" / "cluster_summary.csv").is_file()
            ]
        site_records = []
        for site_name, analysis in analysis_sites:
            try:
                with (analysis / "cluster_summary.csv").open(newline="") as handle:
                    clusters = list(csv.DictReader(handle))
            except OSError:
                clusters = []
            clusters.sort(key=lambda row: int(row.get("energy_rank", 999999) or 999999))
            leading = clusters[0] if clusters else {}
            site_records.append({
                "site": site_name,
                "analysis": analysis,
                "asset_id": cid if site_name is None else f"{cid}_{site_name}",
                "best_energy_kcal_per_mol": str(leading.get("best_energy_kcal_per_mol", "Unavailable") or "Unavailable"),
                "top_cluster": str(leading.get("cluster_id", "Unavailable") or "Unavailable"),
                "top_cluster_population": str(leading.get("pose_count", "Unavailable") or "Unavailable"),
                "top_cluster_seed_support": str(leading.get("seed_support", "Unavailable") or "Unavailable"),
                "top_cluster_conformer_support": str(leading.get("conformer_support", "Unavailable") or "Unavailable"),
                "cluster_count": len(clusters),
            })
        available = [
            item for item in site_records
            if item["best_energy_kcal_per_mol"] != "Unavailable"
        ]
        leading_site = min(available, key=lambda item: float(item["best_energy_kcal_per_mol"])) if available else {}
        records.append({
            "compound_id": cid,
            "name": name,
            "status": str(compound.get("status", "Unavailable") or "Unavailable"),
            "best_energy_kcal_per_mol": leading_site.get("best_energy_kcal_per_mol", "Unavailable"),
            "top_cluster": leading_site.get("top_cluster", "Unavailable"),
            "top_cluster_population": leading_site.get("top_cluster_population", "Unavailable"),
            "top_cluster_seed_support": leading_site.get("top_cluster_seed_support", "Unavailable"),
            "top_cluster_conformer_support": leading_site.get("top_cluster_conformer_support", "Unavailable"),
            "cluster_count": sum(item["cluster_count"] for item in site_records),
            "docking_site_count": len(site_records),
            "best_site": leading_site.get("site"),
            "sites": site_records,
            "selected_representatives": str(
                compound.get("selected_representatives", "Unavailable") or "Unavailable"
            ),
        })
    return records

def single_compound_summary_rows(result, engine=None):
    """Use one result-summary format in standalone and multi-ligand reports."""
    best_score = result["best_energy_kcal_per_mol"]
    rows = [
        ["Summary of docking results", "Recorded result"],
        ["Ligand docked", result["name"]],
        ["Completion status", result["status"]],
    ]
    if result.get("docking_site_label"):
        rows.append(["Docking site", result["docking_site_label"]])
    else:
        rows.append(["Docking sites evaluated", result.get("docking_site_count", 1)])
    rows += [
        ["Best retained docking score", f"{best_score} kcal/mol" if best_score != "Unavailable" else best_score],
        ["Scoring function", scoring_function_label(engine)],
        ["Lowest-energy cluster", result["top_cluster"]],
        ["Poses in that cluster", result["top_cluster_population"]],
        ["Distinct pose clusters", result["cluster_count"] or "Unavailable"],
    ]
    return rows

def safe_filename_component(value, fallback):
    import re
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value).strip()).strip("._-")
    return cleaned or fallback

def descriptive_report_name(target_name, ligand_names, summary):
    import re
    target = safe_filename_component(target_name, "protein")
    target = re.sub(r"(?i)(?:_receptor|_prepared|_protein)+$", "", target) or "protein"
    names = [safe_filename_component(name, "ligand") for name in ligand_names]
    if len(names) <= 3 and names:
        subject = "_".join(names)
    elif names:
        subject = f"{len(names)}-ligands"
    else:
        subject = "cavity"
    created = str(summary.get("created_utc", ""))[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", created):
        from datetime import datetime
        created = datetime.now().strftime("%Y-%m-%d")
    workflow = summary.get("workflow", "")
    kind = "control_report" if workflow == "control" else "cavity_report" if not names else "docking_report"
    return f"{target}_{subject}_{created}_{kind}.pdf"

def discover_cavity_record(study):
    """Recover selected-cavity and docking-box evidence from retained files."""
    summary = read_json(study / "report" / "study_summary.json")
    review_only = summary.get('report_purpose') == 'pocket-review'
    regions = summary.get('selected_docking_regions') or []
    region = regions[0] if regions and not review_only else {}
    locked_box = region.get('box') or summary.get('configured_locked_inputs', {}).get('box')
    selection = first(study, [
        "preparation/*_receptor_prep/cavity/pocket_selection_diagnostics.tsv",
        "**/cavity/pocket_selection_diagnostics.tsv",
    ])
    # Exploratory docking can use a receptor-preparation directory selected
    # outside the study directory.  The locked box path is the authoritative
    # link to its corresponding fpocket diagnostics.
    if not selection:
        box = Path(str(locked_box or "")).expanduser()
        if not box.is_absolute():
            box = study / box
        candidate = box.parent / "pocket_selection_diagnostics.tsv"
        if candidate.is_file():
            selection = candidate
    if not selection:
        return None
    manifest = read_key_value_tsv(first(study, [
        "compounds/*/seed_*/docking/run_manifest.tsv", "**/docking/run_manifest.tsv",
    ]))
    config = Path(manifest.get("config", "")).name
    if not config and locked_box and not review_only:
        config = Path(locked_box).name
    if not config:
        preparation_config = first(selection.parent, ["*_pocket*.conf"])
        config = preparation_config.name if preparation_config else ""
    import re
    rows = read_tsv_rows(selection)
    # `target_pocket1.conf` is the first generated output box, not necessarily
    # fpocket's source identifier (for example it can be made from pocket5).
    # Resolve it through the recorded selection order.
    match = re.search(r"_pocket(\d+)\.conf$", config, re.I)
    output_index = int(match.group(1)) if match else None
    selected = next((row for row in rows if int(row.get("rank_order", 0) or 0) == output_index), {})
    selected_file = selected.get("pocket_file")
    engine_key = str(selected.get("pocket_engine", "fpocket") or "fpocket").lower()
    if region and not selected:
        prediction = region.get('pocket_prediction') or {}
        detection = read_json(selection.parent / 'pocket_detection_provenance.json')
        engine_key = str(prediction.get('detector') or detection.get('engine') or engine_key).lower()
        selected = {'rank_score': 'Not retained'}
        if str(region.get('box_label', '')).startswith(('L', 'B')):
            selected = {'rank_score': 'Not applicable (ligand-defined region)',
                        'probability': 'Not applicable (ligand-defined region)'}
    engine_name = "P2Rank" if engine_key == "p2rank" else "fpocket" if engine_key == "fpocket" else engine_key
    diagnostics = selection.parent / "pocket_diagnostics.tsv"
    diagnostic_rows = read_tsv_rows(diagnostics)
    detail = next((row for row in diagnostic_rows if row.get("pocket_file") == selected_file), {})
    descriptors = read_fpocket_descriptors(selection.parent)
    config_path = selection.parent / config if config else None
    dimensions = read_box_dimensions(config_path) if config_path and config_path.is_file() else None
    center = read_box_center(config_path) if config_path and config_path.is_file() else None
    return {
        "selection": selection, "rows": rows, "selected": selected,
        "detail": detail, "descriptors": descriptors, "config": config,
        "selected_file": selected_file, "box_dimensions": dimensions, "box_center": center,
        "pocket_engine": engine_key, "pocket_engine_name": engine_name,
        "site_source": region.get("site_source"),
    }

def inherited_protocol_cavity_record(protocol, protocol_path=None):
    """Build the report view of a pocket already locked into a protocol."""
    detection = protocol.get("pocket_detection") or {}
    regions = protocol.get("docking_regions") or []
    if not detection or not regions:
        return None
    selected_region = regions[0]
    geometry = selected_region.get("geometry") or {}
    engine_key = str(detection.get("engine", "predicted-pocket") or "predicted-pocket").lower()
    engine_name = "P2Rank" if engine_key == "p2rank" else "fpocket" if engine_key == "fpocket" else engine_key
    prediction = region_prediction(selected_region, base=Path(protocol_path).parent if protocol_path else None,
                                   detector=engine_key)
    if not prediction:
        # Older portable protocols kept the exact original box/hash but did
        # not embed its score. Recover only from that verified original box.
        for candidate in protocol.get('selectable_docking_boxes') or []:
            if (candidate.get('box_sha256') and candidate.get('box_sha256') == selected_region.get('box_sha256')
                    and candidate.get('box_label') == selected_region.get('box_label')):
                prediction = region_prediction(candidate, detector=engine_key)
                if prediction: break
    selected = {'rank_score':prediction.get('score','Not retained in this protocol'),
                'probability':prediction.get('probability','Not retained in this protocol')}
    if str(selected_region.get('box_label','')).startswith(('L', 'B')):
        selected = {'rank_score':'Not applicable (ligand-defined region)',
                    'probability':'Not applicable (ligand-defined region)'}
    return {
        "selection": Path("protocol"), "rows": [],
        "selected": selected,
        "detail": {}, "descriptors": {}, "config": selected_region.get("box_name", ""),
        "selected_file": selected_region.get("box_label", "P1"),
        "box_dimensions": [geometry.get(f"size_{axis}") for axis in "xyz"],
        "box_center": [geometry.get(f"center_{axis}") for axis in "xyz"],
        "pocket_engine": engine_key, "pocket_engine_name": engine_name,
        "site_source": selected_region.get("site_source"),
    }


def pocket_prediction_rows(cavity, *, review_only=False, threshold_text="not recorded", descriptor=None):
    """No predictor means no invented prediction score or fpocket descriptors."""
    if cavity.get("pocket_engine") == "none":
        definition = "exact input-ligand site" if cavity.get("site_source") == "input_bound_ligand" else "ligand-defined docking region"
        return [["Pocket prediction", "Not requested; " + definition]]
    prefix = "Top" if review_only else "Selected"
    selected = cavity["selected"]
    rows = [[f"{prefix} {cavity['pocket_engine_name']} score",
             selected.get("rank_score", selected.get("score", "Not retained"))]]
    if cavity.get("pocket_engine") == "p2rank":
        rows.append([f"{prefix} P2Rank probability", selected.get("probability", "Not retained")])
    elif cavity.get("pocket_engine") == "fpocket":
        rows.extend([["fpocket eligibility threshold used", threshold_text],
                     [f"{prefix}-pocket druggability descriptor", (descriptor or {}).get("druggability_score", "NA")]])
    return rows


def site_control_statement(protocol):
    """A retained control is not the same as an exploratory untested site."""
    if (protocol or {}).get("control_status") not in {"approved", "failed"}:
        return None
    return (
        "Pose-recovery control passed for the tested receptor, site, engine and settings; "
        "this does not establish affinity or prospective pose accuracy."
        if protocol.get("unknown_docking_allowed") else
        "Pose-recovery control was performed but was not approved; no validated screening protocol was issued."
    )


def screening_protocol_scope(protocol, recorded_type, related_site_control, *, include_control_appendix):
    """Describe the authority of the locked screening protocol."""
    if related_site_control:
        raw_label = str(related_site_control.get('tested_box_label') or 'its tested region')
        labels = region_display_labels((protocol or {}).get('docking_regions') or [])
        tested = escape(labels.get(raw_label, ligand_only_display_label(raw_label)))
        return ('Docking used the selected exploratory protocol. The known-ligand control covers only '
                + tested + '; other selected sites or changed settings are not validated by that control.')
    kind = protocol_type(protocol or {}) or recorded_type
    if kind == CONTROL_VALIDATED:
        if include_control_appendix and protocol:
            return 'Docking used the target-matched protocol established and approved by the control reported above.'
        return 'Docking used the existing approved target-matched protocol shown above.'
    if kind in {LIGAND_GUIDED_EXPLORATORY, SITE_GUIDED_EXPLORATORY}:
        return ('Docking used the explicitly selected exploratory protocol identified above. '
                'No target-specific bound-ligand pose-recovery control was supplied, so pose-recovery '
                'performance for this target was not evaluated.')
    return ('Docking used the configured protocol shown above. No target-specific bound-ligand control '
            'was supplied, so pose-recovery performance for this target was not evaluated.')


def protocol_conformational_evidence(protocol, protocol_path):
    """Load retained rotamer/accessibility evidence from source or bundle."""
    pocket_evidence = protocol.get("pdb_pocket_evidence") or {}
    relative = (pocket_evidence.get("structural_ensemble") or {}).get("conformational_evidence")
    if not relative:
        return {}
    record = Path(str(pocket_evidence.get("record", ""))).expanduser()
    candidates = []
    if record.is_absolute():
        candidates.append(record.parent / relative)
    if protocol_path:
        base = Path(protocol_path).resolve().parent
        candidates.extend((base / relative, base / "evidence" / relative))
    return next((read_json(path) for path in candidates if path.is_file()), {})

def choose_protocol(root):
    candidates = list(root.glob("**/protocol.json")) if root else []
    if not candidates:
        return None
    def rank(path):
        record = read_json(path)
        acceptance = record.get("acceptance", {})
        return (
            1 if record.get("unknown_docking_allowed") else 0,
            1 if acceptance.get("requires_both") and acceptance.get("sampling_pass") and acceptance.get("ranking_pass") and acceptance.get("seed_requirement_pass") else 0,
            int(acceptance.get("independent_seed_count", 0) or 0),
            int(record.get("variant_count", 0) or 0),
        )
    return max(candidates, key=rank)

def protocol_lookup_filename(study, control, protocol_path, summary):
    """Return the exact human-usable protocol filename retained for this run."""
    recorded = str(summary.get("approved_protocol_file_name", "")).strip()
    if recorded:
        return Path(recorded).name
    for manifest_path in sorted(study.glob("compounds/*/screen_manifest.json")):
        manifest = read_json(manifest_path)
        recorded = str(manifest.get("protocol_source_file_name", "")).strip()
        if recorded:
            return Path(recorded).name
    if control:
        bundle_roots = [control, control.parent]
        bundles = []
        for root in bundle_roots:
            bundles.extend(path for path in root.glob("*.duprotocol") if path.is_file())
        unique = sorted({path.resolve() for path in bundles}, key=lambda path: path.stat().st_mtime)
        if len(unique) == 1:
            return unique[0].name
    return protocol_path.name if protocol_path else "not recorded by this older run"

def discover_control(study):
    """Recover the control root recorded by a separately launched screen."""
    # A standalone control study retains its protocol beneath `control/`.
    # Discover it without requiring the caller to pass the study back to itself.
    local_control = study / "control"
    if choose_protocol(local_control):
        return local_control
    if choose_protocol(study):
        return study
    for manifest_path in sorted(study.glob("compounds/*/screen_manifest.json")):
        protocol = Path(str(read_json(manifest_path).get("protocol", ""))).expanduser()
        if not protocol.is_file():
            continue
        for parent in protocol.parents:
            if parent.name == "control" or parent.name.startswith("control_"):
                return parent
    return None

def installed_version(*distribution_names):
    for name in distribution_names:
        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    return "not detected"

def poseedit_runtime_versions():
    """Report the local renderer components without contacting any service."""
    renderer_root = Path(__file__).resolve().parent / "docking_universal" / "poseedit_renderer"
    package = read_json(renderer_root / "package.json")
    playwright = str(package.get("dependencies", {}).get("playwright", "not detected"))
    node = "not detected"
    try:
        local_node = Path(sys.executable).resolve().parent / "node"
        node_command = str(local_node) if local_node.is_file() else "node"
        completed = subprocess.run(
            [node_command, "--version"], capture_output=True, text=True, timeout=5, check=False,
        )
        if completed.returncode == 0 and completed.stdout.strip():
            node = completed.stdout.strip().lstrip("v")
    except (OSError, subprocess.SubprocessError):
        pass
    return {
        "renderer": str(package.get("version", "not detected")),
        "playwright": playwright,
        "node": node,
    }


SCIENTIFIC_VERSION_LABELS = {
    "Docking Universal": "docking_universal",
    "Python": "python",
    "RDKit": "rdkit",
    "MolScrub": "molscrub",
    "Meeko": "meeko",
    "PDBFixer": "pdbfixer",
    "PDB2PQR": "pdb2pqr",
    "PROPKA": "propka",
    "CCTBX": "cctbx_base",
    "AutoDock Vina": "engine_version",
    "QuickVina-W": "engine_version",
    engine_display_name("adgpu"): "engine_version",
    "AutoDock-GPU (AD4, experimental)": "engine_version",
}

SCIENTIFIC_SOFTWARE_KEYS = {
    "Docking Universal": "docking_universal",
    "Python": "python",
    "RDKit": "rdkit",
    "MolScrub": "molscrub",
    "Meeko": "meeko",
    "PDBFixer": "pdbfixer",
    "PDB2PQR": "pdb2pqr",
    "PROPKA": "propka",
    "CCTBX": "cctbx_base",
    "fpocket": "fpocket",
    "Open Babel": "openbabel",
    "PLIP": "plip",
    "AutoDock Vina": "engine_version",
    "QuickVina-W": "engine_version",
    engine_display_name("adgpu"): "engine_version",
    "AutoDock-GPU (AD4, experimental)": "engine_version",
}


def format_pdb_ligand_pairs(members):
    """Return compact, provenance-bearing PDB/ligand labels.

    Multiple symmetry-related copies of the same ligand in one PDB entry are
    intentionally collapsed here; chain-level occurrences remain available in
    the retained machine-readable evidence.
    """
    pairs = sorted({
        (str(member.get("entry", "")).upper(), str(member.get("ligand", "")))
        for member in members
        if member.get("entry") and member.get("ligand")
    })
    return ", ".join(f"{entry}/{ligand}" for entry, ligand in pairs) or "none recorded"


def unique_pdb_ligand_source_count(members):
    """Count unique PDB/ligand sources after symmetry-copy collapsing."""
    return len({
        (str(member.get("entry", "")).upper(), str(member.get("ligand", "")))
        for member in members
        if member.get("entry") and member.get("ligand")
    })


PDB_EVIDENCE_AVAILABLE = {"completed", "available", "partial"}
DIRECT_POCKET_MATCH_NOTE = (
    "A direct match means the aligned ligand's contacts identify one predicted pocket "
    "and all of its heavy atoms fit inside that pocket's docking box."
)
PROTEIN_MATCH_NOTE = (
    "Protein match is assessed separately. Same protein identifier means the structures share a protein accession. "
    "Exact sequence match requires at least 99.9% sequence identity and 95% query coverage. "
    "A close structural homolog passes the similarity and alignment filters, has no shared accession, "
    "and falls short of the exact-sequence requirements."
)


def retained_pdb_evidence(summary, protocol, study, protocol_path):
    """Resolve the evidence attached to this run or to its approved protocol."""
    from docking_universal.services.ligand_receptor_contacts import filter_retained_evidence, receptor_contacts

    run = summary.get("pdb_pocket_evidence") or {}
    inherited = protocol.get("pdb_pocket_evidence") or {}
    if ((run.get("status") not in PDB_EVIDENCE_AVAILABLE
         or not (run.get("record") or run.get("ligand_site_groups")))
            and inherited.get("status") in PDB_EVIDENCE_AVAILABLE):
        run = inherited
    record = run.get("record")
    if not record:
        return run
    path = Path(record).expanduser()
    bases = [protocol_path.parent, study] if protocol_path else [study]
    receptor = (protocol.get("locked_inputs") or {}).get("receptor_pdb") or (
        summary.get("configured_locked_inputs") or {}).get("receptor_pdb")
    contacts = next((check for base in bases if receptor and
                     (check := receptor_contacts(base / receptor)) is not None), None)
    for base in bases:
        candidate = base / path
        try:
            content = candidate.read_bytes()
            digest = run.get("record_sha256")
            if digest and hashlib.sha256(content).hexdigest() != digest:
                continue
            retained = json.loads(content)
        except (OSError, ValueError):
            continue
        if not isinstance(retained, dict) or retained.get("schema_name") != "docking-universal-pocket-evidence":
            continue
        merged = {**retained, **run,
                "status": "partial" if retained.get("status") == "partial" else run.get("status"),
                "evidence": retained.get("evidence") or run.get("evidence") or [],
                "ligand_site_groups": run.get("ligand_site_groups") or retained.get("ligand_site_groups") or []}
        return filter_retained_evidence(merged, candidate.parent, contacts)
    return run


def pdb_structure_inventory(evidence):
    """List every retained PDB/ligand match and its documented site assignments."""
    from docking_universal.services.molecule_inspection import split_component_observations

    observations = {}
    categories = {
        "same_protein": "Same protein identifier",
        "exact_sequence_match": "Exact sequence match",
        "close_structural_homolog": "Close structural homolog",
        "identity_uncertain": "Uncertain match",
    }

    def add(member, site=None):
        entry = str(member.get('entry') or '').upper()
        ligand = str(member.get('ligand') or '').upper()
        if not entry or not ligand or member.get('source') == 'input_structure':
            return
        match = categories.get(member.get('evidence_class'), 'Match category not recorded')
        grouped, direct = observations.setdefault((entry, ligand, match), (set(), set()))
        if site:
            grouped.add(site)
        pocket = str(member.get('matched_cavity') or '')
        if pocket.isdecimal():
            direct.add(f'P{pocket}')

    for index, group in enumerate(evidence.get('ligand_site_groups') or [], 1):
        site = evidence_candidate_label(group, index)
        for member in group.get('members') or []:
            add(member, site)
    ligands, _ = split_component_observations(evidence.get('evidence') or [])
    for member in ligands:
        add(member)
    return [[entry, ligand, match,
             ', '.join(f"{site} (direct)" if site in direct else site
                       for site in sorted(grouped | direct)) or 'Unassigned']
            for (entry, ligand, match), (grouped, direct) in sorted(observations.items())]


def evidence_candidate_label(group, index):
    """Use the candidate identifier shared by the figure and evidence table."""
    pocket = (group.get('pocket_recovery') or group.get('fpocket_recovery') or {}).get('best_matching_pocket')
    if pocket:
        return f'P{pocket}'
    return (group.get('site_identity') or {}).get('canonical_label') or f"L{group.get('site_number', index)}"


def evidence_by_candidate(site_groups):
    """Combine report rows while retaining the individual source observations."""
    candidates = {}
    for index, group in enumerate(site_groups, 1):
        label = evidence_candidate_label(group, index)
        pocket = (group.get('pocket_recovery') or group.get('fpocket_recovery') or {}).get('best_matching_pocket')
        candidate = candidates.setdefault(label, {'pocket': pocket, 'members': []})
        candidate['members'].extend(group.get('members') or [])
    return candidates


def input_ligands_by_region(regions):
    """Use the deposited identities recorded for the input-bound regions."""
    deposited = {}
    for region in regions:
        if region.get('site_source') != 'input_bound_ligand':
            continue
        label = region_display_label(region)
        for ligand in (region.get('site_group') or {}).get('ligands') or []:
            name = (ligand.get('observation') or {}).get('ligand')
            if name:
                deposited.setdefault(label, set()).add(str(name))
    return deposited


def docking_box_sizing_note(region, detection):
    """Explain the retained sizing rule for an approved region."""
    if region.get('site_source') == 'input_bound_ligand':
        return 'Centered on the deposited ligand heavy atoms. Each axis starts at 26 Å and expands if required to include the ligand and its margin.'

    sizing = (detection.get('box_sizing') or {}).get(region_display_label(region)) or {}
    if sizing.get('basis') != 'p2rank_surface_atoms':
        return ''
    note = 'Centered on the P2Rank prediction and sized to cover the recorded pocket-lining atoms.'
    policy = detection.get('box_policy') or {}
    geometry = region.get('geometry') or {}
    try:
        minimum = float(policy['minimum_size_angstrom'])
        margin = float(policy['surface_atom_margin_angstrom'])
        sizes = [float(geometry[f'size_{axis}']) for axis in 'xyz']
    except (TypeError, ValueError, KeyError):
        return note
    axes = [axis for axis, size in zip('XYZ', sizes) if size > minimum + .001]
    note += f' The minimum is {minimum:g} Å per axis, with a target margin of {margin:g} Å on each side of the lining atoms.'
    if axes:
        label = ', '.join(axes)
        note += f' Only the {label} axis exceeds the minimum.' if len(axes) == 1 else f' The {label} axes exceed the minimum.'
    return note


def pocket_evidence_table_data(evidence, regions):
    """Summarize deposited input ligands and related PDB entries by region."""
    from itertools import chain

    from docking_universal.services.molecule_inspection import split_component_observations

    def entry(member):
        if member.get('source') == 'input_structure':
            return ''
        return str(member.get('entry') or '').upper()

    direct, sources = {}, {}
    deposited = input_ligands_by_region(regions)

    def record_source(label, member):
        pdb_id = entry(member)
        if pdb_id:
            ligands = sources.setdefault(label, {}).setdefault(pdb_id, set())
            if member.get('ligand'):
                ligands.add(str(member['ligand']).upper())

    candidates = evidence_by_candidate(evidence.get('ligand_site_groups') or [])
    for label, candidate in candidates.items():
        for member in candidate['members']:
            record_source(label, member)
    observations, _ = split_component_observations(evidence.get('evidence') or [])
    grouped_observations = (member for candidate in candidates.values() for member in candidate['members'])
    for member in chain(observations, grouped_observations):
        pocket = str(member.get('matched_cavity') or '')
        if pocket.isdecimal() and entry(member):
            label = f'P{pocket}'
            direct.setdefault(label, set()).add(entry(member))
            record_source(label, member)

    single_sources = {}
    for label, entries in sources.items():
        if len(entries) == 1:
            pdb_id, ligands = next(iter(entries.items()))
            single_sources[label] = f"{pdb_id} / {', '.join(sorted(ligands))}" if ligands else pdb_id

    labels = sources.keys() | deposited.keys()
    return [{
        'label': label, 'deposited': sorted(deposited.get(label, ())),
        'direct': len(direct.get(label, ())), 'entry_count': len(sources.get(label, ())),
        'single_source': single_sources.get(label),
    } for label in sorted(labels, key=lambda label: (not label.startswith('P'),
                                                     int(label[1:]) if label[1:].isdecimal() else 0, label))]


def multi_site_source_pairs(site_groups):
    """Find PDB/ligand pairs represented in more than one spatial site group."""
    sites_by_pair = {}
    for index, group in enumerate(site_groups, 1):
        site_key = evidence_candidate_label(group, index)
        for member in group.get("members", []):
            pair = (str(member.get("entry", "")).upper(), str(member.get("ligand", "")))
            if all(pair):
                sites_by_pair.setdefault(pair, set()).add(site_key)
    return {pair for pair, sites in sites_by_pair.items() if len(sites) > 1}


def format_pdb_ligand_evidence(members, disambiguate_pairs=()):
    """Group PDB/ligand sources by their explicit target-match category."""
    disambiguate_pairs = set(disambiguate_pairs)
    match_labels = {
        "same_protein": "Same protein identifier",
        "exact_sequence_match": "Exact sequence matches",
        "close_structural_homolog": "Close structural homologs",
        "identity_uncertain": "Uncertain matches",
    }
    grouped = {}
    for member in members:
        entry = str(member.get("entry", "")).upper()
        ligand = str(member.get("ligand", ""))
        if not entry or not ligand:
            continue
        label = match_labels.get(
            str(member.get("evidence_class", "")), "Match category not recorded",
        )
        source = f"{entry}/{ligand}"
        if (entry, ligand) in disambiguate_pairs:
            chain = str(member.get("ligand_chain", "?") or "?")
            residue = str(member.get("ligand_residue", "?") or "?")
            source += f" (chain {chain}, residue {residue})"
        grouped.setdefault(label, set()).add(source)
    ordered_labels = [*match_labels.values(), "Match category not recorded"]
    return "; ".join(
        f"{label}: " + ", ".join(sorted(grouped[label]))
        for label in ordered_labels if grouped.get(label)
    ) or "none recorded"


def selectable_box_inventory(summary, cavity):
    """Return every literal box label accepted by the guided selector.

    New studies retain the selector inventory directly. The filesystem fallback
    keeps reports generated from development-era study folders complete.
    """
    recorded = summary.get("selectable_docking_boxes") or []
    if recorded:
        return recorded
    if not cavity:
        return []
    box_dir = Path(cavity["selection"]).parent
    candidates = []

    def add(label, path, description):
        candidates.append({
            "box_label": label,
            "box_name": path.name,
            "box": str(path),
            "description": description,
        })

    pocket_paths = []
    for path in box_dir.glob("*_pocket*.conf"):
        match = re.search(r"_pocket(\d+)\.conf$", path.name, re.I)
        if match:
            pocket_paths.append((int(match.group(1)), path))
    for number, path in sorted(pocket_paths):
        add(f"P{number}", path, "individual predicted-pocket box")
    for path in sorted(box_dir.glob("*_consolidated_P*.conf")):
        match = re.search(r"_consolidated_(P.+)\.conf$", path.name, re.I)
        if match:
            add(match.group(1).replace("-P", "/P"), path,
                "consolidated box spanning the named overlapping predicted pockets")
    for path in sorted(box_dir.glob("*_evidence_*.conf")):
        match = re.search(r"_evidence_(.+)\.conf$", path.name, re.I)
        if not match:
            continue
        token = match.group(1)
        # Older development runs may retain a P#_E artifact. Direct cavity
        # correspondence already requires full ligand containment, so this is
        # not a distinct selectable box and must not reappear in new reports.
        if re.fullmatch(r"P\d+_E", token, re.I):
            continue
        label = re.sub(r"^P(\d+)_E$", r"P\1 expanded", token, flags=re.I)
        description = (
            "adjusted to cover deposited-ligand evidence associated with " + label.split()[0]
            if label.endswith(" expanded")
            else "ligand-defined box without a corresponding predicted pocket"
        )
        add(label, path, description)
    return candidates


def includes_selectable_box_inventory(summary):
    """Only a pre-selection review report should present the box menu."""
    return summary.get("report_purpose") == "pocket-review"


def retained_artifact_versions(study):
    """Recover historical tool versions embedded in retained result files.

    Older study manifests did not record Open Babel or PLIP explicitly, but
    their generated artifacts do: Open Babel writes its version into the PDB
    AUTHOR record and PLIP writes ``plipversion`` into report.xml.  Use these
    immutable run products instead of the environment regenerating the PDF.
    """
    found = {"openbabel": set(), "plip": set()}
    for path in sorted(study.glob("**/interactions/*.pdb")):
        try:
            header = "\n".join(path.read_text(errors="replace").splitlines()[:20])
        except OSError:
            continue
        match = re.search(r"GENERATED BY OPEN BABEL\s+([0-9][^\s]*)", header, re.IGNORECASE)
        if match:
            found["openbabel"].add(match.group(1))
    for path in sorted(study.glob("**/interactions/report.xml")):
        try:
            xml = path.read_text(errors="replace")
        except OSError:
            continue
        match = re.search(r"<plipversion>\s*([^<]+?)\s*</plipversion>", xml, re.IGNORECASE)
        if match:
            found["plip"].add(match.group(1).strip())
    recovered = {}
    for key, versions in found.items():
        if len(versions) == 1:
            recovered[key] = next(iter(versions))
        elif len(versions) > 1:
            recovered[key] = "multiple retained versions: " + ", ".join(sorted(versions))
    return recovered


def retained_scientific_versions(study, summary=None, docking_manifest=None):
    """Read software versions that belong to the scientific run.

    New studies store these values directly.  Legacy studies retain at least
    the Docking Universal and Vina versions.  A prior report comparison is a
    compatible migration source only when its new-run Docking Universal value
    agrees with the immutable study summary; this rejects stale reports made
    later in a different environment.
    """
    summary = summary or read_json(study / "report" / "study_summary.json")
    docking_manifest = docking_manifest or read_key_value_tsv(first(study, [
        "compounds/*/seed_*/docking/run_manifest.tsv", "**/docking/run_manifest.tsv",
    ]))
    retained = dict(summary.get("scientific_software", {}) or {})
    if not retained:
        previous = read_json(study / "report" / "software_versions_and_references.json")
        previous_software = {
            item.get("software"): item.get("version")
            for item in previous.get("software", [])
        }
        entries = (previous.get("control_to_new_run_version_check") or {}).get("entries", [])
        by_label = {entry.get("software"): entry.get("new_run_version") for entry in entries}
        expected_workflow = str(summary.get("docking_universal_version", "") or "")
        if expected_workflow and str(by_label.get("Docking Universal", "")) == expected_workflow:
            retained.update({
                key: by_label[label]
                for label, key in SCIENTIFIC_VERSION_LABELS.items()
                if by_label.get(label)
            })
        elif expected_workflow and str(previous_software.get("Docking Universal", "")) == expected_workflow:
            retained.update({
                key: previous_software[label]
                for label, key in SCIENTIFIC_SOFTWARE_KEYS.items()
                if previous_software.get(label)
            })
    for key, version in retained_artifact_versions(study).items():
        if str(retained.get(key, "") or "").lower() in {
            "", "unknown", "not recorded", "not detected",
        }:
            retained[key] = version
    retained["docking_universal"] = str(
        summary.get("docking_universal_version")
        or retained.get("docking_universal")
        or "not recorded"
    )
    retained["engine_version"] = str(
        docking_manifest.get("engine_version")
        or retained.get("engine_version")
        or summary.get("configured_engine_version")
        or "not recorded"
    )
    for key in (
        "python", "rdkit", "molscrub", "meeko", "pdbfixer", "pdb2pqr", "propka", "cctbx_base",
        "fpocket", "p2rank", "openbabel", "plip",
    ):
        retained[key] = str(retained.get(key) or "not recorded")
    return retained

def receptor_preparation_record(study, control=None, protocol=None):
    """Describe the receptor-conversion path from retained preparation artifacts."""
    roots = [root for root in (study, control) if root]
    # A `run` study may deliberately reuse a receptor prepared elsewhere.  Its
    # docking manifest records the PDBQT path, so follow that path back to the
    # preparation root instead of incorrectly reporting the route as unknown.
    for root in list(roots):
        manifest = first(root, ["compounds/*/seed_*/docking/run_manifest.tsv", "**/docking/run_manifest.tsv"])
        receptor_path = Path(read_key_value_tsv(manifest).get("receptor", "")).expanduser()
        if receptor_path.is_file():
            receptor_root = receptor_path.parent.parent if receptor_path.parent.name == "receptor" else receptor_path.parent
            if receptor_root not in roots:
                roots.append(receptor_root)
    def retained(patterns):
        return next((path for root in roots if (path := first(root, patterns))), None)
    audit_path = retained(["preparation/**/receptor/pdbfixer_audit.json", "**/receptor/pdbfixer_audit.json", "**/assets/pdbfixer_audit.json"])
    ccd_audit_path = retained(["preparation/**/receptor/ccd_modification_audit.json", "**/receptor/ccd_modification_audit.json", "**/assets/ccd_modification_audit.json"])
    protonation_audit_path = retained(["preparation/**/receptor/pdb2pqr_audit.json", "**/receptor/pdb2pqr_audit.json", "**/assets/pdb2pqr_audit.json"])
    protonation_log = retained(["preparation/**/receptor/pdb2pqr.log", "**/receptor/pdb2pqr.log", "**/assets/pdb2pqr.log"])
    post_fix_log = retained(["preparation/**/receptor/receptor_after_pdbfixer.log", "**/receptor/receptor_after_pdbfixer.log"])
    removal_log = retained(["preparation/**/receptor/receptor_user_approved_removal.log", "**/receptor/receptor_user_approved_removal.log", "**/assets/receptor_user_approved_removal.log"])
    removal_record = retained(["preparation/**/receptor/user_approved_component_removal.txt", "**/receptor/user_approved_component_removal.txt", "**/assets/user_approved_component_removal.txt"])
    removal_manifest = retained(["preparation/**/receptor/user_approved_component_removal.tsv", "**/receptor/user_approved_component_removal.tsv", "**/assets/user_approved_component_removal.tsv"])
    adfr_log = retained(["preparation/**/receptor/receptor_adfr_fallback.log", "**/receptor/receptor_adfr_fallback.log", "**/assets/receptor_adfr_fallback.log"])
    disulfide_log = retained(["preparation/**/receptor/receptor_disulfide_retry.log", "**/receptor/receptor_disulfide_retry.log", "**/assets/receptor_disulfide_retry.log"])
    receptor_dir = retained(["preparation/**/receptor", "**/receptor"])
    audit = read_json(audit_path)
    ccd_audit = read_json(ccd_audit_path)
    protonation_audit = read_json(protonation_audit_path)
    reduce2_audit_path = retained(["preparation/**/receptor/reduce2_audit.json", "**/receptor/reduce2_audit.json", "**/assets/reduce2_audit.json"])
    reduce2_log = retained(["preparation/**/receptor/reduce2.log", "**/receptor/reduce2.log", "**/assets/reduce2.log"])
    reduce2_audit = read_json(reduce2_audit_path)
    from docking_universal.services.receptor_model_history import normalize_preparation, recorded_backend_summary
    summary_preparation = read_json(Path(study) / 'report/study_summary.json').get('protocol_receptor_preparation') or {}
    recorded_preparation = normalize_preparation(
        (protocol or {}).get('receptor_preparation') or summary_preparation,
        ((protocol or {}).get('locked_inputs') or {}).get('receptor_sha256'))
    if not recorded_preparation.get('backend_identity'):
        identity_path = retained(['**/receptor/receptor_backend_identity.json'])
        if identity_path:
            from docking_universal.services.backend_provenance import validate_identity, digest
            identity = json.loads(identity_path.read_text())
            expected = ((protocol or {}).get('locked_inputs') or {}).get('receptor_sha256')
            if not expected:
                expected = (read_json(Path(study) / 'report/study_summary.json').get('configured_locked_inputs') or {}).get('receptor_sha256')
            outputs = [p for p in identity_path.parent.glob('*.pdbqt')
                       if digest(p) == identity.get('prepared_receptor_sha256')]
            if not outputs:
                raise ValueError('Retained backend identity has no matching prepared receptor')
            recorded_preparation['backend_identity'] = validate_identity(identity, expected or digest(outputs[0]))
    recorded_removal = bool(recorded_preparation.get("user_approved_component_removal"))
    recorded_rows = recorded_preparation.get("user_approved_removed_components") or []
    backend_audit_path = ccd_audit_path or (receptor_dir / "ccd_modification_audit.json" if receptor_dir else None)
    recorded_backend = recorded_backend_summary(backend_audit_path) if backend_audit_path else None
    if (removal_log and removal_log.stat().st_size) or recorded_removal:
        path = "user-approved removal of unmatched receptor components after safe preparation fallbacks failed"
        used = bool(audit_path)
    elif recorded_backend:
        path = recorded_backend
        used = bool(audit_path)
    elif adfr_log and adfr_log.stat().st_size:
        path = "legacy ADFRsuite fallback after Meeko rejected a linked deposited component"
        used = bool(audit_path)
    elif disulfide_log and disulfide_log.stat().st_size:
        path = "strict Meeko succeeded after a CYX disulfide-template retry"
        used = False
    elif post_fix_log and post_fix_log.stat().st_size:
        path = "conservative PDBFixer repair followed by strict Meeko"
        used = True
    elif protonation_audit_path and protonation_audit.get("status") in {"compatible", "review_required"}:
        path = "pH-aware PDB2PQR/PROPKA protonation assessment passed the heavy-atom preservation audit, followed by strict Meeko"
        used = True
    elif reduce2_audit_path and reduce2_audit.get("status") == "compatible":
        path = "CCTBX reduce2 hydrogen placement and flip optimization passed the heavy-atom preservation audit, followed by strict Meeko"
        used = True
    elif audit_path:
        path = "PDBFixer repair attempted; inspect the retained audit and preparation logs"
        used = True
    elif receptor_dir:
        path = "strict Meeko succeeded; PDBFixer was not needed"
        used = False
    else:
        path = "prepared receptor supplied; receptor preparation occurred outside this recorded run"
        used = None
    charge_warning = recorded_preparation.get('charge_warning')
    if not charge_warning and receptor_dir:
        charge_audit = read_json(receptor_dir / 'adfr_output_audit.json')
        compatibility = charge_audit.get('scoring_compatibility') or {}
        if compatibility.get('status') == 'accepted_for_standard_vina':
            from docking_universal.services.receptor_charge_policy import WARNING
            charge_warning = WARNING
    if charge_warning:
        path += '. ' + charge_warning
    removed_rows = read_tsv_rows(removal_manifest) if removal_manifest else recorded_rows
    modification_warning = recorded_preparation.get("receptor_modification_warning") or build_receptor_modification_warning(
        removed_rows, bool(removal_log or recorded_removal)
    )
    return {
        "path": path,
        "preparation_route": ccd_audit.get("preparation_route") or (recorded_preparation.get("backend_identity") or {}).get("preparation_route"),
        "backend_identity": recorded_preparation.get("backend_identity"),
        "pdbfixer_used": used,
        "pdbfixer_audit": str(audit_path) if audit_path else None,
        "user_approved_component_removal_log": str(removal_log) if removal_log else None,
        "user_approved_component_removal_record": str(removal_record) if removal_record else None,
        "user_approved_component_removal_manifest": str(removal_manifest) if removal_manifest else None,
        "user_approved_component_removal": bool(removal_log or recorded_removal),
        "user_approved_removed_components": removed_rows,
        "receptor_modification_warning": modification_warning,
        "model_change_history": recorded_preparation.get('model_change_history'),
        "site_reference_review": recorded_preparation.get('site_reference_review'),
        "adfr_fallback_log": str(adfr_log) if adfr_log else None,
        "disulfide_retry_log": str(disulfide_log) if disulfide_log else None,
        "changes": audit,
        "ccd_modification_audit": str(ccd_audit_path) if ccd_audit_path else None,
        "ccd_modifications": ccd_audit,
        "protonation_audit": str(protonation_audit_path) if protonation_audit_path else None,
        "protonation_log": str(protonation_log) if protonation_log else None,
        "protonation": protonation_audit,
        "reduce2_audit": str(reduce2_audit_path) if reduce2_audit_path else None,
        "reduce2_log": str(reduce2_log) if reduce2_log else None,
        "reduce2": reduce2_audit,
    }

def pdbfixer_report_note(record, out, styles):
    """Create a concise repair summary; detailed changes remain in the JSON audit."""
    from reportlab.platypus import Paragraph, Spacer
    if not record.get("pdbfixer_used") or not record.get("pdbfixer_audit"):
        return []
    audit = record.get("changes", {})
    added = audit.get("missing_heavy_atoms_added", "not recorded")
    terminal = audit.get("missing_terminal_atoms_detected_not_added", "not recorded")
    replacements = len(audit.get("nonstandard_residue_replacements", []))
    gaps = len(audit.get("missing_residue_segments_detected_not_built", []))
    if record.get("user_approved_component_removal") or record.get("user_approved_component_removal_log"):
        disposition = "The repaired intermediate was rejected by strict Meeko, so these changes were not used in the final receptor; the user explicitly approved removal of unmatched components from the filtered original."
    else:
        disposition = "The repaired receptor passed strict Meeko."
    changes = []
    if isinstance(added, int) and added:
        changes.append(f"added {added} missing side-chain heavy atoms")
    if replacements:
        changes.append(f"replaced {replacements} recognized nonstandard residues")
    if gaps:
        changes.append(f"reported but did not build {gaps} missing residue segments")
    if isinstance(terminal, int) and terminal:
        changes.append(
            f"detected but did not add {terminal} terminal "
            f"{'atom' if terminal == 1 else 'atoms'}"
        )
    alternate_policy = (audit.get('policy') or {}).get('alternate_locations')
    if alternate_policy:
        from xml.sax.saxutils import escape
        changes.append('recorded alternate-location policy: ' + escape(str(alternate_policy)))
    change_text = "; ".join(changes) if changes else (
        "no atom additions, replacements or gap/terminal modeling were recorded; "
        "alternate-location handling was not recorded"
    )
    text = f"<b>PDBFixer audit:</b> {change_text}. {disposition}"
    return [Paragraph(text, styles["BodyText"]), Spacer(1, 8)]

def protonation_report_note(record, out, styles):
    """State the pH-aware protonation decision and preserve unsupported chemistry warnings."""
    from reportlab.platypus import Paragraph, Spacer
    audit = record.get("protonation") or {}
    if not record.get("protonation_audit"):
        return []
    status = audit.get("status", "not recorded")
    ph = audit.get("pH", "not recorded")
    missing = len(audit.get("missing_input_heavy_atoms", []))
    if status == "incompatible":
        text = (f"<b>PDB2PQR/PROPKA audit:</b> pH {ph} assessment was not used because it did not preserve "
                f"{missing} input heavy atom identities. The original receptor-preparation route was retained; "
                "review the machine-readable audit before changing modified-residue chemistry.")
    else:
        qualifier = "with warnings requiring review" if status == "review_required" else ""
        text = (f"<b>PDB2PQR/PROPKA audit:</b> pH {ph} hydrogen/protonation assessment passed the input heavy-atom "
                f"preservation check {qualifier}; the checked model was supplied to Meeko. Detailed warnings and "
                "the exact command are retained in the preparation audit.")
    return [Paragraph(text, styles["BodyText"]), Spacer(1, 8)]

def reduce2_report_note(record, out, styles):
    """State the Reduce2 hydrogen-placement route without expanding the report."""
    from reportlab.platypus import Paragraph, Spacer
    audit = record.get("reduce2") or {}
    if not record.get("reduce2_audit"):
        return []
    text = (f"<b>CCTBX reduce2 audit:</b> hydrogen placement and flip optimization passed the heavy-atom "
            f"preservation check ({audit.get('added_hydrogen_count', 'not recorded')} hydrogens added) and the "
            "checked receptor was supplied to Meeko. The exact command and audit remain in the preparation artifacts.")
    return [Paragraph(text, styles["BodyText"]), Spacer(1, 8)]

def adfr_fallback_report_note(record, out, styles):
    """State the limited legacy route explicitly in generated reports."""
    from reportlab.platypus import Paragraph, Spacer
    if not record.get("adfr_fallback_log"):
        return []
    text = ("<b>Linked-component preparation fallback:</b> strict Meeko rejected a deposited, "
            "covalently linked component, so legacy ADFRsuite created the final receptor PDBQT. "
            "This compatibility route is limited to that diagnosed case and is recorded for "
            "reproducibility. Without a suitable bound-ligand pose-recovery control, the protocol "
            "is not control-validated; it may still be explicitly approved by the user for "
            "exploratory screening after review of the prepared receptor, selected sites, docking "
            "boxes, and preparation history.")
    return [Paragraph(text, styles["BodyText"]), Spacer(1, 8)]

def user_approved_removal_report_note(record, out, styles):
    """Retain distinct site-interpretation and receptor-change warnings."""
    from reportlab.platypus import Paragraph, Spacer
    from html import escape
    note = []
    if record.get('site_reference_review'):
        from docking_universal.services.site_reference_review import normalize
        reviewed = normalize(record['site_reference_review'])
        note = [Paragraph('<b>Reviewed incomplete site reference:</b> ' + escape(reviewed['warning']),
                          styles['BodyText']), Spacer(1, 8)]
    return note + _user_approved_removal_report_note(record, out, styles)


def _user_approved_removal_report_note(record, out, styles):
    """Make model-changing component removal unambiguous in every report."""
    from reportlab.platypus import KeepTogether, Paragraph, Spacer
    from html import escape
    if record.get('model_change_history') or record.get('receptor_modification_warning'):
        from docking_universal.services.receptor_model_history import normalize_preparation
        record = normalize_preparation(record)
        warning = record.get('receptor_modification_warning')
        if warning and not record.get('user_approved_component_removal') and not record.get('user_approved_component_removal_log'):
            heading = ('High-severity receptor-model warning' if warning.get('severity') == 'high'
                       else 'Reviewed receptor-model changes')
            text = ('<b>' + heading + ':</b> ' + escape(warning['summary']) +
                ' Passing parameterization does not validate the altered structure or transfer a control result '
                'from an unmodified receptor. Review the retained change inventory and the selected docking boxes.')
            return [KeepTogether([Paragraph(text, styles['BodyText'])]), Spacer(1, 8)]
    if not record.get("user_approved_component_removal") and not record.get("user_approved_component_removal_log"):
        return []
    rows = record.get("user_approved_removed_components") or (
        read_tsv_rows(Path(record["user_approved_component_removal_manifest"]))
        if record.get("user_approved_component_removal_manifest") else []
    )
    warning = record.get("receptor_modification_warning") or build_receptor_modification_warning(rows)
    inventory = " " + warning["summary"]
    severity = (
        " <b>High-severity structural warning:</b> standard protein/peptide residues, not merely solvent or optional hetero components, were omitted from the final receptor."
        if warning["severity"] == "high" else ""
    )
    text = ("<b>User-approved receptor component removal:</b> safe preparation fallbacks failed, "
            "and the user explicitly approved Meeko's removal of unmatched components." + inventory + severity + " Inspect the complete retained removal manifest and log; a "
            "target-matched bound-ligand control is required before prospective screening.")
    return [KeepTogether([Paragraph(text, styles["BodyText"])]), Spacer(1, 8)]

def scientific_reference_section(references, styles):
    """Keep a page-sized bibliography with its heading in every report path."""
    from reportlab.platypus import KeepTogether, Paragraph
    content = [Paragraph("Scientific and software references", styles["Heading2"])]
    for index, reference in enumerate(references, start=1):
        content.append(Paragraph(
            f"{index}. {reference['citation']} <link href=\"{reference['url']}\"><font color=\"#1f4e79\">{reference['url']}</font></link>",
            styles["ReferenceDU"],
        ))
    # ReportLab can still split an unusually long bibliography across pages;
    # the ordinary reference list fits a page and should not leave a tail.
    return [KeepTogether(content)]

def ccd_modification_report_note(record, out, styles):
    """Summarize retained MODRES/CCD handling without expanding the report."""
    from reportlab.platypus import Paragraph, Spacer
    audit = record.get("ccd_modifications") or {}
    residues = audit.get("residues", [])
    if not residues:
        return []
    summaries = []
    for item in residues:
        summaries.append(
            f"{item.get('residue', '?')} {item.get('component', '?')} → "
            f"{item.get('standard_parent', '?')} ({item.get('resolution', 'not recorded')})"
        )
    text = "<b>CCD/MODRES audit:</b> " + "; ".join(summaries) + "."
    return [Paragraph(text, styles["BodyText"]), Spacer(1, 8)]

def pymol_version():
    try:
        result = subprocess.run(
            [sys.executable, "-c", "from pymol import cmd; print(cmd.get_version()[0])"],
            check=True, capture_output=True, text=True, timeout=20,
        )
        return result.stdout.strip().splitlines()[-1]
    except (OSError, subprocess.SubprocessError, IndexError):
        return "not detected"

def openbabel_version():
    executable = Path(sys.executable).resolve().parent / "obabel"
    try:
        result = subprocess.run(
            [str(executable), "-V"], check=True, capture_output=True, text=True, timeout=20,
        )
        words = result.stdout.strip().split()
        return words[2] if len(words) >= 3 and words[:2] == ["Open", "Babel"] else result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return "not detected"

def fpocket_version():
    prefix = Path(sys.executable).resolve().parent.parent
    records = sorted((prefix / "conda-meta").glob("fpocket-*.json"))
    for record in records:
        version = read_json(record).get("version")
        if version:
            return str(version)
    return "detected; version not recorded" if (prefix / "bin" / "fpocket").is_file() else "not detected"

def adfrsuite_version(summary, preparation):
    """Use only preparation-time evidence, never the report machine's install."""
    identity = preparation.get('backend_identity')
    if identity:
        from docking_universal.services.backend_provenance import validate_identity
        validate_identity(identity)
        return str(identity.get('version') or 'not recorded')
    recorded = str((summary.get('scientific_software') or {}).get('adfrsuite') or '').strip()
    return recorded or 'not recorded'

def compare_scientific_versions(recorded, current, engine_name="AutoDock Vina"):
    """Compare the software that can change preparation, docking, or analysis."""
    fields = [
        ("Docking Universal", "docking_universal"),
        ("Python", "python"),
        ("RDKit", "rdkit"),
        ("MolScrub", "molscrub"),
        ("Meeko", "meeko"),
        ("PDBFixer", "pdbfixer"),
        (engine_name, "engine_version"),
    ]
    entries = []
    for label, key in fields:
        control_version = str(recorded.get(key, "") or "")
        current_version = str(current.get(key, "") or "")
        if not control_version or control_version in {"unknown", "not recorded", "not detected"} or control_version.startswith('recorded when'):
            status = "NOT VERIFIED"
        elif not current_version or current_version in {"unknown", "not recorded", "not detected"} or current_version.startswith('recorded when'):
            status = "NOT VERIFIED"
        else:
            status = "SAME" if control_version == current_version else "DIFFERENT"
        entries.append({
            "software": label, "control_version": control_version or "not recorded",
            "new_run_version": current_version or "not detected", "status": status,
        })
    statuses = {entry["status"] for entry in entries}
    overall = "SAME" if statuses == {"SAME"} else "NOT THE SAME" if "DIFFERENT" in statuses else "NOT VERIFIED"
    return {"overall": overall, "entries": entries}

def reproducibility_record(protocol, study, control):
    """Separate retained scientific-run versions from report-runtime versions."""
    recorded = protocol.get("software", {}) if protocol else {}
    summary = read_json(study / "report" / "study_summary.json")
    figure_manifest = read_json(study / "report" / "report_figure_manifest.json")
    cluster_manifest = first(study, ["compounds/*/pose_analysis/clustering_manifest.json",
                                     "compounds/*/site_*/pose_analysis/clustering_manifest.json"])
    if cluster_manifest is None and control:
        cluster_manifest = first(control, ["report/control_pose_analysis/clustering_manifest.json"])
    clustering = read_json(cluster_manifest or first(study, ["**/clustering_manifest.json"]))
    docking_manifest = read_key_value_tsv(first(study, ["compounds/*/seed_*/docking/run_manifest.tsv", "**/docking/run_manifest.tsv"]))
    from docking_universal.reproducibility import retained_runtime_context
    execution_context = retained_runtime_context(docking_manifest, summary.get('scientific_software'), recorded)
    receptor_preparation = receptor_preparation_record(study, control, protocol)
    # Protocol-only reports have no screening summary handoff.  Their finalized
    # protocol retains the preparation result even when the receptor directory
    # is outside the report folder; absence of a local directory is not evidence
    # that preparation occurred outside the recorded workflow.
    retained_preparation_summary = (
        summary.get("protocol_receptor_preparation_summary")
        or (protocol or {}).get("receptor_preparation_summary")
    )
    if retained_preparation_summary and receptor_preparation.get("pdbfixer_used") is None:
        receptor_preparation["path"] = retained_preparation_summary
        if "PDBFixer was not needed" in retained_preparation_summary:
            receptor_preparation["pdbfixer_used"] = False
        elif "PDBFixer" in retained_preparation_summary:
            receptor_preparation["pdbfixer_used"] = True
    run_versions = retained_scientific_versions(study, summary, docking_manifest)
    if control and not has_retained_docking_results(study):
        # A protocol-only report can summarize an independently retained control.
        # Attribute its interactions to the tool versions in that control's output.
        run_versions.update(retained_artifact_versions(control))
    report_runtime = {
        "docking_universal": package_version(),
        "python": sys.version.split()[0],
        "pymol": pymol_version(),
        "matplotlib": installed_version("matplotlib"),
        "reportlab": installed_version("reportlab"),
    }
    poseedit_runtime = poseedit_runtime_versions()
    engine_version = run_versions["engine_version"]
    engine = (
        docking_manifest.get("engine")
        or (protocol or {}).get("engine")
        or summary.get("configured_engine")
        or "vina"
    )
    docking_engine_name = engine_display_name(engine)
    engine_source = docking_manifest.get("engine_source")
    if engine_source:
        engine_version += f" ({engine_source})"
    cavity_record = discover_cavity_record(study)
    detector_key = str((protocol or {}).get('pocket_detection', {}).get('engine')
                       or (cavity_record or {}).get("pocket_engine", "fpocket")).lower()
    if detector_key == "none":
        regions = (protocol or {}).get("docking_regions") or []
        exact_input_site = (all(region.get("site_source") == "input_bound_ligand" for region in regions)
                            if regions else (protocol or {}).get("pocket_detection", {}).get("site_definition") == "input_bound_ligand")
        detector_software = {
            "role": "Docking-region definition",
            "software": "Exact input-ligand site" if exact_input_site else "User-selected ligand-defined docking region",
            "version": "Pocket prediction not requested",
        }
    else:
        # Detection belongs to the retained preparation, not the later control
        # software inventory (which need not run or list P2Rank again).
        detection = (protocol or {}).get("pocket_detection") or {}
        detector_versions = [detection.get("engine_version"), recorded.get(detector_key), run_versions.get(detector_key)]
        detector_version = next((str(value).strip() for value in detector_versions
                                 if value and str(value).strip() and str(value).strip().lower() not in
                                 {"unknown", "not recorded", "not detected"}), "not recorded")
        detector_software = {
            "role": "Pocket prediction",
            "software": {"p2rank": "P2Rank", "fpocket": "fpocket"}.get(detector_key, detector_key),
            "version": detector_version,
        }
    detector_name = detector_software["software"]
    software = [
        {"role": "Scientific workflow", "software": "Docking Universal", "version": run_versions["docking_universal"]},
        # Reuse does not rerun detection. Its version belongs to the locked
        # protocol, not the current ligand-screening runtime.
        detector_software,
        {"role": "Docking scores and poses", "software": docking_engine_name, "version": engine_version},
        {"role": "Receptor and ligand parameterization", "software": "Meeko", "version": run_versions["meeko"]},
        {"role": "Linked-component receptor compatibility fallback", "software": "ADFRsuite", "version": adfrsuite_version(summary, receptor_preparation)},
        {"role": "Conditional conservative receptor repair", "software": "PDBFixer", "version": run_versions["pdbfixer"]},
        {"role": "pH-aware receptor protonation", "software": "PDB2PQR", "version": run_versions["pdb2pqr"]},
        {"role": "pH-aware titration-state assignment", "software": "PROPKA", "version": run_versions["propka"]},
        {"role": "Receptor hydrogen placement and flip optimization", "software": "CCTBX reduce2", "version": run_versions["cctbx_base"]},
        {"role": "Protonation/conformer preparation", "software": "MolScrub", "version": run_versions["molscrub"]},
        {"role": "Molecular graph, RMSD, clustering", "software": "RDKit", "version": run_versions["rdkit"]},
        {"role": "Molecular conversion/PLIP backend", "software": "Open Babel", "version": run_versions["openbabel"]},
        {"role": "Interaction calls", "software": "PLIP", "version": run_versions["plip"]},
        {"role": "3D rendering", "software": "PyMOL", "version": report_runtime["pymol"]},
        {"role": "Plots", "software": "Matplotlib", "version": report_runtime["matplotlib"]},
        {"role": "PDF generation", "software": "ReportLab", "version": report_runtime["reportlab"]},
        {"role": "Scientific workflow runtime", "software": "Python", "version": run_versions["python"]},
    ]
    poseedit_used = figure_manifest.get("interaction_diagram_renderer") == "approved-poseedit-local-v1"
    if poseedit_used:
        software.extend([
            {"role": "Local 2D protein-ligand interaction diagram rendering", "software": "Docking Universal PoseEdit-style renderer", "version": poseedit_runtime["renderer"]},
            {"role": "Local browser automation for interaction-diagram rendering", "software": "Playwright", "version": poseedit_runtime["playwright"]},
            {"role": "Interaction-diagram JavaScript runtime", "software": "Node.js", "version": poseedit_runtime["node"]},
        ])
    references = [
        {"citation": "Eberhardt J, Santos-Martins D, Tillack AF, Forli S. AutoDock Vina 1.2.0: New Docking Methods, Expanded Force Field, and Python Bindings. J Chem Inf Model. 2021;61:3891-3898.", "url": "https://doi.org/10.1021/acs.jcim.1c00203"},
        {"citation": "Le Guilloux V, Schmidtke P, Tuffery P. Fpocket: an open source platform for ligand pocket detection. BMC Bioinformatics. 2009;10:168.", "url": "https://doi.org/10.1186/1471-2105-10-168"},
        {"citation": "Krivak R, Hoksza D. P2Rank: machine learning based tool for rapid and accurate prediction of ligand binding sites from protein structure. J Cheminform. 2018;10:39.", "url": "https://doi.org/10.1186/s13321-018-0285-8"},
        {"citation": "Santos-Martins D, He Y, Eberhardt J, et al. Meeko: molecule parameterization and software interoperability for docking and beyond. J Chem Inf Model. 2025;65:13045-13050.", "url": "https://doi.org/10.1021/acs.jcim.5c02271"},
        {"citation": "Ravindranath PA, Forli S, Goodsell DS, Olson AJ, Sanner MF. AutoDockFR: Advances in Protein-Ligand Docking with Explicitly Specified Binding Site Flexibility. PLoS Comput Biol. 2015;11:e1004586.", "url": "https://doi.org/10.1371/journal.pcbi.1004586"},
        {"citation": "PDBFixer: a tool for preparing PDB files for molecular simulation (version recorded above).", "url": "https://github.com/openmm/pdbfixer"},
        {"citation": "PDB2PQR: pH-aware biomolecular structure preparation and titration-state assignment (version recorded above).", "url": "https://pdb2pqr.readthedocs.io/en/v3.6.2/using/algorithms.html"},
        {"citation": "PROPKA: empirical pKa prediction used by the PDB2PQR titration-state workflow (version recorded above).", "url": "https://github.com/jensengroup/propka"},
        {"citation": "CCTBX reduce2: hydrogen placement and optimization in the Computational Crystallography Toolbox (version recorded above).", "url": "https://github.com/cctbx/cctbx_project/tree/master/mmtbx/reduce"},
        {"citation": "Eastman P, Swails J, Chodera JD, et al. OpenMM 7: Rapid development of high performance algorithms for molecular dynamics. PLoS Comput Biol. 2017;13:e1005659.", "url": "https://doi.org/10.1371/journal.pcbi.1005659"},
        {"citation": "Salentin S, Schreiber S, Haupt VJ, Adasme MF, Schroeder M. PLIP: fully automated protein-ligand interaction profiler. Nucleic Acids Res. 2015;43:W443-W447.", "url": "https://doi.org/10.1093/nar/gkv315"},
        {"citation": "Butina D. Unsupervised Data Base Clustering Based on Daylight's Fingerprint and Tanimoto Similarity: A Fast and Automated Way To Cluster Small and Large Data Sets. J Chem Inf Comput Sci. 1999;39:747-750.", "url": "https://doi.org/10.1021/ci9803381"},
        {"citation": "O'Boyle NM, Banck M, James CA, Morley C, Vandermeersch T, Hutchison GR. Open Babel: An open chemical toolbox. J Cheminform. 2011;3:33.", "url": "https://doi.org/10.1186/1758-2946-3-33"},
        {"citation": "RDKit: Open-source cheminformatics software.", "url": "https://www.rdkit.org/"},
        {"citation": f"The PyMOL Molecular Graphics System, Version {next(item['version'] for item in software if item['software'] == 'PyMOL')}, Schrodinger, LLC.", "url": "https://www.pymol.org/support.html"},
        {"citation": "Hunter JD. Matplotlib: A 2D Graphics Environment. Comput Sci Eng. 2007;9:90-95.", "url": "https://doi.org/10.1109/MCSE.2007.55"},
        {"citation": "ReportLab: PDF generation toolkit and user guide.", "url": "https://docs.reportlab.com/"},
        {"citation": "Python Software Foundation. Python Language Reference.", "url": "https://www.python.org/"},
    ]
    if poseedit_used:
        references.extend([
            {"citation": "PoseEdit. Center for Bioinformatics, University of Hamburg. Visual design reference for protein-ligand interaction diagrams; Docking Universal uses its own local renderer and does not upload structures.", "url": "https://www.zbh.uni-hamburg.de/en/forschung/amd/software/poseedit.html"},
            {"citation": "Microsoft. Playwright documentation.", "url": "https://playwright.dev/docs/intro"},
            {"citation": "OpenJS Foundation. Node.js documentation.", "url": "https://nodejs.org/docs/latest/api/"},
        ])
    if engine == "qvinaw":
        references.insert(1, {
            "citation": "Hassan NM, Alhossary AA, Mu Y, Kwoh CK. Protein-Ligand Blind Docking Using QuickVina-W With Inter-Process Spatio-Temporal Integration. Sci Rep. 2017;7:15451.",
            "url": "https://doi.org/10.1038/s41598-017-15571-7",
        })
    elif engine == 'adgpu':
        references = [reference for reference in references if 'AutoDock Vina' not in reference['citation']]
        references.insert(0, {
            'citation': 'Santos-Martins D, Solis-Vasquez L, Tillack AF, Sanner MF, Koch A, Forli S. Accelerating AutoDock4 with GPUs and Gradient-Based Local Search. J Chem Theory Comput. 2021;17:1060-1073.',
            'url': 'https://doi.org/10.1021/acs.jctc.0c01006',
        })
    return {
        "schema_name": "docking-universal-report-provenance", "schema_version": 1,
        "study": str(study), "control": str(control) if control else None,
        "software": software,
        "receptor_preparation": receptor_preparation,
        "control_to_new_run_version_check": compare_scientific_versions(recorded, run_versions, docking_engine_name) if protocol else None,
        "report_generation": report_runtime,
        "execution_context": execution_context,
        "methods": {
            "cavity_detection": (
                "Not requested; " + detector_name if detector_key == "none" else
                f"{detector_name} pocket detection with recorded geometry/overlap filtering" if cavity_record else
                "not used in the retained report study"
            ),
            "docking_scores_and_poses": docking_engine_name,
            "interaction_detection": "PLIP rule-based calls; retained PLIP XML is authoritative",
            "interaction_diagram": figure_manifest.get("interaction_diagram_renderer", "native SDF plus PLIP XML"),
            "rmsd_and_clustering": clustering.get("method", "RDKit symmetry-aware heavy-atom CalcRMS without fitting; clustering method unrecorded"),
            "cluster_cutoff_angstrom": clustering.get("cluster_rmsd_angstrom"),
            "single_cluster_policy": "Use the lowest-energy member as the sole representative",
            "receptor_preparation": receptor_preparation["path"],
        },
        "references": references,
    }


def retain_used_report_methods(provenance, cavity, has_docking):
    """Keep only software and references supported by retained run evidence."""
    preparation = provenance.get("receptor_preparation", {})
    primary_adfr = preparation.get("preparation_route") == "adfr_primary"
    used_software = {
        "Docking Universal", "Meeko", "PyMOL", "Matplotlib", "ReportLab", "Python",
    }
    if primary_adfr and not has_docking:
        used_software.discard("Meeko")
    used_software.update(row["software"] for row in provenance.get("software", [])
                         if row.get("role") == "Docking-region definition")
    poseedit_used = provenance.get("methods", {}).get("interaction_diagram") == "approved-poseedit-local-v1"
    if poseedit_used:
        used_software.update({"Docking Universal PoseEdit-style renderer", "Playwright", "Node.js"})
    if cavity:
        used_software.add(cavity.get("pocket_engine_name", "fpocket"))
    if has_docking:
        used_software.update({provenance["methods"]["docking_scores_and_poses"], "MolScrub", "RDKit", "Open Babel", "PLIP"})
    if preparation.get("pdbfixer_used"):
        used_software.add("PDBFixer")
    if preparation.get("protonation_audit") and (preparation.get("protonation") or {}).get("status") in {"compatible", "review_required"}:
        used_software.update({"PDB2PQR", "PROPKA"})
    if preparation.get("reduce2_audit") and (preparation.get("reduce2") or {}).get("status") == "compatible":
        used_software.add("CCTBX")
    if primary_adfr or preparation.get("adfr_fallback_log"):
        used_software.add("ADFRsuite")
    pocket_evidence_used = bool(first(Path(provenance["study"]), ["report/pocket_evidence_site_*_AB.png"]))
    if pocket_evidence_used:
        used_software.add("RDKit")

    version_check = provenance.get("control_to_new_run_version_check")
    if version_check and not preparation.get("pdbfixer_used"):
        version_check["entries"] = [
            entry for entry in version_check.get("entries", [])
            if entry.get("software") != "PDBFixer"
        ]
        statuses = {entry["status"] for entry in version_check["entries"]}
        version_check["overall"] = (
            "SAME" if statuses == {"SAME"}
            else "NOT THE SAME" if "DIFFERENT" in statuses
            else "NOT VERIFIED"
        )

    provenance["software"] = [
        item for item in provenance.get("software", [])
        if item.get("software") in used_software
    ]
    for item in provenance["software"]:
        if item.get("software") == "Meeko":
            item["role"] = (
                "Receptor and ligand parameterization"
                if has_docking else "Receptor preparation"
            )
            if primary_adfr:
                item["role"] = "Ligand parameterization"
            elif preparation.get("adfr_fallback_log"):
                item["role"] = "Primary receptor preparation attempt (rejected)"
        elif item.get("software") == "ADFRsuite" and primary_adfr:
            item["role"] = "Primary receptor parameterization"
        elif item.get("software") == "RDKit" and pocket_evidence_used and not has_docking:
            item["role"] = "Deposited-ligand 2D identity depictions"

    def reference_was_used(reference):
        citation = reference.get("citation", "")
        if "AutoDock Vina" in citation or "QuickVina-W" in citation or "Accelerating AutoDock4" in citation:
            return has_docking
        if "Fpocket" in citation:
            return bool(cavity) and cavity.get("pocket_engine") == "fpocket"
        if "P2Rank:" in citation:
            return bool(cavity) and cavity.get("pocket_engine") == "p2rank"
        if "Meeko:" in citation:
            return not primary_adfr or has_docking
        if "AutoDockFR:" in citation:
            return primary_adfr or bool(preparation.get("adfr_fallback_log"))
        if "PDBFixer:" in citation or "OpenMM 7:" in citation:
            return bool(preparation.get("pdbfixer_used"))
        if "PDB2PQR:" in citation or "PROPKA:" in citation:
            return bool(preparation.get("protonation_audit")) and (preparation.get("protonation") or {}).get("status") in {"compatible", "review_required"}
        if "CCTBX reduce2:" in citation:
            return bool(preparation.get("reduce2_audit")) and (preparation.get("reduce2") or {}).get("status") == "compatible"
        if "Butina D." in citation:
            return has_docking and "Butina" in provenance.get("methods", {}).get("rmsd_and_clustering", "")
        if any(name in citation for name in ("PLIP:", "Open Babel")):
            return has_docking
        if "RDKit:" in citation:
            return has_docking or pocket_evidence_used
        if "PyMOL Molecular Graphics System" in citation:
            return True
        if any(name in citation for name in ("Matplotlib:", "ReportLab:", "Python Software Foundation")):
            return True
        if any(name in citation for name in ("PoseEdit.", "Playwright documentation", "Node.js documentation")):
            return poseedit_used
        return False

    provenance["references"] = [
        reference for reference in provenance.get("references", [])
        if reference_was_used(reference)
    ]
    return provenance


def require_complete_used_versions(provenance):
    """Refuse to publish a report with incomplete used-software provenance."""
    missing_values = {
        "", "unknown", "not recorded", "not detected",
        "detected; version not recorded",
    }
    problems = []
    for item in provenance.get("software", []):
        version = str(item.get("version", "") or "").strip()
        normalized = version.lower()
        if normalized in missing_values or normalized.startswith("multiple retained versions:"):
            problems.append(f"{item.get('software', 'unknown software')}: {version or 'missing'}")
    comparison = provenance.get("control_to_new_run_version_check") or {}
    for entry in comparison.get("entries", []):
        for side, key in (("control", "control_version"), ("new run", "new_run_version")):
            version = str(entry.get(key, "") or "").strip()
            normalized = version.lower()
            if normalized in missing_values or normalized.startswith("multiple retained versions:"):
                problems.append(
                    f"{entry.get('software', 'unknown software')} ({side}): "
                    f"{version or 'missing'}"
                )
    if problems:
        raise SystemExit(
            "PDF report error: complete version provenance is required for every "
            "software component used. Recover or record versions for: " + "; ".join(problems)
        )


def reproducibility_summary(provenance, cavity, has_docking):
    """Describe recorded tools and scientific operations for this report type."""
    preparation = provenance["receptor_preparation"]
    sentences = []
    if cavity and cavity.get("pocket_engine") == "none":
        sentences.append(
            "No pocket prediction was requested; the docking region was ligand-defined. "
            "An input ligand defines a site but is not independent supporting evidence."
        )
    elif cavity:
        sentences.append(
            f"{cavity.get('pocket_engine_name', 'fpocket')} generated the cavity candidates and recorded ranking evidence."
        )
    sentences.append(f"Receptor preparation: {preparation['path']}.")
    if has_docking:
        cutoff = provenance["methods"]["cluster_cutoff_angstrom"]
        clustering_text = f"at a {cutoff} A cutoff" if cutoff is not None else "with an unrecorded cutoff"
        method = provenance["methods"].get("rmsd_and_clustering", "")
        clustering = ("assignment to the lowest-energy representatives" if "lowest-energy representatives" in method
                      else "Butina clustering" if "Butina" in method else "clustering")
        sentences.append(
            f"{provenance['methods']['docking_scores_and_poses']} produced docking scores and poses. PLIP supplied rule-based "
            "protein-ligand interaction calls, with retained PLIP XML as the authoritative "
            "interaction record. RDKit supplied symmetry-aware heavy-atom RMSD calculations "
            f"and {clustering} {clustering_text}. PyMOL produced the molecular "
            "panels, and ReportLab assembled this PDF."
        )
    else:
        pocket_evidence_used = bool(first(Path(provenance["study"]), ["report/pocket_evidence_site_*_AB.png"]))
        sentences.append(
            "No screening ligands were docked in this report-generation step. PyMOL, Matplotlib, "
            + ("RDKit, " if pocket_evidence_used else "")
            + "and ReportLab generated this report."
        )
    from docking_universal.reproducibility import DOCKING_REPRODUCIBILITY_NOTICE, format_runtime_context
    from html import escape
    sentences.append('<b>Reproducibility across systems.</b> ' + DOCKING_REPRODUCIBILITY_NOTICE)
    if has_docking:
        sentences.append(escape(format_runtime_context(provenance.get('execution_context', {}))))
    return " ".join(sentences)


def report_image(path, width_points, height_points, *, quality="compressed"):
    """Embed a lossless image at report resolution, preserving the source file."""
    from io import BytesIO
    from math import ceil
    from PIL import Image as RasterImage
    from reportlab.platypus import Image

    with RasterImage.open(path) as source:
        scale = min(1, width_points / source.width, height_points / source.height)
        draw_width, draw_height = source.width * scale, source.height * scale
        target = source.size
        if quality == "compressed":
            dpi = Layout.pdf_dpi
            target = (min(source.width, ceil(draw_width * dpi / 72)),
                      min(source.height, ceil(draw_height * dpi / 72)))
        if target == source.size:
            item = Image(str(path), width=draw_width, height=draw_height)
        else:
            pixels = flatten_image(source)
            encoded = BytesIO()
            pixels.resize(target, RasterImage.Resampling.LANCZOS).save(encoded, format='PNG')
            encoded.seek(0)
            item = Image(encoded, width=draw_width, height=draw_height)
    item.hAlign = 'CENTER'
    return item


def has_retained_docking_results(study):
    """Return true only when a study retains a non-empty pose-cluster result."""
    return any(
        path.is_file() and path.stat().st_size > 0
        for path in list(Path(study).glob("compounds/*/pose_analysis/cluster_summary.csv"))
        + list(Path(study).glob("compounds/*/site_*/pose_analysis/cluster_summary.csv"))
    )


def has_retained_control_results(control):
    """A retained control landscape is docking evidence, not a new compound screen."""
    if control is None:
        return False
    clusters = Path(control) / 'report/control_pose_analysis/cluster_summary.csv'
    try:
        with clusters.open(newline='') as handle:
            return any(row.get('cluster_id') not in (None, '') for row in csv.DictReader(handle))
    except (OSError, csv.Error):
        return False


def discover_exploratory_protocol(study):
    """Return a retained protocol, never an unrelated study JSON document."""
    study = Path(study)
    protocol_dir = study if (study / "report").is_dir() else study / "protocol"
    for path in sorted(protocol_dir.glob("*.json")):
        record = read_json(path)
        if (
            record.get("schema_name") == "docking-universal-protocol"
            and record.get("schema_version") == 1
        ):
            return path
    return None

def main():
    with ExitStack() as resources:
        return build_report(resources)


def build_report(resources):
    """Assemble the scenario-specific scientific PDF from retained artifacts."""
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("study", type=Path)
    ap.add_argument("--control", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--report-assets-output", type=Path, help=argparse.SUPPRESS)
    ap.add_argument("--pdf-quality", choices=("compressed", "high-resolution"), default="compressed",
                    help="Limit embedded figures to 300 DPI or keep their original pixels")
    ap.add_argument('--reuse-figures', action='store_true', help='reuse current figures and update older layouts from retained inputs')
    ap.add_argument("--include-control-appendix", action="store_true", help="include the full experimental control analysis and protocol provenance")
    ap.add_argument("--receptor-surfaces", choices=("combined", "paired"),
                    help="include optional PDB2PQR/APBS receptor maps")
    args = ap.parse_args()

    args.study = args.study.expanduser().resolve()
    assets_output = args.report_assets_output or args.study / "report"
    if args.control:
        args.control = args.control.expanduser().resolve()
    else:
        args.control = discover_control(args.study)

    summary = read_json(args.study / "report" / "study_summary.json")
    if summary.get("workflow") == "control":
        args.include_control_appendix = True
    workflow_is_exploratory = summary.get("workflow") == "exploratory"
    review_only = summary.get("report_purpose") == "pocket-review"
    summary_protocol_type = str(summary.get("protocol_type", "")).strip().lower()
    reuses_control_protocol = (
        summary_protocol_type == "control-validated"
        or (not summary_protocol_type and summary.get("study_status") == "CONTROL_APPROVED")
    )
    # High-level screening materializes a selected .duprotocol bundle and
    # records the resulting protocol.json in the summary.  Infer that control
    # root while it is still available so inherited pose-recovery evidence is
    # included without requiring a second, manual --control argument.
    if not args.control and not workflow_is_exploratory and reuses_control_protocol:
        recorded_protocol = Path(str(summary.get("approved_protocol", ""))).expanduser()
        if recorded_protocol.is_file():
            args.control = recorded_protocol.resolve().parent

    # Figures are first-class report outputs. Rebuild them from retained run
    # artifacts so the final PDF never depends on manually prepared images.
    figure_script = Path(__file__).with_name("docking-universal-report-figures.py")
    figure_command = [sys.executable, str(figure_script), str(args.study)]
    if args.control:
        figure_command += ["--control", str(args.control)]
    if args.include_control_appendix:
        figure_command.append('--include-control-pairs')
    cluster_figure_root = args.study / 'report'
    if args.reuse_figures:
        cluster_figure_root = Path(resources.enter_context(TemporaryDirectory(prefix='du-report-figures-')))
        if (review_only or (args.study / "compounds").is_dir() or args.control or summary.get("related_site_control")
                or (args.study / "report" / "cavity_panels_AB.png").is_file()):
            refresh_command = [sys.executable, str(figure_script), str(args.study),
                               '--refresh-docking-figures', str(cluster_figure_root)]
            if args.control:
                refresh_command.extend(('--control', str(args.control)))
            if args.include_control_appendix:
                refresh_command.append('--include-control-pairs')
            result = subprocess.run(
                refresh_command, capture_output=True, text=True,
            )
            if result.returncode:
                detail = result.stderr.strip() or result.stdout.strip() or f"exit status {result.returncode}"
                raise SystemExit(f"Docking figure refresh failed: {detail}")
    else:
        figure_result = subprocess.run(figure_command, capture_output=True, text=True)
        if figure_result.returncode != 0:
            detail = figure_result.stderr.strip() or figure_result.stdout.strip() or f"exit status {figure_result.returncode}"
            raise SystemExit(f"Automatic report-figure generation failed: {detail}")

    from reportlab import rl_config
    rl_config.useA85 = 0
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, KeepTogether

    compounds = summary.get("compounds", [])
    styles = getSampleStyleSheet()
    # One spacing system is shared by every report scenario.  Scenario logic
    # changes content, never typography, heading gaps, or block rhythm.
    styles["Title"].fontSize = 20
    styles["Title"].leading = 24
    styles["Title"].spaceAfter = 18
    styles["Heading1"].fontSize = 18
    styles["Heading1"].leading = 22
    styles["Heading1"].spaceBefore = 10
    styles["Heading1"].spaceAfter = 6
    styles["Heading1"].keepWithNext = True
    styles["Heading2"].fontSize = 14
    styles["Heading2"].leading = 17
    styles["Heading2"].spaceBefore = 8
    styles["Heading2"].spaceAfter = 5
    styles["Heading2"].keepWithNext = True
    styles["BodyText"].fontSize = 10
    styles["BodyText"].leading = 13
    styles["BodyText"].spaceBefore = 0
    styles["BodyText"].spaceAfter = 0
    styles.add(ParagraphStyle(name="SectionLeadDU", parent=styles["BodyText"], keepWithNext=True))
    styles.add(ParagraphStyle(name="SmallDU", parent=styles["BodyText"], fontSize=8, leading=10, spaceBefore=0, spaceAfter=0))
    # References remain legible but compact enough to avoid a nearly blank
    # spill page in evidence-rich protocol reports.
    # A tighter baseline gap avoids spilling one final reference onto an almost
    # empty page. Keep the established font size and every citation unchanged.
    styles.add(ParagraphStyle(name="ReferenceDU", parent=styles["BodyText"], fontSize=6.8, leading=7.1, spaceBefore=0, spaceAfter=0))
    add_report_figure_styles(styles)

    def image(path, *, single_structure=False):
        width = Layout.single_width_inches if single_structure else Layout.width_inches
        return report_image(path, width * inch, Layout.max_height_inches * inch, quality=args.pdf_quality)
    def table(rows, widths, compact=False, *, split_rows=False):
        body = ParagraphStyle('TableBodyDU', fontName='Helvetica', fontSize=7 if compact else 8,
                              leading=8 if compact else 10)
        heading = ParagraphStyle('TableHeaderDU', parent=body, fontName='Helvetica-Bold')
        wrapped = [[Paragraph(escape(str(cell)).replace('\n','<br/>'), heading if index==0 else body)
                    if isinstance(cell,(str,int,float)) else cell for cell in row]
                   for index,row in enumerate(rows)]
        item = Table(wrapped, colWidths=widths, repeatRows=1, hAlign="CENTER", splitInRow=int(split_rows))
        item.setStyle(TableStyle([
            ("BACKGROUND",(0,0),(-1,0),colors.HexColor("#d9e2f3")),
            ("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),
            ("GRID",(0,0),(-1,-1),.35,colors.HexColor("#777777")),
            ("FONTSIZE",(0,0),(-1,-1),7 if compact else 8), ("LEADING",(0,0),(-1,-1),8 if compact else 10),
            ("VALIGN",(0,0),(-1,-1),"TOP"),
            ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#f7f7f7")]),
            ("LEFTPADDING",(0,0),(-1,-1),6), ("RIGHTPADDING",(0,0),(-1,-1),6),
            ("TOPPADDING",(0,0),(-1,-1),2.5 if compact else 4), ("BOTTOMPADDING",(0,0),(-1,-1),2.5 if compact else 4)]))
        return item

    # A screen that reuses an exploratory protocol still begins with protocol
    # provenance, not a newly performed cavity-search section. Only a direct
    # raw exploratory workflow owns the cavity results in this study folder.
    recorded_protocol = Path(str(summary.get("approved_protocol", ""))).expanduser()
    protocol_path = recorded_protocol.resolve() if recorded_protocol.is_file() else None
    if not protocol_path and args.control and not workflow_is_exploratory:
        protocol_path = choose_protocol(args.control)
    if not protocol_path and workflow_is_exploratory:
        # Exploratory studies retain their approved protocol beside the report.
        # Load it here so source-format and deposited mmCIF evidence are not
        # silently omitted from the human-readable report.
        protocol_path = discover_exploratory_protocol(args.study)
    protocol = read_json(protocol_path)
    recorded_regions = protocol.get('docking_regions') or summary.get('selected_docking_regions') or []
    public_region_labels = region_display_labels(recorded_regions)

    def display_region(label):
        return public_region_labels.get(str(label), ligand_only_display_label(label))

    # Build a human-readable report heading from run metadata. Directory-style
    # study identifiers remain machine metadata and are not used as titles.
    inventory = read_json(args.study / "inputs" / "compound_library_inventory.json")
    inventory_rows = inventory.get("compounds", inventory.get("entries", []))
    inventory_by_id = {str(x.get("compound_id")): x for x in inventory_rows}
    ligand_names = []
    for compound in summary.get("compounds", []):
        cid = str(compound.get("compound_id", ""))
        inventory_row = inventory_by_id.get(cid, {})
        name = report_compound_name(args.study, compound, inventory_row)
        ligand_names.append(name)

    receptor_source = protocol.get("locked_inputs", {}).get("receptor", "") if protocol else ""
    if not receptor_source:
        receptor_source = summary.get("configured_locked_inputs", {}).get("receptor", "")
    title_manifest_path = first(args.study,["compounds/*/seed_*/docking/run_manifest.tsv","**/docking/run_manifest.tsv"])
    score_engine = (protocol.get('engine') or summary.get('configured_engine')
                    or read_key_value_tsv(title_manifest_path).get('engine'))
    if not receptor_source:
        receptor_source = read_key_value_tsv(title_manifest_path).get("receptor", "")
    if not receptor_source:
        input_receptor = first(args.study, ["inputs/*.cif", "inputs/*.mmcif", "inputs/*.pdb"])
        receptor_source = str(input_receptor or "")
    if not receptor_source:
        prepared_receptor = first(args.study, ["preparation/*_receptor_prep/receptor/*.pdb", "**/*_receptor_prep/receptor/*.pdb"])
        receptor_source = str(prepared_receptor or "")
    target_name = Path(receptor_source).stem if receptor_source else "Unspecified target"
    from docking_universal.services.protein_identity import report_target_heading, target_identity_text
    identity = report_target_identity(args.study, summary, protocol or {}, protocol_path, receptor_source)
    target_details, source_species = target_identity_text(identity, target_name)
    target_display = report_target_heading(identity, target_name)
    if not ligand_names and summary.get("workflow") == "control" and args.control:
        control_values = read_key_value_tsv(args.control / "run_manifest.tsv")
        ligand_names = [control_values.get("ligand_id", "ligand").split(":", 1)[0]]
    control_title_sdf = first(args.control, ["00_inputs/*_experimental.sdf", "**/crystal_ligand.sdf"]) if args.control else None
    control_title_name = control_title_sdf.stem.removesuffix("_experimental") if control_title_sdf else None
    out = args.out or args.study / "report" / descriptive_report_name(target_name, ligand_names, summary)
    out.parent.mkdir(parents=True, exist_ok=True)
    # A screen may inherit a control for provenance and pose-recovery context,
    # but its heading must identify the ligand(s) actually docked in this run.
    # The control ligand belongs in the inherited-control section, not in the
    # screen's top-level target descriptor.
    if protocol and control_title_name and summary.get("workflow") == "control":
        study_descriptor = f"Target: {target_display} | Ligand: {control_title_name}"
    elif protocol or workflow_is_exploratory:
        # Protocol, control, and exploratory pocket-selection sections are
        # target-level records.  A subsequently docked ligand is named only
        # within its own docking-results section.
        study_descriptor = f"Target: {target_display}"
    elif len(ligand_names) == 1:
        study_descriptor = f"Target: {target_display} | Ligand: {ligand_names[0]}"
    elif ligand_names:
        study_descriptor = f"Target: {target_display} | Ligands: {len(ligand_names)} compounds"
    else:
        study_descriptor = f"Target: {target_display}"

    cavity = (
        discover_cavity_record(args.study)
        if workflow_is_exploratory or not protocol
        else inherited_protocol_cavity_record(protocol, protocol_path)
    )
    if workflow_is_exploratory and not review_only and protocol:
        locked_cavity = inherited_protocol_cavity_record(protocol, protocol_path)
        if locked_cavity:
            if cavity:
                # Preserve local ranking/figure evidence, but describe the
                # approved region rather than the first generated candidate.
                same_config = cavity.get('config') == locked_cavity.get('config')
                cavity.update({key: locked_cavity[key] for key in (
                    'selected', 'config', 'box_dimensions',
                    'box_center', 'pocket_engine', 'pocket_engine_name', 'site_source')})
                if not same_config:
                    cavity['selected_file'] = locked_cavity['selected_file']
            else:
                cavity = locked_cavity
    # Inventories and study manifests describe intended inputs, not completed
    # docking.  Require retained pose-cluster results before adding docking
    # sections to a preparation-only report.
    has_docking = has_retained_docking_results(args.study)
    related_record = (summary.get("related_site_control") or {}).get("record")
    related_control = Path(related_record).parent / "control" / "control" if related_record else None
    control_source = related_control if has_retained_control_results(related_control) else args.control
    has_control_docking = bool(protocol) and has_retained_control_results(control_source)
    has_any_docking = has_docking or has_control_docking
    full_study = has_docking and args.include_control_appendix
    supporting_tables = []
    control_summary = []
    section_lead = styles["SectionLeadDU"] if full_study else styles["BodyText"]
    show_control_landscape = not has_docking or args.include_control_appendix
    pdb_evidence = retained_pdb_evidence(summary, protocol, args.study, protocol_path)
    from docking_universal.services.molecule_inspection import split_ligand_site_groups
    ligand_groups, _ = split_ligand_site_groups(pdb_evidence.get('ligand_site_groups') or [])
    pdb_evidence = {**pdb_evidence, 'ligand_site_groups': ligand_groups}
    pdb_inventory = (pdb_structure_inventory(pdb_evidence)
                     if pdb_evidence.get("status") in PDB_EVIDENCE_AVAILABLE else [])

    evidence_regions = recorded_regions + [
        region for region in (summary.get("selectable_docking_boxes") or protocol.get("selectable_docking_boxes") or [])
        if region.get("site_source") == "input_bound_ligand"
    ]
    input_id = str(identity.get("structure_id") or "").strip().upper()
    input_id = input_id if re.fullmatch(r"[0-9][A-Z0-9]{3}|PDB_[A-Z0-9]{8}", input_id) else ""
    input_inventory = [
        [input_id or "—", ligand, "Current input", label]
        for label, ligands in input_ligands_by_region(evidence_regions).items()
        for ligand in sorted(ligands)
    ]

    def pdb_inventory_section():
        if not (pdb_inventory or input_inventory):
            return []
        entry_count = len({row[0] for row in pdb_inventory})
        scope = "The search was partial. " if pdb_evidence.get("status") == "partial" else ""
        inventory_title = "Matching PDB structures" if pdb_inventory else "Deposited ligand evidence"
        intro = []
        if pdb_inventory:
            intro = [Paragraph(f"{scope}{entry_count} related PDB entries have retained ligand matches. "
                               f"{DIRECT_POCKET_MATCH_NOTE} {PROTEIN_MATCH_NOTE}",
                               styles["SectionLeadDU"]), Spacer(1, 6)]
        return [
            Paragraph('<a name="matching-pdb-structures"/>' + inventory_title, styles["Heading2"]),
            *intro,
            table([["PDB entry", "Ligand", "Protein match or source", "Candidate region"]]
                  + [row[:3] + [Paragraph(escape(row[3]), styles["SmallDU"])]
                     for row in input_inventory + pdb_inventory],
                  [1.05*inch, 1.1*inch, 2.65*inch, 1.9*inch], compact=True), Spacer(1, 8),
        ]

    no_pocket_prediction = bool(cavity and cavity.get("pocket_engine") == "none")
    retained_control_statement = site_control_statement(protocol)
    report_title = (
        "Docking Universal - Preliminary Pocket-Review Report (Not a Protocol)" if review_only
        else "Docking Universal - Full Study Report" if full_study
        else "Docking Universal - Docking Study Report" if no_pocket_prediction or retained_control_statement
        else "Docking Universal - Reusable Exploratory Protocol Report" if cavity and summary_protocol_type in {
            "site-guided-exploratory", "ligand-guided-exploratory"
        } and not has_docking
        else "Docking Universal - Pocket Selection and Docking Report" if cavity and has_docking
        else "Docking Universal - Pocket Selection Report" if cavity
        else "Docking Universal - Docking Study Report"
    )
    figure_number = 1
    deferred_control_figures = []
    story = [Paragraph(f"{report_title}<br/><font size=\"12\">Report generator version {package_version()}</font>", styles["Title"])]
    if study_descriptor:
        story.append(Paragraph(escape(study_descriptor), styles["Heading2"]))
        if any(protein.get("fragment") for protein in identity.get("proteins") or []) or len(identity.get("proteins") or []) > 1:
            story.append(Paragraph("Construct details: " + escape(target_details), styles["SmallDU"]))
        story += [Paragraph("Source species: " + escape(source_species), styles["BodyText"]), Spacer(1,8)]
    from docking_universal import recovery_report
    from docking_universal.services import pose_recovery
    names_by_id = {row["compound_id"]: name for row, name in zip(compounds, ligand_names) if "compound_id" in row}
    pose_rankings = [dict(site, compound=names_by_id.get(site.get("compound_id")) or site.get("compound", ""))
                     for site in summary.get("site_pose_rankings") or []]
    confidence = pose_recovery.report_rows(dict(summary, site_pose_rankings=pose_rankings), args.study) if has_docking else []
    confidence_note = recovery_report.introduction(summary, confidence)
    if confidence_note:
        if confidence and pose_recovery.benchmark_text(confidence):
            story.append(recovery_report.pdf_introduction(pose_recovery.panels_for(confidence), styles["SmallDU"]))
        else:
            story.append(Paragraph(escape(confidence_note), styles["SmallDU"]))
        story.append(Spacer(1, 6))

    score_guides_shown = set()

    def score_notes(keys):
        notes = []
        for key in keys:
            if key in score_guidance.GUIDES and key not in score_guides_shown:
                score_guides_shown.add(key)
                notes += [Paragraph(score_guidance.GUIDES[key].markup(), styles["SmallDU"]), Spacer(1, 6)]
        return notes
    coordinate_evidence = (protocol or {}).get("coordinate_source", {}).get("evidence", {})
    if coordinate_evidence:
        from xml.sax.saxutils import escape as escape_coordinate_text
        from docking_universal.services.coordinate_evidence import evidence_lines
        story.append(Paragraph("Deposited structure evidence", styles["Heading2"]))
        for line in evidence_lines(coordinate_evidence):
            story.append(Paragraph(escape_coordinate_text(line), styles["BodyText"]))
    related_site_control = (protocol or {}).get("related_site_control") or summary.get("related_site_control") or {}
    control_site_scope = (protocol or {}).get("control_site_scope") or summary.get("control_site_scope") or {}
    measured_control_site = related_site_control
    measured_control = related_site_control.get('result_summary') or {}
    if has_docking and not measured_control and (protocol or {}).get('control_status') == 'approved':
        top = protocol.get('global_top_ranked_pose') or {}
        closest = protocol.get('global_best_sampled_pose') or {}
        measured_control = {'ligand': (protocol.get('control_evidence') or {}).get('compound'),
            'lowest_energy_kcal_per_mol': top.get('top_score_affinity_kcal_per_mol'),
            'lowest_energy_pose_rmsd_angstrom': top.get('top_score_rmsd_angstrom'),
            'lowest_rmsd_angstrom': closest.get('best_rmsd_angstrom'),
            'acceptance': protocol.get('acceptance') or {}}
        measured_control_site = {'status': 'approved', 'tested_box_label': control_site_scope.get('tested_box_label') or 'control-tested region'}

    def verified_reference(key):
        entry = ((protocol or {}).get('report_reference_figures') or {}).get(key) or {}
        if not entry.get('path') or not entry.get('sha256'):
            return None
        path = Path(str(entry['path'])).expanduser()
        if not path.is_absolute() and protocol_path:
            path = protocol_path.parent / path
        try:
            return path if path.is_file() and sha256(path) == entry['sha256'] else None
        except OSError:
            return None

    inherited_box = verified_reference('selected_docking_boxes')
    box_metadata = verified_reference('selected_docking_boxes_metadata') if inherited_box else None
    if inherited_box and not (box_metadata and read_figure_style(inherited_box, DOCKING_REGION_STYLE, box_metadata)):
        inherited_box = None
    generated_box = first(cluster_figure_root, ['screening_docking_regions.png'])
    if generated_box and not read_figure_style(generated_box, DOCKING_REGION_STYLE):
        generated_box = None
    if measured_control and not review_only:
        tested = display_region(measured_control_site.get('tested_box_label') or 'recorded site')
        untested = ', '.join(display_region(label) for label in measured_control_site.get('untested_box_labels') or [])
        def metric(key, unit):
            value = measured_control.get(key)
            return f'{value} {unit}' if value is not None else 'Not recorded'
        control_rows = [
            ['Known-ligand control', 'Recorded result'],
            ['Tested region', tested],
            ['Ligand', measured_control.get('ligand') or 'Not recorded'],
            ['Control result', 'Passed' if measured_control_site.get('status') == 'approved' else str(measured_control_site.get('status') or 'Not recorded')],
            ['Lowest docking energy', metric('lowest_energy_kcal_per_mol', 'kcal/mol')],
            ['RMSD of lowest-energy pose', metric('lowest_energy_pose_rmsd_angstrom', 'Å')],
            ['Lowest experimental RMSD', metric('lowest_rmsd_angstrom', 'Å')],
        ]
        acceptance = measured_control.get('acceptance') or {}
        if acceptance.get('threshold_angstrom') is not None:
            control_rows.append(['Pose-recovery threshold', str(acceptance['threshold_angstrom']) + ' Å'])
        if acceptance.get('independent_seed_count') is not None:
            control_rows.append(['Independent control seeds', str(acceptance['independent_seed_count'])])
        control_summary = [Paragraph('Known-ligand control result', styles['Heading2']),
                  Paragraph('The lowest-energy and closest-to-experiment values can describe different poses. '
                            + (f'The control tested {tested}; {untested} remains exploratory. ' if untested else '')
                            + 'A passing control does not establish prospective accuracy or binding affinity.', styles['BodyText']),
                  Spacer(1, 5), table(control_rows, [2.55*inch, 4.15*inch], compact=True), Spacer(1, 8)]
        if measured_control.get('lowest_energy_kcal_per_mol') is not None:
            control_summary += score_notes([score_guidance.energy_guide(measured_control.get('engine') or score_engine)])
        if not full_study:
            story += control_summary
        # The complete cluster table belongs in a protocol/control report,
        # while a downstream docking report keeps only the concise summary.
        clusters = measured_control.get('clusters') or []
        if clusters and workflow_is_exploratory and not has_docking:
            settings = measured_control.get('parameters') or {}
            detail_rows = [['Control setting', 'Recorded value'],
                ['Docking engine', measured_control.get('engine') or 'Not recorded'],
                ['Starting shapes per state', settings.get('conformers_per_state', 'Not recorded')],
                ['Search effort', settings.get('exhaustiveness', 'Not recorded')],
                ['Independent seeds', ', '.join(str(v) for v in settings.get('seeds', [])) or 'Not recorded'],
                ['Ligand pH', settings.get('ph', 'Not recorded')],
                ['Charge model', settings.get('charge_model', 'Not recorded')]]
            story += [Paragraph('Control settings', styles['Heading2']),
                      table(detail_rows, [2.55*inch, 4.15*inch], compact=True), Spacer(1, 8)]
            seed_results = measured_control.get('seed_results') or []
            if seed_results:
                seed_rows = [['Seed', 'Best score', 'Score-pose RMSD', 'Closest RMSD', 'Sampling / ranking']]
                for item in seed_results:
                    def formatted(key):
                        value = item.get(key)
                        return f'{value:.3f}' if isinstance(value, (int, float)) else 'Not recorded'
                    def result_text(key):
                        return 'pass' if item.get(key) is True else 'not passed' if item.get(key) is False else 'not recorded'
                    seed_rows.append([str(item.get('seed', 'NA')), formatted('top_energy_kcal_per_mol'),
                        formatted('top_pose_rmsd_angstrom'), formatted('best_rmsd_angstrom'),
                        f"{result_text('sampling_pass')} / {result_text('ranking_pass')}"])
                story += [Paragraph('Control repeat results', styles['Heading2']),
                          table(seed_rows, [1.15*inch, 1.2*inch, 1.45*inch, 1.25*inch, 1.65*inch], compact=True), Spacer(1, 8)]
            control_table = Table(control_cluster_table_rows(clusters), repeatRows=1, hAlign='LEFT')
            control_table.setStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#e8edf1')),
                ('GRID',(0,0),(-1,-1),.3,colors.HexColor('#b8c0c8')),('FONTSIZE',(0,0),(-1,-1),8)])
            story += [Paragraph('Control cluster results', styles['Heading2']), control_table, Spacer(1, 8)]
            record_path = related_site_control.get('record')
            control_dir = Path(record_path).parent / 'control' / 'control' if record_path else None
            if control_dir:
                figure = cluster_figure_root / 'control_panels_AB.png'
                if figure.is_file():
                    checked_cluster_figure(figure, CONTROL_CLUSTER_STYLE)
                    detail = control_ab_description(cluster_figure_root, measured_control.get('ligand') or 'control ligand')
                    deferred_control_figures.append((figure, 'Control pose recovery', detail))
                pair = retained_control_pair(cluster_figure_root, 'lowest_rmsd')
                if pair:
                    output = assets_output / 'related_control_pair_lowest_rmsd.png'
                    if not combine_paired_interaction(pair, output, screening_control_reference=has_docking):
                        raise SystemExit(f"Current shared-legend figure unavailable for {pair['heading']}.")
                    deferred_control_figures.append((output, pair['heading'], paired_contact_figure_note(pair['diagram'])))
    experimental_in_opening = False
    predicted_control = (summary.get("workflow") == "control" and cavity
                         and cavity.get("pocket_engine") in {"p2rank", "fpocket"})
    if not review_only and (has_docking or predicted_control):
        pair = retained_control_pair(cluster_figure_root, 'experimental')
        if pair is None and control_source:
            pair = retained_control_pair(control_source / 'report', 'experimental')
        if pair is None:
            references = {key: verified_reference('control_experimental_' + name) for key, name in (
                ('diagram', '2d'), ('scene', '3d'), ('diagram_manifest', '2d_metadata'), ('plip_xml', 'plip_xml'),
            )}
            if all(references.values()):
                pair = {**references, 'heading': 'Experimental reference'}
        output = assets_output / 'control_pose_reference.png'
        ligand_label = ''
        if pair:
            ligand_label = experimental_ligand_label(pair, protocol, protocol_path, measured_control.get('ligand') or control_title_name)
            if ligand_label and len(ligand_label) <= 60:
                pair = {**pair, 'heading': f'Experimental reference · {ligand_label}'}
        if pair and combine_paired_interaction(pair, output, screening_control_reference=True):
            note = paired_contact_figure_note(pair['diagram'], manifest=pair.get('diagram_manifest'),
                                              plip_xml=pair.get('plip_xml'))
            deposited_pose = f'the deposited pose of {escape(ligand_label)}' if ligand_label else 'the deposited ligand pose'
            caption = (f'<b>Figure {figure_number}. Experimental ligand interactions.</b> '
                       f'Both views show {deposited_pose}. PLIP assigns the contacts from the experimental coordinates. '
                       + note)
            heading = ('1. Experimental ligand interactions' if full_study else 'Experimental ligand interactions')
            story += [KeepTogether([Paragraph(heading, styles['Heading1' if full_study else 'Heading2']),
                                   image(output), Paragraph(caption, styles['CaptionDU'])]), Spacer(1, figure_gap(8))]
            experimental_in_opening = True
            figure_number += 1
        elif measured_control or has_control_docking:
            story += [Paragraph('A verified experimental ligand interaction figure was unavailable.',
                                styles['SmallDU']), Spacer(1, 6)]
    if control_site_scope.get("untested_box_labels") or control_site_scope.get("untested_receptor_states"):
        story += [Paragraph(
            "Control scope: only " + escape(display_region(control_site_scope.get("tested_box_label", "the tested site")))
            + " was tested. Additional selected sites or receptor states remain exploratory and are not authorized by this control.",
            styles["BodyText"]), Spacer(1,8)]
    if cavity:
        status_text = (
            "Interpretive status: candidate-site evidence for user review; no docking site has been selected or approved"
            if review_only else
            "Interpretive status: exploratory site selection without a bound-ligand pose-recovery control"
        )
        if related_site_control and not review_only:
            status_text = (
                "Interpretive status: exploratory selected-site protocol. A separate control concerns only "
                + display_region(related_site_control["tested_box_label"])
                + "; it does not validate all selected sites or receptor states."
            )
        elif retained_control_statement and not review_only:
            status_text = "Interpretive status: " + retained_control_statement
        if not full_study:
            story += [Paragraph(status_text, styles["BodyText"]), Spacer(1,8)]
    # An exploratory report begins with the pocket configuration and its A/B
    # cavity figure.  A docking-at-a-glance table before that figure implies
    # an approved protocol and reverses the actual workflow order.
    at_a_glance = None
    at_a_glance_widths = [2.55*inch, 4.15*inch]
    at_a_glance_note = None
    compound_results = []
    if has_docking and compounds:
        compound_results = compound_result_records(args.study, compounds, ligand_names)
        if len(compound_results) == 1:
            at_a_glance = single_compound_summary_rows(compound_results[0], score_engine)
        else:
            at_a_glance = compound_overview_rows(compound_results, score_engine)
            at_a_glance_widths = [2.0*inch, 1.25*inch, 1.05*inch, .75*inch, .65*inch, 1.0*inch]
            at_a_glance_note = (
                "Each row is the best retained result for that ligand. Docking scores are "
                "ranking estimates and are not cross-ligand binding-affinity measurements."
            )
    section_number = 2 if full_study and experimental_in_opening else 1

    def append_control_results(control_section_number):
        nonlocal story, figure_number
        control_ligand_sdf = first(control_source, ["00_inputs/*_experimental.sdf", "**/crystal_ligand.sdf"]) if control_source else None
        control_ligand_name = (
            control_ligand_sdf.stem.removesuffix("_experimental")
            if control_ligand_sdf
            else protocol.get("control_evidence", {}).get("compound", "unspecified ligand")
        )
        if args.include_control_appendix:
            if not full_study:
                story.append(PageBreak())
            story += [
              Paragraph(f"{control_section_number}. Experimental control redocking results: {control_ligand_name}", styles["Heading1"]),
              Paragraph(f"The control tests whether redocking recovers the deposited {control_ligand_name} pose across independent seeds. Passing requires both sampling and ranking.", styles["BodyText"]), Spacer(1,6),
            ]
        if has_docking and args.include_control_appendix:
            tested_region_figure = first(cluster_figure_root, ['control_tested_docking_regions.png'])
            if tested_region_figure:
                tested_label = measured_control_site.get('tested_box_label') or control_site_scope.get('tested_box_label')
                label = f' ({escape(display_region(tested_label))})' if tested_label else ''
                story += [KeepTogether([
                    Paragraph('Redocking search box', styles['FigureHeadingDU']),
                    image(tested_region_figure, single_structure=True), Spacer(1, figure_gap(5)),
                    Paragraph(f'<b>Figure {figure_number}. Redocking search box{label}.</b> '
                              'This is the search geometry used to redock the experimental ligand.',
                              styles['CaptionDU']),
                ]), Spacer(1, figure_gap(8))]
                figure_number += 1
        if full_study:
            story += control_summary
        control_report_root = cluster_figure_root if args.reuse_figures or has_docking else (
            args.control / "report" if args.control else None)
        control_chart = checked_cluster_figure(
            first(control_report_root, ["control_panels_AB.png"])
            if show_control_landscape and control_report_root else None,
            CONTROL_CLUSTER_STYLE,
        )
        if control_chart:
            detail = control_ab_description(control_report_root, control_ligand_name)
            if not args.include_control_appendix:
                story.append(Paragraph("Control pose-recovery results", styles["Heading2"]))
            story += [KeepTogether([
                image(control_chart),
                Paragraph(f"<b>Figure {figure_number}. Control pose recovery.</b> " + detail, styles["CaptionDU"]),
            ]), Spacer(1, figure_gap(8))]
            if not args.include_control_appendix:
                story.append(PageBreak())
            figure_number += 1
        cluster_csv = control_report_root / "control_panel_A_cluster.csv" if control_report_root else None
        cluster_rows = []
        if cluster_csv and args.include_control_appendix and cluster_csv.is_file():
            with cluster_csv.open(newline="") as handle:
                cluster_rows = list(csv.DictReader(handle))
        if cluster_rows:
            cluster_table = Table(control_cluster_table_rows(cluster_rows), repeatRows=1, hAlign="LEFT")
            cluster_table.setStyle([('BACKGROUND', (0,0), (-1,0), colors.HexColor('#e8edf1')),
                            ('GRID', (0,0), (-1,-1), .3, colors.HexColor('#b8c0c8')),
                            ('FONTSIZE', (0,0), (-1,-1), 8), ('VALIGN', (0,0), (-1,-1), 'TOP')])
            (supporting_tables if full_study else story).extend(
                [Paragraph("Control cluster results", styles["Heading2"]), cluster_table, Spacer(1,8)]
            )
        if control_source and args.include_control_appendix:
            pair_root = cluster_figure_root if args.reuse_figures or has_docking else control_source / 'report'
            roles = [] if experimental_in_opening else ['experimental']
            if not full_study:
                roles.append('energy_rank_1')
            roles.append('lowest_rmsd')
            for role in roles:
                pair = retained_control_pair(pair_root, role)
                if not pair:
                    continue
                output = assets_output / f'control_paired_{role}_figure.png'
                if not combine_paired_interaction(pair, output, screening_control_reference=has_docking):
                    raise SystemExit(f"Current shared-legend figure unavailable for {pair['heading']}.")
                story += [KeepTogether([
                    Paragraph('Paired control interactions', styles['Heading2']), image(output),
                    Paragraph(f"<b>Figure {figure_number}. {escape(pair['heading'])}.</b> "
                              + paired_contact_figure_note(pair['diagram']), styles['CaptionDU']),
                ]), Spacer(1, 6)]
                figure_number += 1
            if not full_study:
                story.append(PageBreak())

    if full_study and protocol and (has_control_docking or measured_control):
        append_control_results(section_number)
        section_number += 1

    if has_docking and protocol and not review_only and not cavity:
        box_figure = generated_box or inherited_box
        if box_figure:
            entries = selected_box_legend(protocol)
            key = '; '.join(f'<font color="{color}">{escape(name)}</font> = {escape(label)}'
                            for name, color, label in entries)
            explanation = (('Selected docking boxes on the receptor. ' if box_figure == generated_box
                            else 'Selected docking boxes and associated pocket surfaces. ')
                           + ('Site colors: ' + key + '. ' if key else 'Site-color identities were not retained. ')
                           + 'Green sticks, when shown, are ligand evidence; gray ribbons are the receptor.')
            story += [Paragraph('Docking-region reference', styles['Heading2']),
                      KeepTogether([image(box_figure, single_structure=True),
                          Paragraph(f'<b>Figure {figure_number}. Docking-region reference.</b> ' + explanation, styles['CaptionDU'])]),
                      Spacer(1, figure_gap(8))]
            figure_number += 1
        else:
            story += [Paragraph('Docking-region reference image was not retained in this protocol.', styles['SmallDU']), Spacer(1, 6)]

    # Every workflow begins by recording the actual docking configuration.
    # Exploratory studies have no approved control protocol, but their
    # configured Vina inputs are still the first scientific record.
    if workflow_is_exploratory and not review_only and not (full_study and protocol):
        manifest_path = first(args.study,["compounds/*/seed_*/docking/run_manifest.tsv","**/docking/run_manifest.tsv"])
        manifest = read_key_value_tsv(manifest_path)
        configured = summary.get("configured_docking_parameters", {})
        locked = summary.get("configured_locked_inputs", {})
        seed_count = len(configured.get("seeds", [])) or len({path.name for path in args.study.glob("compounds/*/seed_*")})
        engine_key = manifest.get("engine") or summary.get("configured_engine", "NA")
        engine = engine_display_name(engine_key)
        engine_version = manifest.get("engine_version") or summary.get("configured_engine_version", "NA")
        receptor = manifest.get("receptor") or locked.get("receptor", "NA")
        docking_box = manifest.get("config") or locked.get("box", "NA")
        story += [Paragraph(f"{section_number}. Configured docking protocol",styles["Heading1"]),
          Paragraph("Settings selected for this protocol.",styles["BodyText"]),Spacer(1,6),
          table(protocol_summary_rows(engine_key,manifest,configured,
              seed_count=seed_count or "not recorded"), [2.55*inch,4.15*inch], compact=True),
          Spacer(1,10)]
        if not has_docking:
            if str(engine_key).lower() == 'adgpu':
                engine_note = (
                    'AD4 screening will use AutoDock-GPU with AD4 estimated binding energies in kcal/mol. '
                    'These are not Vina energies and should not be compared directly with Vina results. '
                    'The genetic-run count and evaluation cap control search effort; each genetic run retains one winner. '
                    'Requested box dimensions and actual AD4 grid dimensions are recorded below.'
                )
            else:
                engine_note = (
                    f'{engine} screening will use Vina estimated binding energies in kcal/mol. '
                    'Exhaustiveness controls search effort; the pose limit and energy window control saved alternatives. '
                    'These energies should not be compared directly with AD4 results.'
                )
            story += [Paragraph(
                'These settings are saved for later screening; no screening ligands have been docked in this step. '
                + engine_note, styles['BodyText']), Spacer(1,8)]
        section_number += 1

    if cavity:
        selected = cavity["selected"]
        pocket_engine = cavity.get("pocket_engine_name", "fpocket")
        detail = cavity["detail"]
        descriptor = cavity["descriptors"].get(cavity["selected_file"], {})
        selected_regions = summary.get("selected_docking_regions", []) or protocol.get("docking_regions", [])
        selected_region = selected_regions[0] if selected_regions else {}
        selected_geometry = selected_region.get("geometry") or {}
        definition_origin = str(selected_region.get("definition_origin", ""))
        input_ligand_defined = selected_region.get("site_source") == "input_bound_ligand"
        ligand_defined = input_ligand_defined or definition_origin in {"same-protein-ligands", "include-homolog-ligands"}
        if ligand_defined:
            origin_text = (
                "input bound ligand; site definition only, not independent supporting evidence" if input_ligand_defined else
                "same-protein or exact-sequence ligand evidence"
                if definition_origin == "same-protein-ligands"
                else "user-approved same-protein, exact-sequence, and homolog ligand evidence"
            )
            selected_region_text = f"{display_region(selected_region.get('box_label') or region_display_label(selected_region))} ({origin_text})"
            selected_center = ", ".join(str(selected_geometry.get(f"center_{axis}", "NA")) for axis in "xyz")
            selected_dimensions = " x ".join(str(selected_geometry.get(f"size_{axis}", "NA")) for axis in "xyz")
        else:
            box_label = selected_region.get("box_label")
            selected_region_text = f"Box {display_region(box_label)}" if box_label else display_region(cavity["selected_file"] or "Not resolved")
            selected_center = ", ".join(str(selected_geometry.get(key, selected.get(key, "NA"))) for key in ("center_x", "center_y", "center_z"))
            box_dimensions = cavity["box_dimensions"]
            selected_dimensions = (" x ".join(str(selected_geometry[f"size_{axis}"]) for axis in "xyz")
                                   if all(f"size_{axis}" in selected_geometry for axis in "xyz") else
                                   " x ".join(f"{value:g}" for value in box_dimensions) if box_dimensions else "NA")
        cavity_heading = "Candidate pocket review" if review_only else "Exploratory pocket configuration"
        cavity_explanation = (
            (f"This preliminary report presents {pocket_engine} candidates and any qualifying related-structure ligand evidence. "
             + (f"Automatic selection will use the top-ranked {pocket_engine} box. " if summary.get("fpocket_selection") == "automatic" else "Choose one or more boxes after review. ")
             + "This report does not authorize screening.")
            if review_only else
            f"No bound-ligand pose-recovery control was performed for this protocol. This section records how {pocket_engine}-generated cavity hypotheses were filtered and which docking region was selected. Predicted cavities are reference evidence for review, not automatic proof of a binding site. An input ligand can define a site but is not new independent supporting evidence. This documents site selection, but it does not validate the biological site or the accuracy of docked poses."
        )
        if related_site_control and not review_only:
            cavity_explanation = (
                "A separate control concerns only " + display_region(related_site_control["tested_box_label"])
                + " (recorded result: " + str(related_site_control.get("status", "not recorded")) + "). "
                "This protocol retains the user's selected regions as explicitly exploratory; the control "
                "does not validate additional sites, receptor states, or changed settings."
            )
        elif retained_control_statement and not review_only:
            cavity_heading = "Docking-region configuration"
            cavity_explanation = (
                retained_control_statement
                + " Predicted pockets, when requested, are site hypotheses rather than binding validation."
            )
        if no_pocket_prediction:
            cavity_heading = "Docking-region configuration"
            cavity_explanation = (
                ("The exact input bound ligand defined this docking region. "
                 "The input ligand is not independent supporting evidence. " if input_ligand_defined else
                 "This docking region was defined from the user-selected aligned ligand evidence from other structures. " if ligand_defined else
                 "The user-selected docking region was retained without a pocket-prediction measurement. ")
                + "No pocket prediction was requested. "
                + (cavity_explanation if related_site_control and not review_only else
                   retained_control_statement or "No bound-ligand pose-recovery control was performed.")
            )
        if predicted_control:
            cavity_heading = "Pocket prediction context"
        if full_study:
            cavity_heading = "Screening regions"
            if no_pocket_prediction:
                cavity_explanation = (
                    "The screening protocol used the approved search regions shown below. "
                    "Pocket prediction was disabled."
                )
            else:
                cavity_explanation = (
                    f"{pocket_engine} ranked candidate pockets for screening. The selected search boxes are shown "
                    "separately from the candidate pocket surfaces."
                )
        cavity_threshold = summary.get("cavity_score_threshold_used", "not recorded")
        try:
            threshold_value = float(cavity_threshold)
        except (TypeError, ValueError):
            threshold_text = str(cavity_threshold)
        else:
            threshold_text = (
                "0.0 (relaxed sensitivity pass)" if threshold_value == 0.0 else
                "0.10 (standard pass)" if threshold_value == 0.10 else
                f"{threshold_value:g}"
            )
        pocket_detection = summary.get("pocket_detection") or protocol.get("pocket_detection") or {}
        configuration_rows = [
            ["Pocket configuration", "Recorded value"],
            ["Interpretive status", "Pocket review only; not a protocol" if review_only else
             "Exploratory; a separate site-specific control does not validate this complete selection" if related_site_control else
             retained_control_statement if retained_control_statement else
             "Exploratory; not evaluated by a bound-ligand pose-recovery control"],
        ]
        prediction_rows = pocket_prediction_rows(cavity, review_only=review_only,
                                  threshold_text=threshold_text, descriptor=descriptor)
        if not review_only and len(selected_regions) > 1:
            first_label = display_region(selected_region.get('box_label') or selected_region.get('site_number') or 'first region')
            for row in prediction_rows:
                if str(row[0]).startswith('Selected '):
                    row[0] = f"{first_label}: " + str(row[0])[len('Selected '):]
        configuration_rows.extend(prediction_rows)
        if not review_only and len(selected_regions) > 1:
            tested_label = str(related_site_control.get('tested_box_label') or '')
            control_status = str(related_site_control.get('status') or '')
            configuration_rows.append(['Selected docking regions', ', '.join(display_region(region.get('box_label') or region.get('site_number')) for region in selected_regions)])
            for region in selected_regions:
                recorded_label = str(region.get('box_label') or region.get('site_number'))
                label = display_region(recorded_label)
                geometry = region.get('geometry') or {}
                center = ', '.join(str(geometry.get(f'center_{axis}', 'NA')) for axis in 'xyz')
                size = ' x '.join(str(geometry.get(f'size_{axis}', 'NA')) for axis in 'xyz')
                scope = (('Known-ligand pose recovery passed' if control_status == 'approved' else 'Known-ligand control: ' + control_status)
                         if recorded_label == tested_label else 'Not tested by this control; exploratory') if tested_label else 'No site-specific control recorded'
                configuration_rows.extend([[f'{label}: control scope', scope], [f'{label}: box center (A)', center], [f'{label}: box dimensions (A)', size]])
                sizing_note = docking_box_sizing_note(region, pocket_detection)
                if sizing_note:
                    configuration_rows.append([f'{label}: box sizing basis', Paragraph(escape(sizing_note), styles["SmallDU"])])
                grid = region.get('ad4_grid') or {}
                if grid:
                    configuration_rows.append([f'{label}: actual AD4 grid dimensions (A)', ' x '.join(str(v) for v in grid.get('actual_size', []))])
        else:
            configuration_rows.append([
                "Selected docking region",
                "Not yet selected; choose one or more boxes after reviewing this report"
                if review_only else selected_region_text,
            ])
        if not review_only and len(selected_regions) <= 1:
            configuration_rows.extend([
                ["Docking-box center (A)", selected_center],
                ["Docking-box dimensions (A)", selected_dimensions],
            ])
            for index, region in enumerate(selected_regions,1):
                grid = region.get('ad4_grid') or {}
                if grid:
                    dimensions = ' x '.join(str(value) for value in grid.get('actual_size', []))
                    if index == 1:
                        configuration_rows[-1][1] += '; actual AD4 grid: ' + dimensions
                    else:
                        configuration_rows.append([f"Site {index}: actual AD4 grid dimensions (A)",dimensions])
                sizing_note = docking_box_sizing_note(region, pocket_detection)
                if sizing_note:
                    configuration_rows.append(["Box sizing basis", Paragraph(escape(sizing_note), styles["SmallDU"])])
        story += [
            Paragraph(f"{section_number}. {cavity_heading}", styles["Heading1"]),
            Paragraph(
                cavity_explanation,
                section_lead,
            ), Spacer(1,6),
        ]
        configuration_table = table(configuration_rows, [2.55*inch, 4.15*inch], compact=True)
        pocket_notes = score_notes([cavity.get("pocket_engine")])
        if full_study:
            supporting_tables += [Paragraph("Docking-region details", styles["Heading2"]),
                                  configuration_table, Spacer(1,4), *pocket_notes, Spacer(1,4)]
        else:
            story += [configuration_table, Spacer(1,4), *pocket_notes, Spacer(1,4)]
        evidence_summary = pdb_evidence.get("summary") or {}
        repeated_site_sources = set()
        evidence_available = pdb_evidence.get("status") in PDB_EVIDENCE_AVAILABLE
        evidence_rows = pocket_evidence_table_data(pdb_evidence if evidence_available else {}, evidence_regions)
        if evidence_rows:
            group_rows = [["Region", "Ligand evidence"]]
            for row in evidence_rows:
                details = [f"{input_id + ' / ' if input_id else ''}{ligand} (current input)"
                           for ligand in row["deposited"]]
                if evidence_available:
                    source = row["single_source"]
                    direct, entries = row["direct"], row["entry_count"]
                    if source:
                        related = f'{source} (direct match)' if direct else source
                    elif row["label"].startswith("P"):
                        related = (f'{direct} of {entries} PDB entries matched directly' if entries > direct
                                   else f'{direct} direct related PDB matches')
                    else:
                        related = f'{entries} PDB entries'
                    details.append(related)
                group_rows.append([
                    row["label"],
                    Paragraph("<br/>".join(escape(line) for line in details) or "—", styles["SmallDU"]),
                ])
            notes = []
            if evidence_available and any(row["label"].startswith("P") for row in evidence_rows):
                notes.append(DIRECT_POCKET_MATCH_NOTE)
            if pdb_inventory:
                notes.append('See <link href="#matching-pdb-structures" color="#244a71">Matching PDB structures</link> for the individual entries.')
            evidence_heading = "Related-structure ligand evidence" if evidence_available else "Deposited ligand evidence"
            story += [Paragraph(evidence_heading, styles["Heading2"])]
            if notes:
                story += [Paragraph(" ".join(notes), styles["BodyText"]), Spacer(1, 4)]
            story += [table(group_rows, [1.05*inch, 5.65*inch],
                            compact=True, split_rows=True), Spacer(1, 6)]
        if evidence_available:
            criteria = pdb_evidence.get("criteria") or {}
            site_groups = pdb_evidence.get("ligand_site_groups") or []
            repeated_site_sources = multi_site_source_pairs(site_groups)
            evidence_decision = pdb_evidence.get("user_evidence_decision") or {}
            if site_groups:
                grouping_audit = pdb_evidence.get("site_grouping_audit") or {}
                excluded_chain_ids = grouping_audit.get("ambiguous_chain_assignments_excluded") or []
                if excluded_chain_ids:
                    chains = escape(", ".join(excluded_chain_ids))
                    story += [Paragraph(f"Excluded ambiguous chain assignments: {chains}.", styles["SmallDU"]), Spacer(1, 6)]
                conformational = protocol_conformational_evidence(protocol, protocol_path)
                accessibility = conformational.get("rigid_docking_site_assessment") or {}
                if str(accessibility.get("status", "")).startswith("conformationally_incompatible"):
                    occluding = accessibility.get("occluding_residues") or []
                    residue_text = ", ".join(
                        f"{item.get('name', 'UNK')}{item.get('number', '?')}{item.get('chain', '')}"
                        for item in occluding
                    ) or "the retained pocket-lining residues"
                    story += [Paragraph(
                        f"<b>Conformational-accessibility warning.</b> In the current receptor, {escape(residue_text)} "
                        "occupies space used by at least one aligned deposited ligand. This is consistent with a "
                        "side-chain conformational difference that may restrict access to the site and, when a "
                        "predicted cavity is absent or smaller than expected, may help explain that observation. "
                        "It does not prove flexibility or induced fit. Rigid docking may therefore be misleading; "
                        "review the aligned structures and consider another receptor conformation or future flexible-docking analysis."
                        + (" The retained comparison also shows substantial backbone displacement, so changing only side-chain rotamers may be insufficient."
                           if any(item.get("warning") for item in conformational.get("residue_aggregates", [])
                                  if item.get("residue") in occluding) else ""),
                        styles["BodyText"],
                    ), Spacer(1, 6)]
            if evidence_decision:
                recovery_value = str(evidence_decision.get("recovery", ""))
                recovery_text = {
                    "standard fpocket pass": "The standard pocket-detection pass supplied the retained candidates.",
                    "relaxed fpocket sensitivity pass": "The standard threshold did not provide sufficient correspondence, so candidates from a relaxed-sensitivity pass were retained.",
                    "fpocket pass": "The pocket-detection pass supplied the retained candidates.",
                }.get(recovery_value, f"{pocket_engine} candidates and deposited-ligand evidence were retained for user review.")
                selected_labels = [
                    f"Box {display_region(label)}" for label in evidence_decision.get("selected_box_labels", [])
                ]
                if review_only:
                    selection_text = "No docking box was selected in this preliminary report."
                elif selected_labels:
                    selection_text = f"Selected for the protocol: {', '.join(selected_labels)}."
                else:
                    selection_text = f"Selected for the protocol: {selected_region_text}."
                if not review_only and evidence_decision.get("choice") == "automatic-fpocket-selection":
                    selection_text += f" Selected automatically by {pocket_engine} rank."
                    supported = {f"P{(group.get('pocket_recovery') or group.get('fpocket_recovery') or {}).get('best_matching_pocket')}" for group in site_groups}
                    chosen = set(evidence_decision.get("selected_box_labels") or [])
                    if site_groups and not chosen.intersection(supported):
                        selection_text += " The selected box has no direct correspondence to the retained related-structure ligand evidence."
                homolog_text = (
                    "Close structural-homolog evidence was explicitly approved and used."
                    if evidence_decision.get("homolog_use_approved", False) else
                    "No close structural-homolog evidence was used."
                )
                evidence_intro = (
                    f"Related-structure ligand locations were compared with {pocket_engine} candidates."
                    if site_groups else
                    "The related-structure search found no qualifying deposited-ligand site evidence under the recorded identity, coverage, and C-alpha RMSD criteria."
                )
                story += [Paragraph(
                    f"<b>Evidence review.</b> {evidence_intro} "
                    f"{recovery_text} {selection_text} {homolog_text}",
                    styles["BodyText"],
                ), Spacer(1, 6)]
        elif (has_any_docking or summary.get("workflow") == "control") and pdb_evidence.get("status") in {
                "not_requested", "disabled_by_user"}:
            story += [Paragraph("Related-structure ligand evidence", styles["Heading2"]),
                      Paragraph("The related-PDB search was skipped. This report has no related PDB IDs to list.",
                                styles["BodyText"]), Spacer(1,6)]
        elif pdb_evidence.get("status") == "failed":
            story += [Paragraph(
                f"Related-structure evidence search was requested but unavailable; {pocket_engine} ranking and explicit user review remained the basis of selection.",
                styles["BodyText"],
            ), Spacer(1, 6)]
        cavity_ab = (first(cluster_figure_root, ["cavity_panels_AB.png"])
                     or args.study / "report" / "cavity_panels_AB.png")
        inherited_candidate = verified_reference('candidate_site_overview')
        inherited_metadata = verified_reference('candidate_site_overview_metadata') if inherited_candidate else None
        figure_metadata = read_figure_style(cavity_ab, POCKET_OVERVIEW_STYLE)
        if args.reuse_figures and not figure_metadata:
            refreshed = cluster_figure_root / cavity_ab.name
            source = cavity_ab.parent
            if (recompose_pocket_overview(source / 'cavity_panel_A_selection.png',
                                          source / 'cavity_panel_B_structure.png',
                                          cavity_ab.with_suffix('.metadata.json'), refreshed)
                    or recompose_pocket_overview(verified_reference('candidate_site_plot'),
                                                 verified_reference('docking_box_overview'),
                                                 inherited_metadata, refreshed)):
                cavity_ab = refreshed
                figure_metadata = read_figure_style(cavity_ab, POCKET_OVERVIEW_STYLE)
        if not figure_metadata and inherited_candidate and inherited_metadata:
            figure_metadata = read_figure_style(inherited_candidate, POCKET_OVERVIEW_STYLE, inherited_metadata)
            if figure_metadata:
                cavity_ab = inherited_candidate
        if not figure_metadata and (cavity_ab.is_file() or inherited_candidate):
            raise SystemExit("Saved pocket overview uses an outdated or unverified layout. "
                             "Regenerate the report from the original pocket review.")
        local_box = (first(cluster_figure_root, ["cavity_selected_box.png"])
                     or args.study / "report" / "cavity_selected_box.png")
        cavity_overview = (local_box if read_figure_style(local_box, DOCKING_REGION_STYLE)
                           else inherited_box or generated_box)
        if figure_metadata and (not no_pocket_prediction or review_only):
            selected_labels = []
            for region in selected_regions:
                label = display_region(region.get('box_label') or region_display_label(region))
                selected_labels.append(escape(label))
            decision_sentence = (
                "No docking region has been selected."
                if review_only else ("Selected docking regions: " + ', '.join(selected_labels) + "."
                                     if len(selected_labels) > 1 else f"The selected docking region is {selected_labels[0]}."
                                     if selected_labels else f"The selected docking region is {escape(selected_region_text)}.")
            )
            if pocket_engine == 'none':
                figure_description = "(A) No scored pocket predictions are available. (B) Receptor overview. "
            else:
                figure_description = (
                    f"(A) Top {pocket_engine} candidates, plus selected or ligand-supported pockets, ordered by prediction rank. "
                    + "(B) Colored pocket surfaces. "
                )
            if pdb_evidence.get('status') == 'not_requested':
                figure_description += "The optional search for related structures was skipped for this run. "
            story += [KeepTogether([
                image(cavity_ab),
                Spacer(1, figure_gap(5)),
                Paragraph(
                    f"<b>Figure {figure_number}. Candidate pockets and docking-region selection.</b> "
                    + figure_description
                    + ("P2Rank surfaces are drawn around whole pocket-lining residues, not the pocket's measured volume. " if pocket_engine == "P2Rank" else "")
                    +
                    f"{decision_sentence} " + (f"{pocket_engine} scores rank pocket predictions; they do not estimate ligand-binding affinity." if pocket_engine != 'none' else ''),
                    styles["CaptionDU"],
                ),
            ]), Spacer(1, figure_gap(8))]
            if includes_selectable_box_inventory(summary):
                selectable_rows = [["Selectable box", "Evidence basis"]]
                ligand_groups = pdb_evidence.get("ligand_site_groups") or []
                for candidate in selectable_box_inventory(summary, cavity):
                    label = candidate.get("box_label", "not recorded")
                    description = candidate.get("description", "Selectable docking box")
                    description = description[:1].upper() + description[1:]
                    pocket_numbers = {
                        value for value in re.findall(r"P(\d+)", str(label), re.I)
                    }
                    matching_groups = [
                        group for group in ligand_groups
                        if str((group.get("fpocket_recovery") or {}).get("best_matching_pocket"))
                        in pocket_numbers
                    ]
                    ligand_only_group = next((
                        group for group in ligand_groups
                        if (group.get("site_identity") or {}).get("canonical_label") == label
                        and not (group.get("fpocket_recovery") or {}).get("best_matching_pocket")
                    ), None)
                    if ligand_only_group:
                        members = ligand_only_group.get("members") or []
                        evidence_text = (
                            f"{description}. Deposited evidence: "
                            f"{format_pdb_ligand_evidence(members, repeated_site_sources)}."
                        )
                    elif matching_groups:
                        matched_members = []
                        unmatched_members = []
                        for group in matching_groups:
                            for member in group.get("members") or []:
                                if str(member.get("matched_cavity")) in pocket_numbers:
                                    matched_members.append(member)
                                else:
                                    unmatched_members.append(member)
                        evidence_text = (
                            f"{description}. Direct deposited-ligand correspondence: "
                            f"{format_pdb_ligand_evidence(matched_members, repeated_site_sources)}."
                        )
                        if unmatched_members:
                            evidence_text += (
                                " Additional ligand evidence at the same aligned site "
                                "(supports the site location; not used to set this box's dimensions): "
                                f"{format_pdb_ligand_evidence(unmatched_members, repeated_site_sources)}."
                            )
                    else:
                        evidence_text = (
                            f"{description}. No direct correspondence in the retained "
                            "deposited-ligand evidence."
                        )
                    selectable_rows.append([
                        label,
                        Paragraph(evidence_text, styles["SmallDU"]),
                    ])
                story += [
                    Paragraph("Selectable docking boxes", styles["Heading3"]),
                    Paragraph(
                        ("Automatic selection uses the top-ranked fpocket box. These alternatives are available by choosing reviewed selection."
                         if summary.get("fpocket_selection") == "automatic" else
                         "Every label below can be entered directly in the interactive selector; multiple labels may be selected."),
                        styles["SmallDU"],
                    ),
                    table(selectable_rows, [0.9*inch, 5.8*inch], compact=True),
                    Spacer(1, 8),
                ]
            figure_number += 1
        elif not no_pocket_prediction:
            story += [Paragraph("The paired pocket overview is unavailable for this report.", styles["SmallDU"]), Spacer(1, 6)]
        if cavity_overview and cavity_overview.is_file():
            selected_region_count = len(summary.get("selected_docking_regions") or [])
            region_word = "region" if selected_region_count == 1 else "regions"
            box_word = "box" if selected_region_count == 1 else "boxes"
            selected_labels = {
                region_display_label(region)
                for region in summary.get("selected_docking_regions") or []
            }
            direct_evidence = []
            for group in pdb_evidence.get("ligand_site_groups") or []:
                pocket = (group.get("fpocket_recovery") or {}).get("best_matching_pocket")
                if f"P{pocket}" not in selected_labels:
                    continue
                direct_evidence.extend(
                    member for member in group.get("members") or []
                    if str(member.get("matched_cavity")) == str(pocket)
                )
            evidence_sentence = (
                f" Green sticks show directly corresponding deposited-ligand evidence: {format_pdb_ligand_evidence(direct_evidence, repeated_site_sources)}."
                if direct_evidence else ""
            )
            if cavity_overview == generated_box:
                box_description = "The approved search geometry is shown on the receptor."
                if pocket_engine == 'none':
                    box_description += " Pocket prediction was disabled."
            else:
                box_description = (
                    "All regions selected for docking are shown together on the receptor. "
                    "Each predicted-pocket surface and its box use the same color as the preceding pocket-analysis figure."
                    + (" Ligand-defined boxes with merged predictions use the color of their first displayed source pocket."
                       if any(r.get('site_source') == 'input_bound_ligand' for r in selected_regions) else "")
                    + evidence_sentence
                )
            story += [KeepTogether([
                Paragraph(f"Selected docking {region_word}", styles["FigureHeadingDU"]),
                image(cavity_overview, single_structure=True),
                Spacer(1, figure_gap(5)),
                Paragraph(
                    f"<b>Figure {figure_number}. Selected docking {region_word} and {box_word}.</b> " + box_description,
                    styles["CaptionDU"],
                ),
            ]), Spacer(1, figure_gap(8))]
            figure_number += 1
        story.append(Spacer(1,10))
        section_number += 1

    surface_record = None
    if args.receptor_surfaces:
        from docking_universal.receptor_surfaces import (
            render_receptor_surfaces, surface_caption, verified_receptor,
        )
        combined = args.receptor_surfaces == 'combined'
        target = assets_output / 'receptor_surface_properties.png'
        try:
            data = verified_receptor(protocol, protocol_path, args.study, summary)
            surface_record = render_receptor_surfaces(data, target, combined=combined)
        except (OSError, ValueError) as exc:
            raise SystemExit(f"Receptor surface export failed. {exc}") from exc
        story += [KeepTogether([
            image(target, single_structure=combined),
            Spacer(1, figure_gap(5)),
            Paragraph(f"<b>Figure {figure_number}. Receptor surface properties.</b> "
                      + escape(surface_caption(surface_record, combined)), styles["CaptionDU"]),
        ]), Spacer(1, figure_gap(8))]
        figure_number += 1

    def validated_report_provenance(control, docking):
        provenance = retain_used_report_methods(reproducibility_record(protocol, args.study, control), cavity, docking)
        if surface_record:
            from docking_universal.receptor_surfaces import add_surface_methods
            add_surface_methods(provenance, surface_record)
        require_complete_used_versions(provenance)
        return provenance

    # The pocket overview and selected boxes lead the protocol report. Control
    # figures follow them so their figure numbers match the order on the page.
    for figure, title, detail in deferred_control_figures:
        story += [KeepTogether([Paragraph(title, styles['Heading2']), image(figure),
                                Paragraph(f'<b>Figure {figure_number}. {escape(title)}.</b> ' + detail, styles['CaptionDU'])]),
                  Spacer(1, 6)]
        figure_number += 1

    if cavity and not has_any_docking:
        story += pdb_inventory_section()
        provenance = validated_report_provenance(args.control, has_docking)
        software = provenance["software"]
        references = provenance["references"]
        (assets_output / "software_versions_and_references.json").write_text(json.dumps(provenance, indent=2) + "\n")
        provenance_rows = [["Result element", "Software", "Version used"]]
        for item in software:
            provenance_rows.append([Paragraph(item["role"], styles["SmallDU"]), Paragraph(item["software"], styles["SmallDU"]), Paragraph(report_version_label(item["software"], item["version"]), styles["SmallDU"])])
        story += [
            # A receptor-only report has no docking-results section, so the
            # reproducibility record follows the two preparation sections.
            Paragraph(f"{section_number}. Reproducibility, software, and references", styles["Heading1"]),
            Paragraph(reproducibility_summary(provenance, cavity, has_docking), styles["BodyText"]),
            Spacer(1,8),
        ]
        story += pdbfixer_report_note(provenance["receptor_preparation"], out, styles)
        story += protonation_report_note(provenance["receptor_preparation"], out, styles)
        story += reduce2_report_note(provenance["receptor_preparation"], out, styles)
        story += adfr_fallback_report_note(provenance["receptor_preparation"], out, styles)
        story += user_approved_removal_report_note(provenance["receptor_preparation"], out, styles)
        story += ccd_modification_report_note(provenance["receptor_preparation"], out, styles)
        story += [Paragraph("Software versions used for this report", styles["Heading2"]),
            table(provenance_rows, [2.5*inch, 1.65*inch, 3.05*inch], compact=True),
            Spacer(1,10),
        ]
        story += scientific_reference_section(references, styles)
        SimpleDocTemplate(str(out),pagesize=letter,leftMargin=.65*inch,rightMargin=.65*inch,topMargin=.6*inch,bottomMargin=.6*inch,title="Docking Universal ligand-free cavity report").build(keep_report_headings(story))
        print(f"PDF report: {out}")
        return

    if protocol:
        rows=protocol_summary_rows(protocol.get('engine'), {}, protocol.get("parameters") or {})
        story += [
          Paragraph(f"{section_number}. " + ("Screening protocol" if full_study else "Configured docking protocol"),
                    styles["Heading1"]),
          Paragraph("Key settings from the selected target-matched protocol.", section_lead), Spacer(1,6),
          table(rows,[2.55*inch,4.15*inch], compact=True),
          Spacer(1,8),
        ]
        if full_study:
            section_number += 1
        else:
            append_control_results(section_number + 1)
    elif not workflow_is_exploratory:
        manifest_path = first(args.study,["compounds/*/seed_*/docking/run_manifest.tsv","**/docking/run_manifest.tsv"])
        manifest = read_key_value_tsv(manifest_path)
        configured = summary.get("configured_docking_parameters", {})
        locked = summary.get("configured_locked_inputs", {})
        configured_seeds = configured.get("seeds", [])
        seed_count = len(configured_seeds) or len({path.name for path in args.study.glob("compounds/*/seed_*")})
        engine = manifest.get("engine") or summary.get("configured_engine", "NA")
        engine_version = manifest.get("engine_version") or summary.get("configured_engine_version", "NA")
        validation_status = summary.get("protocol_validation_status", "Not evaluated by bound-ligand control")
        receptor = manifest.get("receptor") or locked.get("receptor", "NA")
        docking_box = manifest.get("config") or locked.get("box", "NA")
        configured_rows = protocol_summary_rows(engine,manifest,configured,seed_count=seed_count or "not recorded")
        story += [Paragraph(f"{section_number}. Configured docking protocol",styles["Heading1"]),
          Paragraph("Key settings selected for this study.",styles["BodyText"]),Spacer(1,6),
          table(configured_rows, [2.55*inch,4.15*inch], compact=True),Spacer(1,8)]
        if full_study:
            section_number += 1
        else:
            story.append(PageBreak())

    # A control-only or protocol-only study has no prospective ligand result.
    # Do not synthesize one from the study-directory name: that creates an
    # empty, scientifically misleading "Ligand docking results" page.
    if not has_docking:
        story += pdb_inventory_section()
        provenance = validated_report_provenance(control_source, has_any_docking)
        (assets_output / "software_versions_and_references.json").write_text(
            json.dumps(provenance, indent=2) + "\n"
        )
        version_check = provenance.get("control_to_new_run_version_check")
        compared_software = {entry["software"] for entry in version_check["entries"]} if version_check else set()
        displayed_software = [
            item for item in provenance["software"]
            if item["software"] not in compared_software
            and not (version_check and item["software"] == "fpocket")
        ]
        provenance_rows = [["Result element", "Software", "Version used"]]
        for item in displayed_software:
            provenance_rows.append([
                Paragraph(item["role"], styles["SmallDU"]),
                Paragraph(item["software"], styles["SmallDU"]),
                Paragraph(report_version_label(item["software"], item["version"]), styles["SmallDU"]),
            ])
        next_section = section_number + (2 if protocol and args.include_control_appendix else 1)
        story += [
            Paragraph(f"{next_section}. Reproducibility, software, and references", styles["Heading1"]),
            Paragraph(reproducibility_summary(provenance, cavity, has_any_docking), styles["BodyText"]),
            Spacer(1, 8),
        ]
        story += pdbfixer_report_note(provenance["receptor_preparation"], out, styles)
        story += protonation_report_note(provenance["receptor_preparation"], out, styles)
        story += reduce2_report_note(provenance["receptor_preparation"], out, styles)
        story += adfr_fallback_report_note(provenance["receptor_preparation"], out, styles)
        story += user_approved_removal_report_note(provenance["receptor_preparation"], out, styles)
        story += ccd_modification_report_note(provenance["receptor_preparation"], out, styles)
        if version_check:
            verdict = version_check["overall"]
            verdict_text = (
                "Checked: no software version differences detected. This does not establish identical docking outputs."
                if verdict == "SAME" else
                "Checked: software version differences detected."
                if verdict == "NOT THE SAME" else
                "Checked: software version comparison could not be fully verified."
            )
            story += [
                Paragraph("Protocol-to-screen software check" if protocol.get('control_status')=='not_performed' else "Control-to-new-run software check", styles["Heading2"]),
                Paragraph(f"<b>{verdict_text}</b>", styles["BodyText"]),
            ]
            comparison_rows = [["Software", "Protocol" if protocol.get('control_status')=='not_performed' else "Control", "New run", "Result"]]
            comparison_rows += [[entry["software"], report_version_label(entry["software"], entry["control_version"]), report_version_label(entry["software"], entry["new_run_version"]), entry["status"]] for entry in version_check["entries"]]
            story += [Spacer(1, 6), table(comparison_rows, [1.65*inch, 2.15*inch, 2.15*inch, 1.25*inch], compact=True), Spacer(1, 10)]
        story += [
            Paragraph("Additional software used for analysis and reporting", styles["Heading2"]),
            table(provenance_rows, [2.5*inch, 1.65*inch, 3.05*inch], compact=True),
            Spacer(1, 6),
        ]
        story += scientific_reference_section(provenance["references"], styles)
        SimpleDocTemplate(str(out), pagesize=letter, leftMargin=.65*inch, rightMargin=.65*inch,
                          topMargin=.6*inch, bottomMargin=.6*inch,
                          title="Docking Universal report").build(keep_report_headings(story))
        print(f"PDF report: {out}")
        return

    result_number = (section_number if full_study or workflow_is_exploratory else
                     section_number + (2 if protocol and args.include_control_appendix else 1))
    result_heading = "Ligand docking results"
    story += [Paragraph(f"{result_number}. {result_heading}",styles["Heading1"])]
    if full_study:
        scope = screening_protocol_scope(
            protocol, summary_protocol_type, related_site_control, include_control_appendix=True)
        story += [Paragraph(scope, section_lead), Spacer(1,6)]
    regions_by_number = {
        str(region.get('site_number', index)): display_region(region.get('box_label'))
        for index, region in enumerate(protocol.get('docking_regions') or summary.get('selected_docking_regions') or [], 1)
    }
    compare_sites = full_study and any(len(result['sites']) > 1 for result in compound_results)
    if compare_sites:
        comparison_rows = [['Ligand', 'Search region', 'Best score (kcal/mol)', 'Lowest-energy cluster', 'Poses in that cluster', 'Total clusters']]
        for result in compound_results:
            for position, site in enumerate(result['sites'], 1):
                site_key = str(site['site'] or '').removeprefix('site_') or str(position)
                region_label = regions_by_number.get(site_key) or f'Site {site_key}'
                comparison_rows.append([result['name'], region_label, site['best_energy_kcal_per_mol'], site['top_cluster'],
                                        site['top_cluster_population'], site['cluster_count'] or 'Unavailable'])
        story += [Paragraph("Screening results by region", styles["Heading2"]),
                  table(comparison_rows, [1.3*inch, 1.05*inch, 1.2*inch, .8*inch, 1.15*inch, 1.2*inch], compact=True),
                  Spacer(1,4), Paragraph(
                      f"Scoring function is {escape(scoring_function_label(score_engine))}. "
                      "More negative scores rank higher within the recorded search.",
                      styles["SmallDU"]), Spacer(1,8)]
    if at_a_glance and not (compare_sites and len(compound_results) == 1):
        story += [
            Paragraph("Summary of docking results", styles["Heading2"]),
            table(at_a_glance, at_a_glance_widths, compact=len(compounds) > 1),
        ]
        if at_a_glance_note:
            story += [Spacer(1,4), Paragraph(at_a_glance_note, styles["SmallDU"])]
        story += [Spacer(1,10)]
    if has_docking:
        story += score_notes([score_guidance.energy_guide(summary.get("configured_engine") or score_engine)])
    from docking_universal.services import ligand_similarity
    similarity_rows = ligand_similarity.report_rows(compounds) if has_docking else []
    if similarity_rows:
        story += [Paragraph(ligand_similarity.HEADING, styles["Heading2"]),
                  Paragraph(escape(ligand_similarity.GUIDANCE), styles["SmallDU"]),
                  Spacer(1, 4), table([["Compound", "Experimental ligand"]] + similarity_rows,
                                      [1.9*inch, 4.8*inch], compact=True, split_rows=True),
                  Spacer(1, 8)]
    if similarity_rows:
        story += score_notes(["similarity"])
    if pose_rankings:
        from docking_universal.services.gnina import POSE_RANKING_LABELS

        labels = sorted({POSE_RANKING_LABELS.get(site["method"], site["method"]) for site in pose_rankings})
        story += [
            Paragraph("Pose ranking", styles["Heading2"]),
            Paragraph(escape(", ".join(labels)) + ". GNINA CNNscores are unitless. "
                      "The docking energy tables summarize the configured docking search.", styles["SmallDU"]),
        ]
        story += score_notes(score_guidance.ranking_guides(pose_rankings))
        show_gnina_affinity = any("cnnaffinity_pk" in next(iter(site.get("representatives", [])), {})
                                  for site in pose_rankings)
        show_boltz_affinity = any("boltz_affinity" in site for site in pose_rankings)
        if len(pose_rankings) <= 8 or show_gnina_affinity or show_boltz_affinity:
            has_retained_affinity = False
            ranking_rows = [["Ligand", "Region", "Ranking", "Leading pose", "CNNscore"]]
            widths = [1.5, .8, 1.75, 1.35, .85]
            if show_gnina_affinity or show_boltz_affinity:
                widths = [1.20, .60, 1.48, .97, .78]
            if show_gnina_affinity:
                ranking_rows[0].append("GNINA pK")
                widths.append(.78)
            if show_boltz_affinity:
                ranking_rows[0].append("Boltz-2 pIC50")
                widths.append(.9)
            for site in pose_rankings:
                region = regions_by_number.get(str(site["site"])) or f"Site {site['site']}"
                lead = next(iter(site.get("representatives", [])), {})
                label = POSE_RANKING_LABELS.get(site["method"], site["method"])
                if site.get("status") == "fallback":
                    label += " fallback"
                generator = {"vina": "Vina", "boltz2": "Boltz-2", "gnina": "GNINA"}.get(lead.get("source"))
                pose = f"{generator} · {lead['pose']}" if generator else "—"
                row = [site["compound"], region, label, pose, f"{lead['cnnscore']:.5f}" if lead else "—"]
                if show_gnina_affinity:
                    pk = lead.get("cnnaffinity_pk")
                    has_retained_affinity |= pk is not None
                    row.append(f"{pk:.2f}" if pk is not None else "—")
                if show_boltz_affinity:
                    affinity = site.get("boltz_affinity", {})
                    estimate = affinity_reference.boltz_pic50(site)
                    has_retained_affinity |= estimate is not None
                    row.append(f"{estimate:.2f}" if estimate is not None
                               else "Unavailable" if affinity else "—")
                ranking_rows.append(row)
            story += [Spacer(1, 4), table(ranking_rows, [width * inch for width in widths], compact=True)]
            if show_gnina_affinity:
                story.append(Paragraph(affinity_reference.GNINA_NOTE, styles["SmallDU"]))
            if show_boltz_affinity:
                story.append(Paragraph(affinity_reference.BOLTZ_NOTE, styles["SmallDU"]))
            if has_retained_affinity:
                story += [Spacer(1, 4), Paragraph(affinity_reference.pilot_markup(), styles["SmallDU"])]
        story.append(Spacer(1, 8))
    if confidence:
        story += [Paragraph(pose_recovery.HEADING, styles["Heading2"])]
        if any(row["status"] == "estimated" for row in confidence):
            story.append(Paragraph("Each interval describes pose recovery within 2 Å for a known binder "
                                   "at the listed site. See How to read pose confidence at the start of the report."
                                   + recovery_report.calibration_links(pose_recovery.panels_for(confidence)),
                                   styles["SmallDU"]))
        story += [recovery_report.pdf_table(confidence, table), Spacer(1, 8)]
    inventory = read_json(args.study / "inputs" / "compound_library_inventory.json")
    inventory_rows = inventory.get("compounds", inventory.get("entries", []))
    inventory_by_id = {str(x.get("compound_id")): x for x in inventory_rows}
    display_names = {}
    compound_results_by_id = {record["compound_id"]: record for record in compound_results}
    report_compounds = compounds or [{"compound_name":args.study.name,"compound_id":""}]
    report_items = []
    for compound in report_compounds:
        cid = str(compound.get("compound_id", ""))
        sites = compound_results_by_id.get(cid, {}).get("sites", [])
        if len(sites) > 1:
            for site_position, site_result in enumerate(sites, 1):
                site_name = str(site_result.get("site") or "")
                suffix = site_name.split("_", 1)[1] if "_" in site_name else ""
                site_number = int(suffix) if suffix.isdigit() else site_position
                item = dict(compound)
                item.update({
                    "_site_result": site_result,
                    "_site_number": site_number,
                    "_asset_id": site_result["asset_id"],
                    "_analysis_root": site_result["analysis"],
                })
                report_items.append(item)
        else:
            item = dict(compound)
            if sites:
                item.update({"_site_result": sites[0], "_asset_id": sites[0]["asset_id"],
                             "_analysis_root": sites[0]["analysis"]})
            report_items.append(item)
    for compound_index, compound in enumerate(report_items):
        cid=str(compound.get("compound_id", "")); inventory_row=inventory_by_id.get(cid, {}); name=report_compound_name(args.study, compound, inventory_row)
        display_names[cid] = name
        asset_id = compound.get("_asset_id", cid)
        site_number = compound.get("_site_number")
        site_suffix = f" | Docking site {site_number}" if site_number else ""
        caption_subject = f"{name}, docking site {site_number}" if site_number else name
        scope_text = screening_protocol_scope(
            protocol, summary_protocol_type, related_site_control,
            include_control_appendix=args.include_control_appendix)
        region_label = regions_by_number.get(str(site_number)) if site_number else None
        result_subject = f"Ligand: {name}{site_suffix}" + (f" ({region_label})" if region_label else "")
        story.append(Paragraph(escape(result_subject), styles["Heading2"]))
        if not full_study:
            story += [Paragraph(scope_text + " More favorable docking scores are more negative; RMSD and cluster population are separate measures.", styles["BodyText"]), Spacer(1,6)]
        site_result = compound.get("_site_result")
        if not compare_sites and (site_number or (len(report_compounds) > 1 and cid in compound_results_by_id)):
            ligand_result = dict(compound_results_by_id[cid])
            if site_number and site_result:
                ligand_result.update(site_result)
                ligand_result["docking_site_count"] = 1
                ligand_result["docking_site_label"] = f"Site {site_number}"
            story += [
                Paragraph("Summary of docking results", styles["Heading2"]),
                table(
                    single_compound_summary_rows(ligand_result, score_engine),
                    [2.55*inch, 4.15*inch],
                    compact=True,
                ),
                Spacer(1,8),
            ]
        compound_root = args.study / "compounds" / cid
        analysis_root = Path(compound.get("_analysis_root", compound_root / "pose_analysis"))
        panel = checked_cluster_figure(first(cluster_figure_root, [f"{asset_id}_panels_AB.png"]),
                                       SCREENING_CLUSTER_STYLE)
        plotted_cluster_path = cluster_figure_root / f"{asset_id}_panel_A_clusters.csv"
        cluster_figure_number = None
        if panel:
            cluster_figure_number = figure_number
            caption = (f"<b>Figure {figure_number}. Docking pose-cluster analysis for {caption_subject}.</b> "
                       "(A) Docking score versus symmetry-aware, no-fit heavy-atom RMSD from the lowest-energy "
                       "cluster representative in the receptor coordinate frame. Point area shows cluster population "
                       "on a logarithmic scale. (B) Representative structures from the highlighted clusters, using "
                       "matching cluster colors. Gray protein residues are within 5 Å of the displayed ligands.")
            if plotted_cluster_path.is_file():
                with plotted_cluster_path.open(newline='') as handle:
                    unavailable = [r for r in csv.DictReader(handle) if r.get('rmsd_status') == 'unavailable']
                if unavailable:
                    caption += (f" {len(unavailable)} representatives have no evaluable RMSD and appear "
                                "in the separate N/A strip, retaining their global energy ranks and colors. "
                                "N/A is not zero RMSD; different chemical states may lack a compatible atom mapping.")
            story += [KeepTogether([image(panel),Spacer(1, figure_gap(5)),Paragraph(caption,styles["CaptionDU"])]),Spacer(1, figure_gap(4))]
            figure_number += 1
        # This table is deliberately read from Panel A's exported data, not
        # re-derived from a different summary.  It therefore lists the same
        # maximum 20 clusters, scores, RMSDs, and population values as the plot.
        rows=[["Rank","Cluster","Docking score","RMSD (A)","Population"]]
        cluster_colors = dict(enumerate(RANK_COLOR_HEX, 1))
        if plotted_cluster_path.is_file():
            records=list(csv.DictReader(plotted_cluster_path.open(newline="")))
            records.sort(key=lambda r: int(r.get("energy_rank",999999)))
            for row in records[:20]:
                rank=int(row.get("energy_rank",len(rows))); cluster_id=row.get("cluster_id","NA")
                label=f"Cluster {cluster_id}"
                if rank in cluster_colors:
                    label=Paragraph(f'<font color="{cluster_colors[rank]}"><b>{label}</b></font>',styles["SmallDU"])
                rows.append([rank,label,row.get("best_energy_kcal_per_mol","NA"),row.get("rmsd_angstrom","NA"),row.get("pose_count","NA")])
        if len(rows) > 1:
            if full_study:
                table_heading = f"{caption_subject} · clusters in Figure {cluster_figure_number}" if cluster_figure_number else f"{caption_subject} · plotted clusters"
                supporting_tables.append(Paragraph(escape(table_heading), styles["Heading2"]))
            else:
                story.append(Paragraph("Clusters represented in the docking plot", styles["Heading2"]))
            (supporting_tables if full_study else story).extend(
                [table(rows, [.6*inch, 1.65*inch, 1.45*inch, 1.45*inch, 1.35*inch], compact=True), Spacer(1,8)]
            )
        cluster_path = analysis_root / "cluster_summary.csv"
        paired_manifest = read_json(cluster_figure_root / f'{asset_id}_paired_interactions.json')
        pairs = paired_manifest.get('pairs', []) if paired_manifest.get('schema') == 'docking-universal-paired-interactions-v1' else []
        paired_images = []
        for pair in pairs:
            output = assets_output / f"{asset_id}_paired_{int(pair['energy_rank']):03d}.png"
            if not combine_paired_interaction(pair, output):
                raise SystemExit(f"Current shared-legend interaction figure unavailable for {caption_subject}, cluster {pair['cluster_id']}.")
            paired_images.append((pair, output))
        paired_complete = bool(pairs) and len(paired_images) == len(pairs)
        if paired_complete:
            for pair, paired_image in paired_images:
                story += [KeepTogether([
                    Paragraph('Paired 3D and 2D interactions', styles['Heading2']),
                    image(paired_image),
                    Paragraph(f"<b>Figure {figure_number}. Cluster {pair['cluster_id']} representative for {caption_subject}.</b> "
                              'Both views show the same representative pose. The 3D ligand and border match the cluster color. '
                              + paired_contact_figure_note(pair['diagram']), styles['CaptionDU']),
                    Spacer(1, 6)])]
                figure_number += 1
            if paired_manifest.get('missing_clusters'):
                missing = ', '.join(str(value) for value in paired_manifest['missing_clusters'])
                story += [Paragraph('A verified 3D/2D pair was unavailable for cluster(s) ' + escape(missing) + '.', styles['SmallDU']), Spacer(1, 6)]
        if not paired_complete:
            story += [Paragraph("Paired interaction figures are unavailable for one or more representatives.",
                                styles["SmallDU"]), Spacer(1, 6)]
        if not full_study:
            story += [Paragraph("<b>Interpretation and limitations</b><br/>Docking scores are ranking estimates, not measured binding free energies. Rigid-receptor docking does not model induced fit. Cluster population and seed support describe computational convergence, not biological correctness. Protonation, tautomer, receptor preparation, and box choices can affect results. Experimental validation remains necessary.", styles["SmallDU"])]
            if compound_index < len(report_items) - 1:
                story.append(PageBreak())

    if full_study:
        story += [Paragraph("Interpretation and limitations", styles["Heading2"]),
                  Paragraph("Docking scores rank poses under the recorded conditions. Experimental validation is needed to establish binding affinity. "
                            "Cluster population and seed support describe convergence of the search. "
                            "Rigid-receptor docking holds the receptor fixed, and results can depend on protonation, tautomer selection, receptor preparation, and the search box.",
                            styles["BodyText"]), Spacer(1,8)]
    supporting_tables = pdb_inventory_section() + supporting_tables
    if supporting_tables:
        story += [Paragraph(f"{result_number + 1}. Supporting tables", styles["Heading1"]), *supporting_tables]
    methods_number = result_number + (2 if supporting_tables else 1)

    provenance = validated_report_provenance(args.control, has_docking)
    (assets_output / "software_versions_and_references.json").write_text(
        json.dumps(provenance, indent=2) + "\n"
    )
    version_check = provenance.get("control_to_new_run_version_check")
    compared_software = {entry["software"] for entry in version_check["entries"]} if version_check else set()
    displayed_software = [
        item for item in provenance["software"]
        if item["software"] not in compared_software
        and not (version_check and item["software"] == "fpocket")
    ]
    provenance_rows = [["Result element", "Software", "Version used"]]
    for item in displayed_software:
        provenance_rows.append([
            Paragraph(item["role"], styles["SmallDU"]),
            Paragraph(item["software"], styles["SmallDU"]),
            Paragraph(report_version_label(item["software"], item["version"]), styles["SmallDU"]),
        ])
    story += [
        *([] if full_study else [PageBreak()]),
        Paragraph(f"{methods_number}. Reproducibility, software, and references", styles["Heading1"]),
        Paragraph(reproducibility_summary(provenance, cavity, has_docking), styles["BodyText"]),
        Spacer(1,8),
    ]
    story += pdbfixer_report_note(provenance["receptor_preparation"], out, styles)
    story += protonation_report_note(provenance["receptor_preparation"], out, styles)
    story += reduce2_report_note(provenance["receptor_preparation"], out, styles)
    story += adfr_fallback_report_note(provenance["receptor_preparation"], out, styles)
    story += user_approved_removal_report_note(provenance["receptor_preparation"], out, styles)
    story += ccd_modification_report_note(provenance["receptor_preparation"], out, styles)
    if version_check:
        verdict = version_check["overall"]
        verdict_text = (
            "Checked: no software version differences detected. This does not establish identical docking outputs."
            if verdict == "SAME" else
            "Checked: software version differences detected."
            if verdict == "NOT THE SAME" else
            "Checked: software version comparison could not be fully verified."
        )
        story += [
            Paragraph("Protocol-to-screen software check" if protocol.get('control_status')=='not_performed' else "Control-to-new-run software check", styles["Heading2"]),
            Paragraph(f"<b>{verdict_text}</b>", styles["BodyText"]),
        ]
        comparison_rows = [["Software", "Protocol" if protocol.get('control_status')=='not_performed' else "Control", "New run", "Result"]]
        comparison_rows += [[entry["software"], report_version_label(entry["software"], entry["control_version"]), report_version_label(entry["software"], entry["new_run_version"]), entry["status"]] for entry in version_check["entries"]]
        story += [Spacer(1,6), table(comparison_rows, [1.65*inch, 2.15*inch, 2.15*inch, 1.25*inch], compact=True), Spacer(1,10)]
    story += [
        Paragraph("Additional software used for analysis and reporting", styles["Heading2"]),
        table(provenance_rows, [2.5*inch, 1.65*inch, 3.05*inch], compact=True),
        Spacer(1,6),
    ]
    story += scientific_reference_section(provenance["references"], styles)

    SimpleDocTemplate(str(out),pagesize=letter,leftMargin=.65*inch,rightMargin=.65*inch,topMargin=.6*inch,bottomMargin=.6*inch,title="Docking Universal report").build(keep_report_headings(story))
    print(f"PDF report: {out}")

if __name__ == "__main__": main()
