#!/usr/bin/env bash
# Reproduce every number and figure of the paper from the raw dataset.
#
#   ./scripts/reproduce.sh /path/to/examarch-pointer-dataset [OUT_DIR]
#
# Needs: a C compiler (cc), make, Python 3.10+ with the packages in ml/requirements.txt.
# Takes about 5 minutes on a laptop. All steps are deterministic (fixed seeds).
set -euo pipefail

DATA="$(cd "${1:?usage: reproduce.sh DATASET_DIR [OUT_DIR]}" && pwd)"
OUT="${2:-results}"
mkdir -p "$OUT" && OUT="$(cd "$OUT" && pwd)"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
PY="${PYTHON:-python3}"
ML="$REPO/ml"
FEAT="$REPO/src/examarch-features"
SCORE="$REPO/src/examarch-score"
export PYTHONHASHSEED=0
export SOURCE_DATE_EPOCH=1797120000   # fixed PDF dates, so figures are byte-identical
log() { printf '\n== %s\n' "$*"; }

# folders of one kind, from manifest.csv:  sel ROLE [GROUP] [ROUND]
sel() {
  "$PY" - "$DATA" "$@" <<'EOF'
import sys, csv
data, role = sys.argv[1], sys.argv[2]
group = sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] else None
rnd = sys.argv[4] if len(sys.argv) > 4 else None
for r in csv.DictReader(open(f"{data}/manifest.csv")):
    if r["role"] != role: continue
    if group and r["group"] not in group.split(","): continue
    if rnd and r["round"] != rnd: continue
    print(f"{data}/{r['folder']}")
EOF
}

log "1. build C tools"
make -s -C "$REPO/src" all if_rowscore

