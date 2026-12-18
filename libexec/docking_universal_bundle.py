"""Create and open portable Docking Universal protocol bundles."""

import hashlib
import json
import shutil
import tempfile
import zipfile
from pathlib import Path


CONTROL_VALIDATED = "control-validated"
LIGAND_GUIDED_EXPLORATORY = "ligand-guided-exploratory"
SITE_GUIDED_EXPLORATORY = "site-guided-exploratory"
PROTOCOL_TYPES = {
    CONTROL_VALIDATED,
    LIGAND_GUIDED_EXPLORATORY,
    SITE_GUIDED_EXPLORATORY,
}
STANDARD_AMINO_ACIDS = {
    "ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY", "HIS", "ILE",
    "LEU", "LYS", "MET", "PHE", "PRO", "SER", "THR", "TRP", "TYR", "VAL",
}


def build_receptor_modification_warning(rows, removal_occurred=True):
    """Create the durable, machine-readable warning stored in a protocol."""
    if not removal_occurred:
        return None
    rows = rows or []
    standard = sum(str(row.get("residue_name", "")).upper() in STANDARD_AMINO_ACIDS for row in rows)
    other = len(rows) - standard
    if rows:
        counts = []
        if standard:
            counts.append(f"{standard} standard amino-acid residue{' was' if standard == 1 else 's were'} removed")
        if other:
            counts.append(f"{other} other residue/component{' was' if other == 1 else 's were'} removed")
        summary = "The receptor model was changed: " + "; ".join(counts) + "."
    else:
        summary = ("The receptor was changed by explicit user-approved removal of unmatched components; "
                   "inspect the retained removal manifest and preparation log.")
    if standard:
        summary += " HIGH-SEVERITY STRUCTURAL MODIFICATION."
    return {
        "code": "user-approved-receptor-component-removal",
        "severity": "high" if standard else "warning",
        "summary": summary,
        "removed_residue_component_count": len(rows) if rows else None,
        "removed_standard_amino_acid_count": standard if rows else None,
        "removed_other_component_count": other if rows else None,
        "structural_review_required": True,
        "control_redocking_required": True,
    }


def protocol_type(record):
    """Return the explicit type, inferring the legacy approved type when safe."""
    value = str(record.get("protocol_type", "")).strip().lower()
    if value in PROTOCOL_TYPES:
        return value
    if record.get("unknown_docking_allowed") and record.get("control_status") == "approved":
        return CONTROL_VALIDATED
    return None


def protocol_can_screen(record):
    """Recognize approved controls and explicitly user-authorized exploration."""
    kind = protocol_type(record)
    if kind == CONTROL_VALIDATED:
        return bool(record.get("unknown_docking_allowed") and record.get("control_status") == "approved")
    return bool(
        kind in {LIGAND_GUIDED_EXPLORATORY, SITE_GUIDED_EXPLORATORY}
        and record.get("exploratory_screening_allowed") is True
        and record.get("screening_authority") == "user-confirmed-exploratory-use"
    )


def reconcile_protocol_engine(record, requested=None):
    """Return the locked engine, rejecting an explicit contradictory request."""
    locked = str((record or {}).get("engine", "")).strip().lower()
    if locked not in {"vina", "qvinaw", "adgpu", "gnina"}:
        raise ValueError(f"protocol records an unsupported docking engine: {locked or 'missing'}")
    if requested and requested != locked:
        raise ValueError(
            f"protocol is locked to {locked}; requested --engine {requested} conflicts with the approved protocol"
        )
    if locked == 'adgpu':
        from docking_universal.ad4_gpu import read_settings, PINNED_ENGINE_SHA256
        read_settings(record.get('parameters') or {})
        if (record.get('engine_implementation') or {}).get('sha256') != PINNED_ENGINE_SHA256:
            raise ValueError('AD4 protocol does not lock the tested patched engine build')
    return locked


def protocol_type_label(value):
    return {
        CONTROL_VALIDATED: "Control-validated",
        LIGAND_GUIDED_EXPLORATORY: "Ligand-guided exploratory",
        SITE_GUIDED_EXPLORATORY: "Site-guided exploratory",
    }.get(value, "Legacy protocol")


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _copy(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)
    return destination


