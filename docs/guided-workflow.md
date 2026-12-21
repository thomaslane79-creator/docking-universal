# Guided studies

## Inspect inputs before preparation

The regular **Study setup** interface shows a molecule list and its 2D chemical
drawing. The list includes the loaded receptor, its individual non-water
components (identified by chain and residue), and compounds already read into
the screening library. Common supporting components are filtered out by default;
**All components** reveals them in the same list and 3D overview. This includes
known salts/additives, detergents, sugars, porphyrin cofactors and metal ions.
Unclassified molecules stay visible, and an explicit deposited **SUBJECT OF
INVESTIGATION** annotation takes priority over the filter. A tooltip explains
each component's display classification; none establishes inhibitor/agonist
activity or changes the molecular input. Revealed supporting components remain
selectable for inspection and explicit bound-reference use.

Choose an entry, then use **2D + 3D window…** to see both
views side by side. Closing the window returns the same selected entry and its
2D drawing to the form. **Molecules…** on the toolbar opens this paired window
from any stage; screening also has **View selected compound in 2D + 3D…**.

Choose **Loaded receptor / whole structure** to see the visible deposited ligands
with the receptor. Click a ligand in that 3D overview to select its exact chain/residue
in the shared list and 2D drawing; the overview stays available for further picks.
Choosing an individual component from the list shows that ligand with its receptor.
The selected ligand's carbon atoms are cyan; other components remain orange.
Picking preserves your camera and leaves the reference choice unchanged until
you use **Use as bound reference ligand**.
Uncheck **Show receptor** to inspect that same bound conformation alone. Local
screening coordinates are shown separately because they are not a docked pose in
the receptor's frame. Closing restores the previous scene and camera. The 2D view uses the
loaded mmCIF's component atom/bond definitions when sufficient, or the selected
compound's local chemical connectivity. Missing or unsupported chemistry is
reported rather than guessed. A compound's 3D view requires supplied 3D
coordinates; the inspector does not generate a new conformer automatically.

You may also add a local SDF/MOL file or pasted SMILES to this inspection list.
No PDB lookup is required. Browsing does not change the study's input choices.

For a component of the current receptor, **Use as bound reference ligand**
selects its exact chain and residue in the existing ligand-guided/control
workflow. The redocking checkbox keeps your current choice; selecting a
reference does not start preparation or docking. The exact draft reference is
shown in the molecule heading; there is no separate bound-ligand dropdown. It is
restored after reopening only while its source file still matches. Existing
retained/active setups cannot be changed through this action. Screening compound
checkboxes are independent and remain unchanged.

## Development preview: review receptor preparation changes

This two-stage flow is currently validated in a private Mac development build,
not the working installed application or native Windows/Linux. First review
coordinate-based site proposals and approve the docking regions. Parameterization
is a separate action, so an unresolved receptor does not hide its sites.

**Review an explicit receptor-model change…** lets you inspect deposited
alternate-location labels/occupancies or specify exact component exclusions.
The labels A/B are not quality grades. Exclusion changes the scored receptor
and is not recommended; standard-amino-acid exclusions need an additional
acknowledgement. Preview shows changes and distances to the selected boxes.
Nothing is applied until you acknowledge the current preview and explain the
choice. Editing any choice requires a new preview.

The new derivative receives strict preparation without additional automatic
repairs or omissions. Original files and earlier failures remain intact. Even
after success, box review, the saved protocol, screening and reports retain the
model-change warning. Passing preparation does not show that the model or pose
is correct. Missing backbone construction and sequence gap filling are not
performed by this review step. See [tested behavior and limits](preparation-review-20261025.md).

## Desktop site discovery with a bound ligand

**Starting point for site review** chooses initial guidance, not the final
docking location. During review you can select one or more regions, including
sites elsewhere supported by related structures or optional pocket prediction.

When distinct regions have experimental ligand evidence, the desktop
suggests them together and identifies an example ligand for each. It ranks
input or matching-protein observations ahead of homolog evidence, then shows
the best retained protein alignment within an evidence level. Choose
**Dock both** to approve both regions, or **Review sites** to inspect and
adjust the selection. **Select all experimental sites** restores the suggested
set before approval. The method and engine settings apply to each approved
site. In Results Review, **Best pose per site** shows each site's leading pose.

Choose **Selected bound ligand** for its experimental site. Optionally enable
**Also run P2Rank to look for other pockets?** and leave the detector
at **P2Rank** to explore alternatives on the prepared receptor with the ligand
removed. Prediction does not dock anything or select/approve a site. The exact
input-ligand region is retained separately, without a prediction score or an
extra independent-evidence count. Effectively identical boxes share provenance
instead of becoming duplicate choices.

The related-public-PDB search is a separate checkbox, also available for a
known-ligand control. Turn it off for local-only site review. A recorded input
PDB entry is excluded from new related-entry evidence; unavailable entry IDs
are not guessed from filenames. Online failure/partial coverage is disclosed,
not interpreted as proof that no ligand evidence exists.

Without running P2Rank, qualified related-structure ligand locations can still
provide independent selectable boxes. A transferred ligand must place a heavy
atom within 4 Å of a heavy atom in the input receptor. Overlays outside this
range remain in the evidence audit and cannot create a selectable site.
Select these L# regions in **Review &
decide**, alone or alongside the input ligand site; a prediction score is not
required. If overlapping boxes contain the same input ligand and the extra
box is supported only by transferred poses that clash at one predicted
pocket, those overlays appear as warnings on the predicted pocket. The
existing search box stays in use. Only regions you explicitly approve proceed
to the next step.