log "2. features (32 per 5 s window)"
mkdir -p "$OUT/features"
"$FEAT" $(sel genuine)                        > "$OUT/features/genuine.csv"  2> "$OUT/features/genuine.log"
"$FEAT" $(sel attack)                         > "$OUT/features/attacks.csv"  2> "$OUT/features/attacks.log"
"$FEAT" $(sel genuine_other_device touchpad)  > "$OUT/features/touchpad.csv" 2> "$OUT/features/touchpad.log"
"$FEAT" $(sel genuine human 1)                > "$OUT/features/round1.csv"   2> "$OUT/features/round1.log"
"$FEAT" $(sel test)                           > "$OUT/features/test.csv"     2> "$OUT/features/test.log"
tail -n1 "$OUT"/features/*.log

log "3. C scorer equals scikit-learn"
"$PY" "$ML/check_c_scorer.py" --features "$OUT/features/genuine.csv" \
      --rowscore "$REPO/src/if_rowscore" --out "$OUT/c_check"

log "4. RQ1: genuine users only (LOPO, conformal threshold)"
mkdir -p "$OUT/normal"
"$PY" "$ML/analyze_normal.py" --features "$OUT/features/genuine.csv" --out "$OUT/normal" > "$OUT/normal.txt" 2>&1 || { cat "$OUT/normal.txt"; exit 1; }
tail -n 14 "$OUT/normal.txt"

log "5. RQ1: model trained on round 1 only, tested on the round 3 students"
mkdir -p "$OUT/round1_model"
"$PY" "$ML/analyze_normal.py" --features "$OUT/features/round1.csv" --out "$OUT/round1_model" --export > "$OUT/round1_model.txt" 2>&1
THR1=$(cat "$OUT/round1_model/threshold.txt")
: > "$OUT/round1_model/round3_scores.txt"
for d in $(sel genuine human 3); do
  printf '%s ' "$(basename "$d")" >> "$OUT/round1_model/round3_scores.txt"
  "$SCORE" -m "$OUT/round1_model/if_model.txt" -t "$THR1" "$d" | grep -E 'score|verdict' | tr -s ' \n' ' ' >> "$OUT/round1_model/round3_scores.txt"
  echo >> "$OUT/round1_model/round3_scores.txt"
done
echo "threshold $THR1; flagged: $(grep -c FLAG "$OUT/round1_model/round3_scores.txt") of $(wc -l < "$OUT/round1_model/round3_scores.txt")"

log "5b. independent test: model on all genuine users (= the model frozen on 12 Dec), scored on the test group"
mkdir -p "$OUT/final_model"
"$PY" "$ML/analyze_normal.py" --features "$OUT/features/genuine.csv" --out "$OUT/final_model" --export > "$OUT/final_model.txt" 2>&1
THRF=$(cat "$OUT/final_model/threshold.txt")
sha256sum "$OUT/final_model/if_model.txt" "$OUT/final_model/threshold.txt" | sed "s#$OUT/##" > "$OUT/final_model/SHA256SUMS"
: > "$OUT/final_model/test_scores.txt"
for d in $(sel test); do
  printf '%s ' "$(basename "$d")" >> "$OUT/final_model/test_scores.txt"
  "$SCORE" -m "$OUT/final_model/if_model.txt" -t "$THRF" "$d" | grep -E 'score|verdict' | tr -s ' \n' ' ' >> "$OUT/final_model/test_scores.txt"
  echo >> "$OUT/final_model/test_scores.txt"
done
echo "threshold $THRF; test flagged: $(grep -c FLAG "$OUT/final_model/test_scores.txt") of $(wc -l < "$OUT/final_model/test_scores.txt")"

log "6. RQ2 + RQ3: attacks (IF, OCSVM, LOF)"
"$PY" "$ML/evaluate_attacks.py" --human "$OUT/features/genuine.csv" --attacks "$OUT/features/attacks.csv" \
      --out "$OUT/attacks" | tee "$OUT/attacks.txt"
THR=$(grep -m1 '^iforest: threshold' "$OUT/attacks.txt" | awk '{print $3}' | tr -d ',')

log "7. ablation (Isolation Forest)"
for g in timing timing,steps; do
  "$PY" "$ML/evaluate_attacks.py" --human "$OUT/features/genuine.csv" --attacks "$OUT/features/attacks.csv" \
        --out "$OUT/ablation_${g/,/_}" --models iforest --no-figure --drop "$g" | tee "$OUT/ablation_${g/,/_}.txt"
done

log "8. touchpad users (genuine, other device)"
"$PY" "$ML/evaluate_attacks.py" --human "$OUT/features/genuine.csv" --attacks "$OUT/features/touchpad.csv" \
      --out "$OUT/touchpad" --no-figure | tee "$OUT/touchpad.txt"

log "8b. independent test group, scored like the touchpad group (all three models)"
"$PY" "$ML/evaluate_attacks.py" --human "$OUT/features/genuine.csv" --attacks "$OUT/features/test.csv" \
      --out "$OUT/test_group" --no-figure | tee "$OUT/test_group.txt"

log "9. RQ3: adaptive remote attacker (60 Hz packets re-emitted as 1 kHz)"
mkdir -p "$OUT/adaptive"
for v in lin pchip jit; do
  "$PY" "$ML/adaptive_remote.py" --variant "$v" --out "$OUT/adaptive/$v" $(sel attack remote) > "$OUT/adaptive/$v.log"
  "$FEAT" "$OUT"/adaptive/$v/*_r_* > "$OUT/adaptive/${v}_features.csv" 2>/dev/null
  "$PY" "$ML/evaluate_attacks.py" --human "$OUT/features/genuine.csv" --attacks "$OUT/adaptive/${v}_features.csv" \
        --out "$OUT/adaptive_$v" --models iforest --no-figure | tee "$OUT/adaptive_$v.txt"
done
"$PY" "$ML/evaluate_attacks.py" --human "$OUT/features/genuine.csv" --attacks "$OUT/adaptive/pchip_features.csv" \
      --out "$OUT/adaptive_pchip_no_rhythm" --models iforest --no-figure --drop rhythm_clicks | tee "$OUT/adaptive_pchip_no_rhythm.txt"

log "10. remote sessions by order (practice vs. remote channel)"
"$PY" "$ML/order_check.py" --manifest "$DATA/manifest.csv" --genuine "$OUT/features/genuine.csv" \
      --attacks "$OUT/features/attacks.csv" --out "$OUT/order.txt"

log "11. figures"
"$PY" "$ML/plot_sessions.py" --base "$OUT/attacks/sessions.csv" --adaptive "$OUT/adaptive_pchip/sessions.csv" \
      --touch "$OUT/touchpad/sessions.csv" --test "$OUT/test_group/sessions.csv" --threshold "$THR" --out "$OUT/fig_sessions.pdf"
R3=$(sel attack remote | grep '_r_03$')
"$PY" "$ML/plot_adaptive.py" --relay "$R3" --adaptive "$OUT/adaptive/pchip/$(basename "$R3")" \
      --genuine $(sel genuine human 1) --out "$OUT/fig_adaptive.pdf"

log "12a. baseline without ML: interval rule (median interval between motion frames)"
"$PY" "$ML/interval_rule.py" --genuine $(sel genuine) \
      --set test $(sel test) --set touchpad $(sel genuine_other_device touchpad) \
      --set L1 $(sel attack L1) --set L2 $(sel attack L2) --set L3 $(sel attack L3) \
      --set replay $(sel attack replay) --set remote $(sel attack remote) \
      --set adaptive_lin "$OUT"/adaptive/lin/*_r_* --set adaptive_pchip "$OUT"/adaptive/pchip/*_r_* \
      --set adaptive_jit "$OUT"/adaptive/jit/*_r_* --out "$OUT/interval_rule.txt"

log "12b. sensitivity: AUC within each fold (same model) and attacks scored by the frozen model"
"$PY" "$ML/sensitivity.py" --human "$OUT/features/genuine.csv" --attacks "$OUT/features/attacks.csv" \
      --extra lin="$OUT/adaptive/lin_features.csv" pchip="$OUT/adaptive/pchip_features.csv" jit="$OUT/adaptive/jit_features.csv" \
      --out "$OUT/sensitivity.txt"
: > "$OUT/final_model/attack_scores.txt"
for d in $(sel attack L1,L2,L3,remote) "$OUT"/adaptive/lin/*_r_* "$OUT"/adaptive/pchip/*_r_* "$OUT"/adaptive/jit/*_r_*; do
  v=$(basename "$(dirname "$d")"); case "$v" in lin|pchip|jit) ;; *) v=recorded;; esac
  printf '%s %s ' "$v" "$(basename "$d")" >> "$OUT/final_model/attack_scores.txt"
  "$SCORE" -m "$OUT/final_model/if_model.txt" -t "$THRF" "$d" | grep -E 'score|verdict' | tr -s ' \n' ' ' >> "$OUT/final_model/attack_scores.txt"
  echo >> "$OUT/final_model/attack_scores.txt"
done
awk '{ split($2,a,"_"); g=($1=="recorded") ? ((a[2]=="a") ? a[3] : "remote") : "adaptive_" $1;
       n[g]++; if ($0 ~ /FLAG/) f[g]++ }
     END { for (g in n) printf "  %-16s frozen model flagged %d/%d\n", g, f[g]+0, n[g] }' \
    "$OUT/final_model/attack_scores.txt" | sort | tee -a "$OUT/sensitivity.txt"

log "12. summary"
{
  echo "# Summary ($(date -u +%Y-%m-%dT%H:%MZ))"
  echo; echo "## C scorer vs scikit-learn"; cat "$OUT/c_check/c_vs_sklearn.txt"
  echo; echo "## RQ1 genuine (LOPO)"; grep -E '"participants"|"flagged_sessions"|"session_fpr_wilson95"|"mean_window_exceed"' -A2 "$OUT/normal/summary.json" | grep -v '^--'
  echo; echo "## RQ1 round-1 model on round-3 students"; echo "threshold $THR1; flagged $(grep -c FLAG "$OUT/round1_model/round3_scores.txt") of $(wc -l < "$OUT/round1_model/round3_scores.txt")"
  echo; echo "## Independent test (model on all genuine users)"; cat "$OUT/final_model/SHA256SUMS"; echo "threshold $THRF; flagged $(grep -c FLAG "$OUT/final_model/test_scores.txt") of $(wc -l < "$OUT/final_model/test_scores.txt")"
  echo; echo "## RQ2/RQ3 attacks"; grep -E 'threshold|  (L[123]|remote|replay|all)' "$OUT/attacks.txt"
  for f in ablation_timing ablation_timing_steps touchpad test_group adaptive_lin adaptive_pchip adaptive_jit adaptive_pchip_no_rhythm; do
    echo; echo "## $f"; grep -E '^[a-z]+: threshold|  (L[123]|remote|touchpad|test)' "$OUT/$f.txt" || true
  done
  echo; echo "## Remote by order"; cat "$OUT/order.txt"
  echo; echo "## Interval rule (no ML)"; cat "$OUT/interval_rule.txt"
  echo; echo "## Sensitivity"; cat "$OUT/sensitivity.txt"
} > "$OUT/summary.md"
echo "done: $OUT/summary.md, $OUT/fig_sessions.pdf, $OUT/fig_adaptive.pdf"
