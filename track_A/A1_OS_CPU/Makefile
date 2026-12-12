ifeq ($(origin CC), default)
CC = gcc
endif
BUILD ?= build
CFLAGS = -O3 -march=native -std=c11 -Wall -Wextra -Wpedantic -pthread
.PHONY: all check
all: $(BUILD)/bench

$(BUILD)/bench: src/bench.c src/scan.c src/scan.h
	mkdir -p "$(BUILD)"
	$(CC) $(CFLAGS) -fno-lto src/bench.c src/scan.c -o "$@"

check: $(BUILD)/bench
	"$(BUILD)/bench" --self-test

.PHONY: print-flags
print-flags:
	@echo $(CFLAGS) -fno-lto

.PHONY: verify
verify: check
	python3 -m unittest discover -s tests -v
