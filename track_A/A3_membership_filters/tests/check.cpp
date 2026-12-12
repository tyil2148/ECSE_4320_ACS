#include "filters.hpp"
#include <iostream>
#include <random>
#include <cassert>
#include <cmath>
using namespace amf;
int main() {
    std::mt19937_64 gen(305);
    for (unsigned w=1;w<=16;++w) {
        Packed p(2053,w);
        Keys ref(2053);
        for (unsigned k=0;k<50000;++k) {
            auto i=gen()%ref.size();
            p.set(i,ref[i]=gen()&((1ULL<<w)-1));
        }
        for (size_t i=0;i<ref.size();++i) assert(p.get(i)==ref[i]);
    }
    Keys keys;
    for (unsigned i=0;i<18000;++i) keys.push_back(mix(i));
    Bloom b(keys.size(),11,7,123);
    for (auto k:keys) b.insert(k);
    for (auto k:keys) assert(b.contains(k));
    for (unsigned w : {5,7,8,10,12,16}) {
        XorFilter x(keys,w,123);
        for (auto k:keys) assert(x.contains(k));
        unsigned fp=0;
        for (unsigned i=0;i<200000;++i) fp+=x.contains(mix(i+keys.size()));
        double expected=200000.0/(1u<<w);
        assert(std::abs(fp-expected)<8*std::sqrt(expected)+5);
    }
    bool rejected=false;
    try { XorFilter bad({55,55},8,7,2); }
    catch (const std::runtime_error &) { rejected=true; }
    assert(rejected);
    for (unsigned w : {8,10,12,13,16}) {
        Cuckoo c(20024,w,123);
        for (auto k:keys) assert(c.insert(k));
        assert(c.kicks>0);
        for (auto k:keys) assert(c.contains(k));
        for (size_t i=0;i<keys.size();i+=2) assert(c.erase(keys[i]));
        for (size_t i=1;i<keys.size();i+=2) assert(c.contains(keys[i]));
        for (size_t i=1;i<keys.size();i+=2) assert(c.erase(keys[i]));
        assert(c.size()==0);
        for (auto k:keys) assert(!c.contains(k));
    }
    // Find a false positive: deleting it would erase someone else's fingerprint.
    Cuckoo tiny(8,8,999);
    assert(tiny.insert(0));
    u64 alias=1;
    while (alias<100000 && !tiny.contains(alias)) ++alias;
    assert(alias<100000);
    Cuckoo unsafe=tiny;
    assert(unsafe.erase(alias) && !unsafe.contains(0));
    assert(tiny.insert(alias) && tiny.erase(alias) && tiny.contains(0));
    for (u64 i=1;i<=7;++i) assert(tiny.insert(i));
    Cuckoo saved=tiny;
    assert(!tiny.insert(800) && tiny.size()==8 && tiny.kicks==500 && tiny.failures==1);
    for (u64 i=0;i<100000;++i) assert(tiny.contains(i)==saved.contains(i));
    for (u64 i=0;i<8;++i) assert(tiny.erase(i));
    assert(tiny.size()==0);
    std::cout<<"PASS: packing, Bloom membership, XOR peel and FPR, Cuckoo eviction, "
                "deletion, aliasing and rollback\n";
}
