# Docking Universal methodology

This note records what the workflow does, why the major decisions exist, and where interpretation is required.

## Docking model and batch scope

AutoDock Vina performs the actual docking search and produces the docking scores in the default workflow; QuickVina-W is available as a second Vina-family search engine. Docking Universal is not a replacement docking engine and does not implement a new scoring function. Its contribution is the end-to-end handling of chemistry and receptor preparation, docking-box definition, independent conformers and seeds, retrospective protocol calibration, batch execution, pose clustering, interaction analysis, provenance, and reporting.

Docking Universal currently supports rigid-receptor AutoDock Vina and QuickVina-W workflows. Receptor coordinates do not move during a docking job. Ligand rotatable bonds may be sampled according to the engine-compatible PDBQT representation, and independent ligand conformers can be docked across multiple seeds. This is not flexible-receptor or induced-fit docking.

The same preparation and search protocol can be applied to one compound, a multi-record SDF, or a directory of SDF files. Batch execution isolates every compound and retains per-seed outputs before consolidated pose clustering and reporting.

## 1. Receptor preparation

Docking Universal reads a PDB structure, retains protein atoms, `MODRES`-declared polymer modifications, and a small set of supported metal elements, and removes waters and unrelated heteroatoms from the receptor. When CCTBX is available, the filtered receptor is sent through `reduce2` for hydrogen placement and flip optimization before Meeko, matching the documented Vina/Meeko preparation workflow. The resulting model is adopted only when an atom-identity audit confirms that every input heavy atom was preserved; unsupported modified chemistry is retained as a review/failure state, never silently dropped. For a deposited peptide modification absent from Meeko's installed templates, the desktop can request the exact public GeoStd restraint definition and matching RCSB Chemical Component Dictionary entry after disclosure and consent. A candidate Meeko template is accepted for review only when the CCD classifies the component as peptide-linking, the standard backbone is unambiguous, every non-leaving heavy atom and the formal charge are preserved, and both peptide link labels validate. The generated template, source checksums, validation audit, and explicit approval are retained with the receptor and portable protocol. GeoStd geometry alone is never used to invent bond orders or formal charges. PDB2PQR/PROPKA remains an explicit compatibility fallback for installations without Reduce2, not the default Vina route. Strict Meeko then performs the final parameterization. If it rejects the checked model, conservative PDBFixer repair resolves alternate locations and missing side-chain atoms without building missing loops or terminal atoms, after which strict Meeko is retried. For a depositor-annotated disulfide that causes Meeko's padding error, paired cysteines are retried as `CYX` templates so the bridge is preserved and auditable rather than removed. A narrow ADFRsuite compatibility route may be attempted for diagnosed linked deposited chemistry. If safe fallbacks fail, unmatched components are omitted only after explicit interactive user approval, with the decision and exact inventory retained in the preparation record. Fixed-width PDB coordinate and element columns are used throughout.

## 2. Ligand detection

Hetero-residue names represented by at least ten atoms are considered ligand candidates after common solvents, ions, crystallization additives, and `MODRES`-declared polymer residues are excluded. Every detected candidate is written to a separate PDB and listed in a manifest. This name-and-size heuristic is intentionally transparent, but it can still misclassify unusual cofactors; users should inspect the manifest.

The bound-ligand control selects an exact `RESNAME:CHAIN:RESNUM` instance rather than accepting a residue name alone. Interactive runs display each candidate's atom count, ask the user to confirm the selected instance, and then offer strict identity verification, a recorded manual override, or an explicit not-recommended PDB bond-perception fallback. Strict mode checks a supplied template or the RCSB Chemical Component Dictionary, compares heavy-atom element inventories, transfers template bond orders onto the crystallographic coordinates, and writes an experimental-coordinate SDF. The PDB-inference fallback requires an audit reason, produces a provisional 2D review image, and requires confirmation before docking. An override requires a free-text reason in the run manifest.

The default CCD lookup retains only a coordinate-free isomeric-SMILES graph: elements, connectivity, bond orders, formal charge, and defined stereochemistry. It does not request or use CCD ideal 3D coordinates. Input coordinates are removed again through a SMILES round trip before independent conformer embedding. Crystallographic ligand coordinates remain in a separate reference used only after docking for symmetry-aware RMSD evaluation.

