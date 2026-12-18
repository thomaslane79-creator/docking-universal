#!/usr/bin/env python3
"""Render the approved local PoseEdit-style PLIP interaction diagram."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from docking_universal.poseedit_renderer import LAYOUT_REVISION
from docking_universal.browser_runtime import find_chromium, find_playwright_package
from docking_universal.report_figure_style import renderer_fingerprint
from docking_universal.viewer.plip_contacts import PAIRED_CONTACT_PREFIXES
from docking_universal.figure_drawing import diagram_theme

POLICY = "approved-poseedit-local-v1"


def command(*values, env=None):
    try:
        subprocess.run(tuple(map(str, values)), check=True, env=env, timeout=120)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f'Interaction diagram rendering timed out after {exc.timeout} seconds') from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ligand", type=Path, required=True)
    parser.add_argument("--receptor", type=Path, required=True)
    parser.add_argument("--plip-xml", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scale", type=int, choices=(1, 2, 3, 4), default=3)
    parser.add_argument("--ligand-spacing", type=int, choices=(15, 20, 25, 30), default=15,
                        help="2D layout spacing; retained 3D coordinates remain unchanged")
    parser.add_argument("--alignment-reference", type=Path, help="Experimental ligand SDF used only to align the 2D drawing")
    parser.add_argument("--renderer-policy", default=POLICY)
    parser.add_argument("--ligand-id", default="UNL")
    parser.add_argument("--node", default=os.environ.get("DOCKING_UNIVERSAL_NODE", "node"))
    parser.add_argument("--chrome", default=os.environ.get("DOCKING_UNIVERSAL_CHROME"))
    args = parser.parse_args()
    if args.renderer_policy != POLICY:
        raise ValueError(f"Unsupported renderer policy: {args.renderer_policy}")
    for path in (args.ligand, args.receptor, args.plip_xml):
        if not path.is_file():
            raise FileNotFoundError(path)
    node = shutil.which(args.node) or (Path(args.node) if Path(args.node).is_file() else None)
    if not node:
        raise FileNotFoundError("Node.js is required for the approved local renderer")
    root = Path(__file__).resolve().parent / "docking_universal" / "poseedit_renderer"
    playwright = find_playwright_package(root)
    if playwright is None:
        raise FileNotFoundError("Pinned Playwright is missing from the local diagram runtime. Repair the Docking Universal installation.")
    chrome = find_chromium(args.chrome)
    if chrome is None:
        raise FileNotFoundError("A local Chrome, Chromium or Microsoft Edge executable is required; check --chrome or DOCKING_UNIVERSAL_CHROME")
    output = args.output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="du-poseedit-") as temporary:
        work = Path(temporary)
        base_args = [sys.executable, root / "ligand_scene.py", args.ligand, "--output", work / "actual-pose-base.json",
                     "--spacing", args.ligand_spacing]
        if args.alignment_reference:
            base_args += ["--alignment-reference", args.alignment_reference]
        command(*base_args)
        command(sys.executable, root / "plip_scene.py", "--report", args.plip_xml,
                "--ligand", args.ligand, "--receptor", args.receptor,
                "--output-root", work, "--ligand-id", args.ligand_id)
        (work / "theme.json").write_text(json.dumps(diagram_theme(PAIRED_CONTACT_PREFIXES)), encoding="utf-8")
        command(sys.executable, root / "boundary_scene.py", "--output-root", work)
        command(node, root / "build_page.mjs", work, root / "assets")
        environment = os.environ.copy()
        environment["CHROME_PATH"] = str(chrome)
        environment["RENDER_SCALE"] = str(args.scale)
        command(node, root / "render.cjs", work, output, playwright, env=environment)
    collision = json.loads(Path(str(output) + ".collision-audit.json").read_text())
    packing = json.loads(Path(str(output) + ".packing-audit.json").read_text())
    crop = json.loads(Path(str(output) + ".crop-audit.json").read_text())
    failures = [item for item in packing.get("labels", []) if
                item.get("remainingGeometryHits", 0) or item.get("ambiguous") or item.get("contourGap", 0) > 12]
    failures += [item for item in packing.get("structures", []) if item.get("remainingGeometryHits", 0)]
    if collision.get("overlapCount") or failures:
        output.unlink(missing_ok=True)
        raise RuntimeError("Approved renderer could not produce a collision-free unambiguous layout")
    manifest = {
        "schema_name": "docking-universal-poseedit-render", "schema_version": 1,
        "renderer_policy": POLICY, "network_used": False, "scale": args.scale,
        "layout_revision": LAYOUT_REVISION,
        "renderer_sha256": renderer_fingerprint("diagram"),
        "ligand_spacing": args.ligand_spacing,
        "alignment_reference": str(args.alignment_reference.resolve()) if args.alignment_reference else None,
        "alignment_reference_sha256": hashlib.sha256(args.alignment_reference.read_bytes()).hexdigest() if args.alignment_reference else None,
        "ligand": str(args.ligand.resolve()), "receptor": str(args.receptor.resolve()),
        "plip_xml": str(args.plip_xml.resolve()), "collision_count": 0,
        "layout_failure_count": 0, "crop": crop,
    }
    output.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
