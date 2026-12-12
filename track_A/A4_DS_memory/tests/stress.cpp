#include "table.hpp"
#include <iostream>
#include <random>
#include <thread>
#include <map>
#include <pthread.h>
using namespace a4;
using Model=std::map<Key,Value>;
void check(bool good,const char *why) { if(!good) throw std::runtime_error(why); }
Reply reference(Model& m, Request q) {
    auto it=m.find(q.key);
    switch(q.op) {
        case Op::Insert: return {m.emplace(q.key,q.value).second,0};
        case Op::Erase: return {m.erase(q.key)!=0,0};
        case Op::Find: if(it!=m.end()) return {true,it->second}; break;
        case Op::Update: if(it!=m.end()){ it->second=q.value; return {true,0}; } break;
    }
    return {false,0};
}
template<class F> void together(int n,F fn) {
    pthread_barrier_t start;
    check(!pthread_barrier_init(&start,nullptr,n),"barrier");
    std::vector<std::thread> pool;
    for(int i=0;i<n;i++) pool.emplace_back([&,i]{pthread_barrier_wait(&start); fn(i);});
    for(auto& t:pool) t.join();
    pthread_barrier_destroy(&start);
}
template<class T> void unit(int n){
    T a(1);
    check(!a.find(0).ok && !a.erase(0) && !a.update(0,3),"absent key");
    check(a.insert(0,0) && !a.insert(0,1) && a.find(0)==Reply{true,0},"duplicate");
    check(a.insert(UINT32_MAX,UINT64_MAX) && a.erase(0) &&
          a.find(UINT32_MAX)==Reply{true,UINT64_MAX},"collision");
    check(a.update(UINT32_MAX,8) && a.find(UINT32_MAX)==Reply{true,8},"update");
    std::vector<int> won(n);
    together(n,[&](int i){won[i]=a.insert(17,100+i);});
    check(std::count(won.begin(),won.end(),1)==1,"duplicate winners");
    check(a.find(17)==Reply{true,Value(100+(std::find(won.begin(),won.end(),1)-won.begin()))},"wrong winner");
    together(n,[&](int i){won[i]=a.erase(17);});
    check(std::count(won.begin(),won.end(),1)==1 && !a.find(17).ok,"erase winners");
}
// Shared keys have nondeterministic legal orders. Record each stripe's actual
// order while locked. Different stripes operate on disjoint sets of keys.
template<std::size_t L>
void shared(int n,int count,std::uint64_t seed,bool collide) {
    Table<L> a(collide?1:1024);
    const unsigned domain=collide?32:4096;
    Model m;
    for(Key k=0;k<domain;k+=2) { a.insert(k,k); m.emplace(k,k); }
    std::vector<std::vector<Request>> work(n);
    std::vector<std::vector<std::pair<Request,Reply>>> logs(L);
    std::vector<std::size_t> sizes(L);
    for(int i=0;i<n;++i){
        std::mt19937_64 rng(mix(seed+i));
        for(int j=0;j<count;++j){
            Request q{Op(rng()%4),Key(rng()%((rng()%2)?8:domain)),rng()};
            work[i].push_back(q);
            ++sizes[a.stripe(q.key)];
        }
    }
    for(unsigned s=0;s<L;s++) logs[s].reserve(sizes[s]);
    together(n,[&](int i){
        for(auto q:work[i]){
            if((q.value&127)==0) std::this_thread::yield();
            a.apply(q,[&](Request x,Reply r){logs[a.stripe(x.key)].emplace_back(x,r);});
        }
    });
    for(unsigned s=0;s<L;++s) {
        check(logs[s].size()==sizes[s],"dropped operation");
        for(auto& e:logs[s]) check(reference(m,e.first)==e.second,"shared reply mismatch");
    }
    check(a.snapshot()==std::vector<Entry>(m.begin(),m.end()),"shared state mismatch");
}
// No instrumentation on this path. All keys collide in a small set of
// buckets, but a key belongs to one worker so its expected order is known.
template<class T> void independent(int n,int count,std::uint64_t seed) {
    T a(64);
    std::vector<Model> models(n);
    std::vector<int> good(n,1);
    together(n,[&](int i){
        std::mt19937_64 rng(mix(seed+i));
        for(int j=0;j<count;j++){
            Request q{Op(rng()%4),Key(i+n*(rng()%128)),rng()};
            if(!(a.apply(q)==reference(models[i],q))) good[i]=0;
        }
    });
    Model total;
    for(int i=0;i<n;i++){
        check(good[i],"independent reply mismatch");
        total.insert(models[i].begin(),models[i].end());
    }
    check(a.snapshot()==std::vector<Entry>(total.begin(),total.end()),"independent state mismatch");
}
int main(int argc,char** argv) try {
    if(argc!=5) throw std::runtime_error("usage: stress THREADS ROUNDS OPS_PER_THREAD SEED");
    int n=std::stoi(argv[1]), rounds=std::stoi(argv[2]), count=std::stoi(argv[3]);
    auto seed=std::stoull(argv[4]);
    check(n>0&&n<=128&&count>0&&rounds>0,"invalid size");
    unit<Global>(n); unit<Striped>(n);
    for(int r=0;r<rounds;r++) {
        auto s=mix(seed+r);
        std::cout<<"round="<<r<<" seed="<<s<<" threads="<<n<<" per_worker="<<count<<std::endl;
        shared<1>(n,count,s,r%2); shared<256>(n,count,s,r%2);
        independent<Global>(n,count,s); independent<Striped>(n,count,s);
    }
    std::cout<<"PASS global and striped: API, same-key races, replay, independent, snapshots\n";
} catch(const std::exception& e){ std::cerr<<"FAIL "<<e.what()<<"\n";return 1; }
