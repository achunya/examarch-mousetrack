#!/usr/bin/env python3
"""Remote sessions by order: did practice or the remote channel change behavior?

Compares median click rate, stroke rate and median speed (per session, over its
windows) for remote sessions done by the author, after the operator's own genuine
session, and before it, with the genuine sessions as reference.

Usage:
  order_check.py --manifest manifest.csv --genuine genuine.csv --attacks attacks.csv --out order.txt
"""
import argparse
import pandas as pd

ap = argparse.ArgumentParser()
ap.add_argument("--manifest", required=True)
ap.add_argument("--genuine", required=True)
ap.add_argument("--attacks", required=True)
ap.add_argument("--out", required=True)
a = ap.parse_args()

M = pd.read_csv(a.manifest)
order = M[M.group == "remote"].set_index("label")["order"].to_dict()
H = pd.read_csv(a.genuine)
A = pd.read_csv(a.attacks)
A = A[A.label.isin(order)]
cols = ["click_rate", "stroke_rate", "speed_median"]

hs = H.groupby("label")[cols].median()
rs = A.groupby("label")[cols].median()
rs["order"] = rs.index.map(order)
rs["speed_pct_of_genuine"] = [100 * (hs.speed_median < v).mean() for v in rs.speed_median]

lines = ["Genuine sessions (median of session medians):",
         hs.median().round(3).to_string(), "",
         "Remote sessions:", rs.round(3).to_string(), "",
         "Remote by order (median of session medians):",
         rs.groupby("order")[cols].median().round(3).to_string()]
txt = "\n".join(lines)
open(a.out, "w").write(txt + "\n")
print(txt)
