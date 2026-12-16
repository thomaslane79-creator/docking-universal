# Advanced installation and runtime reference

For first-time setup, see [Install and open Docking Universal](installation.md).

## Mac Command Line Tools

If setup stops because the compiler is missing and macOS did not open the tools
installer, open Terminal and run `xcode-select --install`. Wait for the Apple
installer to finish, then run the Docking Universal setup command again.

## Windows Git route

1. Download and install [Git for Windows](https://gitforwindows.org/). Keep the option that makes Git available from PowerShell and other applications.
2. Close any open PowerShell windows, open a new PowerShell window, and run `git --version`. Continue when it prints a version. If PowerShell says Git is unrecognized, check the installation and reopen PowerShell.
3. In PowerShell, go to the folder where you want to keep the project and run:

   ```powershell
   git clone https://github.com/thomaslane79-creator/docking-universal.git
   cd docking-universal
   .\install-windows.cmd
   ```

4. Follow the prompts under [Windows installation](installation.md#windows-64-bit-intel-or-amd), then open the Docking Universal desktop shortcut.

## Retry or update on Windows

For a retry or a second installation, use a new destination. Open PowerShell
in the extracted folder and run:

```powershell
.\install-windows.cmd -Destination "$env:LOCALAPPDATA\DockingUniversalPreview-2"
```

Use a different suffix for another attempt. Setup keeps existing installations.
If the desktop shortcut already points to another copy, open
`bin\docking-universal.cmd` with the `desktop` argument from the new installation.
[Windows platform details](cross-platform-compatibility.md)

## Advanced installation and maintenance

### Git route

#### macOS and Ubuntu

The recommended setup creates the required isolated environments, installs the public
command, and verifies the complete pipeline:

```bash
git clone https://github.com/thomaslane79-creator/docking-universal.git
cd docking-universal
bash install.sh
```

On Mac, open the desktop icon when setup finishes. On Ubuntu, run
`docking-universal desktop` from Terminal.

On Apple Silicon macOS 15 or later, setup installs a private Miniforge under
`~/.docking-universal` if Conda is unavailable. Other Unix systems require
an existing Conda installation. Running `make setup` is equivalent to running
`./install.sh`. Missing environments are created and existing environments
receive required updates. Experts who want strict declared-only environments can use
`conda env update -f FILE --prune` manually.

The installed `docking-universal` launcher works for every subcommand without
manual activation, including `run`, `prepare-ligand`, `prepare-receptor`,
`check-install`, and `validate`. It routes the command through the main
environment for command-line science. The desktop is routed through the PyQt6
GUI environment, PyMOL through its companion environment, and docking through
the selected isolated engine environment.
The interactive runner asks for a parent folder before creating its named study
folder. Graphical Ubuntu sessions prefer the desktop-native Zenity/GTK chooser,
with Tk as a fallback; macOS opens Finder initially at the front Finder folder.
Headless Linux falls back to a path prompt. Supplying `--out` bypasses all
automatic folder selection.

#### Update an installation

For a ZIP install, download and extract the new build and run its `install.sh`.
For a Git checkout, update the checkout and run `bash install.sh` again. The Mac
and Ubuntu installer updates the declared environments, refreshes the launcher,
and reruns its installation checks. Close and reopen the desktop after setup.
For Windows updates, use the [new-destination steps](#retry-or-update-on-windows).

Developers with an already provisioned runtime can refresh application files
with `make install-conda` from the active `docking-universal` environment. Use
`install.sh` for a first install or to refresh scientific and viewer dependencies.

GNINA and Boltz-2 are optional external runtimes. The standard installer sets up
Vina and QuickVina-W. See the [pose ranking setup](../README.md#what-you-can-do)
for GNINA and Boltz-2 requirements.

An installed copy can run validation from any writable directory without manual Conda activation:

```bash
mkdir -p validation-work
cd validation-work
docking-universal validate smoke
docking-universal validate integration
```

`validate smoke` checks the installed command, helpers, packaged fixtures, help, and version without claiming to execute scientific tools. `validate integration` uses the packaged fixtures and real installed scientific tools. Both write a new `validation_runs/` directory below the invocation directory and do not write inside the Conda installation. The complete `validate quick` interface, routing, and unit suite requires a source checkout containing the repository tests.

Conda environment creation and update are retried for transient download failures. If all attempts fail, installation remains resumable: correct the network or package-channel problem and rerun `./install.sh`.

The installer updates declared packages but does not prune user-added packages from any environment.
To remove the complete installation later:

```bash
conda env remove -n docking-universal
conda env remove -n docking-universal-vina
conda env remove -n docking-universal-qvinaw
```

## PyMOL and compiled dependencies

On Apple Silicon macOS 15 and later, setup installs the pinned PyMOL Open
Source 3.2.0a0 build into the Qt 6 desktop runtime. The separate PyMOL
companion environment declares PyMOL Open Source 3.1.0. The main scientific
environment also includes PyMOL Open Source 3.0.0 for command-line rendering.
The installer handles the compiled dependencies for these runtimes.
[Embedded Mac build](../dependencies/runtime/macos-arm64/manifest.json) ·
[Companion environment](../environments/pymol-next.yml)

## What each package does

| Stage | Tool | Role in Docking Universal |
| --- | --- | --- |
| Structure import and review | Gemmi, ProDy | Read PDB and mmCIF, preserve structure identities, and support preparation and structural comparison. |
| Receptor hydrogens | Reduce2 via CCTBX, PDB2PQR/PROPKA | Place or assess hydrogens on supported preparation routes. PDB2PQR/PROPKA can assess protonation at a specified pH. |
| Receptor preparation | Meeko, PDBFixer, optional ADFRsuite | Meeko assigns docking atom types and writes PDBQT. PDBFixer can repair eligible side chains before another Meeko attempt. ADFRsuite is a separately installed compatibility backend. |
| Ligand preparation | RDKit, MolScrub, Meeko, Open Babel | RDKit handles molecular graphs and starting conformers. MolScrub enumerates pH-dependent chemical states. Meeko generates ligand PDBQT, and Open Babel supports format conversion. |
| Pocket discovery | P2Rank, fpocket | Automatic selection prefers P2Rank when available. P2Rank runs on Java. fpocket is an alternative on supported platforms. |
| Docking search | AutoDock Vina, QuickVina-W, optional AutoDock-GPU | Vina is the default search engine. QuickVina-W is a separate engine. AutoDock-GPU is an experimental Mac option for AD4 scoring. |
| Pose ranking | Optional GNINA, optional Boltz-2 | GNINA can rerank saved Vina poses. The combined mode adds proposals from Boltz-2 and scores them with GNINA. These runtimes are installed separately. |
| Pose and interaction analysis | RDKit, NumPy, SciPy, PLIP | Docking Universal groups poses by symmetry-aware heavy-atom RMSD. PLIP identifies contacts for the 2D and 3D views. |
| Interactive review and images | PyQt6, PyMOL, RDKit, local browser renderer | Qt supplies the desktop. PyMOL displays and renders structures. RDKit draws standalone ligands. The local PoseEdit-style renderer uses Node and a local browser for interaction diagrams. |
| Reports | ReportLab, pypdf | Generate and assemble PDF reports from retained study results and figures. |

The installer uses the [scientific environment](../environment.yml),
[Qt desktop environment](../environments/gui-next.yml), and
[PyMOL companion environment](../environments/pymol-next.yml).
[Vina](../environments/vina.yml) and [QuickVina-W](../environments/qvinaw.yml)
have separate environments. Windows setup omits fpocket.
[Preparation details](#preparation-backends) · [Optional ranking setup](../README.md#what-you-can-do) · [Advanced AutoDock-GPU setup](ad4-gpu-guide.md)

## Why the docking engines have small separate environments

The Vina-family packages can require different compiled-library generations from parts of the visualization and preparation stack. Keeping Vina and QuickVina-W in separate engine environments avoids those conflicts and prevents their differently versioned binaries from replacing one another. Both are accessed through the same Docking Universal command, and all outputs remain in the same study directory.

Run Vina explicitly:

```bash
docking-universal dock --engine vina  --receptor receptor.pdbqt --ligands prepared_ligands --config box.conf --out results_vina
```

Run QuickVina-W explicitly:

```bash
docking-universal dock --engine qvinaw --receptor receptor.pdbqt --ligands prepared_ligands --config box.conf --out results_qvinaw
```

Each output directory receives a manifest containing the selected engine, version, executable source, receptor, ligand directory, and configuration file.

All report-producing workflows use this arrangement automatically. Users do not switch environments manually. AutoDock Vina is the default; `--engine qvinaw` selects QuickVina-W when creating or running an engine-specific workflow.

After creating a reusable protocol, use its portable Docking Universal bundle for new compounds:

```bash
docking-universal screen --protocol 1HVR_XK2_control-validated_20260825.duprotocol \
  --ligands compound.sdf --out compound_run
```

Screening verifies the receptor and box recorded inside the bundle before starting. A protocol cannot be reused after either locked input changes. The public `screen` command runs the complete guided screen and writes PDF, HTML, Markdown, and JSON reports. Control-validated protocols carry passing pose-recovery evidence; exploratory protocols remain explicitly exploratory and require user authorization when reused.

## PLIP visualization design

PLIP is used for interaction calculation, not as the sole visual-output layer. The original PLIP-native visualization route was unreliable in the development environment. `docking-universal interactions` therefore runs PLIP, preserves its scientific reports and fixed coordinates, and writes a custom all-in-one PyMOL script from those outputs. `docking-universal render3d` can then render that scene without opening the PyMOL GUI.

The final PDF includes SDF-aware PLIP interaction diagrams for the three top energy-ranked cluster representatives. Docking Universal draws bond orders, aromaticity, formal charges, and stereochemistry from each retained representative SDF, then maps PLIP XML contact coordinates onto those atoms. This prevents the loss of ligand chemistry that occurs when a PDB complex is treated as the molecular-graph source. Each diagram receives a provenance manifest containing the chemistry source, interaction source, and maximum coordinate-mapping distance.


## Preparation backends

Meeko and the separately installed ADFRsuite are the independent receptor
PDBQT exporters. Reduce2 and PDB2PQR assess/place hydrogens; PDBFixer repairs
structure before another Meeko attempt. They do not provide independent
receptor export. Open Babel is used for conversion and depiction, and is not
an automatic receptor fallback: writing a PDBQT can succeed after charge
assignment has failed.

Docking Universal tries the filtered original receptor with strict Meeko first. PDBFixer runs only if that attempt fails. It selects one alternate location, repairs missing side-chain heavy atoms, and applies recognized nonstandard-residue mappings. It deliberately reports rather than builds missing loops or terminal atoms. Its full audit is retained as `receptor/pdbfixer_audit.json`. Set `DOCKING_UNIVERSAL_PDBFIXER=off` to disable this repair attempt, or `required` to fail when PDBFixer is unavailable.

When a depositor-annotated `SSBOND` pair triggers Meeko's disulfide-padding error, Docking Universal retries with both cysteines assigned the standard disulfide `CYX` template. The bridge is retained and listed in `receptor/disulfide_template_selection.tsv`; it is never silently removed. If all safe fallbacks then fail in an interactive terminal, Docking Universal displays the current diagnosis and offers one final, explicit option to omit unmatched components with Meeko. The prompt warns that complete protein/peptide residues may be removed, not merely missing atoms or optional hetero components. Declining leaves the receptor unchanged and stops. Accepting writes the exact TSV inventory, approval record, and raw log; removal of any standard amino-acid residue is labeled a high-severity structural modification in the original and all protocol-reuse reports. Target-matched control redocking remains required before screening.

When a retained multi-atom `LINK`ed component is present and strict Meeko rejects it, or Meeko explicitly reports unsupported linked deposited chemistry, Docking Universal can make one final ADFRsuite compatibility attempt (`DOCKING_UNIVERSAL_ADFR_FALLBACK=1`, the default). Coordination waters and unsupported single-atom ions are not treated as covalent components solely because they appear in a `LINK` record. This narrow fallback is intended for linked small-molecule adducts, not glycans, DNA/RNA, heme, metals, or arbitrary cofactors. It retains `receptor/receptor_adfr_fallback.log` and records the backend switch. A successful target-matched control is required for the **control-validated** designation, but a protocol without a suitable control may still be explicitly approved by the user for exploratory screening after review of the receptor, selected site, docking box, and preparation history. The preparer discovers `~/ADFRsuite-1.0/bin/prepare_receptor` when installed in that conventional location; otherwise set `DOCKING_UNIVERSAL_ADFR_FALLBACK_BIN` to its executable path. Set `DOCKING_UNIVERSAL_ADFR_FALLBACK=0` to disable it.

If the remaining error is specifically an ambiguous histidine tautomer, guided preparation explains HIE, HID, and HIP and asks which template to use before retrying. The choice is recorded. For unattended execution, set an exact Meeko assignment such as `MEEKO_SET_TEMPLATE=A:36=HIE`; no histidine state is chosen silently.

ADFRsuite is not installed by the Conda environment. Its official Mac 1.0
release is Intel-only; Apple Silicon needs working Rosetta translation. Install
Rosetta using Apple's interactive command and review its license:

```sh
softwareupdate --install-rosetta
```

Obtain the Mac archive from the [official ADFR download page](https://sannerlab.github.io/software/adfr/download.html).
The tested `ADFRsuite_x86_64Darwin_1.0.tar.gz` release has SHA-256
`9556680809c76859b159b7709fa1a6e84716e2cb41a0ab8bd72aecbb7960b413`.
Extract it, enter its directory and run:

```sh
./install.sh -d "$HOME/ADFRsuite-1.0" -c 0
"$HOME/ADFRsuite-1.0/bin/prepare_receptor" -h
```

Choose **N** at the academic-installation prompt to use the nonacademic
installation, which does not activate MSMS/MSLIB. Receptor preparation does
not use that optional surface module. No shell PATH change is needed for
the conventional installation: both primary and fallback discovery recognize
it. An explicit `DOCKING_UNIVERSAL_ADFR_FALLBACK_BIN` takes precedence, including
when that path is invalid. Runtime inventory reports executable discovery;
the preparation startup probe establishes whether the wrapper actually runs.

Preparation records why the ADFR fallback was skipped or failed in the run log
and the existing preparation audit/intervention JSON. An actual attempt retains
its own backend log. The linked-component command explicitly omits `nonstdres`
cleanup so retained nonstandard chains survive. Before accepting primary or
fallback ADFR output, an atom/charge audit rejects heavy-atom loss, changed
coordinates, invalid output types/charges and reported missing Gasteiger
parameters. A zero exit code alone is insufficient. Successful primary ADFR
preparation is recorded as `adfr_primary`, not `strict_meeko`.

After a failed preparation on the accepted Mac host, Study setup offers
**Review unsupported components…**. This opens the existing exact-exclusion
review without switching a control study to a different workflow. No component
is selected for removal automatically. Choose exact identities and an available
backend, preview the changes, and supply a rationale and acknowledgement before
the isolated retry. The bound reference cannot be excluded through this action.
The review first shows the diagnosed problem and next action; named tool
selection is under **Advanced…**. Messages use stable diagnostic categories
and actual run evidence, including missing definitions and failed charge
assignments. An unrecognized failure keeps its diagnostic excerpt and has no
invented workaround. Element-specific compatibility is suggested only where
coverage has been checked.

After a failure, an explicitly reviewed method change can keep the complete
retained receptor input unchanged. Leave omissions blank, preview the method
change, then approve **Keep structure and try this method**. This changes atom
typing/charge preparation, carries a whole-receptor warning, and still must
pass validation. Selecting the most recently attempted method again without
any further change does not launch an identical retry.

If no box exists yet, the dialog says so; the generated box later displays which
reviewed residues lie inside it and the distance to those outside. Warnings stay
with exported/reopened protocol regions. Original files and control settings
remain locked. An approved derivative does not trigger further automatic
Reduce2, PDB2PQR, PDBFixer, residue removal or backend-switch attempts.

If preparation still stops, both the interactive terminal and `receptor_failure_diagnosis.txt` report a likely failure category, why it cannot be resolved safely, and the next review step. Recognized categories include unsupported non-standard amino acids, DNA/RNA or mixed protein–nucleic-acid template conflicts, heme/cofactor templates, linked glycans or other covalent fragments, alternate-location conflicts, incomplete residues, and histidine ambiguity. Detected residue identifiers are included where the PDB and backend logs expose them. This explanation supplements—not replaces—the retained Meeko and PDBFixer logs.

An earlier installed-copy problem prevented the PDBFixer helper from being found at its packaged location; that path-resolution defect is fixed. A later Meeko rejection does not mean PDBFixer failed to run: PDBFixer may successfully repair ordinary missing atoms or alternate locations while leaving specialized cofactors, covalent linkages, or unsupported templates unresolved.

Meeko 0.7.1 is the primary preparation backend in the declared environment. Backend changes can affect atom typing, protonation, charge assignment, and therefore scientific results; Docking Universal records the backend and version used. The ADFRsuite route is a narrow compatibility fallback and must not be assumed scientifically equivalent to Meeko without target-specific review and control evidence.

## Verification performed

### Existing representative-data checks

The following checks passed in the declared scientific environment:

- all required executables were installed and discoverable;
- PyMOL imported and rendered an existing PDB to a valid PNG in headless mode;
- RDKit rendered an existing ligand SDF to a valid PNG;
- PLIP analyzed an existing protein–ligand complex;
- the custom interaction stage wrote a fixed PDB, consolidated PML scene, and run manifest.
- matched 1HVR/XK2 raw inputs passed strict receptor preparation, ligand preparation, ligand-centered preparation, and ligand-free pocket recovery;
- Vina 1.2.7 completed smoke runs on the prepared inputs;
- QuickVina-W 1.1 from the qvina 2.1.0 package completed the same integration smoke route with engine-compatible ligand preparation;
- the PLIP interaction scene and ligand-centered pocket scene rendered to visually inspected nonblank PNGs.

These are software and representative-data checks. They are not a claim that every receptor, ligand chemistry, operating system, or scientific use case has been validated.

See [Raw-input validation](validation.md) for the matched public 1HVR/XK2 test and the issues it exposed.
