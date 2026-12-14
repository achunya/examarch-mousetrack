#!/usr/bin/env python3
"""Part 2: how well do one-class models trained on genuine users flag attack sessions?

    examarch-features dataset/sessions/*/ > human.csv
    examarch-features attacks/*_a_*/      > attacks.csv
    python3 evaluate_attacks.py --human human.csv --attacks attacks.csv --out results_attacks/

Protocol (no attack data is ever used for training or tuning):
  * Leave-one-participant-out over the genuine users. Each fold trains on 19 people
    (equal number of windows per person, median imputation from the training people)
    and scores the held-out person AND every attack window. Attack window scores
    are averaged over the folds, so humans and attacks are both scored out of sample.
  * Session score = mean of the 10% most anomalous windows (as in examarch-score).
  * Session threshold = conformal (1 - alpha) quantile of the genuine LOPO session
    scores. With 20 people and alpha = 0.05 this is their maximum.
  * Models: Isolation Forest (deployed), One-Class SVM and LOF (comparison only).
Outputs: sessions.csv, summary.json, summary.txt, fig_sessions.pdf/png
"""
from __future__ import annotations
import argparse, json, os, re, sys
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.svm import OneClassSVM
from sklearn.neighbors import LocalOutlierFactor
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import roc_auc_score

META = ["session", "label", "win_start_us"]

GROUPS = {
    "kinematics": ["speed_mean", "speed_std", "speed_median", "speed_p95", "accel_rms_rel",
                   "jerk_rms_rel", "peak_to_mean", "time_to_peak", "submovements"],
    "geometry": ["straightness", "straight_frac", "turn_mean", "turn_std", "curvature_mean",
                 "overshoot_frac", "dir_entropy"],
    "timing": ["event_rate_hz", "dt_cv", "dt_entropy", "frac_dt_burst", "dt_regular_frac"],
    "steps": ["step_max_rel", "jump_frac", "axis_frac"],
    "rhythm_clicks": ["pause_frac", "stroke_rate", "click_rate", "click_dur_ms", "click_dur_cv",
                      "click_latency_ms", "click_still_frac", "click_nomove_frac"],
}


def top_mean(v, q=0.10):
    v = np.sort(np.asarray(v))[::-1]
    return float(v[:max(1, int(np.ceil(q * len(v))))].mean())


def conformal(cal, alpha):
    cal = np.sort(np.asarray(cal)); n = len(cal)
    r = int(np.ceil((1 - alpha) * (n + 1))) - 1
    return float(cal[min(max(r, 0), n - 1)])


def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n; d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (round(float(max(0.0, c - h)), 3), round(float(min(1.0, c + h)), 3))


