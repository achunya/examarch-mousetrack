# examarch-mousetrack

Pointer-only detection of automated and remote mouse input for the **ExamArch**
live-boot exam environment. Code for the paper
*Detecting Automated and Remote Mouse Input for Live-Boot Exam Environments: A Pilot Study*.

- A small C logger reads mouse and touchpad events from Linux **evdev**, below the
  compositor. It **never opens keyboards** and never records key codes or text.
- 32 features per 5-second window; a **one-class Isolation Forest** trained only on
  genuine users; a **conformal threshold** (α = 0.05) on the session score.
- Evaluation against scripted bots (3 realism levels), replay of human motion,
  an emulated **KVM-over-IP** remote operator, and an adaptive variant of it.
- The detector only flags a session for a teacher to review. It does not decide.

## Layout

```
src/        C: logger, feature extractor, on-device scorer (libc + libm only)
ml/         Python: analysis, attack tools, figures
scripts/    reproduce.sh: every number and figure of the paper from the raw data
tools/      Google Form builder, logger control script, C-vs-sklearn test helper
system/     systemd unit for the logger inside the live image
```

| File | What it does |
|---|---|
| `src/examarch-moused.c` | logger daemon: one folder per session with `pointer.csv`, `events.jsonl`, `meta.json` |
| `src/features.c`, `features.h` | the single feature implementation (32 features, 5 s windows, 2.5 s step) |
| `src/examarch-features.c` | session folders → feature CSV (one row per window) |
| `src/examarch-score.c`, `iforest.c` | scores a session with an exported model; matches scikit-learn |
| `ml/analyze_normal.py` | genuine users only: leave-one-participant-out, conformal threshold, `--export` model |
| `ml/evaluate_attacks.py` | attacks (and other groups such as touchpad or test users) vs. genuine users (IF, One-Class SVM, LOF), Wilson intervals, `--drop` ablation |
| `ml/export_iforest.py` | writes a fitted scikit-learn Isolation Forest for the C scorer |
| `ml/check_c_scorer.py` | checks that C and scikit-learn scores are equal |
| `ml/attack_form.py`, `form_layout.json` | scripted bot (L1–L3) that fills in a copy of the form through `uinput` |
| `ml/replay_session.py` | open-loop replay of a recorded session through `uinput` |
| `ml/remote_relay.py` | KVM-over-IP emulation: operator mouse → TCP (60 Hz) → `uinput` on the exam laptop |
| `ml/adaptive_remote.py` | offline adaptive attacker: re-emits relay sessions as a smooth 1 kHz signal |
| `ml/fix_corner_frame.py` | corrects the first frame of bot sessions recorded before the idle-frame fix (22 Nov 2026) |
| `ml/order_check.py` | remote sessions by order (practice vs. remote channel) |
| `ml/interval_rule.py` | baseline without ML: median interval between motion frames, same quantile rule for the threshold |
| `ml/sensitivity.py` | AUC computed within each fold with one model (sensitivity check of the pooled AUC) |
| `ml/plot_sessions.py`, `plot_adaptive.py` | the two result figures |
| `tools/create_google_form.gs` | builds the questionnaire that participants filled in with the mouse (the study used a Russian translation with the same items) |
| `tools/examctl` | starts and stops recordings of a running logger through its control FIFO |
| `tools/if_rowscore.c` | test helper for `check_c_scorer.py` (built with `make -C src if_rowscore`) |
| `system/examarch-moused.service` | systemd unit for the logger inside the live image |

## Build

```sh
make -C src            # examarch-moused, examarch-features, examarch-score
pip install -r ml/requirements.txt
```

## Reproduce the paper

The recordings are **not public**: participants consented to the study, not to the
release of their data. Reviewers can ask the author for access. With the dataset
(`examarch-pointer-dataset`, layout described in `docs/dataset_layout.md`):

```sh
./scripts/reproduce.sh /path/to/examarch-pointer-dataset results/
```

The script reads `manifest.csv` of the dataset and, in order:

1. builds the C tools;
2. extracts the 32 features for genuine, attack, touchpad and test sessions;
3. checks that the C scorer equals scikit-learn;
4. RQ1: leave-one-participant-out on the 47 genuine users, conformal threshold;
5. a model trained on the first 20 users, tested on 20 later students;
6. the final model on all genuine users (its checksums equal the model frozen on
   12 Dec 2026 before the test group was recorded), scored on the 8 test users;
7. RQ2/RQ3: bots, replay and remote sessions with Isolation Forest, One-Class SVM and LOF;
8. ablation without timing (and without timing and step) features;
9. touchpad users and the test group scored like attacks;
10. the adaptive remote attacker (linear, PCHIP, PCHIP with jitter, PCHIP without click/rhythm features);
11. remote sessions by order (practice vs. remote channel);
12. the interval rule without ML, and the sensitivity checks (AUC within each fold;
    bots and remote sessions scored by the final model);
13. both figures of the paper and `results/summary.md`.

All steps use fixed seeds; the run takes about 5 minutes on a laptop. Compare
`results/summary.md` with `docs/expected_summary.md`; two independent runs give
byte-identical output files (only the date line of `summary.md` differs).

## Record your own sessions

```sh
sudo ./src/examarch-moused -o ~/dataset/sessions -s p01     # Ctrl+C to stop
./src/examarch-features ~/dataset/sessions/* > features.csv
python3 ml/analyze_normal.py --features features.csv --out normal --export
./src/examarch-score -m normal/if_model.txt -t $(cat normal/threshold.txt) ~/dataset/sessions/<session>
```

The output folder must exist. In the live image the logger runs as a root service
(`system/examarch-moused.service`) and is controlled with `tools/examctl new|stop`.

## Attack tools: responsible use

`attack_form.py`, `replay_session.py` and `remote_relay.py` inject input through a
virtual mouse. They are research tools for testing a detector on **your own machine and
your own form**. Do not use them on real exams or on systems you do not own.

## Notes and limits

- The model is specific to the pointing device it was trained on: genuine touchpad
  users are flagged by a mouse-trained model.
- Detection of the emulated remote channel relies mostly on its 60 Hz packets; when
  they are hidden (adaptive attacker), most remote sessions pass.
- Replay of recorded human motion is not detected by a one-class kinematic model.

## License

MIT, see `LICENSE`. AI assistance (Claude, Anthropic) was used for parts of the code
and documentation; all of it was reviewed by the author.
