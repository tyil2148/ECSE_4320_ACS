#include "kernels.hpp"
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <iomanip>
#include <immintrin.h>
#include <iostream>
#include <limits>
#include <numeric>
#include <omp.h>
#include <random>
#include <sched.h>
#include <stdexcept>
#include <string>
#include <vector>

using Clock = std::chrono::steady_clock;
using Vec = std::vector<float>;
struct Data { Vec a,b,c; CSR csr; int active; };

static int integer(const char* arg, int low, int high) {
    size_t used = 0;
    long long x = std::stoll(arg, &used);
    if (arg[used] || x < low || x > high) throw std::runtime_error("integer outside allowed range");
    return static_cast<int>(x);
}
static double real(const char* arg, double low, double high) {
    size_t used = 0;
    double x = std::stod(arg, &used);
    if (arg[used] || !std::isfinite(x) || x < low || x > high)
        throw std::runtime_error("real outside allowed range");
    return x;
}
static bool choice(const std::string& x, const char* first, const char* second) {
    if (x == first) return true;
    if (x == second) return false;
    throw std::runtime_error("unrecognized argument: "+x);
}

Data generate(const Case& s, double density, bool band, int seed) {
    const int64_t cells = int64_t(s.m)*s.k;
    if (std::max({cells, int64_t(s.m)*s.n, int64_t(s.k)*s.n}) > 500000000)
        throw std::runtime_error("matrix exceeds supported index range");
    const int64_t total = std::llround(cells*density);
    Data d{Vec(cells),Vec(s.k*s.n),Vec(s.m*s.n),{},0};
    std::mt19937 pattern(seed), values(seed+1u), bgen(seed+2u);
    std::uniform_real_distribution<float> dist(-1,1);
    std::vector<int> columns(s.k);
    std::iota(columns.begin(),columns.end(),0);
    std::vector<bool> active(s.k);
    for (int i=0; i<s.m; ++i) {
        int count = (i+1)*total/s.m - i*total/s.m;
        if (!band) std::shuffle(columns.begin(),columns.end(),pattern);
        for (int q=0; q<count; ++q) {
            int p = band ? (int(int64_t(i)*s.k/s.m)+q)%s.k : columns[q];
            float x = dist(values);
            d.a[i*s.k+p] = x == 0 ? 0.5f : x;
            active[p] = true;
        }
    }
    d.active = std::count(active.begin(),active.end(),true);
    for (int p=0; p<s.k; ++p)
        for (int j=0; j<s.n; ++j) d.b[s.column ? j*s.k+p : p*s.n+j] = dist(bgen);
    d.csr = compress(d.a,s.m,s.k);
    if (d.csr.row.back() != total) throw std::runtime_error("unexpected nnz");
    return d;
}

double check(const Case& s, const Data& d, bool full) {
    // Reference traverses logical A and B directly and accumulates in FP64.
    int count = full ? s.m*s.n : std::min(24,s.m*s.n);
    std::mt19937 select(117);
    std::uniform_int_distribution<int> index(0,s.m*s.n-1);
    double worst = 0;
    for (int t=0; t<count; ++t) {
        int x = full ? t : (t==0 ? 0 : t==1 ? s.m*s.n-1 : index(select));
        int i=x/s.n, j=x%s.n;
        double expected=0, magnitude=0;
        for (int p=0; p<s.k; ++p) {
            double term=double(d.a[i*s.k+p])*d.b[s.column ? j*s.k+p : p*s.n+j];
            expected+=term;
            magnitude+=std::abs(term);
        }
        double got=d.c[s.column ? j*s.m+i : x];
        double err=std::abs(got-expected);
        // Conservative forward-error allowance for at most 2*k FP32 operations.
        double eps=std::numeric_limits<float>::epsilon()/2.0;
        double bound=1e-6+(2*s.k*eps)/(1-2*s.k*eps)*magnitude;
        if (!std::isfinite(got) || err>bound)
            throw std::runtime_error("reference mismatch at "+std::to_string(i)+","+std::to_string(j));
        worst=std::max(worst,err);
    }
    return worst;
}

template<class F> std::pair<double,int> sample(F run, double ms) {
    int reps=0;
    auto start=Clock::now();
    double elapsed;
    do {
        run();
        ++reps;
        elapsed=std::chrono::duration<double>(Clock::now()-start).count();
    } while (elapsed*1000<ms);
    return {elapsed/reps,reps};
}

