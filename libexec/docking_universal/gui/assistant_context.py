"""Project the current workflow screen onto a small, read-only help snapshot."""

from collections import defaultdict
from dataclasses import dataclass
import math
import re

from .protocol_help import DOCKING_METHOD_HELP, SETTINGS_HELP


SCREENS = {
    "study_setup_dock": (
        "Study setup",
        "Choose the study source, how to find docking regions, and whether to check recovery of a deposited ligand.",
    ),
    "preparation_progress": (
        "Prepare and detect",
        "This screen shows preparation and site discovery progress. A failed stage can have diagnostic details "
        "and reviewed recovery options. See the preparation controls and the Logs view for the exact diagnosis.",
    ),
    "central": (
        "Review and decide",
        "Compare selected regions in 3D with the pocket score and experimental ligand evidence. "
        "P2Rank scores rank predicted sites. A score does not estimate ligand binding affinity. "
        "Selecting a pocket or viewing ligand evidence does not approve the region.",
    ),
    "protocol_finalization_dock": (
        "Finalize protocol",
        "Save the reviewed receptor, approved regions, and settings as a reusable docking protocol. "
        "Creating the protocol is separate from screening new ligands.",
    ),
    "locked_protocol_screening_dock": (
        "Screen ligands",
        "This screen runs the saved protocol on a compound library. Analysis and ranking options control how "
        "generated poses are reviewed. The protocol determines the receptor and docking regions.",
    ),
    "screening_results_dock": (
        "Results review",
        "Select a compound and compare distinct pose clusters and their representative poses. Inspect "
        "proposed contacts using the interaction review. Docking scores prioritize predicted placements "
        "and do not establish experimental binding affinity.",
    ),
}


# Brief app-specific reference for questions outside the current screen.
METHODS = {
    **DOCKING_METHOD_HELP,
    "Scoring and pose recovery": (
        "AD4 and Vina scores use different functions and should not be compared as the same energy scale. "
        "A good score is not experimental affinity, and a high-ranked pose can miss the deposited pose. "
        "Pose recovery, contact patterns, and ranking provide different checks."
    ),
    "Follow-up analyses": (
        "Discuss how to investigate a docking result, for example why energy and GNINA favor different poses, "
        "what to check in PLIP contacts, or whether a retained experimental ligand gives a useful comparison. "
        "The experimental reference comparison uses an already observed ligand in the selected pocket and "
        "repeats the saved docking protocol. It compares the two docking scores and checks recovery of the "
        "experimental reference pose and contacts. A proposed calculation always needs user review."
    ),
    "Water in the pocket": (
        "A resolved water can bridge a ligand and receptor or be displaced by a ligand. "
        "Standard Docking Universal receptor preparation removes waters from the scored model. "
        "This workflow cannot measure the effect of a specific water or run explicit hydrated docking. "
        "Consider the deposited structural evidence and compare plausible water-mediated contacts when interpreting poses."
    ),
    "pH and protonation": (
        "pH and the pocket environment can shift protonation equilibria, affecting charge and hydrogen-bond patterns. "
        "The ligand preparation pH controls ligand state generation. It does not change a prepared receptor "
        "or calculate the local pH or residue pKa in the pocket. A protonation-sensitive interpretation "
        "requires separately justified receptor and ligand states."
    ),
    "Images and raw outputs": (
        "Use Study files in the toolbar to find registered reports, score tables, and interaction records. "
        "Use Save image… to export a PNG. For the original 2D diagram resolution, select the compound and cluster "
        "in Results review, open the 2D/3D interaction review when available, and choose Selected 2D interaction "
        "diagram — original resolution in Save image…. Open screening report displays published figure panels. "
        "Retained screening figure PNGs are in the report folder of the screening output, when produced. "
        "Use Open bundle location in Finalize protocol after a bundle exists. "
        "For independent analysis, use the retained pose files and prepared receptor if present. "
        "The assistant cannot read their contents, locate unregistered files, or generate new outputs."
    ),
}