def create_bundle(
    protocol_path, control_root, output, control_compound=None, *, additional_roots=(),
):
    """Package a reusable protocol and its retained evidence as one file."""
    protocol_path = Path(protocol_path).resolve()
    control_root = Path(control_root).resolve()
    search_roots = tuple(dict.fromkeys([
        control_root, *(Path(value).resolve() for value in additional_roots),
    ]))
    output = Path(output).resolve()
    protocol = json.loads(protocol_path.read_text())
    kind = protocol_type(protocol)
    if not kind or not protocol_can_screen(protocol):
        raise ValueError("protocol is neither control-approved nor explicitly authorized for exploratory reuse")
    protocol["protocol_type"] = kind
    from docking_universal.pocket_metadata import annotate_regions
    detector = (protocol.get('pocket_detection') or {}).get('engine')
    for owner,key in ((protocol,'docking_regions'),(protocol,'selectable_docking_boxes'),
                      (protocol.get('locked_inputs',{}),'boxes')):
        if key in owner:
            owner[key] = annotate_regions(owner[key],base=protocol_path.parent,detector=detector)
    preparation = protocol.setdefault("receptor_preparation", {})
    from docking_universal.services.receptor_model_history import normalize_preparation
    preparation = normalize_preparation(preparation, sha256(Path(protocol['locked_inputs']['receptor']).expanduser().resolve()))
    protocol['receptor_preparation'] = preparation
    reference_review = preparation.get('site_reference_review')
    if reference_review and (kind == CONTROL_VALIDATED or len(protocol.get('docking_regions') or []) != 1
            or protocol['docking_regions'][0]['box_sha256'] != reference_review['review']['box_sha256']):
        raise ValueError('Reviewed incomplete reference cannot transfer to a control or another site')
    if preparation.get("user_approved_component_removal") and not preparation.get("receptor_modification_warning"):
        preparation["receptor_modification_warning"] = build_receptor_modification_warning(
            preparation.get("user_approved_removed_components") or []
        )

    with tempfile.TemporaryDirectory(prefix="docking-universal-bundle-") as temporary:
        root = Path(temporary)
        packaged_control = root / ("control" if kind == CONTROL_VALIDATED else "protocol")
        assets = packaged_control / "assets"
        reference_figures = protocol.get('report_reference_figures') or {}
        if kind == CONTROL_VALIDATED:
            from docking_universal.report_figure_layout import experimental_reference_files
            for parent in protocol_path.parents:
                if parent != control_root and control_root not in parent.parents:
                    break
                retained = experimental_reference_files(parent / 'report')
                if retained:
                    for key, source in retained.items():
                        reference_figures.setdefault(key, {'path': str(source.resolve()), 'sha256': sha256(source)})
                    break
        if reference_figures:
            protocol['report_reference_figures'] = reference_figures
        for key, item in reference_figures.items():
            source = Path(str(item.get('path') or '')).expanduser().resolve()
            if not source.is_file() or not item.get('sha256') or sha256(source) != item['sha256']:
                raise ValueError(f'Report reference figure is missing or changed: {key}')
            if not any(source == parent or parent in source.parents for parent in search_roots):
                raise ValueError(f'Report reference figure is outside the approved study roots: {key}')
            dest = _copy(source, packaged_control / 'reference_figures' / (key + source.suffix.lower()))
            item['path'] = dest.relative_to(packaged_control).as_posix()
        if preparation.get('model_change_history'):
            assets.mkdir(parents=True, exist_ok=True)
            history = assets / 'receptor_model_history.json'
            history.write_text(json.dumps(preparation['model_change_history'], indent=2) + '\n')
            preparation['model_change_history_record'] = 'assets/' + history.name
        receptor = Path(protocol["locked_inputs"]["receptor"]).expanduser().resolve()
        box = Path(protocol["locked_inputs"]["box"]).expanduser().resolve()
        receptor_copy = _copy(receptor, assets / receptor.name)
        box_copy = _copy(box, assets / box.name)
        protocol["locked_inputs"].update({
            "receptor": f"assets/{receptor_copy.name}",
            "box": f"assets/{box_copy.name}",
        })
        packaged_regions = []
        regions = protocol["locked_inputs"].get("boxes") or protocol.get("docking_regions") or []
        for index, region in enumerate(regions, 1):
            source = Path(region.get("box", "")).expanduser().resolve()
            if not source.is_file():
                raise ValueError(f"selected docking region {index} is missing: {source}")
            digest = sha256(source)
            if region.get("box_sha256") and region["box_sha256"] != digest:
                raise ValueError(f"selected docking region {index} changed before export: {source}")
            copied = _copy(source, assets / source.name)
            packaged = dict(region)
            packaged.update({
                "site_number": region.get("site_number", index),
                "box": f"assets/{copied.name}",
                "box_name": copied.name,
                "box_sha256": digest,
            })
            packaged_regions.append(packaged)
        if packaged_regions:
            protocol["locked_inputs"]["boxes"] = packaged_regions
            protocol["docking_regions"] = packaged_regions
        receptor_pdb_value = protocol.get("locked_inputs", {}).get("receptor_pdb")
        if receptor_pdb_value:
            receptor_pdb_source = Path(receptor_pdb_value).expanduser().resolve()
            if receptor_pdb_source.is_file():
                receptor_pdb_copy = _copy(receptor_pdb_source, assets / receptor_pdb_source.name)
                protocol["locked_inputs"]["receptor_pdb"] = f"assets/{receptor_pdb_copy.name}"
                protocol["locked_inputs"]["receptor_pdb_sha256"] = sha256(receptor_pdb_copy)
        sensitivity = protocol.get("receptor_state_sensitivity") or {}
        variants = sensitivity.get("variants") or {}
        for state_name, variant in variants.items():
            if not isinstance(variant, dict):
                continue
            for key, suffix in (("receptor_pdb", "pdb"), ("receptor_pdbqt", "pdbqt")):
                value = variant.get(key)
                if not value:
                    continue
                source = Path(value).expanduser().resolve()
                expected = variant.get(key + "_sha256")
                if not source.is_file() or (expected and sha256(source) != expected):
                    raise ValueError(
                        f"Retained {state_name} receptor-state variant changed or is missing: {source}"
                    )
                copied = _copy(source, assets / f"receptor-state-{state_name}.{suffix}")
                variant[key] = f"assets/{copied.name}"
                variant[key + "_sha256"] = sha256(copied)
        if not protocol.get("coordinate_source") and receptor_pdb_value:
            source_dir = Path(receptor_pdb_value).expanduser().resolve().parent.parent / "source"
            if (source_dir / "structure.cif").is_file():
                protocol["coordinate_source"] = {
                    "format": "mmcif", "structure": str(source_dir / "structure.cif"),
                    "metadata": str(source_dir / "structure-input.json"),
                }
        coordinate_source = protocol.get("coordinate_source", {})
        for key in ("structure", "metadata"):
            value = coordinate_source.get(key)
            if value:
                source = Path(value).expanduser().resolve()
                if not source.is_file():
                    raise ValueError(f"Retained coordinate {key} is missing: {source}")
                copied = _copy(source, assets / ("source-" + source.name))
                coordinate_source[key] = f"assets/{copied.name}"
                coordinate_source[key + "_sha256"] = sha256(copied)
        audit_value = protocol.get("receptor_preparation", {}).get("pdbfixer_audit")
        if audit_value:
            audit_source = Path(audit_value).expanduser().resolve()
            if audit_source.is_file():
                audit_copy = _copy(audit_source, assets / "pdbfixer_audit.json")
                protocol["receptor_preparation"]["pdbfixer_audit"] = f"assets/{audit_copy.name}"
        ccd_audit_value = protocol.get("receptor_preparation", {}).get("ccd_modification_audit")
        if ccd_audit_value:
            ccd_audit_source = Path(ccd_audit_value).expanduser().resolve()
            if ccd_audit_source.is_file():
                ccd_audit_copy = _copy(ccd_audit_source, assets / "ccd_modification_audit.json")
                protocol["receptor_preparation"]["ccd_modification_audit"] = f"assets/{ccd_audit_copy.name}"
        for key, filename in (
            ("backend_identity_audit", "receptor_backend_identity.json"),
            ("meeko_additional_templates", "meeko_additional_templates.json"),
            ("meeko_ptm_template_audit", "meeko_ptm_template_audit.json"),
            ("meeko_ptm_template_approval", "meeko_ptm_template_approval.json"),
        ):
            value = protocol.get("receptor_preparation", {}).get(key)
            if value:
                source = Path(value).expanduser().resolve()
                if source.is_file():
                    if key == 'backend_identity_audit':
                        preparation = protocol['receptor_preparation']
                        if sha256(source) != preparation.get('backend_identity_audit_sha256') or json.loads(source.read_text()) != preparation.get('backend_identity'):
                            raise ValueError('Retained receptor backend identity audit changed before export')
                    copied = _copy(source, assets / filename)
                    protocol["receptor_preparation"][key] = f"assets/{copied.name}"
        adfr_log_value = protocol.get("receptor_preparation", {}).get("adfr_fallback_log")
        if adfr_log_value:
            adfr_log_source = Path(adfr_log_value).expanduser().resolve()
            if adfr_log_source.is_file():
                adfr_log_copy = _copy(adfr_log_source, assets / "receptor_adfr_fallback.log")
                protocol["receptor_preparation"]["adfr_fallback_log"] = f"assets/{adfr_log_copy.name}"
        removal_log_value = protocol.get("receptor_preparation", {}).get("user_approved_component_removal_log")
        if removal_log_value:
            removal_log_source = Path(removal_log_value).expanduser().resolve()
            if removal_log_source.is_file():
                removal_log_copy = _copy(removal_log_source, assets / "receptor_user_approved_removal.log")
                protocol["receptor_preparation"]["user_approved_component_removal_log"] = f"assets/{removal_log_copy.name}"
        removal_record_value = protocol.get("receptor_preparation", {}).get("user_approved_component_removal_record")
        if removal_record_value:
            removal_record_source = Path(removal_record_value).expanduser().resolve()
            if removal_record_source.is_file():
                removal_record_copy = _copy(removal_record_source, assets / "user_approved_component_removal.txt")
                protocol["receptor_preparation"]["user_approved_component_removal_record"] = f"assets/{removal_record_copy.name}"
        removal_manifest_value = protocol.get("receptor_preparation", {}).get("user_approved_component_removal_manifest")
        if removal_manifest_value:
            removal_manifest_source = Path(removal_manifest_value).expanduser().resolve()
            if removal_manifest_source.is_file():
                removal_manifest_copy = _copy(removal_manifest_source, assets / "user_approved_component_removal.tsv")
                protocol["receptor_preparation"]["user_approved_component_removal_manifest"] = f"assets/{removal_manifest_copy.name}"

        evidence = packaged_control / "evidence"
        evidence_files = []
        patterns = (
            "report/control_*.png", "report/control_*.json", "report/control_*.csv",
            "report/*protocol*.pdf", "report/*box*.png", "report/*cavity*.png",
            "**/pdb_site_evidence/**/*.json", "**/pdb_site_evidence/**/*.tsv",
            "**/pdb_site_evidence/**/*.pdb", "**/pdb_site_evidence/**/*.sdf",
            "**/pdb_site_evidence/**/*.jsonl",
            "**/selected_visuals/*.png", "**/selected_visuals/**/*.png",
            "**/experimental_interactions.png", "**/comparison_summary.json",
            "**/pocket_selection_diagnostics.tsv", "**/pocket_detection_provenance.json",
            "**/p2rank_output/*predictions.csv",
        )
        seen = set()
        for search_root in search_roots:
            for pattern in patterns:
                for source in sorted(search_root.glob(pattern)):
                    if not source.is_file() or source.resolve() in seen:
                        continue
                    seen.add(source.resolve())
                    structural_root = next(
                        (parent for parent in source.parents if parent.name == "structural_ensemble"),
                        None,
                    )
                    pocket_record = (source.name in {'pocket_selection_diagnostics.tsv','pocket_detection_provenance.json'}
                                     or source.name.endswith('_predictions.csv'))
                    destination = _copy(
                        source,
                        evidence / 'pocket_detection' / (sha256(source)[:16]+'_'+source.name) if pocket_record else
                        evidence / "structural_ensemble" / source.relative_to(structural_root)
                        if structural_root else evidence / source.name,
                    )
                    evidence_files.append({
                        "path": destination.relative_to(packaged_control).as_posix(),
                        "sha256": sha256(destination),
                    })

        pocket_evidence = protocol.get("pdb_pocket_evidence", {})
        for artifact in evidence_files:
            if artifact["path"].endswith("pdb_ligand_site_evidence.json"):
                pocket_evidence["record"] = artifact["path"]
                pocket_evidence["record_sha256"] = artifact["sha256"]
            elif artifact["path"].endswith("pdb_ligand_site_evidence.tsv"):
                pocket_evidence["table"] = artifact["path"]
                pocket_evidence["table_sha256"] = artifact["sha256"]
            elif artifact["path"].endswith("structural_ensemble_manifest.json"):
                ensemble = pocket_evidence.setdefault("structural_ensemble", {})
                ensemble["manifest"] = artifact["path"]
                ensemble["manifest_sha256"] = artifact["sha256"]
        # The evidence summary points to the representative ligand selected
        # by heavy-atom count. Rewrite those source-tree-relative paths to the
        # portable bundle locations copied above.
        bundled_by_name = {
            Path(item["path"]).name: item["path"] for item in evidence_files
        }
        for item in (pocket_evidence.get("summary") or {}).values():
            for key in ("example_aligned_ligand_pdb", "example_ccd_ideal_sdf"):
                source_value = item.get(key)
                if source_value and Path(source_value).name in bundled_by_name:
                    item[key] = bundled_by_name[Path(source_value).name]

        source_ligand = next((
            path for root in search_roots
            for path in sorted(root.glob("**/*_experimental.sdf"))
        ), None)
        if source_ligand is None:
            source_ligand = next((
                path for root in search_roots
                for path in sorted(root.glob("**/crystal_ligand.sdf"))
            ), None)
        if source_ligand is None and kind == LIGAND_GUIDED_EXPLORATORY:
            source_ligand = next((
                path for root in search_roots
                for path in sorted(root.glob("**/ligand/*.pdb"))
            ), None)
        if source_ligand:
            retained = _copy(source_ligand, packaged_control / "00_inputs" / source_ligand.name)
            evidence_files.append({
                "path": retained.relative_to(packaged_control).as_posix(),
                "sha256": sha256(retained),
            })

        if kind == CONTROL_VALIDATED:
            protocol["control_evidence"] = {
                "compound": control_compound or "not recorded",
                "artifacts": evidence_files,
            }
        else:
            protocol["protocol_evidence"] = {"artifacts": evidence_files}
        bundled_protocol = packaged_control / "protocol.json"
        bundled_protocol.write_text(json.dumps(protocol, indent=2) + "\n")

        manifest_files = []
        for path in sorted(packaged_control.glob("**/*")):
            if path.is_file():
                manifest_files.append({
                    "path": path.relative_to(root).as_posix(), "sha256": sha256(path),
                })
        (root / "bundle_manifest.json").write_text(json.dumps({
            "schema_name": "docking-universal-protocol-bundle",
            "schema_version": 1,
            "protocol_type": kind,
            "protocol": bundled_protocol.relative_to(root).as_posix(),
            "files": manifest_files,
        }, indent=2) + "\n")
        output.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(root.glob("**/*")):
                if path.is_file():
                    archive.write(path, path.relative_to(root))
    return output


