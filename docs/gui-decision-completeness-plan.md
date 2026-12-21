# Complete interactive GUI workflow plan

After a passed known-ligand control, keep the control review open with its
experimental RMSD, report, and an explicit action to continue to screening.
Use the workflow banner for the next action and the evidence for required
decisions. Carry the preparation recorded by the control into its reports.

During site review, suggest all distinct regions with verified experimental
ligand evidence. Use the existing review and approval actions to proceed.
Rank and present the best pose within each docked region in Results Review.

The user approved a multi-receptor screening queue after the Dockey walkthrough.
Queue one entry per selected receptor study and compound. Each entry retains
the reviewed protocol and uses the existing screening and cancellation path.
The queue advances serially by default, displays progress and retains results in
separate folders. The optional CPU mode overlaps two Vina jobs in different
studies, including CPU GNINA rescoring, with a one-thread limit per job.
The queue pauses after a host restart and supports stopping one entry at a time.
Retrying a stopped or failed entry appends a numbered attempt with the original
approved settings and its own output folder.
Open a completed queue entry directly in Results Review and select the compound
from that job's registered output, including when another study owns the result.
The user approved receptor details, multiple selections, and a per-receptor
protocol choice in the batch form. Starting a fresh protocol creates a separate
study with the retained coordinates and returns to the batch after approval.
An optional sequence search can propose related public PDB structures for a
new study. Searching and selecting a structure grant no docking authority.

2026-12-20 template review. Explain excluded matches and flag very similar
templates before local refinement and in the analysis. Preserve ranking and
the distinction between guided placement and independent pose recovery.
Include nonblocking warnings in virtual screening, compound review and
screening reports even when template placement is never requested.

2026-12-19 priority for Results Review and reports: give the same experimental
pose recovery estimates and family intervals for the same saved ranks. Calibrate
against the corresponding ranking method and site selection. Show benchmark
context once at the beginning of each export and flag unsupported settings.

The December 17 acceptance update prioritizes crashes, failed stages and missing
results. Use the saved pre-update comparison, then follow each new native
engine from a private setup through protocol, screening and Results review.
Record optional-runtime failures and retain test logs. GNINA native search and
QM charge analysis are separate from Vina pose rescoring.

