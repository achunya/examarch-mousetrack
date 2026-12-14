// SPDX-License-Identifier: MIT
// examarch-features: pointer.csv -> feature-matrix CSV.
//
// One row per 5 s window. Columns: session,label,win_start_us,<FE_NDIM features>.
// This CSV is the single source of truth for training (Python never recomputes).
//
// usage:
//   examarch-features [-p] [-H] -s SESSION_ID -l LABEL  session_dir/pointer.csv
//   examarch-features [-p] [-H] DIR ...        (auto: each DIR with pointer.csv)
#define _GNU_SOURCE
#include "features.h"
#include <getopt.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

struct ctx { FILE *out; const char *sid; const char *label; };

static void emit_row(const double f[FE_NDIM], int64_t ws, void *ud) {
    struct ctx *c = ud;
    fprintf(c->out, "%s,%s,%lld", c->sid, c->label, (long long)ws);
    for (int i = 0; i < FE_NDIM; i++) fprintf(c->out, ",%.6g", f[i]);
    fputc('\n', c->out);
}

static void write_header(FILE *out) {
    fprintf(out, "session,label,win_start_us");
    for (int i = 0; i < FE_NDIM; i++) fprintf(out, ",%s", FE_NAMES[i]);
    fputc('\n', out);
}

static int process_csv(const char *path, const char *sid, const char *label,
                       int primary_only, FILE *out) {
    FILE *f = fopen(path, "r");
    if (!f) { fprintf(stderr, "open %s: skip\n", path); return 0; }
    struct fe_sample *arr = NULL;
    int n = fe_load_csv(f, primary_only, &arr);
    fclose(f);
    if (n <= 0) { free(arr); fprintf(stderr, "no samples in %s\n", path); return 0; }

    struct fe_cfg cfg; fe_cfg_default(&cfg);
    struct ctx c = { out, sid, label };
    int w = fe_run(arr, n, &cfg, emit_row, &c);
    free(arr);
    fprintf(stderr, "%s: %d samples -> %d windows\n", sid, n, w);
    return w;
}

// derive session id + label from a session directory name "<epoch>_<label>"
static void derive_from_dir(const char *dir_in, char *sid, size_t sn, char *label, size_t ln) {
    char dir[1024];
    snprintf(dir, sizeof dir, "%s", dir_in);
    size_t L = strlen(dir);
    while (L > 1 && dir[L - 1] == '/') dir[--L] = 0;   // "sessions/x/" -> "sessions/x"
    const char *base = strrchr(dir, '/');
    base = base ? base + 1 : dir;
    snprintf(sid, sn, "%s", base);
    const char *us = strchr(base, '_');
    snprintf(label, ln, "%s", us ? us + 1 : "unknown");
}

int main(int argc, char **argv) {
    int primary_only = 1, no_header = 0;
    const char *sid = NULL, *label = NULL;
    int opt;
    while ((opt = getopt(argc, argv, "pHs:l:a")) != -1) {
        switch (opt) {
            case 'p': primary_only = 1; break;
            case 'a': primary_only = 0; break;   // keep all devices
            case 'H': no_header = 1; break;
            case 's': sid = optarg; break;
            case 'l': label = optarg; break;
            default:
                fprintf(stderr,
                  "usage: %s [-a] [-H] [-s SID -l LABEL] <pointer.csv | session_dir> ...\n"
                  "  -a  keep all pointer devices (default: busiest only)\n"
                  "  -H  omit CSV header\n", argv[0]);
                return 2;
        }
    }
    if (optind >= argc) { fprintf(stderr, "no input\n"); return 2; }

    if (!no_header) write_header(stdout);

    int total = 0;
    for (int i = optind; i < argc; i++) {
        const char *in = argv[i];
        char csv[1024], dsid[256], dlabel[128];
        struct stat st;
        if (stat(in, &st) == 0 && S_ISDIR(st.st_mode)) {
            snprintf(csv, sizeof csv, "%s/pointer.csv", in);
            derive_from_dir(in, dsid, sizeof dsid, dlabel, sizeof dlabel);
            total += process_csv(csv, sid?sid:dsid, label?label:dlabel, primary_only, stdout);
        } else {
            // a file path; derive from its parent dir unless -s/-l given
            char tmp[1024]; snprintf(tmp, sizeof tmp, "%s", in);
            char *slash = strrchr(tmp, '/'); if (slash) *slash = 0; else strcpy(tmp, ".");
            derive_from_dir(tmp, dsid, sizeof dsid, dlabel, sizeof dlabel);
            total += process_csv(in, sid?sid:dsid, label?label:dlabel, primary_only, stdout);
        }
    }
    fprintf(stderr, "total windows: %d\n", total);
    return 0;
}
