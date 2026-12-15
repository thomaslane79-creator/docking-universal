# Report figure reference

Use these examples to check the current report layout. Figure numbers depend on the study and the sections it contains. Match the figure by its title.

## Candidate pockets and docking-region selection

The score plot and receptor view share pocket colors. The pocket labels appear in rank order in one row when they fit. When present, the green site ring and the aligned ligand sticks are identified in the shared legend below the panels. Scores use one decimal place. Selected docking boxes have their own figure.

![Candidate pocket scores and matching receptor surfaces](assets/report-figure-reference/pocket-overview.webp)

The evidence section lists the PDB IDs beside their candidate regions. The linked Matching PDB structures table records each retained PDB entry, ligand, protein match, and region assignment in full, control, and screening reports.

## Selected docking regions

Approved boxes appear together on the receptor. Their pocket colors match the candidate figure where a prediction exists. Reports also show approved ligand-defined regions when prediction is disabled. The full report presents the deposited ligand first when an experimental reference is available, then the control redock, the screening-region evidence, and the screening results. If the control and screening scopes differ, the redocking search box appears in the control section.

![Approved docking boxes on the receptor](assets/report-figure-reference/selected-regions.webp)

## Control pose recovery

Panel A gives the lowest energy and lowest experimental RMSD for each plotted cluster. The two values can come from different poses. Panel B shows the lowest-energy representative from each highlighted cluster. The legend and table share the cluster colors, and the table lists both minima for every retained cluster. The standalone control and full study reports include this figure. Screening reports open with the deposited ligand’s interaction reference when available, followed by the pocket predictions and approved docking regions.

![Control cluster minima next to their corresponding 3D representatives](assets/report-figure-reference/control-clusters.webp)

## Screening clusters

The plot and 3D overlay use matching colors for the highlighted clusters. Point area follows the same logarithmic population scale as the control plot. The legend is below both panels and includes pose counts.

![Screening cluster plot and 3D overlay](assets/report-figure-reference/screening-clusters.webp)

## Paired 3D and 2D interactions

The 3D ligand uses its cluster color. The 2D diagram uses black carbon bonds and standard atom colors. The shared legend identifies the interaction types shown. The standalone control report shows the experimental pose and a pair for each highlighted control cluster. When the two minima belong to the same cluster, the pair shows the lowest-RMSD pose and identifies it as part of the lowest-energy cluster. In screening reports, the experimental reference shows the deposited ligand pose without a panel letter or colored outline.

![Matching 3D and 2D views with one shared interaction legend](assets/report-figure-reference/paired-interactions.webp)

## Editing the style

Edit [figure_theme.py](../libexec/docking_universal/figure_theme.py) in the copy of Docking Universal you run. Restart the app or launch a new command, then regenerate the report or export. The control, protocol, screening and full study reports use the same settings as their corresponding standalone figures. The interactive graphs and PyMOL views also read this file.

| To change | Edit |
| --- | --- |
| All text, legend size, line weights, markers or spacing | `Common.text_scale`, `legend_scale`, `line_scale`, `marker_scale` or `spacing_scale` |
| Fonts, background, text and ranked colors | `Common` |
| Axes, grid, scores, pocket and ligand-site palettes | `Plot` |
| A/B labels, panel proportions, borders, legends, PDF headings and captions | `Layout` |
| Receptor, surface, stick, box and saved 3D view settings | `Scene` |
| Interaction names, line colors, residue boxes and leaders | `Contact` |
| 2D interaction drawing and standalone key | `Diagram` |
| Interactive graph, warning markers, alternate conformations and image export | `Gui` |

For example, set `Common.legend_scale` to `0.9` to make legend text ten percent smaller. The general text scale and legend scale multiply. Use six-digit hex colors for the shared palette. When renaming a pocket color, update the corresponding `Plot.pocket_names` entry used in text descriptions. Native molecular views use their own available fonts and units. Explicit export settings such as transparent backgrounds still take precedence.

The drawing helpers translate those settings into each graphics library’s units. The [layout module](../libexec/docking_universal/report_figure_layout.py) assembles panels, and the [figure builders](../libexec/docking-universal-report-figures.py) select what appears. Styling does not change the saved coordinates, measurements or rankings.

## Keeping the reference current

These examples come from verified 1SWE and 1STP QuickVina-W exports and the 2R8N pocket review. Renderer fingerprints include the effective settings used by each layer. A title change can reuse the 3D panel. A contact color change invalidates the paired 2D and 3D artwork. If a portable protocol lacks the inputs needed to rebuild a panel, regenerate from the original study.

Check a new report and a saved-results export before replacing these reference images. Existing PDFs, images and saved PyMOL sessions retain their original appearance.
