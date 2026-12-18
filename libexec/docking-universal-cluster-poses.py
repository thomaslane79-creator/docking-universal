#!/usr/bin/env python
"""Cluster poses across seeds/conformers and select energy-ranked representatives.

Scientific method
-----------------
Poses are compared by symmetry-aware heavy-atom RMSD without coordinate fitting,
because every pose already shares the receptor coordinate frame. Chemical states
are clustered separately. Poses are processed from lowest energy to highest.
A pose joins its nearest existing representative within the cutoff (1.5 A by
default), or starts a new cluster. The representative is its lowest-energy member;
the default selected outputs are the three lowest-energy distinct clusters.

This is consensus organization, not validation. Cluster population and seed
support are reported but do not prove a pose is correct.
"""

import argparse
import csv
import json
import math
import os
import re
import shutil
import subprocess
from docking_universal.tool_commands import locate_script_tool, script_command
from docking_universal.meeko_export import export_sdf
from docking_universal.sdf_io import read_sdf, sdf_writer, write_pdb
import tempfile
from docking_universal.figure_theme import Common, Scene
from docking_universal.figure_drawing import pymol_color, pymol_output_settings, stroke, text as font_size
from docking_universal.services.reclustering import CURRENT_CLUSTERING_METHOD
from collections import defaultdict
from pathlib import Path


def parse_scores(path):
    scores = {}
    model = 0
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("MODEL"):
            fields = line.split()
            model = int(fields[1]) if len(fields) > 1 and fields[1].isdigit() else model + 1
        elif line.startswith("REMARK VINA RESULT:"):
            scores[model or 1] = float(line.split()[3])
        elif line.startswith("REMARK minimizedAffinity"):
            scores[model or 1] = float(line.split()[2])
        elif line.startswith("REMARK AD4 RESULT:"):
            scores[model or 1] = float(line.split()[3])
    return scores


def seed_from_path(path):
    for parent in path.parents:
        match = re.fullmatch(r"seed_(-?\d+)", parent.name)
        if match:
            return int(match.group(1))
    return None


def write_complex(receptor, ligand_pdb, output):
    receptor_lines = [
        line for line in receptor.read_text(errors="replace").splitlines()
        if line.startswith(("ATOM  ", "HETATM", "TER"))
    ]
    max_serial = max(
        (int(line[6:11]) for line in receptor_lines if line.startswith(("ATOM  ", "HETATM")) and line[6:11].strip().isdigit()),
        default=0,
    )
    ligand_source = ligand_pdb.read_text(errors="replace").splitlines()
    serial_map = {}
    for line in ligand_source:
        if line.startswith(("ATOM  ", "HETATM")) and line[6:11].strip().isdigit():
            serial_map[int(line[6:11])] = max_serial + len(serial_map) + 1
    ligand_lines = []
    for line in ligand_source:
        if line.startswith(("ATOM  ", "HETATM")):
            old = int(line[6:11])
            ligand_lines.append("HETATM" + f"{serial_map[old]:5d}" + line[11:])
        elif line.startswith("CONECT"):
            values = [int(line[index:index + 5]) for index in range(6, len(line), 5) if line[index:index + 5].strip().isdigit()]
            mapped = [serial_map[value] for value in values if value in serial_map]
            if len(mapped) >= 2:
                ligand_lines.append("CONECT" + "".join(f"{value:5d}" for value in mapped))
    output.write_text("\n".join(receptor_lines + ligand_lines + ["END"]) + "\n")


def safe_name(value):
    return str(value).replace("-", "m").replace(".", "p").replace("+", "p")


def set_ligand_pdb_info(molecule, resname="UNL", chain="Z", residue_number=1):
    """Give representative atoms unique conventional PDB residue metadata."""
    from rdkit import Chem

    counters = defaultdict(int)
    for atom in molecule.GetAtoms():
        symbol = atom.GetSymbol().upper()
        counters[symbol] += 1
        info = Chem.AtomPDBResidueInfo()
        info.SetName(f"{symbol}{counters[symbol]}"[:4].rjust(4))
        info.SetResidueName(resname[:3].rjust(3))
        info.SetResidueNumber(residue_number)
        info.SetChainId(chain[:1])
        info.SetIsHeteroAtom(True)
        atom.SetMonomerInfo(info)