The interface marks the recommended choices explicitly: experimental-ligand
redocking when a suitable control is available, related-public-PDB evidence
lookup with internet access, and optional P2Rank for additional-site review.
These labels do not turn options on automatically or approve any boxes. You
can still skip redocking (explicitly exploratory), use local-only evidence,
or use the known ligand site without running P2Rank.

These analyses are independent checkboxes, not a list of every possible
configuration. **Redock experimental ligand** controls pose-recovery testing;
leave it unchecked to create an exploratory protocol. **Search related public
PDB structures** controls online site evidence, and **Also run P2Rank to look
for other pockets?** controls extra prediction. Related-structure ligand boxes
remain selectable with P2Rank off. Turning redocking off preserves the chosen
ligand site. **Study source** separately chooses a new structure or reuse of a
saved protocol. Recommendation labels guide choices without changing defaults:
PDB lookup starts on; redocking and additional prediction remain explicit opt-ins.

For controls, prepare and gather evidence first, approve one or more sites,
then run the reviewed control. Only its tested site/receptor/engine/settings
can receive control authority. Other selected sites or receptor states remain
explicitly exploratory and require separate exploratory protocol approval.
Reopening a study does not rerun preparation, lookup or docking. Imported
protocols remain locked; they are not silently expanded with new sites.

For the two starting cases, see [bound-ligand and ligand-free workflow examples](workflow-examples.md). Runnable inputs and direct public-command tutorials are included under `examples/tutorials/` in the repository.

`docking-universal run` is the recommended entry point for a complete study. It organizes the composable preparation, docking, clustering, interaction, and rendering commands without hiding their files or assumptions.

AutoDock Vina, QuickVina-W, and AutoDock-GPU (AD4) hold the prepared receptor fixed during docking. Ligand torsions and independently prepared ligand conformers may still be sampled according to the engine-compatible ligand representation. The optional Vina + Boltz-2 + GNINA ranking can add poses from an independently predicted protein–ligand complex. One MOL (V2000/V3000), a single/multi-record SDF, or a folder containing SDF and MOL files can be processed, with failures and outputs isolated by compound. In the GUI use **File…** or **Folder…** under screening. MOL is one molecule per file; use SDF for multi-molecule libraries. Input extensions are case-insensitive. Imports preserve typed chemistry and original-source provenance; normal protocol-driven ligand preparation occurs afterward.

Batch processing attempts every independent compound by default. Successful outputs and reports are retained, but the command returns a nonzero final status if any ligand preparation or docking job fails, so automated callers cannot mistake a partial batch for complete success.

## Reuse a saved protocol in a new desktop study

Create a fresh study, then choose **Study setup → Study source → Use a
saved protocol**. Browse to a `.duprotocol` and choose **Review and import
protocol**. Review the target, scientific status, locked regions and settings,
then explicitly import. Verification checks the archive inventory and retained
input hashes; it does not establish that the scientific choices are correct.
Damaged, changed or unauthorized bundles are rejected. Existing studies cannot
be replaced by an import; create a new study instead.

The host saves a verified study-owned copy, so later screening/reopening does not
depend on the original bundle location. The prepared receptor, regions, engine,
ligand-preparation policy and search settings stay locked. Preparation and region
approval are inherited, not silently rerun or recorded as new decisions.
**Review imported settings…** remains available in Study setup. To change locked
scientific choices, create and approve a new protocol instead.

Continue to **Screen ligands**, read/select compounds, preview the workload and
choose an output folder. Exploratory protocols still require explicit
exploratory-use approval; importing does not turn them into control-validated
protocols. A saved AD4 protocol remains AD4 and still requires its supported
local engine installation; it is never silently switched to Vina. The bundle is
portable, but it does not install engines or dependencies on the receiving
machine. Reopen the study to review retained results, interactions, reports and
elapsed time without repeating docking.

## Choose compounds for screening

In the desktop screening step, **File…** reads SDF, MOL, CSV, TSV or XLSX locally;
**Folder…** reads an SDF/MOL folder. For a manually entered path, click
**Read/select compounds…**. Click a
row to inspect the input molecule's 2D structure; use its **Dock** checkbox to
include it. Inspection does not select it. **Select all valid** and **Clear
selection** are explicit batch shortcuts; invalid records stay visible and cannot
be selected. Once a library is read, nothing is selected until you check it.
Preview the selected workload, approve exploratory use if required, then choose
**Dock selected compounds**. Changing selection invalidates the previous preview.
Changing a source file requires reading/selecting again. Input records and file
hashes are saved in `inputs/ligand_library_review.json`; only selected compounds
appear in the docking inventory. This does not change locked protocol chemistry.
The unreviewed/all-compound path remains available for SDF/MOL, explicitly
labeled, as does the existing SDF/MOL CLI default.

For **CSV/TSV/XLSX**, the first nonempty row is the header. Choose the Excel
worksheet, then review the **SMILES column** and optional **Name / ID column**.
A recognized header such as `SMILES`, `isomeric_smiles` or `canonical_smiles`
prefills the dropdown only: click **Use these columns** to approve it before any
compounds load. Every header is selectable, including duplicate/unnamed headers
identified by column number. Choose **None** for generated Compound numbers.
Changing a column or worksheet clears selected compounds and invalidates the
workload; approve the new mapping and select compounds again. No compounds are
selected by approval alone.