Calibration is lowest-complexity-first when guided mode is selected. A quick diagnostic directs the next test: adequate pose recovery with insufficient seed evidence extends repeatability at the same depth; inadequate sampling or ranking increases search depth; persistent failure expands independent conformers; the robust tier combines full conformer and seed coverage. Only the first passing tier in that recorded progression is described as the recommended efficient protocol. A manually selected tier is reported only as the tested passing or failing configuration.

## Ligand conformer minimization: vacuum, not solution free energy

Before docking, the current independent-ligand workflow minimizes embedded
conformers with MMFF94 (or the configured MMFF94s/UFF alternative, with a recorded
UFF fallback where applicable). These calculations use a vacuum-energy model:
no water continuum or explicit solvent is included. Ranking these energies
selects starting geometries within a chemical state; it does not estimate
solution populations, protein-bound stability, or binding affinity. State
enumeration at a specified pH is separate from the minimization environment.
Vina/QuickVina subsequently search and score poses using their own docking model.

Solvent-aware preparation remains an experimental opt-in candidate; see the
[paired benchmark](conformer-ab-benchmark.md) for cost, controls and limitations.
Changing to an AD4 or smina scoring workflow would require its own matched
controls and would not by itself validate a different preparation method.

## 3. Ligand-centered mode

When a detected ligand is selected as a site anchor, the workflow requires one exact deposited instance (residue name, author chain, residue number, insertion code, and alternate location where present). A residue name alone is rejected because repeated or symmetry-related copies must never be averaged into a box between sites. The selected instance's atom centroid becomes the localized docking-box center. Protein atoms within 12 Å of that ligand form a local structure for `fpocket`. Alpha spheres are retained when they overlap ligand van der Waals volume, subject to a default 10 Å centroid-distance filter and a −0.5 Å overlap margin. The generated 3D review exposes the retained receptor, surface context, selected ligand, and proposed box before approval. Related public-PDB ligand-site evidence is collected when that option is enabled for either predicted-pocket or ligand-guided site definition. The ligand is not docked unless the user separately chooses the bound-ligand control pathway.

## 4. Cavity mode

Without a selected ligand, Docking Universal can run conservative, expanded, or permissive `fpocket` settings. In comparison mode, it evaluates candidate-cavity counts and uses the run with more cavities that remain within configured alpha-sphere-count and bounding-box limits. The resulting cavities are reviewed visually, and the user selects a docking box for the calculation; this is not a claim that the software has identified a biologically validated pocket.

The current release uses a configurable cubic box edge (26 Å by default) for localized ligand- or cavity-centered boxes. Residue-defined boxes are expanded around the selected residue/group with an 8 Å margin. Whole-protein boxes enclose the prepared receptor coordinates with a 4 Å margin. The workflow records the resulting center and dimensions explicitly rather than deriving them silently from a score.

Pockets must meet the fpocket score threshold. With strict local filtering enabled, unusually broad pockets are excluded rather than merely warned about.

## 5. Docking-region choices and engine selection

Protocol creation makes the docking-region decision explicit. The user may select a bound-ligand site, an fpocket-predicted pocket, a box around selected residues, or a whole-protein search. A bound ligand can define the site without being docked; when it is used as a control, it is withheld and redocked separately for pose-recovery evaluation. For fpocket selection, the highest-ranked acceptable candidate may be accepted automatically or reviewed in the numbered, color-matched PyMOL scene. A residue-defined box is centered on the selected residue/group with an 8 Å margin. A whole-protein box encloses the prepared receptor coordinates with a 4 Å margin; fpocket still runs for characterization, but its cavities do not constrain that search.

The workflow recommends QuickVina-W for exploratory searches regardless of whether the evidence-based box is localized or broad. Box geometry is determined from the ligand and cavity evidence, not from the engine choice; exploratory studies may retain more than one evidence-backed box. Standard AutoDock Vina remains available as an explicit override or when a recorded compatibility requirement (such as flexible Meeko macrocycle handling) requires it. The selected engine, recommendation basis, region definition, box geometry, and override status are written to the protocol and portable `.duprotocol` bundle. Later screening uses that locked engine rather than silently switching between Vina-family implementations.

## 6. Center and rank

Two center definitions are available:

- **Deepest:** the coordinate of the largest fpocket alpha sphere.
- **Centroid:** the geometric alpha-sphere centroid, snapped to the nearest real alpha-sphere coordinate so the point remains inside sampled pocket geometry.

