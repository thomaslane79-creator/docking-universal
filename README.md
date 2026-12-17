# Docking Universal

**1.0.0-rc.1 · Research preview**

Docking Universal is a desktop application for rigid-receptor molecular docking. It guides you through preparing a structure, reviewing possible binding sites, testing an experimental control when one is available, and screening compounds. Results include interactive 2D and 3D views, scientific PDFs, and records of the inputs and decisions behind each run.

## Start here

| Your computer | What to do |
| --- | --- |
| **Apple Silicon Mac** | Follow the [Mac installation steps](docs/installation.md#macos-apple-silicon). Run the included setup command and open the desktop shortcut. Setup supplies Miniforge when needed. |
| **64-bit Windows PC with an Intel or AMD processor** | Follow the [Windows installation steps](docs/installation.md#windows-64-bit-intel-or-amd). Download and extract the ZIP, then double-click the installer. Setup opens its own window. |
| **Ubuntu** | Follow the [Ubuntu installation steps](docs/installation.md#ubuntu). The CLI and integration workflow are tested in GitHub Actions. Native desktop and PyMOL verification is still open. |

You can download the ZIP without a GitHub account. On Windows, install [Git for Windows](https://gitforwindows.org/) before cloning, or if the ZIP installer reports that Git is missing. See the [Windows Git steps](docs/advanced-installation.md#windows-git-route). Setup needs internet access for dependencies. The Windows installer supplies its own Python and Conda. Once the desktop opens, use the on-screen controls to run studies.

## Try your first study

Follow the [1STP desktop walkthrough](docs/reference-study-walkthrough.md). It uses a public streptavidin structure and a small [biotin and caffeine SDF library](examples/tutorials/01_bound_ligand/1STP-screening-example.sdf). You will review a region around the deposited biotin, run the pose-recovery control, save a protocol, screen the two compounds, and open the results and PDF. The guide gives the expected checkpoints and approximate run times.

For an example without a deposited control ligand, see the [exploratory tutorial](examples/tutorials/02_ligand_free_cavity/README.md). See the [tutorial index](examples/tutorials/README.md) for all examples.

## What you can do

- **Review sites.** Load a PDB or mmCIF file or download a structure from RCSB PDB. Review deposited ligands, predicted pockets, and optional related-structure ligand evidence. Automatic detector selection prefers P2Rank when available. [Guided workflow](docs/guided-workflow.md)
- **Test and reuse a protocol.** A pose-recovery control tests whether the specific method recovers the deposited ligand pose. Exploratory protocols require approval for exploratory use. A `.duprotocol` bundle records the prepared receptor, selected regions, evidence, and locked settings.
- **Screen compounds.** Load SDF, MOL, CSV, TSV, or XLSX and select the compounds to run. With multiple approved sites, the same ligand ensemble and locked settings run independently at each site. Docking results, clusters, and interactions stay labeled by site.
- **Inspect receptor surfaces.** In Structural Review, choose **Electrostatic surface** or **Electrostatics + hydropathy**. A selected site focuses the display on that region of the receptor map. Enable **Ligand surface** to see experimental ligand shapes in green. The protein surface becomes more translucent while both are visible. The optional calculation uses PDB2PQR in the scientific environment and a local APBS installation. The PDF generator also accepts `--receptor-surfaces combined` or `--receptor-surfaces paired`. [APBS visualization guide](https://apbs.readthedocs.io/en/latest/using/examples/visualization-pymol.html)
- **Review and export.** Autosaved studies retain the docking results, decisions, and logs. Pose clustering uses symmetry-aware heavy-atom RMSD in the receptor frame and assigns poses to their lowest-energy representatives. Use paired PLIP and PyMOL views and export the available control, screening, or full study report. Choose compressed or high-resolution PDFs. [Current report figures](docs/report-figure-reference.md)

**Pose ranking.** Vina screening defaults to **Vina + GNINA** when a local
GNINA executable is available. Use GNINA on your PATH or set
`DOCKING_UNIVERSAL_GNINA` to its executable path. Results Review shows both
rankings and opens the highest-scoring GNINA pose in each cluster. Without
GNINA, screening uses the docking engine's scores.

**Vina + Boltz-2 + GNINA** is an optional screening mode. It predicts three
Boltz-2 structures from the observed receptor sequence and the leading Vina
ligand state. It uses the approved pocket to align each prediction and checks
the ligand's identity, geometry and position. GNINA scores Vina poses on the
prepared receptor and Boltz-2 poses on their own predicted receptors. A
qualifying Boltz-2 pose can lead when it outscores the top Vina pose. Review
opens each pose with its own receptor. For a Boltz-2 pose, turn on **Predicted
rotamer changes** and select a highlighted residue to compare its retained
study side chain with the prediction. Missing study coordinates are labeled
**Modeled** when the prediction supplies them.

Screening and full-study reports include GNINA's predicted pK for the leading
pose at each site when available. Results Review also shows the estimate in
the CNNscore tooltip. The docking energy and CNNscore still describe how the
poses were ranked.

For combined mode, make a local `boltz` installation available on PATH or set
`DOCKING_UNIVERSAL_BOLTZ_PYTHON` to its Python executable. Set
`DOCKING_UNIVERSAL_BOLTZ_CACHE` to a prepared cache containing the
`boltz2_conf.ckpt` checkpoint and `mols` component directory. The default cache
is `BOLTZ_CACHE` or `~/.boltz`. The default accelerator is CPU. Set
`DOCKING_UNIVERSAL_BOLTZ_ACCELERATOR` to `gpu` or `mps` if supported by the local
installation. The run uses local single-sequence inference without an online
alignment service. Choose the method in **Pose ranking** after previewing the
screening workload, or use `--pose-ranking consensus` from the command line.
Select **Also predict Boltz-2 affinity** or pass `--boltz-affinity` to run the
separate local affinity model when `boltz2_aff.ckpt` is available in the cache.
The report labels this estimate as Boltz-2 pIC50.
[GNINA documentation](https://github.com/gnina/gnina) · [Boltz prediction documentation](https://github.com/jwohlwend/boltz/blob/main/docs/prediction.md)

## Validation and scope

The 1.0 release candidate passed the fresh Apple Silicon Mac install and 1STP desktop walkthrough. GitHub Actions passed offscreen Qt on macOS, Windows, and Ubuntu, plus CLI integration on macOS and Ubuntu. Native Windows Server 2022 x64 installer and workflow validation is recorded separately. A hands-on Windows desktop check on a tester's machine is still open. [Validation status](docs/validation-status.md) · [Reference coverage](docs/reference-validation-coverage.md) · [Cross-platform status](docs/cross-platform-compatibility.md)

Docking scores are estimates. A recovered control pose supports interpretation of that specific target and protocol. Docking Universal works with rigid receptors and does not perform molecular dynamics or free-energy calculations. [Scientific methodology](docs/methodology.md)

Structures and results stay on your computer. Optional public PDB evidence lookup sends the receptor protein sequence to RCSB PDB. [Data privacy](docs/data-privacy.md)

## Getting help

If setup or a study stops, keep the final error visible and note the step where it happened. For a test report, include the app version or GitHub commit, your operating system, what you clicked, and the message you saw. Share screenshots or logs only after removing private paths, names, and unpublished research data. [Open a GitHub issue](https://github.com/thomaslane79-creator/docking-universal/issues) · [Troubleshooting](docs/installation.md#troubleshooting-first-launch)

## License and citation

Docking Universal is [MIT licensed](LICENSE). If you use it in research, cite the repository release and the underlying scientific tools. See [CITATION.cff](CITATION.cff) and the references in your report.