def write_browser(output, receptor, selected, cutoff):
    """Write one PyMOL scene per selected cluster representative."""
    shutil.copy2(receptor, output / "receptor.pdb")
    lines = [
        "# Energy-ranked representatives of distinct cross-run pose clusters",
        f"# Each scene shows one representative and receptor residues within {cutoff:g} A.",
        "reinitialize",
        f"cd {output}",
        "load receptor.pdb, receptor",
        "hide everything, all",
        "remove (receptor and polymer.protein and hydro and neighbor elem C)",
        "show cartoon, receptor and polymer.protein",
        f"color {Scene.structure}, receptor and polymer.protein",
        f"set cartoon_transparency, {Scene.detail_transparency}, receptor",
        *pymol_output_settings(),
        f"set label_color, {pymol_color(Common.ink)}",
        f"set label_outline_color, {pymol_color(Common.background)}",
    ]
    objects = []
    sites = []
    labels = []
    for rank, cluster in enumerate(selected, start=1):
        pose = cluster["representative"]
        obj = f"cluster_{cluster['cluster_id']:03d}_E_{safe_name(pose['energy'])}"
        site = f"site_{cluster['cluster_id']:03d}_within_{safe_name(cutoff)}A"
        label = f"cluster_{cluster['cluster_id']:03d}_information"
        objects.append(obj)
        sites.append(site)
        labels.append(label)
        display = (
            f"Rank {rank} | Cluster {cluster['cluster_id']} | Energy {pose['energy']:.3f} kcal/mol | "
            f"Seeds {cluster['seed_support']} | Poses {cluster['pose_count']}"
        )
        lines.extend([
            f"load cluster_{cluster['cluster_id']:03d}/representative.sdf, {obj}",
            f"create {site}, byres (receptor within {cutoff:.3f} of {obj})",
            f"hide everything, {site}",
            f"show sticks, {site}",
            f"color {Scene.site_sticks}, {site} and elem C",
            f"util.cnc {site}",
            f"hide sticks, ({site} and hydro and neighbor elem C)",
            f"label {site} and name CA, \"%s%s/%s\" % (resn,resi,chain)",
            f"show sticks, {obj}",
            f"color {pymol_color(Common.ranks[rank-1] if rank <= 3 else Common.other)}, {obj} and elem C",
            f"util.cnc {obj}",
            f"pseudoatom {label}, selection={obj}, label=\"{display}\"",
            f"hide nonbonded, {label}",
            f"show labels, {label}",
            f"set label_size, {font_size(Scene.pocket_label_size)}, {label}",
        ])
    switchable = objects + sites + labels
    lines.append(f"group representative_browser, {' '.join(switchable)}")
    lines.extend(f"disable {name}" for name in switchable)
    for index, cluster in enumerate(selected):
        lines.extend([
            f"enable {objects[index]}", f"enable {sites[index]}", f"enable {labels[index]}",
            f"zoom {objects[index]} or {sites[index]}, 7", f"orient {objects[index]}",
            f"scene cluster_{cluster['cluster_id']:03d}, store",
            f"disable {objects[index]}", f"disable {sites[index]}", f"disable {labels[index]}",
        ])
    if selected:
        lines.extend([
            f"scene cluster_{selected[0]['cluster_id']:03d}, recall",
            "python", "from pymol import cmd",
            "cmd.set_key('RIGHT', lambda: cmd.scene('', 'next'))",
            "cmd.set_key('LEFT', lambda: cmd.scene('', 'previous'))", "python end",
        ])
    pml = output / "representative_browser.pml"
    pml.write_text("\n".join(lines) + "\n")
    return pml


