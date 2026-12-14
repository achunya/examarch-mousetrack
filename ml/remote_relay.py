#!/usr/bin/env python3
"""Network mouse relay: emulates a KVM-over-IP remote operator (lab use only).

A human operator at another PC moves a mouse; its motion is sent over TCP to the
exam laptop and replayed there through a virtual USB-like mouse (uinput), so it
reaches /dev/input exactly like a KVM-over-IP gadget would. The operator watches
the laptop screen over a video call. Mouse only; both machines are yours.

Exam laptop (receiver, root for /dev/uinput):
  sudo /usr/bin/python3 remote_relay.py recv [--port 5577]

Operator PC (sender, root to read and grab the mouse):
  sudo python3 remote_relay.py send --to <laptop IP> --label r_01 [--name Compx] [--rate 60]
  Enter: start recording (sends "new r_01" to the laptop's logger)
  Enter again: stop recording.  Ctrl+C: release the mouse and quit.

--rate 60 sends accumulated motion about 60 times per second, like remote
desktop / KVM clients; --rate 0 forwards every mouse report as it comes.

Wire format (one line each): "m dx dy wheel", "b code value", "n label", "s".
"""
from __future__ import annotations
import argparse, os, select, socket, sys, time


# ------------------------------------------------------------------ receiver
def ctl(path, cmd):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        os.write(fd, (cmd + "\n").encode())
        os.close(fd)
        print(f"logger <- {cmd}")
    except OSError as ex:
        print(f"warning: cannot send '{cmd}' to {path}: {ex}", file=sys.stderr)


class UinputOut:
    def __init__(self):
        from evdev import UInput, ecodes as e
        self.e = e
        caps = {e.EV_REL: [e.REL_X, e.REL_Y, e.REL_WHEEL],
                e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE]}
        self.ui = UInput(caps, name="examarch-remote-relay", version=0x1)

    def move(self, dx, dy, wheel):
        e = self.e
        if dx:
            self.ui.write(e.EV_REL, e.REL_X, dx)
        if dy:
            self.ui.write(e.EV_REL, e.REL_Y, dy)
        if wheel:
            self.ui.write(e.EV_REL, e.REL_WHEEL, wheel)
        self.ui.syn()

    def button(self, code, value):
        self.ui.write(self.e.EV_KEY, code, value)
        self.ui.syn()

    def release_all(self):
        for c in (self.e.BTN_LEFT, self.e.BTN_RIGHT, self.e.BTN_MIDDLE):
            self.button(c, 0)

    def close(self):
        self.ui.close()


def handle_line(line, out, ctl_path, state):
    parts = line.split()
    if not parts:
        return
    if parts[0] == "m" and len(parts) == 4:
        out.move(int(parts[1]), int(parts[2]), int(parts[3]))
    elif parts[0] == "b" and len(parts) == 3:
        out.button(int(parts[1]), int(parts[2]))
    elif parts[0] == "n" and len(parts) == 2:
        ctl(ctl_path, f"new {parts[1]}"); state["rec"] = True
    elif parts[0] == "s":
        ctl(ctl_path, "stop"); state["rec"] = False


def recv(a, out=None):
    out = out or UinputOut()
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((a.bind, a.port))
    srv.listen(1)
    print(f"waiting for the operator on port {a.port} (Ctrl+C to quit)")
    try:
        while True:
            conn, addr = srv.accept()
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            print(f"operator connected from {addr[0]}")
            state, buf = {"rec": False}, b""
            while True:
                data = conn.recv(65536)
                if not data:
                    break
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    handle_line(line.decode(errors="replace"), out, a.ctl, state)
            out.release_all()
            if state["rec"]:
                ctl(a.ctl, "stop")
            conn.close()
            print("operator disconnected")
            if a.once:
                break
    except KeyboardInterrupt:
        pass
    finally:
        srv.close()
        out.close()


