// SPDX-License-Identifier: MIT
// ExamArch pointer feature extraction, v2 (see features.h).
//
// v2 (2026-11-21), revised on normal data only, before any attack data:
//  * kinematics are computed on each stroke resampled to a 10 ms grid, not per
//    event (per-event speed is quantized at 1000 Hz polling: 1 count / 1-2 ms);
//  * stroke-level features: velocity profile, sub-movements, overshoot;
//  * click features: duration, latency after the last movement, stillness;
//  * timing features use stroke-internal inter-event gaps only;
//  * undefined features (no clicks, no strokes) are NAN; the trainer and the
//    scorer impute them with medians of the training data.
#define _GNU_SOURCE
#include "features.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

const char *const FE_NAMES[FE_NDIM] = {
    // --- kinematics (strokes resampled to 10 ms) ---
    "speed_mean",          // counts/s
    "speed_std",
    "speed_median",
    "speed_p95",
    "accel_rms_rel",       // rms(acceleration) / mean speed   [1/s]
    "jerk_rms_rel",        // rms(jerk) / mean speed           [1/s^2], log10
    "peak_to_mean",        // per stroke vmax/vmean: ~1 constant speed, ~1.9 bell profile
    "time_to_peak",        // per stroke time of vmax / duration
    "submovements",        // per stroke speed peaks (corrections)
    // --- geometry ---
    "straightness",        // per stroke chord / path
    "straight_frac",       // strokes with straightness > 0.98
    "turn_mean",           // mean |heading change| per 10 ms step, rad
    "turn_std",
    "curvature_mean",      // |heading change| / step length
    "overshoot_frac",      // strokes that pass the end point and come back
    "dir_entropy",         // 8-bin movement direction entropy, bits
    // --- event stream timing (inside strokes) ---
    "event_rate_hz",       // frames per second while moving
    "dt_cv",               // std/mean of inter-event gap
    "dt_entropy",          // entropy of log-binned gaps, bits
    "frac_dt_burst",       // gaps < 0.5 ms (several frames at once: batching/injection)
    "dt_regular_frac",     // gaps within +-5% of the median gap (metronome)
    // --- per-event steps ---
    "step_max_rel",        // log1p(max step / median step)
    "jump_frac",           // steps > 8x median and > 10 counts
    "axis_frac",           // steps along exactly one axis
    // --- rhythm and clicks ---
    "pause_frac",          // window time outside strokes
    "stroke_rate",         // strokes per second
    "click_rate",          // left clicks per second
    "click_dur_ms",        // median press->release
    "click_dur_cv",
    "click_latency_ms",    // median last-movement -> press
    "click_still_frac",    // clicks with no movement while pressed
    "click_nomove_frac",   // clicks with no movement in the 300 ms before
};

#define STROKE_GAP_US 100000   // >100 ms without motion ends a stroke
#define GRID_US 10000          // 10 ms resampling grid
#define MIN_STROKE_FRAMES 5

void fe_cfg_default(struct fe_cfg *c) {
    c->window_s = 5.0;
    c->step_s = 2.5;
    c->min_move_px = 0.5;      // a frame "moves" if its step >= this
    c->large_step_px = 100.0;  // (kept for API compatibility)
    c->min_frames = 8;         // motion frames needed for a usable window
}

// ---- small numeric helpers ----
typedef struct { double *v; int n, cap; } vec;
static void vpush(vec *a, double x) {
    if (a->n >= a->cap) { a->cap = a->cap ? a->cap * 2 : 256; a->v = realloc(a->v, sizeof(double) * a->cap); }
    a->v[a->n++] = x;
}
static int cmpd(const void *a, const void *b) { double x = *(const double *)a, y = *(const double *)b; return (x > y) - (x < y); }
static double vmean(const vec *a) { if (!a->n) return NAN; double s = 0; for (int i = 0; i < a->n; i++) s += a->v[i]; return s / a->n; }
static double vstd(const vec *a) {
    if (a->n < 2) return NAN;
    double m = vmean(a), s = 0;
    for (int i = 0; i < a->n; i++) s += (a->v[i] - m) * (a->v[i] - m);
    return sqrt(s / a->n);
}
static double vrms(const vec *a) { if (!a->n) return NAN; double s = 0; for (int i = 0; i < a->n; i++) s += a->v[i] * a->v[i]; return sqrt(s / a->n); }
static double vquant(const vec *a, double q) {
    if (!a->n) return NAN;
    double *s = malloc(sizeof(double) * a->n); memcpy(s, a->v, sizeof(double) * a->n);
    qsort(s, a->n, sizeof(double), cmpd);
    double pos = q * (a->n - 1); int i = (int)floor(pos); double f = pos - i;
    double r = (i + 1 < a->n) ? s[i] * (1 - f) + s[i + 1] * f : s[a->n - 1];
    free(s); return r;
}
static double wrap(double a) { while (a > M_PI) a -= 2 * M_PI; while (a < -M_PI) a += 2 * M_PI; return a; }
static double entropy_bins(const double *w, int nb) {
    double t = 0, h = 0; for (int b = 0; b < nb; b++) t += w[b];
    if (t <= 0) return NAN;
    for (int b = 0; b < nb; b++) if (w[b] > 0) { double p = w[b] / t; h -= p * log2(p); }
    return h;
}