def write_representative_pml(cluster_dir, cluster, cutoff, rank=None):
    """Write a standalone scene for one cluster representative."""
    pose = cluster["representative"]
    lines = [
        "# One energy-ranked cross-run cluster representative",
        "reinitialize",
        f"cd {cluster_dir}",
        "load ../receptor.pdb, receptor",
        "load representative.sdf, representative",
        f"create site, byres (receptor within {cutoff:.3f} of representative)",
        "hide everything, all", "remove (receptor and polymer.protein and hydro and neighbor elem C)", "show cartoon, receptor and polymer.protein",
        f"color {Scene.structure}, receptor", f"set cartoon_transparency, {Scene.detail_transparency}, receptor",
        "show sticks, site", f"color {Scene.site_sticks}, site and elem C", "util.cnc site",
        "hide sticks, (site and hydro and neighbor elem C)",
        "label site and name CA, \"%s%s/%s\" % (resn,resi,chain)",
        "show sticks, representative", f"color {pymol_color(Common.ranks[rank-1] if rank and rank <= 3 else Common.other)}, representative and elem C",
        "util.cnc representative", f"set stick_radius, {stroke(Scene.overlay_radius)}",
        *pymol_output_settings(), f"set label_color, {pymol_color(Common.ink)}", f"set label_outline_color, {pymol_color(Common.background)}",
        f"pseudoatom information, selection=representative, label=\"Cluster {cluster['cluster_id']} | Energy {pose['energy']:.3f} kcal/mol | Seeds {cluster['seed_support']} | Poses {cluster['pose_count']}\"",
        "hide nonbonded, information", "show labels, information", f"set label_size, {font_size(Scene.pocket_label_size)}, information",
        "zoom representative or site, 7", "orient representative",
    ]
    pml = cluster_dir / "representative.pml"
    pml.write_text("\n".join(lines) + "\n")
    return pml


def load_from_comparisons(root):
    """Load already typed pose SDFs and energies from redocking comparison folders."""
    from rdkit import Chem

    records = []
    for table in sorted(root.rglob("pose_comparison.csv")):
        comparison = table.parent
        seed = seed_from_path(table)
        conformer = comparison.name.removesuffix("_comparison")
        with table.open(newline="") as handle:
            for row in csv.DictReader(handle):
                model = int(row["model"])
                pose_path = comparison / f"pose_{model:03d}.sdf"
                molecule = next((m for m in read_sdf(pose_path, removeHs=True) if m), None)
                if molecule is None or not row.get("affinity_kcal_per_mol"):
                    continue
                records.append({
                    "molecule": molecule, "pose_path": pose_path, "source": table,
                    "seed": seed, "conformer": conformer, "model": model,
                    "energy": float(row["affinity_kcal_per_mol"]),
                })
    return records


def load_from_docking(root, ligand_work, exporter, engine, export_root):
    """Export raw PDBQT results with Meeko and recover typed pose molecules."""
    from rdkit import Chem

    records = []
    for pdbqt in sorted(root.rglob(f"*_{engine}.pdbqt")):
        if "ligand_preparation" in pdbqt.parts:
            continue
        ligand_id = pdbqt.name.removesuffix(f"_{engine}.pdbqt")
        source_sdf = ligand_work / f"{ligand_id}_opt.sdf"
        if not source_sdf.is_file():
            raise SystemExit(f"No typed source SDF for {pdbqt.name}: {source_sdf}")
        destination = export_root / f"{seed_from_path(pdbqt)}_{ligand_id}.sdf"
        result = export_sdf(exporter, pdbqt, destination)
        if result.returncode or not destination.is_file():
            raise SystemExit(f"Meeko export failed for {pdbqt}: {result.stderr or result.stdout}")
        scores = parse_scores(pdbqt)
        source = next((m for m in read_sdf(source_sdf, removeHs=False) if m), None)
        state = source.GetIntProp("DockingUniversal_State") if source and source.HasProp("DockingUniversal_State") else 1
        for model, molecule in enumerate(read_sdf(destination, removeHs=True), start=1):
            if molecule is None or model not in scores:
                continue
            records.append({
                "molecule": molecule, "pose_path": destination, "source": pdbqt,
                "seed": seed_from_path(pdbqt), "conformer": ligand_id, "model": model,
                "energy": scores[model], "state": state,
            })
    return records


