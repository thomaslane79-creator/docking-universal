"""Shared sources, validation endpoints and limits for displayed scores."""
from dataclasses import dataclass
from html import escape


@dataclass(frozen=True)
class ScoreGuide:
    name: str
    interpretation: str
    validation: str
    limit: str
    sources: tuple[tuple[str, str], ...] = ()

    def text(self):
        return "\n\n".join((self.interpretation, self.validation, self.limit))

    def markup(self):
        citations = " · ".join(f'<a href="{escape(url, quote=True)}"><u>{escape(label)}</u></a>'
                               for label, url in self.sources)
        text = f"<b>{escape(self.name)}</b> · " + escape(" ".join((self.interpretation, self.validation, self.limit)))
        return text + (f"<br/>{citations}" if citations else "")

    def markdown(self):
        sources = " · ".join(f"[{name}]({url})" for name, url in self.sources)
        return f"**{self.name}**\n\n{self.text()}" + (f"\n\n{sources}" if sources else "")


VINA = ("Trott & Olson · AutoDock Vina (2010)", "https://doi.org/10.1002/jcc.21334")
GNINA = ("McNutt et al. · GNINA 1.3 (2025)", "https://doi.org/10.1186/s13321-025-00973-x")
BOLTZ = ("Passaro et al. · Boltz-2 preprint (2025)", "https://doi.org/10.1101/2025.06.14.659707")
POSEX = ("PoseX cross-docking dataset", "https://huggingface.co/datasets/CataAI/PoseX")
ENERGY_LIMIT = ("Compare scores within the same scoring function, receptor preparation and search conditions. "
                "Docking energies are approximate ranking values. Absolute affinity and binding require "
                "separate evidence.")