def screen_snapshot(window):
    """Collect only named controls and counts. Do not ingest widget trees or study records."""
    target = getattr(window, "_workflow_target", "study_setup_dock")
    name, guidance = SCREENS.get(target, SCREENS["study_setup_dock"])
    state = window.state
    snapshot = {
        "name": name,
        "status": state.completion_status.value.replace("_", " "),
        "guidance": guidance,
        "settings": [],
    }

    def add(label, value, help_text=""):
        snapshot["settings"].append({"name": label, "value": str(value), "help": help_text})

    def toggle(label, widget, help_text=""):
        add(label, "On" if widget.isChecked() else "Off", help_text)

    def setup():
        panel = window.study_setup_panel
        add("Study source", panel.study_source.currentText())
        if panel.study_source.currentData() == "reuse":
            snapshot["guidance"] = panel.protocol_note.details_text
            return
        toggle("Redock experimental ligand", panel.redock_ligand, panel.redock_note.details_text)
        if panel.redock_ligand.isChecked():
            add("Control docking program", panel.control_engine.currentText(), panel.control_engine.toolTip())
            add("Control sampling", panel.control_tier.currentText(), panel.control_tier.toolTip())
        if not panel.site_mode.isHidden():
            add("Docking regions", panel.site_mode.currentText(), panel.site_guidance_note.details_text)
        if not panel.predict_with_ligand.isHidden():
            toggle("Predict additional pockets", panel.predict_with_ligand, panel.predict_with_ligand.toolTip())
        if not panel.pocket_engine.isHidden():
            add("Pocket detector", panel.pocket_engine.currentText(),
                "Automatic uses P2Rank when available and fpocket otherwise, depending on local tools. "
                "Pocket prediction analyzes the receptor geometry. Public PDB matching is a separate evidence lookup.")
        toggle("Search related public PDB structures", panel.pdb_evidence, panel.pdb_evidence.toolTip())
        if panel.pdb_evidence.isChecked():
            add("PDB search scope", panel.pdb_search_scope.currentText(), panel.pdb_search_scope.toolTip())
            add("Maximum Cα backbone RMSD", panel.pdb_backbone_rmsd.text(), panel.pdb_backbone_rmsd_help.details_text)

    if target == "study_setup_dock":
        setup()
    elif target == "preparation_progress":
        job = next((job for job in reversed(state.jobs) if job.stage in {
            "preparation_and_pocket_detection", "control_validation",
            "site_exploration", "receptor_parameterization",
        }), None)
        if job is not None:
            add("Latest preparation stage", job.stage.replace("_", " "))
            add("Preparation stage status", job.status.value.replace("_", " "))
    elif target == "central":
        add("Candidate regions", window.candidates.rowCount())
        add("Highlighted regions", len(window._selected_candidate_ids()))
        approved = () if any(item.kind == "select_pockets" for item in state.pending_decisions) else state.selected_pocket_ids
        add("Approved regions", len(approved))
        for label, widget in (("All pockets", window.all_pockets_toggle),
                              ("Hide all pockets", window.hide_pockets_toggle),
                              ("Search boxes", window.site_box_toggle)):
            if not widget.isHidden():
                toggle(label, widget, widget.toolTip())
    elif target == "protocol_finalization_dock":
        panel = window.protocol_finalization_panel
        if panel._awaiting_preparation:
            snapshot["guidance"] = (
                "Prepare the receptor with the approved docking regions before protocol settings become available."
            )
        elif panel._control_mode:
            snapshot["name"] = "Control and protocol"
            snapshot["guidance"] = "Run the known-ligand control after selecting the docking regions."
        else:
            for key in ("engine", "ph", "conformers", "seeds", "base_seed", "exhaustiveness",
                        "modes", "energy_range", "ad4_runs", "ad4_heuristic_cap"):
                widget = getattr(panel, key)
                if not widget.isHidden():
                    title, _, detail = SETTINGS_HELP[key]
                    if key == "engine":
                        add(title, widget.currentText(), widget.note.summary_text)
                    else:
                        add(title, widget.value(), detail)
    elif target == "locked_protocol_screening_dock":
        panel = window.screening_setup_panel
        ranking = panel.pose_ranking
        ranking_help = ranking.note.summary_text
        if not ranking.isEnabled():
            ranking_help += "\nThe selector is currently disabled. Availability depends on the protocol, analysis and local tools."
        add("Pose ranking", ranking.currentText(), ranking_help)
        if not panel.predict_boltz_affinity.isHidden():
            toggle("Predict Boltz-2 affinity", panel.predict_boltz_affinity, panel.predict_boltz_affinity.toolTip())
        if panel.cpu.isEnabled():
            threads = panel.cpu_override()
            cpu_value = (f"{threads} threads (custom)" if threads else panel.cpu.currentText())
        else:
            cpu_value = "Disabled for the current docking program"
        add("Docking CPU threads", cpu_value, "Applies to each search. A preview may be needed after changing this setting.")
        for key, getter in (("analysis", "currentText"), ("representatives", "value"),
                            ("cluster_rmsd", "text")):
            note = panel.inline_explanations[key]
            add(note.explanation_title, getattr(getattr(panel, key), getter)(), note.details_text)
    elif target == "screening_results_dock":
        toggle("Animate movement between sites", window.smooth_site_pan)
        add("Screening report recorded", "Yes" if any(
            artifact.kind == "screening_report" for artifact in state.artifacts
        ) else "No")
    return snapshot