// Accumulators shared across the strokes of one window
struct acc {
    vec speed, accel, jerk, turn, curv, peak_ratio, t2peak, submov, straight;
    int n_strokes, n_straight_hi, n_over, n_over_eligible;
    double dir_w[8];
    double stroke_time_us; int stroke_frames;
    vec gap;
};

// Analyse one stroke: frames s..e inclusive (all motion frames, consecutive).
static void stroke(const struct fe_sample *a, int s, int e, struct acc *A) {
    int nf = e - s + 1;
    A->stroke_frames += nf;
    A->stroke_time_us += (double)(a[e].t_us - a[s].t_us);
    for (int i = s + 1; i <= e; i++) vpush(&A->gap, (double)(a[i].t_us - a[i - 1].t_us));
    if (nf < MIN_STROKE_FRAMES) return;

    // cumulative positions at frame times; start point one frame earlier
    int np = nf + 1;
    double *T = malloc(sizeof(double) * np), *PX = malloc(sizeof(double) * np), *PY = malloc(sizeof(double) * np);
    double x = 0, y = 0;
    T[0] = (double)a[s].t_us - 1000.0; PX[0] = 0; PY[0] = 0;
    for (int i = s; i <= e; i++) {
        x += a[i].dx; y += a[i].dy;   // abs devices: loader converts x,y to deltas
        T[i - s + 1] = (double)a[i].t_us; PX[i - s + 1] = x; PY[i - s + 1] = y;
    }
    double path = 0;
    for (int k = 1; k < np; k++) path += hypot(PX[k] - PX[k - 1], PY[k] - PY[k - 1]);
    double chord = hypot(PX[np - 1], PY[np - 1]);

    // resample to the 10 ms grid by linear interpolation
    int ng = (int)floor((T[np - 1] - T[0]) / GRID_US) + 1;
    if (ng < 4) { free(T); free(PX); free(PY); return; }
    double *gx = malloc(sizeof(double) * ng), *gy = malloc(sizeof(double) * ng);
    int j = 0;
    for (int g = 0; g < ng; g++) {
        double t = T[0] + g * (double)GRID_US;
        while (j + 1 < np - 1 && T[j + 1] < t) j++;
        double f = (T[j + 1] > T[j]) ? (t - T[j]) / (T[j + 1] - T[j]) : 0; if (f > 1) f = 1; if (f < 0) f = 0;
        gx[g] = PX[j] + f * (PX[j + 1] - PX[j]); gy[g] = PY[j] + f * (PY[j + 1] - PY[j]);
    }
    int nv = ng - 1;
    double *v = malloc(sizeof(double) * nv), *vx = malloc(sizeof(double) * nv), *vy = malloc(sizeof(double) * nv);
    double vmax = 0, vsum = 0; int imax = 0;
    for (int k = 0; k < nv; k++) {
        vx[k] = (gx[k + 1] - gx[k]) / (GRID_US / 1e6); vy[k] = (gy[k + 1] - gy[k]) / (GRID_US / 1e6);
        v[k] = hypot(vx[k], vy[k]); vsum += v[k];
        if (v[k] > vmax) { vmax = v[k]; imax = k; }
        vpush(&A->speed, v[k]);
    }
    double vmean_s = vsum / nv;
    double *acc = malloc(sizeof(double) * nv);
    for (int k = 1; k < nv; k++) { acc[k] = (v[k] - v[k - 1]) / (GRID_US / 1e6); vpush(&A->accel, acc[k]); }
    for (int k = 2; k < nv; k++) vpush(&A->jerk, (acc[k] - acc[k - 1]) / (GRID_US / 1e6));

    // heading changes and direction histogram
    for (int k = 0; k < nv; k++) {
        if (v[k] <= 0) continue;
        double th = atan2(vy[k], vx[k]);
        int b = (int)floor((th + M_PI) / (2 * M_PI) * 8); if (b > 7) b = 7; if (b < 0) b = 0;
        A->dir_w[b] += v[k];
        if (k > 0 && v[k - 1] > 0.05 * vmax && v[k] > 0.05 * vmax) {
            double d = fabs(wrap(th - atan2(vy[k - 1], vx[k - 1])));
            vpush(&A->turn, d);
            double step = v[k] * (GRID_US / 1e6);
            if (step > 0) vpush(&A->curv, d / step);
        }
    }

    // velocity profile and sub-movements (3-point smoothed speed)
    if (vmean_s > 0 && vmax > 0) {
        vpush(&A->peak_ratio, vmax / vmean_s);
        vpush(&A->t2peak, nv > 1 ? (double)imax / (nv - 1) : 0.5);
        int peaks = 0;
        for (int k = 1; k < nv - 1; k++) {
            double sm = (v[k - 1] + v[k] + v[k + 1]) / 3.0;
            double l = (k >= 2) ? (v[k - 2] + v[k - 1] + v[k]) / 3.0 : v[k - 1];
            double r = (k + 2 < nv) ? (v[k] + v[k + 1] + v[k + 2]) / 3.0 : v[k + 1];
            if (sm > l && sm >= r && sm > 0.2 * vmax) peaks++;
        }
        vpush(&A->submov, peaks);
    }

    // straightness and overshoot
    if (path > 0) {
        double st = chord / path;
        vpush(&A->straight, st);
        if (st > 0.98) A->n_straight_hi++;
    }
    if (chord >= 20.0) {
        A->n_over_eligible++;
        double ux = PX[np - 1] / chord, uy = PY[np - 1] / chord, pmax = 0;
        for (int g = 0; g < ng; g++) { double p = gx[g] * ux + gy[g] * uy; if (p > pmax) pmax = p; }
        if (pmax > 1.02 * chord) A->n_over++;
    }
    A->n_strokes++;
    free(T); free(PX); free(PY); free(gx); free(gy); free(v); free(vx); free(vy); free(acc);
}

