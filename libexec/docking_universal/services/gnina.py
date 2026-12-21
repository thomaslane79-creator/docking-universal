"""Score retained Vina poses locally and rank their existing clusters."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from .reclustering import input_hashes, load_retained_records
from ..protocol_finalization import sha256
from ..sdf_io import sdf_writer

RANKING_FILE = "gnina_ranking.json"
LOG_FILE = "gnina_rescoring.log"
BATCH_SIZE = 128
MODEL_BLOCK = re.compile(r"^MODEL[ \t]+(\d+)[ \t]*\n(.*?)^ENDMDL[ \t]*$", re.M | re.S)
CNN_SCORE = re.compile(r"^CNNscore:[ \t]*(\S+)", re.M)
CNN_AFFINITY = re.compile(r"^CNNaffinity:[ \t]*(\S+)", re.M)
POSE_RANKINGS = ("auto", "gnina", "consensus", "engine")
POSE_RANKING_LABELS = {
    "gnina": "Vina + GNINA",
    "gnina-native": "GNINA docking",
    "consensus": "Vina + Boltz-2 + GNINA",
    "engine": "Docking engine scores",
}


def find_gnina() -> Path | None:
    configured = os.environ.get("DOCKING_UNIVERSAL_GNINA")
    command = shutil.which(os.path.expanduser(configured) if configured else "gnina")
    return Path(command).resolve() if command else None


def add_pose_ranking_arguments(parser):
    options = parser.add_mutually_exclusive_group()
    options.add_argument(
        "--pose-ranking", choices=POSE_RANKINGS, default="auto",
        help="auto uses GNINA for Vina when available; consensus also uses local Boltz-2",
    )
    options.add_argument("--gnina-rescore", action="store_const", const="gnina", dest="pose_ranking",
                         help="require GNINA ranking for Vina; equivalent to --pose-ranking gnina")


def resolve_pose_ranking(requested, engine, analysis, *, gnina_available, boltz_available):
    if requested not in POSE_RANKINGS:
        raise ValueError("Choose automatic, GNINA, Vina and Boltz-2 consensus, or docking engine scores")
    possible = engine == "vina" and analysis != "none" and gnina_available
    if requested == "auto":
        return "gnina" if possible else "engine"
    if requested in {"gnina", "consensus"} and not possible:
        raise ValueError("GNINA ranking requires Vina, cluster analysis, and a local GNINA executable")
    if requested == "consensus" and not boltz_available:
        raise ValueError("Combined ranking requires an installed local Boltz-2 runtime and model cache")
    return requested


def _native_score(block, key):
    match = re.search(r"^REMARK " + re.escape(key) + r"\s+(\S+)", block, re.M)
    if match is None:
        raise ValueError(f"GNINA pose has no {key}")
    value = float(match.group(1))
    if not math.isfinite(value) or (key == "CNNscore" and not 0 <= value <= 1):
        raise ValueError(f"GNINA pose has invalid {key}")
    return value


def normalize_search_output(template: Path, source: Path, output: Path, *, energy_range=None) -> None:
    """Retain native coordinates and scores with the prepared ligand's Meeko atom map."""
    def atom_map(text):
        atoms = {}
        for line in text.splitlines():
            if line.startswith(("ATOM  ", "HETATM")):
                key = line[6:27], line[77:].strip()
                if key in atoms or not all(math.isfinite(float(line[i:i + 8])) for i in (30, 38, 46)):
                    raise ValueError("GNINA ligand atom identity or coordinates are invalid")
                atoms[key] = line[30:54]
        if not atoms:
            raise ValueError("GNINA ligand has no atom records")
        return atoms

    original = template.read_text()
    expected = atom_map(original)
    models = MODEL_BLOCK.findall(source.read_text())
    if not models or [int(number) for number, _ in models] != list(range(1, len(models) + 1)):
        raise ValueError("GNINA output has missing or invalid model numbers")
    normalized = []
    limit = (min(_native_score(block, "minimizedAffinity") for _, block in models) + float(energy_range)
             if energy_range is not None else math.inf)
    retained = 0
    for number, block in models:
        coordinates = atom_map(block)
        if coordinates.keys() != expected.keys():
            raise ValueError(f"GNINA pose {number} does not match the prepared ligand atom map")
        energy = _native_score(block, "minimizedAffinity")
        score = _native_score(block, "CNNscore")
        affinity = _native_score(block, "CNNaffinity")
        mapped = [
            line[:30] + coordinates[line[6:27], line[77:].strip()] + line[54:]
            if line.startswith(("ATOM  ", "HETATM")) else line
            for line in original.splitlines()
        ]
        if energy > limit:
            continue
        retained += 1
        normalized.extend((f"MODEL {retained}", f"REMARK minimizedAffinity {energy}",
                           f"REMARK CNNscore {score}", f"REMARK CNNaffinity {affinity}",
                           f"REMARK GNINA NATIVE MODEL {number}", *mapped, "ENDMDL"))
    output.write_text("\n".join(normalized) + "\n")


