// SPDX-License-Identifier: MIT
// examarch-moused: passive pointer-only evdev logger for ExamArch.
//
// POINTER DEVICES ONLY. This daemon opens mouse, touchpad and absolute-pointer
// devices (EV_REL with REL_X/REL_Y, or EV_ABS pointers such as VM/KVM tablets)
// and reads only their motion, pointer-button and wheel events. It never opens
// keyboard devices and never records key codes or text. The research uses mouse
// dynamics; keystroke content is intentionally out of scope.
//
// One session = one directory:
//   meta.json      host, DMI, virtualization hints, clock info, counters
//   pointer.csv    one row per SYN_REPORT frame of a pointer device
//   events.jsonl   device add/remove, SYN_DROPPED, markers, heartbeats
//
// Timestamps are kernel event times on CLOCK_MONOTONIC (EVIOCSCLOCKID), in
// microseconds since session start, so NTP steps cannot bend them.
//
// Control FIFO (default /run/examarch/ctl), one command per line:
//   new <label>   close current session, start a new one named <label>
//   mark <text>   write a marker into events.jsonl
//   stop          close current session; record nothing until "new"
//
// Build with the provided Makefile. Run as root or as a user in group "input".

#define _GNU_SOURCE
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <getopt.h>
#include <linux/input.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/inotify.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/utsname.h>
#include <time.h>
#include <unistd.h>

#define VERSION "0.3.0"
#define MAX_DEVS 64
#define HEARTBEAT_S 10
#define FLUSH_MS 1000
#define FSYNC_S 5

#define BITS_PER_LONG (sizeof(long) * 8)
#define NLONGS(x) (((x) + BITS_PER_LONG - 1) / BITS_PER_LONG)
#define TEST_BIT(bit, arr) (((arr)[(bit) / BITS_PER_LONG] >> ((bit) % BITS_PER_LONG)) & 1UL)

enum kind { K_MOUSE_REL = 0, K_POINTER_ABS, K_TOUCHPAD, K_TOUCHSCREEN, K_TABLET_PEN };
static const char *kind_name[] = {"mouse_rel", "pointer_abs", "touchpad", "touchscreen", "tablet_pen"};

// Pointer-button bits in pointer.csv (bdown / bup columns)
#define B_LEFT   0x01
#define B_RIGHT  0x02
#define B_MIDDLE 0x04
#define B_SIDE   0x08
#define B_EXTRA  0x10
#define B_TOUCH  0x20

struct dev {
    int fd;
    int id;          // id inside the current session (re-assigned on "new")
    char node[64];   // eventN
    char name[128];
    enum kind kind;
    int is_abs;
    // per-frame accumulator
    int dirty;
    int dropping;    // set between SYN_DROPPED and next SYN_REPORT
    long rel_dx, rel_dy, rel_wheel, rel_hwheel;
    int have_abs_x, have_abs_y;
    int abs_x, abs_y;
    unsigned bdown, bup;  // buttons pressed / released within this frame
    int64_t last_us;      // last frame time emitted
};

static volatile sig_atomic_t g_stop = 0;
static void on_signal(int s) { (void)s; g_stop = 1; }

// ---- global state ----
static char g_outroot[512] = "/var/lib/examarch/sessions";
static char g_ctlpath[512] = "/run/examarch/ctl";
static int g_ctl_fd = -1;
static int g_inotify_fd = -1;
static int g_abs_log = 0;        // also log absolute X/Y for relative mice? no: abs only for abs devices
static int64_t g_t0 = 0;         // session start, monotonic ns

static struct dev g_devs[MAX_DEVS];
static int g_ndev = 0;
static int g_next_id = 0;

static FILE *g_csv = NULL;
static FILE *g_jsonl = NULL;
static char g_session_dir[700] = "";
static int g_recording = 0;
static int64_t g_last_fsync = 0;
static uint64_t g_n_frames = 0, g_n_drops = 0;

// ---- time helpers ----
static int64_t mono_ns(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + ts.tv_nsec;
}
static int64_t ev_us(const struct input_event *e) {
    // event time is CLOCK_MONOTONIC after EVIOCSCLOCKID
    return (int64_t)e->input_event_sec * 1000000LL + e->input_event_usec;
}
static void iso_utc(char *buf, size_t n) {
    time_t t = time(NULL);
    struct tm tm;
    gmtime_r(&t, &tm);
    strftime(buf, n, "%Y-%m-%dT%H:%M:%SZ", &tm);
}

