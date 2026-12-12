#include "filters.hpp"
#include <chrono>
#include <fstream>
#include <iostream>
#include <iomanip>
#include <map>
#include <memory>
#include <numeric>
#include <random>
#include <string>
#include <sstream>
#include <omp.h>

using namespace amf;
using namespace std;
using Clock = chrono::steady_clock;
static double elapsed(Clock::time_point t) {
    return chrono::duration<double>(Clock::now()-t).count();
}
static void check(bool ok, const char *msg) {
    if (!ok) throw runtime_error(msg);
}
struct Config {
    string mode, kind, hist;
    size_t n, q, negatives, samples;
    unsigned param, probes, load, trial, max_threads, ms;
    u64 seed;
    u64 key(u64 id) const { return mix(id + mix(seed+step)); }
    u64 salt() const { return mix(seed+2*step); }
};
using Row = map<string,string>;
static void emit(const Row &row) {
    // One JSON object per measurement. Fields here have fixed safe names/values.
    cout << "{";
    bool comma=false;
    for (auto &kv : row) {
        if (comma) cout << ",";
        cout << '"' << kv.first << "\":\"" << kv.second << '"';
        comma=true;
    }
    cout << "}\n";
}
static string num(double v) {
    ostringstream s;
    s << setprecision(12) << v;
    return s.str();
}
static Row base(const Config &c) {
    return {{"filter",c.kind},{"n",to_string(c.n)},{"param",to_string(c.param)},
        {"probes",to_string(c.probes)},{"trial",to_string(c.trial)},{"seed",to_string(c.seed)}};
}
template<class Filter>
void validate(const Filter &f,const Keys &keys) {
    for (u64 k:keys) check(f.contains(k),"false negative");
}
template<class Filter>
u64 scan(const Filter &f, const Keys &q, int threads) {
    u64 hits=0;
    #pragma omp parallel for schedule(static) num_threads(threads) reduction(+:hits)
    for (size_t i=0; i<q.size(); ++i) hits+=f.contains(q[i]);
    return hits;
}
template<class Filter>
void lookup(const Config &c, const Filter &f, const Keys &keys, Row row) {
    validate(f,keys);
    u64 fp=0;
    // The top two ID bits separate the exact sets before the permutation.
    for (size_t i=0; i<c.negatives; ++i) fp+=f.contains(c.key((1ULL<<62)+i));
    row["bytes"]=to_string(f.bytes());
    row["bpe"]=num(8.*f.bytes()/c.n);
    row["fp"]=to_string(fp);
    row["negatives"]=to_string(c.negatives);
    row["fpr_pct"]=num(100.*fp/c.negatives);
    row["checked"]=to_string(keys.size());
    row["stage"]="build";
    emit(row);
    ofstream hist(c.hist);
    hist.exceptions(ios::failbit|ios::badbit);
    hist<<"negative_pct,ns,count\n";
    for (unsigned neg : {0u,50u,90u}) {
        // Same permutation, key choices and negative positions for each filter.
        mt19937_64 rng(mix(c.seed+neg+3*step));
        Keys queries(c.q);
        const size_t misses=c.q*neg/100;
        for (size_t i=0; i<c.q; ++i)
            queries[i]=i<misses ? c.key((2ULL<<62)+i) : keys[index_of(rng(),keys.size())];
        shuffle(queries.begin(),queries.end(),rng);
        auto reference=scan(f,queries,1);
        check(reference>=c.q-misses,"missing query hits");
        for (unsigned t=1; t<=(neg==90 ? c.max_threads : 1u); t*=2) {
            int workers=0;
            #pragma omp parallel num_threads(t)
            {
                #pragma omp single
                workers=omp_get_num_threads();
            }
            check(workers==int(t),"OpenMP worker count mismatch");
            check(scan(f,queries,t)==reference,"warmup mismatch");
            u64 hits=0, reps=0;
            auto start=Clock::now();
            double sec;
            do {
                hits+=scan(f,queries,t);
                ++reps;
                sec=elapsed(start);
            } while (sec*1000<c.ms);
            check(hits==reference*reps,"inconsistent lookup");
            Row r=base(c);
            r["stage"]="lookup";
            r["negative_pct"]=to_string(neg);
            r["threads"]=to_string(t);
            r["seconds"]=num(sec);
            r["passes"]=to_string(reps);
            r["queries"]=to_string(c.q*reps);
            r["hits"]=to_string(hits);
            r["mops"]=num(c.q*reps/(1e6*sec));
            if (t==1) {
                // Separate replay. Store one duration per sampled call, without
                // recording to a file or maintaining a histogram on the hot path.
                vector<long long> times(c.samples);
                u64 observed=0;
                size_t s=0;
                for (size_t i=0; i<c.q; ++i) {
                    if (s<c.samples && i==s*c.q/c.samples) {
                        auto a=Clock::now();
                        bool hit=f.contains(queries[i]);
                        asm volatile("" : "+r"(hit) :: "memory");
                        auto b=Clock::now();
                        times[s++]=chrono::duration_cast<chrono::nanoseconds>(b-a).count();
                        observed+=hit;
                    } else observed+=f.contains(queries[i]);
                }
                check(observed==reference && s==c.samples,"latency replay mismatch");
                sort(times.begin(),times.end());
                r["samples"]=to_string(s);
                for (int p : {50,95,99})
                    r["p"+to_string(p)+"_ns"]=to_string(times[(s*p+99)/100-1]);
                for (size_t i=0,j; i<s; i=j) {
                    j=i+1;
                    while (j<s && times[j]==times[i]) ++j;
                    hist<<neg<<','<<times[i]<<','<<j-i<<'\n';
                }
            }
            emit(r);
        }
    }
    hist.close();
}
static void primary(const Config &c) {
    Keys keys(c.n);
    for (size_t i=0; i<c.n; ++i) keys[i]=c.key(i);
    Row r=base(c);
    if (c.kind=="Bloom") {
        auto start=Clock::now();
        Bloom f(c.n,c.param,c.probes,c.salt());
        for (auto k:keys) f.insert(k);
        r["build_ms"]=num(elapsed(start)*1000);
        lookup(c,f,keys,r);
    } else if (c.kind=="XOR") {
        auto start=Clock::now();
        XorFilter f(keys,c.param,c.salt());
        r["build_ms"]=num(elapsed(start)*1000);
        r["attempts"]=to_string(f.attempts);
        lookup(c,f,keys,r);
    } else {
        // Always build a complete set. Report retries, including failed walks.
        auto start=Clock::now();
        unique_ptr<Cuckoo> f;
        unsigned attempt=0;
        u64 kicks=0, failures=0;
        for (;attempt<16; ++attempt) {
            f=make_unique<Cuckoo>((c.n*100+89)/90,c.param,c.salt()+step*attempt);
            for (auto k:keys) if (!f->insert(k)) break;
            kicks+=f->kicks;
            failures+=f->failures;
            if (f->size()==keys.size()) break;
        }
        double sec=elapsed(start);
        check(f->size()==keys.size(),"cannot build complete Cuckoo filter");
        r["build_ms"]=num(sec*1000);
        r["attempts"]=to_string(attempt+1);
        r["failures"]=to_string(failures);
        r["kicks"]=to_string(kicks);
        r["occupancy_pct"]=num(100.*c.n/f->capacity());
        lookup(c,*f,keys,r);
    }
}
static void updates(const Config &c) {
    // n denotes design capacity. Insert and delete from the same starting
    // state in separate experiments, with an absolute one-percent batch.
    size_t target=c.n*c.load/100, batch=c.n/100;
    Keys members, fresh(batch);
    members.reserve(target);
    for (size_t i=0;i<batch;++i) fresh[i]=c.key((3ULL<<62)+i);
    Row r=base(c);
    r["stage"]="update";
    r["load_pct"]=to_string(c.load);
    r["batch"]=to_string(batch);
    if (c.kind=="Bloom") {
        Bloom f(c.n,c.param,c.probes,c.salt());
        for (size_t i=0;i<target;++i) f.insert(c.key(i));
        auto start=Clock::now();
        for (auto key:fresh) f.insert(key);
        double sec=elapsed(start);
        r["insert_sec"]=num(sec);
        r["insert_mops"]=num(batch/(sec*1e6));
        r["start_keys"]=to_string(target);
        r["ok"]=to_string(batch);
        validate(f,fresh);
        for (size_t i=0;i<target;++i) check(f.contains(c.key(i)),"Bloom lost key");
    } else {
        Cuckoo f(c.n,c.param,c.salt());
        for (size_t i=0;i<target;++i) {
            auto key=c.key(i);
            if (f.insert(key)) members.push_back(key);
        }
        r["prefill_failures"]=to_string(f.failures);
        r["start_keys"]=to_string(f.size());
        r["occupancy_pct"]=num(100.*f.size()/f.capacity());
        validate(f,members);
        check(members.size()>=batch,"insufficient keys to delete");
        Keys removals=members;
        mt19937_64 rng(c.seed);
        shuffle(removals.begin(),removals.end(),rng);
        Cuckoo d=f;
        auto start=Clock::now();
        u64 removed=0;
        for (size_t i=0;i<batch;++i) removed+=d.erase(removals[i]);
        double del=elapsed(start);
        check(removed==batch && d.size()+batch==members.size(),"delete count mismatch");
        for (size_t i=batch;i<removals.size();++i)
            check(d.contains(removals[i]),"delete lost survivor");
        r["delete_sec"]=num(del);
        r["delete_mops"]=num(batch/(del*1e6));
        r["deleted"]=to_string(removed);
        vector<unsigned char> ok(batch);
        auto before=f.kicks;
        start=Clock::now();
        for (size_t i=0;i<batch;++i) ok[i]=f.insert(fresh[i]);
        double ins=elapsed(start);
        size_t accepted=accumulate(ok.begin(),ok.end(),size_t(0));
        check(f.size()==members.size()+accepted,"insert count mismatch");
        check(f.failures==target-members.size()+batch-accepted,"failures mismatch");
        validate(f,members);
        for (size_t i=0;i<batch;++i) if (ok[i]) check(f.contains(fresh[i]),"lost new key");
        r["insert_sec"]=num(ins);
        r["ok"]=to_string(accepted);
        r["insert_mops"]=num(accepted/(ins*1e6));
        r["attempt_mops"]=num(batch/(ins*1e6));
        r["failures"]=to_string(batch-accepted);
        r["fail_pct"]=num(100.*(batch-accepted)/batch);
        r["kicks"]=to_string(f.kicks-before);
        r["kicks_per_attempt"]=num(double(f.kicks-before)/batch);
    }
    emit(r);
}
int main(int argc, char **argv) try {
    check(argc==14,"expected mode filter n param probes load trial seed q negatives samples threads ms");
    Config c{};
    c.mode=argv[1]; c.kind=argv[2]; c.hist="latency.csv";
    c.n=stoull(argv[3]); c.param=stoul(argv[4]); c.probes=stoul(argv[5]);
    c.load=stoul(argv[6]); c.trial=stoul(argv[7]); c.seed=stoull(argv[8]);
    c.q=stoull(argv[9]); c.negatives=stoull(argv[10]); c.samples=stoull(argv[11]);
    c.max_threads=stoul(argv[12]); c.ms=stoul(argv[13]);
    check(c.kind=="Bloom"||c.kind=="Cuckoo"||c.kind=="XOR","bad filter");
    check(c.n>=1000 && c.n<=100000000 && c.param>0 && c.param<=32,"invalid size");
    check(c.q>=c.samples && c.samples && c.q%100==0 && c.negatives,"bad queries");
    check(c.max_threads>=1 && c.max_threads<=64,"bad threads");
    omp_set_dynamic(0);
    if (c.mode=="main") primary(c);
    else {
        check(c.mode=="update" && c.load>=10 && c.load<=99 && c.n%100==0 &&
              c.n%8==0 && c.kind!="XOR","invalid update");
        updates(c);
    }
    return 0;
} catch (const exception &e) {
    cerr << "benchmark failed: " << e.what() << '\n';
    return 1;
}