CSV uses commas and TSV uses tabs; quoted fields and UTF-8/BOM or UTF-16/BOM text
are supported. Excel cells must contain literal SMILES text: formulas (even with
cached results), numeric SMILES, dates, booleans and error cells are invalid.
Macros, formulas and external links are never executed. Blank rows are ignored;
nonempty rows with missing/invalid SMILES remain visible with a reason. Import
does not deduplicate molecules, generate conformations or change charge/stereo.
Only explicitly selected valid records are materialized into individual typed
SDF inputs for the existing preparation/engine workflow.

Original file hashes, worksheet, source row, submitted SMILES and approved column
positions are retained in the review ledger and selected compound inventory.
The selection fingerprint includes the mapping: a changed file or mapping is
rejected before launch and again before materialization, including after a host
restart. The CLI can consume the same reviewed selection JSON with
`--ligands table.csv --ligand-selection selection.json`; it will not guess/approve
table columns on an unattended run. Interactive terminal file pickers remain
SDF/MOL-only; table mapping is available in the desktop or the host review API.
Tables must be opened individually, not as a mixed-table folder. Only `.xlsx`
is supported (not legacy `.xls` or `.xlsm`); worksheets are imported one at a
time. Limits are 100,000 data rows, 4,096 columns, and 128 MB of file/uncompressed
Excel XML. These bounds and pagination do not imply unlimited-memory streaming.

The compound table defaults to **50 records per page**. Choose 25, 50, 100 or
250 rows, use Previous/Next, or enter a page number. Dock selections persist
across pages; the selected count and workload include the entire library, not
just the visible page. Select all valid and Clear selection also cover all pages.
Page navigation alone does not alter a selection or invalidate its workload.
The scientific host initially indexes the full local library, then reuses bounded
review/2D caches while browsing. File-change guards protect preview reuse, and
full source hashes are checked again for workload and launch. Initial loading
still depends on library size and chemistry; pagination is not unlimited-memory
streaming. Library indexing runs off the GUI thread with visible read feedback.

The library's 2D preview, formula and charge describe the **submitted input**,
not a structure recalculated at the protocol pH. During screening, ligand-state
preparation considers protonation and tautomers using the locked pH before
generating/preparing starting conformers for docking. The input drawing is not
silently replaced with a single supposedly definitive pH-dependent state.

While screening runs, the existing activity area shows the current compound,
preparation/docking/analysis phase, site and repeat/seed when docking, and report
generation. Docking output counts are compared with the **initial planned** job
count; chemical-state enumeration can change the actual count. Phase messages and
written files do not prove scientific success or whole-run completion: the
supervised process's final status and retained failures remain authoritative.
Some searches/rendering phases can be quiet; elapsed time is not proof of
progress. Logs remain available for diagnostics. These worker phase records are
available for newly launched runs; an already running process is not restarted.

**Screen ligands** also keeps the latest screening's total elapsed time after
completion and reopening. This is supervised wall time for preparation, docking,
analysis and reporting together. Running time continues to update; older jobs
without usable timestamps explicitly show that the duration is unavailable.

Screening options include brief explanations beside their controls.
**Representative clusters** sets how many lowest-energy distinct pose groups per
compound receive detailed output, using each group's lowest-energy pose; it does
not limit the number of compounds or total retained poses. **Pose-clustering RMSD**
uses symmetry-aware heavy-atom RMSD in the receptor frame without realignment:
smaller values separate more groups and larger values merge more. The default is
1.5 Å. The GUI offers **Tight (1.0 Å)**, **Default (1.5 Å)**, **Loose (2.0 Å)**,
and **Custom** with an editable number. The number stays visible; editing it
updates the category, and saved/custom values are restored without rounding
them to a preset. Tighter means more separate pose groups, not more accurate
docking. Explicit saved choices remain unchanged. This distance is not RMSD to an
experimental pose or the separate pose-recovery acceptance threshold. Analysis
choices affect post-docking outputs, not the docking search itself. These
controls apply to the next screening analysis. Changing them does not
automatically regroup or rewrite completed results; a separate retained-output
reclustering action has not yet been implemented. Reports retain the numeric
cutoff actually used for their analysis, not a later GUI selection.

## Default or custom ligand ensemble

The interactive `docking-universal run` command is sufficient for ligand-state and conformer configuration; users do not need to call the standalone ensemble script. The recommended path uses pH 7.4, three conformers per chemical state where the selected tier does not specify otherwise, deterministic seeded ETKDG generation, MMFF94 with UFF fallback, a 0.75 A conformer-pruning threshold, tautomer enumeration, and Gasteiger charges.

The current MMFF94/MMFF94s/UFF ligand minimization uses a **vacuum-energy model**,
without explicit solvent or an implicit-water term. Its energy ranks starting
conformers within the same chemical state; it is not a solution free energy or
a docking/binding-affinity score. pH-aware state enumeration does not make this
geometry minimization solvent-aware. Docking subsequently applies the selected
engine's separate scoring function in the receptor environment.

An opt-in solvent-aware preparation method is being evaluated in an isolated
[paired benchmark](conformer-ab-benchmark.md), with a substantial runtime cost.
It is not yet a production GUI/CLI backend or an automatic recommendation based
on ligand size. Benefits with other scoring functions, including AD4 or smina,
would require matched validation rather than being inferred from Vina results.

Custom mode presents every ligand-ensemble setting used by the guided workflow: pH, conformers retained per chemical state, base seed, MMFF94/MMFF94s/UFF selection, RMSD pruning threshold, tautomer enumeration, and charge model. Exploratory mode also presents the number of independent docking seeds. During control calibration, a custom conformer count overrides the count in the chosen tier while seed count, exhaustiveness, and retained docking modes remain tier-controlled. The resulting values are written into the protocol and screen manifests.

