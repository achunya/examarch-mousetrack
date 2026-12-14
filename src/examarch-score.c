// SPDX-License-Identifier: MIT
// examarch-score: pointer.csv + Isolation Forest model -> session anomaly report.
//
// Session score = mean anomaly over the most anomalous 10% of windows
// (methodology). A session is FLAGGED if score >= threshold (threshold comes
// from the conformal calibration in training; pass it with -t).
//
// usage:
//   examarch-score -m if_model.txt [-t THRESH] [-q TOPQ] [-j] <session_dir|pointer.csv>
//
// Output: human-readable summary, or JSON with -j. Exit 0 always (verdict is in
// the report, not the exit code) unless input is unusable (exit 1).
#define _GNU_SOURCE
#include "features.h"
#include "iforest.h"
#include <getopt.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

struct scores { double *v; int n, cap; };
struct sctx { const if_model *m; struct scores *s; double *last_feat; };

static void push(struct scores *s, double x) {
    if (s->n >= s->cap) { s->cap = s->cap ? s->cap*2 : 64; s->v = realloc(s->v, sizeof(double)*s->cap); }
    s->v[s->n++] = x;
}
static void on_window(const double f[FE_NDIM], int64_t ws, void *ud) {
    (void)ws;
    struct sctx *c = ud;
    push(c->s, if_anomaly(c->m, f));
}
static int cmp_desc(const void *a, const void *b) {
    double x=*(const double*)a, y=*(const double*)b; return (x<y)-(x>y);
}

int main(int argc, char **argv) {
    const char *model_path = NULL;
    double thresh = NAN, topq = 0.10;
    int json = 0;
    int opt;
    while ((opt = getopt(argc, argv, "m:t:q:j")) != -1) {
        switch (opt) {
            case 'm': model_path = optarg; break;
            case 't': thresh = atof(optarg); break;
            case 'q': topq = atof(optarg); break;
            case 'j': json = 1; break;
            default:
                fprintf(stderr, "usage: %s -m if_model.txt [-t THRESH] [-q 0.10] [-j] <session_dir|pointer.csv>\n", argv[0]);
                return 2;
        }
    }
    if (!model_path || optind >= argc) { fprintf(stderr, "need -m MODEL and an input\n"); return 2; }

    if_model *m = if_load(model_path);
    if (!m) { fprintf(stderr, "cannot load model %s\n", model_path); return 1; }

    // resolve pointer.csv path
    const char *in = argv[optind];
    char csvpath[1024];
    struct stat st;
    if (stat(in, &st)==0 && S_ISDIR(st.st_mode)) snprintf(csvpath,sizeof csvpath,"%s/pointer.csv",in);
    else snprintf(csvpath,sizeof csvpath,"%s",in);

    FILE *f = fopen(csvpath,"r");
    if (!f) { fprintf(stderr,"open %s failed\n",csvpath); if_free(m); return 1; }
    struct fe_sample *arr=NULL;
    int n = fe_load_csv(f, 1, &arr);
    fclose(f);
    if (n <= 0) { fprintf(stderr,"no samples\n"); free(arr); if_free(m); return 1; }

    if (m->n_features != FE_NDIM) {
        fprintf(stderr,"model expects %d features, extractor produces %d — rebuild model\n",
                m->n_features, FE_NDIM);
        free(arr); if_free(m); return 1;
    }

    struct fe_cfg cfg; fe_cfg_default(&cfg);
    struct scores s = {0};
    struct sctx c = { m, &s, NULL };
    int nw = fe_run(arr, n, &cfg, on_window, &c);
    free(arr);

    if (nw == 0 || s.n == 0) {
        fprintf(stderr,"no usable windows (session too short or too still)\n");
        free(s.v); if_free(m); return 1;
    }

    // session score = mean of top-q fraction most anomalous windows
    qsort(s.v, s.n, sizeof(double), cmp_desc);
    int k = (int)ceil(topq * s.n); if (k < 1) k = 1; if (k > s.n) k = s.n;
    double top_mean = 0.0; for (int i=0;i<k;i++) top_mean += s.v[i]; top_mean /= k;
    double overall_mean = 0.0; for (int i=0;i<s.n;i++) overall_mean += s.v[i]; overall_mean /= s.n;
    double wmax = s.v[0], wmin = s.v[s.n-1];

    int flagged = (!isnan(thresh)) && (top_mean >= thresh);

    if (json) {
        printf("{\n");
        printf("  \"input\": \"%s\",\n", csvpath);
        printf("  \"n_windows\": %d,\n", s.n);
        printf("  \"session_score\": %.6f,\n", top_mean);
        printf("  \"top_q\": %.3f,\n", topq);
        printf("  \"window_mean\": %.6f,\n", overall_mean);
        printf("  \"window_max\": %.6f,\n", wmax);
        printf("  \"window_min\": %.6f,\n", wmin);
        if (!isnan(thresh)) {
            printf("  \"threshold\": %.6f,\n", thresh);
            printf("  \"flagged\": %s\n", flagged ? "true":"false");
        } else {
            printf("  \"threshold\": null,\n  \"flagged\": null\n");
        }
        printf("}\n");
    } else {
        printf("windows        : %d\n", s.n);
        printf("session score  : %.4f  (mean of top %.0f%% anomalous windows)\n", top_mean, topq*100);
        printf("window mean/max: %.4f / %.4f\n", overall_mean, wmax);
        if (!isnan(thresh))
            printf("verdict        : %s  (threshold %.4f)\n",
                   flagged ? "FLAG for review" : "looks human", thresh);
        else
            printf("verdict        : (no threshold given; pass -t from calibration)\n");
    }

    free(s.v); if_free(m);
    return 0;
}