// ---- small logging to stderr ----
static void logmsg(const char *fmt, ...) {
    va_list ap; va_start(ap, fmt);
    fprintf(stderr, "[moused] ");
    vfprintf(stderr, fmt, ap);
    fprintf(stderr, "\n");
    va_end(ap);
}

// ---- device classification (pointer-only) ----
// Returns 1 and fills *kind if this is a pointer device we want. Keyboards and
// anything without pointer motion are rejected outright.
static int classify_pointer(int fd, enum kind *kind, int *is_abs) {
    unsigned long evbit[NLONGS(EV_MAX)];
    unsigned long keybit[NLONGS(KEY_MAX)];
    unsigned long relbit[NLONGS(REL_MAX)];
    unsigned long absbit[NLONGS(ABS_MAX)];
    unsigned long propbit[NLONGS(INPUT_PROP_MAX)];
    memset(evbit, 0, sizeof evbit);
    memset(keybit, 0, sizeof keybit);
    memset(relbit, 0, sizeof relbit);
    memset(absbit, 0, sizeof absbit);
    memset(propbit, 0, sizeof propbit);

    if (ioctl(fd, EVIOCGBIT(0, sizeof evbit), evbit) < 0) return 0;
    if (TEST_BIT(EV_KEY, evbit))
        ioctl(fd, EVIOCGBIT(EV_KEY, sizeof keybit), keybit);
    if (TEST_BIT(EV_REL, evbit))
        ioctl(fd, EVIOCGBIT(EV_REL, sizeof relbit), relbit);
    if (TEST_BIT(EV_ABS, evbit))
        ioctl(fd, EVIOCGBIT(EV_ABS, sizeof absbit), absbit);
    ioctl(fd, EVIOCGPROP(sizeof propbit), propbit);

    int has_rel_xy = TEST_BIT(EV_REL, evbit) &&
                     TEST_BIT(REL_X, relbit) && TEST_BIT(REL_Y, relbit);
    int has_abs_xy = TEST_BIT(EV_ABS, evbit) &&
                     TEST_BIT(ABS_X, absbit) && TEST_BIT(ABS_Y, absbit);
    int has_btn_mouse  = TEST_BIT(EV_KEY, evbit) && TEST_BIT(BTN_MOUSE, keybit);
    int has_btn_touch  = TEST_BIT(EV_KEY, evbit) && TEST_BIT(BTN_TOUCH, keybit);
    int has_btn_tool_finger = TEST_BIT(EV_KEY, evbit) && TEST_BIT(BTN_TOOL_FINGER, keybit);
    int has_btn_pen    = TEST_BIT(EV_KEY, evbit) && TEST_BIT(BTN_TOOL_PEN, keybit);
    int prop_pointer   = TEST_BIT(INPUT_PROP_POINTER, propbit);
    int prop_direct    = TEST_BIT(INPUT_PROP_DIRECT, propbit);

    // A keyboard that happens to expose nothing pointer-like: reject.
    if (!has_rel_xy && !has_abs_xy) return 0;

    *is_abs = 0;
    if (has_rel_xy && has_btn_mouse) { *kind = K_MOUSE_REL; *is_abs = 0; return 1; }
    if (has_abs_xy) {
        *is_abs = 1;
        if (has_btn_pen) { *kind = K_TABLET_PEN; return 1; }
        if (has_btn_tool_finger && !prop_direct) { *kind = K_TOUCHPAD; return 1; }
        if (prop_direct || has_btn_touch) {
            // touchscreen (direct) vs absolute pointing device (VM/KVM tablet)
            *kind = prop_direct ? K_TOUCHSCREEN : K_POINTER_ABS;
            return 1;
        }
        if (prop_pointer) { *kind = K_POINTER_ABS; return 1; }
        *kind = K_POINTER_ABS; return 1;
    }
    if (has_rel_xy) { *kind = K_MOUSE_REL; return 1; }
    return 0;
}

static int already_open(const char *node) {
    for (int i = 0; i < g_ndev; i++)
        if (g_devs[i].fd >= 0 && strcmp(g_devs[i].node, node) == 0) return 1;
    return 0;
}

static void jlog(const char *type, const char *fmt, ...);
static void json_escape(const char *in, char *out, size_t outsz);

