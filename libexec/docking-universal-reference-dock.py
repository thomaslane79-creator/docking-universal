#!/usr/bin/env python3
"""Run the explicitly selected reference-ligand comparison from Results review."""

import argparse
import json
from pathlib import Path

from docking_universal.services.reference_dock import run_comparison, run_reference_panel


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True, type=Path)
    request = parser.parse_args().request
    try:
        plan = json.loads(request.read_text())
        mode = plan.get("mode")
        if mode in {"template_scan", "template_refine"}:
            from docking_universal.services.template_guidance import run_template_guidance, scan_templates
            runner = scan_templates if mode == "template_scan" else run_template_guidance
            runner(plan, request.parent)
        else:
            runner = run_reference_panel if mode == "reference_panel" else run_comparison
            runner(plan, request.parent, Path(__file__).resolve().parent)
    except Exception as exc:
        (request.parent / "error.txt").write_text(str(exc) + "\n", encoding="utf-8")
        raise


if __name__ == "__main__":
    main()
