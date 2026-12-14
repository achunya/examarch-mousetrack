// SPDX-License-Identifier: MIT
// Minimal Isolation Forest evaluator that reproduces sklearn's score_samples.
// The model is exported by ml/export_iforest.py as a flat text file (if_model.txt).
#ifndef EXAMARCH_IFOREST_H
#define EXAMARCH_IFOREST_H

typedef struct {
    int    *cl, *cr;     // children_left / children_right (-1 at leaf)
    int    *feat;        // split feature (unused at leaf)
    double *thr;         // split threshold (x <= thr -> left)
    int    *nns;         // n_node_samples at each node
    int     nnodes;
    int     offset;      // offset of this tree's nodes in the flat arrays
} if_tree;

typedef struct {
    int      n_trees;
    int      max_samples;   // psi: subsample size used in training
    int      n_features;
    double   offset_;       // sklearn offset_ (decision_function = score_samples - offset_)
    double   c_psi;         // average path length normalizer c(max_samples)
    double  *impute;        // per-feature value used when an input is NAN (training medians)
    if_tree *trees;
    // flat storage
    int    *cl, *cr, *feat, *nns;
    double *thr;
    int     total_nodes;
} if_model;

// Load model from path. Returns NULL on failure.
if_model *if_load(const char *path);
void if_free(if_model *m);

// sklearn-equivalent score_samples for one feature vector of length n_features.
// Returns a value in roughly [-1, 0]; MORE NEGATIVE = MORE ANOMALOUS.
double if_score_samples(const if_model *m, const double *x);

// Anomaly score = -score_samples, in roughly [0, 1]; HIGHER = MORE ANOMALOUS.
double if_anomaly(const if_model *m, const double *x);

// Average path-length helper (exposed for tests).
double if_avg_path_length(double n);

#endif