static int open_device(const char *node) {
    if (g_ndev >= MAX_DEVS) return -1;
    if (already_open(node)) return -1;
    char path[80];
    snprintf(path, sizeof path, "/dev/input/%s", node);
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) return -1;

    enum kind kind; int is_abs;
    if (!classify_pointer(fd, &kind, &is_abs)) { close(fd); return -1; }

    // Use monotonic timestamps so NTP steps don't distort inter-event gaps.
    int clk = CLOCK_MONOTONIC;
    ioctl(fd, EVIOCSCLOCKID, &clk);

    char name[128] = "";
    ioctl(fd, EVIOCGNAME(sizeof name - 1), name);

    struct dev *d = &g_devs[g_ndev++];
    memset(d, 0, sizeof *d);
    d->fd = fd;
    d->id = g_next_id++;
    d->kind = kind;
    d->is_abs = is_abs;
    d->last_us = -1;
    snprintf(d->node, sizeof d->node, "%s", node);
    snprintf(d->name, sizeof d->name, "%s", name);

    {
        char jn[256], jnm[400];
        json_escape(d->node, jn, sizeof jn);
        json_escape(d->name, jnm, sizeof jnm);
        jlog("device_add", "\"id\":%d,\"node\":%s,\"kind\":\"%s\",\"name\":%s",
             d->id, jn, kind_name[kind], jnm);
    }
    logmsg("added %s (%s) \"%s\"", node, kind_name[kind], name);
    return g_ndev - 1;
}

static void close_device_idx(int i, const char *why) {
    struct dev *d = &g_devs[i];
    if (d->fd < 0) return;
    jlog("device_remove", "\"id\":%d,\"node\":\"%s\",\"why\":\"%s\"", d->id, d->node, why);
    logmsg("removed %s (%s)", d->node, why);
    close(d->fd);
    d->fd = -1;
}

// ---- JSON string escaper ----
static void json_escape(const char *in, char *out, size_t outsz) {
    size_t o = 0;
    if (outsz == 0) return;
    out[o++] = '"';
    for (const unsigned char *p = (const unsigned char *)in; *p && o + 8 < outsz; p++) {
        unsigned char c = *p;
        switch (c) {
            case '"':  out[o++]='\\'; out[o++]='"'; break;
            case '\\': out[o++]='\\'; out[o++]='\\'; break;
            case '\n': out[o++]='\\'; out[o++]='n'; break;
            case '\r': out[o++]='\\'; out[o++]='r'; break;
            case '\t': out[o++]='\\'; out[o++]='t'; break;
            default:
                if (c < 0x20) { o += snprintf(out+o, outsz-o, "\\u%04x", c); }
                else out[o++] = c;
        }
    }
    out[o++] = '"';
    out[o] = '\0';
}

// ---- events.jsonl writer ----
// Writes: {"t_us":<rel>,"type":<type>,<fields>}
static void jlog(const char *type, const char *fmt, ...) {
    if (!g_recording || !g_jsonl) return;
    int64_t t = (mono_ns() - g_t0) / 1000;
    fprintf(g_jsonl, "{\"t_us\":%lld,\"type\":\"%s\"", (long long)t, type);
    if (fmt && *fmt) {
        fputc(',', g_jsonl);
        va_list ap; va_start(ap, fmt);
        vfprintf(g_jsonl, fmt, ap);
        va_end(ap);
    }
    fputs("}\n", g_jsonl);
}

