CXX ?= g++
BASE = -std=c++17 -Wall -Wextra -Wpedantic -pthread -Isrc
OPT = -O3 -DNDEBUG
.PHONY: all check clean
all: build/bench build/stress
build:
	mkdir -p build
build/bench: src/bench.cpp src/table.hpp src/events.hpp | build
	$(CXX) $(BASE) $(OPT) $< -o $@
build/stress: tests/stress.cpp src/table.hpp | build
	$(CXX) $(BASE) -O2 -g $< -o $@
build/stress-tsan: tests/stress.cpp src/table.hpp | build
	$(CXX) $(BASE) -O1 -g -fno-omit-frame-pointer -fsanitize=thread $< -o $@
check: build/stress
	./build/stress 4 4 10000 4320
clean:
	rm -f build/bench build/stress build/stress-tsan
