#!/usr/bin/env python3
"""Remove the bot's corner push from the first frame of attack sessions.

examarch-moused <= 0.3.0 kept accumulating motion while idle (waiting for "new")
and wrote the sum into the first frame of the next session. For attack sessions
that sum is attack_form.py's push into the corner (12 x (-400, +400)), which
happened before recording was meant to start.

    python3 fix_corner_frame.py ~/Documents/diploma/attacks/*_a_*

The original file is kept as pointer.raw.csv; running the script twice is safe.
"""
import csv, os, sys

PUSH_X, PUSH_Y = -4800, 4800

for d in sys.argv[1:]:
    raw = os.path.join(d, "pointer.raw.csv")
    cur = os.path.join(d, "pointer.csv")
    if os.path.exists(raw):
        print(f"{d}: already fixed, skipped")
        continue
    rows = list(csv.reader(open(cur)))
    head, data = rows[0], rows[1:]
    ix, iy = head.index("dx"), head.index("dy")
    first = next((r for r in data if r[ix] != "0" or r[iy] != "0"), None)
    if first is None or abs(int(first[ix])) < 1000:
        print(f"{d}: no corner push in the first frame, left as is")
        continue
    os.rename(cur, raw)
    first[ix] = str(int(first[ix]) - PUSH_X)
    first[iy] = str(int(first[iy]) - PUSH_Y)
    with open(cur, "w", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows([head] + data)
    print(f"{d}: first frame -> ({first[ix]}, {first[iy]})")