// ---- session lifecycle ----
static void write_meta(const char *label) {
    char path[800];
    snprintf(path, sizeof path, "%s/meta.json", g_session_dir);
    FILE *f = fopen(path, "w");
    if (!f) { logmsg("meta.json: %s", strerror(errno)); return; }

    struct utsname un; memset(&un, 0, sizeof un); uname(&un);
    char host[256] = ""; gethostname(host, sizeof host - 1);
    char started[32]; iso_utc(started, sizeof started);

    char lbl[256], jh[600], jk[600];
    json_escape(label ? label : "", lbl, sizeof lbl);
    json_escape(host, jh, sizeof jh);
    json_escape(un.release, jk, sizeof jk);

    // Virtualization / DMI hints: best-effort reads; absence is fine.
    char vendor[128]="", product[128]="", virt[64]="";
    FILE *p;
    if ((p = fopen("/sys/class/dmi/id/sys_vendor","r"))) { if(fgets(vendor,sizeof vendor,p)){} fclose(p); }
    if ((p = fopen("/sys/class/dmi/id/product_name","r"))) { if(fgets(product,sizeof product,p)){} fclose(p); }
    vendor[strcspn(vendor,"\n")]=0; product[strcspn(product,"\n")]=0;
    // systemd-detect-virt is not guaranteed; leave virt empty if unavailable
    char jv[256], jp[256];
    json_escape(vendor, jv, sizeof jv);
    json_escape(product, jp, sizeof jp);

    fprintf(f,
        "{\n"
        "  \"schema\": \"examarch-pointer/1\",\n"
        "  \"daemon_version\": \"%s\",\n"
        "  \"label\": %s,\n"
        "  \"started_utc\": \"%s\",\n"
        "  \"hostname\": %s,\n"
        "  \"kernel\": %s,\n"
        "  \"dmi_vendor\": %s,\n"
        "  \"dmi_product\": %s,\n"
        "  \"clock\": \"CLOCK_MONOTONIC\",\n"
        "  \"time_unit\": \"us_since_session_start\",\n"
        "  \"pointer_csv_columns\": \"t_us,dev,kind,abs,dx,dy,x,y,wheel,hwheel,bdown,bup,dt_us\"\n"
        "}\n",
        VERSION, lbl, started, jh, jk, jv, jp);
    fclose(f);
    (void)virt;
}

static void session_close(void) {
    if (!g_recording) return;
    jlog("session_end", "\"frames\":%llu,\"syn_dropped\":%llu",
         (unsigned long long)g_n_frames, (unsigned long long)g_n_drops);
    if (g_csv)  { fflush(g_csv);  fsync(fileno(g_csv));  fclose(g_csv);  g_csv = NULL; }
    if (g_jsonl){ fflush(g_jsonl);fsync(fileno(g_jsonl));fclose(g_jsonl);g_jsonl = NULL; }
    logmsg("session closed: %llu frames, %llu drops (%s)",
           (unsigned long long)g_n_frames, (unsigned long long)g_n_drops, g_session_dir);
    g_recording = 0;
}

static int session_open(const char *label) {
    session_close();

    // dir name: <epoch>_<label>, label sanitized
    char safe[128]; size_t j = 0;
    for (const char *s = label ? label : "session"; *s && j < sizeof safe - 1; s++)
        safe[j++] = (isalnum((unsigned char)*s) || *s=='-' || *s=='_') ? *s : '_';
    safe[j] = 0;
    if (j == 0) { strcpy(safe, "session"); }

    time_t now = time(NULL);
    snprintf(g_session_dir, sizeof g_session_dir, "%s/%ld_%s", g_outroot, (long)now, safe);
    if (mkdir(g_session_dir, 0750) < 0 && errno != EEXIST) {
        logmsg("mkdir %s: %s", g_session_dir, strerror(errno));
        return -1;
    }

    char p1[800], p2[800];
    snprintf(p1, sizeof p1, "%s/pointer.csv", g_session_dir);
    snprintf(p2, sizeof p2, "%s/events.jsonl", g_session_dir);
    g_csv = fopen(p1, "w");
    g_jsonl = fopen(p2, "w");
    if (!g_csv || !g_jsonl) { logmsg("open outputs: %s", strerror(errno)); session_close(); return -1; }

    fprintf(g_csv, "t_us,dev,kind,abs,dx,dy,x,y,wheel,hwheel,bdown,bup,dt_us\n");

    g_t0 = mono_ns();
    g_recording = 1;
    g_n_frames = g_n_drops = 0;
    g_last_fsync = g_t0;

    write_meta(label);

    // re-id and announce currently open devices into the new session
    for (int i = 0; i < g_ndev; i++) {
        if (g_devs[i].fd < 0) continue;
        g_devs[i].id = g_next_id++;
        g_devs[i].last_us = -1;
        g_devs[i].dirty = 0;
        char jn[256], jnm[400];
        json_escape(g_devs[i].node, jn, sizeof jn);
        json_escape(g_devs[i].name, jnm, sizeof jnm);
        jlog("device_add", "\"id\":%d,\"node\":%s,\"kind\":\"%s\",\"name\":%s",
             g_devs[i].id, jn, kind_name[g_devs[i].kind], jnm);
    }
    jlog("session_start", "\"label\":\"%s\"", safe);
    logmsg("session open: %s", g_session_dir);
    return 0;
}

