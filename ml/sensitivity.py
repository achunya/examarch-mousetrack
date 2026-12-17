#!/usr/bin/env python3
"""Sensitivity check for the attack AUCs: one model per comparison.

    sensitivity.py --human genuine.csv --attacks attacks.csv [--extra lin=lin.csv ...] --out sensitivity.txt

The main evaluation (evaluate_attacks.py) pools the out-of-fold genuine session scores
and the fold-averaged attack scores. Here, in each leave-one-participant-out fold, the
SAME Isolation Forest scores the held-out participant and the attack sessions; the AUC
is computed inside the fold and then averaged over the folds. Replay sessions are left
out (they are scored only by the fold of their source person). Same model settings,
folds and seed as evaluate_attacks.py.
"""
from __future__ import annotations
import argparse
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import roc_auc_score

META = {"session", "label", "win_start_us"}


def top_mean(v, q=0.10):
    v = np.sort(np.asarray(v))[::-1]
    return float(v[:max(1, int(np.ceil(q * len(v))))].mean())


def group_of(label: str) -> str | None:
    if label.startswith("rp_"):
        return None
    for g in ("L1", "L2", "L3"):
        if label.startswith(f"a_{g}"):
            return g
    if label.startswith("r_"):
        return "remote"
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--human", required=True)
    ap.add_argument("--attacks", required=True)
    ap.add_argument("--extra", nargs="*", default=[], help="NAME=features.csv, e.g. adaptive sessions")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    H = pd.read_csv(a.human)
    feats = [c for c in H.columns if c not in META]
    H["who"] = H["label"].str.extract(r"(p\d+)", expand=False)
    A = pd.read_csv(a.attacks)
    A["grp"] = A["label"].map(group_of)
    A = A[A["grp"].notna()]
    for spec in a.extra:
        name, path = spec.split("=", 1)
        X = pd.read_csv(path)
        X["grp"] = name
        X["label"] = name + ":" + X["label"]
        A = pd.concat([A, X], ignore_index=True)
    A = A.reset_index(drop=True)
    for D in (H, A):
        D[feats] = D[feats].replace([np.inf, -np.inf], np.nan)

    parts = sorted(H["who"].unique())
    k = int(H.groupby("who").size().min())
    groups = list(dict.fromkeys(A["grp"]))
    fold_s = {g: [] for g in groups}
    fold_w = {g: [] for g in groups}
    oof_s, oof_w = {}, []
    a_sum = np.zeros(len(A))
    for p in parts:
        tr = pd.concat([g.sample(n=min(k, len(g)), random_state=0) for _, g in H[H.who != p].groupby("who")])
        med = tr[feats].median()
        m = IsolationForest(n_estimators=200, max_samples=256, random_state=0, n_jobs=-1)
        m.fit(tr[feats].fillna(med).values)
        hw = -m.score_samples(H[H.who == p][feats].fillna(med).values)
        hs = top_mean(hw)
        oof_s[p] = hs
        oof_w.append(hw)
        aw = -m.score_samples(A[feats].fillna(med).values)
        a_sum += aw
        A["w"] = aw
        for g in groups:
            sub = A[A.grp == g]
            ss = sub.groupby("label")["w"].apply(top_mean).values
            fold_s[g].append(np.mean((ss > hs) + 0.5 * (ss == hs)))
            y = np.r_[np.zeros(len(hw)), np.ones(len(sub))]
            fold_w[g].append(roc_auc_score(y, np.r_[hw, sub["w"].values]))
    A["w"] = a_sum / len(parts)
    gs = np.array(list(oof_s.values()))
    gw = np.concatenate(oof_w)
    lines = ["Isolation Forest AUC: pooled (as in the paper) vs. within each fold (same model), mean over folds",
             f"{'group':16s} {'session pooled':>14s} {'per fold':>9s} {'window pooled':>14s} {'per fold':>9s}"]
    worst = 0.0
    for g in groups:
        sub = A[A.grp == g]
        ss = sub.groupby("label")["w"].apply(top_mean).values
        ps = roc_auc_score(np.r_[np.zeros(len(gs)), np.ones(len(ss))], np.r_[gs, ss])
        pw = roc_auc_score(np.r_[np.zeros(len(gw)), np.ones(len(sub))], np.r_[gw, sub["w"].values])
        fs, fw = float(np.mean(fold_s[g])), float(np.mean(fold_w[g]))
        worst = max(worst, abs(ps - fs), abs(pw - fw))
        lines.append(f"{g:16s} {ps:14.3f} {fs:9.3f} {pw:14.3f} {fw:9.3f}")
    lines.append(f"largest difference: {worst:.3f}")
    txt = "\n".join(lines)
    print(txt)
    open(a.out, "w").write(txt + "\n")


if __name__ == "__main__":
    main()