def main():
    """Cluster retained poses and write energy-ranked representatives and scenes."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Scientific interpretation:
  A cluster represents poses with similar ligand geometry and placement in the
  fixed receptor frame. Fewer clusters indicate greater convergence, but neither
  cluster size nor docking energy proves that a binding mode is correct.

Typical cutoff choices:
  1.0 A  strict, separates modest pose differences
  1.5 A  default; moderately strict
  2.0 A  broader binding-mode grouping
  2.5-3.0 A broad; may merge meaningfully different poses

Representatives are the lowest-energy members of distinct clusters. Seed and
conformer support are reported separately as measures of search repeatability.
""",
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--comparison-root", type=Path, help="existing redocking comparison tree containing typed pose SDFs")
    source.add_argument("--docking-root", type=Path, help="raw cross-seed docking tree to export and cluster")
    source.add_argument("--retained-analysis", type=Path, help="recluster an existing pose analysis into a NEW directory, without exporting or docking again")
    parser.add_argument("--ligand-work", type=Path, help="typed per-conformer SDF directory; required with --docking-root")
    parser.add_argument("--engine", choices=("vina", "qvinaw", "adgpu", "gnina"), default="vina", help="Engine-specific output suffix; AD4 energies remain distinct")
    parser.add_argument("--receptor", type=Path, help="fixed receptor-frame PDB; retained analyses use their recorded receptor")
    parser.add_argument("--out", required=True, type=Path, help="cluster tables, all-pose SDF, representatives, and PyMOL scripts")
    parser.add_argument("--cluster-rmsd", type=float, default=1.5, help="symmetry-aware no-fit heavy-atom RMSD cutoff in A (default: 1.5)")
    parser.add_argument("--representatives", type=int, default=3, help="number of lowest-energy distinct clusters selected (default: 3)")
    parser.add_argument("--contact-cutoff", type=float, default=5.0, help="receptor neighborhood shown around representatives in A (default: 5.0)")
    parser.add_argument("--mk-export", default="mk_export.py", help="Meeko PDBQT-to-SDF pose exporter")
    args = parser.parse_args()
    if not math.isfinite(args.cluster_rmsd) or args.cluster_rmsd <= 0 or args.representatives < 1:
        parser.error("cluster RMSD and representative count must be positive")
    if not math.isfinite(args.contact_cutoff) or args.contact_cutoff <= 0:
        parser.error("contact cutoff must be finite and positive")
    retained_hashes = None
    if args.retained_analysis:
        args.retained_analysis = args.retained_analysis.expanduser().resolve()
        recorded_receptor = args.retained_analysis / 'receptor.pdb'
        if args.receptor and args.receptor.expanduser().resolve().read_bytes() != recorded_receptor.read_bytes():
            parser.error('Reclustering cannot change the retained receptor')
        args.receptor = recorded_receptor
        if args.out.expanduser().resolve().exists():
            parser.error('Reclustering requires a new output directory; original results are never overwritten')
    if not args.receptor:
        parser.error('--receptor is required unless using --retained-analysis')
    if not args.receptor.expanduser().is_file():
        parser.error("receptor PDB not found")
    if args.docking_root and not args.ligand_work:
        parser.error("--ligand-work is required with --docking-root")

    from rdkit import Chem
    from rdkit.Chem import rdMolAlign

    output = args.out.expanduser().resolve()
    with tempfile.TemporaryDirectory(prefix="docking-universal-cluster-") as tmp:
        if args.retained_analysis:
            from docking_universal.services.reclustering import load_retained_records
            records, retained_hashes = load_retained_records(args.retained_analysis, args.engine)
        elif args.comparison_root:
            records = load_from_comparisons(args.comparison_root.expanduser().resolve())
        else:
            exporter = locate_script_tool(args.mk_export) if Path(args.mk_export).name == args.mk_export else args.mk_export
            if not exporter or not Path(exporter).is_file():
                parser.error(f"Meeko exporter not found: {args.mk_export}")
            records = load_from_docking(
                args.docking_root.expanduser().resolve(), args.ligand_work.expanduser().resolve(),
                Path(exporter), args.engine, Path(tmp),
            )
    if not records:
        raise SystemExit("No scored poses were found")
    output.mkdir(parents=True, exist_ok=False if args.retained_analysis else True)

    # Separate incompatible chemical states before RMSD clustering.
    groups = defaultdict(list)
    for index, record in enumerate(records):
        molecule = record["molecule"]
        smiles = Chem.MolToSmiles(Chem.RemoveHs(molecule), isomericSmiles=True)
        state = record.get("state", smiles)
        groups[(state, smiles)].append(index)

    clusters = []
    next_cluster_id = 1
    for (state, smiles), indices in groups.items():
        local_clusters = []
        ordered = sorted(indices, key=lambda index: (records[index]["energy"], index))
        for index in ordered:
            molecule = records[index]["molecule"]
            distance, rank = min(
                ((rdMolAlign.CalcRMS(molecule, records[members[0]]["molecule"], maxMatches=100000), position)
                 for position, members in enumerate(local_clusters)),
                default=(math.inf, -1),
            )
            if distance <= args.cluster_rmsd:
                local_clusters[rank].append(index)
            else:
                local_clusters.append([index])
        for member_indices in local_clusters:
            representative_index = member_indices[0]
            energies = sorted(records[index]["energy"] for index in member_indices)
            seeds = sorted({records[index]["seed"] for index in member_indices if records[index]["seed"] is not None})
            conformers = sorted({records[index]["conformer"] for index in member_indices})
            clusters.append({
                "cluster_id": next_cluster_id, "state": state, "smiles": smiles,
                "pose_count": len(member_indices), "seed_support": len(seeds), "seeds": seeds,
                "conformer_support": len(conformers), "conformers": conformers,
                "best_energy": energies[0], "median_energy": energies[len(energies) // 2],
                "representative_index": representative_index,
                "representative": records[representative_index], "member_indices": member_indices,
            })
            next_cluster_id += 1
    clusters.sort(key=lambda cluster: (cluster["best_energy"], -cluster["seed_support"], -cluster["pose_count"]))
    selected = clusters[: args.representatives]

    inventory_fields = ["pose_id", "cluster_id", "selected_cluster", "seed", "conformer", "model", "energy_kcal_per_mol", "source"]
    with (output / "pose_inventory.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=inventory_fields)
        writer.writeheader()
        cluster_for_pose = {index: cluster for cluster in clusters for index in cluster["member_indices"]}
        selected_ids = {cluster["cluster_id"] for cluster in selected}
        for index, record in enumerate(records, start=1):
            cluster = cluster_for_pose[index - 1]
            writer.writerow({
                "pose_id": index, "cluster_id": cluster["cluster_id"],
                "selected_cluster": "yes" if cluster["cluster_id"] in selected_ids else "no",
                "seed": record["seed"], "conformer": record["conformer"], "model": record["model"],
                "energy_kcal_per_mol": record["energy"], "source": record["source"],
            })

    summary_fields = ["energy_rank", "cluster_id", "chemical_state", "best_energy_kcal_per_mol", "median_energy_kcal_per_mol", "pose_count", "seed_support", "conformer_support", "selected"]
    with (output / "cluster_summary.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=summary_fields)
        writer.writeheader()
        selected_ids = {cluster["cluster_id"] for cluster in selected}
        for rank, cluster in enumerate(clusters, start=1):
            writer.writerow({
                "energy_rank": rank, "cluster_id": cluster["cluster_id"], "chemical_state": cluster["state"],
                "best_energy_kcal_per_mol": cluster["best_energy"], "median_energy_kcal_per_mol": cluster["median_energy"],
                "pose_count": cluster["pose_count"], "seed_support": cluster["seed_support"],
                "conformer_support": cluster["conformer_support"],
                "selected": "yes" if cluster["cluster_id"] in selected_ids else "no",
            })

    all_writer = sdf_writer(output / "all_poses.sdf")
    for index, record in enumerate(records, start=1):
        molecule = Chem.Mol(record["molecule"])
        molecule.SetProp("_Name", f"pose_{index:04d}")
        molecule.SetIntProp("DockingUniversal_Seed", record["seed"] or 0)
        molecule.SetDoubleProp("DockingUniversal_Energy", record["energy"])
        all_writer.write(molecule)
    all_writer.close()
    if args.retained_analysis:
        # Preserve the original coordinate/energy records byte-for-byte rather
        # than round-trip serialization during an analysis-only revision.
        shutil.copy2(args.retained_analysis / 'all_poses.sdf', output / 'all_poses.sdf')

    for rank, cluster in enumerate(selected, 1):
        cluster_dir = output / f"cluster_{cluster['cluster_id']:03d}"
        cluster_dir.mkdir(exist_ok=True)
        molecule = Chem.Mol(cluster["representative"]["molecule"])
        molecule.SetProp("_Name", f"cluster_{cluster['cluster_id']:03d}_representative")
        writer = sdf_writer(cluster_dir / "representative.sdf")
        writer.write(molecule)
        writer.close()
        set_ligand_pdb_info(molecule)
        write_pdb(molecule, cluster_dir / "representative.pdb")
        write_complex(args.receptor.expanduser().resolve(), cluster_dir / "representative.pdb", cluster_dir / "complex.pdb")
        write_representative_pml(cluster_dir, cluster, args.contact_cutoff, rank=rank)
        metadata = {key: value for key, value in cluster.items() if key not in {"representative", "member_indices"}}
        metadata["representative"] = {
            key: str(value) if isinstance(value, Path) else value
            for key, value in cluster["representative"].items() if key != "molecule"
        }
        (cluster_dir / "cluster.json").write_text(json.dumps(metadata, indent=2) + "\n")

    browser = write_browser(output, args.receptor.expanduser().resolve(), selected, args.contact_cutoff)
    report = {
        "method": CURRENT_CLUSTERING_METHOD,
        "engine": args.engine,
        "scoring_function": "AD4" if args.engine == 'adgpu' else 'Vina',
        "cluster_rmsd_angstrom": args.cluster_rmsd,
        "pose_count": len(records), "chemical_state_count": len(groups),
        "cluster_count": len(clusters), "selected_representative_count": len(selected),
        "selected_cluster_ids": [cluster["cluster_id"] for cluster in selected],
        "representative_browser": str(browser),
    }
    if args.retained_analysis:
        from docking_universal.services.reclustering import input_hashes
        if input_hashes(args.retained_analysis) != retained_hashes:
            raise RuntimeError('Source analysis changed during reclustering; revision is not accepted')
        report.update(analysis_operation='recluster_retained_poses', new_docking_jobs=0,
                      source_analysis=str(args.retained_analysis), source_input_sha256=retained_hashes,
                      original_pose_order_preserved=True, original_coordinates_and_energies_unchanged=True)
    (output / "clustering_manifest.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"Clustered {len(records)} poses into {len(clusters)} distinct clusters at {args.cluster_rmsd:.2f} A")
    for rank, cluster in enumerate(selected, start=1):
        print(
            f"  {rank}) cluster {cluster['cluster_id']}: {cluster['best_energy']:.3f} kcal/mol; "
            f"{cluster['pose_count']} poses; {cluster['seed_support']} seeds"
        )
    print(f"Cluster summary: {output / 'cluster_summary.csv'}")
    print(f"Representative browser: {browser}")


if __name__ == "__main__":
    main()
