"""Rebuild the small offline reference curves. NumPy and SciPy are build-only."""
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
from scipy.optimize import minimize
from scipy.special import expit

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "observations.csv"
OUTPUT = ROOT.parents[1] / "libexec/docking_universal/data/pose_recovery_v1.json"
DRAWS = 2000


def fit(x, y, indices, query):
    """Ridge on the lead CNNscore and source. Pool sparse rescues across scores."""
    features, outcomes = x[indices], y[indices]
    mean, sd = features.mean(0), features.std(0)
    sd[sd < 1e-8] = 1
    design = np.column_stack([np.ones(len(features)), (features - mean) / sd])
    first = outcomes[:, 0]
    if len(np.unique(first)) != 2:
        return None

    def loss(w):
        z = design @ w
        penalty = w[1:] @ w[1:]
        return (np.logaddexp(0, z).sum() - z @ first + penalty,
                design.T @ (expit(z) - first) + np.r_[0, 2 * w[1:]])

    result = minimize(loss, np.zeros(design.shape[1]), jac=True, method="L-BFGS-B")
    if not result.success:
        raise ValueError(result.message)
    p = expit(result.x[0] + ((query - mean) / sd) @ result.x[1:])
    rescue = outcomes[first == 0, 1:].mean(0)
    return np.column_stack([p, p[:, None] + (1 - p[:, None]) * rescue])


def build(rows, rng):
    x = np.array([[float(r["score"]), float(r["source"] == "boltz2")] for r in rows])
    y = np.array([["1" in r["matches"][:k] for k in (1, 2, 3)] for r in rows], float)
    family = np.array([r["family"] for r in rows])
    folds = np.array([int(r["fold"]) for r in rows])
    cv = np.zeros_like(y)
    baseline = np.zeros_like(y)
    for k in range(5):
        train, test = np.flatnonzero(folds != k), np.flatnonzero(folds == k)
        assert not set(family[train]) & set(family[test])
        cv[test] = fit(x, y, train, x[test])
        baseline[test] = y[train].mean(0)
    print("family-held-out Brier", ((cv - y)**2).mean(0).round(4),
          "vs training mean", ((baseline - y)**2).mean(0).round(4), flush=True)
    groups = [np.flatnonzero(family == label) for label in np.unique(family)]
    sources = ["vina", "boltz2"] if np.any(x[:, 1]) else ["vina"]
    grid = np.array([[score / 100, i] for i in range(len(sources)) for score in range(101)])
    point = fit(x, y, np.arange(len(y)), grid)
    samples = []
    while len(samples) < DRAWS:
        sampled = rng.integers(len(groups), size=len(groups))
        prediction = fit(x, y, np.concatenate([groups[i] for i in sampled]), grid)
        if prediction is not None:
            samples.append(prediction)
    low, high = np.quantile(samples, [.025, .975], axis=0)
    curves = {}
    for i, name in enumerate(sources):
        scores = x[x[:, 1] == i, 0]
        band = np.stack([point, low, high], axis=-1)[grid[:, 1] == i]
        assert np.isfinite(band).all() and (np.diff(band, axis=1) >= -1e-10).all()
        curves[name] = dict(domain=[min(scores), max(scores)], grid=band.round(5).tolist())
    return dict(pairs=len(rows), families=len(groups), curves=curves)


def main():
    with DATA.open() as stream:
        rows = list(csv.DictReader(stream))
    digest = hashlib.sha256(DATA.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    output = {"schema": 1, "draws": DRAWS, "data_sha256": digest}
    rng = np.random.default_rng(20261219)
    for site in ("predicted", "supplied"):
        output[site] = {}
        for method in ("gnina", "consensus"):
            print(site, method, flush=True)
            output[site][method] = build([r for r in rows if (r["site"], r["method"]) == (site, method)], rng)
    OUTPUT.write_text(json.dumps(output, allow_nan=False, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
