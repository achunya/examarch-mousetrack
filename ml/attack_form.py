#!/usr/bin/env python3
"""Scripted mouse attacks on a COPY of the study Google Form (evaluation data only).

Lab tool for the ExamArch detector: it drives a virtual mouse (uinput) through the
same form, on the same laptop and screen, so attack sessions go through exactly the
same capture path as the 20 human sessions. It only knows the pixel targets in
form_layout.json; answers are random. Use it only on your own form copy.

Levels (BeCAPTCHA-style realism ladder):
  L1  straight lines, constant speed, fixed pauses, instant fixed clicks
  L2  straight lines, bell-shaped (minimum-jerk) speed, Fitts timing, random pauses
  L3  curved paths, overshoot + corrections, hand tremor, idle micro-moves,
      log-normal reading pauses and click timing

Motion is emitted like a real mouse sensor: the path is sampled every 1 ms and a
report is sent only when the accumulated movement reaches a whole count.

Usage (root is needed for /dev/uinput):
  # terminal 1: logger idle, waiting for "new" on the control FIFO
  sudo ./examarch-moused -o ~/Documents/diploma/attacks -i
  # terminal 2: open the form copy in Firefox (F11, page 1, top), then
  sudo python3 attack_form.py --level L1 --label a_L1_01 --seed 1
  # you have --delay seconds to switch to Firefox; do not touch mouse or keyboard

  # check targets without clicking (open page N yourself first):
  sudo python3 attack_form.py --check-page 1

  # offline: write pointer.csv in logger format instead of moving the cursor
  python3 attack_form.py --level L3 --simulate /tmp/sim_L3 --seed 1
"""
from __future__ import annotations
import argparse, json, math, os, random, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------- backends
class UinputBackend:
    def __init__(self):
        from evdev import UInput, ecodes as e
        self.e = e
        caps = {e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL],
                e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE]}
        self.ui = UInput(caps, name="examarch-attack-bot", version=0x1)

    def now(self):
        return time.perf_counter()

    def wait_until(self, t):
        while True:
            d = t - time.perf_counter()
            if d <= 0:
                return
            time.sleep(d - 0.0005 if d > 0.002 else 0)

    def rel(self, dx, dy):
        e = self.e
        if dx:
            self.ui.write(e.EV_REL, e.REL_X, int(dx))
        if dy:
            self.ui.write(e.EV_REL, e.REL_Y, int(dy))
        self.ui.syn()

    def button(self, down):
        self.ui.write(self.e.EV_KEY, self.e.BTN_LEFT, 1 if down else 0)
        self.ui.syn()

    def wheel(self, v):
        self.ui.write(self.e.EV_REL, self.e.REL_WHEEL, int(v))
        self.ui.syn()

    def close(self):
        self.ui.close()


class CsvBackend:
    """Virtual clock; writes pointer.csv exactly like examarch-moused."""
    def __init__(self, out_dir):
        os.makedirs(out_dir, exist_ok=True)
        self.f = open(os.path.join(out_dir, "pointer.csv"), "w")
        self.f.write("t_us,dev,kind,abs,dx,dy,x,y,wheel,hwheel,bdown,bup,dt_us\n")
        self.t = 0.0
        self.last = None

    def now(self):
        return self.t

    def wait_until(self, t):
        if t > self.t:
            self.t = t

    def _row(self, dx=0, dy=0, wh=0, bd=0, bu=0):
        tu = int(round(self.t * 1e6))
        dt = -1 if self.last is None else tu - self.last
        self.last = tu
        self.f.write(f"{tu},0,mouse_rel,0,{dx},{dy},,,{wh},0,{bd},{bu},{dt}\n")

    def rel(self, dx, dy):
        self._row(dx=int(dx), dy=int(dy))

    def button(self, down):
        self._row(bd=1 if down else 0, bu=0 if down else 1)

    def wheel(self, v):
        self._row(wh=int(v))

    def close(self):
        self.f.close()


# ---------------------------------------------------------------- helpers
def minjerk(u):
    return 10 * u**3 - 15 * u**4 + 6 * u**5


def lognorm(rng, median, sigma, lo, hi):
    return min(hi, max(lo, median * math.exp(rng.gauss(0, sigma))))