Candidates receive a combined score:

```text
rank = fpocket_score × exp(−distance_to_reference_centroid / 10)
```

The reference centroid is either the whole protein or the largest chain. Higher pocket score raises rank; distance from the protein reference centroid lowers it exponentially. This is a prioritization heuristic, not a calibrated probability of ligand binding.

## 7. Bound-ligand redocking control

The retrospective control removes the confirmed experimental ligand, prepares the ligand-free receptor, centers a box on the withheld ligand coordinates, and redocks independently generated ligand conformers with the selected engine. Docked poses are mapped back to typed chemistry and compared with the experimental pose using symmetry-aware heavy-atom RMSD in the receptor coordinate frame, without fitting the docked ligand onto the reference. A 2.0 Å threshold is reported by default but remains configurable.

This tests pose recovery for a known ligand/site under the selected preparation and docking settings. It is separate from prospective compound docking and from ligand-free pocket ranking, and success on one complex does not validate a scoring function generally.

The control figure has **one point per pose cluster**, displaying the top 20
clusters ranked by their lowest binding energy, plus the actual globally
lowest-RMSD evaluable pose at that pose's own binding energy, even if its
cluster is outside the displayed set. No RMSD display cutoff is applied.
Each cluster point gives the lowest binding energy and
lowest experimental RMSD within its cluster, independently; these minima may
come from different member poses. A cluster point is therefore not necessarily
one realizable pose. The CSV retains all evaluable clusters, marks which were
displayed, and retains both winning pose IDs, the RMSD of the
lowest-energy pose, and the energy of the lowest-RMSD pose. Its JSON audit
records the actual clustering cutoff and any exclusions. Clusters with
unevaluable members are not claimed to have exact minima. All points are circles;
circle size reflects the number of docked poses in the cluster, not different
compounds. Red, blue, and gold identify the three lowest-energy clusters in
order. A green circle outline identifies
the actual globally lowest-RMSD evaluable pose. This additional circle represents
one pose, not its cluster's population or the independent cluster minima.
Its fill follows its cluster's top-three energy color, otherwise gray.
In the 3D overlay, the actual globally closest ligand keeps its cluster's
top-three energy color, otherwise green; the three
lowest-energy cluster representatives are red, blue, and gold, and the
experimental ligand is magenta. A pose serving both roles is shown once.
Binding energy is on the x-axis and experimental RMSD on the y-axis.
This summarizes **retained** output, not every intermediate
pose considered by the engine. An all-pose plot is a separate diagnostic, not
a replacement for the cluster figure. Legacy figures use the lowest-energy
representatives of the top 20 clusters and plot those representatives' RMSDs,
not each cluster's minimum RMSD.

The pose-clustering cutoff and experimental-recovery threshold are distinct
settings. The default is **1.5 Å for pose clustering**, also configurable
via `--cluster-rmsd` or the GUI clustering cutoff. The **2.0 Å experimental
recovery threshold** is unchanged. Existing results retain their recorded
clustering cutoff; reclustering existing poses requires no new docking.

The crystal ligand is withheld from docking input and used only as the RMSD reference. Authoritative CCD or supplied-SDF chemistry is converted to isomeric SMILES to discard all coordinates, followed by pH-dependent chemical-state enumeration and seeded independent conformer generation. Control evaluation reports sampling success (any pose within threshold), ranking success (the globally lowest-energy pose within threshold), and reproducibility across independent engine seeds. A crystal-coordinate local-refinement calculation is a biased diagnostic and cannot approve an unknown-docking protocol.

Calibration uses explicit tiers. The standard control uses three conformers and at least five seeds; broader search raises exhaustiveness and retained poses; conformer expansion increases independent starting geometries; robust mode combines those changes. Each tier schedules at least the configured approval minimum. The default approval rule requires sampling and ranking recovery for five independent seeds. Repeated failure should trigger input inspection rather than indefinite parameter escalation.

A reusable `.duprotocol` bundle locks the receptor and docking-box hashes, engine, macrocycle treatment, pH, charge model, conformer count, seeds, exhaustiveness, retained modes, and energy range. Control-validated protocols also carry passing pose-recovery evidence. Ligand-guided and site-guided protocols remain explicitly exploratory. Screening refuses changed bundle contents; consistent reuse does not transfer proof of pose or affinity accuracy.