@dataclass(frozen=True)
class SavedClusterSummary:
    display: str
    interpretation: str


def saved_cluster_summary(rows):
    """Summarize app-parsed clusters using only bounded, validated fields."""
    def integer(value):
        return int(str(value)) if re.fullmatch(r"[0-9]{1,9}", str(value)) else None

    def decimal(value):
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return number if math.isfinite(number) else None

    sites = defaultdict(list)
    for row in rows:
        cluster = integer(row.get("cluster_id"))
        if cluster is None:
            continue
        fields = {
            "cluster": cluster,
            "energy rank": integer(row.get("energy_rank")),
            "lowest cluster energy (kcal/mol)": decimal(row.get("best_energy_kcal_per_mol")),
            "population": integer(row.get("pose_count")),
            "seeds represented": integer(row.get("seed_support")),
            "starting shapes represented": integer(row.get("conformer_support")),
            "GNINA CNNscore": decimal(row.get("gnina_score")),
        }
        rank = "consensus rank" if row.get("combined_ranking") else "GNINA rank"
        fields[rank] = integer(row.get("gnina_rank"))
        sites[str(row.get("site", ""))].append((fields, rank))
    if not sites:
        return None
    site_label = "site" if len(sites) == 1 else "sites"
    lines = [f"Saved clusters · {sum(map(len, sites.values()))} across {len(sites)} {site_label}",
             "Leading clusters from up to three sites."]
    interpretation = [
        "The app shows the selected compound’s saved cluster leaders and their numerical values separately.",
        "Summaries cover leading clusters at up to three sites.",
    ]
    for index, (site, entries) in enumerate(sorted(sites.items())[:3], 1):
        title = site if site == "primary site" or re.fullmatch(r"site_[0-9]{1,6}", site) else f"Site {index}"
        lines.append(f"{title}: {len(entries)} clusters.")
        by_energy = sorted(
            (item for item, _ in entries if item["lowest cluster energy (kcal/mol)"] is not None),
            key=lambda item: item["lowest cluster energy (kcal/mol)"],
        )
        by_model = sorted(
            ((item, rank) for item, rank in entries if item[rank] is not None),
            key=lambda pair: pair[0][pair[1]],
        )
        if by_energy:
            lowest = by_energy[0]
            value = lowest["lowest cluster energy (kcal/mol)"]
            lines.append(f'Lowest docking energy · Cluster {lowest["cluster"]} ({value:.6g} kcal/mol)')
        if by_model:
            best, rank = by_model[0]
            value = best["GNINA CNNscore"]
            score = f" (CNNscore {value:.6g})" if value is not None else ""
            label = "Consensus" if rank == "consensus rank" else "GNINA"
            lines.append(f'{label} leader · Cluster {best["cluster"]}{score}')
        if by_energy and by_model:
            observation = "the same cluster" if lowest["cluster"] == best["cluster"] else "different clusters"
            interpretation.append(f"At {title}, docking energy and {label} favor {observation}.")
        leaders = by_energy[:3] + [item for item, _ in by_model[:3]]
        if not leaders:
            leaders = [item for item, _ in entries[:3]]
        seen = set()
        for item in leaders:
            if item["cluster"] in seen:
                continue
            seen.add(item["cluster"])
            labels = (
                f"{key} {value}" if isinstance(value, int) else f"{key} {value:.6g}"
                for key, value in item.items() if value is not None
            )
            lines.append(", ".join(labels))
    return SavedClusterSummary("\n".join(lines), "\n".join(interpretation))
