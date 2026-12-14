# ExamArch pointer telemetry — C components
CC      ?= cc
CFLAGS  ?= -O2 -g -std=c11 -Wall -Wextra -Wno-unused-parameter
LDFLAGS ?=
PREFIX  ?= /usr/local

BINS = examarch-moused examarch-features examarch-score

all: $(BINS)

examarch-moused: examarch-moused.c
	$(CC) $(CFLAGS) -o $@ $< $(LDFLAGS)

# feature extractor links the shared feature core
examarch-features: examarch-features.c features.c features.h
	$(CC) $(CFLAGS) -o $@ examarch-features.c features.c -lm $(LDFLAGS)

examarch-score: examarch-score.c features.c features.h iforest.c iforest.h
	$(CC) $(CFLAGS) -o $@ examarch-score.c features.c iforest.c -lm $(LDFLAGS)

install: all
	install -Dm755 examarch-moused   $(DESTDIR)$(PREFIX)/bin/examarch-moused
	install -Dm755 examarch-features $(DESTDIR)$(PREFIX)/bin/examarch-features
	install -Dm755 examarch-score    $(DESTDIR)$(PREFIX)/bin/examarch-score

# test helper: C scorer on raw feature rows (C-vs-sklearn equivalence check)
if_rowscore: ../tools/if_rowscore.c iforest.c iforest.h features.c features.h
	$(CC) $(CFLAGS) -o $@ ../tools/if_rowscore.c iforest.c features.c -lm $(LDFLAGS)

clean:
	rm -f $(BINS) if_rowscore *.o

.PHONY: all install clean