## 8. Redundant pocket suppression

Docking Universal compares equal-size cubic boxes by overlapping volume. A lower-ranked box is skipped when its overlap with an accepted box exceeds `MAX_OVERLAP_FRAC` (0.60 by default).

## 9. Audit artifacts

The workflow records:

- chain sizes and centroid context;
- every parsed pocket's score, alpha-sphere count, dimensions, eligibility, and warnings;
- the selected fpocket run when modes are compared;
- rank order, center, overlap, and selection decision;
- exact settings and timestamps in the run log and generated summary.

These artifacts are designed to make a result reproducible and reviewable.

## 10. Ligand preparation and engine compatibility

Open Babel splits ordinary SDF input and can generate an optimized 3D representation. Calibration and protocol-locked screening instead preserve the independently generated ETKDG conformers. Meeko writes ligand PDBQT; the receptor pipeline may use its narrow ADFRsuite compatibility fallback only when the recorded diagnosis permits it. AutoDock Vina preparation retains Meeko's supported flexible-macrocycle representation. QuickVina-W preparation rigidifies macrocycles and relies on the independently generated conformer ensemble because its older Vina-derived implementation does not support the newer flexible-macrocycle pseudo-atom representation. The selected backend and engine target are written to the preparation manifest.

QuickVina-W uses Vina's scoring model but changes the search strategy, particularly for wide search spaces. Engine choice is therefore locked into every reusable protocol. Passing a control with one engine does not authorize silently switching the associated screening to the other, and scores or poses from separate engines are not treated as identical results.

If a caller explicitly requests an engine that conflicts with the selected protocol, screening stops with an engine-lock error; omission of the option uses the recorded engine. The low-level runner also checks that the configured box geometrically overlaps the receptor before launching either engine. This is an input-consistency safeguard rather than site validation.

## Limitations

- Alternate locations are resolved to one recorded choice rather than modeled as an ensemble; insertion-code handling remains constrained by the selected external templates.
- Ligand detection relies on residue-name exclusions and atom count.
- Protein preparation behavior depends on the selected PDBFixer, Meeko, or ADFRsuite version and on available residue templates. Every repair or fallback path requires review near the selected docking site.
- When Meeko finds a histidine tied between valid HID/HIE templates, guided preparation identifies the residue and asks for HIE (NE2 protonated), HID (ND1 protonated), HIP (doubly protonated, positive), or a review stop. The selected assignment is retained in `histidine_template_selection.tsv`; unattended use must provide an explicit `MEEKO_SET_TEMPLATE`, because the workflow does not guess a biologically correct histidine state.
- A terminal receptor-preparation stop explains the limitation in the interactive terminal and writes the same information to `receptor_failure_diagnosis.txt`. It separates unsupported non-standard amino acids, DNA/RNA or mixed protein–nucleic-acid template conflicts, specialized cofactors, linked glycans/covalent fragments, alternate-location conflicts, incomplete/template-mismatched residues, and protonation ambiguity where the structure and logs permit that distinction. The category is an actionable software diagnosis, not an automated chemical decision.
- Protein-centroid proximity is only a proxy for pocket interiority.
- A fixed cubic box may be too small for large ligands or too large for compact sites.
- Reduce2 provides geometry-aware hydrogen placement, not experimental proof of a residue state. When the compatibility PDB2PQR/PROPKA fallback is used, its command, pH, warnings, and heavy-atom preservation audit are retained. Ambiguous or unsupported chemistry remains a user-review issue. The workflow does not establish that a docking score implies biological activity.

Treat generated boxes as hypotheses and inspect them in structural context before committing compute or drawing biological conclusions.

### Receptors with a charge assignment warning

An ADFRsuite receptor export with missing Gasteiger parameters can be used
with standard AutoDock Vina scoring if the exact atom inventory, coordinates,
elements, and output type audit has no other rejection. The exporter output
retains its numeric fields as written. A PDBQT remark records the restriction,
and the preparation audit preserves the original warning and hashes.

Standard Vina scoring ignores these PDBQT partial charges. AD4 scoring uses
partial charges for electrostatics and desolvation, so AutoDock-GPU is
blocked at protocol finalization and docking preflight. Prepare a receptor
with complete charges for AD4. This exception limits engine compatibility.
It does not validate metal coordination or the accuracy of docking scores.