class Bot:
    def __init__(self, backend, layout, level, rng):
        self.b, self.L, self.level, self.rng = backend, layout, level, rng
        cal = layout["calibration"]
        self.k = 1.0 / (cal["scale"] * cal["logical_px_per_count"])   # counts per physical px
        self.notch = cal["notch_px"]
        self.W = layout["screen"]["width"]
        self.H = layout["screen"]["height"]
        self.x0, self.y0 = cal["start_corner"]
        self.x, self.y = self.x0, self.y0     # believed cursor position (physical px)
        self.sx = self.sy = 0                  # counts sent since the corner
        self.scroll = 0.0
        self.max_scroll = 0.0
        self.t = self.b.now()

    # ---- low level -------------------------------------------------
    def sleep(self, s):
        self.t = max(self.t, self.b.now()) + s
        self.b.wait_until(self.t)

    def _goto(self, x, y, t):
        # never plan movement past the screen edge: the compositor would clamp the
        # cursor there and the bot would lose track of where it really is
        x = min(max(x, 3.0), self.W - 4.0)
        y = min(max(y, 3.0), self.H - 4.0)
        cx = round((x - self.x0) * self.k)
        cy = round((y - self.y0) * self.k)
        dx, dy = cx - self.sx, cy - self.sy
        if dx or dy:
            self.b.wait_until(t)
            self.b.rel(dx, dy)
            self.sx, self.sy = cx, cy
        self.x, self.y = x, y

    def corner(self):
        """Push the cursor into the bottom-left corner so its position is known."""
        for _ in range(12):
            self.b.rel(-400, 400)
            self.sleep(0.002)
        self.sx = self.sy = 0
        self.x, self.y = self.x0, self.y0
        self.sleep(0.3)

    def trajectory(self, fn, duration, tremor=None):
        """fn(u) -> (x, y) for u in [0,1]; sampled every 1 ms like a mouse sensor."""
        n = max(2, int(duration * 1000))
        t0 = max(self.t, self.b.now())
        for i in range(1, n + 1):
            x, y = fn(i / n)
            if tremor:
                tx, ty = tremor(i / 1000.0)
                x, y = x + tx, y + ty
            self._goto(x, y, t0 + i / 1000.0)
        self.t = t0 + n / 1000.0

    # ---- movement by level -----------------------------------------
    def move(self, tx, ty):
        r = self.rng
        x0, y0 = self.x, self.y
        d = math.hypot(tx - x0, ty - y0)
        if d < 1:
            return
        if self.level == "L1":
            v = 700.0                                            # px/s, constant
            self.trajectory(lambda u: (x0 + (tx - x0) * u, y0 + (ty - y0) * u), d / v)
            return
        T = 0.15 + 0.11 * math.log2(d / 24.0 + 1) + r.gauss(0, 0.03)   # Fitts' law
        T = max(0.12, T)
        if self.level == "L2":
            self.trajectory(lambda u: (x0 + (tx - x0) * minjerk(u), y0 + (ty - y0) * minjerk(u)), T)
            return
        # L3: curved primary movement, optional overshoot, corrections, tremor
        ux, uy = (tx - x0) / d, (ty - y0) / d
        nx, ny = -uy, ux
        over = r.random() < 0.45 and d > 80
        k_end = 1 + (r.uniform(0.03, 0.09) if over else r.uniform(-0.06, 0.0))
        ex, ey = x0 + (tx - x0) * k_end + nx * r.gauss(0, 3), y0 + (ty - y0) * k_end + ny * r.gauss(0, 3)
        b1, b2 = r.gauss(0, 0.12) * d, r.gauss(0, 0.08) * d
        c1 = (x0 + (ex - x0) * 0.3 + nx * b1, y0 + (ey - y0) * 0.3 + ny * b1)
        c2 = (x0 + (ex - x0) * 0.7 + nx * b2, y0 + (ey - y0) * 0.7 + ny * b2)
        skew = r.uniform(0.8, 0.95)

        def bez(u):
            s = minjerk(u ** skew)
            a, bb, c, dd = (1 - s) ** 3, 3 * (1 - s) ** 2 * s, 3 * (1 - s) * s ** 2, s ** 3
            return (a * x0 + bb * c1[0] + c * c2[0] + dd * ex, a * y0 + bb * c1[1] + c * c2[1] + dd * ey)

        f, ph1, ph2, amp = r.uniform(8, 12), r.uniform(0, 6.3), r.uniform(0, 6.3), r.uniform(0.3, 0.8)
        trem = lambda t: (amp * math.sin(2 * math.pi * f * t + ph1), amp * math.sin(2 * math.pi * f * t + ph2))
        self.trajectory(bez, T * r.uniform(0.9, 1.1), trem)
        # corrective sub-movements towards the real target
        for _ in range(2):
            rd = math.hypot(tx - self.x, ty - self.y)
            if rd < 4:
                break
            self.sleep(r.uniform(0.04, 0.12))
            sx, sy = self.x, self.y
            gx = tx + max(-1.5, min(1.5, r.gauss(0, 1)))
            gy = ty + max(-1.5, min(1.5, r.gauss(0, 1)))
            self.trajectory(lambda u: (sx + (gx - sx) * minjerk(u), sy + (gy - sy) * minjerk(u)),
                            r.uniform(0.10, 0.22))

    def idle(self, seconds):
        """Wait; L3 adds occasional tiny hand drift."""
        if self.level != "L3":
            self.sleep(seconds)
            return
        end = self.t + seconds
        while self.t < end - 0.3:
            self.sleep(min(end - self.t, self.rng.uniform(0.3, 1.2)))
            if self.rng.random() < 0.4 and self.t < end - 0.3:
                sx, sy = self.x, self.y
                a = self.rng.uniform(0, 6.28)
                m = self.rng.uniform(1, 4)
                self.trajectory(lambda u: (sx + math.cos(a) * m * u, sy + math.sin(a) * m * u),
                                self.rng.uniform(0.08, 0.2))
        self.sleep(max(0, end - self.t))

    def click(self):
        r = self.rng
        if self.level == "L1":
            lat, hold = 0.0, 0.040
        elif self.level == "L2":
            lat, hold = r.uniform(0.06, 0.14), r.uniform(0.07, 0.12)
        else:
            lat, hold = lognorm(r, 0.12, 0.6, 0.03, 0.8), lognorm(r, 0.10, 0.22, 0.05, 0.25)
        self.sleep(lat)
        self.b.button(True)
        if self.level == "L3" and r.random() < 0.25:            # slight slip while pressed
            self.sleep(hold / 2)
            sx, sy = self.x, self.y
            self._goto(sx + r.choice([-1.2, 1.2]), sy + r.choice([-1.2, 0, 1.2]), self.b.now())
            self.sleep(hold / 2)
        else:
            self.sleep(hold)
        self.b.button(False)

    def think(self, kind="question"):
        r = self.rng
        if self.level == "L1":
            s = 0.6
        elif self.level == "L2":
            s = r.uniform(0.4, 1.2)
        else:
            s = {"question": lognorm(r, 1.6, 0.45, 0.5, 6),
                 "row": lognorm(r, 1.0, 0.4, 0.3, 4),
                 "page": lognorm(r, 2.5, 0.35, 1.0, 6)}[kind]
        self.idle(s)

    # ---- scrolling --------------------------------------------------
    def wheel(self, notches):
        """notches > 0 scrolls down."""
        r = self.rng
        for i in range(abs(notches)):
            self.b.wheel(-1 if notches > 0 else 1)
            if self.level == "L1":
                self.sleep(0.03)
            elif self.level == "L2":
                self.sleep(r.uniform(0.04, 0.08))
            else:
                self.sleep(r.uniform(0.06, 0.14) if (i + 1) % r.choice([2, 3]) else r.uniform(0.2, 0.45))
        self.sleep(0.7)                                       # let smooth scrolling finish

    def screen_y(self, y_doc):
        if self.max_scroll > 0 and y_doc - self.scroll > self.H - 140:
            if self.notch is None:
                sys.exit("notch_px is not calibrated yet (see form_layout.json)")
            want = min(self.max_scroll, max(0.0, y_doc - self.H / 2))
            if want >= self.max_scroll - self.notch:           # go to the bottom: the clamp makes it exact
                n = math.ceil((self.max_scroll - self.scroll) / self.notch) + 1
            else:
                n = max(1, round((want - self.scroll) / self.notch))
            self.wheel(n)
            self.scroll = min(self.max_scroll, self.scroll + n * self.notch)
        return y_doc - self.scroll

    def aim(self, x, y_doc, spread=2.0, limit=4.0):
        """Aim near the target; the offset is capped so the click stays inside it."""
        y = self.screen_y(y_doc)
        dx = dy = 0.0
        if self.level != "L1":
            dx, dy = self.rng.gauss(0, spread), self.rng.gauss(0, spread)
            r = math.hypot(dx, dy)
            if r > limit:
                dx, dy = dx * limit / r, dy * limit / r
        self.move(x + dx, y + dy)

    # ---- form ------------------------------------------------------
    def page(self, p, check=False):
        r = self.rng
        self.scroll, self.max_scroll = 0.0, float(p["max_scroll"])
        act = (lambda: self.sleep(0.6)) if check else self.click
        for it in p["items"]:
            t = it["type"]
            if t in ("checkbox_one", "button"):
                self.think("question" if t != "button" else "row")
                self.aim(*it["at"])
                act()
            elif t == "radio":
                self.think()
                ys = it["ys"] if check else [r.choice(it["ys"])]
                for y in ys:
                    self.aim(it["x"], y)
                    act()
            elif t == "checkboxes":
                self.think()
                ys = it["ys"] if check else sorted(r.sample(it["ys"], r.randint(1, 3)))
                for y in ys:
                    self.aim(it["x"], y)
                    act()
                    self.think("row")
            elif t == "grid":
                self.think()
                for y in it["rows"]:
                    cols = it["cols"] if check else [r.choice(it["cols"])]
                    for x in cols:
                        self.aim(x, y, spread=1.5, limit=3.0)
                        act()
                    self.think("row")
            elif t == "dropdown":
                self.think()
                self.aim(*it["open"])
                if check:
                    act()
                    continue
                act()
                self.sleep(0.5)
                k = r.randrange(it["choose_from"])
                self.move(it["item_x"] + r.gauss(0, 3), it["item_y0"] + k * it["item_dy"])
                self.click()
                self.sleep(0.4)
        if not check:
            self.sleep(1.5)                                    # next page loads


