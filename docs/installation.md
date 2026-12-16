# Install and open Docking Universal

Choose [Mac](#macos-apple-silicon), [Windows](#windows-64-bit-intel-or-amd), or [Ubuntu](#ubuntu). Start with the standard CPU installation and AutoDock Vina. Allow time for the first install to download and configure its dependencies.

## Download Docking Universal

1. Open the [Docking Universal GitHub repository](https://github.com/thomaslane79-creator/docking-universal). If you were given a link to a specific test build, open that link instead.
2. Select **Code**, then **Download ZIP**. Keep the ZIP together with your other downloads until you have extracted it.
3. Extract the ZIP. On Mac, double-click it in Finder. On Windows, right-click it and choose **Extract All…**, then select **Extract**. Open the extracted folder that contains the installer files.

## macOS (Apple Silicon)

1. Open **Apple menu → About This Mac**. A **Chip** named Apple M1, M2, or another M-series chip is Apple Silicon. This is the desktop configuration used for the beta walkthrough. For other Mac configurations, check the [platform requirements](cross-platform-compatibility.md).
2. Open **Terminal**. Press **Command–Space**, type **Terminal**, then press **Return**. In Finder, find `install.sh` inside the extracted Docking Universal folder.
3. In Terminal, type **bash** followed by **one space**. Before pressing Return, drag `install.sh` from Finder into Terminal. Terminal fills in the file path. Press **Return**. This runs the same command as `bash install.sh` from the extracted folder. Setup installs a private Miniforge if Conda is missing. If macOS opens an **Apple Command Line Tools** dialog, click **Install** and leave Terminal open while setup waits.
4. Wait for **Docking Universal installation completed successfully.** Double-click **Docking Universal** on your desktop. If a shortcut already exists for another copy, setup keeps it and prints **Open this installation from** with the new app’s location. To open that copy, use Finder’s **Go → Go to Folder**, paste the printed path without the final `Docking Universal.app`, and then double-click the app in that folder.

### Optional on-device assistant

With a macOS 26 or newer SDK, setup builds the assistant on Apple Silicon.
On macOS 26 or later, enable Apple Intelligence and let the system model finish
downloading, then use **Help → Ask Docking Universal…** in a study. It can explain
the current screen, general docking methodology, and where to find study
outputs. For example, ask about Vina’s limitations or what GNINA rescoring
means from any workflow screen. Answers use Apple’s model on this Mac, require no separate account,
and are cleared when the window closes. The app shares selected setting values
and built-in help with the model. It can only answer in text.

In **Results review**, select a compound and use **Ask with results** to add
its saved cluster summary to a question. Compare the leading clusters by
energy, GNINA or consensus rank, and how often the cluster was sampled.
The assistant receives summary values for up to three sites. Raw docking
files and coordinates stay outside the assistant.

**Help → Current screen help…** and the in-line **Explain…** links work on every
platform, including when the optional helper or system model is unavailable.

## Windows (64-bit Intel or AMD)

If you use `git clone`, install [Git for Windows](https://gitforwindows.org/) before you start. The [Windows Git route](#windows-git-route) shows how to check that the command works. A tester also encountered a missing-Git error during setup. If the ZIP installer reports the same error, install Git for Windows, close the installer window, and retry from the extracted folder.

1. In the extracted folder, double-click **install-windows.cmd**. If you only see **install-windows**, File Explorer may be hiding the extension. Choose **View → Show → File name extensions** to reveal it.
2. A setup window opens and asks whether to continue with the development preview. Press **Y**. It downloads private dependencies into your user profile. Leave this window open. Setup supplies Python and Conda and installs to your user profile.
3. When setup reports **Native preview installed** and asks you to press a key, close the window. Double-click the **Docking Universal** shortcut on your desktop.
4. If no shortcut was created, press **Windows–R**, paste the line below, and press **Enter**. This uses the default installation folder.

   ```text
   "%LOCALAPPDATA%\DockingUniversalPreview\bin\docking-universal.cmd" desktop
   ```

The Windows build is a research preview. An existing or partial installation is kept when setup refuses to overwrite its folder. If that happens, save the error and ask the person who sent the beta for help with a separate destination. The same applies if setup asks for a manager folder without spaces or non-ASCII characters. [Windows platform details](cross-platform-compatibility.md)

### Windows Git route

1. Download and install [Git for Windows](https://gitforwindows.org/). Keep the option that makes Git available from PowerShell and other applications.
2. Close any open PowerShell windows, open a new PowerShell window, and run `git --version`. Continue when it prints a version. If PowerShell says Git is unrecognized, check the installation and reopen PowerShell.
3. In PowerShell, go to the folder where you want to keep the project and run:

   ```powershell
   git clone https://github.com/thomaslane79-creator/docking-universal.git
   cd docking-universal
   .\install-windows.cmd
   ```

4. Follow the prompts under [Windows installation](#windows-64-bit-intel-or-amd), then open the Docking Universal desktop shortcut.


## Ubuntu

1. Install the [Linux Miniforge build](https://github.com/conda-forge/miniforge#unix-like-platforms-macos-linux--wsl) for your processor if needed. Accept shell initialization and reopen Terminal.
2. Extract the ZIP from the [download steps](#download-docking-universal). Open the extracted folder and choose **Open in Terminal** from its context menu. If that option is unavailable, type `cd` followed by one space in Terminal, drag the folder into the window, and press **Enter**.
3. Paste `bash install.sh`, then press **Enter**. Wait for the installation success message. From the same Terminal, enter `docking-universal desktop` to try the desktop. The [platform notes](cross-platform-compatibility.md) describe the current Linux validation coverage.

## Troubleshooting first launch

- **Mac setup stops while installing Apple Command Line Tools.** Let the Apple installer finish, then run the same Docking Universal command again. The setup window shows the first error if it stopped for another reason.
- **Nothing opens on Windows.** Check whether the installer reported **Native preview installed**, then try the launch line above. Save any message the window shows.
- **The app opens.** Choose **New study** and follow the [1STP walkthrough](reference-study-walkthrough.md). To report a problem, save the exact message, operating system, app version or build link, and the step you were on.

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

For manual installation, create all five environments and install the public
command into the active main environment:

```bash
conda env create -f environment.yml
conda env create -f environments/vina.yml
conda env create -f environments/qvinaw.yml
conda env create -f environments/gui-next.yml
conda env create -f environments/pymol-next.yml
conda activate docking-universal
make install-conda
docking-universal check-install --full
```

`make install-conda` uses the active `CONDA_PREFIX`; it fails rather than guessing when no Conda environment is active. It also refreshes the outer Conda launcher so `docking-universal desktop` continues to route through the dedicated PyQt6 environment after an update. The installed command and its private helpers remain relocatable within that environment.

Application-file corrections do not require rebuilding scientific environments.
The [2026-10-22 Mac GUI/report synchronization](mac-gui-documentation-sync.md)
updated only four backed-up application files and preserved dependencies,
registered desktop Python, settings and studies. Restart the desktop after an
application-code update. Completed reports are not silently regenerated.

The [2026-10-23 cohort repair deployment](software-defect-repairs-20261023.md)
similarly updates only 20 backed-up application files, including the qualitative
clustering controls. Dependencies, engine registrations, saved scientific
choices and existing reports remain unchanged. This bounded local Mac update
is not fresh Windows/Linux acceptance of the changed code.

`make install-conda` installs the Docking Universal files; it does not independently install or change scientific packages. A new environment created from `environment.yml` receives PDBFixer 1.11 and its OpenMM dependency automatically. It also receives CCTBX for the Vina/Meeko Reduce2 receptor-hydrogen route. Docking Universal now includes a roughly 650 KB, history-free GeoStd core for ordinary protein residues; a multi-gigabyte Git clone is not required for that route. A deposited modified polymer residue absent from that core requires either an explicitly approved, pinned per-component download or a complete offline library. Retained non-polymers such as cofactors and metals are preserved but do not trigger a GeoStd download merely because they are present; their downstream compatibility remains subject to the explicit receptor-preparation review. The per-component request shares the listed public component identifier and ordinary connection metadata with GitHub, never coordinates or docking results; see [Data privacy](data-privacy.md). Developers may still override the library with `DOCKING_UNIVERSAL_GEOSTD=/path/to/geostd`. To update an existing Docking Universal environment after pulling this release, run:

```bash
conda activate docking-universal
conda env update -f environment.yml --prune
make install-conda
docking-universal check-install
```

The final check reports whether PDBFixer is available. The strict Meeko path remains first, but PDBFixer must be installed so the documented automatic repair path is available when a receptor needs it.

No manual activation is required for normal package use. If an engine is not already on `PATH`, Docking Universal automatically looks for `vina` in `docking-universal-vina` or `qvinaw` in `docking-universal-qvinaw`.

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

The supported route is the conda-forge package `pymol-open-source`, not the official proprietary PyMOL bundle. The declared environment uses this compatible matrix:

| Component | Version |
| --- | ---: |
| Python | 3.9.23 |
| PyMOL Open Source | 3.0.0 |
| PyCairo | 1.27.0 |
| RDKit | 2023.09.6 |

Conda installs Qt, Cairo, OpenGL support libraries, and other low-level PyMOL dependencies automatically. They should not be installed one by one. Headless PyMOL rendering is included in the real-tool validation checks.

## What each package does

| Pipeline stage | Required package | Purpose |
| --- | --- | --- |
| Receptor pre-cleaning | PDBFixer | Resolve alternate locations, repair missing side-chain atoms, and standardize recognized modified residues before PDBQT conversion |
| Receptor preparation | Meeko, with conditional PDBFixer repair and a narrow ADFRsuite compatibility fallback | Validate chemistry and create docking-ready receptor PDBQT |
| Compound preparation | Open Babel plus Meeko | Split, validate, convert, optimize, and create ligand PDBQT |
| Chemical states + conformers | MolScrub 0.2.2 plus RDKit | pH-aware protomer/tautomer enumeration and independent seeded ETKDG/MMFF ensembles |
| Pocket discovery | fpocket | Detect and rank candidate cavities |
| Docking | AutoDock Vina 1.2.7 or QuickVina-W 1.1 (qvina package 2.1.0; isolated engine environments) | Perform docking search and scoring |
| Interaction analysis | PLIP | Calculate interactions and write XML/text/fixed-coordinate output |
| Interaction scene | Docking Universal | Convert PLIP output into one consolidated PyMOL `.pml` scene |
| 3D image | PyMOL Open Source | Render `.pml` or coordinate files headlessly to PNG |
| Generic 2D image | RDKit, with Open Babel fallback | Render molecule depictions to PNG or SVG |

Only the packages needed by the selected stage must be available. `environment.yml` installs preparation, analysis, and visualization tools. `environments/vina.yml` supplies AutoDock Vina and `environments/qvinaw.yml` supplies QuickVina-W without destabilizing the PyMOL and chemistry library set.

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

### Optional experimental AD4 GPU engine

Vina remains the default and the normal installer does not require a GPU.
The optional AutoDock-GPU adapter shares the regular GUI, protocol and report
pipeline, but needs a separately accepted native runtime. The current local
acceptance covers only the pinned, patched Apple-Silicon OpenCL build; this does
not install or certify a Windows/Linux GPU binary. Do not register an arbitrary
upstream build as if it had passed the Mac checks.

On Apple-Silicon macOS 26.2+, `bash install.sh --with-gpu` now installs that
exact accepted build together with AutoGrid and a prefix-local descriptor.
See [packaging and fresh-install validation](mac-runtime-packaging.md).

After an accepted runtime is configured, restart the desktop and choose
**Finalize protocol → Docking program → AutoDock-GPU (AD4, experimental)**.
Use its **?** button or **Settings guide…** for the offline learning explanation.
An existing Vina protocol cannot switch engines; make an explicitly exploratory
AD4 protocol. Supported inputs, runtime configuration and cross-platform plans
are explained in the [AD4 guide](ad4-gpu-guide.md); the actual local deployment
and recoverable backups are recorded in [integration acceptance](ad4-gpu-integration.md).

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
