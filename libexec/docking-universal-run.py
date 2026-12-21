#!/usr/bin/env python
"""Guide a complete Docking Universal study from input choice to final report.

This orchestration layer does not replace the composable scientific commands.
It selects and records one of three honest workflow states:

* bound-control: retrospective pose-recovery calibration;
* approved-screen: unknown docking with a target-locked approved protocol;
* exploratory: ligand-free or otherwise uncalibrated docking, explicitly marked
  as exploratory and never promoted to approved by this command.

The command accepts one MOL, a single/multi-record SDF, or a directory of either.
Every compound receives a stable folder, independent ensemble, replicated
docking, clustering, representative analysis, and report entry.
"""

import argparse
import csv
import hashlib
import html
import json
import os
import platform
import re
import shutil
import subprocess
import tempfile
from docking_universal.sdf_io import sdf_writer
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from docking_universal_bundle import (
    CONTROL_VALIDATED,
    LIGAND_GUIDED_EXPLORATORY,
    SITE_GUIDED_EXPLORATORY,
    build_receptor_modification_warning,
    create_bundle,
    extract_bundle,
    protocol_can_screen,
    protocol_type,
    protocol_type_label,
    reconcile_protocol_engine,
    sha256,
)
from docking_universal_pocket_review import (
    choose_prepared_box,
    choose_prepared_boxes,
    describe_prepared_boxes,
    prepared_box_records,
    review_pocket_scene,
)
from docking_universal_pocket_evidence import collect_pocket_evidence, summarize_pocket_evidence
from docking_universal_process import run_checked
from docking_universal.screening_progress import write_screening_progress
from docking_universal.reporting import scoring_function_label, protocol_summary_rows, compound_overview_rows
from docking_universal.services.boltz_consensus import find_boltz
from docking_universal.services.gnina import POSE_RANKING_LABELS, add_pose_ranking_arguments, find_gnina, resolve_pose_ranking


STATUSES = {
    "control": "CONTROL_WORKFLOW",
    "screen": "CONTROL_APPROVED",
    "exploratory": "EXPLORATORY_NO_CONTROL",
}

COMMON_ADDITIVES = {"HOH", "WAT", "EDO", "GOL", "PEG", "MPD", "DMS", "IPA", "EOH", "ACT", "ACE", "SO4", "PO4"}
COMMON_IONS = {"ZN", "MG", "MN", "CA", "FE", "CU", "NA", "K", "CL"}


class StartControlRequested(Exception):
    """Signal that interactive screening should switch to protocol calibration."""


class StartExploratoryRequested(Exception):
    """Signal that interactive screening should continue without control approval."""


def run(command, cwd=None, env=None):
    return run_checked(command, cwd=cwd, env=env)


def require_complete_batch(failures):
    """Return failure after reports are retained when any compound failed."""
    if failures:
        raise SystemExit(f"{failures} compound workflow(s) failed; completed outputs and reports were retained")


def package_version():
    script_dir = Path(__file__).resolve().parent
    for version_file in (script_dir / "VERSION", script_dir.parent / "VERSION"):
        try:
            return version_file.read_text().strip()
        except OSError:
            pass
    return "unknown"


def installed_version(*distribution_names):
    for name in distribution_names:
        try:
            return metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    return "not detected"


def command_version(command):
    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return "not detected"
    output = (result.stdout or result.stderr).strip().splitlines()
    return output[-1] if output else "not detected"


def conda_package_version(package_name):
    records = sorted((Path(sys.prefix) / "conda-meta").glob(f"{package_name}-*.json"))
    for record in records:
        try:
            value = json.loads(record.read_text()).get("version")
        except (OSError, ValueError):
            continue
        if value:
            return str(value)
    return "not detected"


def scientific_software_record(engine_version="not recorded"):
    """Capture software that can change scientific run outputs.

    Report-generation packages are recorded later by the PDF generator.  This
    record stays with the study so regenerating a PDF in a newer environment
    cannot rewrite the historical control-to-new-run comparison.
    """
    from docking_universal.reproducibility import runtime_facts
    openbabel = command_version(["obabel", "-V"])
    if openbabel.startswith("Open Babel "):
        openbabel = openbabel.removeprefix("Open Babel ").split()[0]
    return {
        "docking_universal": package_version(),
        "python": sys.version.split()[0],
        "rdkit": installed_version("rdkit", "rdkit-pypi"),
        "molscrub": installed_version("molscrub"),
        "meeko": installed_version("meeko"),
        "pdbfixer": installed_version("pdbfixer"),
        "fpocket": conda_package_version("fpocket"),
        "openbabel": openbabel,
        "plip": installed_version("plip"),
        "engine_version": engine_version,
        **runtime_facts(),
    }


def safe_id(value, fallback="compound"):
    identifier = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip()).strip("._-")
    return identifier or fallback


