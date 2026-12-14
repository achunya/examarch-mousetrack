// SPDX-License-Identifier: MIT
// ExamArch pointer feature extraction — shared by examarch-features and examarch-score.
//
// One implementation of the feature math, in C, so the training CSV and the
// on-device scorer can never drift apart. Python never recomputes features; it
// trains on the CSV this code emits.
#ifndef EXAMARCH_FEATURES_H
#define EXAMARCH_FEATURES_H

#include <stdint.h>
#include <stdio.h>

// Canonical feature order. Keep in sync with FEATURE_NAMES in features.c.
// Any change here is a dataset version bump.
#define FE_NDIM 32

extern const char *const FE_NAMES[FE_NDIM];

// One pointer frame as read from pointer.csv (one SYN_REPORT of one device).
struct fe_sample {
    int64_t t_us;    // time since session start, microseconds (CLOCK_MONOTONIC)
    int     dev;     // device id within the session
    double  dx, dy;  // motion this frame (relative counts, or abs-pixel delta)
    int     is_abs;  // 1 if device is absolute (x,y meaningful)
    double  x, y;    // absolute position (valid when is_abs)
    unsigned bdown;  // button-press bitmask this frame
    unsigned bup;    // button-release bitmask this frame
};

// Windowing config (defaults match the methodology: 5 s window, 2.5 s step).
struct fe_cfg {
    double window_s;      // window length in seconds (default 5.0)
    double step_s;        // hop in seconds (default 2.5)
    double min_move_px;   // "moving" threshold per frame (default 0.5)
    double large_step_px; // "teleport"/large-jump threshold (default 100.0)
    int    min_frames;    // skip windows with fewer motion frames (default 8)
};

void fe_cfg_default(struct fe_cfg *c);

// Compute one feature vector for the samples in [lo, hi) of arr (n = length of arr,
// used to find click releases after the window end). Undefined features are NAN.
// Returns 1 if the window was usable (enough motion) and out[] filled, else 0.
int fe_window(const struct fe_sample *arr, int n, int lo, int hi,
              const struct fe_cfg *cfg, double out[FE_NDIM]);

// Slice a full session (sorted by t_us) into windows and call `emit` for each
// usable feature vector. Returns the number of windows emitted.
typedef void (*fe_emit_fn)(const double feat[FE_NDIM], int64_t win_start_us, void *ud);
int fe_run(const struct fe_sample *arr, int n, const struct fe_cfg *cfg,
           fe_emit_fn emit, void *ud);

// Load pointer.csv (as written by examarch-moused) into a freshly malloc'd
// array, keeping only the busiest device when `primary_only` is set.
// Returns count, or -1 on error. Caller frees *out.
int fe_load_csv(FILE *f, int primary_only, struct fe_sample **out);

#endif