def extract_bundle(bundle_path):
    """Verify and extract a .duprotocol, returning its internal protocol path."""
    bundle_path = Path(bundle_path).expanduser().resolve()
    root = Path(tempfile.mkdtemp(prefix="docking-universal-protocol-")).resolve()
    try:
        with zipfile.ZipFile(bundle_path) as archive:
            for member in archive.infolist():
                destination = (root / member.filename).resolve()
                if root not in destination.parents and destination != root:
                    raise ValueError("unsafe path in protocol bundle")
            archive.extractall(root)
        manifest = json.loads((root / "bundle_manifest.json").read_text())
        if manifest.get("schema_name") != "docking-universal-protocol-bundle" or manifest.get("schema_version") != 1:
            raise ValueError("unsupported Docking Universal protocol bundle")
        for record in manifest.get("files", []):
            path = root / record["path"]
            if not path.is_file() or sha256(path) != record["sha256"]:
                raise ValueError(f"protocol bundle file failed verification: {record['path']}")
        protocol = root / manifest["protocol"]
        if not protocol.is_file():
            raise ValueError("protocol bundle does not contain protocol.json")
        return protocol
    # Transaction boundary: every verification failure must remove the partial
    # extraction, but the original exception is deliberately re-raised.
    except Exception:
        shutil.rmtree(root, ignore_errors=True)
        raise


def resolve_locked_path(protocol_path, stored_path):
    path = Path(stored_path).expanduser()
    if not path.is_absolute():
        path = Path(protocol_path).resolve().parent / path
    return path.resolve()
