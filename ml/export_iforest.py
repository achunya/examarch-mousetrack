"""Export a trained sklearn IsolationForest to the flat text format that
src/iforest.c reads. Keeping the exporter tiny and separate makes it easy to
unit-test the C<->sklearn equivalence."""
from __future__ import annotations
import numpy as np


def export_iforest(clf, feature_names, path: str, impute=None) -> None:
    """Write `clf` (a fitted sklearn IsolationForest) to `path`.

    Format:
        IFOREST 1
        n_estimators <T>
        max_samples  <psi>
        n_features   <F>
        offset       <offset_>
        feature_names <csv>
        tree <nnodes>
        <id> <cl> <cr> <feat> <thr> <nns>
        ...
    Child ids are tree-local; leaves have cl == -1. These match sklearn's
    tree_ arrays one-to-one, so the C evaluator replays splits exactly.
    """
    T = len(clf.estimators_)
    psi = int(clf.max_samples_)
    F = int(clf.n_features_in_)
    with open(path, "w") as f:
        f.write("IFOREST 1\n")
        f.write(f"n_estimators {T}\n")
        f.write(f"max_samples {psi}\n")
        f.write(f"n_features {F}\n")
        f.write(f"offset {clf.offset_:.17g}\n")
        f.write("feature_names " + ",".join(feature_names) + "\n")
        if impute is not None:
            f.write("impute " + " ".join(f"{float(v):.17g}" for v in impute) + "\n")
        for est in clf.estimators_:
            tr = est.tree_
            nn = tr.node_count
            cl = tr.children_left
            cr = tr.children_right
            feat = tr.feature
            thr = tr.threshold
            nns = tr.n_node_samples
            f.write(f"tree {nn}\n")
            for i in range(nn):
                # leaves: feature/threshold are undefined (-2); C ignores them
                f.write(f"{i} {int(cl[i])} {int(cr[i])} {int(feat[i])} "
                        f"{float(thr[i]):.17g} {int(nns[i])}\n")


def average_path_length(n):
    n = np.asarray(n, dtype=float)
    out = np.zeros_like(n)
    out[n <= 1] = 0.0
    two = n == 2
    out[two] = 1.0
    m = n > 2
    euler = 0.5772156649015328606
    out[m] = 2.0 * (np.log(n[m] - 1.0) + euler) - 2.0 * (n[m] - 1.0) / n[m]
    return out
