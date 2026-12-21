#!/usr/bin/env python
"""Dock one unknown compound with a reusable protocol or explicit exploration.

The protocol is accepted only if its schema, screening authority, receptor hash,
box hash, and engine-specific macrocycle treatment match. This prevents a
recorded configuration from silently authorizing a different target or input
revision. Control-validated and explicitly authorized exploratory protocols are
distinguished throughout selection and reporting.

Exploratory mode is deliberately marked uncalibrated and never creates an
approval. A successful retrospective control also does not prove that an
unknown pose, score, or biological hypothesis is correct.
"""

import argparse
import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from docking_universal_bundle import (
    CONTROL_VALIDATED,
    extract_bundle,
    protocol_can_screen,
    protocol_type,
    protocol_type_label,
    reconcile_protocol_engine,
    resolve_locked_path,
)
from docking_universal_process import run_checked
from docking_universal.screening_progress import write_screening_progress
from docking_universal.services.boltz_consensus import find_boltz, rescore_consensus
from docking_universal.services.gnina import (
    POSE_RANKING_LABELS, add_pose_ranking_arguments, find_gnina, read_native_search_scores, rescore, resolve_pose_ranking,
)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(command):
    return run_checked(command)


def main():
    """Screen new ligands with one materialized, authorized reusable protocol."""
    parser = argparse.ArgumentParser(description=__doc__)
    authority = parser.add_mutually_exclusive_group(required=True)
    authority.add_argument("--protocol", type=Path, help="reusable .duprotocol bundle or legacy protocol.json")
    authority.add_argument("--exploratory", action="store_true", help="explicitly run without an approved pose-recovery control")
    parser.add_argument("--ligand", required=True, type=Path, help="one compound SDF or MOL with authoritative chemistry")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--receptor", type=Path, help="override stored receptor path; hash must still match")
    parser.add_argument("--receptor-pdb", type=Path, help="coordinate receptor used for clustering, PLIP, and PyMOL")
    parser.add_argument("--box", type=Path, help="override stored box path; hash must still match")
    parser.add_argument("--boxes", type=Path, nargs="+", help="one or more explicit exploratory docking boxes")
    parser.add_argument("--site-number", type=int, help="run only this numbered site from the locked protocol")
    parser.add_argument("--engine-command")
    parser.add_argument("--engine-env")
    parser.add_argument("--protocol-source-name", help=argparse.SUPPRESS)
    parser.add_argument("--accept-exploratory-protocol", action="store_true", help="explicitly authorize unattended use of an exploratory protocol")
    parser.add_argument("--non-interactive", action="store_true")
    parser.add_argument("--check-only", action="store_true", help="validate protocol, ligand, receptor, and box without docking")
    parser.add_argument("--analysis", choices=("none", "summary", "representatives"), default="representatives", help="none: docking only; summary: cluster tables; representatives: tables plus selected PLIP/PyMOL output (default)")
    add_pose_ranking_arguments(parser)
    parser.add_argument("--boltz-affinity", action="store_true",
                        help="Run the local Boltz-2 affinity model with combined pose ranking")
    parser.add_argument("--representatives", type=int, default=3, help="number of lowest-energy distinct pose clusters analyzed (default: 3)")
    parser.add_argument("--cluster-rmsd", type=float, default=1.5, help="cross-run symmetry-aware no-fit heavy-atom RMSD cutoff in A (default: 1.5)")
    parser.add_argument("--mk-export", default="mk_export.py")
    parser.add_argument("--pymol", default="pymol")
    parser.add_argument("--plip-command", default="plip")
    parser.add_argument("--engine", choices=("vina", "qvinaw", "adgpu", "gnina"), help="docking engine. adgpu requires a configured AutoDock-GPU runtime and uses AD4 scoring")
    parser.add_argument("--ad4-runs", type=int, default=20)
    parser.add_argument("--ad4-heuristic-cap", type=int, default=12_000_000)
    parser.add_argument("--seeds", type=int, default=5, help="exploratory independent seeds")
    parser.add_argument("--conformers", type=int, default=3, help="exploratory conformers per chemical state")
    parser.add_argument("--exhaustiveness", type=int, default=16, help="exploratory search effort")
    parser.add_argument("--num-modes", type=int, default=20, help="exploratory poses retained per job")
    parser.add_argument("--energy-range", type=float, default=8.0, help="exploratory kcal/mol output window")
    parser.add_argument("--ph", type=float, default=7.4, help="exploratory ligand-state pH")
    parser.add_argument("--base-seed", type=int, default=20260808, help="exploratory deterministic base seed")
    parser.add_argument("--forcefield", choices=("mmff94", "mmff94s", "uff"), default="mmff94")
    parser.add_argument("--rmsd-prune", type=float, default=0.75)
    parser.add_argument("--skip-tautomers", action="store_true")
    parser.add_argument("--charge-model", default="gasteiger")
    args = parser.parse_args()
    if args.site_number is not None and (not args.protocol or args.box or args.boxes):
        parser.error("--site-number requires a locked protocol with no box override")

    ligand = args.ligand.expanduser().resolve()
    if not ligand.is_file():
        parser.error("ligand file does not exist")

    # The current protocol-transfer interface is intentionally one compound per
    # SDF/MOL. Failing explicitly avoids silently screening only the first library
    # record; low-level commands remain available for uncalibrated batch work.
    from rdkit import Chem
    from docking_universal.services.ligand_input import read_ligand_molecules
    try:
        molecule_count = len(read_ligand_molecules(ligand))
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    if molecule_count != 1:
        raise SystemExit(f"--ligand must contain exactly one readable molecule; found {molecule_count}")

    if args.protocol:
        protocol_path = args.protocol.expanduser().resolve()
        protocol_source_file_name = args.protocol_source_name or protocol_path.name
        if not protocol_path.is_file():
            parser.error("protocol file does not exist")
        if protocol_path.suffix.lower() == ".duprotocol":
            try:
                protocol_path = extract_bundle(protocol_path)
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                raise SystemExit(f"Invalid Docking Universal protocol bundle: {exc}") from None
            print(f"Verified portable protocol bundle: {protocol_path}")
        protocol = json.loads(protocol_path.read_text())
        if protocol.get("schema_name") != "docking-universal-protocol" or protocol.get("schema_version") != 1:
            raise SystemExit("Protocol is missing the supported docking-universal-protocol v1 schema")
        kind = protocol_type(protocol)
        if not kind or not protocol_can_screen(protocol):
            raise SystemExit("Protocol is neither control-approved nor explicitly authorized for exploratory screening")
        if kind == CONTROL_VALIDATED:
            acceptance = protocol.get("acceptance", {})
            stored_seeds = protocol.get("parameters", {}).get("seeds", [])
            minimum_seeds = int(acceptance.get("minimum_independent_seeds", 0))
            internally_consistent = (
                acceptance.get("sampling_pass") is True and acceptance.get("ranking_pass") is True
                and acceptance.get("seed_requirement_pass") is True
                and len(set(stored_seeds)) >= minimum_seeds >= 1
                and int(acceptance.get("independent_seed_count", 0)) == len(set(stored_seeds))
            )
            if not internally_consistent:
                raise SystemExit("Protocol approval fields are incomplete or internally inconsistent")
        elif args.non_interactive and not args.accept_exploratory_protocol:
            raise SystemExit("Exploratory protocol use requires --accept-exploratory-protocol in non-interactive mode")
        elif not args.non_interactive and not args.accept_exploratory_protocol:
            print("This protocol records exploratory site selection without pose-recovery validation.")
            answer = input("Use it to screen new ligands as an exploratory study? [y/N]: ").strip().lower()
            if answer not in {"y", "yes"}:
                raise SystemExit("Exploratory screening cancelled")
        try:
            engine = reconcile_protocol_engine(protocol, args.engine)
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
        expected_macrocycle = "unsupported_experimental_ad4" if engine == 'adgpu' else "flexible_meeko" if engine == "vina" else "rigid_conformer_ensemble"
        if protocol["parameters"].get("macrocycle_treatment") != expected_macrocycle:
            raise SystemExit("Protocol macrocycle treatment does not match the recorded engine")
        receptor = args.receptor.expanduser().resolve() if args.receptor else resolve_locked_path(
            protocol_path, protocol["locked_inputs"]["receptor"]
        )
        box = args.box.expanduser().resolve() if args.box else resolve_locked_path(
            protocol_path, protocol["locked_inputs"]["box"]
        )
        region_records = protocol.get("locked_inputs", {}).get("boxes") or []
        boxes = []
        if args.box:
            boxes = [{"site_number": 1, "box": box, "box_sha256": protocol["locked_inputs"].get("box_sha256")}]
        elif region_records:
            for index, region in enumerate(region_records, 1):
                boxes.append({
                    **region,
                    "site_number": region.get("site_number", index),
                    "box": resolve_locked_path(protocol_path, region["box"]),
                })
        else:
            boxes = [{"site_number": 1, "box": box, "box_sha256": protocol["locked_inputs"]["box_sha256"]}]
        if args.site_number is not None:
            boxes = [region for region in boxes if int(region["site_number"]) == args.site_number]
            if len(boxes) != 1:
                raise SystemExit(f"Locked protocol does not contain exactly one site {args.site_number}")
            box = Path(boxes[0]["box"])
        if not args.receptor_pdb and protocol.get("locked_inputs", {}).get("receptor_pdb"):
            args.receptor_pdb = resolve_locked_path(
                protocol_path, protocol["locked_inputs"]["receptor_pdb"]
            )
        for path, key, label in ((receptor, "receptor_sha256", "receptor"),):
            if not path.is_file():
                raise SystemExit(f"Locked {label} not found: {path}")
            if sha256(path) != protocol["locked_inputs"][key]:
                raise SystemExit(f"Locked {label} hash mismatch; rerun the control for the changed input")
        for region in boxes:
            path = Path(region["box"])
            if not path.is_file():
                raise SystemExit(f"Locked docking box not found: {path}")
            expected = region.get("box_sha256")
            if expected and sha256(path) != expected:
                raise SystemExit(f"Locked docking-box hash mismatch for site {region['site_number']}")
        parameters = protocol["parameters"]
        workflow_status = "CONTROL_APPROVED" if kind == CONTROL_VALIDATED else kind.upper().replace("-", "_")
        print("Selected protocol:")
        print(f"  Target: {protocol.get('target', Path(receptor).stem)}")
        print(f"  Protocol type: {protocol_type_label(kind)}")
        print(f"  Evidence basis: {protocol.get('evidence_basis', 'not recorded by this older protocol')}")
        print(f"  Screening authority: {protocol.get('screening_authority', 'control approval')}")
        print(f"  Created: {str(protocol.get('created_utc', 'not recorded'))[:10]}")
        print(f"  Docking sites: {len(boxes)}")
        for region in boxes:
            print(f"    Site {region['site_number']}: {Path(region['box']).name}")
    else:
        if not args.receptor or not (args.box or args.boxes):
            parser.error("--exploratory requires --receptor and --box/--boxes")
        if min(args.seeds, args.conformers, args.exhaustiveness, args.num_modes) < 1:
            parser.error("exploratory seeds, conformers, exhaustiveness, and num-modes must be positive")
        if args.base_seed < 0 or args.rmsd_prune < 0:
            parser.error("exploratory base seed and RMSD pruning threshold must be non-negative")
        receptor = args.receptor.expanduser().resolve()
        explicit_boxes = args.boxes or [args.box]
        boxes = [
            {"site_number": index, "box": value.expanduser().resolve()}
            for index, value in enumerate(explicit_boxes, 1)
        ]
        box = Path(boxes[0]["box"])
        if not receptor.is_file() or any(not Path(item["box"]).is_file() for item in boxes):
            parser.error("exploratory receptor and every selected box must exist")
        engine = args.engine or "vina"
        parameters = {
            "ph": args.ph, "conformers_per_state": args.conformers,
            "ensemble_seed": args.base_seed, "forcefield": args.forcefield,
            "rmsd_prune_angstrom": args.rmsd_prune,
            "tautomers_enumerated": not args.skip_tautomers,
            "charge_model": args.charge_model,
            "macrocycle_treatment": "flexible_meeko" if engine == "vina" else "rigid_conformer_ensemble",
            "exhaustiveness": args.exhaustiveness, "num_modes": args.num_modes,
            "energy_range_kcal_per_mol": args.energy_range,
            "seeds": [args.base_seed + index for index in range(args.seeds)],
        }
        protocol_path = None
        workflow_status = "EXPLORATORY_NO_CONTROL"

    if engine == 'adgpu':
        from docking_universal.ad4_gpu import Ad4Settings, read_settings, grid_geometry
        if not args.protocol:
            for key in ('exhaustiveness','num_modes','energy_range_kcal_per_mol'):parameters.pop(key)
            parameters['macrocycle_treatment']='unsupported_experimental_ad4'
            parameters['ad4']=Ad4Settings(lga_runs=args.ad4_runs,heuristic_cap=args.ad4_heuristic_cap).to_dict()
        read_settings(parameters)
        for region in boxes:
            geometry={}
            for line in Path(region['box']).read_text().splitlines():
                line = line.split('#', 1)[0]
                if '=' in line:
                    key,value=map(str.strip,line.split('=',1))
                    if key in {'center_'+a for a in 'xyz'}|{'size_'+a for a in 'xyz'}:geometry[key]=float(value)
            actual=grid_geometry(geometry)
            if args.protocol and region.get('ad4_grid')!=actual:
                raise SystemExit('AD4 map extents differ from the locked protocol; create a new AD4 protocol')
            region['ad4_grid']=actual

    gnina = find_gnina()
    boltz = find_boltz() if args.pose_ranking == "consensus" else None
    try:
        ranking_method = resolve_pose_ranking(args.pose_ranking, engine, args.analysis,
                                              gnina_available=gnina is not None, boltz_available=boltz is not None)
    except ValueError as exc:
        parser.error(str(exc))
    if args.boltz_affinity and (ranking_method != "consensus" or not boltz.affinity_available):
        parser.error("Boltz-2 affinity requires combined pose ranking and the local affinity checkpoint")
    if args.pose_ranking == "auto" and ranking_method == "engine" and engine == "vina" and args.analysis != "none":
        print("Local GNINA is unavailable. Results will be ranked by Vina energy.")

    if args.check_only:
        print("Input check: PASS")
        print(f"Engine: {engine}")
        print(f"Pose ranking: {POSE_RANKING_LABELS[ranking_method]}")
        print(f"Independent seeds: {len(parameters['seeds'])}")
        print(f"Docking sites: {len(boxes)}")
        if protocol_path:
            print(f"Protocol status: {protocol_type_label(kind)}; locked inputs verified")
        else:
            print("Protocol status: exploratory, no reusable protocol")
        return

    out = args.out.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    def feedback(phase, message):
        write_screening_progress(out, phase, message)
    project = Path(__file__).resolve().parent.parent
    cli = Path(os.environ.get("DOCKING_UNIVERSAL_CLI", project / "bin/docking-universal"))
    libexec = Path(os.environ.get("DOCKING_UNIVERSAL_LIBEXEC", project / "libexec"))
    # A 2D depiction documents the submitted chemical graph independently of
    # any docking pose. Its filename follows the authoritative input SDF.
    feedback('depiction', 'Drawing the submitted molecule…')
    run([
        cli, "depict2d", ligand,
        "--out-dir", out / "depiction", "--format", "png",
    ])
    conformers = int(parameters["conformers_per_state"])
    seeds = [int(seed) for seed in parameters["seeds"]]
    job_count = conformers * len(seeds) * len(boxes)
    print(f"Reusable protocol: {protocol_path}" if protocol_path else "Exploratory workflow: no reusable protocol")
    print(f"Planned docking jobs: {conformers} conformers × {len(seeds)} seeds × {len(boxes)} sites = {job_count} jobs")
    if not args.non_interactive and sys.stdin.isatty():
        answer = input("Run docking with these recorded settings? [y/N]: ").strip().lower()
        if answer not in {"y", "yes"}:
            raise SystemExit("Cancelled")

    ensemble = out / "independent_ensemble.sdf"
    similarity_check = None
    if protocol_path:
        from docking_universal.services.ligand_similarity import screen_ligand, warning_text
        similarity_check = screen_ligand(ligand, protocol_path, protocol, boxes)
        notice = warning_text(similarity_check)
        if notice:
            print(f"Experimental ligand warning for {ligand.stem} · {notice}", flush=True)
        if similarity_check["issues"]:
            print("Some experimental ligand comparisons were unavailable. See screen_manifest.json.",
                  file=sys.stderr)
    ensemble_command = [
        sys.executable, libexec / "docking-universal-ensemble.py", ligand,
        "--out", ensemble, "--ph", parameters["ph"], "--conformers", conformers,
        "--seed", parameters.get("ensemble_seed", seeds[0]),
        "--forcefield", parameters.get("forcefield", "mmff94"),
        "--rmsd-prune", parameters.get("rmsd_prune_angstrom", 0.75),
    ]
    if parameters.get("tautomers_enumerated", True) is False:
        ensemble_command.append("--skip-tautomers")
    state_label = ('protonation/tautomer states' if parameters.get('tautomers_enumerated', True)
                   else 'protonation states (tautomer enumeration off)')
    feedback('ligands', f"Preparing {state_label} at pH {parameters['ph']:g} and starting conformers…")
    run(ensemble_command)
    prep = out / "ligand_preparation"
    feedback('ligand_atoms', 'Preparing ligand docking atoms and charges…')
    run([
        cli, "ligands", ensemble, "--out", prep,
        "--target-engines", engine, "--geometry-mode", "preserve",
        "--charge-model", parameters["charge_model"],
    ])
    score_files = []
    site_roots = []
    for region in boxes:
        site_number = int(region["site_number"])
        site_progress = f"{site_number} ({len(boxes)} selected)" if args.site_number is not None else f"{site_number}/{len(boxes)}"
        site_root = out if len(boxes) == 1 else out / f"site_{site_number}"
        site_roots.append((site_number, site_root, Path(region["box"])))
        for seed in seeds:
            docking = site_root / f"seed_{seed}" / "docking"
            command = [
                cli, "dock", "--engine", engine,
                "--receptor", receptor, "--ligands", prep / "pdbqt_ligands",
                "--config", region["box"], "--out", docking,
                "--seed", seed, "--skip-existing",
            ]
            if engine == 'adgpu':
                command += ['--ad4-settings',json.dumps(parameters['ad4'])]
            else:
                command += ['--exhaustiveness',parameters['exhaustiveness'],'--num-modes',parameters['num_modes'],
                            '--energy-range',parameters['energy_range_kcal_per_mol']]
            if args.engine_command:
                command += ["--engine-command", args.engine_command]
            if args.engine_env:
                command += ["--engine-env", args.engine_env]
            feedback('docking', f'Docking site {site_progress}, repeat {seeds.index(seed) + 1}/{len(seeds)} (seed {seed})…')
            run(command)
            scores = docking.parent / "scores.csv"
            run([cli, "collect", docking, "--out", scores])
            score_files.append((site_number, seed, scores))

    combined = out / "all_scores.csv"
    rows = []
    fields = []
    for site_number, seed, path in score_files:
        with path.open(newline="") as handle:
            reader = csv.DictReader(handle)
            fields = reader.fieldnames or fields
            for row in reader:
                rows.append({"site": site_number, "seed": seed, **row})
    with combined.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["site", "seed", *fields])
        writer.writeheader()
        writer.writerows(rows)
    from docking_universal.pocket_metadata import region_display_labels
    site_labels = region_display_labels(boxes)
    manifest = {
        "workflow": "target_locked_unknown_docking" if protocol_path and kind == CONTROL_VALIDATED else "exploratory_unknown_docking",
        "completion_status": workflow_status,
        "protocol": str(protocol_path) if protocol_path else None,
        "protocol_source_file_name": protocol_source_file_name if protocol_path else None,
        "protocol_type": kind if protocol_path else None,
        "protocol_sha256": sha256(protocol_path) if protocol_path else None,
        "ligand": str(ligand),
        "ligand_sha256": sha256(ligand),
        "ligand_similarity": similarity_check,
        "receptor": str(receptor),
        "box": str(box),
        "boxes": [{"site_number": region["site_number"], "box": str(region["box"]),
                   "display_label": site_labels.get(str(region.get("box_label")),
                                                    f"Site {region['site_number']}")} for region in boxes],
        "docking_site_count": len(boxes),
        "engine": engine,
        "pose_ranking": ranking_method,
        "boltz_affinity_requested": args.boltz_affinity,
        "site_pose_rankings": [],
        **({'scoring_function':'AD4','ad4_settings':parameters['ad4'],
            'ad4_grids':[region['ad4_grid'] for region in boxes]} if engine=='adgpu' else {}),
        "seeds": seeds,
        "ensemble_parameters": {
            "ph": parameters["ph"],
            "conformers_per_state": conformers,
            "ensemble_seed": parameters.get("ensemble_seed", seeds[0]),
            "forcefield": parameters.get("forcefield", "mmff94"),
            "rmsd_prune_angstrom": parameters.get("rmsd_prune_angstrom", 0.75),
            "tautomers_enumerated": parameters.get("tautomers_enumerated", True),
            "charge_model": parameters["charge_model"],
        },
        "docking_job_count": job_count,
        "scientific_warning": (
            "Scores and poses require independent scientific interpretation."
            if protocol_path and kind == CONTROL_VALIDATED
            else "EXPLORATORY: no approved target-specific pose-recovery control was available."
        ),
    }
    (out / "screen_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    if args.analysis != "none":
      for site_number, site_root, site_box in site_roots:
        analysis = site_root / "pose_analysis"
        site_progress = site_number if args.site_number is not None else f"{site_number}/{len(boxes)}"
        feedback('clustering', f'Grouping similar docked poses for site {site_progress}…')
        run([
            cli, "cluster-poses", "--docking-root", site_root,
            "--ligand-work", prep / "ligand_work", "--engine", engine,
            "--receptor", args.receptor_pdb.expanduser().resolve() if args.receptor_pdb else (receptor.with_suffix(".pdb") if receptor.with_suffix(".pdb").is_file() else receptor),
            "--out", analysis, "--cluster-rmsd", args.cluster_rmsd,
            "--representatives", args.representatives, "--mk-export", args.mk_export,
        ])
        if engine == "gnina":
            try:
                ranking = read_native_search_scores(analysis)
            except (OSError, ValueError, RuntimeError, KeyError) as error:
                manifest["site_pose_rankings"].append({
                    "site": site_number, "method": "gnina-native", "status": "failed", "message": str(error),
                })
                (out / "screen_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
                raise SystemExit(f"GNINA score verification failed for site {site_number}: {error}") from None
            manifest["site_pose_rankings"].append({
                "site": site_number, "method": "gnina-native", "status": "completed",
                "representatives": [{
                    "rank": row["rank"], "cluster": row["cluster_id"], "pose": row["pose_id"],
                    "source": "gnina", "cnnscore": row["cnnscore"], "cnnaffinity_pk": row["cnnaffinity_pk"],
                } for row in ranking["clusters"][:args.representatives]],
            })
        if ranking_method != "engine":
            feedback('gnina', f'Rescoring Vina poses with GNINA for site {site_progress}…')
            ranking = rescore(analysis, receptor, gnina)
            scored = {"site": site_number, "method": "gnina", "status": ranking["status"]}
            if args.boltz_affinity:
                scored["boltz_affinity"] = {"status": "unavailable"}
            if ranking["status"] == "failed":
                print(f"GNINA rescoring failed for site {site_number}: {ranking['message']}", file=sys.stderr)
                scored.update(method="engine", message=ranking["message"])
            elif ranking_method == "consensus":
                feedback('boltz', f'Predicting and scoring Boltz-2 poses for site {site_number}/{len(boxes)}…')
                result = rescore_consensus(analysis, site_box, gnina, boltz, ranking,
                                           predict_affinity=args.boltz_affinity)
                if args.boltz_affinity:
                    scored["boltz_affinity"] = result["boltz_affinity"]
                if result["status"] == "completed" and result["candidates"]:
                    scored.update(method="consensus", eligible_boltz_poses=len(result["candidates"]),
                                  lead_source=result["clusters"][0]["method"], rejected=result["rejected"])
                    ranking = result
                elif result["status"] == "completed":
                    scored.update(status="fallback", message="No Boltz-2 pose passed screening",
                                  eligible_boltz_poses=0, rejected=result["rejected"])
                else:
                    scored.update(status="fallback", message=result["message"])
                    print(f"Combined ranking unavailable for site {site_number}: {result['message']}", file=sys.stderr)
            if ranking["status"] == "completed":
                scored["representatives"] = [{
                    "rank": row["rank"], "cluster": row["cluster_id"], "pose": row["pose_id"],
                    "source": row.get("method", "vina"), "cnnscore": row["cnnscore"],
                    **({"cnnaffinity_pk": row["cnnaffinity_pk"]} if "cnnaffinity_pk" in row else {}),
                } for row in ranking["clusters"][:args.representatives]]
            manifest["site_pose_rankings"].append(scored)
        if args.analysis == "representatives":
            feedback('visuals', f'Rendering representative 3D views for site {site_number}/{len(boxes)}…')
            run([
                cli, "render3d", analysis / "representative_browser.pml",
                "--out", analysis / "representative_browser.png",
                "--session-out", analysis / "representative_browser.pse", "--pymol", args.pymol,
            ])
            for cluster_dir in sorted(analysis.glob("cluster_*")):
                if not cluster_dir.is_dir():
                    continue
                feedback('visuals', f'Rendering site {site_number}, {cluster_dir.name}…')
                run([
                    cli, "render3d", cluster_dir / "representative.pml",
                    "--out", cluster_dir / "representative.png",
                    "--session-out", cluster_dir / "representative.pse", "--pymol", args.pymol,
                ])
                feedback('interactions', f'Calculating PLIP contacts and drawing 2D interactions: site {site_number}, {cluster_dir.name}…')
                run([
                    cli, "interactions", cluster_dir / "complex.pdb",
                    "--out-dir", cluster_dir / "interactions", "--plip-command", args.plip_command,
                    "--skip-native-visuals", "--typed-ligand-sdf", cluster_dir / "representative.sdf",
                    "--ligand-resname", "UNL", "--ligand-chain", "Z", "--ligand-position", "1",
                ])
                interaction_scene = cluster_dir / "interactions" / "complex_plip_all_in_one.pml"
                if interaction_scene.is_file():
                    feedback('visuals', f'Rendering 3D contacts: site {site_number}, {cluster_dir.name}…')
                    run([
                        cli, "render3d", interaction_scene,
                        "--out", cluster_dir / "interactions" / "complex_plip_all_in_one.png",
                        "--session-out", cluster_dir / "interactions" / "complex_plip_all_in_one.pse",
                        "--contact-residue-labels",
                        "--pymol", args.pymol,
                    ])
    if manifest["site_pose_rankings"]:
        staged = out / ".screen_manifest.json.tmp"
        staged.write_text(json.dumps(manifest, indent=2) + "\n")
        staged.replace(out / "screen_manifest.json")
    feedback('finished', 'Compound processing finished; advancing to the next compound or library report…')
    print(f"Unknown docking complete: {out}")
    print(f"Combined scores: {combined}")


if __name__ == "__main__":
    main()
