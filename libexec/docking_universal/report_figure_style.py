"""Identify the current report figure layouts and verify saved artwork."""

import hashlib
import json


POCKET_OVERVIEW_STYLE = "ligand_evidence_v8"
CONTROL_CLUSTER_STYLE = "control_clusters_shared_legend_v5"
SCREENING_CLUSTER_STYLE = "screening_clusters_shared_legend_v3"
PAIRED_INTERACTION_STYLE = "paired_interactions_shared_legend_v2"
PANEL_LAYOUT_REVISION = 1


def write_figure_style(image, style, **metadata):
    image.with_suffix(".metadata.json").write_text(json.dumps({
        **metadata,
        "figure_style": style,
        "layout_revision": PANEL_LAYOUT_REVISION,
        "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
    }, indent=2) + "\n")


def read_figure_style(image, style, metadata=None):
    """Return the receipt only if both its layout and image bytes match."""
    try:
        receipt = json.loads((metadata or image.with_suffix(".metadata.json")).read_text())
        if (isinstance(receipt, dict) and receipt.get("figure_style") == style
                and receipt.get("layout_revision", 1) == PANEL_LAYOUT_REVISION
                and receipt.get("sha256") == hashlib.sha256(image.read_bytes()).hexdigest()):
            return receipt
    except (OSError, ValueError):
        pass
    return {}


def checked_cluster_figure(image, style):
    """Allow figures to be absent, but prevent exporting a stale composite."""
    if image and not read_figure_style(image, style):
        raise SystemExit(f"Saved figure uses an outdated or unverified layout: {image.name}. "
                         "Regenerate the report from the retained docking results.")
    return image