def read_native_search_scores(analysis: Path) -> dict:
    """Publish the existing native CNN scores for the exact retained GNINA poses."""
    analysis = analysis.resolve()
    records, hashes = load_retained_records(analysis, "gnina")
    with tempfile.TemporaryDirectory(prefix=".gnina-search-", dir=analysis) as tmp:
        directory = Path(tmp)
        poses, sources = _pose_files(analysis, records, directory, engine="gnina")
        blocks = [pose.read_text() for pose in poses]
        scores = [_native_score(block, "CNNscore") for block in blocks]
        affinities = [_native_score(block, "CNNaffinity") for block in blocks]
        result = dict(schema_version=1, status="completed", scorer="GNINA native search CNNscore",
                      ligand_format="pdbqt", source_input_sha256=hashes,
                      source_pose_sha256={str(path.relative_to(analysis.parent)): digest
                                          for path, digest in sources.items()},
                      pose_scores=scores, pose_affinities_pk=affinities,
                      clusters=_rank_clusters(analysis, scores, affinities))
        if input_hashes(analysis) != hashes or any(sha256(path) != digest for path, digest in sources.items()):
            raise ValueError("Retained GNINA search inputs changed during ranking")
        staged = directory / RANKING_FILE
        staged.write_text(json.dumps(result, indent=2) + "\n")
        staged.replace(analysis / RANKING_FILE)
    return result


def _model_coords(block):
    """Compare PDBQT and SDF heavy coordinates at the original PDBQT precision."""
    lines = (line for line in block.splitlines() if line.startswith(("ATOM  ", "HETATM")))
    return sorted(
        tuple(round(float(line[start:start + 8]) * 1000) for start in (30, 38, 46))
        for line in lines if line.split()[-1] not in {"H", "HD", "HS", "G0", "G1", "G2", "G3"}
    )


def _pose_files(analysis, records, directory, *, engine="vina"):
    sources = {}
    files = []
    for pose_id, record in enumerate(records, 1):
        source = Path(record["source"]).resolve()
        if analysis.parent not in source.parents or not source.name.endswith(f"_{engine}.pdbqt"):
            raise ValueError(f"Pose {pose_id} has no original {engine} output in this site's results.")
        if source not in sources:
            data = source.read_bytes()
            blocks = MODEL_BLOCK.findall(data.decode().replace("\r\n", "\n"))
            models = {int(key): block for key, block in blocks}
            if not models or len(models) != len(blocks):
                raise ValueError(f"Invalid {engine} model records in {source.name}.")
            sources[source] = (hashlib.sha256(data).hexdigest(), models)
        block = sources[source][1].get(record["model"], "")
        mol = record["molecule"]
        positions = mol.GetConformer().GetPositions()
        expected = sorted(
            tuple(round(float(x) * 1000) for x in positions[atom.GetIdx()])
            for atom in mol.GetAtoms() if atom.GetAtomicNum() > 1
        )
        if not expected or _model_coords(block) != expected:
            raise ValueError(f"Original {engine} model does not match retained coordinates for pose {pose_id}.")
        path = directory / f"pose_{pose_id}.pdbqt"
        path.write_text(block)
        files.append(path)
    return files, {source: digest for source, (digest, _models) in sources.items()}