def report_pdf_name(study, manifest, compounds):
    """Return a readable, bounded filename derived from retained study metadata."""
    target_source = manifest.get("experimental_complex") or manifest.get("target_source") or ""
    if not target_source:
        target_source = (manifest.get("configured_locked_inputs") or {}).get("receptor", "")
    if not target_source:
        input_pdbs = sorted((Path(study) / "inputs").glob("*.pdb"))
        target_source = str(input_pdbs[0]) if input_pdbs else "protein"
    target = safe_id(Path(str(target_source)).stem, "protein")
    target = re.sub(r"(?i)(?:_receptor|_prepared|_protein)+$", "", target) or "protein"

    ligand_names = [safe_id(str(row.get("compound_name", "")), "ligand") for row in compounds]
    workflow = manifest.get("workflow", "")
    if not ligand_names and workflow == "control":
        control_values = read_key_value_tsv(Path(study) / "control" / "run_manifest.tsv")
        ligand_names = [safe_id(control_values.get("ligand_id", "ligand").split(":", 1)[0], "ligand")]

    if len(ligand_names) <= 3 and ligand_names:
        subject = "_".join(ligand_names)
    elif ligand_names:
        subject = f"{len(ligand_names)}-ligands"
    else:
        subject = "cavity"

    created = str(manifest.get("created_utc", ""))[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", created):
        created = datetime.now().strftime("%Y-%m-%d")
    report_kind = "control_report" if workflow == "control" else "cavity_report" if not ligand_names else "docking_report"
    return f"{target}_{subject}_{created}_{report_kind}.pdf"


def read_key_value_tsv(path):
    """Read the two-column run manifests written by shell workflow stages."""
    values = {}
    try:
        with Path(path).open(newline="") as handle:
            for row in csv.reader(handle, delimiter="\t"):
                if len(row) >= 2:
                    values[row[0]] = row[1]
    except OSError:
        pass
    return values


def finalized_control_name(complex_path, ligand_id, timestamp):
    """Build a readable, sortable default control-study folder name."""
    protein = safe_id(Path(complex_path).stem, "protein")
    ligand = safe_id(str(ligand_id).split(":", 1)[0], "ligand")
    return f"control_{protein}_{ligand}_{timestamp}"


def relocate_study(study, destination):
    """Rename a completed study and repair retained absolute text paths."""
    study_input = Path(study).absolute()
    destination_input = Path(destination).absolute()
    study = study_input.resolve()
    destination = destination_input.resolve()
    if destination.exists():
        raise SystemExit(f"Final control-study folder already exists: {destination}")
    study.rename(destination)
    path_replacements = {
        str(study_input): str(destination_input),
        str(study): str(destination),
    }
    text_suffixes = {
        ".json", ".tsv", ".csv", ".md", ".html", ".txt", ".log",
        ".pml", ".conf", ".yaml", ".yml",
    }
    for path in destination.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in text_suffixes:
            continue
        try:
            content = path.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        updated = content
        for old_text, new_text in path_replacements.items():
            updated = updated.replace(old_text, new_text)
        if updated != content:
            path.write_text(updated)
    return destination


def choose_mode():
    print("Choose a study pathway:")
    print("  1) Bound-ligand control — calibrate against an experimental pose")
    print("     Tests whether the selected preparation and search protocol can reproducibly recover a withheld known pose.")
    print("  2) Screen additional compounds with a reusable protocol")
    print("     Choose its portable .duprotocol bundle, review its evidence type, and apply the target-locked settings unchanged.")
    print("  3) Exploratory ligand-free docking — no pose-recovery control available")
    print("     Uses predicted cavities and must be interpreted as hypothesis generation without target-specific pose validation.")
    choice = input("Select [1]: ").strip() or "1"
    return {"1": "control", "2": "screen", "3": "exploratory"}.get(choice)


def finder_front_directory():
    """Return the front Finder window's folder, or None when unavailable."""
    if platform.system() != "Darwin" or not shutil.which("osascript"):
        return None
    script = '''
tell application "Finder"
    if (count of Finder windows) is 0 then return ""
    return POSIX path of (target of front Finder window as alias)
end tell
'''
    result = subprocess.run(
        ["osascript", "-e", script], text=True, capture_output=True, check=False
    )
    if result.returncode != 0 or not result.stdout.strip():
        return None
    directory = Path(result.stdout.strip()).expanduser()
    return directory.resolve() if directory.is_dir() else None


def use_finder_working_directory(args):
    """Adopt Finder's front folder only for a fully guided interactive run."""
    supplied_paths = (
        args.out, args.complex, args.protocol, args.ligands,
        args.receptor_pdb, args.receptor_pdbqt, args.box,
    )
    if args.non_interactive or any(path is not None for path in supplied_paths):
        return
    directory = finder_front_directory()
    if directory is not None and directory != Path.cwd().resolve():
        os.chdir(directory)
        print(f"Using the open Finder folder: {directory}")


def choose_output_parent():
    """Ask where an automatically named interactive study folder should live."""
    current = Path.cwd().resolve()
    if platform.system() == "Darwin" and shutil.which("osascript"):
        script = '''
on run argv
    set defaultFolder to POSIX file (item 1 of argv) as alias
    set selectedFolder to choose folder with prompt "Choose where Docking Universal should save this study" default location defaultFolder
    return POSIX path of selectedFolder
end run
'''
        result = subprocess.run(
            ["osascript", "-e", script, str(current)],
            text=True, capture_output=True, check=False,
        )
        if result.returncode != 0:
            if "cancel" in result.stderr.lower():
                raise SystemExit("Finder folder selection cancelled")
            raise SystemExit(f"Finder could not select an output folder: {result.stderr.strip()}")
        selected = Path(result.stdout.strip()).expanduser()
        if not selected.is_dir():
            raise SystemExit(f"Finder selection is not a readable folder: {selected}")
        return selected.resolve()
    if graphical_chooser_available():
        return choose_path_graphically(
            "Choose where Docking Universal should save this study", folder=True
        )
    print("\nWhere should the study results be saved?")
    print("Docking Universal will create a new, clearly named study folder there.")
    entered = input(f"Parent folder [{current}]: ").strip()
    parent = Path(entered).expanduser() if entered else current
    if not parent.is_absolute():
        parent = current / parent
    return parent.resolve()


def calibration_strategy(choice):
    """Translate every guided calibration choice into recorded execution settings."""
    choices = {
        "1": ("quick", False),
        "2": ("quick", True),
        "3": ("repeatability", False),
        "4": ("broader", False),
        "5": ("conformers", False),
        "6": ("robust", False),
    }
    if choice not in choices:
        raise SystemExit("Choose a calibration strategy from 1 to 6")
    return choices[choice]


def validated_box_size(value):
    """Validate the common guided control-box edge and return its normalized text."""
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        raise SystemExit("Docking-box edge length must be between 10 and 50 Angstroms") from None
    if not 10.0 <= numeric <= 50.0:
        raise SystemExit("Docking-box edge length must be between 10 and 50 Angstroms")
    return str(value)


def explain_workflow(mode):
    """Explain the selected guided-study stages before collecting choices."""
    explanations = {
        "control": (
            "BOUND-LIGAND CONTROL", "Find a relevant experimental ligand, use it to define the site, "
            "then test whether independently generated conformers recover the withheld pose."
        ),
        "screen": (
            "REUSABLE-PROTOCOL BATCH", "Verify the selected target-locked protocol, disclose its evidence basis, "
            "prepare every supplied compound independently, dock across recorded seeds, cluster poses, and summarize results."
        ),
        "exploratory": (
            "LIGAND-FREE EXPLORATION", "Prepare the rigid receptor, discover and review protein cavities, "
            "then dock compounds without claiming target-specific pose-recovery approval."
        ),
    }
    title, purpose = explanations[mode]
    print(f"\n=== {title} ===")
    print(f"Purpose: {purpose}")
    print("Scientific model: rigid receptor; ligand torsions/conformers may be sampled.")
    print("Progress messages summarize decisions; detailed external-tool output is retained in logs.\n")


def choose_ensemble_settings(args, mode):
    """Expose ligand-state/conformer settings without low-level commands."""
    if mode == "screen":
        print("Ligand ensemble settings will be read from the selected protocol and cannot be changed for this screen.\n")
        return
    print("Ligand ensemble configuration:")
    print("  1) Recommended defaults - tier/default conformer count, pH 7.4, base seed 20260808,")
    print("     MMFF94 with UFF fallback, 0.75 A pruning, tautomer enumeration, Gasteiger charges")
    print("     Scientific implication: samples plausible pH-dependent chemistry and diverse starting geometries under one recorded policy.")
    print("  2) Custom - review and set every ligand-ensemble option")
    print("     Scientific implication: changes which chemical states or starting conformations can enter docking; justify deviations.")
    choice = input("Select [1]: ").strip() or "1"
    if choice == "1":
        return
    if choice != "2":
        raise SystemExit("Choose ligand ensemble configuration 1 or 2")

    def number(prompt, current, cast, minimum=None):
        raw = input(f"{prompt} [{current}]: ").strip()
        try:
            value = current if not raw else cast(raw)
        except ValueError:
            raise SystemExit(f"{prompt} must be numeric") from None
        if minimum is not None and value < minimum:
            raise SystemExit(f"{prompt} must be at least {minimum}")
        return value

    print("pH controls which protonation and tautomer states are considered plausible; it can change charge and interactions.")
    args.ph = number("Ligand-state pH", args.ph, float, 0.0)
    print("More conformers broaden starting-geometry coverage; they do not represent independent chemical states.")
    args.conformers = number("Conformers retained per chemical state", args.conformers, int, 1)
    if mode == "control":
        args.conformers_override = args.conformers
        print("This overrides the conformer count in the calibration tier; seeds and search depth remain tier-controlled.")
    print("The base seed changes reproducible random starting geometries, not the molecular model or scoring function.")
    args.base_seed = number("Deterministic base seed", args.base_seed, int, 0)
    print("Force field for conformer relaxation:")
    print("  1) MMFF94 (recommended) — broad small-molecule parameterization")
    print("  2) MMFF94s — MMFF94 variant tuned toward static structures")
    print("  3) UFF — broader element coverage but generally less specialized for drug-like molecules")
    print("  Scientific implication: this affects starting conformer geometry, not Vina's docking score.")
    args.forcefield = {"1": "mmff94", "2": "mmff94s", "3": "uff"}.get(input("Select [1]: ").strip() or "1")
    if not args.forcefield:
        raise SystemExit("Choose force field 1, 2, or 3")
    print("RMSD pruning removes geometrically redundant conformers; a larger threshold preserves less starting-shape diversity.")
    args.rmsd_prune = number("Conformer RMSD pruning threshold in Angstroms", args.rmsd_prune, float, 0.0)
    print("Tautomer enumeration tests alternative hydrogen/bond-order arrangements that can change donors, acceptors, and charge.")
    args.skip_tautomers = input("Enumerate plausible tautomers? [Y/n]: ").strip().lower() in {"n", "no"}
    print("The charge model affects electrostatic atom typing used in preparation and can alter predicted pose ranking.")
    args.charge_model = input(f"Ligand charge model [{args.charge_model}]: ").strip() or args.charge_model
    if mode == "exploratory":
        print("Additional seeds test stochastic repeatability; they increase sampling evidence without changing the scientific model.")
        args.seeds = number("Independent docking seeds", args.seeds, int, 1)
    print(
        f"Selected ensemble: pH {args.ph}; {args.conformers} conformers/state; {args.forcefield}; "
        f"RMSD prune {args.rmsd_prune} A; tautomers {'off' if args.skip_tautomers else 'on'}; "
        f"base seed {args.base_seed}; charge model {args.charge_model}.\n"
    )


def graphical_chooser_available():
    if platform.system() == "Darwin":
        return bool(shutil.which("osascript"))
    if platform.system() == "Linux" and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        if shutil.which("zenity"):
            return True
        try:
            import tkinter as tk
        except ImportError:
            return False
        try:
            probe = tk.Tk()
            probe.withdraw()
            probe.destroy()
            return True
        except tk.TclError:
            return False
    return False


def choose_path_graphically(prompt, folder=False, sdf=False):
    """Use Finder on macOS or Zenity/GTK with a Tk fallback on Linux."""
    if platform.system() == "Darwin" and shutil.which("osascript"):
        chooser = "choose folder" if folder else "choose file"
        script = f'POSIX path of ({chooser} with prompt "{prompt}")'
        result = subprocess.run(["osascript", "-e", script], text=True, capture_output=True, check=False)
        if result.returncode != 0:
            if "User canceled" in result.stderr or "-128" in result.stderr:
                raise SystemExit("Finder selection cancelled")
            raise SystemExit(f"Finder could not select the requested input: {result.stderr.strip()}")
        selected_text = result.stdout.strip()
    elif platform.system() == "Linux" and shutil.which("zenity"):
        command = ["zenity", "--file-selection", f"--title={prompt}"]
        if folder:
            command.append("--directory")
        if sdf:
            command.extend(["--file-filter=Ligand files | *.sdf *.mol *.SDF *.MOL", "--file-filter=All files | *"])
        result = subprocess.run(command, text=True, capture_output=True, check=False)
        if result.returncode != 0:
            if result.returncode == 1:
                raise SystemExit("Graphical file selection cancelled")
            raise SystemExit(f"Zenity could not select the requested input: {result.stderr.strip()}")
        selected_text = result.stdout.strip()
    elif graphical_chooser_available():
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        try:
            root.attributes("-topmost", True)
            if folder:
                selected_text = filedialog.askdirectory(title=prompt, mustexist=True)
            else:
                filetypes = [("Ligand files (SDF/MOL)", "*.sdf *.mol *.SDF *.MOL"), ("All files", "*")] if sdf else [("All files", "*")]
                selected_text = filedialog.askopenfilename(title=prompt, filetypes=filetypes)
        finally:
            root.destroy()
        if not selected_text:
            raise SystemExit("Graphical file selection cancelled")
    else:
        raise SystemExit("A graphical file chooser is unavailable; use the manual-path option instead")
    selected = Path(selected_text).expanduser().resolve()
    if folder and not selected.is_dir():
        raise SystemExit(f"Selection is not a readable folder: {selected}")
    if not folder and not selected.is_file():
        raise SystemExit(f"Selection is not a readable file: {selected}")
    return selected


def choose_file_with_finder():
    """Open the native macOS file chooser and return its POSIX path."""
    return choose_path_graphically("Choose the experimental-complex PDB file")


def choose_sdf_with_finder():
    """Compatibility entry point for the native SDF/MOL ligand chooser."""
    selected = choose_path_graphically("Choose the compound SDF or MOL file", sdf=True)
    if selected.suffix.lower() not in {".sdf", ".mol"}:
        raise SystemExit(f"Selected ligand file must end in .sdf or .mol: {selected}")

    print(f"Selected compound file: {selected}")
    return selected


def choose_ligand_source():
    """Choose one SDF/MOL graphically or enter a portable file/directory path."""
    graphical_available = graphical_chooser_available()
    print("Choose the compound input:")
    if graphical_available:
        print("  1) Choose an SDF or MOL file graphically")
        print("  2) Enter an exact SDF or MOL file path")
        print("  3) Enter an SDF/MOL directory path for batch docking")
    else:
        print("  1) Enter an exact SDF or MOL file path")
        print("  2) Enter an SDF/MOL directory path for batch docking")
    choice = input("Select [1]: ").strip() or "1"
    if graphical_available and choice == "1":
        return choose_sdf_with_finder()
    file_choice = "2" if graphical_available else "1"
    directory_choice = "3" if graphical_available else "2"
    if choice == file_choice:
        value = input("Exact compound SDF or MOL path: ").strip()
        if not value:
            raise SystemExit("No compound file path entered")
        selected = Path(value).expanduser().resolve()
        if not selected.is_file() or selected.suffix.lower() not in {".sdf", ".mol"}:
            raise SystemExit(f"Selected ligand input is not a readable SDF or MOL file: {selected}")
        return selected
    if choice == directory_choice:
        value = input("Directory containing SDF or MOL files: ").strip()
        if not value:
            raise SystemExit("No ligand directory path entered")
        selected = Path(value).expanduser().resolve()
        from docking_universal.services.ligand_input import ligand_input_files
        try:
            ligand_input_files(selected)
        except (FileNotFoundError, ValueError) as exc:
            raise SystemExit(str(exc)) from None
        if not selected.is_dir():
            raise SystemExit(f"Ligand directory does not exist: {selected}")
        return selected
    valid = "1, 2, or 3" if graphical_available else "1 or 2"
    raise SystemExit(f"Invalid compound input selection; choose {valid}")


def choose_path_with_finder(prompt, folder=False):
    """Open a macOS file or folder chooser and return the selected POSIX path."""
    return choose_path_graphically(prompt, folder=folder)


def approved_protocols_under(path):
    """Return reusable protocol records beneath a selected control or study folder."""
    path = path.expanduser().resolve()
    candidates = [path] if path.is_file() else sorted(path.glob("**/protocol.json")) if path.is_dir() else []
    return [candidate for candidate in candidates if protocol_allows_screening(candidate)]


def materialize_protocol(path):
    path = path.expanduser().resolve()
    if path.suffix.lower() == ".duprotocol":
        source_name = path.name
        try:
            path = extract_bundle(path)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            raise SystemExit(f"Invalid Docking Universal protocol bundle: {exc}") from None
        print(f"Verified portable protocol bundle: {path}")
        (path.parent.parent / ".source_protocol_filename").write_text(source_name + "\n")
    return path


def protocol_source_filename(path):
    """Recover the selected bundle name after materialization, or protocol.json."""
    path = Path(path).expanduser().resolve()
    sidecar = path.parent.parent / ".source_protocol_filename"
    if sidecar.is_file():
        recorded = sidecar.read_text().strip()
        if recorded:
            return Path(recorded).name
    return path.name


def retain_materialized_protocol(path, study, *, allow_verified_existing=False):
    """Keep a verified bundle's relative inputs after temporary files are purged.

    Raw JSON protocols keep their existing source-relative interpretation. Only
    the bounded, extracted bundle tree is copied, never an arbitrary parent.
    """
    path = Path(path).resolve()
    marker = path.parent.parent / '.source_protocol_filename'
    manifest = path.parent.parent / 'bundle_manifest.json'
    if not marker.is_file() or not manifest.is_file():
        return path
    destination = Path(study) / 'inputs' / 'locked_protocol'
    if destination.exists() and not allow_verified_existing:
        raise ValueError('Retained protocol destination already exists')
    if not destination.exists():
        shutil.copytree(path.parent, destination)
    for source in path.parent.rglob('*'):
        if source.is_file() and sha256(source) != sha256(destination / source.relative_to(path.parent)):
            raise ValueError('Retained protocol copy failed verification')
    (destination.parent / '.source_protocol_filename').write_text(marker.read_text())
    return destination / path.name


def offer_protocol_control(reason):
    """Explain why screening cannot start and offer scientifically distinct paths."""
    print(reason)
    print("Approved screening requires a protocol produced by a passing bound-ligand control.")
    print("You do not need to run prepare separately; the control workflow prepares the receptor and site.")
    print("If no bound-ligand control is possible, exploratory docking can prepare fpocket cavities without creating approval.")
    print("  1) Run a bound-ligand control now to generate and validate a protocol")
    print("  2) Continue as explicitly uncalibrated exploratory docking")
    print("  3) Stop without docking")
    answer = input("Select [3]: ").strip() or "3"
    if answer == "1":
        raise StartControlRequested
    if answer == "2":
        raise StartExploratoryRequested
    if answer != "3":
        raise SystemExit("Choose 1, 2, or 3")
    raise SystemExit("Screening stopped; no approved protocol was selected.")


def choose_approved_protocol_from(path):
    """Validate or disambiguate approved protocols found at a file/folder selection."""
    path = path.expanduser().resolve()
    if not path.exists():
        offer_protocol_control(f"Protocol does not exist: {path}")
    if path.is_file() and path.suffix.lower() == ".duprotocol":
        path = materialize_protocol(path)
    protocols = approved_protocols_under(path)
    if not protocols:
        offer_protocol_control(
            f"No approved Docking Universal protocol.json was found at: {path}\n"
            "Any retained protocol there failed or lacks passing sampling, ranking, "
            "and independent-seed criteria."
        )
    if len(protocols) == 1:
        selected = protocols[0]
    else:
        print("Reusable protocols found:")
        for index, protocol_path in enumerate(protocols, start=1):
            record = read_json(protocol_path) or {}
            parameters = record.get("parameters", {})
            print(
                f"  {index}) {protocol_type_label(protocol_type(record))} / {record.get('engine', 'unknown')} - "
                f"{len(parameters.get('seeds', []))} seeds, exhaustiveness {parameters.get('exhaustiveness', 'NA')}\n"
                f"     {protocol_path}"
            )
        choice = input("Select reusable protocol [1]: ").strip() or "1"
        try:
            selected = protocols[int(choice) - 1]
        except (ValueError, IndexError):
            raise SystemExit(f"Choose a reusable protocol from 1 to {len(protocols)}") from None
    print(f"Selected reusable protocol: {selected}")
    return selected.resolve()


def choose_approved_protocol():
    """Resume screening from a reusable control or exploratory protocol."""
    graphical_available = graphical_chooser_available()
    print("Choose the portable protocol to reuse:")
    if graphical_available:
        print("  1) Choose a .duprotocol bundle or protocol.json graphically")
        print("  2) Choose its completed control/study folder graphically")
        print("  3) Enter an exact protocol.json path")
        print("  4) Enter a control/study folder path")
    else:
        print("  1) Enter an exact protocol.json path")
        print("  2) Enter a control/study folder path")
    choice = input("Select [1]: ").strip() or "1"
    if graphical_available and choice == "1":
        return choose_approved_protocol_from(
            choose_path_with_finder("Choose the reusable .duprotocol bundle or protocol.json")
        )
    if graphical_available and choice == "2":
        return choose_approved_protocol_from(
            choose_path_with_finder("Choose the completed control or study folder", folder=True)
        )
    file_choice = "3" if graphical_available else "1"
    folder_choice = "4" if graphical_available else "2"
    if choice == file_choice:
        value = input("Exact reusable protocol.json path: ").strip()
        if not value:
            raise SystemExit("No protocol path entered")
        return choose_approved_protocol_from(Path(value))
    if choice == folder_choice:
        value = input("Control or study folder path: ").strip()
        if not value:
            raise SystemExit("No control/study folder path entered")
        return choose_approved_protocol_from(Path(value))
    valid = "1, 2, 3, or 4" if graphical_available else "1 or 2"
    raise SystemExit(f"Invalid reusable-protocol selection; choose {valid}")


def print_selected_protocol(record):
    """Show the scientific identity of a protocol before interactive reuse."""
    selected_type = protocol_type(record)
    print("Selected protocol:")
    print(f"  Target: {record.get('target', 'not recorded')}")
    print(f"  Protocol type: {protocol_type_label(selected_type)}")
    print(f"  Evidence basis: {record.get('evidence_basis', 'not recorded by this older protocol')}")
    print(f"  Screening authority: {record.get('screening_authority', 'control approval')}")
    print(f"  Created: {str(record.get('created_utc', 'not recorded by this older protocol'))[:10]}")
    print(f"  Docking box: {Path(record.get('locked_inputs', {}).get('box', 'not recorded')).name}")
    warning = protocol_removal_warning(record)
    if warning:
        print(f"  WARNING: {warning}")
    from docking_universal.services.receptor_model_history import normalize_preparation
    reference_review = normalize_preparation(record.get('receptor_preparation')).get('site_reference_review')
    if reference_review:
        print('  WARNING: ' + reference_review['warning'])


def removal_warning_from_preparation(preparation):
    """Return a persistent warning for an explicitly altered receptor model."""
    from docking_universal.services.receptor_model_history import normalize_preparation
    preparation = normalize_preparation(preparation)
    if not preparation.get("user_approved_component_removal") and not preparation.get('receptor_modification_warning'):
        return None
    warning = preparation.get("receptor_modification_warning") or build_receptor_modification_warning(
        preparation.get("user_approved_removed_components") or []
    )
    summary = warning['summary']
    if warning.get('severity') == 'high' and 'high-severity' not in summary.lower():
        return 'High-severity receptor-model warning: ' + summary
    return summary


def protocol_removal_warning(record):
    return removal_warning_from_preparation((record or {}).get("receptor_preparation", {}))


def study_removal_warning(study):
    manifests = sorted(study.glob("preparation/**/receptor/user_approved_component_removal.tsv"))
    if not manifests:
        return None
    with manifests[0].open(newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter="\t"))
    return removal_warning_from_preparation({
        "user_approved_component_removal": True,
        "user_approved_removed_components": rows,
    })


