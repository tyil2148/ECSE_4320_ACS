#pragma once
#include <vector>

struct CSR {
    std::vector<int> row, col;
    std::vector<float> value;
};

struct Case {
    int m, k, n;
    bool sparse, simd, column;
    int threads, tile;
};

CSR compress(const std::vector<float>& a, int m, int k);
void multiply(const Case& s, const std::vector<float>& a, const CSR& csr,
              const std::vector<float>& b, std::vector<float>& c);
