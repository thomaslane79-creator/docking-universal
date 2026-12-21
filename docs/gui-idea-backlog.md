# GUI idea backlog and implementation gate

### Known-ligand control review

The biotin walkthrough advanced to screening before showing experimental
pose recovery. Keep the completed control visible, show its measured RMSD
and report, and continue only when the user chooses to. Use the workflow
banner to point to the evidence for each decision.

The paired Dockey walkthrough also showed that its pose table exposes exact
contacts immediately. Put the retained per-seed RMSDs and links to the
original and lowest-energy PLIP views on the existing control review screen.
Show recorded contact distances and angles from the paired viewer. This
addresses evidence discoverability without adding docking or pose generation.

In screening Results Review, show the same retained measurements inline for
the selected pose, with interaction-type filtering. Clear the table when
there is no exact selected pose or the contact calculation is pending.
The compact-window replay showed that the preview and table compete for
vertical space. Give the table a resizable boundary and keep the initial
three contact rows visible. Offer export of the displayed pose and filtered
contact rows, matching the saved-evidence task verified in Dockey.

The PLK1 replay at 1280 × 800 exposed unreadable labels in the default
inline diagram. Narrow the workflow rail on small windows and place the
Results actions on existing rows. Fit the diagram beside a usable 3D
viewport, keep the first three contact rows visible, and respect the manual
divider. Verify at 1280 × 800 and 1280 × 720 with both side panels open.

The user approved optional donor and acceptor details inside the contact
row and a CSV for all ranked poses in the selected compound. Keep distance
visible when details are collapsed. The export identifies the site,
ranking basis, and any retained cluster representative separately.
Show predicted affinities in the all-pose table and CSV alongside the
energies and ranking scores. GNINA pK belongs to the scored pose. The
optional Boltz-2 pIC50 belongs to the ligand and site in the affinity pass.
Put the calibrated first-pose and any-of-the-top-three estimates and their
95% intervals on the leading cluster representative's row and in the CSV.
Use the same verified ranking as the pose-confidence chart and leave the
top-three endpoint empty when fewer than three representatives are retained.
Use approved pocket labels and stable run and retry names in Results Review
and exports. Keep the compact tables focused on cluster rank, ranking score,
and the two confidence endpoints. Offer source rank and other columns under
Details and keep the full CSV available in either view.
Keep the recommended box as the starting point. Use the existing explicit
site expansion preview for boxes that need to cover multiple retained ligands.

### Experimental binding-site suggestions

The user requested an automatic suggestion of all distinct sites with
experimental ligand evidence. Use verified observations within selectable
candidate boxes, with the existing site grouping and approval path.
Suggest considering all supported regions when the evidence is comparable.
Keep the highest-ranked pose per site visible in Results Review.

### Template similarity warnings (2026-12-20)

Gate 1. Results Review silently skipped identical ligands and left very
close analogues unmarked. The scaffold audit found that even the 12AZ and
12AV ligands share heavy-atom connectivity despite bond-order differences.
Flag identity and similarity in the existing template scan, picker and saved
comparison. Check exact-only, mixed and unrelated evidence, including on
reopen. Also check every screened compound against retained experimental
chemistry. An unmarked library hit on a known ligand could be misinterpreted
as a novel prediction. Test the compound list and exports with mixed inputs.
Keep the same docking and selection rules. No workflow is displaced.

### Pose recovery in Results Review (2026-12-19)

The user prioritized this after reviewing the family-held-out examples. A raw
ranking score can be mistaken for the chance that a pose matches experiment.
Use the existing results and report path to show the leading pose and cumulative
shortlist with uncertainty for supported methods only. Keep observed control
RMSDs separate. Test new and reopened runs, unavailable methods, and a single
opening benchmark explanation in combined exports. No change to ranking,
screening defaults or active benchmark jobs.

Status: active scope-control record, established 2026-09-24.

### Pocket reference score comparison (2026-12-17)

The user prioritized extending the existing single-reference comparison in
Results Review. Redock the retained original ligand, then dock unique same-pocket
PDB ligands from the same protein or an exact sequence match. Run serially with
the locked screening settings. Show recovered reference scores alongside clusters
1 and 2 and retain docking and pose-recovery failures in the comparison.

### Optional GNINA ranking for Vina results (2026-12-10)

The user prioritized trying GNINA after it improved first-cluster pose recovery
from 6 to 15 of 35 ligands on identical one-seed Vina poses. Add an opt-in
ranking for screening, with separate GNINA scores and exact representative
poses in Results Review. Validate against the local Apple Silicon scorer.
A larger cross-docking panel with audited training overlap will inform a
default and the manuscript claim.

The user approved default GNINA ranking for Vina screening on December 13.
Add a separate Vina and Boltz-2 option that scores each pose on the receptor
used to generate it. Keep the score type and exact pose and receptor pairing
visible in review. Validate the default, the combined run, and reopening
existing results. The full PoseX comparison continues in its original checkout.

On December 16 the user approved comparing predicted side chains with the
study coordinates in consensus review and adding affinity estimates to the
reports. GNINA pK is retained during the usual scoring pass. The separate
Boltz-2 affinity model is an optional local calculation.

### Native GNINA search and local GUI acceptance (2026-12-17)

Add GNINA docking as an optional exploratory program when a local executable is
available. Keep the established default and known-ligand control choices. A
native screening run preserves GNINA's pose coordinates and records its
CNNscore and minimized affinity separately. The local acceptance report
prioritizes broken workflows, failed processes and missing results, with
separate findings for explanation quality and layout.

Add **Calculate QM charges…** to molecule inspection before docking and to
retained-pose review. Individual and selected-library batch jobs run locally,
show progress, and retain per-compound failures and results. Use PySCF
DF-RHF/6-31G* with IAO charges on a documented 3D conformation. Changing the
charge model used by an engine requires a separate protocol decision.

### Guidance for choosing docking options (2026-12-13)

The user requested in-app coaching based on the paired benchmarks. Use the
existing site-selection explanation and add a compact ranking explanation
beside the screening control. Explain when reusing a pose pool is sufficient
and when an independent pose source may help. Score comparisons and runtime
measurements from held-out cases inform future defaults.

### Example-driven tutorial wiki (end-of-project deliverable)

The user wants a comprehensive, multi-chapter, example-driven tutorial covering all available
Docking Universal features after the workflow and interface are stable. Plan it
deliberately rather than treating an early draft as complete. Map the final
features and alternatives to reproducible example studies; cover setup,
scientific decisions, controls and protocol reuse, screening and additional runs,
2D/3D and PLIP review, reports, recovery, and interpretation. Include paths for
optional features and explain scientific limitations. Validate every demonstrated
step against the released interface and retained example inputs before delivery.
Use a wiki-style structure with a Start Here page, an example index, and linked
chapter pages for workflow stages. Give each reproducible example its own path
through the wiki, with inputs, decision points, and expected outputs. Use
different examples to demonstrate workflows, decisions, and edge cases. Keep
shared feature explanations, terminology, and troubleshooting on reference
pages that examples can link to directly.

Use the first fresh-input GUI acceptance run as the source for the first wiki
chapter. The [reference-study walkthrough](reference-study-walkthrough.md)
defines the evidence to retain and how to review it before publication.

### Compound lookup from the molecule inspector (future)

Let users look up the selected deposited component by its identifier to see
its name, structure, and source annotations. Keep deposited annotations,
external database descriptions, and inferred biological roles distinct. Make
any external lookup explicit and retain the exact chain and residue in the
inspector. Lookup should not change the chosen docking reference.

### Results Review window (2026-11-16)

User requested removing the separate detach option; Results Review remains in
the resizable workspace with its existing review controls.

### Progress refresh responsiveness (2026-11-16)

User prioritized reducing stutter during long runs. Progress-only updates refresh
status without rebuilding scientific tables; changes to decisions, artifacts,
job lifecycle or other study data still receive a full update. Large retained
state files still require loading, a separate performance limitation.

### Selected-run reports (2026-11-16)

User explicitly prioritized reporting across additional screening runs in one project.
Keep each retained run and its provenance independent. Offer individual reports,
one document with separate run sections, and an alphabetical combined report only
when the retained methods match exactly. Annotate each result with its source run;
poses and clusters remain separate rather than being pooled. Validate reopened runs, incompatible methods,
duplicate compound identifiers, source preservation and report selection. This
displaces optional GUI additions, not the scientific decision workflow.

### Site evidence and duplicate suggestions before charge surfaces (2026-11-07)

Current continuation: the user requests the other issues be fixed now. Finish
the native selected-pocket-table crash and remaining chronological GUI acceptance,
then consolidate near-identical site suggestions. Preserve the completed local
ligand indicators and recovery guidance. Template guidance and charge surfaces
remain behind these corrections.

Learning preference, 2026-11-08: explain each newly used program's purpose, why
it is appropriate, inputs/outputs and limits. Keep compact operational summaries
in the workflow and put the full teaching material in the existing separate
explanation windows. Development updates should also explain unfamiliar build
and diagnostic tools rather than only naming them.

2026-11-08 explicit grouping clarification: 95% was an example of obviously
duplicate boxes, not an agreed cutoff. Group when each box fully contains both
experimental ligands (including the special case of the same exact input
ligand). No overlap percentage defines site identity. Offer a previewed box
expansion to cover the ligands, keeping all original geometries and evidence;
the user chooses it before normal region approval. This is an explicitly
requested continuation of the demonstrated duplicate-site repair (gate 5).

2026-11-08 native walkthrough follow-up: the user reports unlabeled/inaccessible
PLIP switches and unreadably small internal PyMOL text after detaching. Actual
review shows contact controls hidden on the other tab, hyperlink legends without
checkboxes, and tiny object-list text beside readable Qt menus. Correct these
existing controls and screen scaling before the one-site consolidation (gate 4).
The workflow also exposed missing ADFRsuite version provenance blocking its PDF;
repair recording at preparation time without inventing historical versions.

The installed current 2D renderer now has its private Chromium dependency and
passes native same-pose diagram/residue/ligand-centering checks. Centering keeps
zoom unchanged, as explicitly clarified by the user. Older retained images stay
historical artifacts; the current-image acceptance used an isolated regenerated
copy. See [the renderer record](current-2d-renderer-2026-11-08.md).

Latest explicit order: fix the missing green ligand-evidence circles first,
then finish the generalized preparation-recovery GUI guidance and its acceptance.
Duplicate-site consolidation and the template/surface features follow those
repairs. The guidance must offer an actionable recovery for each recognized
failure, explain relevant tools and prior attempts, and state clearly when no
supported automatic remedy exists.

Implemented and installed in that order: the plot and both evidence interfaces
now include the retained input ligand, with matching table summaries and separate
local/related provenance. Generalized recovery covers every diagnostic category,
untried-method eligibility, actual tool roles and existing action destinations.
Native saved-failure review verifies expanded help, real early-failure diagnostic
loading, corrected-input navigation and cancellation without state changes.
See [acceptance and remaining broader GUI limits](gui-evidence-and-recovery-2026-11-07.md).
The selected-pocket-table accessibility crash now passes bounded native
acceptance with the [installed upstream Cocoa backport](qt-cocoa-accessibility-2026-11-08.md).
The remaining chronological walkthrough and duplicate-site consolidation remain
open; this does not close every GUI acceptance gate.

The user explicitly reprioritizes the work: finish preparation/recovery issues,
then correct site evidence presentation and consolidate near-identical box
suggestions, then add optional experimental-ligand similarity/template guidance,
before resuming protein/ligand charge-surface work. This supersedes the relative
priority in the November 5 handoff without changing that historical document.

Demonstrated case: the real 1N6O GUI recovery produces P1 (a P2Rank proposal)
and B1 (the exact input GNP A:200 ligand-centered box). Each is 26 Å per side;
their centers differ by 0.543 Å. They share 97.12% of each volume, with
intersection-over-union 94.41%. All 32 deposited GNP heavy atoms lie in both.
The plot/panel currently counts only `experimental_ligand_evidence` observations,
which are empty because related-PDB lookup was off. It omits the input-ligand
association, including B1's explicit source identity. No P2Rank score for B1 is
correct; describing these regions as having no ligand evidence is misleading.
Evidence: `validation/runs/gui-removal-20261107/candidate-overlap-and-input-ligand.json`.

This is a demonstrated functionality/correctness repair (gate 1), not a new
detector or a change to scientific scores. Acceptance scope:

- Show the supplied experimental ligand's exact source/identity and geometric
  relationship to each proposal, including P1. Keep local input observations
  distinct from independent related-structure observations and control evidence.
- Make the ligand indicator and visible counts agree with that provenance in
  local-only, lookup-failed and lookup-enabled runs. Both P1 and B1 in this case
  should show the green ligand-evidence circle: P1 contains the deposited GNP,
  and B1 is defined from it. After consolidation, their shared site option should
  retain that indicator. Details must identify the input structure as the source;
  the circle does not establish independent control validation. An unscored
  input-ligand box must visibly say why it has no predictor score.
- Present near-identical proposals as one site option with all original source
  IDs, evidence and detector scores retained. Expand to inspect constituent
  geometries/provenance. Define/test the overlap criterion explicitly; do not
  silently average/union geometries, invent scores, merge different receptor
  states, or rewrite previously approved boxes/protocols. Preserve model-change
  warnings for the actual geometry selected for docking.
- Test the observed P1/B1 duplicate, mixed predictor/input/evidence origins,
  genuinely distinct neighboring sites, different box sizes and receptor states,
  reopened decisions and the correspondence between plot and selection counts.

