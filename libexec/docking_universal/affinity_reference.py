"""Provenance and interpretation shared by affinity explanations and reports."""
from html import escape


PUBLICATION = "Rich, Dodda & Price · 15-PGDH case study (ChemMedChem, 2026)"
PUBLICATION_URL = "https://doi.org/10.1002/cmdc.70531"
GNINA_NOTE = ("Docking Universal calculates GNINA pK on the receptor used to score the pose. "
              "The model was trained on mixed Ki, Kd and IC50 measurements.")
BOLTZ_NOTE = ("Docking Universal calculates Boltz-2 pIC50 in a separate affinity pass for the "
              "ligand and site on the predicted complex. Affinity estimates do not affect pose ranking.")
PILOT_NOTES = (
    "Published inputs for the 15-PGDH comparison: 43 experimental pKi measurements, saved poses "
    "and the authors’ Boltz-2 predictions. Docking Universal converted measured pKi to Ki in nM, "
    "rescored the authors’ saved Vina-minimized poses with GNINA, and calculated the correlations."
    "\n\n"
    "Spearman rank correlation with measured pKi was 0.26 for GNINA and 0.31 for Boltz-2. "
    "The paired 95% interval for the difference (GNINA minus Boltz-2) was −0.35 to +0.29. "
    "This single-target comparison measures rank agreement. Absolute Ki accuracy and "
    "performance on other targets remain unestablished."
)


def pilot_markup():
    """Use the same citation in HTML and ReportLab paragraphs."""
    notes = escape(PILOT_NOTES).replace("\n\n", "<br/><br/>")
    citation = f'<a href="{PUBLICATION_URL}"><u>{escape(PUBLICATION)}</u></a>'
    return f"{notes}<br/>{citation}"


def boltz_pic50(site):
    affinity = site.get("boltz_affinity") or {}
    raw = affinity.get("affinity_log10_ic50_um")
    return 6 - raw if affinity.get("status") == "completed" and raw is not None else None


def available_predictions(sites):
    """Include provenance only when a report displays an affinity prediction."""
    gnina = any(pose.get("cnnaffinity_pk") is not None
                for site in sites for pose in site.get("representatives", []))
    boltz = any(boltz_pic50(site) is not None for site in sites)
    return gnina, boltz
