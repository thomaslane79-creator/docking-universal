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

## Keeping the reference current

These examples come from verified 1SWE and 1STP QuickVina-W exports and the 2R8N pocket review. The same production renderer builds each figure type. Re-export can reuse a saved image only when its style receipt matches the current revision. That receipt identifies the layout and verifies the image bytes. A renderer change requires a revision update to invalidate earlier artwork. [Shared layout code](../libexec/docking_universal/report_figure_layout.py)

After approving a shared style change, update the compositor and its [shared layout revision](../libexec/docking_universal/report_figure_style.py). Re-export the affected figures from retained results, review a fresh report and a saved-results export, then replace the images here. Portable protocols created with the shared renderer retain the pocket panels or paired control inputs needed to recompose their figures. Older bundles with a current verified pocket composite can still display it. A superseded composite requires the original study to regenerate it. Opening a saved PDF displays the historical export as it was generated.