Approved-protocol screening intentionally does not permit these values to be changed: it reads them from the passing target-locked protocol so unknown compounds are prepared consistently with the control.

## Choose the scientific pathway first

### Bound-ligand control

Use the control pathway when a trustworthy experimental protein–ligand complex is available. The ligand identity and chemistry are verified, its experimental coordinates are withheld from conformer generation, and independent poses are redocked across recorded seeds. A protocol is approved only if the configured pose-recovery and repeatability rules pass.

After the quick diagnostic, interactive calibration offers **guided incremental calibration** or **manual tier selection**. Guided mode interprets the current sampling, ranking, and seed evidence, then proposes the next least-complex informative tier. It stops at the first reproducible pass and records the full escalation history. Manual mode tests only the selected settings and explicitly makes no claim that a cheaper protocol would work.

Calibration time can vary substantially with ligand flexibility, box size, engine, and hardware. After the first completed tier, the guide reports an empirical estimate for each later tier based on the observed time per docking job on the current machine. This estimate is advisory; it does not include all rendering or system-load variation.

```bash
docking-universal run control --complex complex.pdb --out control_study
```

The interactive guide explicitly offers **Download from RCSB by PDB ID**, **Choose a local PDB graphically**, or **Enter an exact local path**. macOS uses Finder; graphical Ubuntu sessions prefer Zenity/GTK and use Tk as a fallback. These inputs deliberately mean different things. Both local options use exactly the selected file and never guess among prepared receptors and generated copies. The download option uses the canonical RCSB entry cached in this study or retrieves it. Downloads are stored under the study's `inputs/` folder with a source URL, retrieval time, and SHA-256 record. Manual paths remain available for headless Linux, Docker, remote shells, and automation. For unattended use, supply the ID with `--complex` and add `--download-pdb` explicitly.

This is a retrospective target-specific check. Passing it supports transfer of the recorded search settings; it is not broad validation of the scoring function.

Unless `--out` is supplied explicitly, a completed control study is named `control_<PDB>_<ligand>_<YYYYMMDD_HHMMSS>` (for example, `control_1HVR_XK2_20260811_143025`). A `control_pending_...` folder is used only while the interactive ligand decision and control are unfinished. After completion, the runner applies the final scientific name and updates retained absolute paths so its approved protocol can be resumed later. User-supplied output names are never rewritten.

### Protocol-based screen

Use `docking-universal screen` to dock unknown compounds with a reusable `.duprotocol` bundle. The bundle contains the internal protocol record, locked receptor PDBQT and docking-box configuration, a manifest, and the supporting evidence available for its protocol type. It preserves the previously determined target-specific choices—receptor preparation, selected pocket and docking box, ligand-ensemble policy, exhaustiveness, independent seeds, requested pose count, and energy range—so new compounds use the same settings. Control-validated bundles carry the control status, completion date, control ligand, recovered-pose RMSD and threshold, and control-to-new-run software comparison. Ligand-guided and site-guided bundles remain explicitly exploratory and require user authorization when reused.

In an interactive run, omitting `--protocol` opens a guided choice for a `.duprotocol` bundle or exact bundle path. The bundle is extracted safely, every retained file hash is verified, and its recorded scientific authority is checked before use. The receptor and box hashes must still match. Inputs can be one SDF, a multi-record SDF, or a directory of SDF files.

When `--ligands` is omitted during an interactive desktop run, the guide offers Finder on macOS or Zenity/Tk on Ubuntu for a single SDF. It also retains exact-path and SDF-directory choices for portable or batch use. The same chooser is used when continuing directly from a completed control into unknown-compound screening.

```bash
docking-universal screen \
  --protocol target_control_20260818_120000.duprotocol \
  --ligands compounds.sdf \
  --cluster-rmsd 1.5 \
  --out approved_study
```

This workflow runs the protocol's independent conformers and seeds, retains every pose, clusters poses at **1.5 Å receptor-frame RMSD by default**, and creates detailed outputs for up to three low-energy distinct clusters per compound. `--cluster-rmsd 1.5` makes the default explicit; the GUI uses the same default unless a saved user setting overrides it. If only one cluster is present, its lowest-energy representative is used. The separate 2 Å experimental-pose recovery threshold is unchanged.

### Ligand-free exploratory docking

Use the exploratory pathway when no suitable experimental control ligand exists. The guided workflow prepares the receptor, generates and reviews candidate pockets, and records the selected box before docking.

```bash
docking-universal run exploratory \
  --complex receptor.pdb \
  --ligands compounds.sdf \
  --out exploratory_study
```

The output is permanently marked `EXPLORATORY_NO_CONTROL`. Convergence across seeds can reveal whether the search repeatedly finds similar poses, but it cannot substitute for pose-recovery evidence or experimental validation.

The desktop starts with **P2Rank — primary** for predicted pockets and **AutoDock
Vina** for docking. In the method chooser, **Compare engines…** explains how
each program searches, whether the receptor moves, how poses are scored, and
when to choose it. Use **Compare rankings…** in screening to see which methods
rerank saved poses and which add new predictions.
When a local GNINA executable is available, **GNINA docking** can be selected
for an exploratory protocol. It performs an independent CPU search using a
fixed receptor. The results retain unitless CNNscore for pose ranking and the
separate minimized affinity for energy comparisons.