def choose_complex_source():
    """Ask explicitly whether the experimental complex is remote or local."""
    graphical_available = graphical_chooser_available()
    print("Choose the experimental-complex source:")
    print("  1) Download a canonical structure from RCSB using its PDB ID")
    if graphical_available:
        print("  2) Choose a local PDB file graphically")
    else:
        print("  2) Choose a local PDB file (graphical chooser unavailable)")
    print("  3) Enter an exact local PDB path")
    choice = input("Select [1]: ").strip() or "1"
    if choice == "1":
        pdb_id = input("Four-character PDB ID (example: 1HVR): ").strip()
        if not re.fullmatch(r"(?i)[0-9][A-Za-z0-9]{3}", pdb_id):
            raise SystemExit("A PDB ID must contain four characters and begin with a number")
        return Path(pdb_id.upper())
    if graphical_available and choice == "2":
        return choose_file_with_finder()
    if choice == "3":
        local_path = input("Exact local experimental-complex PDB path: ").strip()
        if not local_path:
            raise SystemExit("No local PDB path entered")
        return Path(local_path).expanduser().resolve()
    raise SystemExit("Invalid experimental-complex source selection; choose 1, 2, or 3")


def download_pdb_entry(pdb_id, destination):
    """Retain deposited mmCIF through the shared acquisition boundary."""
    from docking_universal.services.rcsb import download_pdb_entry as acquire
    return acquire(pdb_id, destination)


def validate_complex_pdb(path):
    """Reject a mislabeled or coordinate-free local selection early."""
    if path.suffix.lower() in {".cif", ".mmcif"}:
        from docking_universal.services.structure_input import normalize_structure_input
        normalized = normalize_structure_input(path, path.parent / ".docking-universal-inputs")
        os.environ["DOCKING_UNIVERSAL_SOURCE_MMCIF"] = str(normalized.source_path)
        os.environ["DOCKING_UNIVERSAL_STRUCTURE_METADATA"] = str(normalized.metadata_path)
        return normalized.engine_pdb_path
    if path.suffix.lower() != ".pdb":
        raise SystemExit(f"Selected structure must be a .pdb file: {path}")
    with path.open("rb") as handle:
        sample = handle.read(2 * 1024 * 1024)
    if b"ATOM  " not in sample and b"HETATM" not in sample:
        raise SystemExit(f"Selected PDB contains no ATOM or HETATM coordinate records: {path}")
    return path


def import_local_pdb(path, destination):
    """Copy a selected local input into the study and record its provenance."""
    destination.mkdir(parents=True, exist_ok=True)
    source = path.resolve()
    target = destination / source.name
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    if target.exists() and target.resolve() != source:
        target_hash = hashlib.sha256(target.read_bytes()).hexdigest()
        if target_hash != source_hash:
            suffix = 2
            while (destination / f"{source.stem}_local_{suffix}{source.suffix}").exists():
                suffix += 1
            target = destination / f"{source.stem}_local_{suffix}{source.suffix}"
    if target.resolve() != source:
        shutil.copy2(source, target)
    provenance = {
        "source_type": "local_file",
        "original_path": str(source),
        "imported_utc": datetime.now(timezone.utc).isoformat(),
        "sha256": source_hash,
        "file": str(target.resolve()),
    }
    (destination / f"{target.stem}_provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
    print(f"Imported local PDB into study: {target}")
    return target.resolve()


def inspect_pdb_compounds(path, output=None):
    """Inventory every exact HETATM group and explain candidate classification."""
    modified = set()
    groups = {}
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("MODRES"):
            name = line[12:15].strip()
            if name:
                modified.add(name)
        elif line.startswith("HETATM"):
            name = line[17:20].strip() or "UNK"
            chain = line[21:22].strip() or "_"
            residue = line[22:26].strip() or "?"
            key = (name, chain, residue)
            groups[key] = groups.get(key, 0) + 1
    inventory = []
    for (name, chain, residue), count in sorted(groups.items()):
        if name in modified:
            classification, reason = "polymer_modification", "MODRES-declared part of the receptor"
        elif name in COMMON_ADDITIVES:
            classification, reason = "solvent_or_additive", "common solvent/crystallization additive"
        elif name in COMMON_IONS:
            classification, reason = "ion_or_metal", "common ion/metal; not an organic control ligand"
        elif count < 10:
            classification, reason = "small_hetero_group", "fewer than 10 atoms; excluded from automatic ligand candidates"
        else:
            classification, reason = "ligand_candidate", "eligible for user identity and chemistry review"
        inventory.append({
            "id": f"{name}:{chain}:{residue}", "resname": name, "chain": chain,
            "residue_number": residue, "atom_count": count,
            "classification": classification, "reason": reason,
        })
    print("\nPDB compound inventory")
    print("  HETATM records are possible non-protein components; they are not automatically assumed to be ligands.")
    if not inventory:
        print("  No HETATM groups found. A ligand-free cavity search is required.")
    else:
        candidates_list = [item for item in inventory if item["classification"] == "ligand_candidate"]
        print("  Eligible ligand candidates (exact instances):")
        if candidates_list:
            for item in candidates_list:
                print(f"    - {item['id']:<16} {item['atom_count']:>3} atoms  {item['reason']}")
        else:
            print("    - none")
        excluded = {}
        for item in inventory:
            if item["classification"] == "ligand_candidate":
                continue
            key = (item["resname"], item["classification"], item["reason"])
            summary = excluded.setdefault(key, {"instances": 0, "atoms": 0})
            summary["instances"] += 1
            summary["atoms"] += item["atom_count"]
        if excluded:
            print("  Excluded hetero groups (summarized):")
            for (name, classification, reason), summary in sorted(excluded.items()):
                print(
                    f"    - {name:<4} {summary['instances']:>3} instance(s), {summary['atoms']:>4} atoms  "
                    f"{classification}: {reason}"
                )
    candidates = sum(item["classification"] == "ligand_candidate" for item in inventory)
    print(f"  Summary: {len(inventory)} exact hetero groups; {candidates} ligand candidate(s).")
    print("  Candidate status is a screening heuristic. Confirm biological relevance before ligand-centered docking.\n")
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps({"source_pdb": str(path), "groups": inventory}, indent=2) + "\n")
        print(f"  Inventory saved: {output}\n")
    return inventory


def require_complex_path(value, project, destination, non_interactive=False, allow_download=False):
    """Resolve an exact local path or a canonical four-character PDB ID.

    A bare ID never searches generated project files: prepared receptors and
    copied coordinates can share the accession filename but are not equivalent
    to the archived experimental entry required by a control.
    """
    requested_name = value.name
    bare_id_match = re.fullmatch(r"(?i)([0-9][A-Za-z0-9]{3})", requested_name)
    if bare_id_match:
        pdb_id = bare_id_match.group(1).upper()
        cached = destination / f"{pdb_id}.cif"
        if not cached.is_file():
            cached = destination / f"{pdb_id}.pdb"
        if cached.is_file():
            print(f"Using study-cached RCSB entry: {cached}")
            return cached
        if non_interactive:
            if allow_download:
                return download_pdb_entry(pdb_id, destination)
            raise SystemExit(
                f"PDB ID {pdb_id} is not cached in this study. Add --download-pdb "
                "to authorize an RCSB download, or provide an exact local file path."
            )
        answer = input(f"Download canonical {pdb_id}.pdb from RCSB PDB? [Y/n]: ").strip().lower()
        if answer in {"", "y", "yes"}:
            return download_pdb_entry(pdb_id, destination)
        replacement = input("Exact local experimental-complex PDB path: ").strip()
        if not replacement:
            raise SystemExit("No complex PDB selected")
        replacement_path = Path(replacement).expanduser().resolve()
        if not replacement_path.is_file():
            raise SystemExit(f"Complex PDB not found: {replacement_path}")
        return replacement_path

    candidate = value.expanduser().resolve()
    if candidate.is_file():
        return candidate
    message = [
        f"Complex PDB not found: {candidate}",
        "The local-file option requires an exact path and will not guess among generated PDB copies.",
    ]
    if non_interactive:
        raise SystemExit("\n".join(message))
    print("\n".join(message), file=sys.stderr)
    replacement = input("Enter the exact local experimental-complex PDB path again: ").strip()
    if not replacement:
        raise SystemExit("No complex PDB selected")
    replacement_path = Path(replacement).expanduser().resolve()
    if not replacement_path.is_file():
        raise SystemExit(f"Complex PDB not found: {replacement_path}")
    return replacement_path


def split_compounds(source, destination, selection=None):
    """Write exactly one typed SDF per compound with collision-safe stable IDs."""
    from rdkit import Chem
    from rdkit.Chem import rdMolDescriptors

    source = source.expanduser().resolve()
    from docking_universal.services.ligand_input import ligand_input_files, read_ligand_molecules
    try:
        paths = ligand_input_files(source)
    except (FileNotFoundError, ValueError) as exc:
        raise SystemExit(str(exc)) from None
    selected_rows = None
    if selection is not None:
        from docking_universal.services.ligand_library import selected_library_records
        try:
            reviewed_library, selected = selected_library_records(source, selection)
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
        selected_rows = {}
        for row, molecule in selected:
            selected_rows.setdefault(Path(row["source"]), []).append((row, molecule))
        paths = list(selected_rows)
    destination.mkdir(parents=True, exist_ok=True)
    compounds = []
    used = set()
    for path in paths:
        source_rows = None
        if selected_rows is not None:
            source_rows = selected_rows[path]
            molecules = [molecule for _row, molecule in source_rows]
        try:
            if source_rows is None:
                molecules = read_ligand_molecules(path)
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
        if not molecules:
            raise SystemExit(f"No readable molecules in {path}")
        for index, molecule in enumerate(molecules, start=1):
            raw_name = molecule.GetProp("_Name").strip() if molecule.HasProp("_Name") else ""
            from docking_universal.services.compound_identity import compound_display_name
            source_name = compound_display_name(molecule, path, len(compounds) + 1)
            compound_name = (source_rows[index - 1][0].get('display_name_override', source_name)
                             if source_rows is not None else source_name)
            base = safe_id(
                raw_name or source_name
                or (path.stem if len(molecules) == 1 else f"{path.stem}_{index}")
            )
            identifier = base
            suffix = 2
            while identifier.lower() in used:
                identifier = f"{base}_{suffix}"
                suffix += 1
            used.add(identifier.lower())
            output = destination / f"{identifier}.sdf"
            molecule.SetProp("_Name", compound_name or identifier)
            molecule.SetProp("DockingUniversal_CompoundName", compound_name or identifier)
            molecule.SetProp("DockingUniversal_CompoundID", identifier)
            writer = sdf_writer(output)
            writer.write(molecule)
            writer.close()
            compounds.append({
                "compound_id": identifier,
                "compound_name": compound_name or identifier,
                "input": str(output),
                "source": str(path),
                "formula": rdMolDescriptors.CalcMolFormula(molecule),
                "formal_charge": Chem.GetFormalCharge(molecule),
                "heavy_atoms": molecule.GetNumHeavyAtoms(),
                "isomeric_smiles": Chem.MolToSmiles(Chem.RemoveHs(molecule), isomericSmiles=True),
            })
            if source_rows is not None:
                row = source_rows[index - 1][0]
                compounds[-1].update(source_record=row["source_record"],
                                     source_sha256=row["source_sha256"], record_id=row["record_id"])
                if row.get('display_name_override'):
                    compounds[-1]['user_display_name'] = row['display_name_override']
                for key in ('source_row', 'source_sheet', 'source_smiles'):
                    if key in row:
                        compounds[-1][key] = row[key]
                if 'column_mapping' in reviewed_library:
                    compounds[-1]['column_mapping'] = reviewed_library['column_mapping']
    if selection is not None:
        selected_ids = set(selection["record_ids"])
        for row in reviewed_library["records"]:
            row["selected_for_docking"] = row["record_id"] in selected_ids
        (destination.parent / "ligand_library_review.json").write_text(
            json.dumps(reviewed_library, indent=2) + "\n")
    return compounds


def report_compound_library(compounds, output):
    """Show and retain every compound accepted from the supplied library."""
    print("\nCompound library inventory")
    print("  Each accepted molecule is one compound with an isolated result folder; reviewed tables retain original row/column provenance.")
    for index, compound in enumerate(compounds, start=1):
        smiles = compound["isomeric_smiles"]
        display_smiles = smiles if len(smiles) <= 72 else smiles[:69] + "..."
        print(
            f"  {index}) {compound['compound_name']} [{compound['compound_id']}]\n"
            f"     formula={compound['formula']}  charge={compound['formal_charge']:+d}  "
            f"heavy_atoms={compound['heavy_atoms']}\n"
            f"     SMILES={display_smiles}"
        )
    print(f"  Total compounds accepted: {len(compounds)}\n")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({"compound_count": len(compounds), "compounds": compounds}, indent=2) + "\n")
    print(f"  Inventory saved: {output}\n")