int fe_window(const struct fe_sample *arr, int n, int lo, int hi,
              const struct fe_cfg *cfg, double out[FE_NDIM]) {
    if (hi - lo < 2) return 0;
    struct acc A; memset(&A, 0, sizeof A);
    double win_us = cfg->window_s * 1e6;

    // per-event steps of motion frames
    vec steps = {0}; int n_motion = 0, n_axis = 0;
    for (int i = lo; i < hi; i++) {
        double sl = hypot(arr[i].dx, arr[i].dy);
        if (sl < cfg->min_move_px) continue;
        n_motion++; vpush(&steps, sl);
        if ((arr[i].dx == 0) != (arr[i].dy == 0)) n_axis++;
    }

    // strokes: consecutive motion frames, gap <= 100 ms, broken by a left press
    int s = -1, prev = -1;
    for (int i = lo; i < hi; i++) {
        int moving = hypot(arr[i].dx, arr[i].dy) >= cfg->min_move_px;
        int press = (arr[i].bdown & 1) != 0;
        if (s >= 0 && (press || (moving && arr[i].t_us - arr[prev].t_us > STROKE_GAP_US))) {
            stroke(arr, s, prev, &A); s = -1;
        }
        if (moving) { if (s < 0) s = i; prev = i; }
    }
    if (s >= 0) stroke(arr, s, prev, &A);

    // clicks (left button)
    vec dur = {0}, lat = {0}; int n_clicks = 0, n_still = 0, n_nomove = 0;
    for (int i = lo; i < hi; i++) {
        if (!(arr[i].bdown & 1)) continue;
        n_clicks++;
        double moved = 0; int rel = -1;
        for (int j = i + 1; j < n && arr[j].t_us - arr[i].t_us < 2000000; j++) {
            moved += hypot(arr[j].dx, arr[j].dy);
            if (arr[j].bup & 1) { rel = j; break; }
        }
        if (rel >= 0) {
            vpush(&dur, (arr[rel].t_us - arr[i].t_us) / 1000.0);
            if (moved == 0) n_still++;
        }
        int k = i - 1;
        while (k >= 0 && arr[i].t_us - arr[k].t_us < 2000000 && hypot(arr[k].dx, arr[k].dy) < cfg->min_move_px) k--;
        if (k >= 0 && arr[i].t_us - arr[k].t_us < 2000000) {
            double l = (arr[i].t_us - arr[k].t_us) / 1000.0;
            vpush(&lat, l);
            if (l >= 300.0) n_nomove++;
        } else n_nomove++;
    }

    if (n_motion < cfg->min_frames && n_clicks == 0) {
        free(steps.v); free(dur.v); free(lat.v);
        free(A.speed.v); free(A.accel.v); free(A.jerk.v); free(A.turn.v); free(A.curv.v);
        free(A.peak_ratio.v); free(A.t2peak.v); free(A.submov.v); free(A.straight.v); free(A.gap.v);
        return 0;
    }

    // timing inside strokes
    double gm = vmean(&A.gap), gs = vstd(&A.gap), gmed = vquant(&A.gap, 0.5);
    double bins[12] = {0}; int n_burst = 0, n_reg = 0;
    for (int i = 0; i < A.gap.n; i++) {
        double g = A.gap.v[i];
        int b = (int)floor(log2(1.0 + g / 250.0)); if (b < 0) b = 0; if (b > 11) b = 11;
        bins[b] += 1;
        if (g < 500.0) n_burst++;
        if (gmed > 0 && fabs(g - gmed) <= 0.05 * gmed) n_reg++;
    }
    double smean = vmean(&A.speed);
    double smed_step = vquant(&steps, 0.5), smax_step = steps.n ? vquant(&steps, 1.0) : NAN;
    int n_jump = 0;
    for (int i = 0; i < steps.n; i++) if (steps.v[i] > 8 * smed_step && steps.v[i] > 10.0) n_jump++;

    int o = 0;
    out[o++] = smean;
    out[o++] = vstd(&A.speed);
    out[o++] = vquant(&A.speed, 0.5);
    out[o++] = vquant(&A.speed, 0.95);
    out[o++] = (smean > 0) ? vrms(&A.accel) / smean : NAN;
    out[o++] = (smean > 0 && A.jerk.n) ? log10(1.0 + vrms(&A.jerk) / smean) : NAN;
    out[o++] = vmean(&A.peak_ratio);
    out[o++] = vmean(&A.t2peak);
    out[o++] = vmean(&A.submov);
    out[o++] = vmean(&A.straight);
    out[o++] = A.straight.n ? (double)A.n_straight_hi / A.straight.n : NAN;
    out[o++] = vmean(&A.turn);
    out[o++] = vstd(&A.turn);
    out[o++] = vmean(&A.curv);
    out[o++] = A.n_over_eligible ? (double)A.n_over / A.n_over_eligible : NAN;
    out[o++] = A.n_strokes ? entropy_bins(A.dir_w, 8) : NAN;
    out[o++] = A.stroke_time_us > 0 ? A.stroke_frames / (A.stroke_time_us / 1e6) : NAN;
    out[o++] = (gm > 0) ? gs / gm : NAN;
    out[o++] = A.gap.n ? entropy_bins(bins, 12) : NAN;
    out[o++] = A.gap.n ? (double)n_burst / A.gap.n : NAN;
    out[o++] = A.gap.n ? (double)n_reg / A.gap.n : NAN;
    out[o++] = (smed_step > 0) ? log1p(smax_step / smed_step) : NAN;
    out[o++] = steps.n ? (double)n_jump / steps.n : NAN;
    out[o++] = n_motion ? (double)n_axis / n_motion : NAN;
    {
        double pf = 1.0 - A.stroke_time_us / win_us; if (pf < 0) pf = 0; if (pf > 1) pf = 1;
        out[o++] = pf;
    }
    out[o++] = A.n_strokes / cfg->window_s;
    out[o++] = n_clicks / cfg->window_s;
    out[o++] = vquant(&dur, 0.5);
    out[o++] = (dur.n >= 2 && vmean(&dur) > 0) ? vstd(&dur) / vmean(&dur) : NAN;
    out[o++] = vquant(&lat, 0.5);
    out[o++] = dur.n ? (double)n_still / dur.n : NAN;
    out[o++] = n_clicks ? (double)n_nomove / n_clicks : NAN;

    free(steps.v); free(dur.v); free(lat.v);
    free(A.speed.v); free(A.accel.v); free(A.jerk.v); free(A.turn.v); free(A.curv.v);
    free(A.peak_ratio.v); free(A.t2peak.v); free(A.submov.v); free(A.straight.v); free(A.gap.v);
    return o == FE_NDIM;
}