Use **Calculate QM charges…** to calculate partial charges for the molecule
being inspected. In the screening library you can also calculate charges for
selected compounds as a batch. For a retained pose, the calculation uses that
pose's coordinates. A 2D-only input gets a generated conformer. Calculations
run locally with PySCF and may take several minutes per compound. The charge
table records the geometry and the DF-RHF/6-31G* IAO method. The calculation
does not write to docking inputs.
Pocket prediction and docking are separate calculations: a P2Rank score is not
a docking energy. You may instead start review from a selected bound ligand,
and choose one or more evidence-backed regions before finalizing the protocol.
The terminal preparation route's automatic detector selection prefers available
P2Rank, otherwise fpocket; the selected detector and docking program are retained.
Advanced terminal region definitions also include a selected residue/group or
whole-protein search. These are not additional desktop dropdown choices.

The fpocket fallback has its own conservative/expanded/permissive settings and
eligibility threshold. Its documented retry from 0.10 to 0.0 expands the
available geometric hypotheses while retaining other filters; it is not a
P2Rank threshold or evidence of biological relevance. Scores and descriptors
must be interpreted using the detector that actually produced them. A predicted
pocket or an unattended box choice never provides pose-recovery validation.

Immediately before docking, a geometric preflight verifies that the chosen box contains receptor atoms. A mismatch stops before the engine is launched and usually indicates that receptor and box files from different preparations were combined. Passing this check establishes input consistency only, not that the selected region is a biologically valid binding site.

Interactive use lists each generated box with its source pocket and fpocket score. Candidates within 0.05 score units or 20% of the best score (whichever tolerance is larger) are marked as competitive. Before selection, the full exploratory and site-guided `create-protocol` pathways can open one unified PyMOL review containing every retained candidate. Pocket numbers, distinct colors, and descriptive object groups match the terminal list; each group records its fpocket score and priority, while its docking box can be toggled on for inspection without crowding the default view. The interface then waits for the user to select the numbered pocket/box. The automatic cavity-report figure shows all retained pocket hypotheses on the receptor before a separate figure records the chosen box. Use `--review-pockets` to request PyMOL review explicitly, or adjust `--cavity-mode`, `--max-pockets`, and `--center-mode` for a different cavity-search policy.

## Useful options

- `--plan-only` checks inputs, splits a library, and writes reports without docking.
- `--analysis summary` writes pose and cluster tables without representative visuals.
- `--analysis none` retains docking and score outputs only.
- `--representatives 3` controls how many distinct low-energy clusters receive detailed output.
- `--cluster-rmsd 1.5` sets the current workflow's heavy-atom RMSD clustering threshold to 1.5 Å.
- `--stop-on-error` stops at the first failed compound. By default the study records that failure and continues.
- `--non-interactive` requires all scientifically meaningful inputs on the command line and is suitable for recorded batch work.

## Output structure

```text
study/
├── inputs/compounds/          one authoritative SDF per compound
├── compounds/<compound_id>/   input-named 2D depiction, ensembles, preparation, every seed, scores, clusters
│   └── pose_analysis/         tables, selected SDF/PDB, PML/PSE/PNG, PLIP results
├── report/
│   ├── compound_summary.csv
│   ├── study_summary.json
│   ├── study_report.md
│   ├── <PDB>_<ligand-or-library>_<YYYY-MM-DD>_<report-type>.pdf
│   ├── report_figure_manifest.json
│   ├── run_details.md
│   └── index.html
└── study_manifest.json
```

`study_status` records scientific authority (`CONTROL_APPROVED` or `EXPLORATORY_NO_CONTROL`). `completion_status` independently records whether computation is planned, running, complete, or complete with warnings. Keeping these separate prevents a technically successful run from being mistaken for a scientifically calibrated one.

`report/run_details.md` consolidates the readable run record: what was found in the input PDB, every accepted SDF compound, the scientific mode, coordinate policy, receptor/box/protocol information, the observed or protocol-carried receptor-preparation path, seeds, job counts, calibration history, failures, and the locations of raw outputs and logs. The Markdown, HTML, and JSON study summaries also identify that preparation path.

The PDF report stage automatically generates numbered control and compound figures from retained pose, cluster, receptor, and protocol artifacts. A control-backed screen is divided explicitly into configured protocol, experimental control redocking, and ligand docking sections. The configured-protocol table contains only selectable options: docking program, preparation pH, starting shapes, independent repeats, starting seed and engine-specific search/output controls. Scoring-function identification belongs beside the best docking score in the results: an adjacent column in the overview and an adjacent row in each compound summary identify AD4 or Vina. Energy values remain in kcal/mol. Fixed defaults, derived values and approval/file metadata are not included in protocol options. Full technical details stay in the saved protocol and study files; actual AD4 grid dimensions belong with pocket geometry. The target and ligand labels appear only where they describe the corresponding evidence or docking result. The report shows the approved control figures and the recorded control date, ligand, PASS/REVIEW status, best-sampled RMSD, acceptance threshold, and locked pocket/box. Detailed artifacts and provenance remain in the `.duprotocol` bundle and retained study directory.

New-ligand results include the three top energy-ranked cluster representatives. Ligand chemistry comes from retained SDF files and PLIP calls come from retained XML; the report-figure manifest and per-diagram manifests record these sources and coordinate mapping. Filename-only provenance suffixes such as `_pubchem` and `_pubchem_<CID>` are not presented as part of a ligand's chemical name.

