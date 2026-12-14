# Dataset layout expected by `scripts/reproduce.sh`

The recordings of the paper are not public (participants consented to the study, not
to the release of their data). This file describes the layout, so that the code can be
run on your own recordings made with `src/examarch-moused`.

```
examarch-pointer-dataset/
  manifest.csv        one row per session (see below)
  genuine/            genuine users, mouse          (role = genuine)
  test/               independent test users        (role = test)
  touchpad/           genuine users, touchpad       (role = genuine_other_device, group = touchpad)
  attacks/            bots, replay, remote          (role = attack)
  excluded/           false starts                  (role = excluded, never used)
```

## manifest.csv

| Column | Meaning |
|---|---|
| `folder` | session folder relative to the dataset root, e.g. `genuine/1794807058_p01` |
| `label` | session label: `p01`, `tch01`, `a_L1_01`, `rp_p04`, `r_01`, ... |
| `role` | `genuine`, `test`, `genuine_other_device`, `attack`, `excluded` |
| `group` | `human`, `touchpad`, `L1`, `L2`, `L3`, `replay`, `remote` |
| `round` | recording round of genuine and test users (round 1 trains the round-1 model) |
| `recorded_utc` | start time of the session |
| `input_device` | mouse, touchpad, or how a remote session was produced |
| `operator_pc` | remote sessions: computer of the operator |
| `order` | remote sessions: before / after the operator's own genuine session, or author |
| `source` | replay sessions: the session that was replayed |
| `note` | free text |

Labels decide the attack level in `ml/evaluate_attacks.py`: `a_L1_..`, `a_L2_..`,
`a_L3_..` (bots), `rp_..` (replay), `r_..` (remote), `tch..` (touchpad), `p..` (test).

## One session folder

```
<unix_time>_<label>/
  pointer.csv     one line per input frame (one SYN_REPORT)
  events.jsonl    session start/stop and device add/remove events
  meta.json       label, start time (UTC), kernel, hardware vendor/model, schema
```

`pointer.csv` columns:

| Column | Meaning |
|---|---|
| `t_us` | time in microseconds (monotonic clock) |
| `dev` | device number within the session |
| `kind` | `mouse_rel`, `touchpad`, ... |
| `abs` | 1 if the device reports absolute positions |
| `dx`, `dy` | relative motion in counts (relative devices) |
| `x`, `y` | absolute position (absolute devices) |
| `wheel`, `hwheel` | wheel steps |
| `bdown`, `bup` | bit masks of buttons pressed / released in this frame |
| `dt_us` | time since the previous frame, −1 for the first |

Only the device with the most frames in a session is used for features.
Touchpads report finger contacts as button bit 32; tap-to-click is produced by
libinput above the kernel and does not appear in the data.