2026-12-16 user-requested prototype adds [optional on-device study help](guided-workflow.md#optional-on-device-assistant)
for Apple Silicon, with built-in screen and methodology help available on every platform.

2026-11-08 viewer/site continuation: labeled PLIP switches and native Retina
text pass interactive checks. Second-click input-ligand hiding and detached
paired-view access also pass. Duplicate proposals now use the user's complete
experimental-ligand containment rule, with a separate reviewed expansion option
and preserved original geometries/provenance. See
[site grouping and bounded acceptance](site-grouping-and-expansion-2026-11-08.md).
The current-renderer dependency and native residue/ligand-centering checks now
pass; see [the current diagram acceptance](current-2d-renderer-2026-11-08.md).
The screening PDF's missing ADFR version is repaired for fresh preparations,
including primary/fallback capture and portable reuse; see
[the provenance repair](adfr-preparation-provenance-2026-11-08.md). Whole-GUI
acceptance remains separate.

2026-11-08: the installed, version-bound Qt Cocoa backport passes repeated
native selected-table, evidence-table, multi-selection and reopen checks.
Accessibility remains enabled. See [the repair and program explanations](qt-cocoa-accessibility-2026-11-08.md).
The remaining chronological GUI walkthrough is active in an isolated public
1N6O copy; no full-workflow acceptance is inferred from table stability.

Latest user order, 2026-11-07: correct the missing local-ligand green circles,
then complete the generalized preparation-recovery guidance and GUI acceptance,
before duplicate-site consolidation, template guidance or charge surfaces.

The local-ligand circles and generalized recovery guidance are now implemented
and installed, including native saved-failure help/diagnostics/new-study actions
with unchanged scientific state. See [the bounded acceptance record](gui-evidence-and-recovery-2026-11-07.md).
The subsequent Cocoa repair closes the selected-table crash reproduction. The
full remaining workflow walkthrough is still open; these corrections do not
imply whole-GUI completion.

2026-11-07 user priority update: after the preparation/recovery issues are
resolved, correct input-ligand evidence indicators and consolidate near-identical
box suggestions into one site option with retained provenance. Then implement
the optional experimental-ligand similarity/template-guided pathway from the
November 5 handoff, before returning to protein/ligand charge surfaces. Keep
template-guided calculations distinct from independent control validation.
The real P1/B1 case has 94.41% box intersection-over-union and contains the same
32-atom GNP in both; it is a functional duplication/evidence-display defect.
The [backlog acceptance scope](gui-idea-backlog.md) records the user override,
provenance requirements and scientific boundaries. Existing approved geometry
and protocols remain unchanged.

Current native GUI acceptance: the reviewed omission/retry worked, and the saved
box warnings survive a reopened offscreen rendering. A selected-table Qt Cocoa
accessibility crash blocks completion of the interactive pocket-review/reopen
test. The metal-linked reference-role separation now passes a fresh API retry:
the exact reference is withheld from scoring but retained in the full source,
all 1,343 receptor heavy atoms pass the strict ADFR audit, and approved omission
warnings persist. Control also rejects an exact reference still present in the
scored receptor. Covalently associated references still require explicit review.
See [actual steps and limits](gui-receptor-recovery-walkthrough-2026-11-07.md).

2026-11-07 recovery presentation: explain the diagnosed problem, retained
attempts and recommended next action before exposing named tools under
Advanced. Suggestions are checked candidates, never guarantees. Permit an
explicit, hash-bound method-only retry after failure while keeping all input
atoms/coordinates; preserve its whole-receptor warning through boxes and
protocols. Do not present an already attempted method as a fresh solution or
require an unnecessary component exclusion to try an available alternative.

2026-11-05 priority update: protein electrostatic visualization comes first in
the user's new Results design. Preserve the existing ligand viewer and compact
explanations. The current 5IKR run first needs cofactor-preserving preparation:
P2Rank discovery is repaired, while COH parameter support remains unresolved.
The user requires retaining COH A:602 and B:603. See
`coh-support-20261105.md` and `results-design-handoff-20261105.md`; no new charge
model, cofactor template or surface capability is accepted by this plan entry.

Preparation follow-up authorized 2026-11-05: restore the independently installed
ADFR backend with user-approved Rosetta on Apple Silicon; fix primary/fallback
discovery and route provenance; report fallback skips and failures explicitly.
An actual legacy candidate exposed deletion of retained sugar chains and a
reported missing charge parameter despite exit code zero. Correct cleanup and
require strict output validation before accepting ADFR artifacts. This urgent
workflow correction continues ahead of visualization work; neither a written
PDBQT nor an installed tool establishes target-specific scientific validation.

2026-11-06 clarification: restore access to the existing explicit-exclusion
review after failed control preparation, before any box exists. Keep the locked
control/reference choices and require a fresh exact preview and approval. A
reviewed derivative runs in a new isolated directory; automatic secondary
repairs/removals remain disabled. Generated boxes receive exact inside/distance
warnings from the pinned original coordinates, retained in portable region
records. Tests cover control/settings preservation, source/approval hashes,
orphaned linked-component retention, failure isolation and bundle reopening.

Current user-requested presentation follow-up (2026-11-04): reduce explanatory
text across the GUI using brief visible summaries and separate, modeless
explanation windows. Preserve explicit choices, consent, warnings and complete
local guidance. Reuse existing guides where present; no scientific behavior or
default changes. See `gui-text-review.md` and the implementation gate record.

Current user-requested interface follow-up (2026-11-03): embed the selected
molecule's 2D drawing in setup, offer the existing viewer beside it in a paired
window, and connect an explicit bound-reference action to the existing exact
ligand identity fields. Preserve control choices and launch/approval boundaries.
Direct 3D ligand picks must synchronize the shared list/2D view, retain the
camera and leave reference commitment to the existing explicit action.
Use this one visual selector and a concise applied-reference label in place of
the duplicate Bound ligand dropdown.
Filter common supporting components from the list and 3D overview by default,
with an All components reveal toggle and no inferred biological-activity label.
See the acceptance scope in [the GUI backlog](gui-idea-backlog.md).

Active follow-up authorized 2026-10-23: resolve/retest remaining preparation
issues, finish report and multi-site coverage, implement explicit retained-output
reclustering, then run fresh-install/cross-platform checks. Preserve historical
science and require specific review for molecular changes. Work and evidence
are tracked in [the four-area checkpoint](four-area-completion-20261023.md).

The user's 2026-10-24 objective is at least 90% functional protein completion,
separate from accuracy. Prioritize the existing preparation decisions and native
vertical path using the [completion plan](protein-completion-plan.md); measure
independent targets rather than repeated engine/format scenarios.

Installed 2026-10-23 after explicit authorization: cohort software repairs and
qualitative pose-clustering presets (Tight 1.0 A / Default 1.5 A / Loose 2.0 A /
Custom). Saved numbers, approvals and completed studies remain unchanged.
The exact Mac runtime passes 231 targeted contracts, four shell groups and six
native retained representative reviews. Five preparation boundaries, historical
report review, multi-site coverage and explicit retained-output reclustering
remain open. See [deployment and remaining work](software-defect-repairs-20261023.md).

Current validation priority (authorized 2026-10-22): retain the chronological
raw-input acceptance suite while adding the [systematic local validation
framework](validation-system.md). Its matrix, installed protocol-reuse worker,
scientific metrics and human visual gate complement rather than replace C1-C5
and strict reviewed-control checks. Catalogue slots are not acceptance claims.

Completed 2026-10-22: the bounded Mac report/GUI/documentation synchronization
adds recorded Vina/AD4 identity and energy units, installs the no-prediction and
detector-version report fixes, and repairs the control-only report dispatch
found during rendered PDF checking. User instructions and engine-aware layout
validation are synchronized. Only four backed-up application files changed;
no dependencies, protocols, scientific settings or existing study/report files
changed. See [verification and scope](mac-gui-documentation-sync.md).

Completed enabled-default acceptance 2026-10-20 at `73054b9`: native
[39512043939](https://github.com/thomaslane79-creator/docking-universal/actions/runs/39512043939)
passes both jobs, all four strict reviewed controls, the 20-check software
viewer, five installed CLI stages and both 11-step exploratory GUI workflows.
All eight general jobs pass in
[39512043826](https://github.com/thomaslane79-creator/docking-universal/actions/runs/39512043826).
Controls use normal installer defaults, no fixture override and no configuration
rewrite. Quick cases withhold approval; five-seed cases retain PDFs and verified
approved bundles. Local checks pass 735 Python/21 shell/110 targeted Qt cases;
696 protected files match with only the pre-existing stale ReportLab metadata
exception. The bounded Server 2022/x64 CPU/control profile is accepted. Next is
the offered Windows 11 Home/Intel machine test; no consumer/GPU/chemistry-
intervention acceptance is inferred, and no working Mac install/study changed.

Completed candidate gate 2026-10-20 at `ba85d2f`: native 39479026877 passes both
jobs and all four actual GUI controls (Vina/QuickVina-W quick rejection plus
five-seed approval, PDFs, verified portable inputs, unchanged reviewed assets
and cleanup). All eight general jobs pass in 39479026589. Enable only this
strict reviewed-control capability for fresh native installs; the final
enabled-default run must reject disabled configuration and use no fixture
override or configuration rewrite. Chemistry interventions, GPU and consumer
hardware remain separate; no existing study or working Mac install changes.

Completed 2026-10-20 at `50a8ef2`: enabled-default native Windows launch and
application-private browser pass the fresh no-prerequisite install, 20 viewer
checks, five installed CLI stages and both 11-step real GUI workflows in
39437705394. All eight general jobs pass in 39437705306; local full checks pass
689 Python cases/21 shell checks. Next inspect the still-gated known-ligand
control path without transferring exploratory approval or changing defaults.

Completed 2026-10-20 at `92cd4aa`: installed native Windows software viewer
passes 20 checks; both Vina and QuickVina-W pass all 11 actual Qt/host workflow
steps in CI 39435014818. All eight general jobs pass in 39435014877. The fresh
installer now enables these exact accepted capabilities; the enabled-default
launch/private-browser rerun is a separate final gate. Controls, consumer
profiles/machines and AD4 hardware remain open, with no Mac/study/default change.

Active 2026-10-20 implementation follow-up: the user requests continuing to
native support. First correct QuickVina filename transport, then package the
tested source-built Qt6 viewer and process-local software graphics with owned
receipts/checksums. Complete installed GUI acceptance before enabling either
capability. Keep Vina/scientific defaults, Mac installations and studies intact;
native GPU/consumer hardware checks cannot be replaced by software rendering.

2026-10-20 validation follow-up completed with explicit remaining blockers:
baseline native installer/scientific/real Qt workflow and all eight general CI
jobs pass at `20e96a7`; local full checks pass 671 Python cases/21 shell checks.
The isolated native Qt6/PyMOL software path passes 17 checks, but default graphics
crashes. QuickVina-W repeats match; Unicode paths fail, with an exact-output
diagnostic path-carrier remedy not enabled in production. AD4 still requires an
accepted Windows build and actual GPU hardware. No working installation, study,
scientific setting or production capability was changed by this validation.
See `docs/windows-viewer-engine-validation.md`; consumer/profile/browser and
known-ligand control coverage remain separate acceptance gates.

Completed 2026-10-20 at `00e2241`: the bounded native Windows installed Qt-to-host
workflow passes all nine real-button/lifecycle steps in CI 39348681324, alongside
all eight general jobs in 39348681322. Preparation, explicit site approval,
protocol PDF/bundle, compound selection/screening/local interaction reports,
pending/completed reopening and cancellation/process cleanup pass. Corrections
isolate scientific stdin, transport native Vina Unicode paths without changing
file bytes or scientific flags, and serialize Windows state reads/publication.
Local regressions pass 667 Python cases/21 shell checks and 166 Qt6 cases.
The working Mac install/studies/defaults are unchanged. Next remaining native
gates are interactive PyMOL, controls/other engines and consumer-profile/browser
coverage; this is not a full Windows release or scientific-accuracy claim.

Authorized scope (2026-10-19, completed above): native Windows desktop-to-scientific-host
integration using the accepted owned runtime and strict native preparation path.
Validate real job ownership, explicit region/exploratory approvals, report/bundle
creation, selected-ligand screening, cancellation/reopening and unsupported-route
rejection before mutation. Do not infer interactive PyMOL acceptance from this
stage or alter the working Mac installation/scientific defaults.

Installed scientific packaging milestone (2026-10-18): default private Windows
installer + installed-code PDB/mmCIF preparation, protocol, Vina screening,
PLIP/local approved 2D/3D and reports pass at `492de40` / CI 39181280902.
Native direct/UTF-8 P2Rank prediction/residue tables match exactly. Java/P2Rank
now live under the verified private ASCII-safe manager; application/study paths
remain Unicode-capable. Local regressions pass 652 Python cases/21 shell checks.
At that milestone scientific GUI controls remained disabled. The bounded
desktop-host/workflow acceptance above is now complete; interactive PyMOL and
consumer-profile/browser-fallback coverage remain open, not more scientific options.

User follow-up (2026-10-18): finish joining owned scientific dependencies and
GUI to the no-prerequisite installer, including installed-code acceptance and
native interactive-viewer checks. Investigate the reported CLI sync before
changing it: both CLI jobs pass in the older failed and latest successful runs;
the old failure was Windows installer placement. Preserve explicit unsupported
methods/engines and do not enable a feature merely because its libraries import.

User installation requirement (2026-10-18): a first-time Windows user should not
need Python, Conda, Git or the scientific programs already installed. Start by
adding a pinned private Miniforge bootstrap invoked using Windows PowerShell,
then integrate the separately validated scientific runtime. Preserve no-admin,
no-PATH/no-system-Python-change and fresh-target safety. Test with hidden hosted
dependencies; do not call that a pristine consumer Windows VM or enable the
unfinished scientific desktop merely because downloads/installations succeed.
The private Windows bootstrap gate now passes at `f8df0ea` (run 39177346823),
including hidden prerequisites, real private-manager setup, installed Qt/host,
existing-target/PATH checks and Vina repeats. Full scientific installer/desktop
integration and the documented special-profile manager-folder edge case remain
to finish; this is not a complete novice Windows scientific release.

Native Windows scientific candidate gate (2026-10-18): public PDB/mmCIF
Reduce2/Meeko/P2Rank preparation, protocol PDF/bundle, synthetic-ligand Vina
screening/clustering/PLIP and approved local 2D/3D/report outputs pass natively
at `99ceef3` (CI 39174126975). This does not enable the Windows preview's
scientific GUI controls or establish interactive PyMOL/GPU compatibility.
Next bounded platform gates are owned scientific installer/desktop integration
and native interactive-viewer/full-GUI job acceptance; keep unsupported methods
and control routes unavailable until separately verified. See
`docs/cross-platform-compatibility.md` for exact evidence and limitations.

User-authorized correction (2026-10-17): related public-PDB ligand lookup must
not disappear because the receptor already contains a ligand or because the
known-ligand pathway is chosen. Retain multi-site review, including experimental
ligand-defined sites without a P2Rank score, explicit online/local-only status,
and separate site-selection versus pose-recovery authority. Do not transfer a
passing control at one site to additional untested sites or mutate old protocols.

The user additionally authorizes optional P2Rank prediction with a bound
ligand. Keep the ligand-defined site available on its own, or predict on the
ligand-removed receptor and review alternative sites. The input ligand is a
site definition, not independent supporting evidence. Exclude the recorded
input PDB entry from related-entry counts; preserve explicit offline operation.

User-authorized full raw-input coverage (2026-10-17): run the shorter sequential
three-case plan, not a nine-case matrix: freshly downloaded 2R8N with Vina,
existing local 2R8N PDB with QuickVina-W, and downloaded ligand-present 2R5P/MK1
with experimental AD4. Recompute preparation, site/evidence and protocols; no
original-study changes or concurrent scientific jobs. For 2R8N the user permits
reuse of P1/exploratory approval only with an identical prepared receptor and
exact box center/dimensions. User separately approves the deposited MK1-defined
exploratory AD4 site, not AD4 control calibration. Retain failures and approval
boundaries; do not call workflow coverage an accuracy/speed comparison.

User-selected next item (2026-10-17): complete and validate fresh-study saved-
protocol import through selected-compound screening and reopening. Preserve
bundle integrity, engine/settings locks and exploratory versus control authority.
Use isolated studies and existing preparation, with no original-study changes.

Completed and installed 2026-10-17: fresh-study bundle verification and explicit
settings review/import, selected-compound real Vina screening and fresh-host
reopening pass. No receptor preparation was repeated; existing studies and
locked scientific settings stay unchanged. Source and installed native viewer
checks pass. See `docs/protocol-reuse-validation.md` for evidence and limitations.

User-authorized workspace simplification (2026-10-17): remove direct static
report-figure browsing and its zoom/full-screen/export controls. Keep interactive
pocket plots, selection and approval, retained PyMOL scenes, linked 2D/3D review,
pose/cluster browsing and image exports from those live views. Report figures
remain generated and retained; existing Open report actions provide access.
Do not change scientific settings, results or persisted artifact inventories.

Optional AD4 status (2026-10-16): scoped numerical, full GUI-to-report, retained
pose identity, native viewer and operational acceptance pass; 374 regressions
pass. Use the common reports/visuals, distinct AD4 settings and detailed offline
learning guide. Backed-up local installation and installed native viewer checks
also pass. The optional local activation is recorded separately in
`docs/ad4-gpu-integration.md`; default Vina and original studies stay unchanged.
Windows/Linux GPU builds still require native platform acceptance; production
AD4 control calibration and unsupported chemistry remain explicitly unavailable.

User-authorized optional AutoDock-GPU completion (2026-10-16): investigate the
remaining matched-formula numerical failure and finish the outstanding KNI-577
audit first. Once correctness passes, integrate an explicitly experimental AD4
option with engine-locked protocols, clear unsupported-input failures and the
same report/visualization pipeline as other engines. Validate the chronological
GUI path, pose identity, cancellation/failure handling and reopening retained
results. Keep Vina defaults and original studies unchanged; no silent fallback
or reinterpretation of Vina settings. This supersedes validation-only scope
below, but does not authorize bypassing numerical gates or claiming superiority.

User-authorized execution work (2026-10-15): broaden CPU timing to three retained
targets, then integrate persistent Vina batches with in-memory map reuse. Preserve
search budgets, refinement, scientific approvals and CLI compatibility; record
execution backend and validate complete output equivalence before activation.
Parallel scientific jobs and a GPU backend are not part of this implementation.

Isolated performance exception (2026-10-15): user authorized a validation-only
1×8 / 2×4 / 4×2 Vina concurrency pilot, capped at eight simultaneous search
threads. Reuse retained 2R8N inputs, check full output equality and preserve all
original studies. This does not enable concurrent production jobs or studies.
The user subsequently authorized the full five-seed workload comparison: thirty
searches per layout, one pass each, with compound-specific timing retained.
That full-workload follow-up was cancelled at the user's request during its
first arm; further CPU-splitting tests are not authorized to restart.

User-authorized Apple-GPU investigation (2026-10-15): evaluate native Metal
search acceleration in an isolated feasibility experiment. Audit/pin source,
verify real GPU work and compare to the same engine's CPU path before making
any production recommendation. No production GPU integration or OS upgrade.
The user subsequently approved installing Apple's optional Metal compiler and
fully validating the isolated candidate: host loading, numerical scoring/forces,
chemistry mapping, pose recovery/ranking, repeatability and matched timings.
This is not approval to replace the production engine or change studies.

User-authorized AutoDock-GPU trial (2026-10-16): evaluate the official Apple-
Silicon OpenCL release in isolation after GNINA failed. Preserve retained input
chemistry/coordinates and all studies; create AutoDock4 maps only in validation.
Check actual GPU execution, crystal recovery and the flexible-ligand workload;
do not present AD4 scores/search budgets as interchangeable with Vina.
The user subsequently authorized broader isolated pose-recovery/runtime/repeat
assessment of the corrected candidate before adding an optional engine. Reuse
four retained crystal controls, reject unvalidated macrocycle pseudoatoms, keep
search/report energy semantics explicit, and document upstream corrections in
the README. Do not install or enable the engine before assessment review.
The user then explicitly authorized a full-workload isolated GPU timing run:
both original compounds, all retained conformers/seeds, shared downstream stages
and an AD4-labeled benchmark report. No preparation rerun, silent Vina-protocol
authorization transfer, numerical-tolerance change or engine installation.

User-authorized execution guidance (2026-10-15): Screen ligands exposes the
application default, engine automatic and custom CPU counts with visible help.
Retain the eight-thread Apple-Silicon Vina default, existing override priority,
locked scientific settings and one active job. Thread choices affect new screens
only; actual CPU/source remain recorded in docking manifests.

Results-review correction (2026-10-15): ordinary cluster browsing now loads the
exact representative's retained PLIP contacts and contacting residue sticks,
not just its ligand. Compact 3D-only contact-type, master-contact, cartoon and
label controls also travel into detached full PyMOL. Switching poses clears old
contacts; paired review restores the previous cluster's geometry and type state.
CPU-thread overrides and a bounded Apple-Silicon Vina default are execution
settings recorded in per-run manifests, not a change to sampling or chemistry.
Additional matched 12/8/10-thread timing is separate from scientific validation.

Paired review correction (2026-10-06): schematic residue fragments use 70% of
the ligand's 2D bond length, rather than a fixed undersized template. Click
identities remain hash-verified; old report images are not rewritten on opening.
Experimental coordinate views are explicitly distinguished from docking predictions; legacy
diagrams without verified residue targets do not advertise those links.

Existing results/report consistency correction (2026-10-05): preserve the top-20
cluster landscape, population-scaled circles, top-three energy colors, and an
independently identified actual closest experimental pose. Exact hash-verified
2D source links carry those colors into embedded/detached review and comparison
exports. Experimental coordinates remain distinct; prospective runs do not
invent crystal RMSD. Calibration renders recall the selected model explicitly.

Scope changes are governed by the
[GUI idea backlog and implementation gate](gui-idea-backlog.md). New ideas are
recorded without interrupting this plan unless they address a demonstrated
correctness, safety, crash, or acceptance blocker.

The user prioritized the December 10 GNINA pilot after the fixed-pose
cross-docking comparison. Screening can request GNINA analysis of retained
Vina poses. Results Review presents the GNINA representative alongside the
Vina rank. The user approved GNINA ranking as the available default for Vina
screening and a separate Vina and Boltz-2 option on December 13. Both modes
use local GNINA scoring. The full PoseX comparison continues independently.
The screening ranking control explains the quick and combined options in place.
Consensus interaction review compares nearby side chains in the study frame
and identifies coordinates modeled by Boltz-2. Screening and full-study
reports show available GNINA affinity estimates and optional Boltz-2 affinity
estimates alongside the pose-ranking results.
Structural Review offers optional receptor surface maps from the same
PDB2PQR and APBS calculation as the report. Surface colors support pocket
inspection before docking decisions. The calculation and its cached
provenance stay separate from the docking inputs. A separate ligand surface
toggle shows the shape of the experimental ligands currently in view.
Site selection and protocol help guide the choice of search region and additional sampling.

## Revised interaction rule (2026-09-23)

The intended experience is one chronological scientific run, not a general
"pause anywhere and resume later" feature. Configuration appears when its
stage needs it; an evidence-dependent scientific choice appears only after the
evidence exists. A required choice blocks downstream computation until answered.
Persisting that pending choice protects the audit trail and handles an accidental
window close; it is not a user-facing checkpoint system or a "Review later"
workflow. Non-blocking irregularities stay visible without stopping the run.

The desktop now exposes an initial exploratory-versus-known-ligand-control path.
The latter invokes the existing noninteractive control runner with an exact
deposited ligand and registers a reusable bundle only after verifying that it
is a control-approved protocol. A GUI journey test covers the path into later
SDF screening with substitute scientific executables. Real control-engine,
guided tier-escalation, chemistry-intervention, and platform acceptance gates
below remain open; the new route does not imply those are complete.

Date: 2026-09-21. Status: active implementation plan, grounded in the current
source. This document defines completion of the rigid-receptor GUI workflow.

Implemented foundation (2026-09-21): decision schema v3 retains structured
payloads, progressive explanation content, and validated continuation metadata.
The GUI has a reusable resizable decision window with Brief, Guided, Background,
and Technical views. It remembers only the explanation level, never an answer or
approval. Mid-stage decisions can persist a queued checkpoint without completing
their scientific stage. Deposited-ligand selection now carries exact chain,
residue number, insertion code, and alternate-location identity through the GUI,
host and Bash preparation engine; repeated ligand names no longer force a merged
centroid. Scientific-engine continuation handlers and the remaining decision
inventory are still required by the slices below.

First preparation intervention implemented (2026-09-24): ambiguous histidine
template failures now produce a versioned JSON intervention, pause the active
preparation job, and appear in the reusable decision dialog as explicit
HIE/HID/HIP choices or Stop. An approved choice archives the failed engine
attempt and resumes the same job with exact Meeko template assignments. For
mmCIF inputs, the retained evidence includes any explicit deposited ring H/D,
alternate-location/occupancy/B-factor records, nearby atoms, site annotations,
reported crystallization pH, experimental method, and resolution. Those fields
support review but never select a tautomer automatically. Unsupported cofactor
and removal failures remain failure-closed until an exact, reviewable proposed
change can be represented.

Scientific-completeness correction (2026-09-24): the bounded histidine dialog
is an orchestration implementation, not yet a sufficient assignment method.
Meeko's tie means its atom/template matching cannot distinguish the states. The
GUI must not imply that an ordinary user can resolve that tie by preference.
Before recommending a state it needs independent, retained local-environment
evidence (for example deposited H/D, metal coordination, hydrogen-bond/steric
analysis, or a validated protonation calculation) and must explain the basis and
limitations. If independent evidence remains equivocal, the supported outcomes
are Stop/correct the receptor or an explicitly designed sensitivity workflow;
an arbitrary HIE/HID/HIP selection is not scientific completion. The historical
5NBX guided choice demonstrates the software path only, not biological validation.

Histidine-state sensitivity option: when independent evidence cannot distinguish
the two neutral states, the application may create retained HIE and HID receptor
variants rather than force a guess. This becomes a real sensitivity analysis only
when every selected docking box whose interaction region contains or approaches
the ambiguous residue is docked against both variants using identical ligands,
conformers, seeds, and engine settings. Unaffected boxes are not duplicated. The
GUI must show the additional work before execution, run variants sequentially
under the one-active-job rule, and keep results grouped by receptor-state hash.
Reports compare pose/cluster placement, interaction fingerprints, and ranking
stability and label conclusions as robust or sensitive to histidine state; they
must not interpret a small score difference as proof of the biologically correct
tautomer. Multiple ambiguous residues require a declared variant cap or a
one-residue-at-a-time design rather than uncontrolled 2^n expansion. HIP is not
included without separate evidence for the charged state. Initially this analysis
informs selection of one receptor for the single-receptor protocol; a reusable
multi-receptor ensemble protocol remains a later feature.

This sensitivity path adds a conditional workflow stage, **Receptor-state
comparison**, after the affected comparison docks and before final protocol
approval. The application, rather than the user, first determines which selected
boxes are geometrically affected, expands only those docking tasks, and tracks
both receptor variants as one comparison set. When the runs finish it presents a
side-by-side synopsis of pose/cluster agreement, interaction changes, and ranking
stability. If the result is materially unchanged, the stage records that the
docking conclusion is robust to the tested neutral histidine state and asks which
single prepared receptor to retain for the current protocol. If the result changes
materially, the stage issues a blocking scientific warning and requires the user
to choose a justified receptor state, revise the box/receptor, or stop; it must not
silently select the variant with the better Vina score. The report retains both
tested states, the affected boxes, the comparison outcome, and the final rationale.
This conditional stage is absent when no ambiguous residue can influence a
selected docking region.

An expert override remains available at the initial ambiguity checkpoint and at
the receptor-state comparison checkpoint. The user may explicitly choose HIE or
HID (and HIP only when separately justified), provide or select the supporting
rationale, and continue with that single receptor without running the recommended
sensitivity branch. The GUI must clearly state which comparison work will be
skipped, require acknowledgement when the choice is not supported by retained
evidence, and record the selected state, residue identifier, user rationale,
available evidence, skipped variants, affected boxes, and timestamp in the audit
trail and final report. An override is a documented scientific decision, not an
automation result, and must never be applied silently to other ambiguous residues.

Deposited-chemistry preservation policy (2026-09-24): when an mmCIF explicitly
identifies a modified polymer component and its chemical-component/parent mapping,
coordinates, connectivity, or local structural evidence are compatible with that
identity, the GUI warns that the docking model contains deposited modified
chemistry and recommends **Keep deposited chemistry**. When the preparation
backend accepts that representation and creates a valid receptor, this is a
non-blocking retained notice rather than a required decision. It does not treat
the warning itself as a reason to normalize the residue. Replacing it with the
parent standard residue is a separate, explicit molecular-model change requiring
approval and stated consequences. Missing or contradictory identity evidence,
incomplete required atoms, an ambiguous template tie, or lack of a supported
preparation template remains a stop rather than an automatic acceptance.
Force-field histidine labels such as HIE/HID/HIP are not interpreted as depositor
CCD component codes.

Study setup is now persisted before preparation starts and rendered read-only
thereafter. Reopening a current study restores its receptor, output location,
site mode, exact ligand identity, detector and public-PDB evidence policy from
the authoritative study record rather than window preferences. Older completed
studies reconstruct the available setup fields from retained source/preparation
artifacts and identify that provenance in the GUI. The Study menu now provides
New study and Open study actions; switching replaces the active workspace and
viewer while retaining the single scientific application host.

## Outcome and scope

A scientist must be able to start an empty study, make every supported scientific
choice when it becomes relevant, review its evidence, and finish the appropriate
protocol and screening reports without answering a terminal prompt. A required
decision stops the active run; saved pending state provides recovery after an
interruption but is not presented as a planned pause-and-resume feature. A
completed-study viewer is insufficient acceptance evidence.

Cover three routes: exploratory protocol creation (pocket-, ligand-, residue-,
or whole-protein-defined), experimental bound-ligand control and calibration,
and screening with an existing reusable protocol. Continue directly from a new
protocol into screening when requested. All routes use one active scientific
job and one authoritative study shared by every window.

Flexible docking remains after this release. Retain and expose experimental
rotamer, backbone, occupancy, and B-factor evidence now. This evidence informs
rigid-site suitability; it does not automatically select flexible residues,
delete chains, or establish that a conformation is flexible.

Preserve existing scientific report layouts, PoseEdit-style local interaction
diagrams, PLIP implementation, scientific colors, and portable protocols. Add
the records required to explain newly exposed choices using the existing report
sections. Branding follows the separate visual identity plan after functional
acceptance. Docked structures and derived interaction data remain local.

## Verified baseline and corrections to earlier assumptions

- `gui/workflow_panels.py` offers local/RCSB input, residue-name ligand detection,
  pocket/ligand site modes, detector selection, and related-PDB search.
- `services/preparation.py` wraps the Bash engine noninteractively. It explicitly
  disables component-removal prompting and permissive unmatched-residue removal.
  A failure here needs an intervention mechanism, not a checkbox that silently
  enables deletion for an entire run.
- `decisions.py` already defines options, consequences, evidence references, and
  approval records. Extend this foundation.
- `application.py` currently handles `select_pockets` and completes the waiting
  job on resolution. That behavior cannot serve an arbitrary mid-stage decision.
- `workflow.py` defines the site-guided route; control/calibration and the full
  screening lifecycle need explicit transitions. Unknown stage completion must
  not imply completion of a larger workflow.
- `protocol_finalization.py` requires persisted pocket approval and checks box
  hashes. Preserve and generalize those checks.
- `test_gui_full_journey.py` exercises widgets and a real host with substitute
  preparation/screening executables. It is useful integration coverage, but
  does not establish scientific-engine or real OpenGL end-to-end acceptance.
- Additional CLI decisions include histidine template/state and scope, ligand
  chemistry verification, manual override rationale, and provisional chemistry
  review. These belong in the plan alongside the previously identified gaps.
- The documented 0.10-to-0.0 cavity retry belongs to fpocket. It must not become
  a P2Rank threshold or imply that the two detectors' scores are interchangeable.

## Decision coverage inventory

Create a checked-in coverage registry during slice 1. Each entry records source
prompt or equivalent noninteractive gate, trigger, current implementation status,
GUI surface, host handler, saved inputs/evidence, continuation, invalidation
rules, and associated tests. Include Bash prompts and error/override branches,
not only Python `input()` calls. Mark superseded presentation prompts explicitly.

| Point in the run | Required interaction and outcome | Current coverage / planned work |
| --- | --- | --- |
| Starting route | Exploratory creation, bound-ligand control, or existing-protocol screen | Launcher currently offers site-guided exploratory creation; add the other routes |
| Receptor input | Local file or explicit PDB retrieval; inspect source and retained provenance | Basic input exists; persist setup drafts and expose the actual model/chains used |
| Ligand identity | Discover ligands; select exact model/chain/residue/insertion code/altloc instance | Current residue-name selection can group multiple instances; extend throughout preparation/control |
| Repeated chains/sites | Show equivalence evidence and RMSD, let the user choose sites | Preserve assemblies by default; similarity must not delete a chain or site |
| Ligand chemistry | CCD or supplied SDF verification; review ambiguity, override rationale, provisional 2D chemistry approval where supported | Extract control-script decisions and retain chemistry/coordinate separation |
| Preparation policy | Explain backend/repair policy and accepted defaults | Expose existing supported settings in expandable detail; save the exact policy |
| Preparation intervention | Histidine state/template and scope; exact proposed unmatched-component removal; decline or supply corrected input | Histidine state/scope and Stop implemented with durable same-job continuation and archived attempts; exact component-removal inventory remains open and failure-closed |
| Pocket detection | Detector and search/centering policy, candidate count, fallback choice and fpocket retry | Basic detector selection exists; add policy and conditional interventions |
| Experimental evidence | Search status, exact versus homolog observations, evidence basis, explicit homolog-use authorization when required | Review exists; add distinct authorization linked to evidence actually used |
| Region definition | Predicted sites, exact bound ligand, explicit residue/group, whole protein; review numeric box geometry | Pocket/ligand modes exist; remaining definitions require backend-to-GUI coverage |
| Region approval | Select one or several regions; review consequences and rationale; approve exact geometry/evidence | Existing pocket approval is the starting point; generalize to all region sources |
| Ligand ensemble | Defaults or custom pH, conformers, base seed, force field, pruning, tautomers, charge model | Partial settings; expose and validate the full supported set |
| Control calibration | Initial box/settings; sampling/ranking/seed evidence; guided next tier or manual tier; accept/reject continuation | Add service extraction, progress and review screens |
| Protocol finalization | Review exact settings, authority, receptor changes and regions; authorize exploratory use where needed | Exploratory path exists; add control-backed finalization and persist authorization uniformly |
| Existing protocol | Verify bundle/hashes/authority; show preparation warnings and recorded versus current software | Integrate as an independent starting route with locked parameters |
| Screening | Input library, analysis options, preflight/work estimate, run authorization, compound failure policy | Existing controls require parity audit, persistence and multi-site validation |
| Failure/recovery | Cancel, correct input, retry only eligible work, inspect partial outputs, resume interrupted study | Extend common recovery to every branch; never convert failure into approval |
| Results | Exact pose/cluster selection, interactions, report/synopsis, export | Preserve current review; prove identity and stale-render handling across all routes |

File choosers, opening reports, and selecting explanation detail are presentation
actions. They do not all need approval dialogs. Scientific parameters are saved
configuration; decisions that require review are durable stops. Every CLI prompt
must be accounted for, but its terminal presentation need not be copied literally.

## Shared architecture

### Decisions and continuation

Keep `StudyController`, `JsonStudyStore`, the serialized host, services, and
viewer interfaces. Do not add a second workflow manager inside the GUI.

Extend decision records with a versioned, kind-specific payload and a retained
continuation descriptor: stage, checkpoint, attempt, validated input hashes,
configuration revision, and evidence references. Use typed payload validation for
residue identities, box geometry and parameters instead of encoding arbitrary
data in option strings. Presentation drafts may be saved separately from accepted
configuration so reopening does not lose work or silently accept it.

Resolution validates the response against the exact pending decision and its
dependencies, records it once, then schedules the declared continuation. It must
not automatically finish the entire stage. A queued continuation is persisted
before execution; duplicate requests or reconnects cannot run it twice. A crash
between recording the answer and starting the continuation is reconciled on
restart. An interrupted process needs output validation before reuse.

Represent pending, resolved, declined/cancelled, and superseded decisions, with
explicit migrations for existing JSON. Retain old approvals as history when
their dependencies change; do not delete them or reuse them as current authority.
Changing an upstream receptor, ligand identity, chemistry, region or settings
invalidates dependent results/approvals. Moving the camera, changing visible
evidence, or revisiting a stage does not.

### Scientific engine boundary

Preparation/control scripts produce a versioned structured intervention artifact
and a documented exit outcome when user input is required. The host validates
it and creates a decision; no GUI code parses prose logs or sends canned answers
to stdin. Resume from a checkpoint where safe. If the engine requires a rerun,
record a new attempt in a separate output location, validate its input hashes,
and reuse only verified products. Do not overwrite the previous evidence.

Extract preparation interventions and calibration orchestration into small
services, retaining existing scientific engines and their sequence. CLI and GUI
must call the same validation/policy functions. Use a temporary compatibility
adapter while extracting; keep established noninteractive CLI behavior tested.

### Scientific authority

Execution success, study completion, and scientific authority remain separate.
A control pass is determined by the existing evaluator and retained evidence.
The user can approve an exploratory route, but cannot turn a failed control into
a passing one by clicking Continue. Guided calibration recommendations describe
sampling, ranking and seed evidence and require the existing intended user choice.
Store each tier's settings, results, timing and chosen next action.

Keep viewing homolog ligands distinct from authorizing their use to define the
protocol. Preserve the selected evidence basis and required approval in the
report/bundle. Missing or failed searches are not reported as absence of evidence.
If a user declines homolog use, retain the review evidence and permit only region
choices that do not depend on that authorization.

## GUI behavior through time

The workflow rail is a projection of host state. Before execution it shows the
next inputs; while running it shows progress and the current operation; when
paused it shows the actual question and associated evidence; after completion
it shows the retained inputs, transformations, choices and outputs for that stage.
Every selectable stage therefore has useful content in a fresh or completed run.

Use route-appropriate steps: control studies include chemistry and calibration;
existing-protocol screening starts with protocol review. The six existing stages
remain the exploratory route's familiar structure. Revisit completed steps
without re-running them. An explicit revision action explains which downstream
products become stale before changing accepted scientific inputs.

Present one clear current action, a short reason, and consequences beside a large
figure/PyMOL canvas. Put full evidence in an accessible detail window, including
double-click access to truncated table content. Logs are hidden by default.
Scientific Workflow Detail retains Concise/Guided/Teaching/Technical presentations;
necessary decision consequences stay visible. Explicitly enabled automation has
a persistent indicator and a recorded scope; model changes remain explicit.

Decision figures show report panels; Interactive structure selects the associated
3D scene. Preserve rotation and protein-level zoom for the same receptor, recenter
selected boxes without changing scale, and reset only on explicit request or a
new structure requiring initial framing. Use consistent colors and selection-driven
ligand visibility. Detach/fullscreen shares the same viewer and study. Embedded
mouse actions must not open another PyMOL interface. Retain the companion fallback
without reintroducing native activation wrappers or duplicate launches.

Use bounded panel sizes, scrolling and optional detail windows. Verify the complete
workflow at 1280×800 and 1920×1080, high DPI, resizing, stage switching and fullscreen.
Keyboard users must be able to reach choices and open the same evidence details.

## Implementation slices and acceptance gates

Implement in this dependency order. Each slice should be independently reviewable
and include its migrations, focused tests and a short status update in the registry.

| Slice | Main work and likely ownership | Acceptance gate |
| --- | --- | --- |
| 1. Inventory and baseline | Registry from run/create-protocol/control/calibrate/screen and prepare.d; map current host/UI/tests; capture baseline reports/bundles | Every interactive prompt and consequential noninteractive gate has a disposition; new-study reproduction recorded |
| 2. Durable decisions | Extend decisions/models/state/application/workflow/host; add typed handlers and continuation validation | Resolve/decline/restart/stale evidence/duplicate command tests; multiple decisions inside one stage; existing pocket approval still works |
| 3. Chronological presentation | Stage view models and reusable decision panel; saved setup/configuration drafts and historical stage summaries | Start empty, stop for a decision, reopen and continue with no terminal; stage revisits do not mutate science or move windows |
| 4. Receptor and ligand identity | Extend bound_ligands and preparation/control selectors; exact identities and source-to-prepared mapping | Same ligand name in two chains selects only the chosen instance; insertion codes/altlocs/ambiguous mappings tested; input provenance retained |
| 5. Preparation intervention | receptor.sh structured stops, preparation service resume, histidine and component-removal review | Both accept and decline tested against exact component inventories; no blanket permissive removal; changed input invalidates prior response |
| 6. Detection and experimental evidence | Detector-specific retry/fallback, search outcomes, evidence basis and homolog approval | P2Rank failure differs from zero candidates; fpocket relaxation applies only to fpocket; rejected homolog authorization cannot enter finalization |
| 7. Complete region review | All region sources, numeric box preview/edit, multi-site approval and dependent invalidation | Exact approved geometry matches viewer/report/bundle; separate sites stay separate and run sequentially; no automatic chain deletion |
| 8. Exploratory settings and bundle | Full ensemble settings; saved exploratory authorization; finalization from approved preparation | Compare CLI/GUI normalized parameters, receptor/box hashes, evidence and report sections; changed settings cannot reuse stale approval |
| 9. Control chemistry and calibration | New control service and GUI route; CCD/SDF/provisional review; tier-by-tier continuation; passing bundle | Experimental coordinates withheld from generation; ambiguous chemistry pauses; failed tier offers correct choices; restart between tiers; failure never grants screening authority |
| 10. Protocol reuse and screening | Independent import route, locked settings, preflight, explicit start, site/compound queue and failure policy | CLI-created bundles work in GUI and converse; partial failures retained; cancellation/retry causes no duplicate site/compound jobs |
| 11. Full acceptance and release docs | Real runs, platform/lifecycle checks, coverage closure, updated roadmap/guides and visual identity slice | All supported choices reachable, reports consistent, no unexplained prompts, orphan processes or crashes; limitations stated for untested platforms |

Slices 2–3 are the foundation. Implement the first concrete intervention through
slice 5 before propagating the pattern widely. Complete the exploratory route
through slice 8 as the first usable milestone, then control and protocol reuse.
Do not call the full GUI complete at the exploratory milestone.

Avoid putting new policy branches in the already large `gui/desktop.py`. Keep it
responsible for routing intentions and composing panels. Proposed modules, added
only when their slice needs them, are `decision_handlers.py`,
`gui/decision_panel.py`, `gui/workflow_view_model.py`,
`services/preparation_interventions.py`, `services/control.py`, and
`services/calibration.py`. Extend existing service modules where responsibility
already fits. These are internal components, not a new collection of competing
standalone pipeline scripts.

## Verification matrix

Use deterministic small fixtures for branch coverage and a separate opt-in suite
for real engines and OpenGL. Keep private structures local and out of committed
test fixtures. Obtain public fixtures using retained provenance when needed.
The concrete public examples, chronological paths and acceptance artifacts are
defined in [Real GUI workflow validation](gui-real-workflow-validation.md).

Required journeys:

1. Empty study → PDB retrieval → multiple ligand instances → selected site →
   review → exploratory bundle → screening → final report.
2. Local ligand-free receptor → P2Rank candidates → approve several sites →
   sequential screening; equivalent chains remain intact.
3. No predicted pocket at an experimental ligand location → ligand-defined site,
   with conformational/rotamer evidence and explicit homolog-use decision.
4. P2Rank unavailable/fails versus succeeds with no usable candidates; fpocket
   fallback and threshold retry accepted and declined separately.
5. Histidine intervention and unmatched-component removal accepted/declined,
   changed-source rejection, corrected-input recovery, report provenance.
6. Experimental control with verified chemistry → calibration pass → bundle →
   screening; a failing control follows guided/manual retry and stop paths.
7. CCD unavailable or chemistry ambiguous → supplied SDF/provisional review as
   supported; declined review cannot proceed to docking.
8. Existing control/exploratory bundle import, damaged hash rejection, locked
   settings, partial compound failures and stop-on-error behavior.

For every durable decision test closing/reopening while pending, double-submit,
stale revision or evidence, decline, and a crash after response persistence but
before continuation. Test cancellation during execution independently of declining
a decision. Explicitly test changed upstream input after prior approval.

Compare scientific equivalence rather than byte-identical PDF output: normalized
settings, identities, hashes, authority, decision history, site labels, figure
source manifests and report sections. Inspect rendered reports for layout and
the real GUI for viewer behavior; offscreen widget tests cannot prove either.

Real acceptance records must identify OS, runtime, engine versions, fixture,
choices made, outputs and result. macOS embedding evidence is not Windows/Linux
acceptance. On unsupported/unavailable runners, record the gap and constrain the
release claim instead of declaring success from mocks.

## Completion and handoff

Linked 2D/3D review supports independent, mutually exclusive detachment: only
one view leaves the workspace at a time. The 2D view offers fit and scrollable
zoom from the retained high-resolution image; detaching 3D moves only the live
viewport, not the companion diagram. User layout acceptance remains pending.

Next user-designated linked-review enhancement (2026-10-04; not implemented):
click a 2D contact residue to toggle its matching 3D side-chain highlight.
Selections persist independently until clicked again, while both cameras/zoom
stay unchanged. Renderer-provided click regions and exact source-to-receptor
residue correspondence are prerequisites; related-PDB numbering is not itself
a correspondence. Existing user representations and scientific inputs must
remain unchanged. Detailed acceptance is recorded in `gui-idea-backlog.md`.

As of 2026-10-04 the default 3D detach opens upstream PyMOL's full Qt interface
around that same viewport and engine. Console, object controls, native menus,
properties, and builder are available for exploratory review. Close or PyMOL
quit returns the viewport; scientific protocol approval and files are unchanged.
Real macOS validation: `validation/full_pymol_detach.py`; other OS acceptance
remains outstanding. The previous viewport-only detach code is retained as a
fallback, not an additional user-facing button.

The full shell also has a collapsible Study evidence dock for existing pocket,
experimental-ligand, compound, cluster, and exact-pose selections. It mirrors
main-GUI selection and uses the same viewer/results callbacks; it has no approval
or pipeline-start controls. Region/evidence navigation preserves the camera and
does not activate the main window. Docked-pose handling retains the established
receptor identity and materialization rules rather than bypassing them.

Evidence review now has a shared optional Guide walkthrough and an on/off
reported-residue highlight in the main GUI and full PyMOL. Turning it off removes
only app-added sticks and its named selection, preserving previous user styling,
colors and camera. The guide explains candidate scores, deposited ligands,
obstruction limits, original-structure protein–ligand 2D contacts and explicit
approval; it is not an automatic scientific decision. Decision figures are
disabled while the region decision is pending or report figures are unavailable.
The residue representation toggle does not leave an atom-selection overlay:
temporary addressing selections are removed after showing sticks, without
changing the user's own native PyMOL selections.

The release gate is a coverage registry with no unexplained supported decision
gaps, real chronological acceptance for all three routes, restartable decisions,
CLI/GUI scientific equivalence, and usable reports/viewer layouts. A failed
scientific case may pass the software test when it stops correctly and explains
the available next actions.

Each implementation handoff specifies registry rows, owned files, existing
contracts, fixtures, test commands and remaining limitations. Update the status
of completed slices without rewriting historical test claims. Estimate work per
slice after its baseline is measured; do not promise a completion date from the
number of widgets involved.

2026-10-14 finalization teaching correction: explanations are visible beside each
existing option, using the available stage width rather than relying on hover.
Modeless deeper guidance, explicit exploratory-control limitations and a draft
workload multiplier help non-dockers understand consequences. Defaults and
host/pipeline payloads remain unchanged; help never supplies approval authority.

References: [Design philosophy](design-philosophy.md),
[guided workflow](guided-workflow.md), [architecture](gui-architecture-plan.md),
[implementation roadmap](gui-implementation-roadmap.md),
[visual identity](gui-report-visual-identity-plan.md), and
[data privacy](data-privacy.md).

2026-10-04 linked-review completion: experimental Render 2D now opens the
balanced, resizable paired window using the original source receptor and exact
ligand. All XML contact residues are shown with independent sticks toggles;
verified rendered labels center those residues without changing either zoom.
The single borrowed engine restores the study scene on close. The optional
obstruction Details… popup explains geometric thresholds and recorded distances.
Native acceptance: `validation/paired_interaction_review.py`, including polling,
click-twice toggling, resize, selection/camera restoration and unchanged study
state. Older diagrams without hit metadata use residue buttons until rerendered.

Interaction update requested 2026-10-04: a 2D residue/ligand click pans the 3D
camera to that exact source identity, preserving rotation and zoom and leaving
the 2D image unchanged. Residue checkboxes alone show/hide sticks. Centering a
hidden residue does not silently turn it back on; checkbox toggles do not pan.

2026-10-04 pocket-local correction: the paired view initially frames and centers
the exact ligand plus the mapped contact residues, including contacts on other
chains. It does not show the protein surface. The cartoon is available by default
with an independent visibility checkbox. This
one-time initial framing is distinct from subsequent zoom-preserving label
clicks. Fresh experimental rendering shows non-modal activity and elapsed time;
the pair opens only after its scientifically matched coordinates/diagram exist.

P2Rank 2.6-alpha is now integrated as a visual-only local worker, not the
production scientific detector. On
the same retained 2R8N receptor it reproduces the stable 2.5.1 predictions exactly
and exports per-pocket empty-space grid points. Its default morphological filling
hits a non-convergence warning on this fixture; unfilled grids avoid that step.
The preview represents sampled predicted space, not a certified closed cavity.
Two-chain 3QBF also reproduces stable predictions and assigns the primary pocket
across chains A and B. The worker explicitly disables BioJava CCD downloads and
requires exact prediction-table parity before retaining hash-bound grids. Native
acceptance (`validation/pocket_space_integration.py`) checks per-rank surface
switching, palette, fixed camera, no dots, and removal of old residue surfaces.
This is not a cofactor-handling validation; broader/larger-target validation and
report migration remain open. Retained report figures are not silently rewritten.

Paired-review correction: exact 3D residue picks toggle residue labels and clear
temporary atom picks. Same-report PLIP contact lines use the established blue
hydrogen-bond, green hydrophobic-contact and cyan stacking colors, with a visible
key for additional contact types. Contact/residue/cartoon visibility controls do
not pan or change zoom. Cached source atoms remove repeated whole-model scans;
native two-chain validation records setup and first-visible-frame timings.

2026-10-04 visibility refinement: pocket-space surfaces use an object-local
1.4 Å rolling probe and quality 2 without editing the sampled grid, display
radii, scores or boxes. Near/far clipping planes only expand when needed;
rotation, pan and zoom remain fixed. The envelope is still an approximate
visualization, not a measured cavity boundary. Native 2R8N and 3QBF checks
verify deliberate slab clipping is corrected and scientific hashes stay fixed.
Paired PLIP contacts now use substantial solid/dashed colored cylinders rather
than device-dependent hairlines. Clicking a 3D legend type hides/restores only
that type; the retained 2D diagram stays unchanged. The master contact gate
preserves type choices. Shift/Ctrl group-selection gestures are suppressed
only in the paired viewport; returning restores normal input and full PyMOL
remains unrestricted.

Current linked-review usability correction (2026-10-04): compact inline
clickable contact key, boxed named ligand-centering heading, and larger
foreground residue labels. These remain shared by deposited and docked-pose
review; no new scientific interaction calculation or workflow branch.
Implemented and verified on deposited MK1 evidence and an existing retained
docked representative: inline type hyperlinks replace the button grid, the
existing heading becomes a named ligand-centering button, and 22-point
outlined labels float in front of interactive geometry. PyMOL's global
foreground-label switch is explicitly saved/restored, while label styles are
scoped to the borrowed receptor. Retained reports are not silently regenerated;
older diagrams without verified hit regions still need renderer migration.
Contact redraws explicitly replace CGO state 1; using PyMOL's default state 0
appends invisible states and leaves the original complete contact set visible.

2026-10-14 label discoverability correction: the paired experimental/docked
review has a compact Residue labels checkbox beside the cartoon/contact switches.
It labels visible exact contact residues or clears review-added labels. Individual
3D picks remain label toggles and synchronize the checkbox; no camera, contact,
2D diagram, source-coordinate or scientific-state change is introduced.

2026-10-14 review/export completion: compact local PNG saving covers the customized
live PyMOL view, original-resolution retained 2D diagram, clean 2D/3D panels,
selected report figure and pocket plot. Full PyMOL uses the same native-view
export. These are labeled presentation derivatives, not regenerated reports;
retained scientific files, coordinates, contacts and authority stay unchanged.
The user subsequently approved optional ray-traced 3D/paired PNGs alongside
fast OpenGL export. Ray rendering uses the same live engine with explicit busy/
cancel feedback and does not change docking, PLIP or source resolution policies.

Paired-review refinement: verified residue-name targets have subtle boxed UI
outlines over the detailed 2D diagram. Outline and mouse-hit geometry are
shared at fit, zoom, centered gutters and high DPI; PNG/report bytes stay fixed.
The compact contact key precedes the cartoon/contact master switches and a
single-height residue checkbox row, freeing space for the PyMOL viewport.

Managed starting scenes now widen the near/far slab around all enabled scene
geometry, with a rotation-safe margin and explicit live-CGO box bounds. This
also applies when opening the full PyMOL shell and paired ligand review; zoom,
orientation, coordinates and retained files are unchanged. The selected box
uses 0.22 Å cylinders instead of 0.35 Å, retaining the candidate color. Manual
clipping remains available; no per-frame slab override or new setting is added.

PDB evidence availability is distinct from evidence counts. The existing setup
checkbox discloses internet and receptor-sequence lookup and supports local-only
evidence review. Main/full PyMOL evidence panels persistently distinguish lookup
off, lookup unavailable, incomplete retrieval and a completed search with no
qualifying observations. Preparation artifacts are retained on lookup failure;
no automatic retry or unrelated network request is introduced. This is not a
global offline mode: input and chemical-definition downloads remain separate.

2026-10-14 authoritative-progress correction: merged duplicate workspace show
handlers so visible windows actually start/restart their one-second state poll.
Phase changes and terminal results now update automatically; unchanged revisions
only advance elapsed time and service health, not tables or molecular scenes.
Preparation submission and native ray-export guards keep immediate feedback and
the GUI event loop responsive. Verified with 134 regression tests, 13 native
polling checks (including read-only observation of the user's completed study),
and 126 experimental/docked paired-view checks. No scientific job was rerun.

2026-10-15 screening-duration acceptance: Screen ligands retains total elapsed
time after completion/failure and on reopen, derived read-only from durable job
timestamps. It includes preparation, docking, analysis and reporting, not just
engine search time. A separate serial execution benchmark uses exact retained
2R8N inputs to compare shared-grid Vina with automatic/eight-thread allocation;
no production sampling or protocol defaults change without measured evidence.

2026-10-14 report-identity correction: shared report headings identify the
deposited protein name/fragment, structure accession and source species instead
of only the target filename. Local mmCIF/PDB annotations keep protein entities
and their species linked and distinguish expression hosts. New GUI/CLI protocol
records and manifests retain identity snapshots for portable reuse. Missing
annotations are explicit; completed reports are not automatically replaced.

2026-10-14 user-authorized priority change: after MOL import parity, add embedded
SDF/MOL library review and explicit record selection to the screening step.
Scientific-host parsing and local 2D depiction stay separate from the GUI runtime;
reading/inspecting does not write study authority or start a calculation. Dock
checkboxes, workload and launched subset share a hash-bound selection; source
changes require rereview. Keep invalid rows visible, preserve original record/hash
provenance, and retain the full selection ledger in screening inputs. CLI users
may still screen all SDF/MOL compounds. The separately authorized 2026-10-17
CSV/TSV/XLSX extension adds header/worksheet review: suggestions only prefill,
**Use these columns** is required before compound parsing, and edits clear
selection and workload. Exact file hashes, column positions and source rows
remain bound to selection and verified again before materialization.

2026-10-14 library-size/stability acceptance: paginate compound review (50 rows by
default) without limiting the global selected subset. Keep bulk actions explicit
across all pages and page navigation independent of selection. Cache reviewed
binary molecules/2D images in bounded host memory; retain fresh full-hash checks
for workload/run authority. Use stable visible-cell navigation and a paint-only
preview to avoid focus/autoscroll jumps while cycling compounds. Native small/
10,000-record validation verifies unchanged window geometry and both scroll
positions, cross-page workload parity and no scientific-state or protocol writes.