In Results Review, select a cluster in the pocket you want to compare and choose **Compare pocket reference scores…**. This runs additional docking using the retained screen's receptor, box, seeds and settings. It starts with the original ligand when that ligand belongs to the pocket, then docks each unique retained PDB ligand confirmed in the same pocket on the same protein or an exact sequence match. The comparison plots the best docking scores for clusters 1 and 2 against the scores of recovered references. A reference contributes its lowest docking score within 2 Å heavy-atom RMSD of the experimental pose in the receptor frame. Failed recoveries and ligands recovered below their top-scoring pose are listed. The comparison is saved with the study's analyses, and its reference range describes docking scores for known binders in that pocket.

**Try template-guided placement…** is an experimental analysis for a selected Vina pose. It looks for a chemically distinct deposited ligand already retained for the same pocket that contacts the study receptor and fits the approved box. The template picker ranks the fraction of both ligands covered by the shared scaffold. A candidate scaffold must contain at least 12 heavy atoms and cover at least 60% of each molecule. Atom identity, formal charge, bond order, complete rings and assigned stereochemistry constrain the match.

The picker identifies excluded **exact matches** to the prepared ligand. A different stereochemical or charge state with the same normalized connectivity gets a separate exclusion label. **Very high similarity** means the shared scaffold covers at least 90% of each ligand or their Morgan fingerprint Tanimoto score reaches 0.80 (radius 2, 2,048 bits, neutralized parent without stereochemistry). Identical heavy-atom connections with different bond orders also receive a warning. These flags highlight when a known pose may strongly influence the result. They do not change template ranking or establish binding.

Choose a template to generate eight query conformers fitted to the shared scaffold and refine them locally on the retained rigid receptor with Vina. The analysis checks box containment, protein proximity, severe overlaps, and scaffold displacement. It saves the best passing pose by local Vina energy, the selected independent pose, the template and the provenance record together in the study analyses folder.

### Screen a compound library against several receptors

Open **Study → Batch screening queue**. Check one or more receptor studies,
then choose a protocol for each. Select a row to see its structure, chains,
recorded receptor changes, and saved protocol details. **Set up a new protocol**
opens a separate study using the retained source coordinates or the prepared
coordinates if those are the only ones saved. The batch draft stays available
while you review and approve the new study.

Use **Related saved receptors** to narrow the local list, or **Search public
PDB…** to look up related entries by protein sequence. The public search asks
before sending the sequence. Choosing a PDB result opens a new study for
normal review.

Read the shared ligand library, select compounds, choose a results folder,
and preview the batch. Approve exploratory screening if the preview includes
exploratory protocols. Queueing creates one job per selected receptor and compound.

The queue runs one job at a time by default and shows each job's progress and
outcome. In the Queue tab, **Run two CPU docking jobs at a time** lets Vina jobs
from different receptor studies overlap. Each job uses one CPU thread and any
GNINA rescoring also runs on the CPU. Jobs from the same study and other
engines run one at a time.
Each job uses that receptor's finalized protocol and writes its results into a
separate subfolder. Select a completed job and choose **Open results** to review
its poses and contacts in the receptor study.
**Stop selected job** removes a waiting job from execution or cancels the active
job while retaining available outputs. Select a stopped or failed job and click
**Retry** to queue another attempt with the same approved protocol, compound and
ranking method. Each attempt has its own row and output folder. If the original
approval is no longer valid, review the protocol before submitting a new job.
**Pause after running jobs** lets active jobs finish and keeps the other
entries waiting. When Docking Universal
reopens, use **Resume queue** to start the remaining entries.

### Recognizing known ligands in a virtual screen

When the selected protocol contains experimental ligand chemistry, screening
checks each submitted docking parent after salt removal. It compares the input
reference and retained PDB ligands with direct evidence in the screened boxes.
The check runs locally, independently of the engine or template placement.
The marked status in Results Review and the experimental ligand table in
screening and full-study reports identify the reference and matching criterion.
The same thresholds apply as in the template picker. Exact identity uses the
recorded charge, bond orders and stereochemistry. Close analogues may share a
binding mode but can have very different affinities.

Warnings never remove compounds or change their scores. An unmarked compound
could have no suitable reference data. The screen manifest records the checked
references, matching evidence and any comparison issues. Older screens without
these checks cannot establish novelty.

### Reading the cluster plots and linked views

The cluster plot shows the **top 20 clusters by lowest energy**, or all clusters
if fewer exist. All markers are circles; larger area means more poses in that
cluster, not more compounds. The three best energy-ranked clusters are red,
blue and gold; the others are gray. This display limit is separate from the
three representatives receiving detailed interaction analysis by default.

For a **known-ligand experimental control**, each cluster circle combines its
lowest binding energy and lowest experimental RMSD. Those two minima may come
from different poses; the circle is a cluster summary, not necessarily one
actual molecular structure. The plot also always includes the actual globally
lowest-RMSD evaluable pose **at that pose's own energy**, even if its cluster is
outside the top 20. A green ring with a white gap identifies it. Its dot keeps
the top-three cluster color when applicable, otherwise gray; the legend uses
only the green ring for this role.

The corresponding control 3D overlay and linked 2D/3D review include the three
lowest-energy cluster representatives plus that exact globally closest pose
(up to four poses; an identical pose is shown once). The closest molecule keeps
its cluster's top-three color, otherwise green. The experimental reference is
magenta. The prospective/unknown-ligand plot instead measures RMSD from the
lowest-energy representative, **not** an experimental pose; its zero-RMSD point
therefore does not demonstrate experimental correctness. See
[pose clustering and representative analysis](pose-clustering.md) for the
full interpretation and retained output records. The default clustering cutoff
is 1.5 Å, separate from the 2.0 Å experimental-pose recovery threshold.