# ------------------------------------------------------------------ sender
def find_mouse(name, wait=15.0):
    """Pick the device that actually sends motion: wireless dongles expose several
    nodes with the same name, and only one of them carries REL_X/REL_Y."""
    from evdev import InputDevice, list_devices, ecodes as e
    cands = []
    for path in sorted(list_devices()):
        d = InputDevice(path)
        if name.lower() in d.name.lower() and e.REL_X in d.capabilities().get(e.EV_REL, []):
            cands.append(d)
        else:
            d.close()
    if not cands:
        sys.exit(f"no mouse whose name contains '{name}' (try --name)")
    print(f"move the mouse now ({len(cands)} candidate devices)...")
    end = time.monotonic() + wait
    while time.monotonic() < end:
        r, _, _ = select.select(cands, [], [], 0.5)
        for d in r:
            if any(ev.type == e.EV_REL for ev in d.read()):
                for o in cands:
                    if o is not d:
                        o.close()
                print(f"using {d.path} ({d.name})")
                return d
    sys.exit("no motion seen; move the mouse while the script starts")


def send(a):
    from evdev import ecodes as e
    dev = find_mouse(a.name)
    sock = socket.create_connection((a.to, a.port), timeout=5)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    sock.settimeout(None)
    dev.grab()                                   # this PC's cursor stays still
    print(f"relaying '{dev.name}' to {a.to}:{a.port} at "
          f"{'every report' if a.rate == 0 else f'{a.rate:g} Hz'}")
    print("Enter = start recording, Enter again = stop, Ctrl+C = quit")
    period = 0 if a.rate == 0 else 1.0 / a.rate
    acc = [0, 0, 0]
    last = time.monotonic()
    recording = False
    buttons = {e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE}

    def flush():
        nonlocal last
        if acc[0] or acc[1] or acc[2]:
            sock.sendall(f"m {acc[0]} {acc[1]} {acc[2]}\n".encode())
            acc[0] = acc[1] = acc[2] = 0
        last = time.monotonic()

    try:
        while True:
            timeout = None if period == 0 else max(0.0, period - (time.monotonic() - last))
            r, _, _ = select.select([dev.fd, sys.stdin], [], [], timeout)
            if sys.stdin in r:
                sys.stdin.readline()
                flush()
                recording = not recording
                sock.sendall((f"n {a.label}\n" if recording else "s\n").encode())
                print("RECORDING" if recording else "stopped")
            if dev.fd in r:
                for ev in dev.read():
                    if ev.type == e.EV_REL:
                        if ev.code == e.REL_X:
                            acc[0] += ev.value
                        elif ev.code == e.REL_Y:
                            acc[1] += ev.value
                        elif ev.code == e.REL_WHEEL:
                            acc[2] += ev.value
                    elif ev.type == e.EV_KEY and ev.code in buttons and ev.value in (0, 1):
                        flush()                  # keep order: motion before the click
                        sock.sendall(f"b {ev.code} {ev.value}\n".encode())
                    elif ev.type == e.EV_SYN and ev.code == e.SYN_REPORT and period == 0:
                        flush()
            if period and time.monotonic() - last >= period:
                flush()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            if recording:
                sock.sendall(b"s\n")
        except OSError:
            pass
        dev.ungrab()
        sock.close()
        print("mouse released")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="mode", required=True)
    r = sub.add_parser("recv")
    r.add_argument("--port", type=int, default=5577)
    r.add_argument("--bind", default="0.0.0.0")
    r.add_argument("--ctl", default="/run/examarch/ctl", help="logger control FIFO")
    r.add_argument("--once", action="store_true", help="exit after one operator session")
    s = sub.add_parser("send")
    s.add_argument("--to", required=True, help="exam laptop IP")
    s.add_argument("--port", type=int, default=5577)
    s.add_argument("--label", required=True, help="session label, e.g. r_01")
    s.add_argument("--name", default="Compx", help="part of the operator mouse name")
    s.add_argument("--rate", type=float, default=60.0, help="packets per second; 0 = every report")
    a = ap.parse_args()
    recv(a) if a.mode == "recv" else send(a)


if __name__ == "__main__":
    main()
