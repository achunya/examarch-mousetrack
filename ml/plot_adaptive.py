#!/usr/bin/env python3
"""Figure: remote session as recorded (60 Hz relay) vs. adaptive 1 kHz version.

(a) path length over time for the largest movement of one session (zoomed);
(b) cumulative distribution of the time between motion events for all genuine
    sessions (pooled), the relay session and its adaptive version.

Usage:
  plot_adaptive.py --relay DIR --adaptive DIR --genuine DIR [DIR ...] --out fig_adaptive.pdf
"""
import argparse
import numpy as np, pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ap = argparse.ArgumentParser()
ap.add_argument("--relay", required=True)
ap.add_argument("--adaptive", required=True)
ap.add_argument("--genuine", nargs="+", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--zoom", default="100,250", help="time window of panel (a) in ms")
a = ap.parse_args()

# IEEE template: figure labels in 8 pt Times (Liberation Serif has the same metrics)
plt.rcParams.update({"font.size": 8, "font.family": "serif",
                     "font.serif": ["Times New Roman", "Liberation Serif", "TeX Gyre Termes", "DejaVu Serif"],
                     "mathtext.fontset": "stix", "pdf.fonttype": 42, "axes.linewidth": 0.6})
C = {"human": "#333333", "relay": "#D55E00", "adapt": "#0072B2"}


def motion(path):
    p = pd.read_csv(path + "/pointer.csv")
    p = p[p.dev == p.dev.value_counts().idxmax()]          # busiest device only
    return p[(p.dx != 0) | (p.dy != 0)]


def intervals(D):
    dt = np.diff(D.t_us.values) / 1000
    return dt[(dt > 0) & (dt < 50)]                        # within movements


R, A = motion(a.relay), motion(a.adaptive)
t = R.t_us.values
segs = np.split(np.arange(len(R)), np.where(np.diff(t) > 50000)[0] + 1)
g = max(segs, key=lambda g: np.hypot(R.dx.values[g], R.dy.values[g]).sum())
t0, t1 = t[g[0]] - 16667, t[g[-1]]


def cum(D):
    D = D[(D.t_us >= t0) & (D.t_us <= t1)]
    return (D.t_us.values - t0) / 1000, np.cumsum(np.hypot(D.dx.values, D.dy.values))


fig, ax = plt.subplots(1, 2, figsize=(3.2, 1.9), gridspec_kw={"width_ratios": [1.1, 1]})
x, y = cum(R)
ax[0].step(np.r_[0, x], np.r_[0, y], where="post", color=C["relay"], lw=1.0, label="relay, 60 Hz")
x2, y2 = cum(A)
ax[0].plot(x2, y2, color=C["adapt"], lw=1.0, label="adaptive, 1 kHz")
z0, z1 = map(float, a.zoom.split(","))
m = (x2 >= z0) & (x2 <= z1)
ax[0].set_xlim(z0, z1)
ax[0].set_ylim(y2[m].min() - 20, y2[m].max() + 20)
ax[0].set_xlabel("Time in movement (ms)"); ax[0].set_ylabel("Path length (counts)")
ax[0].legend(frameon=False, loc="upper left", handlelength=1.2, fontsize=8, borderaxespad=0.1)
ax[0].set_title("(a) One movement", fontsize=8)

H = np.concatenate([intervals(motion(d)) for d in a.genuine])
for v, k, lab, ls in [(H, "human", "genuine", "--"), (intervals(R), "relay", "relay", "-"),
                      (intervals(A), "adapt", "adaptive", "-")]:
    v = np.sort(v)
    ax[1].plot(v, np.arange(1, len(v) + 1) / len(v), color=C[k], lw=1.0, ls=ls, label=lab)
ax[1].set_xscale("log"); ax[1].set_xlim(0.5, 50); ax[1].set_ylim(0, 1.02)
ax[1].set_xlabel("Event interval (ms)"); ax[1].set_ylabel("Cumulative share")
ax[1].legend(frameon=False, fontsize=8, handlelength=1.0, loc="center left", bbox_to_anchor=(0.30, 0.32))
ax[1].set_title("(b) Event timing", fontsize=8)
for s in ax:
    s.spines[["top", "right"]].set_visible(False)
fig.tight_layout(pad=0.4, w_pad=0.8)
fig.savefig(a.out)