def ctl(path, cmd):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        os.write(fd, (cmd + "\n").encode())
        os.close(fd)
        return True
    except OSError as ex:
        print(f"warning: cannot write '{cmd}' to {path}: {ex}", file=sys.stderr)
        return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--level", choices=["L1", "L2", "L3"], default="L1")
    ap.add_argument("--label", default=None, help="session label sent to the logger, e.g. a_L1_01")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--layout", default=os.path.join(HERE, "form_layout.json"))
    ap.add_argument("--ctl", default="/run/examarch/ctl", help="logger control FIFO")
    ap.add_argument("--delay", type=float, default=5.0, help="seconds to switch to Firefox")
    ap.add_argument("--check-page", type=int, default=0, help="hover every target of page N, no clicks")
    ap.add_argument("--simulate", default=None, help="write pointer.csv to this dir instead of uinput")
    ap.add_argument("--notch", type=float, default=None, help="override calibration.notch_px")
    a = ap.parse_args()

    layout = json.load(open(a.layout))
    if a.notch is not None:
        layout["calibration"]["notch_px"] = a.notch
    rng = random.Random(a.seed)
    backend = CsvBackend(a.simulate) if a.simulate else UinputBackend()
    bot = Bot(backend, layout, "L2" if a.check_page else a.level, rng)

    if not a.simulate:
        print(f"switch to Firefox now, starting in {a.delay:.0f} s; do not touch the mouse")
        time.sleep(a.delay)
        bot.t = backend.now()
    bot.corner()

    try:
        if a.check_page:
            bot.page(layout["pages"][a.check_page - 1], check=True)
            return
        if a.label and not a.simulate:
            ctl(a.ctl, f"new {a.label}")
            bot.sleep(0.5)
        for p in layout["pages"]:
            bot.think("page")
            bot.page(p)
        bot.sleep(1.0)
        if a.label and not a.simulate:
            ctl(a.ctl, "stop")
    finally:
        backend.close()
    print("done")


if __name__ == "__main__":
    main()
