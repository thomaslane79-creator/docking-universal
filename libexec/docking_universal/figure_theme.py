"""Edit Docking Universal artwork here. Restart the app and regenerate the figures.

Keep this module data-only. Report caches track the settings each renderer uses.
Common applies to all formats. The other groups set defaults for the indicated
medium, whose native units differ (print points, pixels or PyMOL units).
"""


class Common:
    # Multipliers are relative to the reviewed artwork. A value of 1 retains it.
    text_scale = 1.0
    legend_scale = 1.0
    line_scale = 1.0
    marker_scale = 1.0
    spacing_scale = 1.0
    # Leave blank for native fonts. Otherwise use an installed family name.
    font_family = ""
    background = "#ffffff"
    ink = "#000000"
    heading = "#17212b"
    secondary = "#465560"
    outline = "#333333"
    axis = "#222222"
    # The first three colors also identify ranked clusters and their overlays.
    ranks = ("#d62728", "#1f77b4", "#d9a400")
    experimental = "#b638a0"
    other = "#b8c0c8"
    evidence = "#009e43"


class Recovery:
    first = "#095da9"
    any_pose = "#b64b08"
    axis = "#b8cad8"
    dark_first = "#78c3ff"
    dark_any_pose = "#ffae76"
    dark_axis = "#8093a5"


class Plot:
    dpi = 240
    reference_preview_dpi = 108
    pocket_size = (8, 7)
    cluster_size = (10.4, 7.7)
    control_pose_size = (11, 6.5)
    other_pockets = "#999999"
    other_clusters = "#777777"
    cluster_margins = dict(left=.14, right=.98, bottom=.10, top=.94, hspace=.12)
    pocket_margins = dict(left=.12, right=.98, bottom=.19, top=.9)
    axis_size = 19
    tick_size = 17
    note_size = 13
    pocket_score_size = 15
    pocket_area = 160
    ring_area = 295
    ring_width = 2.8
    edge_width = .7
    grid = "#b0b0b0"
    pocket_grid = "#e1e6ea"
    baseline = "#737373"
    grid_alpha = .22
    closest = "#008a45"
    unranked_pose = "#a1aab3"
    # Keep green reserved for ligand evidence. The palette extends automatically.
    pockets = Common.ranks + (
        "#a334b4", "#00a6bf", "#1a06f9", "#6b5a2e", "#e506f9", "#e495bb", "#f9067b",
        "#064af9", "#e4e195", "#f95e06", "#261f7a", "#7a1f40", "#9088f2", "#ef9b6c",
        "#f9ef06", "#a2c4d7", "#8d38fa", "#953804", "#eb4782", "#320495", "#06f9f9",
        "#fbf560", "#956c04", "#e619c5", "#f288ed")
    pocket_names = ("red", "blue", "gold", "purple", "cyan")
    ligand_sites = ("#228b22", "#00a6b2", "#f28e2b", "#9467bd", "#fa8072", "#008080", "#d9a400")
    mixed_site = "#f28e2b"


class Layout:
    # The same physical dimensions drive panel headings and PDF placement.
    width_inches = 7.0
    single_width_inches = 5.0
    max_height_inches = 3.6
    label_points = 11
    title_points = 9
    heading_bold = True
    caption_points = 8
    pdf_dpi = 300
    protocol_size_inches = (3.6, 2.72)
    panel_gap = .085
    pocket_height = 5.6
    pocket_margin = .22
    pocket_heading = .64
    pocket_key_size = 19
    pocket_marker = 11
    evidence_key_size = 16
    cluster_canvas = (16, 8.15)
    cluster_key_size = 16
    cluster_key_gap = .022
    cluster_slots = ((.022, .143, .495, .770), (.575, .171, .385, .714))
    pair_width = 2400
    pair_margin = 55
    pair_gap = 40
    pair_image_height = 810
    pair_diagram_ratio = .85
    pair_heading = 52
    pair_border_width = 10
    pair_border_radius = 38
    pair_badge_size = 42
    badge_ink = "#ffffff"
    pair_title = 38
    pair_legend = 34
    pair_legend_gap = 24
    pair_title_color = "#334a5a"
    pair_legend_color = "#243744"
    pair_dpi = 220
    evidence_labels = 80
    evidence_canvas = (4800, 2400)
    evidence_column = 1800
    evidence_key_column = 480
    # Each snapshot layout specifies canvas, cell and panel origins in pixels.
    snapshots = {
        1: ((2800, 1940), (2100, 1320), ((350, 140),)),
        2: ((7544, 2780), (3600, 2400), ((20, 60), (3860, 60))),
        3: ((7544, 5440), (3600, 2400), ((20, 60), (3860, 60), (1940, 2700))),
    }
    snapshot_labels = 168
    snapshot_captions = 120
    snapshot_border = 32
    snapshot_radius = 120
    snapshot_inset = .92
    snapshot_dpi = 440


