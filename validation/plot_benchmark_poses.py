#!/usr/bin/env python
"""Plot every returned benchmark pose, without cluster or score filtering."""
import argparse
import csv
import hashlib
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "libexec"))
from docking_universal.figure_drawing import gap, marker_area, stroke, text, themed_plot
from docking_universal.figure_theme import Common, Plot


@themed_plot
def main():
    import matplotlib.pyplot as plt
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--poses", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--title", required=True)
    args = parser.parse_args()
    with args.poses.open() as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError("No retained pose data.")
    for row in rows:
        row["rmsd"] = float(row["crystal_rmsd_angstrom"])
        row["energy"] = float(row["affinity_kcal_per_mol"])
        if not math.isfinite(row["rmsd"]) or row["rmsd"] < 0 or not math.isfinite(row["energy"]):
            raise ValueError("Unevaluable record; do not silently omit or fabricate a plotted value.")
    top = min(rows, key=lambda row: row["energy"])
    closest = min(rows, key=lambda row: row["rmsd"])
    fig, ax = plt.subplots(figsize=(10, 6.5))
    ax.scatter([row["rmsd"] for row in rows], [row["energy"] for row in rows],
               s=marker_area(38), color=Plot.unranked_pose, alpha=.7, linewidths=0, label=f"All returned poses ({len(rows)})")
    ax.scatter(top["rmsd"], top["energy"], s=marker_area(150), marker="D", color=Common.ranks[0], edgecolors=Common.ink,
               linewidths=stroke(.8), zorder=4, label="Lowest energy")
    ax.scatter(closest["rmsd"], closest["energy"], s=marker_area(240), marker="*", color=Common.ranks[1], edgecolors=Common.ink,
               linewidths=stroke(.8), zorder=5, label="Closest experimental pose")
    ax.set_title(args.title, fontsize=text(Plot.tick_size), pad=gap(16))
    ax.set_xlabel("Experimental-pose heavy-atom RMSD (Å; no fitting)", fontsize=text(Plot.note_size), labelpad=gap(10))
    ax.set_ylabel("Vina binding energy (kcal/mol)", fontsize=text(Plot.note_size), labelpad=gap(10))
    rmsds, energies = [row["rmsd"] for row in rows], [row["energy"] for row in rows]
    xpad = max(.15, max(rmsds) * .04)
    ypad = max(.15, (max(energies) - min(energies)) * .07)
    ax.set_xlim(0, max(rmsds) + xpad)
    ax.set_ylim(min(energies) - ypad, max(energies) + ypad)
    ax.grid(alpha=Plot.grid_alpha)
    ax.set_axisbelow(True)
    ax.tick_params(labelsize=text(12))
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="upper left", bbox_to_anchor=(0, -.18), ncol=3, frameon=False, fontsize=text(11, legend=True))
    fig.subplots_adjust(left=.12, right=.97, top=.89, bottom=.25)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out, dpi=Plot.dpi)
    plt.close(fig)
    audit = {"source": str(args.poses.resolve()), "source_sha256": hashlib.sha256(args.poses.read_bytes()).hexdigest(),
             "source_count": len(rows), "plotted_count": len(rows), "excluded": [],
             "score_cutoff": None, "rmsd_cutoff": None, "cluster_limit": None,
             "seeds": sorted({row["seed"] for row in rows}), "lowest_energy_pose": top,
             "closest_experimental_pose": closest}
    args.out.with_suffix(".json").write_text(json.dumps(audit, indent=2) + "\n")
    print(json.dumps({"count": len(rows), "lowest_energy": top, "closest": closest}, indent=2))


if __name__ == "__main__":
    main()