GUIDES = {
    "vina": ScoreGuide(
        "Vina docking energy",
        "Lower values rank poses under the Vina scoring function, in kcal/mol.",
        "The Vina paper evaluated docking against experimental complex structures using pose RMSD "
        "and compared predicted affinities with experimental data in its benchmark.",
        ENERGY_LIMIT, (VINA,)),
    "qvinaw": ScoreGuide(
        "QuickVina-W docking energy",
        "QuickVina-W uses the Vina scoring function with a search designed for wider boxes.",
        "The QuickVina-W paper tested blind docking by comparing recovered poses with deposited "
        "ligand structures, along with search timing.",
        ENERGY_LIMIT,
        (("Hassan et al. · QuickVina-W (2017)", "https://doi.org/10.1038/s41598-017-15571-7"), VINA)),
    "adgpu": ScoreGuide(
        "AutoDock4 docking energy",
        "AutoDock-GPU reports AD4 scores in kcal/mol. Lower values rank poses under its grid-based scoring model.",
        "AutoDock4 was evaluated against experimental poses in redocking and cross-docking. "
        "The GPU implementation was benchmarked for search performance.",
        "AD4 depends on receptor and ligand charge and atom typing. Compare scores on the AD4 scale "
        "under the same preparation. Experimental affinity requires independent evidence.",
        (("Morris et al. · AutoDock4 (2009)", "https://doi.org/10.1002/jcc.21256"),
         ("Santos-Martins et al. · AutoDock-GPU (2021)", "https://doi.org/10.1021/acs.jctc.0c01006"))),
    "gnina_energy": ScoreGuide(
        "GNINA docking energy",
        "The docking-energy column from a native GNINA search is its Vina-style minimized score in kcal/mol. "
        "The CNNscore column carries the learned pose rank.",
        "The GNINA paper compared the search and scoring workflow using redocking and cross-docking against "
        "experimental poses.",
        ENERGY_LIMIT, (GNINA, VINA)),
    "gnina": ScoreGuide(
        "GNINA CNNscore",
        "GNINA’s convolutional neural network assigns a unitless score for how plausible the pose looks on "
        "the scored receptor. Higher scores rank first "
        "within the retained GNINA ranking.",
        "The GNINA paper tested rank-one pose recovery against experimental structures in both redocking "
        "and cross-docking. Docking Universal separately calibrates pose recovery for supported workflows.",
        "A raw CNNscore is neither a binding probability nor an affinity. Its reliability depends on "
        "the model, receptor, sampling and similarity to training examples.", (GNINA,)),
    "consensus": ScoreGuide(
        "GNINA score on a Boltz-2 pose",
        "Boltz-2 generates a complex. Docking Universal scores its retained pose with GNINA on the predicted "
        "receptor. GNINA’s convolutional neural network assigns a unitless CNNscore for pose plausibility. "
        "Higher CNNscores rank first in the Vina–Boltz-2 comparison.",
        "The publications assessed co-folded structures and GNINA pose recovery on their respective benchmarks. "
        "Docking Universal fit separate recovery curves for Vina-led and Boltz-2-led runs.",
        "The CNNscore describes the generated pose and receptor. Use a matching pose-recovery calibration "
        "where available. Affinity and the identity of the true binding site require separate evidence.",
        (GNINA, BOLTZ)),
    "p2rank": ScoreGuide(
        "P2Rank pocket score and probability",
        "The raw score prioritizes plausible pockets within one prediction run. When present, P2Rank's "
        "model-specific probability estimates how often pockets with similar scores were real sites "
        "in the calibration data.",
        "P2Rank was evaluated by comparing predicted pocket locations with deposited ligands. "
        "On Docking Universal’s 371 distinct PoseX-CD pairs, 301 experimental sites matched "
        "pocket 1 and 342 matched one of the top two by the 4 Å pocket-center criterion.",
        "Finding the site and covering the ligand with the search box are separate checks. "
        "The score and probability describe the pocket, independent of the specific compound you plan to dock.",
        (("Krivák & Hoksza · P2Rank (2018)", "https://doi.org/10.1186/s13321-018-0285-8"),
         ("P2Rank score and probability documentation",
          "https://github.com/rdk/p2rank/blob/develop/documentation/user-guide.md"), POSEX)),
    "fpocket": ScoreGuide(
        "fpocket score and druggability",
        "The pocket score ranks cavities from geometric and chemical descriptors. The separate druggability "
        "descriptor rates features associated with sites that can accommodate drug-like molecules.",
        "The cavity detector was tested by comparing candidate pockets with known ligand sites. "
        "The druggability model was evaluated on reference sites with documented ligandability.",
        "Use the ranking to prioritize regions for inspection. Druggability describes cavity characteristics. "
        "A specific ligand's affinity and pose require separate evidence.",
        (("Le Guilloux et al. · fpocket (2009)", "https://doi.org/10.1186/1471-2105-10-168"),
         ("Schmidtke & Barril · druggability (2010)", "https://doi.org/10.1021/jm100574m"))),
    "similarity": ScoreGuide(
        "Experimental ligand similarity",
        "Docking Universal uses Morgan fingerprints and a Tanimoto coefficient to flag chemical resemblance "
        "to an experimental ligand. The fingerprint uses the neutral parent without stereochemistry.",
        "Docking Universal checks whether candidate scaffolds have a compatible atom mapping and evaluates "
        "template-guided pose recovery separately against experimental poses.",
        "Fingerprint similarity describes chemical features. It does not establish the same pose, binding site, "
        "activity, or affinity. Exact chemical identity is checked separately.",
        (("Rogers & Hahn · Extended-connectivity fingerprints (2010)", "https://doi.org/10.1021/ci100050t"),)),
    "unrecorded": ScoreGuide(
        "Docking score with an unrecorded method",
        "The saved result does not identify its scoring function.",
        "A method-specific validation or source cannot be assigned to this value.",
        "Use results with a recorded scoring function for quantitative comparisons."),
}


def energy_guide(engine):
    return {
        "vina": "vina", "qvinaw": "qvinaw", "adgpu": "adgpu", "ad4": "adgpu",
        "gnina": "gnina_energy", "gnina minimized affinity (vina)": "gnina_energy",
    }.get(str(engine or "").lower(), "unrecorded")


def ranking_guides(rankings):
    keys = set()
    for site in rankings:
        for pose in site.get("representatives") or ():
            if pose.get("cnnscore") is not None:
                keys.add("consensus" if pose.get("source") == "boltz2" else "gnina")
    return [key for key in ("gnina", "consensus") if key in keys]
