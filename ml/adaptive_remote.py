#!/usr/bin/env python3
"""Offline 'adaptive attacker' for the remote (KVM-over-IP) sessions.

The relay delivers motion in ~60 Hz packets. A careful attacker would hide this
by re-emitting the motion like a 1000 Hz mouse. This script rebuilds the cursor
path from the recorded packets, interpolates it on a 1 ms grid and emits integer
counts whenever the path crosses a whole count (like a real sensor). Clicks keep
their original times. Pauses stay pauses.

Variants:
  lin    linear interpolation between packets
  pchip  smooth monotone (PCHIP) interpolation
  jit    pchip + report-time jitter (sd 120 us) like a real USB mouse

Usage:
  adaptive_remote.py --variant pchip --out OUTDIR SESSION_DIR [SESSION_DIR ...]
Output sessions keep the same directory name (so the label is unchanged).
"""
import argparse, json, os, shutil
import numpy as np, pandas as pd
from scipy.interpolate import PchipInterpolator

GAP_US = 50_000      # gap that ends a motion segment (relay sends every ~17 ms while moving)
PACKET_US = 16_667   # nominal relay period


def segments(t, n):
    """Split motion frame indices into segments separated by gaps > GAP_US."""
    cut = np.where(np.diff(t) > GAP_US)[0] + 1
    return np.split(np.arange(n), cut)


def upsample(p, variant, rng):
    mv = p[(p.dx != 0) | (p.dy != 0)].reset_index(drop=True)
    other = p[(p.dx == 0) & (p.dy == 0)]          # button / wheel frames
    dev = int(p.dev.iloc[0])
    t = mv.t_us.to_numpy(np.int64)
    X = np.cumsum(mv.dx.to_numpy(float)); Y = np.cumsum(mv.dy.to_numpy(float))
    X0 = np.concatenate([[0.0], X[:-1]]); Y0 = np.concatenate([[0.0], Y[:-1]])
    rows = []
    for seg in segments(t, len(t)):
        # anchor: the motion of the first packet happened during the period before it
        tk = np.concatenate([[t[seg[0]] - PACKET_US], t[seg]]).astype(float)
        xk = np.concatenate([[X0[seg[0]]], X[seg]])
        yk = np.concatenate([[Y0[seg[0]]], Y[seg]])
        grid = np.arange(tk[0], tk[-1] + 1, 1000.0)
        if variant == "lin":
            xs = np.interp(grid, tk, xk); ys = np.interp(grid, tk, yk)
        else:
            xs = PchipInterpolator(tk, xk)(grid); ys = PchipInterpolator(tk, yk)(grid)
        # sensor-like quantisation: emit when the rounded position changes
        rx = np.round(xs - xk[0]).astype(int); ry = np.round(ys - yk[0]).astype(int)
        ddx = np.diff(rx); ddy = np.diff(ry)
        # make the segment end exactly at the recorded total
        ex = int(round(xk[-1] - xk[0])) - rx[-1] + rx[0]
        ey = int(round(yk[-1] - yk[0])) - ry[-1] + ry[0]
        ddx[-1] += ex; ddy[-1] += ey
        tt = grid[1:]
        keep = (ddx != 0) | (ddy != 0)
        for ti, a, b in zip(tt[keep], ddx[keep], ddy[keep]):
            if variant == "jit":
                ti = ti + rng.normal(0, 120)
            rows.append((int(ti), int(a), int(b), 0, 0, 0, 0))
    for r in other.itertuples():
        rows.append((int(r.t_us), 0, 0, int(r.wheel), int(r.hwheel), int(r.bdown), int(r.bup)))
    out = pd.DataFrame(rows, columns=["t_us", "dx", "dy", "wheel", "hwheel", "bdown", "bup"])
    out = out.sort_values("t_us", kind="stable").reset_index(drop=True)
    # two motion reports in the same microsecond are not possible; push forward by 1 us
    tv = out.t_us.to_numpy()
    for i in range(1, len(tv)):
        if tv[i] <= tv[i - 1]:
            tv[i] = tv[i - 1] + 1
    out["t_us"] = tv
    out.insert(1, "dev", dev); out.insert(2, "kind", "mouse_rel"); out.insert(3, "abs", 0)
    out.insert(6, "x", ""); out.insert(7, "y", "")
    out["dt_us"] = out.t_us.diff().fillna(-1).astype(np.int64)
    return out[["t_us", "dev", "kind", "abs", "dx", "dy", "x", "y", "wheel", "hwheel", "bdown", "bup", "dt_us"]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", choices=["lin", "pchip", "jit"], required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("sessions", nargs="+")
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed)
    os.makedirs(a.out, exist_ok=True)
    for s in a.sessions:
        s = s.rstrip("/")
        p = pd.read_csv(os.path.join(s, "pointer.csv"))
        q = upsample(p, a.variant, rng)
        d = os.path.join(a.out, os.path.basename(s))
        os.makedirs(d, exist_ok=True)
        q.to_csv(os.path.join(d, "pointer.csv"), index=False)
        meta = json.load(open(os.path.join(s, "meta.json")))
        meta["adaptive_variant"] = a.variant
        json.dump(meta, open(os.path.join(d, "meta.json"), "w"), indent=1)
        mv0 = p[(p.dx != 0) | (p.dy != 0)]; mv1 = q[(q.dx != 0) | (q.dy != 0)]
        print(f"{os.path.basename(s)}: frames {len(mv0)} -> {len(mv1)}, "
              f"sum dx {mv0.dx.sum()}->{mv1.dx.sum()}, dy {mv0.dy.sum()}->{mv1.dy.sum()}, "
              f"clicks {int((p.bdown!=0).sum())}->{int((q.bdown!=0).sum())}, "
              f"median dt {mv1.t_us.diff().median()/1000:.2f} ms")


if __name__ == "__main__":
    main()
