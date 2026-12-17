#!/usr/bin/env python3
"""Baseline without machine learning: flag a session by the median interval between
consecutive motion frames.

    interval_rule.py --genuine G1 G2 ... --set remote R1 R2 ... --set test T1 ... --out interval_rule.txt

Rule (fixed before looking at attacks or test users):
  * Motion frames: frames of the most active pointer device with a nonzero relative
    movement, or a new position on an absolute device (touchpad).
  * Intervals between consecutive motion frames of 100 ms or longer are pauses and ignored.
  * Session statistic: median of the remaining intervals (ms).
  * Threshold: the same conformal quantile rule as for the models, applied to the
    genuine training sessions: the ceil((1 - alpha)(n + 1))-th smallest of the n medians.
    A session is flagged if its median is higher.
  * Genuine sessions are also evaluated leave-one-participant-out (threshold from the others).
Only the genuine sessions are used to set the threshold.
"""
from __future__ import annotations
import argparse, math, os, re
import numpy as np
import pandas as pd

PAUSE_MS = 100.0


def median_interval(folder: str) -> float:
    d = pd.read_csv(os.path.join(folder, "pointer.csv"))
    rel = (d["dx"].fillna(0) != 0) | (d["dy"].fillna(0) != 0)
    absmove = (d["abs"].fillna(0) == 1) & d["x"].notna()
    mv = d[rel | absmove]
    if mv.empty:
        return float("nan")
    dev = mv["dev"].value_counts().idxmax()          # most active pointer device
    t = mv[mv["dev"] == dev]["t_us"].to_numpy()
    iv = np.diff(t) / 1000.0
    iv = iv[(iv > 0) & (iv < PAUSE_MS)]
    return float(np.median(iv)) if len(iv) else float("nan")


def conformal_threshold(v, alpha: float) -> float:
    v = np.sort(np.asarray(v, dtype=float))
    k = math.ceil((1 - alpha) * (len(v) + 1))
    if k > len(v):
        raise SystemExit(f"need at least {math.ceil(1 / alpha) - 1} genuine sessions")
    return float(v[k - 1])


def label(folder: str) -> str:
    return re.sub(r"^\d+_", "", os.path.basename(os.path.normpath(folder)))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--genuine", nargs="+", required=True, help="genuine training session folders")
    ap.add_argument("--set", nargs="+", action="append", default=[], metavar=("NAME", "DIR"),
                    help="a named group of session folders to evaluate (repeatable)")
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    g = pd.Series({label(f): median_interval(f) for f in a.genuine})
    thr = conformal_threshold(g.values, a.alpha)
    lopo = sum(g[p] > conformal_threshold(g.drop(p).values, a.alpha) for p in g.index)
    lines = [f"interval rule: threshold {thr:.4f} ms (from {len(g)} genuine sessions, alpha {a.alpha})",
             f"  genuine medians: {g.min():.3f}-{g.max():.3f} ms; LOPO flagged {lopo}/{len(g)}; "
             f"in-sample flagged {int((g > thr).sum())}/{len(g)}"]
    rows = [("genuine", k, v) for k, v in g.items()]
    for s in a.set:
        name, folders = s[0], s[1:]
        m = pd.Series({label(f): median_interval(f) for f in folders})
        flagged = sorted(m[m > thr].index)
        lines.append(f"  {name:16s} flagged {len(flagged)}/{len(m)}   median range {m.min():.3f}-{m.max():.3f} ms"
                     f"   {' '.join(flagged)}")
        rows += [(name, k, v) for k, v in m.items()]
    txt = "\n".join(lines)
    print(txt)
    open(a.out, "w").write(txt + "\n")
    pd.DataFrame(rows, columns=["set", "label", "median_interval_ms"]).to_csv(
        os.path.splitext(a.out)[0] + "_sessions.csv", index=False)


if __name__ == "__main__":
    main()