int fe_run(const struct fe_sample *arr, int n, const struct fe_cfg *cfg,
           fe_emit_fn emit, void *ud) {
    if (n < 2) return 0;
    int64_t t0 = arr[0].t_us, tN = arr[n - 1].t_us;
    int64_t win = (int64_t)(cfg->window_s * 1e6), step = (int64_t)(cfg->step_s * 1e6);
    if (win <= 0 || step <= 0) return 0;
    int emitted = 0, lo = 0;
    for (int64_t ws = t0; ws <= tN; ws += step) {
        int64_t we = ws + win;
        while (lo < n && arr[lo].t_us < ws) lo++;
        int hi = lo;
        while (hi < n && arr[hi].t_us < we) hi++;
        if (hi - lo >= 2) {
            double feat[FE_NDIM];
            if (fe_window(arr, n, lo, hi, cfg, feat)) { emit(feat, ws - t0, ud); emitted++; }
        }
        if (we > tN) break;
    }
    return emitted;
}

// ---- pointer.csv loader ----
// columns: t_us,dev,kind,abs,dx,dy,x,y,wheel,hwheel,bdown,bup,dt_us
int fe_load_csv(FILE *f, int primary_only, struct fe_sample **out) {
    char line[512];
    if (!fgets(line, sizeof line, f)) return -1; // header
    int cap = 4096, n = 0;
    struct fe_sample *a = malloc(sizeof(*a) * cap);
    if (!a) return -1;

    int dev_count[256]; memset(dev_count, 0, sizeof dev_count);
    double last_x[256], last_y[256]; int have_last[256]; memset(have_last, 0, sizeof have_last);

    while (fgets(line, sizeof line, f)) {
        long long t_us=0, dt=0; int dev=0, is_abs=0; double dx=0,dy=0,x=0,y=0,wh=0,hw=0; unsigned bd=0,bu=0;
        char kind[32];
        // t_us,dev,kind,abs,dx,dy,x,y,wheel,hwheel,bdown,bup,dt_us
        // x,y may be empty for relative devices -> parse tolerant
        char *p = line;
        char *fields[13]; int nf = 0;
        fields[nf++] = p;
        for (; *p && nf < 13; p++) if (*p == ',') { *p = 0; fields[nf++] = p+1; }
        if (nf < 13) continue;
        t_us = atoll(fields[0]);
        dev  = atoi(fields[1]);
        snprintf(kind, sizeof kind, "%s", fields[2]);
        is_abs = atoi(fields[3]);
        dx = atof(fields[4]); dy = atof(fields[5]);
        x = fields[6][0] ? atof(fields[6]) : 0.0;
        y = fields[7][0] ? atof(fields[7]) : 0.0;
        wh = atof(fields[8]); hw = atof(fields[9]);
        bd = (unsigned)strtoul(fields[10], NULL, 10);
        bu = (unsigned)strtoul(fields[11], NULL, 10);
        dt = atoll(fields[12]);
        (void)wh;(void)hw;(void)dt;

        if (n >= cap) { cap *= 2; struct fe_sample *na = realloc(a, sizeof(*a)*cap); if (!na){free(a);return -1;} a = na; }
        if (is_abs && dev >= 0 && dev < 256) {
            // absolute pointer (VM tablet, KVM): turn positions into per-frame deltas
            if (have_last[dev]) { dx = x - last_x[dev]; dy = y - last_y[dev]; } else { dx = dy = 0; }
            last_x[dev] = x; last_y[dev] = y; have_last[dev] = 1;
        }
        a[n].t_us = t_us; a[n].dev = dev; a[n].dx = dx; a[n].dy = dy; a[n].is_abs = is_abs;
        a[n].x = x; a[n].y = y; a[n].bdown = bd; a[n].bup = bu;
        if (dev >= 0 && dev < 256) dev_count[dev]++;
        n++;
    }

    if (primary_only && n > 0) {
        // keep only the busiest device id (the external USB mouse in the lab setup)
        int best = 0; for (int d = 1; d < 256; d++) if (dev_count[d] > dev_count[best]) best = d;
        int w = 0;
        for (int i = 0; i < n; i++) if (a[i].dev == best) a[w++] = a[i];
        n = w;
    }

    *out = a;
    return n;
}
