#!/usr/bin/env python3
"""Replay attack: play back a recorded human session through a virtual mouse.

Open-loop replay of a genuine participant's pointer.csv (busiest device) with the
original timing, through uinput, so it goes through the same capture path as every
other session. The screen content does not matter (the logger records the device's
raw motion), so replay over a blank full-screen page, NOT over the form: the
recorded clicks would land on random links.

Lab use only, on your own recordings. Root is needed for /dev/uinput.

  # terminal 1: logger idle
  sudo ./examarch-moused -o ~/Documents/diploma/attacks -i
  # terminal 2: Firefox on about:blank in F11, then
  sudo /usr/bin/python3 replay_session.py --src ~/Documents/diploma/dataset/sessions/<dir>_p04 --label rp_p04

  # offline check: write the replayed stream to a CSV instead of uinput
  python3 replay_session.py --src <dir> --simulate /tmp/rp_check
"""
from __future__ import annotations
import argparse, csv, os, sys, time
from collections import Counter

BTN = [(1, "BTN_LEFT"), (2, "BTN_RIGHT"), (4, "BTN_MIDDLE")]


def load(src):
    rows = list(csv.DictReader(open(os.path.join(src, "pointer.csv"))))
    dev = Counter(r["dev"] for r in rows).most_common(1)[0][0]      # the participant's mouse
    out = []
    for r in rows:
        if r["dev"] != dev:
            continue
        out.append((int(r["t_us"]), int(r["dx"]), int(r["dy"]), int(r["wheel"]),
                    int(r["bdown"]), int(r["bup"])))
    return out


def ctl(path, cmd):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        os.write(fd, (cmd + "\n").encode())
        os.close(fd)
    except OSError as ex:
        print(f"warning: cannot send '{cmd}' to {path}: {ex}", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", required=True, help="genuine session directory")
    ap.add_argument("--label", default=None, help="session label for the logger, e.g. rp_p04")
    ap.add_argument("--ctl", default="/run/examarch/ctl")
    ap.add_argument("--delay", type=float, default=5.0)
    ap.add_argument("--simulate", default=None, help="write pointer.csv here instead of uinput")
    a = ap.parse_args()

    frames = load(a.src)
    t0 = frames[0][0]
    print(f"{len(frames)} frames, {(frames[-1][0] - t0) / 1e6:.0f} s")

    if a.simulate:
        os.makedirs(a.simulate, exist_ok=True)
        with open(os.path.join(a.simulate, "pointer.csv"), "w") as f:
            f.write("t_us,dev,kind,abs,dx,dy,x,y,wheel,hwheel,bdown,bup,dt_us\n")
            last = None
            for t, dx, dy, wh, bd, bu in frames:
                tu = t - t0
                f.write(f"{tu},0,mouse_rel,0,{dx},{dy},,,{wh},0,{bd},{bu},{-1 if last is None else tu - last}\n")
                last = tu
        print("written", a.simulate)
        return

    from evdev import UInput, ecodes as e
    caps = {e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL],
            e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE]}
    ui = UInput(caps, name="examarch-replay", version=0x1)
    print(f"switch to the blank page now; starting in {a.delay:.0f} s; do not touch the mouse")
    time.sleep(a.delay)
    if a.label:
        ctl(a.ctl, f"new {a.label}")
        time.sleep(0.5)
    start = time.perf_counter()
    try:
        for t, dx, dy, wh, bd, bu in frames:
            due = start + (t - t0) / 1e6
            while True:                                   # sleep, then spin for the last bit
                d = due - time.perf_counter()
                if d <= 0:
                    break
                time.sleep(d - 0.0005 if d > 0.002 else 0)
            if dx:
                ui.write(e.EV_REL, e.REL_X, dx)
            if dy:
                ui.write(e.EV_REL, e.REL_Y, dy)
            if wh:
                ui.write(e.EV_REL, e.REL_WHEEL, 1 if wh > 0 else -1)   # logger summed wheel + hi-res
            for bit, name in BTN:
                if bd & bit:
                    ui.write(e.EV_KEY, getattr(e, name), 1)
                if bu & bit:
                    ui.write(e.EV_KEY, getattr(e, name), 0)
            ui.syn()
    finally:
        for bit, name in BTN:
            ui.write(e.EV_KEY, getattr(e, name), 0)
        ui.syn()
        time.sleep(0.5)
        if a.label:
            ctl(a.ctl, "stop")
        ui.close()
    print("done")


if __name__ == "__main__":
    main()
