"""Tie reusable report artwork to the shared renderer that produced it."""

from functools import lru_cache
import hashlib
import json
from pathlib import Path

from .figure_theme import Common, Contact, Diagram, Layout, Plot, Scene


POCKET_OVERVIEW_STYLE = "ligand_evidence_v8"
CONTROL_CLUSTER_STYLE = "control_clusters_shared_legend_v5"
SCREENING_CLUSTER_STYLE = "screening_clusters_shared_legend_v3"
PAIRED_INTERACTION_STYLE = "paired_interactions_shared_legend_v2"
POSE_OVERLAY_STYLE = "pose_overlay"
DOCKING_REGION_STYLE = "docking_regions"
PANEL_LAYOUT_REVISION = 1

_LIBEXEC = Path(__file__).resolve().parents[1]
_POSEEDIT = _LIBEXEC / "docking_universal" / "poseedit_renderer"
# Hash only the groups that affect each layer. A heading change must not
# discard an expensive 3D render. A palette change must never reuse it.
_THEME_GROUPS = {
    "layout": (Layout, Plot, Contact),
    "panels": (Plot, Scene),
    "diagram": (Contact, Diagram),
    "contact_scene": (Scene, Contact),
}
_DRAWING = _LIBEXEC / "docking_universal" / "figure_drawing.py"
_RENDERER_FILES = {
    "panels": (
        _DRAWING,
        _LIBEXEC / "docking-universal-report-figures.py",
        _LIBEXEC / "docking_universal" / "pocket_metadata.py",
        _LIBEXEC / "docking_universal" / "pose_visuals.py",
    ),
    "layout": (
        _DRAWING,
        Path(__file__).resolve(),
        _LIBEXEC / "docking_universal" / "report_figure_layout.py",
    ),
    "diagram": (
        _DRAWING,
        _LIBEXEC / "docking-universal-render-poseedit.py",
        _LIBEXEC / "docking_universal" / "viewer" / "plip_contacts.py",
        *sorted(_POSEEDIT.glob("*.py")),
        *sorted(_POSEEDIT.glob("*.mjs")),
        *sorted(_POSEEDIT.glob("*.cjs")),
        *sorted((_POSEEDIT / "assets").glob("*.js")),
    ),
    "contact_scene": (
        _DRAWING,
        _LIBEXEC / "docking-universal-render3d.py",
        _LIBEXEC / "docking_universal" / "pose_visuals.py",
        _LIBEXEC / "docking_universal" / "viewer" / "figure_labels.py",
        _LIBEXEC / "docking_universal" / "viewer" / "plip_contacts.py",
    ),
}


@lru_cache(maxsize=16)
def _fingerprint(sources):
    signature = hashlib.sha256()
    for path, *_ in sources:
        signature.update(path.relative_to(_LIBEXEC).as_posix().encode())
        signature.update(b"\0")
        # Identical sources can be installed with Windows or Unix line endings.
        signature.update(hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).digest())
    return signature.hexdigest()


def renderer_fingerprint(*components):
    """Detect source edits without rereading the renderer for every image."""
    paths = sorted({path for component in components for path in _RENDERER_FILES[component]},
                   key=Path.as_posix)
    sources = []
    for path in paths:
        stat = path.stat()
        sources.append((path, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size))
    groups = {Common}
    for component in components:
        groups.update(_THEME_GROUPS[component])
    settings = {group.__name__: {k: v for k, v in vars(group).items() if not k.startswith("_")}
                for group in groups}
    data = json.dumps(settings, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(_fingerprint(tuple(sources)).encode() + data).hexdigest()


def figure_fingerprint(style):
    if style in (POSE_OVERLAY_STYLE, DOCKING_REGION_STYLE):
        return renderer_fingerprint("panels")
    if style == PAIRED_INTERACTION_STYLE:
        return renderer_fingerprint("layout", "diagram", "contact_scene")
    return renderer_fingerprint("layout", "panels")


def write_figure_style(image, style, **metadata):
    image.with_suffix(".metadata.json").write_text(json.dumps({
        **metadata,
        "figure_style": style,
        "layout_revision": PANEL_LAYOUT_REVISION,
        "renderer_sha256": figure_fingerprint(style),
        "sha256": hashlib.sha256(image.read_bytes()).hexdigest(),
    }, indent=2) + "\n")


def read_figure_style(image, style, metadata=None):
    """Return the receipt only for current renderer sources and intact artwork."""
    try:
        receipt = json.loads((metadata or image.with_suffix(".metadata.json")).read_text())
        if (isinstance(receipt, dict) and receipt.get("figure_style") == style
                and receipt.get("layout_revision") == PANEL_LAYOUT_REVISION
                and receipt.get("renderer_sha256") == figure_fingerprint(style)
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
