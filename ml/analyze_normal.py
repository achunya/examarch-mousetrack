#!/usr/bin/env python3
"""Normal-only analysis (part 1, before any attack data).

Answers: does a one-class model trained on other people flag a genuine,
held-out person? Which features are stable across people?

    examarch-features sessions/*/ > features.csv
    python3 analyze_normal.py --features features.csv --out results_normal/ [--export]

Method:
  * participant = session label (pNN); one session per participant.
  * Leave-one-participant-out (LOPO): Isolation Forest is trained on the other
    participants with the SAME number of windows from each of them
    (--per-participant, default = smallest participant), so a long session
    cannot dominate what "normal" means.
  * Session score = mean anomaly of the top 10% windows (same as examarch-score).
  * Threshold for participant p = conformal quantile of the other participants'
    out-of-fold session scores at --alpha. Flag p if its score >= threshold.
    With n participants the smallest measurable FPR is 1/n.
  * Window level: share of p's windows above the (1-alpha) quantile of the
    other participants' out-of-fold window scores.
Outputs: per_participant.csv, oof_windows.csv, feature_stability.csv, summary.json
         (+ if_model.txt and threshold.txt with --export)
"""
from __future__ import annotations
import argparse, json, os, sys
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from export_iforest import export_iforest

META = ["session", "label", "win_start_us"]


def top_mean(v, q=0.10):
    v = np.sort(np.asarray(v))[::-1]
    k = max(1, int(np.ceil(q * len(v))))
    return float(v[:k].mean())


def conformal(cal, alpha):
    cal = np.sort(np.asarray(cal)); n = len(cal)
    r = int(np.ceil((1 - alpha) * (n + 1))) - 1
    return float(cal[min(max(r, 0), n - 1)]) if r < n else float("inf")


def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n; d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def balanced(df, k, seed):
    parts = [g.sample(n=min(k, len(g)), random_state=seed) for _, g in df.groupby("participant")]
    return pd.concat(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", required=True)
    ap.add_argument("--out", default="results_normal")
    ap.add_argument("--per-participant", type=int, default=0, help="windows per participant in training (0 = smallest)")
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--topq", type=float, default=0.10)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--exclude", default="", help="comma-separated participant codes to drop")
    ap.add_argument("--export", action="store_true",
                    help="also train the final model on everyone and export it for the C scorer")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    X = pd.read_csv(a.features)
    feats = [c for c in X.columns if c not in META]
    X["participant"] = X["label"].astype(str).str.extract(r"(p\d+)", expand=False)
    X = X.dropna(subset=["participant"])
    if a.exclude:
        X = X[~X["participant"].isin(a.exclude.split(","))]
    X[feats] = X[feats].replace([np.inf, -np.inf], np.nan)   # NaN = undefined, imputed per fold
    parts = sorted(X["participant"].unique())
    counts = X.groupby("participant").size()
    k = a.per_participant or int(counts.min())
    print(f"{len(parts)} participants, {len(X)} windows, {len(feats)} features, "
          f"{k} windows/participant in training", file=sys.stderr)

    # ---- LOPO: out-of-fold window scores for every participant ----
    oof = {}
    for p in parts:
        tr = balanced(X[X.participant != p], k, a.seed)
        med = tr[feats].median()                      # imputation learned on training people only
        m = IsolationForest(n_estimators=200, max_samples=min(256, len(tr)),
                            random_state=a.seed, n_jobs=-1).fit(tr[feats].fillna(med).values)
        te = X[X.participant == p]
        oof[p] = -m.score_samples(te[feats].fillna(med).values)
    sess = {p: top_mean(v, a.topq) for p, v in oof.items()}
    pd.DataFrame([(p, x) for p, v in oof.items() for x in v], columns=["participant", "window_score"]
                 ).to_csv(os.path.join(a.out, "oof_windows.csv"), index=False)

    rows = []
    for p in parts:
        others = [q for q in parts if q != p]
        thr = conformal([sess[q] for q in others], a.alpha)
        wthr = np.quantile(np.concatenate([oof[q] for q in others]), 1 - a.alpha)
        rows.append(dict(participant=p, n_windows=int(counts[p]),
                         session_score=round(sess[p], 4), threshold=round(thr, 4),
                         flagged=bool(sess[p] >= thr),
                         window_exceed=round(float(np.mean(oof[p] >= wthr)), 3),
                         window_mean=round(float(np.mean(oof[p])), 4)))
    res = pd.DataFrame(rows).sort_values("session_score", ascending=False)
    res.to_csv(os.path.join(a.out, "per_participant.csv"), index=False)

    n = len(parts); kf = int(res.flagged.sum()); lo, hi = wilson(kf, n)
    wexc = float(np.mean([r["window_exceed"] for r in rows]))
    summary = dict(participants=n, windows=int(len(X)), windows_per_participant_train=k,
                   alpha=a.alpha, flagged_sessions=kf, session_fpr=kf / n,
                   session_fpr_wilson95=[round(lo, 3), round(hi, 3)],
                   mean_window_exceed=round(wexc, 4))
    json.dump(summary, open(os.path.join(a.out, "summary.json"), "w"), indent=2)

    # ---- feature stability: share of variance between participants ----
    st = []
    for f in feats:
        tot = X[f].var()
        between = X.groupby("participant")[f].mean().var()
        within_cv = (X.groupby("participant")[f].std() /
                     X.groupby("participant")[f].mean().abs().replace(0, np.nan)).median()
        st.append(dict(feature=f, nan_frac=round(X[f].isna().mean(), 3),
                       between_share=round(between / tot, 3) if tot > 0 else np.nan,
                       median_within_cv=round(within_cv, 3) if pd.notna(within_cv) else np.nan))
    pd.DataFrame(st).sort_values("between_share", ascending=False).to_csv(
        os.path.join(a.out, "feature_stability.csv"), index=False)

    if a.export:
        tr = balanced(X, k, a.seed)
        med = tr[feats].median()
        final = IsolationForest(n_estimators=200, max_samples=min(256, len(tr)),
                                random_state=a.seed, n_jobs=-1).fit(tr[feats].fillna(med).values)
        export_iforest(final, feats, os.path.join(a.out, "if_model.txt"), impute=med.values)
        thr = conformal(list(sess.values()), a.alpha)
        open(os.path.join(a.out, "threshold.txt"), "w").write(f"{thr:.6f}\n")
        summary["exported_threshold"] = thr
        json.dump(summary, open(os.path.join(a.out, "summary.json"), "w"), indent=2)
        print(f"exported model + threshold {thr:.4f} to {a.out}", file=sys.stderr)

    print(res.to_string(index=False))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
