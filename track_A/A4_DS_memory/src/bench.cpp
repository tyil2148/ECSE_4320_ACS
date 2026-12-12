#include "table.hpp"
#include "events.hpp"
#include <atomic>
#include <chrono>
#include <cmath>
#include <iostream>
#include <iomanip>
#include <memory>
#include <numeric>
#include <pthread.h>
#include <random>
#include <sstream>
#include <thread>
using namespace a4;
using Clock=std::chrono::steady_clock;
using U=std::uint64_t;
U now_ns(){return std::chrono::duration_cast<std::chrono::nanoseconds>(
    Clock::now().time_since_epoch()).count();}
void require(bool ok,const char* msg){if(!ok)throw std::runtime_error(msg);}
struct Config {
    std::string design,work;
    U keys,ops,seed;
    std::vector<int> cpus;
    int workers() const {return int(cpus.size());}
};
struct alignas(64) Stats {
    U start=0,end=0,checksum=0,errors=0;
    std::vector<U> latency;
    int affinity_error=0;
    Counters pmu;
};
struct Barrier {
    pthread_barrier_t b;
    explicit Barrier(int n){require(!pthread_barrier_init(&b,nullptr,n),"barrier");}
    ~Barrier(){pthread_barrier_destroy(&b);}
    void wait(){pthread_barrier_wait(&b);}
};
// Threads persist across insert batches. Setup and warm-up are outside
// both the wall-time interval and the counters. The controller is a peer
// only at the ready/done barriers, never a participant in the workload.
template<class Setup,class Body>
void measure(const Config& c,U batches,U batch_ops,U buckets,Setup setup,Body body) {
    const int p=c.workers();
    Barrier ready(p+1),go(p),done(p+1);
    std::vector<Stats> stat(p);
    std::vector<std::thread> workers;
    for(int i=0;i<p;i++) workers.emplace_back([&,i]{
        Stats& s=stat[i];
        cpu_set_t set; CPU_ZERO(&set); CPU_SET(c.cpus[i],&set);
        s.affinity_error=pthread_setaffinity_np(pthread_self(),sizeof set,&set);
        s.latency.reserve(c.ops/(64*p)+batches+64);
        s.pmu.init();
        for(U j=0;j<=batches;j++){
            ready.wait();
            go.wait();
            if(j) s.pmu.start();
            s.start=now_ns();
            body(s,i,j,batch_ops*i/p,batch_ops*(i+1)/p);
            s.end=now_ns();
            if(j) s.pmu.stop();
            done.wait();
        }
        s.pmu.finish();
    });
    U elapsed=0;
    for(U j=0;j<=batches;j++){
        setup(j);
        ready.wait(); done.wait();
        U first=UINT64_MAX,last=0;
        for(auto& s:stat){first=std::min(first,s.start);last=std::max(last,s.end);}
        if(j) elapsed+=last-first;
    }
    for(auto& t:workers)t.join();
    U checksum=0;
    std::vector<U> lat;
    for(auto& s:stat){
        require(!s.affinity_error,"worker affinity failed");
        require(!s.errors,"unexpected operation failure");
        lat.insert(lat.end(),s.latency.begin(),s.latency.end()); checksum+=s.checksum;
    }
    require(elapsed>0,"empty measurement");
    std::sort(lat.begin(),lat.end());
    auto percentile=[&](int q){return lat.empty() ? std::string("null") :
        std::to_string(lat[(q*lat.size()+99)/100-1]);};
    std::cout<<std::setprecision(15)<<"{\"ops\":"<<batches*batch_ops
        <<",\"batches\":"<<batches<<",\"buckets\":"<<buckets
        <<",\"elapsed_ns\":"<<elapsed<<",\"checksum\":"<<checksum
        <<",\"samples\":"<<lat.size()<<",\"p95_ns\":"<<percentile(95)
        <<",\"p99_ns\":"<<percentile(99);
    for(int k=0;k<4;k++){
        double sum=0,frac=1;
        std::string error;
        for(auto& s:stat){
            auto& e=s.pmu.events[k]; sum+=e.count;
            frac=std::min(frac,e.min_fraction);
            if(!e.error.empty())error=e.error;
        }
        std::cout<<",\""<<names[k]<<"\":";
        if(error.empty())std::cout<<sum; else std::cout<<"null";
        std::cout<<",\""<<names[k]<<"_status\":\""<<(error.empty()?"ok":error)<<"\""
                 <<",\""<<names[k]<<"_coverage\":";
        if(error.empty())std::cout<<frac; else std::cout<<"null";
    }
    std::cout<<"}\n";
}
template<class T> void table_run(const Config& c) {
    const bool insert=c.work=="insert";
    const U n=c.keys,batch=insert?n:c.ops,batches=insert?(c.ops+n-1)/n:1;
    U buckets=1;
    while(buckets<n)buckets*=2;
    std::unique_ptr<T> table;
    std::mt19937_64 rng(c.seed);
    struct Item { Request q; bool sample; };
    std::vector<Item> trace(batch*batches);
    // Exact ratios over the complete trace. Each insert batch is a fresh
    // random permutation. Seed and operations do not depend on design or p.
    U writes=c.work=="update"?batch*8/10:(c.work=="mixed"||c.work=="hot"?batch*3/10:0);
    for(U j=0;j<batches;++j){
        auto first=trace.begin()+j*batch;
        for(U k=0;k<batch;k++){
            Key key=insert?Key(k):Key(rng()%n);
            if(c.work=="hot" && k%10<9) key=Key(rng()%16);
            first[k]={{insert?Op::Insert:(k<writes?Op::Update:Op::Find),key,rng()},false};
        }
        std::shuffle(first,first+batch,rng);
    }
    for(U k=0;k<trace.size();k+=128) trace[k+rng()%std::min<U>(128,trace.size()-k)].sample=true;
    auto setup=[&](U j){
        if(insert||j==0) table=std::make_unique<T>(buckets);
        if(!insert&&j==0)
            for(Key k=0;k<n;k++) require(table->insert(k,mix(k)),"prefill");
    };
    auto body=[&](Stats& s,int,U j,U lo,U hi){
        U sum=0,errors=0;
        const U base=j?(j-1)*batch:0;
        if(!j) hi=std::min(hi,lo+std::max<U>(1000,50000/c.workers()));
        for(U k=lo;k<hi;k++){
            const Item &item=trace[base+k];
            bool sample=j&&item.sample;
            U t=sample?now_ns():0;
            Reply r=(!j && !insert)?table->find(item.q.key):table->apply(item.q);
            if(sample)s.latency.push_back(now_ns()-t);
            sum+=r.value; errors+=!r.ok;
        }
        s.checksum+=sum; s.errors+=errors;
    };
    measure(c,batches,batch,buckets,setup,body);
    auto contents=table->snapshot();
    require(contents.size()==n,"final size");
    for(U i=0;i<n;i++)require(contents[i].first==i,"key set");
}
struct Packed {std::atomic<U> v{0};};
struct alignas(64) Padded {std::atomic<U> v{0};};
static_assert(sizeof(Packed)==8 && sizeof(Padded)==64 && std::atomic<U>::is_always_lock_free);
template<class Slot> void counter_run(const Config& c) {
    alignas(64) Slot slots[128];
    auto setup=[&](U){ for(auto& s:slots)s.v.store(0,std::memory_order_relaxed); };
    auto body=[&](Stats&,int i,U j,U lo,U hi){
        if(!j) hi=std::min(hi,lo+50000);
        for(U k=lo;k<hi;k++) slots[i].v.fetch_add(1,std::memory_order_relaxed);
    };
    measure(c,1,c.ops,0,setup,body);
    for(int i=0;i<c.workers();i++)
        require(slots[i].v.load()==c.ops*(i+1)/c.workers()-c.ops*i/c.workers(),"lost increments");
}
int main(int argc,char** argv) try {
    require(argc==7,"usage: bench DESIGN WORKLOAD KEYS OPS SEED CPU_LIST");
    Config c{argv[1],argv[2],std::stoull(argv[3]),std::stoull(argv[4]),std::stoull(argv[5]),{}};
    std::stringstream ids(argv[6]); std::string id;
    while(std::getline(ids,id,',')){
        int cpu=std::stoi(id);
        require(cpu>=0&&cpu<CPU_SETSIZE,"bad cpu"); c.cpus.push_back(cpu);
    }
    require(c.workers()>=1 && c.workers()<=128 && c.ops>=1000 && c.ops<=1000000000 &&
            c.ops%10==0,"invalid thread or operation count");
    if(c.work=="counter"){
        if(c.design=="packed") counter_run<Packed>(c);
        else if(c.design=="padded") counter_run<Padded>(c);
        else require(false,"invalid layout");
    } else {
        require(c.keys>=16&&c.keys<=10000000,"invalid key count");
        require(c.work=="lookup"||c.work=="insert"||c.work=="mixed"||
                c.work=="hot"||c.work=="update","invalid workload");
        if(c.design=="global")table_run<Global>(c);
        else if(c.design=="striped")table_run<Striped>(c);
        else require(false,"invalid design");
    }
} catch(const std::exception& e) { std::cerr<<e.what()<<"\n"; return 1; }
