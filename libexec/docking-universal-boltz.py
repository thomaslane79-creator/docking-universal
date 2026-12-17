#!/usr/bin/env python
"""Run the local Boltz-2 structure model from a preinstalled cache."""

import argparse
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import pickle


def no_download(*args, **kwargs):
    raise RuntimeError("The local Boltz-2 run requires a complete preinstalled model cache")


def write_ligand_graphs(output, entry):
    from rdkit import Chem

    # Decode the model's own preprocessing output in the same RDKit runtime.
    source = output / f"boltz_results_{entry}" / "processed" / "mols" / f"{entry}.pkl"
    with source.open("rb") as stream:
        molecules = pickle.load(stream)
    graphs = {}
    for name, molecule in molecules.items():
        if not all(atom.HasProp("name") for atom in molecule.GetAtoms()):
            continue
        graphs[name] = {
            "smiles": Chem.MolToSmiles(molecule),
            "atom_names": [atom.GetProp("name") for atom in molecule.GetAtoms()],
            "bonds": sorted((*sorted((bond.GetBeginAtomIdx(), bond.GetEndAtomIdx())), str(bond.GetBondType()))
                            for bond in molecule.GetBonds()),
        }
    if not graphs:
        raise ValueError("Boltz-2 did not retain a named ligand graph")
    (output / "ligand_graphs.json").write_text(json.dumps(graphs, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--accelerator", choices=("cpu", "gpu", "mps"), default="cpu")
    parser.add_argument("--affinity", action="store_true", help="also run the separate local affinity model")
    args = parser.parse_args()

    import torch
    from boltz import main as boltz

    recipe = json.loads(args.input.read_text())
    expected = [{"affinity": {"binder": "Z"}}] if args.affinity else []
    if recipe.get("properties", []) != expected or any(entity.get("protein", {}).get("msa") != "empty"
                                     for entity in recipe["sequences"] if "protein" in entity):
        raise ValueError("Screening requires a local single-sequence input and an explicitly selected affinity run")
    cache = args.cache.resolve()
    checkpoint = cache / "boltz2_conf.ckpt"
    if not checkpoint.is_file() or not (cache / "mols").is_dir():
        raise FileNotFoundError("Boltz-2 cache requires the structure checkpoint and component library")

    def use_installed_cache(requested_cache):
        if Path(requested_cache).resolve() != cache:
            raise ValueError("The Boltz-2 model cache changed")

    def checkpoint_hash(path):
        fingerprint = sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                fingerprint.update(block)
        return fingerprint.hexdigest()

    affinity_settings = {}
    if args.affinity:
        affinity_settings = {"affinity_checkpoint_sha256": checkpoint_hash(cache / "boltz2_aff.ckpt"),
                             "affinity_sampling_steps": 200, "affinity_diffusion_samples": 5}
    for distribution in ("boltz", "boltz2-opt"):
        try:
            model_version = version(distribution)
            break
        except PackageNotFoundError:
            model_version = "source checkout"
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "runtime.json").write_text(json.dumps({
        "boltz_version": model_version, "model_entrypoint_sha256": sha256(Path(boltz.__file__).read_bytes()).hexdigest(),
        "checkpoint_sha256": checkpoint_hash(checkpoint),
        "accelerator": args.accelerator, "diffusion_samples": 3, "sampling_steps": 100,
        "recycling_steps": 3, "seed": 20261211, **affinity_settings,
    }, indent=2) + "\n")

    # Boltz otherwise checks for affinity weights even for structure-only inputs.
    boltz.download_boltz2 = use_installed_cache
    boltz._download = no_download
    torch.set_num_threads(4)
    command = [
        "predict", str(args.input.resolve()), "--out_dir", str(args.output.resolve()),
        "--cache", str(cache), "--model", "boltz2", "--accelerator", args.accelerator,
        "--devices", "1", "--recycling_steps", "3", "--sampling_steps", "100",
        "--diffusion_samples", "3", "--max_parallel_samples", "1", "--num_workers", "0",
        "--seed", "20261211", "--output_format", "mmcif", "--no_kernels",
    ]
    if args.affinity:
        command.extend(("--sampling_steps_affinity", "200", "--diffusion_samples_affinity", "5"))
    try:
        boltz.cli(command, standalone_mode=False)
    except (Exception, SystemExit) as exc:
        model = args.output / f"boltz_results_{args.input.stem}" / "predictions" / args.input.stem
        if not args.affinity or not (model / f"{args.input.stem}_model_0.cif").is_file():
            raise
        (args.output / "affinity-error.txt").write_text(str(exc) + "\n")
    write_ligand_graphs(args.output, args.input.stem)


if __name__ == "__main__":
    main()
