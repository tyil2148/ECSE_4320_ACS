#include "kernels.hpp"
#include <algorithm>
#include <immintrin.h>

CSR compress(const std::vector<float>& a, int m, int k) {
    CSR s;
    s.row.resize(m + 1);
    // A counting pass allows exact allocation before the ordered fill pass.
    for (int i = 0; i < m; ++i) {
        int count = 0;
        for (int p = 0; p < k; ++p) count += a[i*k+p] != 0.0f;
        s.row[i+1] = s.row[i] + count;
    }
    s.col.resize(s.row.back());
    s.value.resize(s.row.back());
    for (int i = 0; i < m; ++i) {
        int pos = s.row[i];
        for (int p = 0; p < k; ++p) {
            float value = a[i*k+p];
            if (value != 0.0f) {
                s.col[pos] = p;
                s.value[pos++] = value;
            }
        }
    }
    return s;
}

// All variants form the same row update. Scalar builds disable automatic
// vectorization; only this explicit branch uses packed FP32 arithmetic.
template<bool Packed, bool Column>
inline void update(float value, const float* b, float* c, int j0, int end,
                   int ldb, int ldc) {
    int j = j0;
    if constexpr (Packed) {
        const __m256 v = _mm256_set1_ps(value);
        for (; j+8 <= end; j+=8) {
            __m256 x = _mm256_loadu_ps(b+j);
            __m256 y = _mm256_loadu_ps(c+j);
            _mm256_storeu_ps(c+j, _mm256_fmadd_ps(v, x, y));
        }
    }
    for (; j < end; ++j)
        c[Column ? j*ldc : j] += value * b[Column ? j*ldb : j];
}

template<bool Sparse, bool Packed, bool Column>
void kernel(const Case& s, const float* a, const CSR& csr,
            const float* b, float* c) {
    const int width = s.tile ? s.tile : s.n;
    const int depth = s.tile ? 64 : s.k;
    // Assign complete four-row blocks, including the last partial block.
    // Only one worker owns each C element for its entire reduction.
    #pragma omp parallel for schedule(static) num_threads(s.threads) if(s.threads > 1)
    for (int ib = 0; ib < s.m; ib += 4) {
        int endi = std::min(ib+4, s.m);
        for (int i = ib; i < endi; ++i)
            for (int j = 0; j < s.n; ++j)
                c[Column ? j*s.m+i : i*s.n+j] = 0.0f;
        for (int jb = 0; jb < s.n; jb += width) {
            int endj = std::min(jb+width, s.n);
            if constexpr (Sparse) {
                for (int i = ib; i < endi; ++i) {
                    float* out = c + (Column ? i : i*s.n);
                    for (int q = csr.row[i]; q < csr.row[i+1]; ++q) {
                        int p = csr.col[q];
                        update<Packed,Column>(csr.value[q], b+(Column ? p : p*s.n),
                                              out, jb, endj, s.k, s.m);
                    }
                }
            } else {
                for (int kb = 0; kb < s.k; kb += depth) {
                    int endk = std::min(kb+depth, s.k);
                    for (int i = ib; i < endi; ++i) {
                        float* out = c + (Column ? i : i*s.n);
                        for (int p = kb; p < endk; ++p)
                            update<Packed,Column>(a[i*s.k+p], b+(Column ? p : p*s.n),
                                                  out, jb, endj, s.k, s.m);
                    }
                }
            }
        }
    }
}

void multiply(const Case& s, const std::vector<float>& a, const CSR& csr,
              const std::vector<float>& b, std::vector<float>& c) {
    if (s.column) {
        if (s.sparse) kernel<true,false,true>(s,a.data(),csr,b.data(),c.data());
        else kernel<false,false,true>(s,a.data(),csr,b.data(),c.data());
    } else if (s.simd) {
        if (s.sparse) kernel<true,true,false>(s,a.data(),csr,b.data(),c.data());
        else kernel<false,true,false>(s,a.data(),csr,b.data(),c.data());
    } else {
        if (s.sparse) kernel<true,false,false>(s,a.data(),csr,b.data(),c.data());
        else kernel<false,false,false>(s,a.data(),csr,b.data(),c.data());
    }
}
