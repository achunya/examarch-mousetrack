// SPDX-License-Identifier: MIT
// Isolation Forest evaluator — mirrors sklearn.ensemble.IsolationForest.score_samples.
#define _GNU_SOURCE
#include "iforest.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifndef M_EULER
#define M_EULER 0.5772156649015328606
#endif

// sklearn _average_path_length: average depth of unsuccessful BST search over n points.
double if_avg_path_length(double n) {
    if (n <= 1.0) return 0.0;
    if (n == 2.0) return 1.0;
    return 2.0 * (log(n - 1.0) + M_EULER) - 2.0 * (n - 1.0) / n;
}

static char *next_line(FILE *f, char *buf, int sz) {
    while (fgets(buf, sz, f)) {
        if (buf[0] == '#') continue;           // comment
        char *p = buf; while (*p==' '||*p=='\t') p++;
        if (*p=='\n' || *p=='\r' || *p==0) continue; // blank
        return buf;
    }
    return NULL;
}

if_model *if_load(const char *path) {
    FILE *f = fopen(path, "r");
    if (!f) { fprintf(stderr, "if_load: open %s failed\n", path); return NULL; }
    char line[1024];
    if_model *m = calloc(1, sizeof *m);
    if (!m) { fclose(f); return NULL; }

    // header
    if (!next_line(f, line, sizeof line) || strncmp(line, "IFOREST", 7) != 0) {
        fprintf(stderr, "if_load: bad magic\n"); goto fail;
    }
    // key/value header lines until first "tree"
    int have_trees = 0;
    long tree_hdr_pos = 0;
    while (next_line(f, line, sizeof line)) {
        if (strncmp(line, "tree ", 5) == 0) { tree_hdr_pos = ftell(f); have_trees = 1;
            // put the line back by seeking: we recorded pos AFTER reading; reposition before.
            fseek(f, -(long)strlen(line), SEEK_CUR); (void)tree_hdr_pos; break; }
        char key[64];
        if (sscanf(line, "%63s", key) != 1) continue;
        if (!strcmp(key, "n_estimators")) sscanf(line, "%*s %d", &m->n_trees);
        else if (!strcmp(key, "max_samples")) sscanf(line, "%*s %d", &m->max_samples);
        else if (!strcmp(key, "n_features")) sscanf(line, "%*s %d", &m->n_features);
        else if (!strcmp(key, "offset")) sscanf(line, "%*s %lf", &m->offset_);
        else if (!strcmp(key, "impute") && m->n_features > 0) {
            m->impute = calloc(m->n_features, sizeof(double));
            char *p = line + 6;
            for (int i = 0; i < m->n_features && p; i++) {
                char *end; m->impute[i] = strtod(p, &end);
                if (end == p) break;
                p = end;
            }
        }
        // other keys (feature_names, version) ignored
    }
    if (!have_trees || m->n_trees <= 0 || m->n_features <= 0 || m->max_samples <= 1) {
        fprintf(stderr, "if_load: incomplete header\n"); goto fail;
    }
    m->c_psi = if_avg_path_length((double)m->max_samples);
    m->trees = calloc(m->n_trees, sizeof(if_tree));
    if (!m->trees) goto fail;

    // First pass: read all trees into a growable flat buffer.
    int cap = 1 << 16, total = 0;
    m->cl = malloc(sizeof(int)*cap); m->cr = malloc(sizeof(int)*cap);
    m->feat = malloc(sizeof(int)*cap); m->nns = malloc(sizeof(int)*cap);
    m->thr = malloc(sizeof(double)*cap);
    if (!m->cl||!m->cr||!m->feat||!m->nns||!m->thr) goto fail;

    for (int t = 0; t < m->n_trees; t++) {
        if (!next_line(f, line, sizeof line)) { fprintf(stderr,"if_load: tree %d missing\n",t); goto fail; }
        int nnodes = 0;
        if (sscanf(line, "tree %d", &nnodes) != 1 || nnodes <= 0) { fprintf(stderr,"if_load: tree hdr\n"); goto fail; }
        m->trees[t].offset = total;
        m->trees[t].nnodes = nnodes;
        for (int k = 0; k < nnodes; k++) {
            if (!next_line(f, line, sizeof line)) { fprintf(stderr,"if_load: node %d/%d tree %d\n",k,nnodes,t); goto fail; }
            int id, cl, cr, feat, nns; double thr;
            if (sscanf(line, "%d %d %d %d %lf %d", &id, &cl, &cr, &feat, &thr, &nns) != 6) {
                fprintf(stderr, "if_load: node parse '%s'\n", line); goto fail;
            }
            if (total >= cap) {
                cap *= 2;
                m->cl=realloc(m->cl,sizeof(int)*cap); m->cr=realloc(m->cr,sizeof(int)*cap);
                m->feat=realloc(m->feat,sizeof(int)*cap); m->nns=realloc(m->nns,sizeof(int)*cap);
                m->thr=realloc(m->thr,sizeof(double)*cap);
                if (!m->cl||!m->cr||!m->feat||!m->nns||!m->thr) goto fail;
            }
            // id is expected to equal k (sequential); we rely on sequential ids.
            m->cl[total]=cl; m->cr[total]=cr; m->feat[total]=feat; m->thr[total]=thr; m->nns[total]=nns;
            total++;
        }
    }
    m->total_nodes = total;
    // bind per-tree pointers
    for (int t = 0; t < m->n_trees; t++) {
        int off = m->trees[t].offset;
        m->trees[t].cl = m->cl+off; m->trees[t].cr = m->cr+off;
        m->trees[t].feat = m->feat+off; m->trees[t].thr = m->thr+off;
        m->trees[t].nns = m->nns+off;
    }
    fclose(f);
    return m;
fail:
    fclose(f);
    if_free(m);
    return NULL;
}

void if_free(if_model *m) {
    if (!m) return;
    free(m->cl); free(m->cr); free(m->feat); free(m->nns); free(m->thr);
    free(m->trees);
    free(m->impute);
    free(m);
}

// path length of x in one tree (child ids are tree-local)
static double tree_path(const if_tree *tr, const double *x) {
    int node = 0;              // root is local index 0
    int depth = 0;
    while (tr->cl[node] != -1) {               // internal node
        int f = tr->feat[node];
        double v = x[f];
        // sklearn: go left if X[:,f] <= threshold
        if (v <= tr->thr[node]) node = tr->cl[node];
        else                    node = tr->cr[node];
        depth++;
    }
    return (double)depth + if_avg_path_length((double)tr->nns[node]);
}

double if_score_samples(const if_model *m, const double *xin) {
    // replace undefined features (NAN) with the training medians
    double x[512];
    int F = m->n_features < 512 ? m->n_features : 512;
    for (int i = 0; i < F; i++)
        x[i] = isnan(xin[i]) ? (m->impute ? m->impute[i] : 0.0) : xin[i];
    double sum = 0.0;
    for (int t = 0; t < m->n_trees; t++)
        sum += tree_path(&m->trees[t], x);
    double avg = sum / m->n_trees;
    double score = pow(2.0, -avg / m->c_psi);
    return -score;   // sklearn score_samples: more negative = more anomalous
}

double if_anomaly(const if_model *m, const double *x) {
    return -if_score_samples(m, x);  // [0,1], higher = more anomalous
}
