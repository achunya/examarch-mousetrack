// Test helper: read if_model + a CSV of FE_NDIM feature values per row,
// print sklearn-equivalent score_samples for each row. Used only for the
// C-vs-sklearn equivalence test.
#include "../src/iforest.h"
#include "../src/features.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(int argc, char **argv) {
    if (argc < 3) { fprintf(stderr, "usage: %s model.txt feat.csv\n", argv[0]); return 2; }
    if_model *m = if_load(argv[1]);
    if (!m) return 1;
    FILE *f = fopen(argv[2], "r");
    if (!f) { fprintf(stderr, "open %s\n", argv[2]); return 1; }
    char line[8192];
    // optional header: skip if first token non-numeric
    long pos = ftell(f);
    if (fgets(line, sizeof line, f)) {
        if ((line[0] >= '0' && line[0] <= '9') || line[0]=='-' || line[0]=='.')
            fseek(f, pos, SEEK_SET);   // was data, rewind
    }
    while (fgets(line, sizeof line, f)) {
        double x[FE_NDIM]; int k = 0;
        char *tok = strtok(line, ",\n");
        while (tok && k < FE_NDIM) { x[k++] = atof(tok); tok = strtok(NULL, ",\n"); }
        if (k != FE_NDIM) continue;
        printf("%.12f\n", if_score_samples(m, x));
    }
    fclose(f); if_free(m);
    return 0;
}