class Scene:
    # PyMOL color names or 0xRRGGBB. Radii are display settings only.
    receptor = "gray70"
    extra_poses = ("cyan", "yellow", "salmon", "violet")
    site_sticks = "skyblue"
    site_ink = "gray20"
    inorganic = "orange"
    preview_transparency = .45
    preview_box_radius = .16
    preview_ligand_radius = .25
    preview_sphere = .35
    comparison_transparency = .65
    comparison_label_transparency = .70
    comparison_other_transparency = .25
    comparison_radius = .16
    comparison_label_radius = .17
    comparison_site_radius = .13
    comparison_label_size = 18
    comparison_site_size = 12
    interior = "gray80"
    protocol_site = "gray40"
    protocol_box = "orange"
    protocol_transparency = .10
    protocol_anchor_radius = .22
    protocol_site_radius = .14
    protocol_box_width = 3
    nearby = "gray60"
    structure = "slate"
    overview_transparency = .15
    cavity_transparency = .35
    group_transparency = .86
    cartoon_transparency = .12
    surface_transparency = .32
    evidence_transparency = .55
    selected_transparency = .62
    detail_transparency = .72
    overlay_transparency = .20
    ligand_box_radius = .13
    proposed_box_radius = .10
    box_radius = .08
    ligand_radius = .24
    evidence_sphere = .18
    evidence_radius = .38
    overlay_radius = .18
    pocket_label_size = 16
    evidence_label_color = "#125d32"
    ray_shadows = 0
    antialias = 2
    panel_pixels = (2400, 1800)
    default_pixels = (1800, 1400)
    default_dpi = 200
    pocket_detail_pixels = (2800, 2200)
    ligand_detail_pixels = (3200, 2200)
    supporting_ligand = "tv_orange"
    unspecified_pocket = "gray50"
    label_font = 7
    validation_reference = "gray75"
    validation_radius = .14
    overlay_pixels = (3600, 2400)
    overlay_dpi = 440
    detail_dpi = 480
    trim_dpi = 220
    live_contact_radius = .12
    live_box_radius = .22
    live_ligand_radius = .32
    live_marker = "purple"
    live_marker_label = 14


class Surface:
    """Fixed, comparable scales for the two receptor surface views."""
    # Reserve white for the hydrophobic overlay. Zero potential stays gray.
    potential = ("#b83c4b", "#929599", "#315d9c")
    potential_limit = 10.0  # kT/e
    hydropathy = ("#06797c", "#f6f5ef", "#b45b06")
    hydropathy_limit = 4.5  # Kyte–Doolittle
    hydrophobic = "#ffffff"
    ligand_color = Common.evidence
    ligand_transparency = .46
    ligand_qm_colors = ("#9a1634", "#df5043", "#f6ad82", "#f7f7f4", "#97c9e6", "#347cb2", "#173674")
    ligand_qm_limit = .5  # volts
    ligand_qm_transparency = .24
    receptor_transparency_in_pose_review = .40
    receptor_transparency_with_ligand = .68
    panel_pixels = 3200
    dpi = 600
    height_inches = 3.5
    key_points = 7.5
    # Smooth the edge of the display mask at the mesh scale, independent of DPI.
    mask_radius = .16  # Å
    lighting = dict(ambient=.43, specular=.165, shininess=38, direct=.32, reflect=.32,
                    ray_trace_mode=1, ray_trace_gain=.03, ray_trace_color='gray45')


class Contact:
    # Entries are (legend text, color, dashed in live 3D).
    styles = {
        "hydrogen_bond": ("Hydrogen bond", "#477ec7", True),
        "hydrophobic_interaction": ("Hydrophobic contact", "#009b49", False),
        "pi_stack": ("π–π stacking", "#33cccc", True),
        "salt_bridge": ("Salt bridge", "#d89200", True),
        "pi_cation_interaction": ("π–cation", "#b46bd3", True),
        "water_bridge": ("Water bridge", "#749dff", True),
        "halogen_bond": ("Halogen bond", "#ce55bd", True),
        "metal_complex": ("Metal coordination", "#777777", True),
    }
    residue_colors = ("#743bb5", "#8c9aa8")
    label_size = 40
    leader = "#252525"
    connector_width = 5.0
    leader_width = 1 / 450  # fraction of the rendered width
    badge_radius = 10
    badge_padding = (11, 9)
    preview_dash_width = 2.0
    preview_dash_gap = .25
    preview_sphere = .20
    preview_radius = .16
    dash_width = 3.0
    dash_radius = .085


class Diagram:
    text_size = 10
    line_width = .9
    residue_scale = .7
    label_padding = (1.4, .8)
    label_radius = 1.1
    label_width = .35
    legend_size = 13
    legend_color = "#355a93"
    legend_background = "#f7f9fd"
    legend_border = "#d9e2f3"


class Gui:
    title = 13
    subtitle = 10
    axis = 15
    score = 12.5
    legend = 11.25
    compact_axis = 11
    compact_score = 10.5
    compact_legend = 10
    legend_row = 22
    radius = 5
    selection_radius = 8
    ring_radius = 13
    removed = "#6e2c91"
    removed_background = "#f3e8fa"
    obstruction = "#a85b00"
    obstruction_background = "#fff1b8"
    supporting = "#66727d"
    alternate_common = "#687984"
    alternates = ("#187eb8", "#bd5724", "#8461ba", "#368366")
    click_outline = "#466a87"
    export_gap = 28
    export_text = 22