The GUI results overview identifies **Best energy (kcal/mol)** with an adjacent
**Scoring function** column. AutoDock Vina and QuickVina-W use Vina scoring;
AutoDock-GPU uses AD4. These energy scales are not interchangeable. The label
comes from each retained screening manifest, not today's engine selection;
missing historical identity is shown as **Not recorded**. Values remain model
estimates, not measured affinities.

Report headings identify the protein name and annotated fragment, structure accession,
and source species from the exact local PDB/mmCIF annotations. Source species is
not the expression host. Multi-protein structures retain chain-specific identity
and species; unavailable annotations are explicitly marked as not recorded.
New exploratory protocol bundles retain an identity snapshot for later reports.
No internet lookup is performed for these labels, and opening an older study does
not silently rewrite its completed PDF or bundle.

When no bound-ligand control is supplied, the report explicitly identifies
exploratory site selection rather than silently implying validation. Pocket
tables use the actual retained detector: P2Rank score/probability for P2Rank,
or fpocket-specific scores/descriptors for fpocket. Ligand-defined regions
without prediction say prediction was not requested; they receive no invented
detector score. Figures distinguish available hypotheses from the chosen
region and docking box. These are site-selection records, not pose-recovery
validation or proof of biological relevance. A preparation-only report has
no invented ligand-docking results. Missing historical evidence stays explicit,
never reconstructed or guessed from another detector.

Every automatically generated PDF ends with a reproducibility section that assigns each reported quantity or visual to the program that produced it and provides primary references. The section records whether receptor conversion succeeded with strict Meeko, used conservative PDBFixer repair before retrying strict Meeko, required the documented ADFRsuite compatibility fallback, or used an explicitly user-approved removal of unmatched components after safe attempts failed. If removal is approved, the PDF states that the receptor model changed and gives the number and classification of removed residues/components. Removal of any standard amino-acid residue is labeled a high-severity structural modification. A structured `receptor_modification_warning` object—severity, summary, removal counts, and mandatory review/control flags—is stored directly in `protocol.json` and the `.duprotocol` bundle. Protocol selection and every subsequent JSON, Markdown, HTML, and PDF screening report use that recorded warning; older compatible protocols fall back to deriving it from their retained inventory. The exact inventory, approval record, and raw preparation log remain in the study artifacts and portable protocol bundle. PDBFixer is not described as having modified a receptor unless retained preparation artifacts show that it ran. When it ran, the PDF gives a short summary of added and deliberately unbuilt atoms/residues and states whether that repaired intermediate entered the final receptor. Detailed changes remain in the retained `receptor/pdbfixer_audit.json`; portable approved protocols retain the audit as `control/assets/pdbfixer_audit.json`. Every control-backed new run includes a full comparison table for Docking Universal, Python, RDKit, MolScrub, Meeko, PDBFixer, and the selected docking engine. Matching reports state `Checked: no software version differences detected`; differences or unavailable versions are identified row by row. Additional analysis/reporting tools are listed separately. The same information and preparation record are written to `report/software_versions_and_references.json`.

At completion, the terminal prints the exact descriptive PDF path. The filename records the target, ligand scope, date, and report type. One to three ligand names are included directly; larger libraries use a bounded count such as `15-ligands`, while the full names remain inside the report and machine summary. If optional PDF dependencies or figure generation fail, the workflow retains its HTML/Markdown/JSON reports and prints an explicit warning with the PDF-generation error rather than silently omitting the PDF.

For multi-record SDF libraries, compound labels always come from each individual SDF record rather than the shared source filename. The PDF is published atomically only after every approved-style A/B panel and SDF-aware interaction diagram has been rebuilt successfully; a figure-generation failure cannot silently replace the approved report with raw fallback renders.

Each compound section also includes a compact 3D snapshot figure for up to the three lowest-energy distinct cluster representatives. The snapshots are labeled by energy rank, cluster ID, and the selected engine's score, with red/blue/gold borders matching the A/B cluster figure. They supplement rather than replace the overlaid A/B comparison and the chemically typed 2D interaction diagrams. When only one cluster exists, only its lowest-energy representative is shown at a readable size.

Report pagination is content-driven rather than one-artifact-per-page. Compound snapshot figures, compact interaction diagrams, and ranked tables flow into available page space while each figure/caption unit remains intact. This reduces avoidable blank space without shrinking tables below the approved readable typography or violating standard margins.

### Reading pose confidence

In **Results review**, choose a screened compound. The first estimate is for
the leading pose. The second is the chance that at least one of the listed
poses matches, including the first. Numbers next to the shortlist are pose
IDs in rank order. Sorting the table leaves that order unchanged. The dot
marks the estimate and the line marks its 95% confidence interval on a scale
from 0% to 100%.

The benchmark used known binders. A match required a physically valid pose
within 2 Å heavy-atom RMSD of the experimental ligand. A high estimate cannot
establish binding or predict affinity. The intervals describe uncertainty in
the estimated rate for similar cases. Results on new targets can differ.

The preliminary estimates cover Vina rescored by GNINA, with or without
Boltz-2, for P2Rank's first pocket or an input ligand site. Control redocking
uses the measured RMSD. Reports give the benchmark context once at the
beginning and list the estimates with the pose rankings. Re-export an older
report to include them when the saved study has sufficient ranking data.
See the [calibration notes](../validation/pose_recovery/README.md) for details.