def discover_preparation(root, interactive=True, defer_box_selection=False):
    """Locate prepared receptor, ligand candidates, and retained docking boxes."""
    prep_roots = sorted(root.glob("*_receptor_prep"))
    if len(prep_roots) != 1:
        raise SystemExit(f"Expected one receptor-preparation folder under {root}; found {len(prep_roots)}")
    prep = prep_roots[0]
    receptor_pdbqt = next(iter(sorted((prep / "receptor").glob("*.pdbqt"))), None)
    receptor_pdb = next(iter(sorted((prep / "receptor").glob("*.pdb"))), None)
    boxes = sorted((prep / "cavity").glob("*.conf"))
    if not receptor_pdbqt or not receptor_pdb or not boxes:
        raise SystemExit("Preparation did not produce receptor PDB/PDBQT and a docking box")
    if defer_box_selection:
        return receptor_pdb, receptor_pdbqt, boxes
    if len(boxes) > 1:
        print("Prepared docking boxes:")
        for index, box in enumerate(boxes, start=1):
            print(f"  {index}) {box.name}")
        choice = input("Select box [1]: ").strip() or "1" if interactive else "1"
        box = boxes[int(choice) - 1]
    else:
        box = boxes[0]
    return receptor_pdb, receptor_pdbqt, box


def read_cluster_rows(compound_dir):
    """Read one-site legacy output or aggregate independently clustered sites."""
    tables = [compound_dir / "pose_analysis" / "cluster_summary.csv"]
    tables += sorted(compound_dir.glob("site_*/pose_analysis/cluster_summary.csv"))
    rows = []
    for table in tables:
        if not table.is_file():
            continue
        site_match = re.search(r"site_(\d+)", str(table))
        with table.open(newline="") as handle:
            for row in csv.DictReader(handle):
                rows.append({"docking_site": site_match.group(1) if site_match else "1", **row})
    return rows

def protocol_allows_screening(protocol_path):
    """Return True when a control or exploratory protocol authorizes reuse."""
    protocol = read_json(protocol_path)
    if not isinstance(protocol, dict):
        return False

    if protocol.get("schema_name") != "docking-universal-protocol" or protocol.get("schema_version") != 1:
        return False
    kind = protocol_type(protocol)
    if kind != CONTROL_VALIDATED:
        return protocol_can_screen(protocol)
    acceptance = protocol.get("acceptance", {})
    return protocol_can_screen(protocol) and all(
        acceptance.get(key) is True
        for key in ("sampling_pass", "ranking_pass", "seed_requirement_pass")
    )
def read_json(path):
    """Return a JSON object when a retained workflow artifact is available."""
    try:
        return json.loads(path.read_text()) if path.is_file() else None
    except (OSError, json.JSONDecodeError):
        return None


def relative_to_study(path, study):
    """Use readable relative locations in a self-contained study report."""
    try:
        return str(Path(path).resolve().relative_to(study.resolve()))
    except (ValueError, OSError):
        return str(path)


def receptor_preparation_summary(study):
    """Summarize the observed or protocol-carried receptor preparation path."""
    from docking_universal.services.receptor_model_history import recorded_backend_summary
    # The GUI control can use a prepared receptor from outside its report root.
    # Its own protocol identifies the receptor that was actually scored.
    for path in sorted(study.glob("control/04_redocking/*/*/protocol.json")):
        protocol = read_json(path)
        if not isinstance(protocol, dict) or protocol.get("schema_name") != "docking-universal-protocol":
            continue
        preparation = protocol.get("receptor_preparation")
        if isinstance(preparation, dict):
            recorded = preparation.get("path")
            if isinstance(recorded, str) and recorded.strip():
                return recorded
    for receptor in sorted(study.glob("preparation/**/receptor")):
        recorded_backend = recorded_backend_summary(receptor / "ccd_modification_audit.json")
        if recorded_backend:
            return recorded_backend
    post_fix_logs = sorted(study.glob("preparation/**/receptor/receptor_after_pdbfixer.log"))
    removal_logs = [path for path in sorted(study.glob("preparation/**/receptor/receptor_user_approved_removal.log")) if path.stat().st_size]
    adfr_logs = [path for path in sorted(study.glob("preparation/**/receptor/receptor_adfr_fallback.log")) if path.stat().st_size]
    if adfr_logs:
        return "legacy ADFRsuite fallback after Meeko rejected a linked deposited component"
    if removal_logs:
        return "user-approved removal of unmatched receptor components after safe preparation fallbacks failed"
    if post_fix_logs:
        return "conservative PDBFixer repair followed by strict Meeko"
    if list(study.glob("preparation/**/receptor")):
        return "strict Meeko succeeded; PDBFixer was not needed"
    for manifest_path in sorted(study.glob("compounds/*/screen_manifest.json")):
        screen_manifest = read_json(manifest_path) or {}
        protocol_path = Path(str(screen_manifest.get("protocol", ""))).expanduser()
        protocol = read_json(protocol_path) or {}
        recorded = protocol.get("receptor_preparation", {}).get("path")
        if recorded:
            return f"reused control protocol: {recorded}"
    return "not recorded; a prepared receptor may have been supplied directly"


def write_run_details(study, manifest, compounds, report_dir):
    """Consolidate retained run decisions into one human-readable Markdown record."""
    lines = [
        f"# Run details: {manifest['study_name']}", "",
        "This document consolidates the run configuration and retained provenance. "
        "Raw tool output remains in the stage-specific logs and manifests.", "",
        "## Study status", "",
        f"- Workflow: `{manifest['workflow']}`",
        f"- Scientific status: `{manifest['study_status']}`",
        f"- Completion status: `{manifest.get('completion_status', 'UNKNOWN')}`",
        f"- Created: `{manifest.get('created_utc', 'unknown')}`", "",
        "## Receptor preparation", "",
        f"- Path: {receptor_preparation_summary(study)}",
        "- Policy: strict Meeko first; conservative PDBFixer repair only after rejection; documented Meeko retries; then a narrow ADFRsuite fallback only for Meeko-diagnosed linked deposited components.", "",
        "## Scientific model", "",
        "- Rigid receptor: receptor coordinates are fixed during docking.",
        "- Ligands: chemical states/conformers are prepared independently; input 3D coordinates are not used to seed the default ensemble.",
        "- Scores: ranking outputs, not measured binding free energies.",
    ]
    if manifest["study_status"] == "EXPLORATORY_NO_CONTROL":
        lines += ["- **Warning:** no approved target-specific pose-recovery control was available; poses are exploratory hypotheses."]
    elif manifest["study_status"] == "CONTROL_APPROVED":
        lines += ["- Protocol transfer: only the locked receptor/box and recorded settings were used for screening."]
    lines += ["", "## Input discovery", ""]
    pdb_inventory = read_json(study / "inputs" / "pdb_compound_inventory.json")
    if pdb_inventory:
        lines += [f"PDB inventory: `{relative_to_study(study / 'inputs' / 'pdb_compound_inventory.json', study)}`", ""]
        lines += ["| PDB group | Atoms | Classification | Reason |", "| --- | ---: | --- | --- |"]
        for item in pdb_inventory.get("groups", []):
            lines.append(f"| {item['id']} | {item['atom_count']} | {item['classification']} | {item['reason']} |")
    else:
        lines += ["No raw-PDB compound inventory was needed because prepared receptor/box inputs were supplied."]
    library_inventory = read_json(study / "inputs" / "compound_library_inventory.json")
    if library_inventory:
        lines += ["", "Compound-library inventory: `inputs/compound_library_inventory.json`", ""]
        lines += ["| Compound | Formula | Charge | Heavy atoms | Isomeric SMILES |", "| --- | --- | ---: | ---: | --- |"]
        for item in library_inventory.get("compounds", []):
            lines.append(
                f"| {item['compound_name']} (`{item['compound_id']}`) | {item['formula']} | "
                f"{item['formal_charge']:+d} | {item['heavy_atoms']} | `{item['isomeric_smiles']}` |"
            )
    lines += ["", "## Run configuration", ""]
    lines += [
        f"- Pose analysis: `{manifest.get('analysis', 'control-specific')}`",
        f"- Representative clusters requested: `{manifest.get('representatives', 'control-specific')}`",
        f"- Clustering cutoff: `{manifest.get('cluster_rmsd_angstrom', 'control-specific')}` Å",
    ]
    for compound in compounds:
        compound_dir = study / "compounds" / compound["compound_id"]
        screen_manifest = read_json(compound_dir / "screen_manifest.json")
        failure = read_json(compound_dir / "failure.json")
        lines += ["", f"### {compound['compound_name']} (`{compound['compound_id']}`)", ""]
        if screen_manifest:
            lines += [
                f"- Workflow: `{screen_manifest.get('workflow')}`",
                f"- Engine: `{screen_manifest.get('engine')}`",
                f"- Independent seeds: `{', '.join(map(str, screen_manifest.get('seeds', [])))}`",
                f"- Planned docking jobs: `{screen_manifest.get('docking_job_count')}`",
                f"- Ligand input: `{relative_to_study(screen_manifest.get('ligand', ''), study)}`",
                f"- Receptor: `{relative_to_study(screen_manifest.get('receptor', ''), study)}`",
                f"- Box: `{relative_to_study(screen_manifest.get('box', ''), study)}`",
            ]
            if screen_manifest.get("docking_site_count", 1) > 1:
                lines.append(f"- Independently docked sites: `{screen_manifest['docking_site_count']}`")
                for region in screen_manifest.get("boxes", []):
                    lines.append(
                        f"  - Site {region.get('site_number')}: `{relative_to_study(region.get('box', ''), study)}`"
                    )
            if screen_manifest.get("protocol"):
                lines.append(f"- Protocol: `{screen_manifest['protocol']}`")
        elif failure:
            lines += [f"- **Failed:** return code `{failure.get('return_code', 'unknown')}`", f"- Detail: {failure.get('message', '')}"]
        else:
            lines += ["- Status: planned or incomplete; no compound execution manifest is available yet."]
    control_manifest = study / "control" / "run_manifest.tsv"
    if control_manifest.is_file():
        lines += ["", "## Bound-ligand control record", "", f"- Control manifest: `{relative_to_study(control_manifest, study)}`"]
        for line in control_manifest.read_text(errors="replace").splitlines():
            key, separator, value = line.partition("\t")
            if separator and key:
                lines.append(f"- {key.replace('_', ' ')}: `{value}`")
        protocols = sorted((study / "control").glob("**/protocol.json"))
        if protocols:
            lines += ["", "### Calibration protocols", ""]
            for protocol_path in protocols:
                protocol = read_json(protocol_path) or {}
                lines.append(
                    f"- `{relative_to_study(protocol_path, study)}` — tier `{protocol.get('calibration_tier', 'unknown')}`, "
                    f"approved `{protocol.get('unknown_docking_allowed', False)}`, "
                    f"strategy `{protocol.get('calibration_strategy', 'not recorded')}`"
                )
    lines += [
        "", "## Output map", "",
        "- `inputs/`: immutable imported/downloaded structures plus inventory records.",
        "- `compounds/`: per-compound preparation, seed runs, scores, clustering, visualizations, and interaction files.",
        "- `report/compound_summary.csv`: compact result table.",
        "- `report/study_summary.json`: machine-readable study summary.",
        "- `report/study_report.md`: readable result summary.",
        "- Stage-specific `run_manifest.tsv`, JSON manifests, and log files retain detailed executable provenance.",
    ]
    output = report_dir / "run_details.md"
    output.write_text("\n".join(lines) + "\n")
    return output