def _score_batch(executable, receptor, poses, log, *, include_affinity=False):
    # GNINA processes score-only ligands with a single worker in input order.
    # Repeated poses at the end also check positional association within each batch.
    checks = sorted({0, len(poses) // 2, len(poses) - 1}, reverse=True)
    command = [str(executable), "--receptor", str(receptor), "--score_only", "--cpu", "1", "--seed", "20260808"]
    if os.environ.get("DOCKING_UNIVERSAL_GNINA_CPU_ONLY") == "1":
        command.append("--no_gpu")
    for pose in [*poses, *(poses[index] for index in checks)]:
        command.extend(("--ligand", str(pose)))
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, errors="replace", timeout=300, check=False)
    log.write(result.stdout)
    log.flush()
    if result.returncode:
        raise RuntimeError(f"GNINA exited with code {result.returncode}.")
    values = [float(value) for value in CNN_SCORE.findall(result.stdout)]
    if len(values) != len(poses) + len(checks) or not all(0.0 <= value <= 1.0 for value in values):
        raise ValueError("GNINA did not return one valid CNNscore per pose.")
    scores = values[:len(poses)]
    if any(abs(values[len(poses) + offset] - scores[index]) > 0.0001 for offset, index in enumerate(checks)):
        raise ValueError("GNINA's repeated scores did not match their input poses.")
    if not include_affinity:
        return scores
    # Keep pose ranking usable when a build omits affinity or returns an
    # invalid prediction. Require the same batch and repeat ordering.
    try:
        affinities = [float(value) for value in CNN_AFFINITY.findall(result.stdout)]
    except ValueError:
        affinities = []
    if (len(affinities) != len(values) or not all(map(math.isfinite, affinities))
            or any(abs(affinities[len(poses) + offset] - affinities[index]) > 0.0001
                   for offset, index in enumerate(checks))):
        affinities = [None] * len(poses)
    return scores, affinities[:len(poses)]


def _score_files(executable, receptor, files, log):
    scores, affinities = [], []
    for start in range(0, len(files), BATCH_SIZE):
        batch_scores, batch_affinities = _score_batch(
            executable, receptor, files[start:start + BATCH_SIZE], log, include_affinity=True)
        scores.extend(batch_scores)
        affinities.extend(batch_affinities)
    return scores, affinities


def _rank_clusters(analysis, scores, affinities=None):
    with (analysis / "pose_inventory.csv").open(newline="") as stream:
        members = {}
        for row in csv.DictReader(stream):
            cluster_id, pose_id = int(row["cluster_id"]), int(row["pose_id"])
            members.setdefault(cluster_id, []).append((pose_id, float(row["energy_kcal_per_mol"])))
    with (analysis / "cluster_summary.csv").open(newline="") as stream:
        original_rank = {int(row["cluster_id"]): int(row["energy_rank"]) for row in csv.DictReader(stream)}
    clusters = []
    for cluster_id, poses in members.items():
        pose, _energy = min(poses, key=lambda p: (-scores[p[0] - 1], p[1], p[0]))
        row = {"cluster_id": cluster_id, "pose_id": pose, "cnnscore": scores[pose - 1]}
        if affinities is not None and affinities[pose - 1] is not None:
            row["cnnaffinity_pk"] = affinities[pose - 1]
        clusters.append(row)
    clusters.sort(key=lambda row: (-row["cnnscore"], original_rank[row["cluster_id"]]))
    return [dict(row, rank=rank) for rank, row in enumerate(clusters, 1)]


def rescore(analysis: Path, receptor: Path, executable: Path) -> dict:
    """Publish one complete ranking per site, or a failure with no scores."""
    analysis = analysis.resolve()
    with tempfile.TemporaryDirectory(prefix=".gnina-", dir=analysis) as tmp:
        directory = Path(tmp)
        try:
            records, source_hashes = load_retained_records(analysis, "vina")
            hashes = {receptor: sha256(receptor), executable: sha256(executable)}
            files, pose_hashes = _pose_files(analysis, records, directory)
            version = subprocess.run([str(executable), "--version"], capture_output=True,
                                     text=True, errors="replace", timeout=30, check=True)
            ligand_format = "pdbqt"
            with (analysis / LOG_FILE).open("w") as log:
                log.write(version.stdout)
                try:
                    scores, affinities = _score_files(executable, receptor, files, log)
                except (RuntimeError, ValueError) as exc:
                    log.write(f"GNINA PDBQT attempt: {exc}\nRescoring the verified retained SDF coordinates.\n")
                    ligand_format = "sdf"
                    files = [path.with_suffix(".sdf") for path in files]
                    for path, record in zip(files, records):
                        with sdf_writer(path) as writer:
                            writer.write(record["molecule"])
                    scores, affinities = _score_files(executable, receptor, files, log)
            rankings = _rank_clusters(analysis, scores, affinities)
            if input_hashes(analysis) != source_hashes or any(
                sha256(path) != digest for path, digest in {**hashes, **pose_hashes}.items()
            ):
                raise ValueError("An input changed while GNINA was running.")
            result = {
                "status": "completed", "scorer": "GNINA default CNN ensemble",
                "version": version.stdout.strip() or version.stderr.strip(),
                "executable_sha256": hashes[executable],
                "receptor_sha256": hashes[receptor],
                "source_input_sha256": source_hashes,
                "source_pose_sha256": {str(path.relative_to(analysis.parent)): digest
                                       for path, digest in pose_hashes.items()},
                "pose_scores": scores, "pose_affinities_pk": affinities,
                "clusters": rankings, "ligand_format": ligand_format,
            }
        except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as exc:
            result = {"status": "failed", "message": str(exc)}
            with (analysis / LOG_FILE).open("a") as log:
                log.write(f"\nGNINA rescoring failed: {exc}\n")
        staged = directory / RANKING_FILE
        staged.write_text(json.dumps(dict(result, schema_version=1), indent=2) + "\n")
        staged.replace(analysis / RANKING_FILE)
        return result


def read_ranking(analysis: Path) -> tuple[dict, str | None]:
    """Return retained cluster rankings or the reason the saved ranking is unusable."""
    receipt, error = read_pose_ranking(analysis)
    return {str(row['cluster_id']): row for row in receipt.get('clusters', ())}, error


def read_pose_ranking(analysis: Path) -> tuple[dict, str | None]:
    """Return the verified ranking receipt, including scores for all retained poses."""
    receipt = analysis / RANKING_FILE
    if not receipt.is_file():
        return {}, None
    try:
        result = json.loads(receipt.read_text())
        if result["status"] == "failed":
            return {}, str(result["message"])
        scores, clusters = result["pose_scores"], result["clusters"]
        expected = json.loads((analysis / "clustering_manifest.json").read_text())
        if (result.get("schema_version") != 1 or result["status"] != "completed"
                or input_hashes(analysis) != result["source_input_sha256"]
                or len(scores) != expected["pose_count"] or len(clusters) != expected["cluster_count"]
                or any(not isinstance(value, (int, float)) or not math.isfinite(value)
                       or not 0.0 <= value <= 1.0 for value in scores)):
            raise ValueError("Saved GNINA ranking differs from these retained poses.")
        affinities = result.get("pose_affinities_pk")
        if affinities is not None and (len(affinities) != len(scores) or any(
                value is not None and (type(value) not in (int, float) or not math.isfinite(value))
                for value in affinities)):
            raise ValueError("Saved GNINA affinity estimates differ from the retained pose inventory.")
        if clusters != _rank_clusters(analysis, scores, affinities):
            raise ValueError("Saved GNINA ranking differs from its cluster scores.")
        return result, None
    except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
        return {}, str(exc)
