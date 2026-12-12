CXX = g++
FLAGS = -O3 -std=c++17 -Wall -Wextra -Wpedantic -fopenmp -mavx2 -mfma -fno-tree-vectorize -ffp-contract=off
.PHONY: all test verify-isa clean
all: build/bench
build/bench: src/main.cpp src/kernels.cpp src/kernels.hpp Makefile
	mkdir -p build
	$(CXX) $(FLAGS) src/main.cpp src/kernels.cpp -o $@
test: build/bench
	./build/bench test
verify-isa: build/bench
	objdump -dC $< > build/disassembly.txt
	python3 scripts/verify_isa.py build/disassembly.txt
clean:
	rm -rf build
