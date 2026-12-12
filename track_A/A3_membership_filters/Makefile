CXX ?= g++
FLAGS = -std=c++17 -Wall -Wextra -Wpedantic -fopenmp -Isrc
OPT = -O3 -march=native
.PHONY: all test sanitize clean
all: build/bench
build:
	mkdir -p build
build/bench: src/bench.cpp src/filters.hpp Makefile | build
	$(CXX) $(FLAGS) $(OPT) $< -o $@
build/check: tests/check.cpp src/filters.hpp Makefile | build
	$(CXX) $(FLAGS) $(OPT) $< -o $@
test: build/check
	./build/check
sanitize: | build
	$(CXX) $(FLAGS) -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer -no-pie tests/check.cpp -o build/sanitize
	./build/sanitize
clean:
	rm -f build/bench build/check build/sanitize