def write_reports(study, manifest, compounds):
    """Write machine-readable and human-readable summaries from retained files."""
    from docking_universal.services import ligand_similarity
    selected_protocol_type = manifest.get("protocol_type")
    exploratory_protocol_label = {
        LIGAND_GUIDED_EXPLORATORY: "Ligand-guided exploratory protocol; pose-recovery performance was not evaluated",
        SITE_GUIDED_EXPLORATORY: "Site-guided exploratory protocol; pose-recovery performance was not evaluated",
    }.get(selected_protocol_type, "Exploratory study; pose-recovery performance was not evaluated")
    rows = []
    pose_rankings = []
    docking_score_guides = []
    from docking_universal import affinity_reference, recovery_report, score_guidance
    protocol = read_json(Path(str(manifest.get('approved_protocol',''))).expanduser()) or {}
    related_control = protocol.get('related_site_control') or manifest.get('related_site_control') or {}
    if related_control:
        exploratory_protocol_label = ('Exploratory protocol; the separate known-ligand control covers only '
                                      + str(related_control.get('tested_box_label') or 'its tested site'))
    engine = protocol.get('engine') or manifest.get('configured_engine')
    for compound in compounds:
        compound_dir = study / "compounds" / compound["compound_id"]
        screen_manifest = compound_dir / "screen_manifest.json"
        clusters = read_cluster_rows(compound_dir)
        retained_screen_manifest = read_json(screen_manifest) or {}
        for site in retained_screen_manifest.get("site_pose_rankings", []):
            pose_rankings.append({"compound": compound["compound_name"], "compound_id": compound["compound_id"], **site})
        selected = [row for row in clusters if row.get("selected") == "yes"]
        def energy_key(row):
            try: return float(row.get('best_energy_kcal_per_mol','inf'))
            except (ValueError,TypeError): return float('inf')
        best = min(clusters,key=energy_key) if clusters else {}
        if best.get("best_energy_kcal_per_mol") not in ("", None):
            docking_score_guides.append(score_guidance.energy_guide(retained_screen_manifest.get("engine") or engine))
        failure = compound_dir / "failure.json"
        if compound.get("run_status"):
            status = compound["run_status"]
        elif screen_manifest.is_file():
            status = "COMPLETED"
        elif failure.is_file():
            status = "FAILED"
        else:
            status = "INCOMPLETE"
        warning = "" if manifest["study_status"] == "CONTROL_APPROVED" else exploratory_protocol_label
        rows.append({
            "compound_id": compound["compound_id"], "compound_name": compound["compound_name"],
            "user_display_name": compound.get('user_display_name', ''),
            "status": status, "cluster_count": len(clusters), "selected_representatives": len(selected),
            "docking_site_count": retained_screen_manifest.get("docking_site_count", 1),
            "best_cluster_energy_kcal_per_mol": best.get("best_energy_kcal_per_mol", ""),
            "best_cluster_seed_support": best.get("seed_support", ""),
            "top_cluster_id": best.get('cluster_id',''),
            "scoring_function": scoring_function_label(retained_screen_manifest.get('engine') or engine),
            "warning": warning,
            "ligand_warning": ligand_similarity.warning_text(retained_screen_manifest.get("ligand_similarity")),
        })
    report_dir = study / "report"
    report_dir.mkdir(exist_ok=True)
    fields = list(rows[0]) if rows else ["compound_id", "status"]
    with (report_dir / "compound_summary.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    preparation_summary = (
        manifest.get("protocol_receptor_preparation_summary")
        or receptor_preparation_summary(study)
    )
    removal_warning = manifest.get("protocol_receptor_modification_warning") or study_removal_warning(study)
    from docking_universal.reproducibility import DOCKING_REPRODUCIBILITY_NOTICE, retained_runtime_context, format_runtime_context
    execution_context = retained_runtime_context(manifest.get('scientific_software'))
    report = {**manifest, "execution_context": execution_context, "receptor_preparation": preparation_summary,
              "receptor_modification_warning": removal_warning, "compounds": rows}
    from docking_universal.services import pose_recovery
    if pose_rankings:
        report["site_pose_rankings"] = pose_rankings
    confidence = pose_recovery.report_rows(report, study)
    confidence_note = recovery_report.introduction(report, confidence)
    if confidence:
        report["pose_recovery"] = {
            "version": pose_recovery.VERSION, "interpretation": confidence_note,
            "by_site": [{k: v for k, v in row.items() if k not in ("version", "pairs", "families")}
                        for row in confidence],
        }
    (report_dir / "study_summary.json").write_text(json.dumps(report, indent=2) + "\n")

    lines = [
        f"# Docking Universal study: {manifest['study_name']}", "",
        f"**Scientific status:** `{manifest['study_status']}`", "",
        f"**Completion status:** `{manifest.get('completion_status', 'UNKNOWN')}`", "",
        f"**Workflow:** {manifest['workflow']}", "",
        f"**Compounds:** {len(rows)}", "",
        "## Receptor preparation", "",
        f"{preparation_summary}. PDBFixer is used only after strict Meeko rejects the filtered receptor.", "",
    ]
    if confidence_note:
        lines += ["## " + pose_recovery.CONTEXT_TITLE, "", confidence_note, ""]
        calibration_sources = pose_recovery.calibration_references(pose_recovery.panels_for(confidence))
        if calibration_sources:
            lines += [" · ".join(f"[{title}]({url})" for title, url in calibration_sources), ""]
    if removal_warning:
        lines += [f"> **Receptor-model warning:** {removal_warning}", ""]
    measured_control = related_control.get('result_summary') or {}
    if measured_control:
        lines += ['## Known-ligand control', '',
                  f"Tested site: {related_control.get('tested_box_label', 'not recorded')}. "
                  f"Lowest energy: {measured_control.get('lowest_energy_kcal_per_mol', 'not recorded')} kcal/mol; "
                  f"RMSD of that pose: {measured_control.get('lowest_energy_pose_rmsd_angstrom', 'not recorded')} Å; "
                  f"closest RMSD: {measured_control.get('lowest_rmsd_angstrom', 'not recorded')} Å. "
                  + ("Other selected sites or receptor states remain exploratory." if related_control.get('untested_box_labels') or related_control.get('untested_receptor_states') else ""), '']
    lines += ['## Reproducibility across systems', '', DOCKING_REPRODUCIBILITY_NOTICE, '',
              format_runtime_context(execution_context), '']
    from docking_universal.services.receptor_model_history import normalize_preparation
    reference_review = normalize_preparation(manifest.get('protocol_receptor_preparation')).get('site_reference_review')
    if reference_review:
        lines += ['> **Reviewed incomplete site reference:** ' + reference_review['warning'], '']
    if manifest["study_status"] == "EXPLORATORY_NO_CONTROL":
        lines += ["> **Exploratory result:** no approved bound-ligand pose-recovery control was available. Generated poses and scores are hypotheses for structural review.", ""]
    configured = protocol.get('parameters') or manifest.get('configured_docking_parameters') or {}
    settings_rows = protocol_summary_rows(engine,{},configured) if engine in {'vina','qvinaw','adgpu','gnina'} else []
    overview = compound_overview_rows([{
        'name':row['compound_name'],'best_energy_kcal_per_mol':row['best_cluster_energy_kcal_per_mol'],
        'scoring_function':row['scoring_function'],'top_cluster':row['top_cluster_id'],
        'cluster_count':row['cluster_count'],'status':row['status'],
    } for row in rows],engine)
    def markdown_row(values):
        return '| ' + ' | '.join(str(value).replace('|','\\|').replace('\n',' ') for value in values) + ' |'
    if settings_rows:
        lines += ['## Configured docking protocol','',markdown_row(settings_rows[0]),'| --- | --- |']
        lines += [markdown_row(row) for row in settings_rows[1:]]
        lines.append('')
    lines += ["## Compound results", "",markdown_row(overview[0]),'| --- | ---: | --- | --- | ---: | --- |']
    for row, display_row in zip(rows,overview[1:]):
        link = f"../compounds/{row['compound_id']}/pose_analysis/representative_browser.pse"
        display = f"[{row['compound_name']}]({link})" if row["status"] == "COMPLETED" else row["compound_name"]
        lines.append(markdown_row([display,*display_row[1:]]))
    similarity_rows = ligand_similarity.report_rows(rows)
    similarity_html = ""
    if similarity_rows:
        lines += ["", "## " + ligand_similarity.HEADING, "", ligand_similarity.GUIDANCE,
                  "", "| Compound | Experimental ligand |", "| --- | --- |"]
        lines.extend(markdown_row(row) for row in similarity_rows)
        similarity_html = (f"<h2>{ligand_similarity.HEADING}</h2><p>{ligand_similarity.GUIDANCE}</p><ul>"
                           + "".join(f"<li><strong>{html.escape(name)}</strong> · {html.escape(note)}</li>"
                                     for name, note in similarity_rows) + "</ul>")
    ranking_table = []
    affinity_html = ""
    if pose_rankings:
        ranking_header = ["Compound", "Site", "Ranking method", "Rank", "Pose", "Source", "GNINA CNNscore"]
        gnina_affinity, boltz_affinity = affinity_reference.available_predictions(pose_rankings)
        if gnina_affinity:
            ranking_header.append("GNINA predicted pK")
        if boltz_affinity:
            ranking_header.append("Boltz-2 predicted pIC50 (site)")
        for group in pose_rankings:
            label = POSE_RANKING_LABELS.get(group["method"], group["method"])
            if group.get("status") == "fallback":
                label += " fallback"
            for pose in group.get("representatives") or [{}]:
                row = [
                    group["compound"], group["site"], label, pose.get("rank", "—"), pose.get("pose", "—"),
                    {"boltz2": "Boltz-2", "vina": "Vina", "gnina": "GNINA"}.get(pose.get("source"), "—"),
                    f"{pose['cnnscore']:.5f}" if "cnnscore" in pose else "—",
                ]
                if gnina_affinity:
                    pk = pose.get("cnnaffinity_pk")
                    row.append(f"{pk:.2f}" if pk is not None else "—")
                if boltz_affinity:
                    pic50 = affinity_reference.boltz_pic50(group)
                    row.append(f"{pic50:.2f}" if pic50 is not None and pose.get("rank") == 1 else "—")
                ranking_table.append(row)
        lines += ["", "## Pose ranking", "", markdown_row(ranking_header), markdown_row(["---"] * len(ranking_header))]
        lines.extend(markdown_row(row) for row in ranking_table)
        if gnina_affinity or boltz_affinity:
            notes = [note for available, note in ((gnina_affinity, affinity_reference.GNINA_NOTE),
                                                  (boltz_affinity, affinity_reference.BOLTZ_NOTE)) if available]
            lines += ["", *notes, "", affinity_reference.PILOT_NOTES, "",
                      f"[{affinity_reference.PUBLICATION}]({affinity_reference.PUBLICATION_URL})"]
            affinity_html = "".join(f"<p>{html.escape(note)}</p>" for note in notes)
            affinity_html += f"<p>{affinity_reference.pilot_markup()}</p>"
    if confidence:
        lines += ["", "## " + pose_recovery.HEADING, "", markdown_row(pose_recovery.HEADERS),
                  "| --- | --- | --- | --- | --- |"]
        lines.extend(markdown_row(pose_recovery.columns(row)) for row in confidence)
    detector = (manifest.get("pocket_detection") or protocol.get("pocket_detection") or {}).get("engine")
    guides = [detector, *score_guidance.ranking_guides(pose_rankings)]
    if similarity_rows:
        guides.append("similarity")
    if measured_control.get("lowest_energy_kcal_per_mol") is not None:
        guides.append(score_guidance.energy_guide(measured_control.get("engine") or engine))
    guides.extend(docking_score_guides)
    score_notes = [score_guidance.GUIDES[key] for key in dict.fromkeys(guides) if key in score_guidance.GUIDES]
    score_notes_html = ""
    score_link_html = ""
    if score_notes:
        lines += ["", "## Score interpretation and sources", "",
                  "\n\n".join(note.markdown() for note in score_notes), ""]
        score_notes_html = '<h2 id="score-sources">Score interpretation and sources</h2>' + "".join(
            f"<p>{note.markup()}</p>" for note in score_notes)
        score_link_html = '<p><a href="#score-sources">Explain reported scores</a></p>'
    lines += ["", "## Interpretation", "", "Docking scores are ranking outputs, not measured binding free energies. Cluster and seed support describe convergence of the configured search. They do not establish biological activity or prospective pose correctness.", ""]
    markdown = "\n".join(lines)
    (report_dir / "study_report.md").write_text(markdown)
    html_rows = ''.join('<tr>'+''.join(f'<td>{html.escape(str(value))}</td>' for value in row)+'</tr>' for row in overview[1:])
    ranking_html = ('<h2>Pose ranking</h2><table><thead><tr>'
                    + ''.join(f'<th>{html.escape(field)}</th>' for field in ranking_header)
                    + '</tr></thead><tbody>'
                    + ''.join('<tr>' + ''.join(f'<td>{html.escape(str(value))}</td>' for value in row) + '</tr>'
                              for row in ranking_table)
                    + '</tbody></table>') if ranking_table else ''
    configured_html = ('<h2>Configured docking protocol</h2><table><thead><tr>'
        + ''.join(f'<th>{html.escape(str(value))}</th>' for value in settings_rows[0])
        + '</tr></thead><tbody>'
        + ''.join('<tr>'+''.join(f'<td>{html.escape(str(value))}</td>' for value in row)+'</tr>' for row in settings_rows[1:])
        + '</tbody></table>') if settings_rows else ''
    warning_html = (
        f"<p><strong>{html.escape(protocol_type_label(selected_protocol_type))}:</strong> "
        + ("the separate control covers only " + html.escape(str(related_control.get('tested_box_label') or 'its tested site')) + "; other selected sites remain exploratory.</p>" if related_control else
           "the recorded site and docking results remain exploratory because target-specific pose-recovery performance was not evaluated.</p>")
        if manifest["study_status"] == "EXPLORATORY_NO_CONTROL" else ""
    )
    if removal_warning:
        warning_html = f"<strong>Receptor-model warning:</strong> {html.escape(removal_warning)}"
    control_html = ''
    if measured_control:
        control_html = ('<h2>Known-ligand control</h2><p>Tested site: '
            + html.escape(str(related_control.get('tested_box_label') or 'not recorded'))
            + '. Lowest energy: ' + html.escape(str(measured_control.get('lowest_energy_kcal_per_mol', 'not recorded')))
            + ' kcal/mol; RMSD of that pose: ' + html.escape(str(measured_control.get('lowest_energy_pose_rmsd_angstrom', 'not recorded')))
            + ' Å; closest RMSD: ' + html.escape(str(measured_control.get('lowest_rmsd_angstrom', 'not recorded')))
            + ' Å.' + (' Other selected sites or receptor states remain exploratory.' if related_control.get('untested_box_labels') or related_control.get('untested_receptor_states') else '') + '</p>')
    confidence_intro = (f"<h2>{pose_recovery.CONTEXT_TITLE}</h2><p>{html.escape(confidence_note)}"
                        f"{recovery_report.calibration_links(pose_recovery.panels_for(confidence))}</p>"
                        if confidence_note else "")
    document = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>{html.escape(manifest['study_name'])}</title><style>body{{font:16px system-ui;max-width:1100px;margin:3rem auto;padding:0 1rem;color:#18202a}}table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #ccd3da;padding:.55rem;text-align:left}}th{{background:#eef3f6}}code{{background:#eef3f6;padding:.15rem .3rem}}.note{{border-left:4px solid #b87900;padding:.8rem;background:#fff6df}}</style></head>
<body><h1>{html.escape(manifest['study_name'])}</h1><p>Scientific status: <code>{manifest['study_status']}</code><br>Completion status: <code>{manifest.get('completion_status','UNKNOWN')}</code></p>
<div class="note">{warning_html or 'Target-specific protocol gate passed. This remains computational evidence, not experimental validation.'}</div>
{confidence_intro}<h2>Receptor preparation</h2><p>{html.escape(preparation_summary)}. PDBFixer is used only after strict Meeko rejects the filtered receptor.</p>
<h2>Reproducibility across systems</h2><p>{html.escape(DOCKING_REPRODUCIBILITY_NOTICE)}</p><p>{html.escape(format_runtime_context(execution_context))}</p>
{configured_html}{control_html}<h2>Compound summary</h2>{score_link_html}<table><thead><tr>{''.join(f'<th>{html.escape(field)}</th>' for field in overview[0])}</tr></thead><tbody>{html_rows}</tbody></table>{similarity_html}{ranking_html}{affinity_html}{recovery_report.html_table(confidence)}{score_notes_html}
<h2>Scientific limits</h2><p>Scores are ranking outputs. Pose clustering and seed support describe search convergence and require structural and experimental interpretation.</p></body></html>"""
    (report_dir / "index.html").write_text(document)
    write_run_details(study, manifest, compounds, report_dir)
    # PDF is a presentation artifact; keep it optional so core report generation
    # remains usable in minimal/headless installations, but never hide its status.
    pdf_script = Path(__file__).with_name("docking-universal-pdf-report.py")
    pdf_path = report_dir / report_pdf_name(study, manifest, compounds)
    temporary_pdf = report_dir / f".{pdf_path.name}.building"
    try:
        result = subprocess.run(
            [sys.executable, str(pdf_script), str(study), "--out", str(temporary_pdf)],
            check=True, capture_output=True, text=True,
        )
        if temporary_pdf.is_file():
            temporary_pdf.replace(pdf_path)
            summary_path = report_dir / "study_summary.json"
            summary_record = read_json(summary_path) or {}
            summary_record["pdf_report"] = pdf_path.name
            summary_path.write_text(json.dumps(summary_record, indent=2) + "\n")
            print(f"PDF report: {pdf_path}")
        else:
            print(
                f"WARNING: PDF generation returned successfully but {pdf_path.name} was not found. "
                f"Generator output: {result.stdout.strip()}", file=sys.stderr,
            )
    except subprocess.CalledProcessError as exc:
        temporary_pdf.unlink(missing_ok=True)
        detail = exc.stderr.strip() or exc.stdout.strip() or f"exit status {exc.returncode}"
        print(f"WARNING: PDF report could not be generated: {detail}", file=sys.stderr)
    except FileNotFoundError as exc:
        temporary_pdf.unlink(missing_ok=True)
        print(f"WARNING: PDF report could not be generated: {exc}", file=sys.stderr)
    return report_dir


def parse_args():
    """Parse guided-run inputs while preserving interactive defaults."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "workflow", nargs="?", choices=("control", "screen", "exploratory"),
        help="report-producing pathway; 'docking-universal screen' is the preferred screening command",
    )
    parser.add_argument(
        "--mode", choices=("control", "screen", "exploratory"),
        help="legacy spelling retained for compatibility; prefer the positional pathway",
    )
    parser.add_argument("--out", type=Path)
    parser.add_argument("--name", help="study name")
    parser.add_argument("--complex", type=Path, help="raw bound complex or protein PDB")
    parser.add_argument("--reviewed-control-inputs", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--reviewed-control-inputs-sha256", help=argparse.SUPPRESS)
    parser.add_argument(
        "--control-ligand-id", "--ligand-id", dest="control_ligand_id",
        help="exact RESNAME:CHAIN:RESNUM for a non-interactive bound-ligand control",
    )
    parser.add_argument("--download-pdb", action="store_true", help="allow non-interactive RCSB download when --complex is a four-character PDB ID")
    parser.add_argument("--protocol", type=Path)
    parser.add_argument("--accept-exploratory-protocol", action="store_true", help="explicitly authorize unattended reuse of an exploratory protocol")
    parser.add_argument("--ligands", type=Path, help="MOL/SDF, an SDF/MOL folder, or CSV/TSV/XLSX with approved --ligand-selection")
    parser.add_argument("--ligand-selection", type=Path, help="reviewed hash-bound compound selection JSON")
    parser.add_argument("--receptor-pdb", type=Path)
    parser.add_argument("--receptor-pdbqt", type=Path)
    parser.add_argument("--box", type=Path)
    parser.add_argument("--engine", choices=("vina", "qvinaw", "adgpu", "gnina"), help="docking engine. adgpu requires a configured AutoDock-GPU runtime and uses AD4 scoring")
    parser.add_argument("--control-tier", choices=("quick", "repeatability", "broader", "conformers", "robust"), default="quick")
    parser.add_argument("--seeds", type=int, default=5, help="exploratory independent seeds (default: 5)")
    parser.add_argument("--conformers", type=int, default=3, help="exploratory conformers per state (default: 3)")
    parser.add_argument("--conformers-override", type=int, help="control conformers per state; overrides the selected tier")
    parser.add_argument("--exhaustiveness", type=int, default=16, help="exploratory search effort (default: 16)")
    parser.add_argument("--num-modes", type=int, default=20)
    parser.add_argument("--energy-range", type=float, default=8.0)
    parser.add_argument('--ad4-runs', type=int, default=20, help='AD4 genetic runs per independent repeat (not Vina modes)')
    parser.add_argument('--ad4-heuristic-cap', type=int, default=12_000_000, help='AD4 heuristic evaluation cap (not Vina exhaustiveness)')
    parser.add_argument("--ph", type=float, default=7.4)
    parser.add_argument("--base-seed", type=int, default=20260808)
    parser.add_argument("--forcefield", choices=("mmff94", "mmff94s", "uff"), default="mmff94")
    parser.add_argument("--rmsd-prune", type=float, default=0.75)
    parser.add_argument("--skip-tautomers", action="store_true")
    parser.add_argument("--charge-model", default="gasteiger")
    parser.add_argument("--analysis", choices=("none", "summary", "representatives"), default="representatives")
    add_pose_ranking_arguments(parser)
    parser.add_argument("--boltz-affinity", action="store_true",
                        help="Run the local Boltz-2 affinity model with combined pose ranking")
    parser.add_argument("--representatives", type=int, default=3)
    parser.add_argument("--cluster-rmsd", type=float, default=1.5, help="pose-clustering RMSD cutoff in A (default: 1.5)")
    parser.add_argument("--non-interactive", action="store_true")
    parser.add_argument("--no-visuals", action="store_true")
    parser.add_argument("--review-pockets", action="store_true", help="open the prepared exploratory cavity scene in PyMOL before docking")
    parser.add_argument(
        "--pdb-pocket-evidence", choices=("off", "related-structures", "same-sequence"),
        help="compare exploratory fpocket candidates with ligands in related PDB structures",
    )
    parser.add_argument("--pockets-only", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--pymol", default="pymol", help="PyMOL executable for --review-pockets")
    parser.add_argument("--cavity-mode", choices=("1", "2", "3"), default="1", help="ligand-free fpocket mode: conservative (default), expanded, or permissive")
    parser.add_argument("--max-pockets", type=int, default=3, help="maximum ligand-free pockets to retain")
    parser.add_argument("--center-mode", choices=("deepest", "centroid"), default="centroid", help="ligand-free cavity center strategy")
    parser.add_argument("--plan-only", action="store_true", help="validate/split inputs and write a study plan without docking")
    parser.add_argument("--stop-on-error", action="store_true", help="stop the library at the first failed compound")
    args = parser.parse_args()
    if args.workflow and args.mode and args.workflow != args.mode:
        parser.error("the positional workflow and --mode must agree")
    return args


def main():
    """Orchestrate a complete guided control, exploratory, or screening study."""
    args = parse_args()
    project = Path(__file__).resolve().parent.parent
    cli = Path(os.environ.get("DOCKING_UNIVERSAL_CLI", project / "bin/docking-universal"))
    mode = args.workflow or args.mode
    if not mode:
        if args.non_interactive:
            raise SystemExit("--mode is required with --non-interactive")
        mode = choose_mode()
        if not mode:
            raise SystemExit("Invalid workflow selection")
    if args.pockets_only and mode != "exploratory":
        raise SystemExit("--pockets-only is only valid for the ligand-free exploratory workflow")
    use_finder_working_directory(args)
    if mode == "exploratory" and args.max_pockets < 3:
        raise SystemExit("--max-pockets must be at least 3 for exploratory pocket review.")
    if mode == "screen":
        try:
            if not args.protocol:
                if args.non_interactive:
                    raise SystemExit("--protocol is required with 'docking-universal screen --non-interactive'")
                args.protocol = choose_approved_protocol()
            else:
                args.protocol = args.protocol.expanduser().resolve()
                if not args.protocol.is_file():
                    message = f"Protocol does not exist: {args.protocol}"
                    if args.non_interactive:
                        raise SystemExit(message)
                    offer_protocol_control(message)
                args.protocol = materialize_protocol(args.protocol)
                if not protocol_allows_screening(args.protocol):
                    message = (
                        f"Protocol exists but is not authorized for screening: {args.protocol}\n"
                        "It is neither control-approved nor explicitly authorized for exploratory reuse."
                    )
                    if args.non_interactive:
                        raise SystemExit(message)
                    offer_protocol_control(message)
                print(f"Selected reusable protocol: {args.protocol}")
        except StartControlRequested:
            mode = "control"
            args.protocol = None
            print("Switching to the bound-ligand control workflow.")
        except StartExploratoryRequested:
            mode = "exploratory"
            args.protocol = None
            print("Switching to explicitly uncalibrated exploratory docking.")
    if mode == "control" and args.engine == "gnina":
        raise SystemExit("GNINA docking is supported for exploratory screening, not control validation.")
    if mode == "control" and args.pose_ranking in {"gnina", "consensus"}:
        raise SystemExit("GNINA pose ranking applies to screening and exploratory docking")
    explain_workflow(mode)
    if not args.non_interactive:
        choose_ensemble_settings(args, mode)
    run_timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    if mode == "control" and not args.complex and not args.non_interactive:
        args.complex = choose_complex_source()
    if (
        mode == "exploratory" and not args.complex
        and not (args.receptor_pdb and args.receptor_pdbqt and args.box)
        and not args.non_interactive
    ):
        args.complex = choose_complex_source()
    if mode == "screen":
        selected_record = read_json(args.protocol) or {}
        try:
            args.engine = reconcile_protocol_engine(selected_record, args.engine)
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
        selected_type = protocol_type(selected_record)
        if not args.non_interactive:
            print_selected_protocol(selected_record)
        if selected_type != CONTROL_VALIDATED and args.non_interactive and not args.accept_exploratory_protocol:
            raise SystemExit("Exploratory protocol use requires --accept-exploratory-protocol in non-interactive mode")
        if selected_type != CONTROL_VALIDATED and not args.non_interactive and not args.accept_exploratory_protocol:
            answer = input("Use this exploratory protocol to screen new ligands? [y/N]: ").strip().lower()
            if answer not in {"y", "yes"}:
                raise SystemExit("Exploratory screening cancelled")
            args.accept_exploratory_protocol = True
        locked_parameters = selected_record.get("parameters", {})
        print("Locked ligand ensemble from selected protocol:")
        print(f"  pH: {locked_parameters.get('ph', 'NA')}")
        print(f"  Conformers per chemical state: {locked_parameters.get('conformers_per_state', 'NA')}")
        print(f"  Ensemble seed: {locked_parameters.get('ensemble_seed', (locked_parameters.get('seeds') or ['NA'])[0])}")
        print(f"  Force field: {locked_parameters.get('forcefield', 'mmff94')}")
        print(f"  RMSD pruning: {locked_parameters.get('rmsd_prune_angstrom', 0.75)} A")
        print(f"  Tautomers enumerated: {locked_parameters.get('tautomers_enumerated', True)}")
        print(f"  Charge model: {locked_parameters.get('charge_model', 'NA')}")
    elif args.engine is None:
        args.engine = "vina"
    if args.boltz_affinity and mode == "control":
        raise SystemExit("Boltz-2 affinity is available for screening with combined pose ranking")
    if mode != "control":
        requested_ranking = args.pose_ranking
        boltz_runtime = find_boltz() if requested_ranking == "consensus" else None
        try:
            args.pose_ranking = resolve_pose_ranking(
                requested_ranking, args.engine, args.analysis, gnina_available=find_gnina() is not None,
                boltz_available=boltz_runtime is not None,
            )
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
        if args.boltz_affinity and (boltz_runtime is None or not boltz_runtime.affinity_available):
            raise SystemExit("Boltz-2 affinity requires combined pose ranking and the local affinity checkpoint")
        if requested_ranking == "auto" and args.pose_ranking == "engine" and args.engine == "vina" and args.analysis != "none":
            print("Local GNINA is unavailable. Results will be ranked by Vina energy.")
    if args.engine == 'adgpu':
        from docking_universal.ad4_gpu import runtime_descriptor
        runtime_descriptor(allow_validation=os.environ.get('DOCKING_UNIVERSAL_ADGPU_VALIDATION') == '1')
    study_name = args.name or f"docking_universal_{mode}"
    default_control_output = mode == "control" and args.out is None
    output_parent = choose_output_parent() if args.out is None and not args.non_interactive else Path.cwd()
    if default_control_output:
        protein_hint = safe_id(Path(args.complex).stem if args.complex else "protein", "protein")
        requested_study = (output_parent / f"control_pending_{protein_hint}_{run_timestamp}").resolve()
    else:
        requested_study = (args.out or output_parent / safe_id(study_name)).expanduser().resolve()
    resume_planned = False
    if mode == "control" and requested_study.exists():
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        study = requested_study.with_name(f"{requested_study.name}_{timestamp}")
        print(f"Requested study directory already exists: {requested_study}")
        print(f"Writing this control study to timestamped directory: {study}")
    else:
        study = requested_study
    if study.exists() and mode != "control":
        existing = read_json(study / "study_manifest.json") or {}
        resume_planned = bool(
            not args.plan_only
            and existing.get("completion_status") == "PLANNED"
            and existing.get("workflow") == mode
        )
        if not resume_planned:
            raise SystemExit(
                f"Study directory already exists and is not a resumable {mode} plan: {study}"
            )
        print(f"Resuming reviewed PLANNED study in place: {study}")
        print("Existing preparation and cavity-review artifacts are retained; docking outputs will be added.")
    study.mkdir(parents=True, exist_ok=resume_planned)
    if mode == 'screen':
        write_screening_progress(study, 'input', 'Reading selected input compounds and verifying the locked protocol…')

    if mode == "control":
        complex_path = args.complex
        if not complex_path:
            raise SystemExit("--complex is required for control mode")
        complex_path = require_complex_path(
            complex_path, project, study / "inputs", args.non_interactive, args.download_pdb
        )
        complex_path = validate_complex_pdb(complex_path)
        # RCSB IDs are already downloaded into this destination. Exact local
        # files are copied so the study remains usable if the original moves.
        print("STAGE: inspect PDB compounds → verify ligand → prepare receptor/site → independent redocking → RMSD/protocol decision")
        try:
            complex_path.relative_to((study / "inputs").resolve())
        except ValueError:
            complex_path = import_local_pdb(complex_path, study / "inputs")
        inspect_pdb_compounds(complex_path, study / "inputs" / "pdb_compound_inventory.json")
        control_tier = args.control_tier
        legacy_single_conformer = False
        box_size = os.environ.get("BOX_SIZE", "26.0")
        if not args.non_interactive:
            print("\nChoose the initial calibration strategy:")
            print("  1) Guided iterative - start quick, then offer broader sampling only if needed (recommended)")
            print("     Identifies the least-cost tier that meets pose-recovery and repeatability criteria for this target.")
            print("  2) Minimal single-conformer control - fastest qualitative check; not a repeatability control")
            print("     Can reveal an obvious failure, but one run cannot support a reproducibility claim or approve screening.")
            print("  3) Repeatability - five independent seeds at the standard search depth")
            print("     Tests whether recovery is stable to stochastic search variation; the molecular model is unchanged.")
            print("  4) Broader search - five seeds with greater exhaustiveness")
            print("     Tests whether inadequate search depth caused failure; this mainly increases computation and sampling evidence.")
            print("  5) More conformers - expand independent starting geometries")
            print("     Tests sensitivity to ligand starting shape and expands conformational coverage.")
            print("  6) Robust - combine five conformers, five seeds, and greater exhaustiveness")
            print("     Tests all sampled sources together, but a pass at this tier does not show that cheaper settings are sufficient.")
            calibration_choice = input("Select [1]: ").strip() or "1"
            control_tier, legacy_single_conformer = calibration_strategy(calibration_choice)
            print("Box size defines the searchable receptor region: too small can exclude valid poses; too large can add alternate sites and search noise.")
            box_size = input("Docking-box edge length in Angstroms [26.0]: ").strip() or "26.0"
            box_size = validated_box_size(box_size)
        command = [
            "env", f"BOX_SIZE={box_size}", cli, "control-stage", "--complex", complex_path,
            "--engine", args.engine, "--control-tier", control_tier, "--out", study / "control",
            "--ph", args.ph, "--base-seed", args.base_seed, "--forcefield", args.forcefield,
            "--rmsd-prune", args.rmsd_prune, "--charge-model", args.charge_model,
        ]
        if args.engine == 'adgpu':
            command += ['--ad4-runs', args.ad4_runs, '--ad4-heuristic-cap', args.ad4_heuristic_cap]
        if args.control_ligand_id:
            command += ["--ligand-id", args.control_ligand_id]
        reviewed_control = None
        if args.reviewed_control_inputs:
            from docking_universal.services.control_review import read_reviewed_control_inputs
            reviewed_control = read_reviewed_control_inputs(args.reviewed_control_inputs,
                complex_path=complex_path, ligand_id=args.control_ligand_id, engine=args.engine,
                expected_sha256=args.reviewed_control_inputs_sha256)
            command += ["--reviewed-inputs", args.reviewed_control_inputs]
            if args.reviewed_control_inputs_sha256:
                command += ["--reviewed-inputs-sha256", args.reviewed_control_inputs_sha256]
        if args.conformers_override:
            command += ["--conformers-override", args.conformers_override]
        if args.skip_tautomers:
            command.append("--skip-tautomers")
        if legacy_single_conformer:
            command.append("--legacy-single-conformer")
        if args.non_interactive:
            command.append("--non-interactive")
        if args.no_visuals:
            command.append("--no-visuals")
        try:
            if os.name == 'nt':
                # Preserve the child-local assignment without Bash/WSL or env.
                run(command[2:], env=dict(os.environ, BOX_SIZE=box_size))
            else:
                run(command)
        except subprocess.CalledProcessError as exc:
            raise SystemExit(f"Control workflow stopped (exit status {exc.returncode}). Review the concise error above; completed files were retained in {study / 'control'}.") from None
        if default_control_output:
            control_manifest = read_key_value_tsv(study / "control" / "run_manifest.tsv")
            ligand_id = control_manifest.get("ligand_id", "ligand")
            final_study = study.with_name(finalized_control_name(complex_path, ligand_id, run_timestamp))
            study = relocate_study(study, final_study)
            complex_path = study / "inputs" / Path(complex_path).name
            print(f"Final control-study folder: {study}")
        completed_protocols = [
            read_json(path) or {}
            for path in (study / "control").glob("**/protocol.json")
        ]
        if reviewed_control:
            # Publish only a site-scoped control. Additional selected regions
            # remain review context and never enter its approved locked boxes.
            tested_regions = [region for region in reviewed_control["selected_regions"]
                              if region["box_label"] == reviewed_control["tested_box_label"]]
            for path in (study / "control").glob("**/protocol.json"):
                scoped = read_json(path) or {}
                scoped_regions = [dict(region) for region in tested_regions]
                if scoped.get('engine') == 'adgpu':
                    from docking_universal.ad4_gpu import grid_geometry
                    from docking_universal_box_candidates import config_geometry
                    for region in scoped_regions:
                        region['ad4_grid'] = grid_geometry(config_geometry(Path(region['box'])))
                    scoped['locked_inputs']['boxes'] = scoped_regions
                scoped["docking_regions"] = scoped_regions
                scoped["control_site_scope"] = {
                    "tested_box_label": reviewed_control["tested_box_label"],
                    "untested_box_labels": reviewed_control["untested_box_labels"],
                    "untested_receptor_states": reviewed_control["untested_receptor_states"],
                    "authority": "This control does not validate any additional selected site",
                }
                scoped["pdb_pocket_evidence"] = reviewed_control["pdb_pocket_evidence"]
                detection = Path(reviewed_control["preparation_root"]) / "cavity/pocket_detection_provenance.json"
                if detection.is_file():
                    scoped["pocket_detection"] = read_json(detection) or {}
                path.write_text(json.dumps(scoped, indent=2) + "\n")
        control_approved = any(protocol.get("unknown_docking_allowed") for protocol in completed_protocols)
        control_software = scientific_software_record()
        protocol_software = next(
            (protocol.get("software", {}) for protocol in completed_protocols if protocol.get("software")),
            {},
        )
        control_software.update({key: value for key, value in protocol_software.items() if value})
        control_study_manifest = {
            "schema_name": "docking-universal-study", "schema_version": 1,
            "docking_universal_version": package_version(),
            "study_name": study_name,
            "study_status": "CONTROL_APPROVED" if control_approved else "CONTROL_NOT_APPROVED",
            "workflow": "control",
            "created_utc": datetime.now(timezone.utc).isoformat(), "compound_count": 0,
            "analysis": "control-specific", "representatives": "control-specific",
            "cluster_rmsd_angstrom": "control-specific", "completion_status": "COMPLETED",
            "experimental_complex": str(complex_path),
            "approved_protocol_count": sum(
                bool(protocol.get("unknown_docking_allowed")) for protocol in completed_protocols
            ),
            "scientific_software": control_software,
        }
        if reviewed_control:
            control_study_manifest["pdb_pocket_evidence"] = reviewed_control["pdb_pocket_evidence"]
            control_study_manifest["selected_docking_regions"] = [
                region for region in reviewed_control["selected_regions"]
                if region["box_label"] == reviewed_control["tested_box_label"]]
            control_study_manifest["control_site_scope"] = {
                "tested_box_label": reviewed_control["tested_box_label"],
                "untested_box_labels": reviewed_control["untested_box_labels"],
                "untested_receptor_states": reviewed_control["untested_receptor_states"],
                "authority": "Control applies only to the tested site; additional selected sites remain exploratory",
            }
        (study / "study_manifest.json").write_text(json.dumps(control_study_manifest, indent=2) + "\n")
        report_dir = write_reports(study, control_study_manifest, [])
        approved_protocol_paths = [
            path for path in (study / "control").glob("**/protocol.json")
            if protocol_allows_screening(path)
        ]
        if approved_protocol_paths:
            control_manifest = read_key_value_tsv(study / "control" / "run_manifest.tsv")
            control_compound = control_manifest.get("ligand_id", "not recorded").split(":", 1)[0]
            approved_record = read_json(approved_protocol_paths[0]) or {}
            receptor_name = Path(approved_record.get("locked_inputs", {}).get("receptor", "protein")).stem
            target = re.sub(r"(?i)(?:_receptor|_prepared|_protein)+$", "", receptor_name) or "protein"
            bundle = create_bundle(
                approved_protocol_paths[0], study,
                study / (
                    f"{safe_id(target, 'protein')}_"
                    f"{safe_id(control_compound, 'control-ligand')}_"
                    "control-validated_"
                    f"{run_timestamp}.duprotocol"
                ),
                control_compound=control_compound,
                additional_roots=(Path(reviewed_control["preparation_root"]),) if reviewed_control else (),
            )
            print(f"Portable approved protocol: {bundle}")
        print(f"Control study complete: {study}")
        print(f"Run details: {report_dir / 'run_details.md'}")
        if control_approved and not args.non_interactive:
            approved_protocol = next(
                (
                    protocol_path
                    for protocol_path in (study / "control").glob("**/protocol.json")
                    if protocol_allows_screening(protocol_path)
                ),
                None,
            )
            if approved_protocol:
                continue_screen = input("Continue directly to unknown-compound screening with this approved protocol? [y/N]: ").strip().lower()
                if continue_screen in {"y", "yes"}:
                    ligand_source = choose_ligand_source()
                    if not ligand_source.exists():
                        raise SystemExit(f"Ligand input not found: {ligand_source}")
                    screen_out = study / "screen"
                    run([
                        sys.executable, __file__, "--mode", "screen",
                        "--protocol", approved_protocol, "--ligands", ligand_source,
                        "--out", screen_out, "--name", f"{study_name}_screen",
                        "--analysis", "representatives", "--representatives", "20",
                    ])
                    pdf_script = Path(__file__).with_name("docking-universal-pdf-report.py")
                    screen_summary = read_json(screen_out / "report" / "study_summary.json") or {}
                    report_dir = screen_out / "report"
                    screening_name = report_pdf_name(screen_out, screen_summary, screen_summary.get("compounds", []))
                    full_pdf = report_dir / (Path(screening_name).stem.removesuffix("_docking_report") + "_full_report.pdf")
                    # Keep the screening PDF and publish the full report only after rendering succeeds.
                    with tempfile.TemporaryDirectory(prefix=".du-full-report-", dir=report_dir) as directory:
                        assets = Path(directory)
                        staged = assets / "full_report.pdf"
                        result = subprocess.run([
                            sys.executable, str(pdf_script), str(screen_out),
                            "--control", str(approved_protocol.parent), "--include-control-appendix",
                            "--reuse-figures", "--report-assets-output", str(assets), "--out", str(staged),
                        ], capture_output=True, text=True)
                        if result.returncode == 0 and staged.is_file():
                            staged.replace(full_pdf)
                            print(f"Full study report: {full_pdf}")
                        else:
                            detail = result.stderr.strip() or result.stdout.strip() or "no report produced"
                            print(f"WARNING: Full study report could not be generated: {detail}", file=sys.stderr)
        return

    ligands = args.ligands
    if args.pockets_only:
        if ligands:
            raise SystemExit("docking-universal pockets does not accept --ligands; use an exploratory run to dock compounds")
        compounds = []
    else:
        if not ligands and not args.non_interactive:
            ligands = choose_ligand_source()
        if not ligands:
            raise SystemExit("--ligands is required")
        selection = None
        if args.ligand_selection:
            try:
                selection = json.loads(args.ligand_selection.read_text())
            except (OSError, ValueError) as exc:
                raise SystemExit(f"Unable to read reviewed ligand selection: {exc}") from None
        compounds = split_compounds(ligands, study / "inputs" / "compounds", selection=selection)
        report_compound_library(compounds, study / "inputs" / "compound_library_inventory.json")

    if mode == "screen":
        args.protocol = retain_materialized_protocol(args.protocol, study)
        print("STAGE: validating the selected protocol and locked receptor/box before any compound is docked")
        protocol_check_command = [
            cli, "_screen-stage", "--protocol", args.protocol, "--ligand", compounds[0]["input"],
            "--out", study / "protocol_check", "--check-only", "--non-interactive",
        ]
        if args.accept_exploratory_protocol:
            protocol_check_command.append("--accept-exploratory-protocol")
        run(protocol_check_command)

    receptor_pdb = args.receptor_pdb
    receptor_pdbqt = args.receptor_pdbqt
    box = args.box
    selected_boxes = [box] if box else []
    pocket_review_scene = None
    pocket_evidence = None
    pocket_evidence_error = None
    pocket_evidence_mode = args.pdb_pocket_evidence
    score_threshold_used = None
    if mode == "exploratory" and not (receptor_pdb and receptor_pdbqt and box):
        if not args.complex:
            raise SystemExit("exploratory mode requires prepared receptor/box inputs or --complex for guided preparation")
        if args.non_interactive and not (args.plan_only or args.pockets_only):
            raise SystemExit("raw exploratory preparation requires interaction; provide --receptor-pdb, --receptor-pdbqt, and --box")
        raw_complex = validate_complex_pdb(args.complex.expanduser().resolve())
        try:
            raw_complex.relative_to((study / "inputs").resolve())
        except ValueError:
            raw_complex = import_local_pdb(raw_complex, study / "inputs")
        inspect_pdb_compounds(raw_complex, study / "inputs" / "pdb_compound_inventory.json")
        prep_parent = study / "preparation"
        prep_parent.mkdir(exist_ok=True)
        # Planning and unattended exploratory runs must not stop at the
        # preparation guide's feedback/site prompts.  Cavity mode is the
        # scientifically appropriate default when no bound ligand is selected.
        preparation_command = [
            "env", "FEEDBACK_LEVEL=concise", "DOCKING_UNIVERSAL_SITE_MODE=pockets",
            f"DOCKING_UNIVERSAL_CAVITY_MODE={args.cavity_mode}", f"DOCKING_UNIVERSAL_MAX_POCKETS={args.max_pockets}",
            f"DOCKING_UNIVERSAL_CENTER_MODE={args.center_mode}", "DOCKING_UNIVERSAL_CENTROID_MODE=2",
            "STRICT_LOCAL_POCKETS=1",
            "DOCKING_UNIVERSAL_LOG_MODE=file", cli, "prepare", raw_complex,
        ]
        run(preparation_command, cwd=prep_parent)
        prepared_box_count = len(list(prep_parent.glob("*_receptor_prep/cavity/*.conf")))
        score_threshold_used = 0.10
        if prepared_box_count == 0:
            print("\nNo cavity met the default fpocket score threshold (0.10).")
            print("A target-adaptive fallback can retry at 0.0 while retaining geometry, broad-pocket, and overlap filters.")
            print("Scientific implication: lower-scoring geometric hypotheses enter review; this does not validate them as binding sites.")
            retry = True
            if not args.non_interactive and not args.plan_only:
                retry = input("Retry cavity preparation with the documented 0.0 threshold? [Y/n]: ").strip().lower() not in {"n", "no"}
            if not retry:
                raise SystemExit("No docking box was selected; cavity preparation was retained for review")
            fallback_command = preparation_command[:]
            fallback_command.insert(1, "SCORE_THRESHOLD=0.0")
            run(fallback_command, cwd=prep_parent)
            score_threshold_used = 0.0
        receptor_pdb, receptor_pdbqt, prepared_boxes = discover_preparation(
            prep_parent, interactive=not args.non_interactive, defer_box_selection=True
        )
        if not pocket_evidence_mode:
            if args.non_interactive or args.plan_only:
                pocket_evidence_mode = "off"
            else:
                print("\nDocking-site evidence search")
                print("Related PDB structures can be aligned to show whether deposited ligands support these pockets.")
                print("This supplies evidence only; it does not select or approve a pocket.")
                answer = input(
                    "Search related PDB structures using sequence similarity and C-alpha backbone RMSD? [Y/n]: "
                ).strip().lower()
                pocket_evidence_mode = "off" if answer in {"n", "no"} else "related-structures"
        if pocket_evidence_mode == "same-sequence":
            # Backward-compatible spelling for early development invocations.
            pocket_evidence_mode = "related-structures"
        if pocket_evidence_mode == "related-structures":
            print("\nSearching the PDB for related ligand-bound structures...")
            try:
                evidence_dir = prepared_boxes[0].parent / "pdb_site_evidence"
                # The prepared receptor is atom-only.  Retain the imported PDB
                # as the evidence reference so authoritative DBREF/UniProt
                # protein identity can be checked before structural alignment.
                pocket_evidence = collect_pocket_evidence(
                    raw_complex, prepared_boxes, evidence_dir, contact_receptor_pdb=receptor_pdb)
                summary = summarize_pocket_evidence(pocket_evidence)
                if summary:
                    print("PDB ligand-site evidence near retained pockets:")
                    for pocket_number, item in sorted(summary.items()):
                        entries = ", ".join(item["entries"][:8])
                        suffix = " ..." if len(item["entries"]) > 8 else ""
                        print(f"  Pocket {pocket_number}: {item['contained_ligands']} ligands fully inside, "
                              f"{item['overlapping_ligands']} partially overlapping the docking box; {entries}{suffix}")
                else:
                    print("No close deposited-ligand evidence was found among the searched structures.")
                print("The search record is retained; the user still chooses the pocket.")
            except (OSError, ValueError, urllib.error.URLError) as exc:
                pocket_evidence_error = str(exc)
                print(f"PDB evidence search was unavailable: {exc}")
                print("Continuing with fpocket evidence and explicit user review.")
        pocket_review_scene = review_pocket_scene(
            prep_parent, args.pymol,
            interactive=(not args.non_interactive and not args.plan_only),
            requested=(args.review_pockets and not args.plan_only),
        )
        selected_boxes = choose_prepared_boxes(
            prepared_boxes,
            interactive=not args.non_interactive,
            evidence_summary=summarize_pocket_evidence(pocket_evidence) if pocket_evidence else None,
            allow_multiple=True,
        )
        box = selected_boxes[0]

    manifest = {
        "schema_name": "docking-universal-study", "schema_version": 1,
        "docking_universal_version": package_version(),
        "study_name": study_name, "study_status": STATUSES[mode], "workflow": mode,
        "created_utc": datetime.now(timezone.utc).isoformat(), "compound_count": len(compounds),
        "analysis": args.analysis, "representatives": args.representatives, "cluster_rmsd_angstrom": args.cluster_rmsd,
        "pose_ranking": args.pose_ranking,
        "completion_status": "PLANNED" if args.plan_only else "RUNNING",
        "pocket_review_scene": pocket_review_scene,
        "cavity_score_threshold_used": score_threshold_used,
        "pdb_pocket_evidence": {
            "mode": pocket_evidence_mode,
            "status": "completed" if pocket_evidence else ("failed" if pocket_evidence_error else "not_requested"),
            "criteria": pocket_evidence.get("query", {}) if pocket_evidence else {},
            "summary": summarize_pocket_evidence(pocket_evidence) if pocket_evidence else {},
            "error": pocket_evidence_error,
            "selection_policy": "evidence_only_user_decides",
        },
    }
    if mode == "screen":
        approved_record = read_json(args.protocol) or {}
        selected_protocol_type = protocol_type(approved_record)
        approved_protocol_file_name = protocol_source_filename(args.protocol)
        manifest.update({
            "study_status": "CONTROL_APPROVED" if selected_protocol_type == CONTROL_VALIDATED else "EXPLORATORY_NO_CONTROL",
            "approved_protocol": str(args.protocol),
            "approved_protocol_file_name": approved_protocol_file_name,
            "protocol_type": selected_protocol_type,
            "protocol_evidence_basis": approved_record.get("evidence_basis"),
            "related_site_control": approved_record.get("related_site_control", {}),
            "protocol_screening_authority": approved_record.get("screening_authority"),
            "protocol_receptor_preparation_summary": (
                approved_record.get("receptor_preparation_summary")
                or approved_record.get("receptor_preparation", {}).get("path")
            ),
            "protocol_receptor_preparation": approved_record.get("receptor_preparation", {}),
            "protocol_receptor_modification_warning": protocol_removal_warning(approved_record),
            "configured_engine": approved_record.get("engine", "vina"),
            "configured_engine_version": approved_record.get("software", {}).get("engine_version", "not recorded"),
            "configured_docking_parameters": approved_record.get("parameters", {}),
            "configured_locked_inputs": approved_record.get("locked_inputs", {}),
            "protocol_validation_status": (
                "Control-approved; locked inputs verified"
                if selected_protocol_type == CONTROL_VALIDATED
                else "Exploratory protocol selected by the user; locked inputs verified"
            ),
            # Pocket choice is part of the locked scientific protocol. Carry
            # its evidence into every downstream screening report instead of
            # resetting it to an unrelated, unrequested search state.
            "pdb_pocket_evidence": approved_record.get("pdb_pocket_evidence", {}),
            "selected_docking_regions": approved_record.get("docking_regions", []),
            "selectable_docking_boxes": approved_record.get("selectable_docking_boxes", []),
            "pocket_detection": approved_record.get("pocket_detection", {}),
        })
        protocol_evidence_dir = Path(args.protocol).resolve().parent / "evidence"
        retained_report_dir = study / "report"
        retained_report_dir.mkdir(parents=True, exist_ok=True)
        for name in (
            "cavity_panel_A_selection.png", "cavity_panel_B_structure.png",
            "cavity_panels_AB.png", "cavity_selected_box.png",
        ):
            source = protocol_evidence_dir / name
            if source.is_file():
                shutil.copy2(source, retained_report_dir / name)
    elif mode == "exploratory":
        manifest.update({
            "configured_engine": args.engine,
            "configured_engine_version": "recorded when docking runs",
            "configured_docking_parameters": {
                "ph": args.ph,
                "conformers_per_state": args.conformers,
                "charge_model": args.charge_model,
                "exhaustiveness": args.exhaustiveness,
                "num_modes": args.num_modes,
                "energy_range_kcal_per_mol": args.energy_range,
                "seeds": [args.base_seed + index for index in range(args.seeds)],
                "forcefield": args.forcefield,
                "rmsd_prune_angstrom": args.rmsd_prune,
                "tautomers_enumerated": not args.skip_tautomers,
            },
            "configured_locked_inputs": {
                "receptor": str(receptor_pdbqt),
                "box": str(box),
                "boxes": [str(path) for path in selected_boxes],
            },
            "protocol_validation_status": "Configured exploratory protocol; not evaluated by bound-ligand control",
        })
    manifest["scientific_software"] = scientific_software_record(
        manifest.get("configured_engine_version", "not recorded")
    )
    if mode == 'exploratory' and args.engine == 'adgpu':
        from docking_universal.ad4_gpu import Ad4Settings
        configured = manifest['configured_docking_parameters']
        for key in ('exhaustiveness', 'num_modes', 'energy_range_kcal_per_mol'):
            configured.pop(key)
        configured['ad4'] = Ad4Settings(lga_runs=args.ad4_runs, heuristic_cap=args.ad4_heuristic_cap).to_dict()
        configured['macrocycle_treatment'] = 'unsupported_experimental_ad4'
    (study / "study_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

    if args.pockets_only:
        manifest["completion_status"] = "COMPLETED"
        manifest["study_status"] = "EXPLORATORY_NO_CONTROL"
        manifest["analysis"] = "ligand-free cavity discovery only"
        (study / "study_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        report_dir = write_reports(study, manifest, [])
        print(f"\nPocket study complete: {study}")
        print(f"PDF and readable reports: {report_dir}")
        print(f"Machine summary: {report_dir / 'study_summary.json'}")
        return

    failures = 0
    if args.plan_only:
        for compound in compounds:
            compound["run_status"] = "PLANNED"
    for index, compound in enumerate(compounds, start=1):
        if args.plan_only:
            continue
        print(f"\nCOMPOUND {index}/{len(compounds)}: {compound['compound_name']} ({compound['compound_id']})")
        print("  Next: independent conformers → ligand PDBQT → replicated rigid-receptor docking → clustering → reports")
        compound_dir = study / "compounds" / compound["compound_id"]
        write_screening_progress(study, 'compound', 'Starting compound preparation…',
                                 compound_id=compound['compound_id'],
                                 compound_name=compound['compound_name'],
                                 compound_index=index, compound_total=len(compounds), failed_compounds=failures)
        command = [
            cli, "_screen-stage", "--ligand", compound["input"], "--out", compound_dir,
            "--analysis", args.analysis, "--representatives", args.representatives,
            "--cluster-rmsd", args.cluster_rmsd, "--non-interactive", "--pose-ranking", args.pose_ranking,
        ]
        if args.boltz_affinity:
            command.append("--boltz-affinity")
        if mode == "screen":
            command += [
                "--protocol", args.protocol,
                "--protocol-source-name", approved_protocol_file_name,
            ]
            if args.accept_exploratory_protocol:
                command.append("--accept-exploratory-protocol")
        else:
            command += [
                "--exploratory", "--receptor", receptor_pdbqt, "--receptor-pdb", receptor_pdb,
                "--boxes", *selected_boxes, "--engine", args.engine, "--seeds", args.seeds,
                "--conformers", args.conformers, "--exhaustiveness", args.exhaustiveness,
                "--num-modes", args.num_modes, "--energy-range", args.energy_range, "--ph", args.ph,
                "--base-seed", args.base_seed, "--forcefield", args.forcefield,
                "--rmsd-prune", args.rmsd_prune, "--charge-model", args.charge_model,
            ]
            if args.skip_tautomers:
                command.append("--skip-tautomers")
            if args.engine == 'adgpu':
                command += ['--ad4-runs', args.ad4_runs, '--ad4-heuristic-cap', args.ad4_heuristic_cap]
        try:
            run(command)
            compound["run_status"] = "COMPLETED"
        except subprocess.CalledProcessError as exc:
            failures += 1
            compound["run_status"] = "FAILED"
            compound_dir.mkdir(parents=True, exist_ok=True)
            (compound_dir / "failure.json").write_text(json.dumps({
                "status": "FAILED", "return_code": exc.returncode,
                "command": [str(value) for value in exc.cmd],
                "message": "Compound workflow failed; completed outputs were retained for resume.",
            }, indent=2) + "\n")
            print(f"ERROR: compound {compound['compound_id']} failed; continuing with retained outputs", file=sys.stderr)
            if args.stop_on_error:
                break

    if args.plan_only:
        manifest["completion_status"] = "PLANNED"
    elif failures:
        manifest["completion_status"] = "COMPLETED_WITH_WARNINGS"
    else:
        manifest["completion_status"] = "COMPLETED"
    completed_run_manifest = next(
        study.glob("compounds/*/seed_*/docking/run_manifest.tsv"), None
    )
    completed_engine_version = (
        read_key_value_tsv(completed_run_manifest).get("engine_version")
        if completed_run_manifest else None
    )
    if completed_engine_version:
        manifest["scientific_software"]["engine_version"] = completed_engine_version
    if completed_run_manifest:
        from docking_universal.reproducibility import recorded_runtime_fields
        manifest['scientific_software'].update(recorded_runtime_fields(read_key_value_tsv(completed_run_manifest)))
    (study / "study_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    write_screening_progress(study, 'report', 'Compound processing finished; generating library figures and the final report…',
                             failed_compounds=failures)
    report_dir = write_reports(study, manifest, compounds)
    write_screening_progress(study, 'finished', 'Report generation finished; checking and registering outputs…',
                             failed_compounds=failures)
    print(f"\nStudy complete: {study}")
    print(f"Readable report: {report_dir / 'index.html'}")
    print(f"Machine summary: {report_dir / 'study_summary.json'}")
    print(f"Run details: {report_dir / 'run_details.md'}")
    require_complete_batch(failures)


if __name__ == "__main__":
    main()