// ---- per-frame CSV emit ----
static void emit_frame(struct dev *d, int64_t t_us) {
    if (!g_recording || !g_csv) { d->dirty = 0; return; }
    int64_t dt = (d->last_us < 0) ? -1 : (t_us - d->last_us);
    d->last_us = t_us;

    // x,y printed only for absolute devices; empty for relative mice
    if (d->is_abs) {
        fprintf(g_csv, "%lld,%d,%s,1,%ld,%ld,%d,%d,%ld,%ld,%u,%u,%lld\n",
                (long long)t_us, d->id, kind_name[d->kind],
                d->rel_dx, d->rel_dy,
                d->have_abs_x ? d->abs_x : 0, d->have_abs_y ? d->abs_y : 0,
                d->rel_wheel, d->rel_hwheel, d->bdown, d->bup, (long long)dt);
    } else {
        fprintf(g_csv, "%lld,%d,%s,0,%ld,%ld,,,%ld,%ld,%u,%u,%lld\n",
                (long long)t_us, d->id, kind_name[d->kind],
                d->rel_dx, d->rel_dy,
                d->rel_wheel, d->rel_hwheel, d->bdown, d->bup, (long long)dt);
    }
    g_n_frames++;

    // reset frame accumulator (keep abs_x/abs_y as last-known)
    d->rel_dx = d->rel_dy = d->rel_wheel = d->rel_hwheel = 0;
    d->bdown = d->bup = 0;
    d->dirty = 0;
}

// map a pointer BTN_* code to a bit; returns 0 if not a pointer button we track
static unsigned btn_bit(int code) {
    switch (code) {
        case BTN_LEFT:    return B_LEFT;
        case BTN_RIGHT:   return B_RIGHT;
        case BTN_MIDDLE:  return B_MIDDLE;
        case BTN_SIDE:    return B_SIDE;
        case BTN_EXTRA:   return B_EXTRA;
        case BTN_TOUCH:   return B_TOUCH;
        default:          return 0;
    }
}

// ---- read all pending events from one device ----
static void drain_device(struct dev *d) {
    struct input_event ev[64];
    for (;;) {
        ssize_t n = read(d->fd, ev, sizeof ev);
        if (n <= 0) {
            if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) return;
            if (n < 0 && errno == ENODEV) {
                // device vanished; find index and close
                for (int i = 0; i < g_ndev; i++)
                    if (&g_devs[i] == d) { close_device_idx(i, "ENODEV"); break; }
                return;
            }
            return;
        }
        size_t cnt = n / sizeof(struct input_event);
        for (size_t k = 0; k < cnt; k++) {
            struct input_event *e = &ev[k];
            switch (e->type) {
                case EV_SYN:
                    if (e->code == SYN_DROPPED) {
                        d->dropping = 1;
                        g_n_drops++;
                        jlog("syn_dropped", "\"dev\":%d", d->id);
                    } else if (e->code == SYN_REPORT) {
                        if (d->dropping) { d->dropping = 0; d->dirty = 0; break; }
                        if (d->dirty) emit_frame(d, ev_us(e));
                    }
                    break;
                case EV_REL:
                    if (d->dropping) break;
                    if (e->code == REL_X) { d->rel_dx += e->value; d->dirty = 1; }
                    else if (e->code == REL_Y) { d->rel_dy += e->value; d->dirty = 1; }
                    else if (e->code == REL_WHEEL || e->code == REL_WHEEL_HI_RES) { d->rel_wheel += e->value; d->dirty = 1; }
                    else if (e->code == REL_HWHEEL || e->code == REL_HWHEEL_HI_RES) { d->rel_hwheel += e->value; d->dirty = 1; }
                    break;
                case EV_ABS:
                    if (d->dropping) break;
                    if (e->code == ABS_X)      { d->abs_x = e->value; d->have_abs_x = 1; d->dirty = 1; }
                    else if (e->code == ABS_Y) { d->abs_y = e->value; d->have_abs_y = 1; d->dirty = 1; }
                    break;
                case EV_KEY: {
                    if (d->dropping) break;
                    unsigned b = btn_bit(e->code);
                    if (!b) break;              // ignore any non-pointer key defensively
                    if (e->value == 1)      { d->bdown |= b; d->dirty = 1; }
                    else if (e->value == 0) { d->bup   |= b; d->dirty = 1; }
                    break;
                }
                default: break;                 // EV_MSC and others ignored
            }
        }
    }
}

