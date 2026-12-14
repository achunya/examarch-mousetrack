#!/usr/bin/env python3
"""Session-score figure with the adaptive remote attacker as an extra column.

Usage:
  plot_sessions.py --base RES/sessions.csv --adaptive ADAPT_RES/sessions.csv \
                   --threshold 0.5717 --out fig_sessions.pdf
--base      sessions.csv from evaluate_attacks.py (genuine, bots, remote, replay)
--adaptive  sessions.csv from evaluate_attacks.py run on the adaptive remote sessions
Only Isolation Forest rows are plotted. Simulated (offline) sessions are hollow.
"""
import argparse
import numpy as np, pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ap = argparse.ArgumentParser()
ap.add_argument("--base", required=True)
ap.add_argument("--adaptive", required=True)
ap.add_argument("--threshold", type=float, required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--touch", default=None, help="sessions.csv with touchpad sessions (optional)")
ap.add_argument("--test", default=None, help="sessions.csv with the independent test group (optional)")
a = ap.parse_args()

B = pd.read_csv(a.base); B = B[B.model == "iforest"]
A = pd.read_csv(a.adaptive); A = A[(A.model == "iforest") & (A.group == "remote")].copy()
A["group"] = "remote_1k"
parts = [B, A]
if a.touch:
    T = pd.read_csv(a.touch); T = T[(T.model == "iforest") & (T.group == "touchpad")]
    parts.append(T)
if a.test:
    N = pd.read_csv(a.test); N = N[(N.model == "iforest") & (N.group == "test")]
    parts.append(N)
R = pd.concat(parts)

ink, ink2, blue = "#0b0b0b", "#52514e", "#2a78d6"
# IEEE template: figure labels in 8 pt Times (Liberation Serif has the same metrics)
plt.rcParams.update({"font.family": "serif",
                     "font.serif": ["Times New Roman", "Liberation Serif", "TeX Gyre Termes", "DejaVu Serif"],
                     "font.size": 8, "pdf.fonttype": 42, "axes.edgecolor": ink2,
                     "xtick.color": ink2, "ytick.color": ink2})
groups = ["human"] + (["test"] if a.test else []) + ["L1", "L2", "L3", "remote", "remote_1k", "replay"] + (["touchpad"] if a.touch else [])
names = {"human": "Genuine users", "test": "New test group\u2021", "L1": "Bot L1", "L2": "Bot L2",
         "L3": "Bot L3", "remote": "Remote, 60 Hz", "remote_1k": "Remote, 1 kHz*", "replay": "Replay",
         "touchpad": "Touchpad\u2020"}
# horizontal strip plot: one row per group, so 8 pt labels fit in one column
fig, ax = plt.subplots(figsize=(3.2, 2.45), dpi=300)   # one column of the IEEE A4 template (82 mm)
rng = np.random.default_rng(0)
for i, g in enumerate(groups):
    v = R[R.group == g].score.values
    y = i + rng.uniform(-0.15, 0.15, len(v))
    if g == "human":
        ax.scatter(v, y, s=10, color=ink2, zorder=3)
    elif g == "test":
        ax.scatter(v, y, s=10, color=ink2, marker="D", zorder=3)
    elif g == "touchpad":
        ax.scatter(v, y, s=10, facecolors="white", edgecolors=ink2, linewidths=0.9, zorder=3)
    elif g == "remote_1k":
        ax.scatter(v, y, s=10, facecolors="white", edgecolors=blue, linewidths=0.9, zorder=3)
    else:
        ax.scatter(v, y, s=10, color=blue, zorder=3)
thr = a.threshold
ax.axvline(thr, color=ink, lw=0.8, ls="--")
ax.text(thr + 0.002, len(groups) - 0.35, f"Threshold {thr:.3f}", ha="left", va="center", fontsize=8)
ax.set_yticks(range(len(groups))); ax.set_yticklabels([names[g] for g in groups], fontsize=8)
ax.set_ylim(len(groups) - 0.2 + 0.4, -0.6)
ax.set_xlabel("Session anomaly score")
ax.grid(axis="x", color="#e6e5e1", lw=0.5); ax.set_axisbelow(True)
for s in ["top", "right"]:
    ax.spines[s].set_visible(False)
fig.tight_layout()
fig.savefig(a.out)
fig.savefig(a.out.rsplit(".", 1)[0] + ".png")
for g in groups:
    v = R[R.group == g].score.values
    print(f"{g:10s} n={len(v):2d} flagged={int((v >= thr).sum())}  range {v.min():.3f}-{v.max():.3f}")