void test() {
    // Explicitly check CSR row boundaries, column order and stored values.
    CSR special=compress({0,0,0, 2,0,-3, 0,0,0, 0,4,0},4,3);
    if (special.row!=std::vector<int>{0,0,2,2,3} || special.col!=std::vector<int>{0,2,1}
            || special.value!=Vec{2,-3,4}) throw std::runtime_error("CSR structure failed");
    int cases=0;
    for (auto dims : std::vector<std::vector<int>>{{1,1,1},{3,7,5},{11,67,19},{9,5,32}})
        for (double density : {0.,0.07,0.53,1.})
            for (bool band : {false,true}) for (bool col : {false,true}) {
                Case s{dims[0],dims[1],dims[2],false,false,col,1,0};
                auto d=generate(s,density,band,911);
                for (bool sparse : {false,true}) for (bool simd : {false,true}) {
                    if (col && simd) continue;
                    s.sparse=sparse; s.simd=simd;
                    for (int threads : {1,3}) for (int tile : {0,8,13,64}) {
                        s.threads=threads; s.tile=tile;
                        std::fill(d.c.begin(),d.c.end(),std::numeric_limits<float>::quiet_NaN());
                        multiply(s,d.a,d.csr,d.b,d.c);
                        check(s,d,true);
                        ++cases;
                    }
                }
            }
    std::cout<<"PASS "<<cases<<" full-matrix comparisons and explicit CSR structure check\n";
}

__attribute__((noinline)) void triad(Vec& dst, const Vec& b, const Vec& c, int nt) {
    const int size=dst.size();
    #pragma omp parallel for schedule(static) num_threads(nt) if(nt>1)
    for (int i=0; i<size; i+=8) {
        auto x=_mm256_loadu_ps(b.data()+i);
        auto y=_mm256_loadu_ps(c.data()+i);
        _mm256_storeu_ps(dst.data()+i,_mm256_fmadd_ps(_mm256_set1_ps(3),x,y));
    }
}

int main(int argc, char** argv) try {
    omp_set_dynamic(0);
    std::cout<<std::setprecision(17);
    if (argc==2 && std::string(argv[1])=="test") { test(); return 0; }
    if (argc==3 && std::string(argv[1])=="placement") {
        int nt=integer(argv[2],1,256);
        std::vector<int> cpus(nt,-1);
        #pragma omp parallel num_threads(nt)
        {
            cpus[omp_get_thread_num()]=sched_getcpu();
        }
        for (int i=0; i<nt; ++i) std::cout<<(i ? "," : "")<<cpus[i];
        std::cout<<"\n";
        return 0;
    }
    if (argc==5 && std::string(argv[1])=="bw") {
        int nt=integer(argv[2],1,256), mib=integer(argv[3],1,512);
        double ms=real(argv[4],0,60000);
        int n=mib*262144;  // n FP32 elements per array
        Vec a(n),b(n,2),c(n,1);
        triad(a,b,c,nt);
        auto [sec,reps]=sample([&]{triad(a,b,c,nt);},ms);
        if (!std::all_of(a.begin(),a.end(),[](float x){return x==7;}))
            throw std::runtime_error("triad validation failed");
        std::cout<<sec<<","<<reps<<","<<12.0*n/sec/1e9<<"\n";
        return 0;
    }
    if (argc!=14 || std::string(argv[1])!="case")
        throw std::runtime_error("expected case M K N density pattern format mode threads layout tile seed ms; or bw threads MiB ms; or test");
    Case s{};
    s.m=integer(argv[2],1,1000000); s.k=integer(argv[3],1,1000000); s.n=integer(argv[4],1,1000000);
    double density=real(argv[5],0,1);
    bool band=choice(argv[6],"band","random");
    bool conversion=std::string(argv[7])=="convert";
    if (!conversion) s.sparse=choice(argv[7],"csr","dense");
    s.simd=choice(argv[8],"simd","scalar");
    s.threads=integer(argv[9],1,256); s.column=choice(argv[10],"col","row");
    s.tile=integer(argv[11],0,1000000);
    if (s.simd && s.column) throw std::runtime_error("packed kernel requires row-major B/C");
    int seed=integer(argv[12],0,2000000000);
    double ms=real(argv[13],0,60000);
    auto d=generate(s,density,band,seed);
    double err=0,sec=0;
    int reps=0;
    if (conversion) {
        // Time construction only. Release the prior allocation outside the interval.
        double total=0;
        do {
            auto start=Clock::now();
            CSR fresh=compress(d.a,s.m,s.k);
            total+=std::chrono::duration<double>(Clock::now()-start).count();
            if (fresh.row!=d.csr.row || fresh.col!=d.csr.col || fresh.value!=d.csr.value)
                throw std::runtime_error("conversion mismatch");
            ++reps;
        } while (total*1000<ms);
        sec=total/reps;
    } else {
        auto run=[&]{multiply(s,d.a,d.csr,d.b,d.c);};
        run();
        auto result=sample(run,ms);
        sec=result.first; reps=result.second;
        err=check(s,d,false);
    }
    std::cout<<d.csr.row.back()<<","<<d.active<<","<<sec<<","<<reps<<","<<err<<"\n";
    return 0;
} catch (const std::exception& ex) {
    std::cerr<<ex.what()<<"\n"; return 1;
}