### Heavy-atom RMSD and chemical-state mapping

Pose clustering uses symmetry-aware heavy-atom RMSD. Hydrogens are excluded because
their placement depends on protonation and preparation choices. During ensemble
generation, each parent compound receives stable heavy-atom map numbers that are
carried through protonation, tautomer, and conformer generation. This makes atom
correspondence explicit and avoids relying on incidental SDF atom order. States
with a changed heavy-atom scaffold are rejected rather than assigned an
unreliable RMSD. Chemical-state identity remains recorded alongside each pose;
cross-state comparisons are made only when the parent heavy-atom mapping is
unambiguous.

## Interpreting a completed study

Docking energy is a model score used for ranking under one protocol; it is not a measured binding free energy. A cluster supported by several seeds indicates repeatability of the search, not necessarily pose correctness. Review steric fit, chemical plausibility, protonation, interactions, alternative clusters, and relevant experimental evidence before drawing conclusions.

## Optional on-device assistant

With a macOS 26 or newer SDK, setup builds the assistant on Apple Silicon.
On macOS 26 or later, enable Apple Intelligence and let the system model finish
downloading, then use **Help → Ask Docking Universal…** in a study to try the
experimental assistant. It can explain
the current screen, general docking methodology, and where to find study
outputs. For example, ask about Vina’s limitations or what GNINA rescoring
means from any workflow screen. The assistant uses Apple’s on-device model
and requires no separate account. General help conversations are cleared when
the assistant window closes.

In **Results review**, select a compound and use **Ask with results** to add
its saved cluster summary to a question. The app displays the energy and
GNINA or consensus leaders and other leading clusters for up to three sites.
The assistant explains the displayed comparison. Each completed results-based
answer is saved as a separate text file under `assistant-analyses` in the
study’s app data directory. Use **Help → Saved assistant analyses…** to open
that folder. Each file records the selected results folder, question, saved
cluster summary, and interpretation. Raw docking files and coordinates stay
outside the assistant.

You can ask open-ended follow-up questions about a selected result. For example,
ask whether a known ligand from the same pocket would help interpret its score.
If the assistant proposes the experimental reference comparison, select
**Review proposed analysis…** and choose a retained ligand to start the run.
The app repeats the original settings for that pocket and saves both scores,
reference pose RMSD, and PLIP contact agreement in **Saved assistant analyses…**.
You can discuss the comparison in the same conversation. Other follow-up
questions can be discussed in the assistant with the information available.

**Help → Current screen help…** and the in-line **Explain…** links work on every
platform, including when the optional helper or system model is unavailable.

## Understanding Finalize protocol

Across the GUI, short summaries keep the controls readable. **Explain…** opens
the full local explanation in a separate window that can stay open while you
review the interface. Use Tab and Enter or Space to open these explanations
from the keyboard. Approval wording, privacy disclosures, current warnings and
exact selections stay visible in the main interface.

The Finalize protocol screen gives each setting a brief description.
**Settings guide…** and each **?** button open a reusable, modeless guide showing
current values and fuller definitions. Reading help does not change settings or
authorize anything. Defaults are starting values, not target-specific validation.
The live shapes × repeats hint is per chemical state and approved site; it is not
the full library job count or a runtime prediction. Review the actual workload in
the later screening step. Finalization packages the approved recipe; it does not
dock new ligands.

**Full deposited evidence…** opens the complete structure annotations and
component inventory. In Scientific Detail, **Full details…** opens the technical
event record in another window without changing your chosen detail level.
The inline ligand drawing, shared molecule list, 2D/3D window and explicit
**Use as bound reference ligand** action are unchanged by this presentation.

## Saving custom GUI images

Use **Save image…** in the main workspace or the 2D/3D review window. Available
choices include the current customized PyMOL view, the selected 2D diagram at its
original pixel resolution, and a clean side-by-side 2D/3D panel. The main workspace
also saves its interactive pocket-ranking plot. Static report figures are viewed
in the generated report, not in a separate GUI figure browser. Full
PyMOL has the same **Save image…** menu for its current 3D view.

Adjust orientation, zoom, residue labels, cartoon and contact visibility before
saving. The quick OpenGL 3D PNG uses the current native viewport resolution and appearance,
without Qt controls or PyMOL's object sidebar; active native selection markers
remain part of that appearance, so deselect them first if unwanted. Saving the
2D diagram uses its retained original resolution regardless of Fit/zoom and
omits clickable GUI outlines. Clean paired panels include the experimental or
docked coordinate basis and the color key for contact types currently shown in
3D; hiding a 3D contact type does not alter the retained 2D diagram.

Choose **3D PyMOL view — ray-traced PNG** for optional CPU ray rendering instead
of the quick OpenGL image. The paired window also offers **2D / 3D panel —
ray-traced 3D**; full PyMOL offers **Save image… → Ray-traced 3D PNG…**. Ray rendering
preserves current scene choices but may look different because it uses ray-traced
lighting rather than OpenGL. Labels floated in front of the OpenGL view can be
occluded by geometry in a ray image; inspect the saved result. It uses native viewport dimensions, not a larger
requested resolution. A busy dialog stays responsive and allows cancellation;
cancellation leaves the destination unchanged. The same live engine is used.

These local PNG exports contain context metadata and are presentation derivatives,
not newly generated scientific reports. They do not rerun docking/PLIP, modify
coordinates, approve a selection, or replace retained source files. Native-view
export does not add arbitrary output dimensions or vector formats.
