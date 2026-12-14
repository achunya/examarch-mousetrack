#!/usr/bin/env python3
"""Check that the C scorer (src/iforest.c) gives the same anomaly scores as scikit-learn.

Trains an Isolation Forest with the paper's settings on a feature CSV, exports it with
export_iforest.py, scores every row with sklearn and with the C helper `if_rowscore`,
and prints the largest absolute difference.

Usage:
  check_c_scorer.py --features genuine.csv --rowscore ../src/if_rowscore --out DIR
"""
import argparse, os, subprocess, sys
import numpy as np, pandas as pd
from sklearn.ensemble import IsolationForest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from export_iforest import export_iforest

META = {"session", "label", "win_start_us"}

ap = argparse.ArgumentParser()
ap.add_argument("--features", required=True)
ap.add_argument("--rowscore", required=True, help="path to the compiled if_rowscore helper")
ap.add_argument("--out", required=True)
ap.add_argument("--seed", type=int, default=0)
a = ap.parse_args()
os.makedirs(a.out, exist_ok=True)

df = pd.read_csv(a.features)
feats = [c for c in df.columns if c not in META]
X = df[feats].replace([np.inf, -np.inf], np.nan)
med = X.median()
Xi = X.fillna(med).values
clf = IsolationForest(n_estimators=200, max_samples=min(256, len(Xi)), random_state=a.seed).fit(Xi)
model = os.path.join(a.out, "check_model.txt")
rows = os.path.join(a.out, "check_rows.csv")
export_iforest(clf, feats, model, impute=med.values)
np.savetxt(rows, Xi, delimiter=",", fmt="%.17g")
c = np.array(subprocess.run([a.rowscore, model, rows], capture_output=True, text=True,
                            check=True).stdout.split(), dtype=float)
s = clf.score_samples(Xi)
d = float(np.max(np.abs(c - s)))
print(f"rows {len(s)}, max |C - sklearn| = {d:.2e}")
open(os.path.join(a.out, "c_vs_sklearn.txt"), "w").write(f"rows {len(s)}\nmax_abs_diff {d:.3e}\n")
sys.exit(0 if d < 1e-9 else 1)