def make_model(name, seed):
    if name == "iforest":
        return IsolationForest(n_estimators=200, max_samples=256, random_state=seed, n_jobs=-1)
    if name == "ocsvm":
        return OneClassSVM(kernel="rbf", gamma="scale", nu=0.05)
    return LocalOutlierFactor(n_neighbors=20, novelty=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--human", required=True)
    ap.add_argument("--attacks", required=True)
    ap.add_argument("--out", default="results_attacks")
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--drop", default="", help="comma-separated feature groups or features to leave out (ablation)")
    ap.add_argument("--models", default="iforest,ocsvm,lof")
    ap.add_argument("--no-figure", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    H = pd.read_csv(a.human); A = pd.read_csv(a.attacks)
    feats = [c for c in H.columns if c not in META]
    drop = set()
    for d in filter(None, a.drop.split(",")):
        drop |= set(GROUPS.get(d, [d]))
    feats = [f for f in feats if f not in drop]
    for D in (H, A):
        D[feats] = D[feats].replace([np.inf, -np.inf], np.nan)
    H["who"] = H["label"].astype(str).str.extract(r"(p\d+)", expand=False)
    A["who"] = A["label"].astype(str)
    lab = A["label"].astype(str)
    A["level"] = lab.str.extract(r"a_(L\d)", expand=False)
    A.loc[lab.str.match(r"rp_"), "level"] = "replay"
    A.loc[lab.str.match(r"r_\d"), "level"] = "remote"
    # genuine users on a different pointing device (touchpad); not an attack, scored like one
    A.loc[lab.str.match(r"tch\d"), "level"] = "touchpad"
    # new genuine participants recorded after the model was frozen (independent test group)
    A.loc[lab.str.match(r"p\d+$"), "level"] = "test"
    # a replay of person X is scored only by the fold model that never saw X
    A["source"] = lab.str.extract(r"rp_(p\d+)", expand=False)
    parts = sorted(H["who"].dropna().unique())
    k = int(H.groupby("who").size().min())
    print(f"{len(parts)} people, {len(H)} human windows, {A['who'].nunique()} attack sessions, "
          f"{len(A)} attack windows, {k} windows/person in training", file=sys.stderr)

    models = a.models.split(",")
    h_oof = {m: {} for m in models}                       # person -> window scores
    a_sum = {m: np.zeros(len(A)) for m in models}
    a_cnt = np.zeros(len(A))
    for p in parts:
        tr = pd.concat([g.sample(n=min(k, len(g)), random_state=a.seed)
                        for _, g in H[H.who != p].groupby("who")])
        med = tr[feats].median()
        Xtr = tr[feats].fillna(med).values
        Xte = H[H.who == p][feats].fillna(med).values
        Xa = A[feats].fillna(med).values
        use = (A["source"].isna() | (A["source"] == p)).values
        a_cnt += use
        for m in models:
            if m == "iforest":
                mdl = make_model(m, a.seed).fit(Xtr)
                h_oof[m][p] = -mdl.score_samples(Xte); a_sum[m] += use * -mdl.score_samples(Xa)
            else:
                sc = StandardScaler().fit(Xtr)
                mdl = make_model(m, a.seed).fit(sc.transform(Xtr))
                h_oof[m][p] = -mdl.score_samples(sc.transform(Xte))
                a_sum[m] += use * -mdl.score_samples(sc.transform(Xa))

    rows, summary = [], {}
    for m in models:
        A[f"w_{m}"] = a_sum[m] / a_cnt
        hs = {p: top_mean(v) for p, v in h_oof[m].items()}
        as_ = A.groupby("who").agg(level=("level", "first"), s=(f"w_{m}", top_mean))
        thr = conformal(list(hs.values()), a.alpha)
        # genuine false positives: each person against the threshold of the other people
        fp = sum(hs[p] >= conformal([hs[q] for q in parts if q != p], a.alpha) for p in parts)
        hw = np.concatenate(list(h_oof[m].values()))
        wthr = np.quantile(hw, 1 - a.alpha)
        res = {"session_threshold": round(thr, 4), "genuine_flagged": int(fp), "genuine_n": len(parts),
               "genuine_fpr_wilson": wilson(fp, len(parts)), "levels": {}}
        levels = [l for l in ["L1", "L2", "L3", "remote", "replay", "touchpad", "test"] if (A.level == l).any()]
        for lvl in levels + ["all"]:
            S = as_ if lvl == "all" else as_[as_.level == lvl]
            W = A if lvl == "all" else A[A.level == lvl]
            det = int((S.s >= thr).sum())
            y = np.r_[np.zeros(len(hs)), np.ones(len(S))]
            yw = np.r_[np.zeros(len(hw)), np.ones(len(W))]
            res["levels"][lvl] = {
                "sessions": int(len(S)), "detected": det, "tpr": round(det / len(S), 3),
                "tpr_wilson": wilson(det, len(S)),
                "session_auc": round(roc_auc_score(y, np.r_[list(hs.values()), S.s.values]), 3),
                "window_auc": round(roc_auc_score(yw, np.r_[hw, W[f"w_{m}"].values]), 3),
                "window_tpr_at_fpr": round(float((W[f"w_{m}"] >= wthr).mean()), 3)}
        summary[m] = res
        for p, s in hs.items():
            rows.append(dict(model=m, session=p, group="human", score=round(s, 4), flagged=bool(s >= thr)))
        for w, r in as_.iterrows():
            rows.append(dict(model=m, session=w, group=r.level, score=round(r.s, 4), flagged=bool(r.s >= thr)))

    pd.DataFrame(rows).to_csv(os.path.join(a.out, "sessions.csv"), index=False)
    json.dump(summary, open(os.path.join(a.out, "summary.json"), "w"), indent=2)

    lines = [f"alpha = {a.alpha}; people = {len(parts)}; attack sessions = {A['who'].nunique()}", ""]
    for m in models:
        s = summary[m]
        lines.append(f"{m}: threshold {s['session_threshold']}, genuine flagged {s['genuine_flagged']}/{s['genuine_n']} "
                     f"(Wilson {s['genuine_fpr_wilson']})")
        for lvl, v in s["levels"].items():
            lines.append(f"  {lvl:3s}: detected {v['detected']}/{v['sessions']} (Wilson {v['tpr_wilson']}), "
                         f"session AUC {v['session_auc']}, window AUC {v['window_auc']}, "
                         f"window TPR at 5% window FPR {v['window_tpr_at_fpr']}")
        lines.append("")
    txt = "\n".join(lines)
    open(os.path.join(a.out, "summary.txt"), "w").write(txt)
    print(txt)

    if a.no_figure or "iforest" not in models:
        return
    # figure: session scores of the deployed model
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ink, ink2, blue = "#0b0b0b", "#52514e", "#2a78d6"
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8, "axes.edgecolor": ink2,
                         "xtick.color": ink2, "ytick.color": ink2})
    R = pd.DataFrame(rows); R = R[R.model == "iforest"]
    groups = ["human"] + [l for l in ["L1", "L2", "L3", "remote", "replay"] if (R.group == l).any()]
    names = {"human": "Genuine\n(LOPO)", "L1": "Bot L1", "L2": "Bot L2", "L3": "Bot L3",
             "remote": "Remote", "replay": "Replay"}
    fig, ax = plt.subplots(figsize=(3.5, 2.3), dpi=300)
    rng = np.random.default_rng(0)
    for i, g in enumerate(groups):
        v = R[R.group == g].score.values
        ax.scatter(i + rng.uniform(-0.12, 0.12, len(v)), v, s=12,
                   color=ink2 if g == "human" else blue, zorder=3)
    thr = summary["iforest"]["session_threshold"]
    ax.axhline(thr, color=ink, lw=0.8, ls="--")
    ax.text(len(groups) - 1, thr - 0.003, f"threshold ({thr:.3f})", ha="center", va="top", fontsize=6.5)
    ax.set_xticks(range(len(groups))); ax.set_xticklabels([names[g] for g in groups])
    ax.set_ylabel("Session anomaly score")
    ax.grid(axis="y", color="#e6e5e1", lw=0.5); ax.set_axisbelow(True)
    for s in ["top", "right"]:
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(a.out, "fig_sessions.pdf")); fig.savefig(os.path.join(a.out, "fig_sessions.png"))


if __name__ == "__main__":
    main()
