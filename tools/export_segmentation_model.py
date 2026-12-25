"""Export the trained v0.2.1 KNN inference artifact without raw pose records.

Usage: python -m tools.export_segmentation_model MANIFEST OUTPUT.npz
The KNN uses a per-reference-bank minimum, so preserve anonymous banks,
drop unlabelled vectors, and discard frame order. No source metadata,
video, original timestamps, raw 33-landmark records or camera dimensions.
"""
import argparse
from pathlib import Path
import numpy as np
from research.auto_phase.adapter_v021 import HEAVY, load_donors

def export(manifest, output):
    donors, _ = load_donors(Path(manifest))
    rng = np.random.default_rng(20261225)
    payload = dict(schema_version=np.array(1), feature_version=np.array("v01-50d"),
                   pose_model_sha256=np.array(HEAVY), bank_count=np.array(len(donors)))
    for i, (x, y) in enumerate(donors):
        indices = np.flatnonzero(y >= 0)
        indices = rng.permutation(indices)
        payload[f"x{i}"] = np.asarray(x[indices], dtype=np.float64)
        payload[f"y{i}"] = np.asarray(y[indices], dtype=np.int8)
    np.savez_compressed(output, **payload)

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manifest", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    export(args.manifest, args.output)