// ---- control FIFO ----
static void open_ctl(void) {
    // ensure dir exists
    char dir[520]; snprintf(dir, sizeof dir, "%s", g_ctlpath);
    char *slash = strrchr(dir, '/');
    if (slash) { *slash = 0; mkdir(dir, 0755); }
    mkfifo(g_ctlpath, 0600);  // ignore EEXIST
    g_ctl_fd = open(g_ctlpath, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (g_ctl_fd < 0) logmsg("ctl fifo %s: %s", g_ctlpath, strerror(errno));
}

static void handle_ctl_line(char *line) {
    // strip trailing whitespace
    size_t L = strlen(line);
    while (L && (line[L-1]=='\n' || line[L-1]=='\r' || line[L-1]==' ')) line[--L]=0;
    if (L == 0) return;

    if (strncmp(line, "new", 3) == 0 && (line[3]==0 || line[3]==' ')) {
        const char *lbl = line[3] ? line + 4 : "session";
        while (*lbl == ' ') lbl++;
        session_open(lbl);
    } else if (strncmp(line, "mark", 4) == 0 && (line[4]==0 || line[4]==' ')) {
        const char *txt = line[4] ? line + 5 : "";
        while (*txt == ' ') txt++;
        char j[800]; json_escape(txt, j, sizeof j);
        jlog("mark", "\"text\":%s", j);
        logmsg("mark: %s", txt);
    } else if (strcmp(line, "stop") == 0) {
        session_close();
        logmsg("stopped (idle until 'new')");
    } else {
        logmsg("unknown ctl command: %s", line);
    }
}

static void drain_ctl(void) {
    static char buf[1024]; static size_t used = 0;
    if (g_ctl_fd < 0) { open_ctl(); return; }
    for (;;) {
        ssize_t n = read(g_ctl_fd, buf + used, sizeof buf - used - 1);
        if (n > 0) {
            used += n; buf[used] = 0;
            char *start = buf, *nl;
            while ((nl = strchr(start, '\n'))) {
                *nl = 0;
                handle_ctl_line(start);
                start = nl + 1;
            }
            size_t rem = strlen(start);
            memmove(buf, start, rem + 1);
            used = rem;
            if (used >= sizeof buf - 1) used = 0; // overlong line: drop
        } else if (n == 0) {
            // all writers closed; reopen to keep waiting for the next writer
            close(g_ctl_fd); g_ctl_fd = -1; open_ctl(); return;
        } else {
            if (errno == EAGAIN || errno == EWOULDBLOCK) return;
            close(g_ctl_fd); g_ctl_fd = -1; return;
        }
    }
}

// ---- device discovery ----
static void scan_devices(void) {
    DIR *dir = opendir("/dev/input");
    if (!dir) { logmsg("/dev/input: %s", strerror(errno)); return; }
    struct dirent *de;
    while ((de = readdir(dir))) {
        if (strncmp(de->d_name, "event", 5) != 0) continue;
        open_device(de->d_name);
    }
    closedir(dir);
}

static void setup_inotify(void) {
    g_inotify_fd = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
    if (g_inotify_fd < 0) { logmsg("inotify: %s", strerror(errno)); return; }
    if (inotify_add_watch(g_inotify_fd, "/dev/input", IN_CREATE | IN_DELETE) < 0)
        logmsg("inotify watch: %s", strerror(errno));
}

static void drain_inotify(void) {
    if (g_inotify_fd < 0) return;
    char buf[4096] __attribute__((aligned(__alignof__(struct inotify_event))));
    for (;;) {
        ssize_t n = read(g_inotify_fd, buf, sizeof buf);
        if (n <= 0) return;
        for (char *p = buf; p < buf + n; ) {
            struct inotify_event *ie = (struct inotify_event *)p;
            if (ie->len && strncmp(ie->name, "event", 5) == 0) {
                if (ie->mask & IN_CREATE) {
                    // udev may need a moment to set permissions; try, else next tick
                    open_device(ie->name);
                } else if (ie->mask & IN_DELETE) {
                    for (int i = 0; i < g_ndev; i++)
                        if (g_devs[i].fd >= 0 && strcmp(g_devs[i].node, ie->name) == 0)
                            close_device_idx(i, "unplugged");
                }
            }
            p += sizeof(struct inotify_event) + ie->len;
        }
    }
}

static void compact_devs(void) {
    int w = 0;
    for (int i = 0; i < g_ndev; i++)
        if (g_devs[i].fd >= 0) { if (w != i) g_devs[w] = g_devs[i]; w++; }
    g_ndev = w;
}

static void usage(const char *a0) {
    fprintf(stderr,
        "examarch-moused %s  (pointer-only evdev logger)\n"
        "usage: %s [options]\n"
        "  -o DIR    session root (default %s)\n"
        "  -c PATH   control FIFO (default %s)\n"
        "  -s LABEL  open a session named LABEL at startup\n"
        "  -i        start idle (no session until 'new' on the FIFO)\n"
        "  -h        this help\n",
        VERSION, a0, g_outroot, g_ctlpath);
}

int main(int argc, char **argv) {
    const char *start_label = NULL;
    int start_idle = 0;
    int opt;
    while ((opt = getopt(argc, argv, "o:c:s:ih")) != -1) {
        switch (opt) {
            case 'o': snprintf(g_outroot, sizeof g_outroot, "%s", optarg); break;
            case 'c': snprintf(g_ctlpath, sizeof g_ctlpath, "%s", optarg); break;
            case 's': start_label = optarg; break;
            case 'i': start_idle = 1; break;
            case 'h': usage(argv[0]); return 0;
            default:  usage(argv[0]); return 2;
        }
    }

    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
    signal(SIGPIPE, SIG_IGN);

    if (mkdir(g_outroot, 0750) < 0 && errno != EEXIST)
        logmsg("mkdir %s: %s (continuing)", g_outroot, strerror(errno));

    (void)g_abs_log;
    setup_inotify();
    open_ctl();
    scan_devices();

    if (!start_idle)
        session_open(start_label ? start_label : "session");

    int64_t last_hb = mono_ns();

    while (!g_stop) {
        struct pollfd pfd[MAX_DEVS + 2];
        int map[MAX_DEVS + 2];
        int nf = 0;
        for (int i = 0; i < g_ndev; i++) {
            if (g_devs[i].fd < 0) continue;
            pfd[nf].fd = g_devs[i].fd; pfd[nf].events = POLLIN; pfd[nf].revents = 0;
            map[nf] = i; nf++;
        }
        int ctl_slot = -1, ino_slot = -1;
        if (g_ctl_fd >= 0)     { pfd[nf].fd=g_ctl_fd;     pfd[nf].events=POLLIN; pfd[nf].revents=0; ctl_slot=nf; nf++; }
        if (g_inotify_fd >= 0) { pfd[nf].fd=g_inotify_fd; pfd[nf].events=POLLIN; pfd[nf].revents=0; ino_slot=nf; nf++; }

        int r = poll(pfd, nf, FLUSH_MS);
        if (r < 0) { if (errno == EINTR) continue; logmsg("poll: %s", strerror(errno)); break; }

        if (r > 0) {
            for (int s = 0; s < nf; s++) {
                if (!pfd[s].revents) continue;
                if (s == ctl_slot)      drain_ctl();
                else if (s == ino_slot) drain_inotify();
                else if (pfd[s].revents & (POLLERR|POLLHUP|POLLNVAL)) close_device_idx(map[s], "poll-hup");
                else                    drain_device(&g_devs[map[s]]);
            }
            compact_devs();
        }

        int64_t now = mono_ns();
        // periodic flush + heartbeat + fsync
        if (g_recording) {
            if (g_csv) fflush(g_csv);
            if (g_jsonl) fflush(g_jsonl);
            if (now - last_hb >= (int64_t)HEARTBEAT_S * 1000000000LL) {
                jlog("heartbeat", "\"devices\":%d,\"frames\":%llu",
                     g_ndev, (unsigned long long)g_n_frames);
                last_hb = now;
            }
            if (now - g_last_fsync >= (int64_t)FSYNC_S * 1000000000LL) {
                if (g_csv) fsync(fileno(g_csv));
                if (g_jsonl) fsync(fileno(g_jsonl));
                g_last_fsync = now;
            }
        }
    }

    logmsg("shutting down");
    session_close();
    for (int i = 0; i < g_ndev; i++) if (g_devs[i].fd >= 0) close(g_devs[i].fd);
    if (g_ctl_fd >= 0) close(g_ctl_fd);
    if (g_inotify_fd >= 0) close(g_inotify_fd);
    return 0;
}