The user also explicitly moves optional similarity/template-guided docking ahead
of surfaces (gate 5: user changes the prior order). Reuse the bounded design in
[the retained handoff](results-design-handoff-20261105.md#optional-similaritytemplate-guided-docking):
rank qualified experimental bound ligands by query similarity, expose chemical/
stereochemical correspondence and protein alignment, let the user choose a
template, generate/refine query poses, and compare with independent docking.
Retain source coordinates, methods/settings and template provenance. Similarity
alone does not validate a transferable pose. Template-initialized refinement
must not approve an independent redocking control. Algorithm/cutoff acceptance
and validation remain implementation work; no schedule or simplicity claim is
established by this queue entry. No template-guided calculation was added here.

December 19 implementation on the experimental template-guidance branch.
Results review now offers local Vina refinement using a user-selected,
same-pocket ligand with a verified shared scaffold. The study analyses folder
records eligibility, atom maps, accepted and rejected starts, and the two poses
in the receptor frame. A matched temporal evaluation remains planned for
template eligibility, ranking quality, and any later use in the consensus.

### Restore usable, auditable preparation fallbacks (2026-11-05)

2026-11-07 interactive acceptance: the actual GUI walkthrough reproduced the
initial failure, blank exclusion defaults, exact one-atom Mg A201 preview,
disabled approval before rationale/acknowledgement, cancellation without a job,
and a completed reviewed retry. The progress page exposed only logs/files;
connect its existing exact-review action with the same eligibility gates as
setup (gate 4). The retained source/box audit and reopened offscreen GUI show
the high-severity inside-box omission warning. Full native acceptance remains
blocked by a Qt Cocoa accessibility selected-table crash, also reproduced in
an isolated older runtime; do not count the offscreen render as native success.
The fixture also initially retained GNP in the scored receptor. Add pre-control
and native-boundary guards against redocking a reference against itself, and
withhold the exact selected reference from the scored receptor while preserving
its full source coordinates (gate 1). A corrected API retry passes the strict
ADFR audit with all 1,343 receptor heavy atoms, BME retained, only the reviewed
Mg omitted and warnings preserved. Protein/multi-atom links still require
explicit covalent-reference review. This does not complete native GUI acceptance.
See
[the walkthrough record](gui-receptor-recovery-walkthrough-2026-11-07.md).

2026-11-07 real-structure acceptance: a 14-structure preparation campaign found
that the PDB2PQR handoff used a filtered mmCIF missing categories required by
that tool, while the retention audit only understood PDB records. Pass the
already retained compatibility PDB to this existing engine. Compare known
protonation/disulfide aliases as the same heavy-atom residue while retaining
actual states and hydrogen coordinates. Continue rejecting modified-residue
replacement, atom loss, unreviewed heavy-atom additions and empty inventories;
do not misclassify mercury as hydrogen. This is a demonstrated format/audit
correctness repair within gate 1, with no new GUI option or fallback policy.
The [real-structure record](receptor-preparation-validation-2026-11-07.md)
separates completed preparations, safe stops, network dependence and remaining
scientific limitations. The former CLI supplies historical context; the
current acceptance boundary is the GUI preparation engine and job service.

2026-11-07 usability clarification: users should not need to know preparation
tools to choose a recovery. Reuse retained failure evidence to explain the
problem, attempted stages and the next action. Put named tool selection under
Advanced, and suggest an available alternative for a diagnosed cobalt failure
within the existing explicit review. Recommendations are candidates for a
checked attempt, never promises of successful preparation or scientific
validation. Keep exclusions unselected and retain the existing preview,
approval and box-warning contracts. This is gate 4: clarify the existing
recovery flow without adding a scientific method or automatic model change.
Use stable diagnostic identifiers and a shared message catalog for recognized
failure classes; insert the actual element, component, atom and attempt data.
Cover alternate conformations, missing backbone, residue/cofactor/link
templates, valence/connectivity, format errors, missing definitions and charge
failures. Unknown errors retain a diagnostic excerpt and explicitly have no
verified workaround. A cobalt-specific capability observation must not become
a claim that another unsupported element works in the same backend.
An explicit method-only recovery can keep the entire input unchanged; it has
its own hash-bound preparation-method change record and persistent warning for
the whole receptor. Selecting the most recently attempted method again is not
a new action by itself.
The user still previews and approves changes to typing/charge assignment before
execution. No artificial component exclusion is needed to enable the retry.

2026-11-07 automatic-route audit: the CYX retry still passed permissive
unmatched-residue and default-altloc flags. Remove both from that automatic
route; only the deposited disulfide template assignment is justified there.
The production route fixture rejects either flag on all CYX attempts. Explicit
interactive removal remains separately reviewed and audited.

The user requests correction of missing non-Meeko recovery paths. The branch
history retains ADFRsuite as an independent backend after the Meeko default
change; it was separately installed, outside the Conda declaration. September's
inventory recorded its presence, while October's validation already recorded
an Intel startup failure. Restore availability on this Mac with the user's
explicitly approved Rosetta and nonacademic ADFRsuite installation.

This is a demonstrated preparation correctness/acceptance failure (gate 1).
Unify primary/fallback discovery, report skipped and failed routes, and label
primary ADFR success accurately in all preparation summaries. Check the actual
output, not only command success: a real legacy attempt removed retained sugar
chains through its default `nonstdres` cleanup and assigned a zero charge after
reporting a missing parameter. Preserve these chains with explicit cleanup and
reject missing heavy atoms, changed coordinates, invalid types/charges or
reported charge-assignment failures. Retain validation evidence on failure.

Open Babel remains a conversion/depiction dependency. Isolated tests show that
its successful PDBQT writer can conceal failed Gasteiger assignment for COH;
do not connect that unchecked conversion as an automatic receptor fallback.
No change to the selected source, cofactors, charge model or study approval is
made by installing tools or testing isolated candidates.

User clarification (2026-11-06): preserve the optional removal workflow and
warn when an omitted residue lies in a docking box. The exact GUI review
already exists for sites-first studies, but a failed control preparation could
not reach it before boxes existed. This is the same gate-1 completion problem,
not permission for automatic removal or a switch to coordinate-first controls.
Expose the existing review dialog from failed setup; require exact choices,
preview, rationale and acknowledgement. Keep the bound reference and locked
control settings, prepare an isolated derivative with the explicitly chosen
backend, and disable additional repair/fallback engines. Preserve the original
baseline receptor inventory so pruning a LINK cannot silently remove another
component. Project reviewed residue coordinates onto later-generated boxes and
retain the per-box warning in exported/reopened protocols. COH remains retained
unless the user explicitly changes that scientific choice.

Final integrity acceptance: verify source/model/approval and retained receptor
inventory hashes before recording a successful job or registering prepared
artifacts. A source edited during execution produces a failed, isolated attempt.
Missing approval or box-impact evidence remains a visible high-severity review
failure; it must never be reported as an unaffected box. Synthetic full-control
and sites-first workers test this boundary before branch acceptance.

### P2Rank installation path correction (2026-11-05)

The user's ligand-guided control with additional P2Rank prediction failed before
preparation: `P2Rank launcher not found`. The installed upstream archive created
`p2rank_2.5.1`, while the installer, GUI and workers expect `p2rank-2.5.1`.
This is a demonstrated supported-workflow failure (gate 1). Normalize archive
extraction into the expected destination, and let a Bash worker locate that
asset beside its explicitly selected scientific Python when a GUI/terminal
Conda label differs. Keep explicit predictor overrides authoritative.

The installed asset is moved intact, without a version, model or predictor
change. Regression checks execute the actual installer section against an
upstream-shaped archive and check discovery with separate GUI/scientific
prefixes. Native verification starts the existing P2Rank 2.5.1 on Java 17.
The failed attempt's study snapshot/logs are retained privately before a retry
through the normal runner with the exact accepted setup. This urgent run
repair precedes the newly requested electrostatic visualization work.

Native P2Rank prediction now completes on the retained 5IKR receptor coordinates.
The unchanged-setup retry reaches receptor preparation and stops on cobalt
support, rather than launcher discovery. The user explicitly requires retaining
COH A:602 and B:603 and investigating parameter support. Installed Meeko 0.7.1
lacks the cobalt radius/type/template path; an isolated 0.8.0 test gets beyond
the radius error but rejects COH and linked glycan template generation. No
cofactor deletion, metal substitution, charge substitution or live Meeko upgrade
is authorized by these tests. See `coh-support-20261105.md`.

Failure reporting now recognizes missing element/radius support and retains the
actual element error. A noninteractive failure emits that diagnosis instead of
leaving the GUI with only `failed`. This is a bounded reporting correction, not
parameter support or a successful receptor-preparation claim.

### Protein electrostatic visualization first (authorized 2026-11-05)

The user supplied a Docking Results design handoff and explicitly prioritized
partial-charge work, then clarified protein first. The first intended addition
is a protein electrostatic surface using documented charge/radius assignment
and an APBS potential map in the existing viewer. Preserve the docking receptor,
record all preprocessing and physical assumptions, reject missing parameters
and cache maps for display. Keep the interface compact with expanded detail in
a separate window. Ligand partial-charge maps remain requested as a subsequent
increment; the other explorer/template/interpretation proposals are separate.

The failed scientific run took precedence in November. The user renewed
this priority on December 16 after reviewing the report maps.
Structural Review now offers the APBS surface and the combined electrostatic
and hydrophobic display. The report and the viewer use the same charge and
radius assignment, solver settings, and color scale. Mapping runs only on
request and reuses a verified cache for the same receptor. Native acceptance
checks include changing the display while a pocket is selected, restoring
the receptor view, and rejecting unsupported components.

Structural Review also offers an independent translucent molecular surface
for visible experimental ligands. It uses their retained coordinates and a
uniform green surface. The protein surface becomes more translucent while
both are visible. The saved QM/report projections are specific to their
prepared geometry and remain a separate electrostatic analysis.

Docked-pose 2D/3D review offers the same opt-in surface controls. Its map is
verified against the receptor loaded for that pose, including predicted
receptors. The display is focused around the ligand and retains the surface
choices when moving between poses on the same receptor.

The embedded viewer retains the computed receptor mesh while the surface is
hidden and reuses it when switching between electrostatic and combined
coloring. Changing the crop or receptor rebuilds the surface. Initial APBS
calculation and P2Rank pocket-grid generation are separate steps.

The ligand QM view colors its 3D molecular surface by the vacuum
electrostatic potential of the calculated partial point charges. The 2D
charge map shows an atom index and charge on hover. Both displays use the
retained calculation and its documented ligand conformation.

### Compact GUI explanations (authorized 2026-11-04)

The user reports excessive text throughout the interface and explicitly requests
short summaries with fuller explanations in a separate window. Audit all GUI
surfaces; replace repeated teaching paragraphs, not scientific evidence or
approval consequences. This is gate 4: a simpler presentation of existing work.
Reuse existing guides and one shared, modeless explanation component. No new
scientific options, settings, dependencies or workflow branch are included.

Keep network disclosures, exploratory status, exact selections, errors and
model-change warnings visible. Preserve the full local teaching material in
scrollable, selectable windows, available by mouse and keyboard. Opening help
must not launch work, grant approval or change scientific values. Acceptance
covers current/reopened content, engine-specific guidance, locked studies,
unchanged defaults/selection, and rendered views at ordinary window sizes.
This user-directed presentation pass follows completed branch CI and displaces
no active scientific run. The detailed surface audit is recorded in
`gui-text-review.md`.

### Integrated 2D and paired 2D/3D reference selection (authorized 2026-11-03)

The user requests the molecule's 2D drawing in the regular interface, an optional
window showing 2D and 3D side by side, and an explicit action to use the selected
deposited molecule as the bound reference ligand. They clarified that screening
compound selection is outside this action. This replaces the tabbed inspector
with one embedded panel and a detachable paired view (gate 4), completing input
identification and reference selection in the existing setup step (gate 2).

Reuse the same molecule list, source identities and embedded viewer. The explicit
reference action must verify the current input and exact chain/residue identity,
respect locked/active studies, and update the existing ligand-guided/control
fields while preserving the redocking checkbox. Browsing alone changes no
scientific selection. No job, chemistry generation or approval is launched by
the action. Acceptance covers inline rendering, simultaneous views, return to
the interface, exact reference launch values, stale/foreign/locked rejection,
unchanged screening selections, and real native visual checks. This bounded
interaction correction extends current work without displacing a scientific run.

Native acceptance (2026-11-03) renders inline 2D and simultaneous 2D/3D for local
5IKR and a loaded screening fixture. The exact ID8 B:602 action returns the panel
to setup, preserves the redocking checkbox and all screening checkboxes, and
changes only the reversible draft reference. Original input/study bytes and the
prior viewer objects/camera are preserved. Targeted tests also verify exact
reference restoration on reopen, chain/residue values in the existing control
request, and rejection after source changes. No scientific docking was run by
this display/selection acceptance.

User refinements: default 3D includes the original receptor and selected bound
ligand, with a Show receptor toggle for isolated deposited-conformation viewing.
Unaligned screening compounds remain separate. Keep inline 2D at a compact
280×190 preview beside the controls in a left-aligned card; source additions are
collapsed and longer explanations are tooltips. Native checks verify these
dimensions even on a wide display and verify the receptor toggle in both states.

The user additionally requests ligand selection directly in the 3D pane
(2026-11-03). This closes the same input-identification interaction gap (gate 2)
using the existing native atom-pick mechanism. A pick must resolve the exact
source object, chain, residue and segment into the shared list and 2D drawing;
only the existing explicit reference action changes the draft docking choice.
Keep other deposited components visible in the full-structure overview, distinguish the
selected component, preserve the camera on picks, and restore the previous
wizard/input behavior on close or failure. Reject stale, foreign, polymer and
water picks. No added panel, job or molecular-edit operation is authorized.

The user clarified that picking matters in the full structure with all bound
ligands. Keep that overview on a 3D pick for continued browsing. Explicitly
choosing an individual component in the list returns to only that ligand plus
optional receptor context, preserving the focused view.

The user clarified the underlying clutter problem: common crystallographic
components should not crowd ligand selection. Default the inspection list and
3D overview to other bound molecules, with one compact All components toggle
to reveal supporting components. Use a conservative local display classification
for known additives, saccharides and selected cofactor codes; explicit deposited
SUBJECT OF INVESTIGATION annotations override that filter. Unknown molecules
stay visible. Show the filter reason in tooltips, never infer inhibitor/agonist
activity, never auto-select a docking reference or change molecular inputs.
Acceptance covers an additive-only input, annotation override, exact instance
mapping, consistent list/3D filtering, toggling/reopening and unchanged studies.

Filter acceptance: 153 targeted tests pass, including exact depositor-interest
override and reveal of an explicitly chosen supporting reference. Native 5IKR
inspection defaults to only ID8 A:601/B:602, with 19 supporting components
available under All components. The toggle updates the shared list/3D overview
without moving the camera. A native mouse click selects B:602, updates its 2D
drawing and applies only through the explicit reference action. Inputs, study
bytes, screening choices and original viewer state remain unchanged. This is
display/selection validation, not a new scientific docking run.

Branch publication checks also pass 199 related tests through package-qualified
imports with the repository's normal PYTHONPATH. The standard test target now
includes the local molecule-inspection contracts. Native display evidence and
installed-module hash checks remain as recorded above; no full cross-platform
scientific validation is implied by these focused GUI changes.

The user then identified the separate Bound ligand dropdown as redundant with
the visual molecule selector. Hide that duplicate row and its detection button;
retain the existing exact-identity field internally for draft/control storage.
Show the applied reference briefly in the existing molecule heading. This
simplifies the same interaction (gate 4), with no new vertical space or implicit
reference commitment when browsing.

Acceptance: 150 focused tests pass. A real native mouse click on local 5IKR
selects ID8 B:602 from the 3D viewport, updates the shared selector/2D drawing,
highlights its carbon atoms and preserves the camera. Applying the explicit
reference keeps redocking and screening choices unchanged. The duplicate row
stays hidden; closing restores the original viewer objects, wizard/input mode
and camera. Original source and private scientific-study bytes are unchanged.

### Shared molecule list for 2D/3D inspection (clarified 2026-11-02)

The user requires selecting molecules already present in both the loaded
receptor and the loaded screening library. Replace the separate preview windows
with one list and 2D/3D tabs (gate 4: a simpler interaction for the same input
inspection step). Add a toolbar entry so inspection is reachable during screening
as well as setup. Preserve exact source, chain, residue and mmCIF subchain
identities and all independent scientific selections. Local SDF/MOL/SMILES
sources add inspection entries, not screening inputs.

The loaded mmCIF may contain its own chemical-component atom/bond tables; use
those without a network lookup. Only declared bond orders/charges and verified
tetrahedral stereochemistry are drawn. Missing/incomplete valence or unsupported
stereochemistry leaves 2D explicitly unavailable; source 3D remains inspectable.
The 2D component definition is distinguished from the observed 3D atoms. Library
3D uses only existing conformers, never an automatically generated substitute.
Acceptance checks both lists, stable selection across tabs, exact ID8 A/B
instances in local 5IKR, BOG chemistry, supplied screening coordinates, unchanged
source/study/checked-record bytes and restoration of the original viewer scene.

### Local 2D and 3D input inspection during setup (authorized 2026-11-02)

The user could not visually identify the supplied receptor or its deposited
molecules during Study setup and mistook ligand-bound 5IKR for ligand-free input.
This is a concrete input-review gap in the supported chronological workflow
(gate 2). Add one local read-only preview action beside the receptor input,
borrowing the existing embedded PyMOL widget in a temporary window. Display the
original polymer as cartoon and non-water components as sticks with a clear
legend; do not infer binding relevance, prepare the receptor, select a site or
grant approval. Closing must restore the original objects, camera and widget.
No new viewer dependency, scientific workflow branch or other deferred feature
is included. This bounded correction extends the current setup fixes; no active
scientific run is displaced. Acceptance covers apo and ligand-containing input,
input replacement, missing/unsupported files, restore-on-error, unchanged input
and study bytes, and real native rendering before installing the changed files.

The user clarified that a 2D chemical drawing is also required, independent of
PDB retrieval, and retained 3D as an option. Add a separate 2D action using the
existing local RDKit/compound-preview code for SDF/MOL files (including record
selection) or explicitly entered SMILES. These are inspection sources only,
never a screening selection or a change to the receptor. Do not infer precise
chemical bond orders from receptor coordinates or make network lookups. Test
multiple local records, invalid/stale sources and SMILES, plus native display.

Native macOS acceptance displays 5IKR with its deposited components, a separate
polymer-only display fixture, a SMILES drawing and a local MOL drawing. The
original receptor and isolated study bytes are unchanged; the existing viewer's
objects, enabled/disabled state and camera are restored. This is display
acceptance, not preparation, docking or biological validation. The focused
workflow-panel, workspace, embedded-adapter and 2D-preview tests pass.

### Native Windows QuickVina-W crash containment (2026-11-01)

The current pinned native binary returned `0xC0000374` heap corruption in CI.
A local matched-input test reproduced two crashes with four workers. This is
a demonstrated engine crash (gate 1). The bounded candidate restricts the
owned native Windows QuickVina-W execution profile to one worker, records that
default and rejects conflicting explicit settings without changing them.
Existing engine choices and CPU help disclose the profile. Native child crash
dialogs are suppressed per process while failed exit codes remain unchanged.
This is containment, not a corrected C++ binary. Local five-seed engine and
ordinary GUI control acceptance passed, including reports and portable inputs.
Scientific seeds,
input bytes, RMSD criteria, five-seed minimum and Mac/Linux execution policies
remain unchanged. Extra validation time accommodates serial execution.

### Cross-system reproducibility disclosure (authorized 2026-11-01)

The user requests explicit software disclosure after matched-input Mac/API and
Windows/CLI searches produced different poses and scores. This is a concrete
scientific interpretation/provenance issue (gate 1), not proof that the OS alone
caused the difference. The bounded correction is one shared notice beside the
existing control/screening controls and in reports, plus retained OS, release,
host architecture, backend and CPU-setting facts. Preserve missing historical
facts as unrecorded; never replace them with the report-generation host.
Acceptance covers immutable inputs/settings, API/CLI dispatch, portable control
provenance, legacy-report behavior and passive Qt disclosure. This adds no
setting, approval, dependency or cross-platform equivalence verdict. It extends
the current recovery/CI follow-up before the final handoff package is refreshed.

### Four-area completion follow-up (authorized 2026-10-23)

User's clarified functional target (2026-10-24): at least 90% of proteins in a
representative panel should run to completion; pose accuracy is a separate
question. This prioritizes existing preparation/workflow corrections, not new
interface scope or automatic model changes. Use distinct protein targets rather
than repeated engine/format scenarios, and disclose routine versus explicitly
reviewed-change completion. See the [coverage definition](validation-system.md#protein-workflow-completion-target).

The 2026-10-24 [completion plan](protein-completion-plan.md) stages common
preparation corrections before an independent 100-protein panel. A read-only
target-level coverage command is implemented in development source; this is
measurement infrastructure, not a new successful docking or installed GUI change.

On 2026-10-25 the user explicitly requested proceeding with the >90% goal.
The [100-target prospective panel](protein-panel-100-20261025.md) is frozen and
the first ten real native workflows have launched sequentially. The threshold
is strictly greater than 90%, or at least 91/100. Ninety-two inputs passed
reference eligibility; eight unresolved references stay blocked/in denominator.
This acceptance work does not authorize automatic molecular decisions or new
GUI features. Historical cohorts and the working Mac installation are preserved.

Implementation continuation explicitly requested 2026-10-25: finish the native
preparation review handoff in a development build. Exact component exclusions
and alternate-location choices must have a current, hash-bound preview and
explicit approval before a new strict preparation attempt. Preserve the original
model, prior failures and approved boxes; carry warnings through finalization,
screening and reopening. This addresses the demonstrated blocked handoff,
not permission to add automatic repairs, backbone completion or mass deletion.

The approved beta2 ASP A29 CG/OD1/OD2 trial exposes a remaining handoff gap:
the three-atom candidate exists, but the application can review only exclusions
and deposited conformers. This passes implementation-gate questions 2 and 3.
The bounded correction is an optional local side-chain-candidate receipt in the
existing review dialog. The host must verify the exact added standard side-chain
atoms, unchanged observed records, parent/model hashes and gross-overlap guard,
then retain generation provenance and all earlier exclusion warnings. It must
refuse backbone additions, changed observed atoms, stale previews or extra
changes. Acceptance requires strict preparation and the full native beta2
workflow in a new private build. This displaces broader panel execution, already
held for common blockers; it does not authorize general automatic modeling.

The bounded beta2 import/review handoff passed strict preparation and a complete
native workflow with permanent exact-change warnings. Eight new guards plus
the focused scientific/Qt contracts pass. An integrated user-facing generator
remains a separate acceptance step; this test imported the previously generated
local candidate. The installed application is unchanged. Presentation still
fails for small report labels/native cartoon occlusion. See the
[terminal checkpoint](protein-panel-100-20261025.md).

The explicitly approved 2026-10-26 DOT1L follow-up also requires distinguishing
four regenerated atoms from 104 retained modeled atoms. The same review importer
must verify the earlier model hash and unchanged retained coordinates, carry
both generation histories and expose the full 108-atom count. This is a bounded
provenance correction for the current acceptance case; it adds no GUI branch
or molecular authority and does not change preparation settings.

The same case exposed extra distance-inferred internal bonds in ARG A73 and
ASN B126. The user explicitly approved rejecting only ARG CG–NE and ASN
CB–ND2 / ND2–OD1, with all atoms/coordinates retained and strict valence checks.
The bounded opt-in adapter must bind the saved hydrogen-stage hashes, preserve
the complete 108-atom model history plus a separate connectivity warning, and
leave every other residue/edge on the original strict reader. No default bond
policy, installed package, additional molecular choice or geometry is changed.
Acceptance is a new versioned strict/native continuation from saved stages,
with the prior failed run retained. This satisfies gate questions 2 and 3.

The user separately approved three additional distance-inferred links at
GLU A56/TYR A58 and VAL A59/LYS A77. The scoped adapter retains every other
link and every atom/coordinate. The new private DOT1L continuation passed strict
preparation and one full native docking/results/reopening workflow, with all
108 modeled-atom flags and six exact connectivity overrides portable. The
installed application remains unchanged, close contacts remain unvalidated,
and presentation failed independently. This accepts the bounded reviewed
continuation, not a general connectivity repair policy or integrated generator.

The user approved the exact 6Y1E/O7Z A303 and 1LPA/BNG B450 incomplete
references as exploratory site anchors, with frozen boxes and complete CCD
screening chemistry unchanged. This exposes a current acceptance provenance
gap: a site-interpretation warning must remain distinct from receptor edits and
survive protocol export/import, screening, PDFs and reopening. The bounded
increment is a hash-bound local review receipt through the existing host and
box-review path, with mandatory portable warnings. It grants no atom filling,
chemistry change, receptor repair or control authority. A general reference
editor/file-picker is outside this increment; native acceptance covers the exact
receipt import and existing GUI selection path.

This increment now has three new native CPU workflows: reviewed 1A4G and 4EY7
Vina paths and an ordinary mmCIF/P2Rank/QuickVina-W path. Exact choices, source
identity, box hashes and warnings survived through outputs/reopening. Original
visual failures remain recorded; copied report corrections do not rerun science
or turn this development evidence into a 90% coverage/installation claim. See
[the review checkpoint](preparation-review-20261025.md).

The user now requests the four remaining areas: safe resolution/retesting of
preparation failures, historical report review and explicit multi-site coverage,
an explicit retained-output reclustering action, and fresh-install/cross-platform
regression acceptance. This supersedes deferral of reclustering, not scientific
review boundaries. Preserve the original cohort, installed dependencies and
reviewed inputs; use new versioned validation outputs. Rebuilding zero-occupancy
atoms, choosing replacement chemistry or adding unvalidated glycan templates
is not automatic approval. Do independent work while specific molecular or
external-machine/CI authority decisions are pending. Do not claim an unrun OS
or a boundary rejection is a completed docking workflow.

The user further authorizes site-first review: suggest pockets/boxes from
coordinates before parameterization, flag preparation problems in each box's
context, offer explicit reviewed repairs, and preserve original-deposition
override warnings permanently. A source-only two-stage implementation now keeps
failed preparation from hiding sites and adds strict finalization guards;
reviewed model-change controls and native acceptance remain open. The isolated
three-atom 1UY6 rebuild was specifically approved and passes strict preparation,
but is not adopted. See [current evidence and limits](four-area-completion-20261023.md).

### Cohort software-defect repairs (authorized 2026-10-23)

The user requests fixing software defects before receptor/chemistry review.
This is correctness/safety work, not permission for new GUI features, relaxed
preparation, replacement structures or rerunning completed docking. A new
isolated candidate corrects the exact small-ligand handoff, multi-component PLIP
contact selection, unavailable legacy-backend checks, error categorization,
gross generated-repair overlaps, diagram-label clearance, reference pagination
and validation checks/counters. Tested locally and **subsequently installed**
after explicit authorization. Preserve original studies and frozen earlier runs.
Underlying receptor/template/dependency
boundaries remain explicit, not successful preparations. See
[the repair checkpoint](software-defect-repairs-20261023.md).

Requested retest: two new corrected-build PDB/mmCIF trypsin workflows passed
functionally; nine retained native representatives, 113 Python cases and four
shell groups passed. Report review found and separately corrected a portable
preparation-summary handoff in isolated v3; original incorrect PDFs remain
failed records, corrected copies were checked without redocking. At that checkpoint,
the candidate was not yet installed;
the original cohort and unresolved preparation boundaries remain unchanged.

Subsequently authorized and installed on the Mac with the presets below:
20 backed-up application-file changes, 231 installed-runtime Python contracts,
four shell groups and six native representatives checked. Dependencies,
scientific defaults, old reports and original studies are unchanged. See the
repair checkpoint's deployment section for exact scope and remaining work.

### Qualitative clustering presets (design agreed 2026-10-23)

The user agrees that qualitative categories should accompany the numerical
pose-clustering cutoff for people unfamiliar with RMSD. Agreed choices are
**Tight (1.0 A)**, **Default (1.5 A)**, **Loose (2.0 A)** and **Custom (editable
value in A)**. Keep the selected number visible in the GUI and retained reports.
Explain the effect briefly: tighter separates more pose groups; looser merges
more. These describe grouping, not pose accuracy or experimental recovery.

Status: **implemented and installed on the Mac** after explicit follow-up
authorization. Preset-to-number mapping, custom values, saved-setting reopening,
exact numeric launch payload, unchanged study state and fresh approvals are
tested. The 1.5 A default, explicit saved/custom cutoffs and frozen historical
validation runtime/settings remain unchanged. This is presentation of the
existing setting, not a change to clustering or docking algorithms.
Applying a changed cutoff to already completed results is a separate
post-processing path; it is not available merely by adding these presets and
must not be described as implemented without its own tests.

### Systematic validation framework (authorized 2026-10-22)

The user further authorizes confidence-oriented GUI and pipeline evaluation,
suggesting 100. Keep the distinction between molecular examples and mixed
software scenarios explicit. A separate 100-scenario foundation is now prepared:
50 Qt contracts, 36 pipeline contracts and 14 installed native control reviews
using verified real pipeline evidence. No rerun of completed docking is needed
for controls, image exports or reopening. Preserve the failed combined-runtime
test attempt; corrected runtime routing passes 126 Qt and 23 pipeline contracts.
The corrected 100-scenario foundation now passes all 100 cases, including the
separate visual gate for all 14 native reviews (42 retained representatives).
The first stopped foundation/shared-helper import failure remains preserved;
69 focused report/supervisor/receipt guard checks also pass after its repair.
Raw-input chronological gates and scientific review remain separate requirements;
don't claim 100 proteins, broad accuracy or full release readiness from these
counts. See [the confidence gates](gui-pipeline-acceptance.md).

The user requests systematic evaluation across many examples, replacing ad hoc
one-off acceptance with repeatable suites. Build local-only, sequential,
data-driven execution with pinned reviewed inputs, resumable evidence, explicit
failure/unsupported/not-run states, separate functional/scientific/visual gates,
runtime provenance and human review. Reuse existing scientific/GUI services;
do not introduce new docking engines, parallel searches or automatic scientific
approval. Large runs must be planned and explicitly executed; missing approved
protocols or hardware are blocked coverage, not passes. A diverse public-example
catalogue is a coverage plan, not a claim those examples were all validated.
Implemented with a 37-case starter catalogue, local CLI/planner, pinned-runtime
supervisor, generic installed GUI protocol-reuse worker, matched-seed scientific
metrics, visual review and anonymous status export. All 37 supervisor guard tests
pass; the final eight regression groups execute 232 cases without skips. One
fresh two-compound native GUI case passed and was visually reviewed; resume
reused completed evidence without docking again. The broad matrix is still
incomplete (unbound targets are not passes). See [usage and scope](validation-system.md).

### Report residue-label clipping (authorized 2026-10-22)

The user requests correcting the clipped 3D residue labels found in the fresh
three-engine report inspection. Original PyMOL snapshots retain complete labels;
the shared report compositor crops those snapshots to fill wider panel cells.
Preserve the full snapshot with bounded aspect-preserving sizing, cover edge
content and one/two/three-panel layouts in regression tests, and rebuild only
report assets in isolated validation copies. No docking, PLIP recomputation,
label-font change, scientific selection or user-study rewrite is needed.
Completed and installed: all six affected compound panels and three corrected
PDFs checked, unchanged text/values and original artifacts, 38 focused cases and
byte-identical installed compositor output. See
[the framing verification](report-snapshot-framing.md). Existing PDFs remain
unchanged; no scientific work was repeated.

### Installed Mac three-engine functional acceptance (authorized 2026-10-22)

After the presentation/report synchronization, the user requests a fresh
installed GUI-to-report check for Vina, QuickVina-W and optional Apple AD4 GPU.
Reuse the explicitly reviewed preparation in isolated studies; create fresh
protocols and two-compound docking/PLIP/2D/PDF outputs sequentially, inspect the
native embedded viewer and reopen completed studies. Use one starting shape
per state and one seed for a bounded functional test, not accuracy calibration
or an engine comparison. Preserve the experimental/exploratory AD4 boundary,
all original studies/settings and installed dependencies. No engine defaults,
control thresholds or installation files are changed by this acceptance work.
Completed functional checks for all three engines, including exact-pose native
review and reopening; a real canonical-energy-column reader defect was fixed
and installed without repeating completed Vina searches. PDF visual inspection
retains a separate nonblocking report callout-clipping issue, not a clean visual
pass. Failed test-launch/review attempts remain preserved. See the
[scope and evidence](mac-all-engine-gui-validation.md); scientific outputs remain local.

### Mac GUI/documentation synchronization (authorized 2026-10-22)

The user requests fixing the review findings: install the already tested
no-prediction/detector-version report corrections on the working Mac; identify
the retained scoring function beside GUI energies, with kcal/mol units; correct
stale detector/engine defaults and removed static-figure export instructions;
link the documented top-20/control-global-RMSD interpretation from the user guide.
Repair the layout validator's hidden-AD4-field assumption as part of acceptance.
This is a bounded correctness/documentation task, not a GUI redesign or new
scientific option. Back up overwritten application code, preserve runtime
registrations/dependencies and all studies/settings, and verify the installed
code without repeating docking or rewriting completed reports.

Completed locally: four backed-up Mac application files updated; source and
installed scoring/provenance checks pass. PDF visual checking also exposed and
corrected control-only reports taking a preparation-only early return. No
scientific search or approval rule changed. See
[the acceptance record](mac-gui-documentation-sync.md); original studies and
historical PDFs remain unchanged. Consumer Windows testing remains deferred.

### No-prerequisite Windows installation (authorized 2026-10-18)

- Completed normal-default acceptance at `73054b9`: native 39512043939 passes
  both jobs and all four controls with `production_control_enabled=true`, no
  fixture override/configuration rewrite, unchanged reviewed inputs, PDFs,
  portable approved bundles for the five-seed cases and clean host shutdown.
  The private installer/browser, 20-check viewer, five installed CLI stages
  and both 11-step exploratory engine workflows pass. All eight general jobs
  pass in 39512043826. The bounded Server 2022/x64 CPU/control profile is
  accepted; preserve earlier failed records. The offered Windows 11 Home/Intel
  machine is the next consumer check, not accepted hardware yet. No new GUI
  option, chemistry intervention, GPU claim or working-install/study change.

- Reviewed-control candidate gate passed at `ba85d2f` in native 39479026877;
  all eight general jobs pass in 39479026589. Both engines' quick cases reject
  approval as required; both real five-seed cases produce PDFs and verified
  portable approved protocols, with unchanged inputs and clean host shutdown.
  Enable only this accepted capability for fresh installations and validate
  enabled defaults without a fixture override before final support reporting.
  No chemistry-intervention/GPU/consumer-machine acceptance or scientific
  threshold/default change is implied. Preserve the two failed earlier gates.

- Follow-through at `f8ef36a`: all eight general jobs pass and the existing
  installed Windows CLI/viewer/exploratory engine paths pass. The native Vina
  quick control now passes its report; the QuickVina-W/P2Rank quick control
  still fails PDF retention, before either positive five-seed case. A matching
  local reproduction identifies a lost detector-version handoff. Fix only the
  report's use of retained operation provenance, preserve the completeness
  guard, and rerun native acceptance before enabling controls. No new GUI,
  scientific defaults, GPU claim or working-install change is part of this fix.

- Native reviewed-control candidate follow-through: real local control/report
  reuse exposed and corrected the explicit no-detector PDF failure. Preserve
  the failed record. Acceptance now also requires the real five-seed approved
  bundle path for both CPU engines, in separate fixture studies, alongside the
  two-seed rejection checks. No approval rule/default is relaxed. Local checks
  pass 723 Python cases/21 shell checks plus 110 Qt cases; native corrected-build
  acceptance remains pending and the normal installation control gate stays off.

- Final enabled-default/private-browser rerun passed at `50a8ef2`: native
  39437705394 passes setup, viewer, installed CLI and both real CPU-engine GUI
  workflows; all eight general jobs pass in 39437705306. Local full checks pass
  689 Python cases/21 shell checks. The user's continuation requests keep the
  remaining native control/chemistry/hardware boundaries in scope, but they
  remain disabled until independently accepted. Inspect the shell-based control
  stage next; do not replace pose-recovery validation with exploratory docking.
  Implementation gate: port only the already reviewed-input, noninteractive
  control stage and exact-ligand/native preparation handoff. Reuse the existing
  strict chemistry helper and calibrator, with unchanged tiers/thresholds and
  withheld experimental coordinates. Do not port legacy one-conformer/inferred
  chemistry fallbacks or enable the control capability before native acceptance.

- Installed viewer/CPU-engine milestone passed 2026-10-20 at `92cd4aa`: native
  CI 39435014818 passes both jobs, the 20-check viewer and two 11-step real GUI
  workflows (Vina/QuickVina-W). All eight general jobs pass in 39435014877.
  Fresh installs enable the exact owned Qt6/software-graphics viewer and pinned
  QuickVina-W; the temporary acceptance environment bypass is removed. The
  enabled-default/private-browser rerun remains separate. No transfer of this
  evidence to GPU docking, controls or pristine consumer-machine acceptance.

- User authorization 2026-10-20: continue implementation until the native path
  is supported. Integrate the proved byte-preserving QuickVina filename carrier
  and package the pinned Qt6 PyMOL/software-rendering candidate without requiring
  users to install a compiler. Validate the installed chronological GUI workflow,
  not just isolated libraries. Preserve all scientific pins/defaults, explicit
  decisions, unsupported engine/chemistry guards and local-only structures.
  No working Mac install/study change, main merge, automatic hardware-graphics
  retry, or transfer of Apple AD4 acceptance to Windows is authorized by this.
  Actual GPU/consumer-machine evidence remains an explicit external boundary.
  The no-dependencies acceptance also exercises the existing private Chromium
  acquisition branch rather than borrowing hosted Chrome/Edge. A setup-only
  `-PrivateBrowser` override makes this branch explicit and reproducible; it is
  not a new GUI feature or a network rendering service.

- Remaining-validation results 2026-10-20: native baseline installation/science/
  real Qt workflow reruns pass at `20e96a7` (CI 39416428076), as do all eight
  general CI jobs (39416428246). Local full checks pass 671 Python cases/21
  shell checks; targeted GUI/viewer/guards pass 108 cases. Isolated native Qt6
  PyMOL passes all 17 checks with pinned process-local Mesa, but default graphics
  crashes; do not enable it from the software-only result. Native QuickVina-W
  repeats match but Unicode paths fail; a separate byte-preserving path control
  matches exact output, not a production fix. AD4 is blocked by missing native
  accepted build/OpenCL GPU hardware. Keep consumer/profile/browser and control
  gates open. See `docs/windows-viewer-engine-validation.md` for failures and
  exact evidence. No working-install, study/default change or main merge.

- Follow-up authorized 2026-10-20: validate the remaining native Windows viewer
  and engine boundaries. First build the existing pinned PyMOL source in a fresh
  Qt6 candidate and test a real framebuffer, full detachment/return, camera and
  export. Do not enable the installer backend from a build/import-only success.
  Keep structures/images/logs runner-local; publish status metadata only. Other
  engines require native executable/hardware evidence, not Mac approval transfer.

- Bounded desktop slice completed 2026-10-20 at `00e2241`: native CI 39348681324
  passes the fresh installer/installed science and all nine real Qt/host workflow
  steps, including explicit approvals, screening/results, cancellation and both
  pending/completed reopening. All eight general jobs pass in 39348681322.
  Local checks: 667 Python cases, 21 shell checks, 166 Qt6 cases. Input isolation,
  byte-identical native Vina Unicode transport and transactional Windows state
  reads fix the observed failures; failed records remain documented. Interactive
  PyMOL, other engines/controls, browser/profile/consumer-VM coverage and the full
  native release remain open. No Mac install/study/default change or main merge.

- Follow-up authorized 2026-10-19: join the installed scientific runtime to the
  native desktop host and validate real preparation/review/finalization/screening,
  failure/cancellation and reopening. Start with the accepted strict P2Rank/
  Meeko/Vina exploratory route; reject unaccepted control/engine/chemistry routes
  before job/state mutation. Keep interactive PyMOL as its own native gate and
  leave the working Mac installation, studies and scientific defaults unchanged.

- Installed scientific packaging gate passed at `492de40` (CI 39181280902):
  default private installer with Python/Conda absent from PATH, installed-code
  PDB/mmCIF preparation/protocol/Vina/PLIP/approved local 2D/3D/report workflow,
  Qt/host startup and direct/UTF-8 P2Rank table equality. Native Java required
  ASCII-safe owned runtime/model placement plus an argument-only UTF-8 adapter;
  the original model/flags/versions remain unchanged. The failed attempts remain
  documented. Local tests pass 652 Python cases and 21 shell checks. Scientific
  GUI controls were disabled at that checkpoint; the later bounded desktop gate
  above supersedes that status. Interactive-viewer acceptance,
  special-profile/private-browser and pristine consumer-VM coverage remain open.

- Follow-up authorization: integrate the separately validated scientific stack
  and GUI into that installer, and investigate the reported CLI sync failure.
  Latest runtime `f8df0ea` passes both CLI jobs and all eight checks; the older
  `0f07f33` failure was Windows setup, with both CLI jobs passing. Do not erase
  the failed record or invent a CLI fix. Keep tests enabled for runtime changes.
- Next implementation sequence: shared owned scientific installation and assets;
  installed-code preparation/docking/report acceptance without source-tool PATH
  leaks; then guarded desktop/interactive-viewer integration. Preserve native
  unsupported-route failures, existing study approvals, Vina defaults, local-only
  structural data and Windows process ownership. Installation success alone
  cannot enable unvalidated scientific/viewer capabilities.

- User requires installation for people with no preinstalled dependencies.
  First remove the Python/Conda prerequisite: bootstrap a checksum-pinned,
  application-owned Miniforge using Windows PowerShell alone. No Git, WSL,
  administrator access, system Python registration, PATH changes or updates to
  an existing environment. Keep an explicitly supplied Conda as an expert option.
- Validate the real installer on native Windows with Python/Conda absent from
  the child PATH, including Unicode/spaced destinations and existing-target
  rejection. A hosted runner with a masked PATH is not a pristine consumer VM.
- This is installer packaging, not new GUI/scientific behavior. The complete
  owned scientific runtime and desktop/viewer integration remain explicit gates;
  do not claim that bootstrapping Python makes all Windows features available.
- Native bootstrap acceptance passed at `f8df0ea` (Windows Server 2022, run
  39177346823): no Python/Conda on the installer PATH, real checksum-pinned
  private Miniforge installation, existing-target rejection, unchanged persistent
  PATH/Python-registration checks, installed launchers/Qt-host and identical
  Vina repeats. Local regressions pass 642 Python cases (expected skips) and
  21 shell checks. The first attempt failed Miniforge's space restriction;
  the fix uses an owned per-user manager identity, not a disabled guard.
  Profiles with whitespace/non-ASCII still need an explicit supported manager
  folder. Complete scientific installer/desktop/viewer acceptance is not implied.

### Older-macOS and cross-platform compatibility (authorized 2026-10-18)

- User now requests the next scientific slice fully: native Windows dependency
  installation, receptor preparation, docking and reporting acceptance. Test the
  pinned scientific stack first; preserve chemical methods, explicit approvals,
  local-only structures and working Mac installation. Do not enable unported
  stages merely because the bootstrap opens a window, or silently replace
  missing scientific packages with different methods/versions.
- Dependency gate passed natively at `c85b283` (CI 39152906751): unchanged
  scientific pins install/import after the backed-up upstream activation-script
  repair. Six Windows job-ownership tests also pass. The isolated shell-free
  preparation/report candidate is now being checked through a real native
  fixture workflow; it remains disconnected from desktop scientific controls.
- Native checkpoint `6671469` (CI 39157453834) additionally passes PDB/mmCIF
  preparation, protocol PDF/four panels/portable bundle, ligand preparation,
  Vina docking and clustering, but stops inside PLIP. Relative-file PLIP I/O
  subsequently passes at `99ceef3`; do not count the earlier partial run as
  complete scientific support.
- Isolated native scientific candidate gate completed at `99ceef3` (CI
  39174126975): unchanged pins, real PDB/mmCIF Reduce2/Meeko/P2Rank, protocol
  PDF/four figures/portable bundle, synthetic ligand states/Vina/clustering,
  PLIP/three approved local 2D/3D sets and seven-figure screening PDF. Companion
  eight-job cross-platform run 39174126958 also passes. Scientific controls stay
  disabled: public scientific installer/desktop integration, interactive PyMOL,
  full GUI cancellation/reopening and broader controls/engine/chemistry coverage
  remain separate gates. No original study, score setting or working Mac code
  changed; the one stale ReportLab metadata-record exception is documented.
- User authorizes rebuilding the same patched GPU source for an older macOS
  deployment target, and requires Windows/Linux compatibility as well.
- Keep the accepted runtime and production installation unchanged while testing
  a separate macOS 15 candidate. A lower build target is not older-OS/driver
  acceptance. Preserve scientific settings, explicit engine choice and hashes.
- Audit actual installer/dependency/platform gaps, add native CI where feasible,
  and document CPU/viewer fallback paths. Never present simulated platform tests
  as native GPU acceptance or transfer Apple GPU approval to CUDA/OpenCL builds.
- User explicitly requires **native Windows**, not WSL2. The current pipeline
  uses POSIX shell programs; audit native dependencies, add native Windows safety
  and CI foundations, and record the remaining port milestones. Do not silently
  substitute WSL or describe an unfinished installer as native support.
- First milestone passed: native Windows/Ubuntu/macOS 15 locking/state/browser
  contracts; a macOS 15 candidate build/loading check; native Windows Vina 1.2.7
  prepared-input CPU adapter with exact same-seed repeats and paths with spaces;
  and Ubuntu/macOS full CLI plus real-tool integration CI. Native Windows full
  installer/preparation/desktop/report acceptance remains unfinished; the older
  Mac GPU candidate is not activated without older-OS GPU acceptance. See
  `docs/cross-platform-compatibility.md` and CI runs 39131637146 / 39132054556.
- Next bounded slice (user: keep going): native PowerShell/bootstrap entry
  points, isolated preview runtimes, and the real desktop-to-host pipe transport.
  Validate on native Windows, including Unicode/spaced paths and fail-before-
  mutation for unported scientific stages. This is installer/transport work,
  not a new GUI feature or authority to claim the complete scientific port.
- Native bootstrap acceptance passed (Windows Server 2022/x64, checkpoint
  `252466b`, run 39136914638): fresh PowerShell installation, public launchers,
  actual Qt/host startup, Unicode host/state round trip, fail-before-mutation,
  restart/lease cleanup and identical installed Vina repeats. It is still a
  development preview with scientific orchestration disabled, not full native
  preparation/report/PyMOL/GPU support. Preserve the explicit remaining gates.
- Final bootstrap/shutdown checkpoint `1f1b582` repeats that native acceptance
  successfully (CI 39137350895), with 37 native safety/transport contracts on
  Windows, Ubuntu and macOS 15; local main/Qt suites pass 599/109 tests. The
  working installation and all 697 protected files remain unchanged. Next:
  native scientific dependencies/preparation, full workflow/report acceptance,
  native process-tree cancellation, then separate PyMOL/GPU validation.

### Bounded Mac runtime packaging (authorized 2026-10-17)

- Clean, isolated installation of checkpoint `24700aa` passes CLI/smoke/window
  startup but lacks the embedded PyMOL runtime and optional accepted GPU setup.
  User explicitly authorizes fixing these two installation gaps, without new
  GUI features or scientific engine/settings changes.
- Package the pinned embedded runtime relocatably and the exact accepted Apple
  GPU executable plus AutoGrid, with hashes, source/license provenance and
  prefix-local discovery. Keep Vina the default and GPU explicitly experimental.
- Test in fresh environments without using the working custom PyMOL/GPU paths.
  Do not change working environments, studies, scientific approval rules,
  accepted GPU hash or unsupported-platform guards. No wholesale benchmark rerun.
- Completed 2026-10-18: five fresh environments, public installer/CLI/smoke,
  real embedded/full PyMOL detach/return and ray export, same-seed synthetic AD4
  checks, and exact AutoGrid map-payload parity passed. All 697 protected working
  files remain unchanged. No new GUI/scientific feature or method default.
  See `docs/mac-runtime-packaging.md` for limits, source/licenses and retained
  results, including the rejected initial synthetic test fixtures.

### Approved tabular compound import (2026-10-17)

- User explicitly prioritizes CSV, TSV and XLSX SMILES import now. Reuse the
  existing paginated compound review, selection and screening path.
- Suggest a SMILES column and optional name/ID column, but list every header
  in dropdowns. Suggestions are not approval: **Use these columns** is required
  before parsing/selecting compounds. Editing either mapping clears selection
  and requires approval again. Worksheet choice is explicit for Excel files.
- Preserve exact source hashes, original row numbers, approved column mapping,
  invalid-row diagnostics and selected-subset provenance. Do not evaluate Excel
  formulas, change supplied chemistry to the protocol pH, or start docking.
- Keep SDF/MOL behavior and existing studies unchanged. Tabular files are opened
  individually; folders remain SDF/MOL libraries.
- Implemented: literal CSV/TSV/XLSX reading without new production dependencies,
  explicit mapping approval, worksheet choice, paginated valid-subset selection,
  exact mapping/source-row provenance and source/mapping change guards. Source
  validation passes 87 scientific/workflow and 121 GUI/host checks plus 22 real
  GUI/host/materialization checks. Installation and its repeat acceptance are
  recorded in `docs/tabular-ligand-import-validation.md`; no docking or scientific
  approvals are performed by this validation.

### Optional prediction alongside a bound ligand (authorized 2026-10-17)

- User flags that **Site definition** implies a final, single docking location.
  Rename the initial source choice **Starting point for site review**, with
  inline guidance that one or more regions can be chosen later, here or
  elsewhere. This is wording only: do not change site geometry, selected
  regions, control authority, lookup settings or approved studies.

- User clarification: this remains the ligand-bound workflow. Site discovery
  is a separate choice: use the selected ligand site while still gathering
  related-PDB evidence, or additionally run P2Rank to review other pockets.
  Enabling prediction must not switch the scientific pathway to ligand-free
  docking, change a control into exploratory use, or select alternative sites
  automatically. Control authority remains limited to what was actually tested.
- The explicit unchecked option reads **Also run P2Rank to look for other
  pockets?** Related-structure ligand sites remain directly selectable without
  prediction, alone or together with the input-ligand site; they are not merely
  passive annotations of predicted pockets. If the user explicitly chooses the
  fallback detector, the question names that actual detector instead.
- User accepts clear **recommended** labels instead of forcing every option
  on. Mark experimental-ligand redocking (when suitable), related-public-PDB
  lookup (internet required), and P2Rank for additional-site review. Preserve
  all existing selections/defaults, offline mode, exploratory approval and
  separate explicit box selection. This is guidance, not automatic authority.
- User prefers independent checkboxes over named combinations. Present a
  redocking checkbox alongside existing PDB-lookup and optional-prediction
  checkboxes. Keep new-structure versus saved-protocol reuse as the separate
  starting choice. Preserve the existing serialized pathway and all host
  authority checks; unchecking redocking must keep the selected ligand site
  rather than silently switching the study to predicted pockets.
- Checkbox layout installed after the user's explicit installation request.
  All 108 installed GUI/workflow checks pass; source/installed module hashes
  agree and existing study-state hashes are unchanged. Backup and logs:
  `validation/runs/site-options-checkboxes-20261017/`. No preparation or docking
  was run during this installation.

- User explicitly requests P2Rank as an option even with a bound ligand.
  Add an optional prediction checkbox to ligand-guided/control preparation;
  retain the exact bound-ligand site, predict on the ligand-removed prepared
  receptor, and review both sources before any docking. This closes the same
  site-discovery acceptance gap as universal related-ligand lookup.
- Keep offline prediction independent of online evidence lookup. Do not invent
  a P2Rank score for a ligand-defined site, silently substitute a detector,
  reapprove old studies, or extend a control to untested regions.
- Implemented and installed with recoverable backups. Fresh installed 2R5P/MK1
  preparation runs P2Rank and related-entry lookup, retains P1/P2/P3, a separate
  evidence-defined L1 and input-defined B1, and stops before approval/docking.
  The input ligand adds no supporting-evidence observation; the recorded input
  PDB entry is excluded from related-entry counts. 254 scientific/workflow,
  106 GUI and 28 retained-engine checks pass. Details:
  `docs/site-first-ligand-evidence-validation.md`.

### Related-ligand lookup independent of input ligand/pathway (authorized 2026-10-17)

- User requires public ligand-site evidence lookup whether the input is apo or
  ligand-bound and across preparation pathways, because users may choose more
  than one site. This corrects a workflow gap: the known-ligand control route
  currently hides the lookup option and bypasses the evidence review.
- Keep online lookup optional with explicit local-only/unavailable/partial
  statuses. Preserve non-P2Rank ligand-defined alternatives and multi-region
  selection. A control of one exact ligand/site does not validate other sites,
  overwrite an approved protocol, or authorize docking automatically.
- User chooses site review before redocking. Implemented and installed:
  prepare/lookup, explicit multi-site review, then exact-input control. Only
  the tested scope can acquire control authority; a separate multi-site
  exploratory protocol still requires explicit approval. Final native GUI/host
  acceptance searched 20 other entries and retained 20 ligand observations,
  excluding the reference 2R5P entry; no docking or scientific approvals were
  performed. Existing studies/results are hash-unchanged. Acceptance and limits:
  `docs/site-first-ligand-evidence-validation.md`.
- Acceptance: lookup is not suppressed merely because a ligand is present;
  independent ligand-defined sites remain visible/selectable; offline/failure
  paths retain preparation and do not claim no evidence; control authority
  stays attached to the tested receptor, region, ligand, engine and settings.

### Raw-input end-to-end coverage (authorized 2026-10-17; paused for preparation defects)

- User chooses three sequential full workflows rather than nine combinations:
  fresh 2R8N download/Vina; local 2R8N PDB/QuickVina-W; ligand-present
  2R5P/MK1/experimental AD4. Preparation is new for each case. Separate explicit
  site/authority approvals are retained; exploratory AD4 is not control-validated.
  Records: `validation/runs/full-scratch-two-paths-20261017/`.
- First fresh preparation reproduces the approved receptor SHA256 and all six
  P1 geometry values exactly; fresh public-PDB lookup records 18 observations
  across 20 examined candidate entries. Approval persisted, but the GUI received
  an invalid host response frame. The existing lookup worker prints progress to
  stdout (`docking_universal_pocket_evidence.py`), shared with host JSON replies.
  Reopening the host reads the saved approval correctly; continuation did not
  repeat preparation or scientific decisions. Record this transport finding;
  do not silently interpret an acknowledgement error as a failed mutation or
  rerun science. No production fix has been installed for this finding.
- User requests investigation of the stopped local-PDB mismatch. Retained-input
  comparison shows identical original/filtered heavy-atom coordinates. Native
  mmCIF Reduce2 succeeds, but the wrapper searches only for PDB output and falls
  back. The PDB filter loses crystal context; Reduce2 shifts/boxes the receptor,
  while public-PDB evidence remains in the input frame. P1's physical site is
  unchanged under the translation, but its 17 evidence matches become zero and
  an extra ligand-defined candidate appears. Two PRO1 hydrogens/terminal-charge
  changes and optimization flips additionally distinguish the preparation
  routes. No new calculation or production fix was made during diagnosis.
  Findings: `validation/runs/full-scratch-two-paths-20261017/receptor-investigation/findings.md`.
  Correct native-format auditing and frame preservation, then validate both
  input routes before further engine runs; do not approve the mismatched
  evidence merely to finish the series.
- User authorizes the fixes. Native mmCIF output auditing/conversion and PDB
  crystal-context preservation are now implemented and installed with backups,
  together with fixed-backbone coordinate checks and stderr-only evidence
  progress. Both installed raw-input routes pass real Reduce2/Meeko/P2Rank
  preparation using the bundled minimal GeoStd core. All 754 heavy atoms and
  396 backbone anchors are preserved; both routes recover 17 P1 evidence
  associations locally from retained observations. Charges/types and heavy
  coordinates agree; two added H coordinates differ by 0.001 Å rounding.
  No docking or old-state writes occurred. P1 geometry matches the old box,
  but the corrected receptor differs from the previous fallback receptor;
  renewed preparation approval is required before the remaining engine runs.
  Details: `docs/reduce2-frame-validation-2026-10-17.md`.

### Fresh-study protocol reuse (authorized 2026-10-17)

- User selects remaining item 2: import a saved protocol into a fresh study,
  select compounds, screen, and reopen results. Inspection found no independent
  GUI import entry point. Add that focused route with read-only integrity and
  settings review, explicit import, a host-owned immutable bundle snapshot and
  unchanged scientific authority. Reuse locked preparation/settings; do not
  rerun receptor preparation or silently approve exploratory screening.
- Verify damaged/changed bundles, stale revisions, duplicate imports and
  existing-study rejection. Run a small real sequential screen in an isolated
  study, then reopen results and compare retained protocol/input identities.
- Implemented and installed with recoverable backups: 127 GUI/host checks,
  53 protocol/report/import checks, 24 real workflow assertions and 61 native
  viewer checks against each of source and installed files pass. Selected two
  of three SDF records; 25 actual Vina searches completed using unchanged locked
  settings, with no receptor preparation. Fresh-host reopening passes and the
  original study/bundle are unchanged. Fixed inherited detector-version
  provenance in reuse reports. Details/limitations:
  `docs/protocol-reuse-validation.md`; records:
  `validation/runs/protocol-reuse-20261017_b/`.

### Report-only static figures; keep interactive review (authorized 2026-10-17)

- User explicitly confirms removal of direct static-figure viewing: leave
  interactive views. Remove the Decision figures browser, its zoom/full-screen
  controls and static-figure export entry. Keep interactive candidate plots,
  pocket selection, linked 2D/3D inspection, pose/cluster browsing and retained
  PyMOL scenes. Static report panels stay in reports and on disk; Open report
  actions remain. Separate scene discovery from static image decoding, and
  verify approval gates, detached views and exports without scientific reruns.
- Implemented: 384 GUI/report/workflow checks and 92 native PyMOL checks pass.
  The three changed GUI modules are installed with recoverable backups; the
  original study remains unchanged. Native checks use retained poses only.
  All 61 retained-cluster checks also pass against the installed GUI files.
  Records: `validation/runs/gui-interactive-only-20261017/`.

### Synchronize production report generators (2026-10-17)

- User additionally requests standalone protocol-only acceptance for Vina and
  experimental AD4. Verify engine-specific selectable settings, the planned
  energy explanation, actual AD4 grid geometry and absence of fabricated docking
  results. Correct no-run-manifest pocket selection to follow the approved box,
  not the first generated candidate. Reuse retained inputs/figures in isolated
  report copies; no docking or original-study changes.
- User authorizes synchronizing the recent report/label changes across report
  generation paths. Share compact protocol and result tables across PDF,
  HTML and Markdown; preserve machine-readable diagnostics. Carry numeric
  pocket scores/probabilities into portable protocols and remove the inherited
  report placeholder. Retain original studies and scientific outputs; no new
  preparation, docking or clustering. Details: `docs/reporting-consistency.md`.

### Engine-specific energy table labels (2026-10-17)

- User clarifies the location: beside the best docking score in the results,
  not in configured-protocol options. Add a Scoring function column immediately
  after Best docking score in the multi-ligand overview, and a row immediately
  after Best retained docking score in individual summaries. Values are AD4
  or Vina (including QuickVina-W); existing energy headings/units are unchanged.
  Identify the engine from the retained protocol/manifest, not the current
  runtime. Unknown historical engines show Not recorded; no invented
  scoring identity or changed values/rankings.

### Reader-facing results summary (2026-10-17)

- User identifies excess diagnostic detail in the main compound summary.
  Remove seed support, conformer support and selected-representative counts
  from that table across report routes. Retain the diagnostic fields in the
  result records and scientific artifacts; keep energies, top-cluster
  population and distinct pose-cluster count visible. Presentation-only.

### Saved 3D residue-label legibility (2026-10-17)

- User requests more prominent report callout typography. Switch the shared
  saved-figure font from Sans to Sans Bold, keeping size 40 and the compact
  callout placement unchanged. Six retained examples are ray-rendered in an
  isolated copy; the two changed PDF pages are visually checked, with the
  other six pages pixel-identical to the prior reviewed report. All 61 focused
  tests pass. No docking, coordinates, clustering or camera changes.

### Configured-protocol report cleanup (2026-10-16)

- User explicitly requests only selectable options in this report section.
  Use one allowlisted table across report routes; exclude fixed defaults,
  derived results, implementation limits and approval/file metadata. Retain
  technical provenance in the existing protocol/study records. Actual AD4
  search-grid dimensions stay with pocket geometry. Presentation-only work;
  no docking, preparation, scoring or clustering changes.

### Isolated AutoDock-GPU Apple-Silicon trial (2026-10-16)

- Current completion: numerical reference/KNI follow-up, native adapter, two-
  compound GUI/protocol/screen/report/reopen, 59 native PyMOL checks and native
  failure/skip/tamper/cancellation checks pass. 374 regression tests pass.
  The optional engine uses the shared reporting pipeline and its own AD4
  parameters. Vina stays the default. The GUI and README now include detailed
  teaching copy. Local backed-up installation and all 59 installed native viewer
  checks also pass; Vina remains the initial GUI choice. Windows/Linux remain an architectural goal, not acceptance
  inherited from the Mac. See `docs/ad4-gpu-integration.md` and its separately
  recorded local installation status. Historical trial restrictions below are
  point-in-time records, superseded only within this accepted scope.
- User now authorizes completing the remaining numerical investigation,
  finishing the KNI-577 audit, then optional-engine integration and complete
  GUI/protocol/report/failure/cancellation/reopen acceptance. This supersedes
  the earlier validation-only restriction, conditional on correctness gates.
  Preserve Vina defaults and studies; use one common report/visualization
  pipeline for all engines, with explicit engine-specific energy and method
  labels. Do not enable an engine or relax a gate to complete the checklist.
- Current numerical work first checks the retained tipranavir state at the
  8 Å intramolecular cutoff. No new docking is needed to isolate its arithmetic.
  Further native searches are sequential and scoped to a declared validation
  purpose, not duplicate timing or preparation runs.
- Full retained-workload benchmark completed: all 30 searches / 600 checked
  poses, six representative PLIP/2D/ray-rendered 3D sets and visually reviewed
  seven-page AD4 PDF. GPU docking phase 356.98 s versus historical CPU8 499.31 s.
  Stage-summed active processing 427.83 s versus 581.60 s, not an uninterrupted
  total: initial report elapsed 648.91 s including manual recovery. Isolated
  launcher import-path failure and a rejected 15-unit diagram layout are retained;
  explicit continuation uses supported 20-unit spacing and unchanged gates,
  reusing completed work without redocking. Report-only pagination/rank-order
  corrections and QA are separate. No preparation, original study/default change,
  production engine installation or numerical-acceptance claim. Final record:
  `validation/runs/autodock-gpu-mac-20261016/full-screen-20261016/completion.json`;
  detailed timing/recovery boundaries in `docs/docking-performance.md`.
- User authorized running the full original two-compound workload on the corrected
  GPU engine: all three retained conformers and five original seeds, sequentially,
  no new preparation or production integration. Use explicit AD4 scoring labels,
  exact native output/chemistry provenance and shared clustering/PLIP/2D/3D stages
  where engine-neutral; create a labeled benchmark PDF rather than a misleading
  Vina production report. Keep the separate numerical gate unresolved and retain
  original protocol/study unchanged. Time setup, searches and downstream work
  separately; a historical cross-engine comparison is not equal-effort hardware
  acceleration or experimental hit validation.
- Broader assessment completed: 32 searches / 640 chemistry-checked poses, all
  eight same-seed pose/population/score repeats match across four supported
  controls and two stopping settings. Primary recovery within 2 Å is 2/3 seeds
  for indinavir and 3/3 for tipranavir, KNI-577 and imatinib in both arms. A
  separate added-atom-type numerical audit stops on tipranavir: all winners
  agree within 3.63e-6 kcal/mol, but one non-winning state differs by 0.00093215
  kcal/mol near zero and fails the predeclared 1e-5 scaled gate. Do not relax
  the gate or claim expanded numerical acceptance; isolate the retained-array
  residual first. KNI-577's extra audit was not launched; geldanamycin macrocycle
  types remain unsupported here. No active workers or production changes.
  Results/limits: `docs/autodock-gpu-control-assessment.md`; README now records
  upstream fixes and links the exact source patch outside run directories.
- User authorized continued scientific assessment before offering an optional
  engine, explicitly accepting documented Vina/AD4 differences, not same-engine
  nondeterminism. Test four retained crystal controls with three seeds plus a
  first-seed repeat, heuristic/autostop and declared fixed-budget arms, no
  preparation reruns or Vina reruns. Keep unsupported macrocycle types explicit,
  original inputs intact and production integration pending review. Document
  upstream source corrections and safety guards in the main README.
- User authorized the next isolated investigation of the remaining one-work-item
  failure and wider population energy discrepancies. Test GPU event completion /
  launch-size controls and matched-coordinate/component scoring references; no
  production installation, preparation changes or relaxed acceptance tolerances.
- Completed that follow-up: 48 additional searches, one expected native rejection
  without a GPU launch, ten unit tests passing. One-work-item still fails with
  profiling/chunking/explicit completion; its precise defect remains unresolved.
  An isolated guard now rejects it, while 32/64/guarded-128 repeat controls pass.
  Matched-coordinate/formula references explain the large energy tails: CPU
  0.01 Å distance tables and different dielectric/desolvation formulas were being
  compared with GPU continuous evaluation. Independent GPU-formula bounded-
  population residual maxima are 0.000307 / 0.000264 kcal/mol, with every one
  of 6,000 population entities retained. No score rewriting or production install.
  Full extremes/small cached-energy differences and limits remain explicit:
  `docs/autodock-gpu-numerical-validation.md`. All diagnostic workers exited.
- User subsequently authorized comprehensive same-seed diagnostics. Isolate
  fixed-generation/early-stop-disabled repeats, genetic search versus local
  refinement, host initialization and GPU kernel behavior; instrument/build
  pinned-source diagnostic variants as needed. Preserve original results and
  production settings; no preparation repeats, remote jobs or integration.
- Completed 213 diagnostic invocations: seed/host initialization and initial GPU
  scoring match; divergence first appears in ADADELTA forces. Identical-coordinate
  gradient probes expose a non-atomic/atomic shared-force race between inter-
  and intramolecular loops. A single barrier makes the standard 128-work-item
  candidate match in traced/untraced short searches, full-budget repeats on both
  ligands and original-autostop repeats. No production install/default changes.
  One-work-item repeats still fail even with that barrier, and population energy
  residuals remain a separate numerical gate; not blanket production acceptance.
  Seven native unit tests pass, all diagnostic workers exited. Evidence and
  complete unsuccessful controls: `docs/autodock-gpu-reproducibility.md`.
- User authorized testing option 1 after the experimental GNINA Metal search
  failed: official AutoDock-GPU on the local Apple GPU, not production integration.
- Pin the official release/source and verify native GPU execution. Reuse exact
  retained receptor/ligand PDBQT inputs and generate AutoDock4-specific maps in a
  new validation directory; no preparation/default/study changes or remote jobs.
- Start with indinavir crystal recovery and the slow flexible current-screen
  ligand. Report AutoDock4 scores separately from Vina, actual search budgets,
  map/setup/search times and chemistry/frame checks. Different engines are not
  equivalent searches, and a launch/smoke pass is not scientific validation.
- No system/Homebrew upgrades, disabled security controls, duplicate jobs or
  automatic failed-job restarts. Stop at unsupported-input or correctness gates.
- Completed the official unmodified v1.6 OpenCL pilot on Apple M2 Max: two cases,
  two seeds plus first-seed repeat, 20 LGA winners each (120 poses). Chemistry/
  charge/type and 3D stereochemistry checks pass; same seeds are not bit-identical.
  Fast autostop defaults rank indinavir at 4.15/3.71 Å, repeated seed at 1.77 Å.
- A separate declared no-autostop diagnostic reused maps with the original
  heuristic's explicit 5,210,753 evaluation ceiling: both indinavir seeds rank
  ~1.64 Å poses first in ~32 s process wall. Forty additional poses pass the
  chemistry checks. Historical eight-thread Vina searches are ~45–46 s with
  1.22/1.26 Å top-pose RMSDs; different search/scoring/timing boundaries prohibit
  claiming equivalent-workload GPU speedup. No analogous no-autostop screen run.
- Low-energy run-winner CPU/GPU total-energy residuals are small, but larger
  discrepancies exist elsewhere in the populations and remain unaudited. Not
  production acceptance. No installation, default change or active worker remains.
  Full evidence/limits: `docs/autodock-gpu-mac-trial.md`.

### Experimental Apple-GPU docking feasibility (2026-10-15)

- User explicitly authorized investigating native Apple-GPU acceleration after
  declining further CPU job-splitting tests. Evaluation is isolated; no change
  to production Vina, receptor/ligand preparation, studies, settings or GUI.
- Audit actual search kernels and build requirements before compiling third-
  party code. Distinguish search acceleration from CNN rescoring, verify Metal
  availability, and use a pinned source checkout. No system/Homebrew upgrades,
  new remote jobs or structure uploads. Do not revive cancelled CPU tests.
- Prioritize the experimental GNINA Metal contribution for a same-engine CPU /
  GPU comparison with CNN scoring disabled; assess Vina scoring/input parity
  separately from stock Vina. At initial inspection Druse required macOS 26
  while this Mac ran 15.7.9; no OS upgrade was performed by the agent.
- Gate any docking benchmark on a successful isolated build, visible actual GPU
  work, stable chemistry/atom mapping, fixed inputs and an honest matched search
  budget. Failed builds, unsupported preparation and differing algorithms must
  be reported explicitly, not silently worked around or called equivalent.
- User independently upgraded to macOS 27.0.1. Scientific Python/RDKit/gemmi/
  Meeko and Vina load correctly; 91 GUI/workspace regressions pass. A pinned
  GNINA shader probe ran on the Apple M2 Max: scalar multiply, pair energy/
  forces, curl/bounds correction and energy reduction pass synthetic reference
  checks (maximum observed absolute error 1.53e-5, tolerance 1e-4). All six
  shaders compile at runtime; tree kernels have not been numerically tested.
- User explicitly approved the optional Apple Metal compiler installation and
  full isolated validation. Component 17C7003j is installed; explicit toolchain
  selection works although unqualified `xcrun metal` does not locate it.
  Full engine is not built and no docking speedup has been measured.
  Other dependencies must stay in an isolated
  build prefix. Evidence: `docs/apple-gpu-feasibility.md` and the post-update
  `metal-probe.json` in the isolated validation run.
- Full isolated validation subsequently **failed acceptance**: loader and spline
  pointer repairs allowed all 11 libmolgrid native tests and five GNINA numerical
  checks across three seeds to pass. Direct retained-PDBQT round-trip chemistry
  verification failed; explicit Meeko-mapped SDF retained chemistry/coordinates.
  The first full Metal indinavir search then crashed in the atom/tree mapping
  path; remaining searches/repeats were not run after that gate. No speedup or
  production readiness is established. All workers exited; no automatic restart.
  Details, patches and retained failure summaries: `docs/apple-gpu-feasibility.md`.

### Full five-seed concurrency follow-up (2026-10-15)

- User requested testing the full roughly twelve-minute example after the
  two-seed pilot and noted compound size as a likely bottleneck.
- Run all five retained seeds × three conformers × two compounds: thirty
  searches / ten compound-seed batches for each 1×8, 2×4 and 4×2 layout. One
  pass per layout (ninety searches), explicitly not repeated medians. Preserve
  chemistry, search effort and per-pose output settings; no production changes.
- Reuse preparation and omit PLIP/reports to isolate docking throughput. The
  historical 729.08 s full worker time is context, not a contemporaneous equal-
  scope timing baseline. Report per-compound search time separately from total
  concurrent wall time; sums of overlapping search times are not elapsed time.
- Retained inputs: 37 heavy atoms / 15 RDKit rotatable bonds versus 27 / 3.
  The larger, more flexible compound consumed 422.65 of 489.64 s of prior
  eight-thread search time (86.3%). This comparison does not isolate size from
  flexibility/chemistry. Do not reduce sampling or promise concurrency gains.
- Keep active-GUI guard, cancellation, input/implementation hashes and complete
  output checks. Preserve the original two-seed harness snapshot in its run.
- Cancelled at the user's request during the first 1×8 arm: the user decided
  further splitting tests were not worth pursuing. The coordinator and recorded
  dispatcher/API workers exited; no full arm completed. Retain the interrupted
  outputs/logs, but do not use them as full-workload timing results or restart.
  Results: `validation/runs/vina-concurrency-full5-20261015/summary.json`.

### Isolated Mac CPU-concurrency pilot (2026-10-15)

- User explicitly authorized testing option 1: one 8-thread worker versus two
  4-thread workers versus four 2-thread workers. This is an isolated benchmark,
  not authorization for a production scheduler or concurrent user studies.
- Reuse the two-compound 2R8N screen's three prepared conformers and first two
  matched seeds: four compound/seed batches, twelve searches per arm. Repeat
  each layout twice in reversed order (72 searches). Use the installed API
  batch path, with identical effort 16, 15 requested poses, 8 kcal/mol window,
  refinement, maps and chemistry. No preparation, PLIP or report regeneration.
- Limit simultaneous docking-search threads to eight, record total arm wall
  time, check every complete output against its retained seed/conformer result,
  and verify original input/reference/implementation hashes. Abort the pilot
  if another GUI calculation starts; never stop the user's calculation.
- Keep all results in a fresh validation directory. No production changes,
  silent restarts, remote/GPU jobs or new scientific-validation claims.
- Started in `validation/runs/vina-concurrency-20261015/`; 23 combined batch and
  benchmark tests pass. No competing GUI calculation was running at launch.
- Completed all six arms: median twelve-search wall time 205.07 s (1×8),
  221.85 s (2×4, 8.2% longer), 344.06 s (4×2, 67.8% longer). All 72 complete
  outputs match the corresponding retained references; post-run verification
  reconfirmed source/reference/implementation hashes. Keep sequential eight-thread
  execution for this workload. No production scheduler/default change or
  automatic installation. Larger/differently balanced libraries remain untested.

### Explain and expose screening CPU choices (2026-10-15)

- User explicitly requested keeping eight threads as the practical default and
  explaining the available choices in the GUI after the three-target pilot.
- Keep the existing bounded eight-thread Apple-Silicon Vina policy and existing
  overrides. Add application-default, engine-automatic and custom-count choices
  to Screen ligands, with visible teaching copy. Higher counts are permitted,
  not promised faster. This is execution, not search effort or parallel jobs.
- Apply a custom/automatic choice only to the newly launched screening process;
  inherit existing environment/config policy when application default is chosen.
  Preserve the reusable protocol and actual per-docking CPU/source manifests.
- Acceptance: GUI default/automatic/custom values and launch payload, host
  validation and isolated child environment, no changed scientific settings,
  existing CPU-priority tests, and readable narrow-screen layout. No redocking.
- Completed: 103 targeted GUI/host/docking-runner tests pass; 77 native layout
  and control checks pass at 960/1100/1440 widths, including custom counts.
  Three installed GUI/workflow files match tested source; installed controls
  and the unchanged eight-thread default on this Mac were verified. Relaunch
  the desktop to load the new controls. Existing protocols/runs are unchanged.

### Broader CPU validation and persistent Vina batches (2026-10-15)

- User explicitly authorized a broader timing comparison followed by integration
  of the validated persistent-worker/shared-grid path. Supported screening is
  too slow; the current CLI starts a new engine for every conformer.
- Compare 4/8/12 threads twice in varied order on retained indinavir/protease,
  imatinib/Abl and geldanamycin/HSP90 inputs: one fixed starting conformer and
  two matched seeds per case, exhaustiveness 16, 15 poses, 8 kcal/mol window.
  No preparation, PLIP or report reruns; these are timing/implementation checks,
  not new conformer-method claims or a small-ligand/general-hardware survey.
- Integrate one persistent Vina API worker per prepared-ligand batch/seed, with
  all atom-type maps generated before loading ligands and reused in memory.
  Preserve exact search settings, rigid-receptor refinement, output names,
  skip/failure behavior, run provenance and single active scientific job.
- Auto-selection must check supported Vina version/runtime and config options
  before any search; unsupported paths retain the existing CLI with an explicit
  reason. Never silently rerun failed API searches through a different backend.
  Retain a CLI override for comparison/troubleshooting. No concurrent docking
  jobs, GPU implementation, altered chemistry or reduced search budget.
- Acceptance: unit tests for batch map reuse, per-ligand failure isolation,
  skip-existing, settings/version gates and cancellation; real output comparison
  against the CLI on multiple retained targets and the current screen. Record
  runtime and pose equivalence separately. Other engines/GPU remain evaluation
  work after the supported CPU path is measured and verified.
- Implementation is complete in source. Twenty-two targeted execution tests,
  the CLI shell suite, 107 host/GUI regressions and the broader workflow/process
  tests pass. Managed Conda direct-executable discovery was checked without
  docking. Native acceptance passed all 22 checks: nine complete outputs match
  CLI references, skips preserve bytes without maps, and bad-ligand isolation
  passes. The three execution files were installed only after acceptance;
  independent SHA-256 verification confirms the installed tested versions.
- Completed thread pilot: median two-seed worker seconds at 4/8/12 threads are
  indinavir 166.08/94.87/89.20, imatinib 48.71/28.08/28.80, and geldanamycin
  226.34/121.02/121.25. All 36 complete outputs match corresponding case/seed
  references across counts/repeats. Eight is not universally optimal; no default
  or scientific setting changed. Preparation and analysis were not timed.
- The fresh current-screen three-conformer API batch took 14.57 s versus
  13.87 s for same-thread direct CLI: slightly slower, not a demonstrated
  whole-screen speedup. Installed persistence is per compound/seed batch, not
  across the whole study, and is not a GPU backend. Original data are unchanged.
- CPU pilot: `validation/runs/vina-three-target-threads-20261015/`; gated native
  acceptance/installation: `validation/runs/vina-batch-acceptance-20261015_b/`.
  The earlier acceptance directory records cancellation of its waiting-only
  coordinator before any docking; it is not the active acceptance run.
- The quiet completion monitor confirmed final success and was paused after
  completion; it did not restart or duplicate any work.
  GPU feasibility findings and backend guarantees: `docs/docking-performance.md`.

### Cluster PLIP display and CPU-thread execution correction (2026-10-15)

- User explicitly requested automatic PLIP contacts while browsing retained
  docking clusters, and implementation of the faster CPU setting, then asked
  about counts above eight. This corrects the supported Results review step:
  previously ordinary cluster browsing loaded ligand coordinates alone while
  the paired review loaded the contacts from the same retained XML.
- Smallest correction: load exact representative/receptor/report together,
  show contact residues and the existing thick, colored contact geometry, offer
  a compact 3D-only clickable type key, contact/cartoon/label toggles, and borrow
  those same controls in full detached PyMOL. No PLIP rerun or report rewrite.
- Clear old geometry and residue sticks on pose changes; missing/mismatched
  reports fail closed with an explicit message. Same-receptor camera is retained;
  paired review restores the previous cluster's contact state and type choices.
- CPU override: `dock --cpu N` or `DOCKING_UNIVERSAL_CPU=N`, including automatic
  `0`. Explicit CLI/environment/config choices take precedence over a bounded
  eight-thread Apple-Silicon Vina default; other platforms/QuickVina-W retain
  automatic behavior. Record count and source in each docking run manifest.
  This thread policy is not the benchmark's shared-grid API execution backend;
  no claim that changing threads alone reproduces its full elapsed-time gain.
- Additional timing pilot: sequential 12/8/10-thread arms, both compounds and
  three conformers, two matched seeds, unchanged per-search sampling. It reuses
  preparation and omits analysis/report generation. All timings and full-output
  equality are retained in `validation/runs/vina-threads-20261015_12_8_10/`.
- Acceptance: unit regressions plus native six-representative checks for exact
  PLIP contacts, independent toggles, camera preservation, paired/full-window
  restoration, missing-report clearing and unchanged source data. No unrelated
  GUI feature, new scientific method or parallel scientific jobs are added.
- Completed pilot: 8 threads 197.45 s, 10 threads 207.04 s, 12 threads
  223.13 s; all 36 complete outputs match their retained baseline outputs.
  Keep the eight-thread default; expose higher counts as explicit overrides,
  without a universal performance claim. Targeted unit coverage: 131 tests plus
  eight PyMOL bridge tests. Native real-compound/cluster navigation, paired and
  full-window checks passed using a disposable copy of the completed study;
  the real study and original diagrams/reports remained unchanged.

### Screening duration retention and isolated execution benchmark (2026-10-15)

- User requested a full same-protocol example against the retained two-compound
  2R8N screen and preservation of elapsed time in Screen ligands.
- Retain total wall time from existing job start/finish timestamps, including
  preparation, docking, analysis and reporting; update it while running and keep
  it after completion/reopening. Unknown/missing timestamps stay explicitly
  unavailable. No authoritative-state edits or new timing source are needed.
- Isolated, sequential shared-grid Vina API benchmark: automatic CPU versus
  eight threads, exact retained prepared inputs, five seeds × three conformers ×
  two compounds, same box/receptor/refinement/search settings, same retained
  2 Å clustering override and top-three analysis/report pipeline. No production
  default change, GPU port, parallel jobs, new chemistry or duplicate baseline.
- This protocol is exploratory-authorized, not experimentally pose-recovery
  validated. Compare to historical docking poses, not to invented crystal poses.
  Instrument setup/grid/search/analysis separately; historical worker timing is
  729.08 seconds, distinct from the user's roughly 16-minute observation.
- Retained baseline/protocol remain hash-verified unchanged. Preparation reuse
  must be disclosed; eight threads does not mean affinity to performance cores.
- Run: `validation/runs/vina-execution-20261015_095135/`.
- Completed: automatic shared-grid execution plus analysis/reporting 10:31;
  eight threads 9:42, versus historical supervised 12:09. Exact preparation was
  reused, so this is not a matched full-preparation timing comparison.
- All 30 PDBQT outputs (450 poses), two cluster tables and six PLIP interaction
  subtrees per arm match the baseline. Both complete reports were generated.
  A wrapper runtime error was explicitly recovered in analysis only, without
  rerunning completed docking. Source protocol/baseline hashes are unchanged.
- Installed duration display passed 105 targeted regressions and seven native
  read-only/reopen checks. Production search/thread settings remain unchanged.

### Selected-compound screening: visible worker phases (2026-10-14)

- Accepted current screening-step correction: the user cannot tell which
  compound or operation is running; a generic count obscures preparation and
  slow PLIP/rendering phases. Add immediate submission feedback and atomic,
  advisory parent/compound worker milestones consumed by the existing host poll.
- Show compound index/name, protocol pH during state/conformer preparation,
  ligand atom preparation, site/repeat/seed during docking, clustering, 3D/PLIP
  generation and the final library report. Preserve terminal process authority;
  a phase record/output file never establishes scientific success.
- Count both single/multiple-site outputs; label the initial job count as planned
  because state enumeration may change it. Do not infer full completion from
  reaching that estimate. Failed earlier compounds remain explicitly disclosed.
- Label library depictions as input chemistry/charge, not pH-adjusted prepared
  states. No preview chemistry, molecule spacing, locked parameters or docking
  defaults change. Existing running jobs are not stopped/restarted for this.
- Acceptance: advisory I/O failures do not stop work, bad/missing records fall
  back safely, phases reach the GUI, custom pH retained, launch is visibly pending
  before the host call, no duplicate or real docking jobs during validation.
- Verified: 60 scientific/worker tests and 100 GUI/host regressions pass, plus
  12 native phase-polling/failure checks and 19 real-host library/viewport checks.
  Results: `validation/runs/screening-feedback-20261014.JNvSHZ/`. The active user
  screen was read only and left running; no scientific commands were duplicated.
- Broader journey suite: five of six pass; the known-ligand control fixture
  fails before creating any job with "Control output directory must not already
  exist" after component preflight. Reproduced with the prior installed desktop
  module too, so this is a pre-existing separate control-startup acceptance bug,
  not evidence that this screen failed. Retain for the next end-to-end correction.

### Screening settings: brief visible explanations (2026-10-14)

- Accepted teaching/usability correction: representative count and clustering
  distance were unexplained in the supported screening step. Add concise inline
  help for output, analysis, representative count, RMSD cutoff, failure handling
  and exploratory authorization; no new settings or workflow branches.
- Distinguish pose groups from compounds/total poses, and receptor-frame
  clustering from RMSD to an experimental reference. Preserve the 1.5 Å default
  and explicit saved overrides, all payloads and locked-protocol chemistry.
- The user confirmed molecule whitespace is acceptable: leave the renderer,
  preview sizing, margins and navigation unchanged.
- Acceptance: readable wrapping help at small/large widths, unchanged values and
  launch signals, no docking or modification of an existing study/protocol.
- Verified: 100 GUI/host regressions and 41 isolated native checks at
  960/1100/1440 widths; help wraps without horizontal scrolling or clipped text.
  Results: `validation/runs/screening-guidance-20261014.JcOFRo/`. Molecule
  rendering and preview geometry were not changed.

### Paginated ligand-library review (2026-10-14)

- Accepted usability/performance correction requested by the user: large SDFs
  currently instantiate every GUI row and reparse the full library per preview.
- Render 50 rows per page by default, adjustable page size and explicit previous/
  next/jump navigation. Selections are library-wide, survive page changes and
  still drive the exact workload/run subset. Page navigation is not selection.
- Select-all/clear explicitly cover all pages; invalid rows remain visible and
  cannot be selected. Pagination does not drop or limit source records.
- Cache reviewed molecule snapshots and a bounded number of 2D previews in the
  scientific host. Use file-change guards for preview reuse and full source-hash
  checks before workload/launch; no weakened scientific source validation.
- Validate 1,000/10,000-record libraries and cross-page selection. This remains
  initial full-library indexing, not unlimited-memory streaming or CSV/XLSX work.
- Compound-cycle jump correction: use the same visible-cell navigation table as
  pocket review, and a paint-only preview widget whose layout hints do not change
  for loading/errors/images. Do not recenter visible text or resize the preview
  when focus/current compound changes.
- Verified: 57 scientific/import/screening regressions and 99 GUI/host regressions
  pass. Native checks with small and 10,000-record sources preserve layout and
  table/outer scroll positions for clipped-cell clicks, including focus entering
  from another field. Cross-page selections drive the exact host workload.
- Synthetic size test repeats retained 28-heavy-atom rilpivirine records: 1,000
  indexed in ~0.24 s, 10,000 (~65 MB) in ~2.39 s; cached preview ~0.0003 s and
  full-hash subset validation ~0.087 s at 10,000 on this machine. This is an input/
  UI-size test, not diverse-library chemistry or docking-performance validation.
- Results: `validation/runs/ligand-pagination-20261014.J1773e/`. No docking jobs
  ran, source coordinates/protocol were unchanged. Host caches at most two binary
  library snapshots and 32 images per snapshot; fresh full hashes gate launch.

### MOL ligand input (2026-10-14)

- Accepted bounded input correction: the chemistry reader supports MOL, but GUI
  selection and folder/workload discovery only offered SDF.
- Single V2000/V3000 MOL, case-insensitive SDF/MOL folder discovery, readable
  picker labels and CLI parity. MOL imports must contain exactly one valid
  molecule; normalized internal SDF retains original source provenance, bond
  orders, charges, stereo, hydrogens and input coordinates. Normal protocol
  preparation still runs later; importing does not dock or approve anything.
- Verified with V2000/V3000, mixed/upper-case folders, typed stereo/charge/H and
  coordinate preservation, invalid and multi-record MOL rejection, and GUI picker
  regressions. Installed together with the accepted compound-selection slice.

### Selectable ligand-library review and tabular SMILES import (2026-10-14)

- User explicitly changed priority: implement SDF/MOL compound selection next,
  after completing MOL input support. This is accepted under the scope gate.
- Smallest vertical path: SDF/MOL record table, 2D preview, explicit selected
  subset, workload/run parity, source-record identifiers and hashes in the run
  record. No silent filtering, deduplication or default chemistry changes.
- Tabular extension remains a separate follow-on: explicit SMILES/name column
  mapping, sheet choice for XLSX, per-row parse errors and exact original row
  provenance; never guess a column, evaluate formulas, or discard invalid rows.
- Follow-on explicitly authorized and implemented 2026-10-17 (see the current
  approved-tabular entry). Header detection suggests only; user approval is
  required. The earlier deferral below describes the original SDF/MOL milestone.
- Cost: adds a review/import state and new provenance/host payload contracts,
  plus table dependencies and failure handling. Finish/test the SDF/MOL selection
  path before adding CSV/XLSX. Existing all-compound CLI screening stays available.
- SDF/MOL selection implemented: asynchronous read-only host inspection/2D
  depiction, no automatic row selection, checkbox-driven hash-bound subset,
  read/preview/error gating and retained full record ledger. Changing selection
  invalidates workload; changed files fail before worker launch and again before
  CLI materialization. Only selected records enter docking outputs/reports.
- Verified: 54 scientific import/selection/screening/chooser regressions, 95 GUI/
  host-client regressions, and 15 native real-host checks at 1440/1100 widths.
  Native acceptance never launched docking and left the protocol byte-identical.
  Results: `validation/runs/ligand-library-final-20261014.5QK3j6/`.

### Report target identity and source species (2026-10-14)

- Accepted report-completeness correction: the heading only identified the input
  filename (for example Target: 2R8N), not the protein and source organism.
- Replace that heading with deposited protein/entity name and fragment, preserve
  structure accession, and put source species directly below it. Multiple proteins
  retain entity/chain-specific species; expression host is not source species.
- Local mmCIF or PDB annotations only; no new lookup, docking, approval or network
  dependency. Preserve the metadata snapshot in new protocols for portable reuse.
  Older metadata can be supplemented from its exact retained coordinates; absent
  annotations are explicitly described as not recorded, never guessed from a name.
- Existing completed reports/bundles are not overwritten or silently regenerated.
  Validate the header with the retained 2R8N input in a separate report preview.
- Verified: 95 identity, structure-input, coordinate-evidence, protocol and report
  regressions passed, including real PDF text and portable-bundle round trip.
  Thirteen additional asynchronous workflow tests passed after the change.
  The three-page 2R8N preview was visually reviewed; the original study files
  remained byte-identical and no figure/docking/PLIP calculation was repeated.
  Preview: `validation/runs/report-target-identity-20261014.iUnTOs/`.

### Completed finalization remains visibly running (2026-10-14)

- Demonstrated current acceptance failure: the user's finalization completed in
  about 15 seconds with report and bundle saved, but the GUI stayed at revision 14
  with a moving bar and elapsed 0:00 while authority was already revision 20.
- Cause: duplicate StudyWindow.showEvent definitions; the later initial-view
  handler overrode the handler that starts persisted-state polling.
- Smallest correction: merge the handlers, start/restart polling on show, and
  refresh immediately. Poll elapsed time and service health on unchanged revisions
  without rebuilding tables/pose views; redraw when authoritative state changes.
- No job retry, state edit, source change or protocol regeneration. Real retained
  phase messages and completed outputs drive the UI; an animated bar is not proof
  that calculation is progressing.
- Acceptance: visible window automatically observes running → phase update →
  completed/failed, hides the bar and enables saved-output actions, elapsed advances
  without revisions, hide/show restarts polling, and unchanged ticks do not reload
  poses or write scientific state.
- Verified: 134 GUI regression tests, 13 native automatic-polling checks, and
  126 paired PyMOL checks with polling enabled. A read-only opening of the user's
  completed revision-20 study cleared the activity bar without changing its bytes.
  Native results are in `validation/runs/workspace-polling-20261014.9FnyPD/`.
  Polling avoids native PyMOL's lock during ray export, preserving responsive
  render feedback/cancellation; initial preparation feedback remains visible
  until the application host acknowledges submission.

### Finalize protocol: visible teaching guidance (2026-10-14)

- User identified unexplained settings and unused space in the current supported
  finalization step. Explicit authorization is not meaningful without understanding
  the recipe, workload and absence of an experimental pose-recovery control.
- Bounded current acceptance correction: always-visible plain-language explanations
  beside every option, clearer labels, accessible descriptions, live shapes × repeats
  workload hint, and modeless per-option/full teaching guide. Guidance is local and
  distinguishes chemical state, conformer, search, pose and later cluster.
- Explain pH versus solvent, MMFF94 vacuum minimization, within-run energy-window
  filtering, repeatability versus correctness, and approval versus validation.
  Detail links are optional; no lookup occurs simply by reading help.
- Existing controls, defaults, typed payloads and authority remain unchanged.
  No new scientific settings, automatic approval or docking job. At narrower widths
  text wraps and the existing stage scroll area keeps actions reachable.
- Acceptance: all settings explained visibly; current-value guide; default/payload
  parity, no authority signals on help, no text collision at 960/1280/1440 widths.
- Verified: 82 GUI regressions, 19 finalization/workflow tests in the scientific
  runtime, and 66 native layout/guide checks. Native screenshots are retained in
  `validation/runs/protocol-guidance-20261014.jrdfV4/verified/`. Scientific report
  tests are run in the scientific runtime, not treated as GUI dependency tests.

### Optional ray-traced visual exports (2026-10-14)

- User explicitly approved an optional ray PNG after reviewing the slower-render
  tradeoff. This extends the current export acceptance slice, not scientific
  analysis or a second viewer; existing fast OpenGL export remains available.
- Same engine and current camera/visibility, native output dimensions, CPU ray
  rendering off the GUI thread. An application-modal busy indicator prevents
  conflicting user scene changes; Cancel interrupts only PyMOL's visual render.
  No destination is published on cancellation or failure.
- Available for 3D images and clean paired panels, including full PyMOL. Retained
  2D images stay unchanged; metadata distinguishes ray versus OpenGL rendering.
- Acceptance: real CPU ray PNG, main/paired/full action parity, responsive cancel,
  no stale image buffer, unchanged camera/contacts/coordinates/scientific state,
  and no duplicate engine or job. Arbitrary output sizes remain separate.
- Verified: 113 regression tests, 126 native paired checks including experimental
  and docked ray exports, and 96 native full-PyMOL checks. Results are retained in
  `validation/runs/paired-interactions/ray-option-20261014.pjrF9B/`.
  Cancellation/failure preserve existing destinations. Native ray images may
  occlude labels that OpenGL floats in front; this is disclosed in the guide.

### Current review image exports (2026-10-14)

- User-requested completion of supported results review/export: customized live
  PyMOL views and particular retained 2D figures had no clear save path in the
  paired/main workspace. Screenshots include controls or lose source resolution.
- Bounded current-milestone implementation: one compact Save image menu for
  current native PyMOL PNG, original-resolution 2D diagram, and clean paired
  panels. Main workspace also saves selected retained report figures and the
  pocket-ranking plot; full PyMOL exposes the same current-view PNG action.
- The initial slice used existing retained data and the one live engine; no ray-tracing controls,
  new pane, network operation, docking or PLIP rerun. Native-resolution PNG is
  the first supported format; arbitrary output sizes/vector export are separate.
- Exports are presentation derivatives, not approved reports or pipeline input.
  PNG metadata records context; retained source files cannot be overwritten;
  atomic saving preserves existing destinations on encoding failures.
- Acceptance: customized visibility/camera retained, original 2D pixel size,
  color-matched paired key, experimental/docked basis, cancellation/error safety,
  absent-source action gating, and unchanged scientific state/source files.
- Native checks passed for both experimental and docked paired exports (123
  checks), and the full PyMOL menu action/lifecycle (94 checks). Native export
  must run inside the upstream widget's valid OpenGL context; a plain PNG call
  outside that context did not produce a file and is not used as a fallback.
- Installed after 109 image-export, linked-review, adapter and desktop regression
  tests passed. Native-image dimensions are preserved; PNG captures active native
  selections if they are shown, so users may deselect those before saving.

### Paired review: discoverable optional 3D labels (2026-10-14)

- Accepted bounded correction to existing residue inspection: labels were only
  discoverable through 3D picking, with no visible way to show or clear them.
- Smallest correction: a compact Residue labels checkbox on the existing cartoon/
  contact control row. On labels visible, exactly mapped contact residues; off
  clears only review-added labels. Individual picks still toggle one label and
  synchronize the checkbox without invoking bulk labeling. Hiding a residue
  removes its label; labels start off in each paired review.
- Shared by experimental and docked-pose review. No new pane, engine, chemistry,
  docking option or scientific decision; label styling remains unchanged.
- Acceptance: real label representation on/off, independent chain identities,
  unchanged camera/contacts/2D, no atom-selection markers, and original scene
  restored on close. This finishes current review usability, not scope expansion.
- Verified: 102 linked-review, adapter and desktop regression tests pass; native
  experimental and docked checks pass in
  `validation/runs/paired-interactions/label-switch-20261014.g5qeFL/verified/`.
  Clearing text alone left the native label representation enabled; explicit
  show/hide now keeps actual PyMOL representation and checkbox state consistent.

### Paired review: residue-fragment scale and experimental provenance (2026-10-06)

- Accepted current review-step correction: schematic residue bonds stayed at
  15 drawing units while expanded ligand bonds reached 37.5, making residue
  fragments disproportionately small; experimental-control views were described
  as docking poses because the basis text depended on a title substring.
- Smallest change: residue fragment bonds at 70% of the ligand's median 2D bond
  length, before collision-aware packing; explicit experimental/docked source-kind
  metadata and safe compatibility for established experimental artifacts.
- The user also requested larger atom symbols and slightly heavier bonds:
  diagram text size 10 (up from 8; originally 6.5), bond width 0.9 (up from 0.8;
  originally 0.65); packing
  measures the same text size. No 3D representation or scientific data changes.
- Larger symbols exposed a null-intersection error in unused circle-representation
  label placement. Static rendering now permits only the actual molecular
  representation and fails closed if any structure, contact or annotation is lost.
- GUI label enlargement was withdrawn after the user clarified that the
  sidechain drawings, not their names, needed changing. Labels retain the
  established renderer styling and exact clickable outlines.
- Retained old report images remain unchanged on opening. Legacy diagrams without verified
  click regions do not promise clickable residue names. Updating a report image
  requires rendering from its exact retained ligand/receptor/XML, not redocking.
- Existing experimental caches refresh their display derivative on Render 2D,
  reusing exact typed coordinates and PLIP XML. The old PNG and result metadata
  are preserved; no docking or PLIP rerun is needed. Report regeneration checks
  the layout revision before reusing a previously rendered detailed diagram.
- Acceptance: source coordinates/contact calls stay unchanged; fragment bonds
  have the declared relative scale; packing remains collision-free and clicks
  map to the same exact residue; experimental PLIP contacts are explicitly
  calculated from experimental coordinates, not a docked prediction.

### Retained control/report visual consistency (2026-10-05)

- Accepted correctness correction: control PLIP diagrams were not recognized by
  the linked GUI resolver; standalone cluster scenes used different colors, and
  calibration snapshots could recall pose 1 for the best-RMSD role.
- Smallest change: exact hash-verified diagram/ligand/receptor/XML sidecars,
  cluster-rank color propagation, explicit scene recall, and control figure labels.
  No new pane, docking, chemistry, dependency, or implicit approval.
- Acceptance: changed files invalidate the link; top-three colors survive a
  closest-pose role; outside-top-three closest ligands are green; experiment is
  magenta. Local per-run diagnostics disclose that global ranks are not known.
- Following the retained-pose Indinavir comparison, the user approved 1.5 Å
  as the software default. Explicit saved cutoffs and the separate 2 Å recovery
  threshold remain unchanged; this example does not establish a universal cutoff.

### Paired review: visible residue links and compact controls (2026-10-04)

- Accepted bounded usability correction to the existing linked-review step:
  outline every verified clickable residue name over the detailed 2D image;
  move cartoon/contact master switches below the contact legend and compact
  the residue checkbox row. No new rendering, chemistry, or workflow option.
- Acceptance: boxes and clicks share exact fit/zoom/gutter geometry; retained
  image bytes remain unchanged; the native paired view still centers the exact
  source residue without changing 2D zoom. Legend precedes master switches.
- The older rendering mentioned by the user appeared only in the chat preview,
  not the app; do not migrate or regenerate existing report images for this.
- Verified and installed: eight linked-review unit tests, 15 adapter tests,
  70 desktop tests, and 98 isolated native PyMOL checks pass. Native preview:
  `validation/runs/paired-interactions/residue-outline-controls/paired.png`.

## Purpose

Docking Universal benefits from ideas discovered while testing the interface,
but repeatedly implementing them before the core workflow is complete makes the
GUI harder to finish and validate. This document preserves those ideas without
silently turning each one into current work.

The active objective is one reliable, chronological, rigid-receptor workflow:

> structure input → preparation → scientific interventions → pocket and
> experimental-evidence review → region approval → protocol finalization →
> screening → linked 2D/3D results review → final reports.

An idea can be valuable and still be deferred. Recording it is not approval to
implement it.

## Implementation gate

Before adding an unplanned GUI option, panel, workflow branch, or dependency,
answer these questions:

1. Does it correct scientific validity, data loss, privacy, or a reproducible
   crash in the supported workflow?
2. Is it necessary to complete an already-supported step in the chronological
   rigid-receptor workflow?
3. Does a current acceptance test or real end-to-end run fail without it?
4. Does it replace existing complexity with a demonstrably simpler interaction
   rather than adding another way to do the same thing?
5. Can it be implemented and tested without delaying the current vertical
   milestone?

Implement immediately only when questions 1, 2, or 3 have a concrete yes and
the change is the smallest defensible correction. Question 4 can justify a
replacement after its migration and regression risk are understood. Otherwise,
record the idea here and continue the active milestone.

The implementation case must name the observed problem, evidence, affected
workflow stage, smallest proposed change, acceptance test, and what current work
would be displaced. “Useful,” “nice,” or “might help” is not enough by itself.

## Expected pushback

When a new request does not pass the gate, the development response should:

- acknowledge the scientific or usability value;
- explain why it is not required for the current milestone;
- identify the additional state, dependency, testing, or interface complexity;
- record it below with a clear revisit condition; and
- recommend continuing the current blocking task.

Pushback should be specific and evidence-based, not dismissive. The user can
explicitly change the active milestone, but the cost and displaced work should
be stated before implementation begins.

## Idea record template

Copy this block for each new idea:

```text
### Idea title

- Date recorded:
- Status: inbox | deferred | accepted for current milestone | rejected | implemented
- User/scientific problem:
- Proposed behavior:
- Evidence or example:
- Dependencies and risks:
- Smallest acceptance test:
- Revisit condition:
- Related roadmap section:
```

## Deferred ideas

### Cryo-EM map evidence linked to atomic PDB models

- Date recorded: 2026-10-04; future-update inquiry, not implementation approval.
- Proposed behavior: expose experimental method and linked EMDB map/validation
  metadata for an existing atomic model; later offer local, opt-in map overlays.
- Boundary: cryo-EM atomic models are already deposited in PDB. EMDB archives
  reconstructed volumes; EMPIAR archives raw images, not ready-to-dock receptors.
  A map alone cannot be silently converted into a docking receptor.
- Dependencies/risks: large map downloads, origin/grid/frame agreement,
  resolution and local ligand support, explicit provenance, no automatic claim
  that an EM density feature verifies ligand chemistry or pose.
- Acceptance/revisit: after rigid GUI acceptance, validate one PDB/EMDB linked
  model with exact-frame map overlay and clear model-versus-map evidence labels.
- Primary sources: https://www.ebi.ac.uk/emdb/ and
  https://www.ebi.ac.uk/empiar/about/.

### Benchmark OpenFF Sage 2.3.0/AshGC for ligand minimization

- Date recorded: 2026-10-04; evaluation requested, not production replacement.
- Current pipeline: MolScrub states → RDKit ETKDGv3 embedding → MMFF94 (UFF
  fallback) minimization/ranking → Meeko with Gasteiger charges. Screening
  defaults to three retained conformers per state, not three generated total;
  embedding attempts four times the retention budget and counts are configurable.
- Observed limitation to benchmark: RMSD pruning precedes minimization; there
  is no second diversity filter after relaxation, so retained conformers can
  converge to similar geometries. Address coverage before claiming a force-field
  swap compensates for a small retained ensemble.
- Hypothesis: unconstrained Sage 2.3.0 with its fitted AshGC charge model may
  improve ligand geometries and starting ring conformations. Sage is not itself
  the conformer sampler. Neither force-field recency nor three-conformer budget
  establishes improved Vina pose recovery.
- Boundary: native Vina scoring ignores supplied partial charges; charges still
  affect Sage minimization. AD4 scoring is a separate case. External Meeko
  charges require explicit read mode and verified atom mapping, not default
  Gasteiger reassignment. Do not mix Sage 2.3.0 with AM1-BCC as if identical.
- Smallest future test: same enumerated states/seeds/initial conformers and
  docking effort, compare MMFF versus Sage geometry/strain, unique ring diversity,
  convergence and coverage, runtime and known-pose recovery. Include rigid,
  flexible, saturated-ring, ionized and supported unusual-chemistry ligands;
  avoid selecting only the lowest-energy vacuum conformers after collapse.
- Risks: OpenFF/NAGL/OpenMM dependencies, model-file pin/cache/disclosure,
  stereochemistry/atom identities, supported chemistry, reproducibility and
  cross-platform packaging. No new backend installed in the live environment.
- Revisit: isolated benchmark authorization after current GUI corrections;
  promote only with measured benefit, retained provenance and explicit fallback.
- Primary sources: https://github.com/openforcefield/openff-forcefields,
  https://docs.openforcefield.org/en/latest/examples/openforcefield/openff-interchange/conformer_energies/conformer_energies.html,
  https://autodock-vina.readthedocs.io/en/latest/faq.html.

### Isolated solvent-aware conformer A/B validation

- Date accepted: 2026-10-04; user explicitly requested a lightweight local test.
- Scope: `validation/conformer_ab.py` and `docs/conformer-ab-benchmark.md`;
  no GUI options, production defaults, dependency installation, or network work.
- Shared independent ETKDG pool, post-minimization symmetry-aware heavy-atom
  RMSD pruning in both arms, default MMFF94 vacuum versus GFN2-xTB/ALPB water.
  Optional matched GFN2 vacuum baseline isolates solvent from energy-model choice.
- Start with a larger flexible ligand (indinavir), then several matched bound
  ligands. Optional fixed-receptor/box equal-budget Vina redocking records
  top-score recovery separately from best experimental RMSD among all poses.
- Acceptance boundary: real solvent/redocking runs require a local xTB binary;
  mocked backend tests are not scientific validation. Promotion remains deferred
  until controls show reproducible benefit, acceptable failures and runtime.
- 2026-10-05: user authorized four additional matched controls. The completed
  indinavir control recovered the crystal pose within 2 Å for both methods on
  all three seeds; lowest-score pose RMSDs were 1.22–1.32 Å for MMFF94 and
  0.72–0.74 Å for water GFN2-xTB. Water preparation took about five minutes,
  versus about two seconds for MMFF. Keep this experiment separate from GUI
  defaults and retain the equal docking budgets for the four-control extension.

### Optional slower conformer preparation with evidence-based guidance

- Date recorded: 2026-10-05; status: deferred pending matched-control results.
- User proposal: make solvent-aware preparation optional, potentially recommend
  it for larger ligands, while acknowledging the substantial runtime cost.
- Boundary: a 0.96 Å versus 0.72 Å best-of-all-poses result is not by itself a
  useful reason to change defaults; lowest-score pose recovery is the primary
  endpoint. Both methods succeeded on the initial control. Atom count alone
  is not yet a validated decision rule; flexible bonds, ring topology and
  charged groups may also matter. Do not invent a size threshold from one case.
- Revisit: review four more controls, failures and runtime; then decide whether
  an opt-in backend earns its dependency, testing and packaging costs. Do not
  add another GUI setting or automatically run extra docks at this stage.

### Flexible docking and flexible-residue selection

- Date recorded: 2026-09-24 (consolidating earlier design discussions).
- Status: deferred until the complete rigid-receptor GUI passes acceptance.
- User/scientific problem: related structures, B-factors, occupancy, backbone
  movement, and rotamer changes may show that a rigid receptor makes an
  experimentally supported site inaccessible.
- Proposed behavior: review consolidated evidence, synchronize candidate
  residues with PyMOL, explicitly select flexible residues, and run a validated
  AutoDock Vina flexible-receptor workflow.
- Dependencies and risks: separate receptor preparation, atom/residue mapping,
  control evidence, protocol designation, report semantics, and engine-specific
  validation. Evidence must never be presented as proof of flexibility.
- Smallest acceptance test: a target-matched control demonstrates a valid
  rigid/flexible preparation and reproducible pose-recovery path with retained
  mappings and exclusions.
- Revisit condition: the rigid-receptor GUI completes its real-engine acceptance
  matrix.

### Parallel studies or simultaneous docking jobs

- Date recorded: 2026-09-24.
- Status: the user approved the serial multi-receptor queue after the Dockey
  comparison and then approved optional overlap between two CPU Vina jobs in
  distinct receptor studies. Keep one thread per job and use CPU GNINA
  rescoring in this mode. GPU jobs and other stages retain exclusive access.
- Acceptance: queue distinct receptor–compound pairs using finalized
  protocols, retain progress and separate outputs, and stop either a waiting
  pair or the active pair while the other pairs remain eligible. Reopening
  restores the queue in a paused state.
- Retry (user approved): allow retries for stopped and failed entries using
  their original approved inputs. Keep all attempts visible with distinct
  output paths. Verify both kinds of retry with the two-receptor Biotin batch.
- Results handoff (gate 4): [Dockey's task-to-pose navigation](https://dockey.readthedocs.io/en/latest/pose.html)
  exposes a gap in the native two-receptor batch walkthrough. The current
  queue opens folders but requires manually finding the corresponding study
  and run to review poses. Open Results Review from a completed row and select
  its registered compound output by run path. Test within a study and across
  studies, including the same compound name in separate runs. This reuses
  the retained docking results and the existing pose review.
- Receptor and protocol selection: the user approved showing retained receptor
  identity and changes beside the protocol choices. Keep checked receptors and
  the draft when a new protocol goes through normal setup and approval. Show
  alternate saved protocols for matching coordinates and offer an explicitly
  requested related-structure search. Verify exact protocol identity at queue
  preview and verify that an unfinished new study cannot enter the queue.
- User/scientific problem: experienced users may eventually want throughput
  across studies.
- Acceptance for overlap: start two distinct receptor studies, stop one
  without interrupting the other, verify each job's settings and output, and
  confirm that same-study jobs still wait for the current attempt.
- Dependencies and risks: resource scheduling, process ownership, progress and
  cancellation semantics, GPU/CPU contention, and substantially broader failure
  recovery. Each receptor study still has one authoritative run.

### Direct manipulation of docking boxes in 3D

- Date recorded: 2026-09-24.
- Status: deferred.
- User/scientific problem: dragging a box may feel more immediate than editing
  numeric center and size fields.
- Proposed behavior: manipulate box faces or handles in embedded PyMOL.
- Dependencies and risks: coordinate-frame fidelity, picking conflicts, unit
  conversion, accidental scientific changes, undo, and approval invalidation.
- Smallest acceptance test: round-trip geometry exactly matches the retained
  numeric configuration and invalidates stale approval.
- Revisit condition: numeric box editing and immediate 3D updates are complete
  and validated.

### Full dark theme

- Date recorded: 2026-09-24.
- Status: deferred.
- User/scientific problem: a dark workspace may be preferable in some viewing
  environments.
- Proposed behavior: theme the full desktop using the approved inverted assets.
- Dependencies and risks: scientific colors, warning contrast, figures, PyMOL,
  platform styling, and accessibility must remain consistent.
- Smallest acceptance test: contrast and semantic-color review across all
  workflow states at standard and high DPI.
- Revisit condition: the restrained light-theme token system and functional GUI
  acceptance are complete.

### Versioned GitHub Wiki

- Date recorded: 2026-09-24.
- Status: deferred.
- User/scientific problem: users will need an approachable teaching and
  troubleshooting layer in addition to versioned technical documentation.
- Proposed behavior: publish version-aware workflow, installation, evidence,
  viewer, and troubleshooting pages.
- Dependencies and risks: publishing before the workflow stabilizes creates
  duplicated and quickly outdated instructions.
- Smallest acceptance test: every page identifies a compatible release and
  links to the repository documentation that remains authoritative.
- Revisit condition: the first stable GUI workflow is usable.

## Accepted current work

### Optional on-device study help

The user requested a read-only assistant for Docking Universal settings,
methodology, scoring, limitations, and output navigation. The optional Apple
Foundation Models helper uses an explicit question and a bounded screen
snapshot. Its answers appear as text. The built-in help remains available
without Apple Intelligence. See [installation and use](guided-workflow.md#optional-on-device-assistant).

For an ad hoc question about a selected result, the experimental assistant can
discuss follow-up analyses and offer an explicit review for a supported local
calculation. The first supported proposal redocks a retained experimental ligand
under the selected result's locked protocol. The user chooses the ligand before
the run, and the resulting comparison is saved under the study's assistant analyses.

### Stable pocket-navigation camera and compact full-PyMOL console

- Date accepted: 2026-10-04; user reports moved protein positioning on region
  switches and excessive command-area height on detachment.
- Smallest correction: no automatic recenter or rotation-pivot change on box
  navigation; preserve user rotation, pan and zoom in embedded/companion views.
  Only widen clipping if required. Start the upstream command dock at its
  minimum usable height, retaining menus, console and resizing. The native
  shortcut-button block starts collapsed behind a compact Controls toggle;
  automatically reveal it during native calculations so Abort remains usable.
- Acceptance: rotate and translate the live protein, click P1/P2/plot and
  detached selections repeatedly, compare all camera/pivot components;
  compact initial console remains expandable and executable after re-detach.
- Boundary: explicit paired-review ligand/residue centering stays available;
  no scientific coordinates, cached reports, decisions or new options change.
- Verified: 104 targeted unit tests, 19 real pocket-surface GUI checks, and
  91 full-PyMOL checks pass. Rotated/panned camera remains fixed across P1/P2/P4;
  console starts at 84 logical pixels in the tested native environment, can
  expand manually, and reveals Abort for simulated native calculation progress.
  Evidence: `validation/runs/pocket-space-gui/stable-user-camera/` and
  `validation/runs/full-pymol/stable-camera-compact-console-final/`.

### Explicit online versus local-only PDB evidence review

- Date accepted: 2026-10-04; users may lack connectivity or deliberately
  avoid online evidence queries. A failed search must not look like a scientific
  finding that no deposited ligand supports the site.
- Smallest correction: clarify the existing search checkbox and disclose its
  sequence query; show a persistent evidence-panel notice for disabled,
  unavailable and incomplete lookup. Keep successful no-match searches distinct.
- Scope: PDB evidence acquisition only, not a global network/offline mode.
  Structure downloads and consent-gated chemical definitions remain separate.
  Local preparation, docking, visualization and retained evidence stay usable.
- Acceptance: disabled mode never calls the collector; simulated connection
  failure preserves prepared artifacts and displays an unavailable warning;
  main/full evidence views agree; partial retrieval does not claim no evidence.
  No connectivity ping, automatic retry, silent mode change or new dependency.
- Verified: 93 targeted unit tests and 76 isolated native full-PyMOL checks
  pass, including warning wrapping and persistence through candidate navigation.
  Offline failures are simulated; validation does not upload receptor sequences.
  Native evidence: `validation/runs/full-pymol/pdb-lookup-status/verification.json`.

### Unclipped starting scenes and restrained selected-box edges

- Date accepted: 2026-10-04; user prefers complete scene geometry and reports
  selected docking-box edges distract from the pocket.
- Smallest correction: expand starting near/far planes for all enabled scene
  coordinates (including the live CGO box) with a rotation-safe margin; do not
  zoom, pan, alter coordinates or continuously override manual clipping.
  Reduce the selected box cylinder radius from 0.35 to 0.22 Å, retaining color.
- Scope: managed embedded, paired, restored-report and full-PyMOL opening views;
  no report-image rewriting, additional settings UI or scientific changes.
- Acceptance: deliberately narrow slabs become complete at scene initialization
  and full detach; rotation/zoom remain fixed; paired/docked controls and return
  restoration pass. CGO box bounds must be included explicitly because PyMOL's
  atom extent query omits them. This replaces existing styling only.
- Verified and installed: 16 adapter, eight linked-review and 70 desktop unit
  checks; 103 paired/retained-scene checks and 73 full-PyMOL checks pass.
  Native evidence: `validation/runs/paired-interactions/unclipped-scenes-final/`
  and `validation/runs/full-pymol/unclipped-scenes-box/`. Full-shell region
  navigation restores framing but retains expanded clipping for its new box.

### Compact linked-review key and discoverable centering/labels

- Date accepted: 2026-10-04; user reports an oversized clickable legend,
  unclear 2D ligand target and unreadably small/occluded 3D residue labels.
- Status: implemented; unit and native deposited/docked-pose checks pass.
- Smallest change: replace the button grid with inline clickable legend text;
  box the existing 2D heading as an explicit named ligand-centering target;
  larger outlined foreground residue labels. No extra panel or render dependency.
- Scope: shared paired viewer for deposited ligands and retained docked poses.
  Residue-label links remain exact/hash-verified; side-chain drawing is not
  guessed to be a clickable residue. Scientific coordinates and decisions stay fixed.
- Acceptance: compact key toggles each type without changing other types;
  named ligand target centers without zoom/diagram changes; native labels are
  larger and foreground, and scene/settings restore on close. Exercise a
  retained docking-pose path as well as deposited evidence.
- Displaced work: replaces current controls/settings only, not a new
  docking workflow or broad docking acceptance campaign.
- Native evidence: `validation/runs/paired-interactions/compact-foreground-final/`
  verifies real Qt legend clicks, two-line maximum key on the tested pane,
  boxed MK1 ligand centering, outlined foreground labels, original
  foreground setting restoration, and retained cluster_031 docking review.
- Older docking diagrams retain their existing colors and may lack verified
  label hit regions; this test does not migrate them or certify all results
  workflows. Broad exact-pose/renderer acceptance remains part of the roadmap.
- Follow-up: 22-point outlined labels replace the overwhelming 32-point bold
  preview. Native reproduction found `load_cgo` defaults to appending states;
  type toggles must explicitly replace state 1. Add actual state/payload
  validation, not just checkbox or adapter visibility flags.
- Regression evidence: all 93 native checks pass in
  `validation/runs/paired-interactions/displayed-state-fix/`; each hidden type
  is absent from the native state's cylinder colors, remaining types persist,
  restoration replaces the same state, and no stale states accumulate.

### Smooth pocket-space surfaces without accidental slab clipping

- Date accepted: 2026-10-04; user reports dimples and clipping in the new surface.
- Status: implemented; native previews and slab tests pass on 2R8N and 3QBF.
- Smallest correction: use an object-local smoothing probe on the grid display,
  without changing sampled points, their display radii, predictions or boxes.
  Expand only near/far planes when the selected surface exceeds the current
  slab; preserve rotation, pan and zoom, and never shrink the user's slab.
- Acceptance: before/after native previews on 2R8N and two-chain 3QBF;
  deliberately clipped surface becomes complete without camera recenter/zoom;
  repeated cached navigation keeps settings and scientific hashes unchanged.
- Boundary: smoothing is a visualization envelope, not a measured cavity or
  permission to fill/recalculate P2Rank's grid. No new GUI option is introduced.
- Display: object-local 1.4 Å rolling probe, solid surface, quality 2; sampled
  point positions and 1.02 Å display radii remain unchanged. Cached objects are
  restyled once; only near/far planes expand if needed.

### Legible contact geometry and clickable type key in paired review

- Date accepted: 2026-10-04; user reports barely visible PLIP lines and useless
  Shift group selections in the paired 2D/3D view.
- Status: implemented; unit and native two-chain paired-review checks pass.
- Smallest correction: render colored solid/dashed contact cylinders instead
  of device-dependent hairlines; turn the existing 3D key into per-type toggles.
  Keep the master contact and residue toggles independent. Suppress modified
  selection gestures only while the paired review owns the viewport; full
  PyMOL remains unrestricted. No new scientific interaction calculation.
- User-confirmed scope: the clickable type key controls 3D only. The retained
  2D diagram remains unchanged. Contacts use 0.12 Å-radius cylinders with the
  same PLIP endpoints/colors and dashed/solid distinction.
- Acceptance: each type hides/restores independently with unchanged camera,
  report coordinates/colors, diagram scale and other toggles; native modified
  drag creates no selection; previous scene/input behavior returns on close.
- Validation: `validation/paired_interaction_review.py` verifies all four
  present types independently, master-gate persistence, all-off restoration,
  Shift/Ctrl drags, diagram links, resize and unchanged study state. Evidence:
  `validation/runs/paired-interactions/thick-type-toggles-linked/verification.json`.

### Alpha pocket-space surfaces and linked-review interaction correction

- Date accepted: 2026-10-04; explicit user authorization to integrate the alpha
  visual following the isolated comparison, plus observed cached-opening and
  atom-picking problems in the paired review.
- Status: implemented; native 2R8N/four-pocket and two-chain 3QBF checks pass.
- Smallest correction: retain stable 2.5.1 scientific predictions/boxes; run
  pinned 2.6-alpha locally as an asynchronous visual-only worker, using unfilled
  grids and exact retained-prediction parity before attaching surfaces. Cache
  by receptor/prediction hashes; fail closed on mismatches. No receptor upload,
  new scientific decision or alpha prediction replaces an approved region.
- Paired review: restore cartoon with a visibility control; labels on exact
  residue clicks instead of persistent atom/bond picks; show contact geometry
  from the same PLIP XML with the established 2D blue/green/cyan color key.
- Acceptance: real alpha surface in native embedded/full PyMOL, per-rank
  switching with unchanged camera/palette/boxes; unchanged scientific state;
  cached/fresh timings and restoration; exact chain picking and contact geometry.
- Displaced work: replaces misleading residue-surface visualization rather
  than adding a docking engine choice. Alpha remains a visual-only prerelease
  dependency; report migration is separately recorded, not silently rewritten.
- Validation: `validation/pocket_space_integration.py` verifies the real
  worker and native surfaces on both examples. `validation/paired_interaction_review.py`
  verifies PLIP geometry, toggles, exact chain mapping, residue picking and scene
  restoration. Cached pair first-frame latency was about 0.08 seconds on the
  small fixture; the user's longer delay has not been reproduced or declared
  resolved by that measurement. Larger-target acceptance remains outstanding.
  `validation/pocket_space_gui.py` exercises the installed asynchronous worker,
  original rank IDs after filtering, exact box/surface palette, stable panel
  geometry and cached navigation without altering scientific state.

### Label the ligand evidence section and match its graph key

- Date accepted: 2026-10-04; screenshot-backed evidence-review clarification.
- Status: implemented in the shared main/full-PyMOL evidence panel.
- Observed problem: observation counts and a ligand table lack a section
  heading connecting them to the graph's green ring.
- Smallest correction: bold "Ligand evidence" header with the matching green
  ring, plus an explanatory tooltip distinguishing deposited observations from
  newly docked poses. Keep a compact fixed header and preserve the existing
  count area; geometry remains constant across candidate changes.
- Acceptance: same symbol and explanation, main/full panel parity, readable
  header, fixed layout when changing candidates, unchanged selection behavior.
- User-requested visual parity: a subtle green summary box shares the graph
  ring's outline color; the warning box uses the same amber outline and pale
  yellow fill as the `!` badge. Shared color constants prevent drift. Pocket
  identity colors and scientific representations remain unchanged.
- Follow-up correction: the green header/count box sits immediately above
  its ligand table, below the obstruction review and highlight controls.
  The main warning uses a fixed four-line viewport instead of six, a concise
  explanation, and complete text in the tooltip/optional Guide. Longer residue
  lists scroll without resizing the surrounding panels. Explicitly distinguish
  protein side-chain obstruction from all rotamer changes or ligand rotamers;
  the geometric test and separate conformational record are unchanged.

### Make the obstruction symbol's key visible

- Date accepted: 2026-10-04; screenshot-backed evidence-review correction.
- Status: implemented; regression validation recorded with this change.
- Observed problem: the small amber `!` and understated legend do not clearly
  connect the graph to the scientific caution below it.
- Smallest correction: a larger amber exclamation badge beside the candidate,
  the matching badge in the graph key, and a bold `! Possible ligand obstruction`
  heading in both main and full-PyMOL warning boxes. Clicking the badge inspects
  its candidate; it never approves it. Fixed panel sizes remain unchanged.
- Acceptance: matching symbol/meaning, selectable warning text, prominent
  heading, badge click dispatch, and no P1/P2 layout movement.
- Paired-review design requirement (implemented 2026-10-04): default balanced
  panes in a resizable, non-modal window with an adjustable divider. Diagram
  contacts and 3D residues must use the same source receptor/ligand pose;
  independent all-contact residue toggles remain part of linked-review work.

### Matched-source paired interaction review and obstruction details

- Date accepted: 2026-10-04; explicitly requested after paired-window mockups.
- Status: implemented and native-tested with the retained 2R5P/MK1/B/902 data.
- Interaction correction accepted 2026-10-04: diagram clicks center the exact
  residue/ligand in 3D without changing zoom, orientation, visibility or the 2D
  image. Only the existing checkboxes show/hide residue sticks. This replaces
  click-to-toggle behavior rather than adding another control; acceptance tests
  must prove the two actions remain independent, including hidden residues.
- Render 2D interactions opens a maximized, resizable, modeless 2D/3D window
  with an adjustable divider, borrowing the existing PyMOL viewport and engine.
  Experimental diagrams use the original deposited receptor and exact ligand
  coordinates, not an aligned ligand overlaid on the study receptor.
- All recorded PLIP contact residues have independent sticks toggles. Fresh
  primary/fallback renders include crop-normalized residue-label hit regions,
  bound to the exact image and PLIP XML hashes. No inference from label text
  alone is allowed. Older diagrams without verified links retain residue buttons.
- Checkbox toggles preserve camera, 2D zoom and colors, with no atom-selection
  markers. Closing restores the study scene, camera and user selections.
  Full PyMOL remains a separate mutually exclusive detached mode.
- The optional Details… popup explains the <2.0 Å and ≥0.5 Å clearance rule,
  displays available per-ligand measurements, and distinguishes obstruction
  evidence from all recorded conformational differences. No automatic popup
  or scientific approval is introduced.
- Acceptance: `validation/paired_interaction_review.py`; native checks and
  screenshot in `validation/runs/paired-interactions/native/`; fresh collision-
  free primary render plus source/hash and fallback-render regression tests.

### Keep decision evidence usable and clarify the P2Rank surface

- Date recorded: 2026-10-04, following the paired-review implementation.
- Status: next iterative correction; not implemented in the paired-review slice.
- Observed problem: Focus canvas hides the scientific-evidence dock alongside
  workflow/setup docks, making region selection harder. Evidence must remain
  accessible during decision review instead of trading it for empty canvas.
- Verified display meaning: the P2Rank adapter writes the listed protein
  residues into pocket atom files. PyMOL renders their molecular surface.
  This is a predicted-site residue surface, not a separately calculated cavity
  void or cavity-volume measurement. Existing "predicted pocket surface" help
  text needs to make this distinction explicit; the wireframe is the generated
  docking search box, and detector score is not docking affinity.
- Acceptance: useful evidence remains visible with focus enabled; labeling
  distinguishes site residues, detector score, and search box without changing
  the scientific artifacts or inventing cavity geometry.

### Pocket-local paired review and visible rendering progress

- Date accepted: 2026-10-04; correction to the existing linked-review acceptance.
- Status: implemented and native-tested on a deposited two-chain contact site.
- Observed problem: first generation appears inactive and whole-receptor framing
  makes multichain interactions too small to examine.
- Smallest change: non-modal indeterminate progress with elapsed time, then
  frame the exact ligand plus chain-specific contact sticks once. No protein
  surface or whole-protein cartoon in this paired view. Preserve the entire
  previous scene on return and keep subsequent clicks zoom-neutral.
- Acceptance: native paired-review exercise checks ligand-centered origin,
  no receptor cartoon/surface, visible progress and same-engine restoration;
  unit regression checks both exact chain mapping and one-time local framing.
- Displaced work: no workflow branch or dependency replacement; pocket-volume
  evaluation below remains separate from this usability correction.

### Evaluate an actual pocket-volume display, separate from protein surfaces

- Date accepted for isolated evaluation: 2026-10-04; the user explicitly
  prioritizes pocket geometry and is open to the alpha if needed.
- Status: initial evaluation completed; not a production dependency migration.
- Observed problem: the colored surface currently represents site residues,
  not the pocket's empty space. This is misleading for the user's decision
  review, particularly in multichain structures.
- Smallest test: run pinned P2Rank 2.6-alpha on retained 2R8N coordinates in
  an isolated validation directory, export its pocket grid, and compare
  predictions with stable 2.5.1. Show pocket-local grid/volume without the
  protein-residue surface; retain chain-spanning contacts and ligand centering.
- Risks: prerelease output schemas and geometric defaults, grid construction
  cost, visual sphere/isosurface inflation, and differences from closed-cavity
  volume. Record actual alpha behavior, not assumptions from develop docs.
- Boundaries: no existing study, score, box approval or default runtime is
  replaced. Test alone does not authorize production migration. Existing
  fpocket geometry is another possible route, so alpha is not the only
  possible cavity-display method.
- Related usability finding: the evidence worker runs PLIP and the local
  renderer before opening the paired review. First-generation delay needs
  visible progress; cached and fresh latency must be measured separately.
- Evaluation: official release archive SHA256
  `d0284cf47e2605c21c6285b30076f33cb7e509359fb9ed4b1808c3274f6f2592`.
  Stable and alpha prediction CSV records match on 2R8N and two-chain 3QBF.
  Alpha exports grids in about 2–3 seconds on these small examples. On 2R8N,
  default morphological filling warns that it did not converge and exports
  1,378 assigned points versus 695 without filling. Use unfilled data for this
  evaluation, not an undocumented corrective fill. For rank 1, all 265 sampled
  centers lie outside protein atom vdW radii (checked using PyMOL radii).
  That does not validate an interpolated surface as exact cavity geometry.
- Multichain caveat: both predictor versions attempted coordinate-free CCD
  downloads for JHG/GOL/CL/HOH, blocked by sandbox DNS; both still completed
  protein-only prediction with the same result. No receptor upload occurred.
- Evidence: `validation/p2rank_pocket_volume.py` and
  `validation/runs/p2rank-alpha-pocket-volume/comparison.json`, raw-grid,
  interpolated-space and old protein-site-surface PyMOL previews. GUI/report
  migration remains open; the production 2.5.1 pin is unchanged.

### Remove the redundant observation-load button in live review

- Date accepted: 2026-10-04; requested cleanup of an existing obsolete control.
- Status: implemented.
- Observed problem: "Show selected observations in interactive structure"
  implies a second action is required even though table selection updates 3D.
- Smallest correction: hide it for embedded/full PyMOL review and describe
  select/deselect behavior. Preserve the manual load action for the companion
  fallback. Keep Render 2D interactions, multiselection and approval unchanged.
- Acceptance: no load button in embedded review after polling/selection;
  table still emits selected paths; companion action remains usable.

### Show/hide the scientific workflow rail

- Date accepted: 2026-10-04; parity correction for an existing GUI panel.
- Status: implemented; toolbar toggle and dock close button share visibility.
- Observed problem: the workflow rail cannot be hidden/restored individually
  like other docks, leaving it to crowd out the structure canvas.
- Smallest correction: "Scientific workflow" toolbar toggle using the existing
  dock-show/hide handler. Restore it docked, preserve the selected stage and
  scientific state, keep its check state synchronized with Focus canvas/closing.
- Acceptance: hide/restore, close/reopen, refresh while hidden, Focus canvas
  parity, unchanged stage/window size/state and same PyMOL engine.

### Warning repaint and plain-language window controls

- Date accepted: 2026-10-04; screenshot-backed usability correction.
- Status: implemented; native warning repaint/resize validation recorded separately.
- Observed problem: warning scrollbar shows a stray native track/arrow border
  before scrolling; "artifacts" is unexplained developer jargon; the main-window
  Full Screen toolbar action duplicates normal window-management controls.
- Smallest correction: scoped text styling and an arrow-free scrollbar with
  a reserved gutter; "Study files" labels without changing stored identities;
  remove only the main-window Full Screen toolbar action/shortcut. Keep figure
  expansion, Focus canvas and independent PyMOL detachment unchanged.
- Acceptance: initial warning pixels match scroll-return pixels; readable
  selectable warning at several widths; saved-file actions still toggle the
  existing dock; no toolbar fullscreen shortcut; viewer regression suite.

### Toggle and explain evidence review; gate report figures chronologically

- Date accepted: 2026-10-04; usability correction after non-structural user review.
- Status: implemented; regression and native macOS main/full-PyMOL validations passed.
- Observed problem: the residue highlight had no off action; users lacked a
  concise explanation of evidence review, and report figures could be selected
  before making the region decision.
- Smallest correction: a synchronized on/off residue button in the existing
  main/full-PyMOL evidence panel, plus an optional modeless Guide walkthrough.
  Removal restores only app-added sticks, preserving prior user styling,
  colors and camera. Report figures require generated artifacts and no pending
  region decision. Viewing never approves a region or modifies pipeline inputs.
- Acceptance: exact ASP30A on/off with pre-existing sticks retained, main/full
  button parity, modeless reusable guidance, pending/generated figure gate,
  unchanged scientific state. No new residue–residue analysis is implied;
  2D residue click mapping remains the separate next item below.
- Follow-up correction (2026-10-04): the residue button now toggles sticks only.
  Its temporary atom-addressing selection is deleted immediately, so pink
  selection squares do not remain. Users' native PyMOL selections are preserved.

### Historical click-to-toggle proposal, superseded by click-to-center

- Date recorded: 2026-10-04; user-designated next review enhancement.
- Status: implemented, then superseded by the user's 2026-10-04 separation:
  diagram clicks center in 3D; checkboxes alone show/hide residue sticks.
- Observed problem: diagram clicking currently activates the whole ligand,
  rather than the particular contact residue the user wants to inspect.
- Requested behavior: click a residue label/contact in 2D to show its side
  chain/highlight in the matching 3D receptor. It remains visible until that
  residue is clicked again. Multiple residues toggle independently. The second
  click removes only the app-added highlight/representation; it must not hide
  the protein cartoon or erase an existing user representation.
- Current acceptance replaces the above click-toggle behavior with centering
  while keeping visibility unchanged, including centering hidden residues.
  Native checks are retained in `validation/runs/paired-interactions/center-clicks/`.
- Mapping boundary: retain renderer-generated hit regions through image crop,
  raster scaling, fitting and zoom. Bind each region to exact residue identity.
  For deposited evidence, use the recorded source-to-current-receptor mapping;
  related PDBs must not be matched by residue number alone. Unavailable or
  ambiguous correspondence must be explained, not guessed.
- Acceptance: click on/off and multi-residue persistence in embedded/detached
  2D review; stable 2D zoom and 3D camera/colors; no reload or extra engine;
  safe cleanup on switching structures; unchanged docking inputs/approvals.
- Scope: extend the existing linked panel; no new docking option, flexibility
  decision, or independent viewer is introduced.

### Selectable obstruction warning in full PyMOL

- Date accepted: 2026-10-04; usability correction to the supported evidence review.
- Status: implemented; verification uses a UI fixture, not a new scientific finding.
- Observed problem: a forced scrollbar resembles a scientific symbol in the
  compact warning; the reported residue cannot be selected from that warning.
- Smallest correction: remove the compact scrollbar, enable copying/selecting
  warning text, and provide an explicit exact-residue highlight in the existing
  engine. Show sticks without recoloring, zooming, changing coordinates, or
  changing docking inputs. Reject absent or ambiguous residue mappings.
- Acceptance: real ASP30A selection in full PyMOL, stable camera/colors, no
  duplicate viewer, unchanged scientific study. No flexible docking is added.
- Main-interface parity (2026-10-04): the same action now appears below the
  main evidence warning when exact obstructing-residue evidence is present.
  Both interfaces share its presentation and exact-residue payload. A reserved
  action row prevents candidate changes from shifting the evidence table.
  This does not imply that every rotamer difference causes obstruction.

### Study navigation within full PyMOL

- Date accepted: 2026-10-04; explicit user request following full-detach testing.
- Status: implemented; real macOS region/evidence validation passed; user review pending.
- Observed problem: detached PyMOL obscures the main GUI, making its study
  selections impractical to use. Native PyMOL cannot discover retained study
  evidence on its own.
- Smallest correction: a collapsible Study evidence dock in the full shell,
  mirroring existing region, experimental observation, compound, cluster, and
  exact-pose navigation. Selections dispatch to existing authoritative callbacks;
  no duplicate approval or job controls. Only retained available data appears.
- Acceptance: real region box changes, multi-ligand load/hide, unchanged camera,
  no scientific approval, repeated detach/return, dock visibility, and shutdown;
  exact-pose forwarding checked in GUI tests. Main window is not activated by
  detached selection. Docking pipeline acceptance remains separate.
- Boundary: objects load locally on selection rather than eagerly importing all
  source complexes. 2D rendering/detachment remains in the main review workspace;
  no inaccessible 2D-render button is offered in the full-window study dock.

### Full PyMOL as the default 3D detach

- Date accepted: 2026-10-04; explicitly requested by the user for structural review.
- Status: implemented; macOS real-engine validation passed; user review pending.
- Observed problem: viewport-only detachment omits the PyMOL tools needed to
  inspect residues, selections, representations, and possible rotamer changes.
- Smallest correction: the existing Detach PyMOL button wraps the one live
  viewport in the upstream full Qt interface. No extra engine or subprocess.
  Closing/quit returns it; 2D/3D detachment remains mutually exclusive.
- Window behavior: opens maximized, not native full-screen, and remains
  resizable/restorable so users can work alongside other desktop windows.
- Acceptance: real 2R8N protein/surface, native command console, properties and
  builder, repeated detach/return, camera/engine identity, and clean shutdown.
- Boundary: exploratory edits never alter approved pipeline inputs. Arbitrary
  PyMOL scripts remain powerful user-directed actions; extra-window launching is
  intercepted to preserve one owned engine. Upstream Qt constructor integration
  needs revalidation after PyMOL upgrades. Windows/Linux not validated here.

### Independently detachable 2D interaction review

- Date accepted: 2026-10-03.
- Status: implemented; user layout review pending.
- Observed problem: the interaction diagram is illegible when squeezed beside
  embedded PyMOL; detaching 3D previously moved both panels together.
- Smallest correction: detach either the existing 2D panel or the existing 3D
  widget, never both simultaneously. Closing the detached window restores it.
  Fit preserves the whole diagram; explicit zoom and scrolling retain readable
  source resolution in small windows without changing scientific contacts.
- Acceptance tests: alternate 2D/3D detach and return without duplicating widgets;
  native-resolution diagram scrolls in a small window and fits without cropping.
- Scope: current linked review usability only; no new chemistry or renderer.

### Pocket-score navigation into 3D

- Date accepted: 2026-10-03.
- Status: implemented; real user interaction validation pending.
- Observed problem: the pocket-review stage offered empty retained-figure
  controls rather than a useful route from pocket ranking to structural review.
- Smallest correction: a native Qt plot of retained detector scores; click a
  point or its P# label to select the matching candidate and display its 3D
  scene through the existing viewer. Table selection follows the same path.
  Neither action approves a region. Every retained region appears in the plot,
  including unscored ligand-expanded regions below the score axis. Green rings
  identify deposited-ligand evidence; an amber exclamation marks a retained
  conformational conflict. A fixed-height scrollable plot keeps all candidates
  legible without resizing the surrounding workspace.
- Acceptance tests: real mouse clicks on P2 synchronize the table and viewer;
  retained-box numbering is distinguished from the original detector rank.
- Scope: pocket review only; interactive docking-results plots remain future
  work. No additional plotting dependency. New GUI preparation requests all
  eligible regions (`max_pockets=0`) instead of an arbitrary three-region count
  cutoff; existing overlap filtering and CLI defaults are preserved. Existing
  studies are not silently regenerated.

These are not backlog expansion. They are required to finish the active
rigid-receptor milestone:

- structured preparation interventions instead of terminal prompts;
- complete exploratory workflow through a real docking result;
- existing-protocol screening and known-ligand control/calibration routes;
- reliable stage feedback, cancellation, recovery, and clean shutdown;
- linked retained 2D/3D pose review and report generation;
- bounded branding, packaging, accessibility, and supported-platform acceptance.

### Minimal and offline Reduce2 component libraries

- Date accepted: 2026-09-28.
- Status: minimal core and consent-gated acquisition foundation implemented;
  complete offline package pending.
- User/scientific problem: a full GeoStd development clone occupies roughly
  2.4 GB, while Reduce2 must not silently lack restraints or disclose private
  structural information to obtain them.
- Implemented boundary: ship a small standard-protein restraint core; identify
  deposited modified polymer components; disclose exact pinned component
  requests; require explicit approval; cache validated responses with checksums
  and provenance. Retained non-polymer cofactors and metals remain in the
  receptor but do not trigger a restraint download merely by being present.
- Acceptance evidence: the 2R8N filtered receptor completes Reduce2 with the
  minimal core and preserves all 754 heavy atoms; tests verify refusal without
  approval and exact disclosure/audit behavior.
- Remaining acceptance: GUI decision/continuation for a real unusual component,
  Windows/Linux/macOS cache paths, and a versioned complete offline bundle.

### Reviewed GeoStd/CCD bridge for Meeko PTM templates

- Date accepted: 2026-09-28.
- Status: first peptide-PTM bridge implemented and validated with CSO in 1HVR.
- User/scientific problem: Reduce2 can understand a modified residue through
  GeoStd while Meeko may still reject it because the two programs use separate
  template systems.
- Implemented boundary: exact-ID, consent-gated CCD acquisition; local candidate
  generation only for CCD-classified peptide-linking modifications; complete
  non-leaving heavy-atom transfer, N/C peptide-link validation, source hashes,
  explicit user approval, and retained portable provenance.
- Deliberate exclusions: non-polymer ligands, metals, glycans, arbitrary
  cofactors, covalent adducts, and ambiguous backbones are not auto-converted.
- Acceptance evidence: a generated CSO/CSO_N/CSO_C set loads into Meeko 0.7.1,
  and the internal CSO residues in deposited 1HVR are retained in a real
  receptor PDBQT.

### Compare alternate conformations in a selected docking region

- Status: user approved implementation on a separate feature branch. The model
  and box preview is implemented. The review dialog now opens a rotatable
  deposited-atom overlay and lets the user carry a choice back to the review.
  Two-model confirmation, preparation and run integration remain open.
- Evidence: the 7DP4 preparation audit rejected duplicate atom identities
  with deposited A/B alternatives, including TRP A:102 at equal occupancy.
  The review table shows occupancies but cannot show the original alternatives
  together or launch an independent comparison.
- Show the selected residue and both deposited conformations in 3D before
  approval. Warn that two receptor models will be created and display the
  per-box run count when boxes are known. Store which conformation was kept
  for each prepared receptor.
- Reuse the reviewed model pipeline and receptor-state screening matrix.
  Compare both states only where any original heavy atom of the selected
  residue lies inside or on the boundary of the box. Other boxes use the
  primary conformation. Verify a real review, preparation, screen, report,
  and reopen before treating this as a supported workflow. Preserve the
  active cohort run on its frozen release.
