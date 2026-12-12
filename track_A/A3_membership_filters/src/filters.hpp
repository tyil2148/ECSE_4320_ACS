#pragma once
#include <algorithm>
#include <array>
#include <cstdint>
#include <stdexcept>
#include <vector>

namespace amf {
using u64 = std::uint64_t;
using u32 = std::uint32_t;
using u16 = std::uint16_t;
using Keys = std::vector<u64>;

// SplitMix64 finalizer. Every step is bijective on 64-bit words.
inline u64 mix(u64 x) {
    x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9ULL;
    x = (x ^ (x >> 27)) * 0x94d049bb133111ebULL;
    return x ^ (x >> 31);
}
constexpr u64 step = 0x9e3779b97f4a7c15ULL;
inline u64 index_of(u64 x, u64 n) {
    return (static_cast<__uint128_t>(x) * n) >> 64;
}

// Bit-packed unsigned integers, including fields straddling word boundaries.
class Packed {
    unsigned width;
    u64 mask;
    Keys data;
public:
    Packed(size_t n, unsigned w) : width(w), mask(0) {
        if (w < 1 || w > 16) throw std::invalid_argument("invalid width");
        mask = (1ULL << w) - 1;
        data.resize((n*w + 63)/64);
    }
    u16 get(size_t i) const {
        size_t pos = i*width, j = pos/64;
        unsigned s = pos%64;
        u64 x = data[j] >> s;
        if (s + width > 64) x |= data[j+1] << (64-s);
        return x & mask;
    }
    void set(size_t i, u64 v) {
        size_t pos = i*width, j = pos/64;
        unsigned s = pos%64;
        v &= mask;
        data[j] = (data[j] & ~(mask << s)) | (v << s);
        if (s + width > 64) {
            unsigned r = 64-s;
            data[j+1] = (data[j+1] & ~(mask >> r)) | (v >> r);
        }
    }
    size_t bytes() const { return data.capacity()*sizeof(u64); }
};

class Bloom {
    struct alignas(64) Block { u64 words[8]{}; };
    static_assert(sizeof(Block)==64);
    std::vector<Block> table;
    u64 seed;
    unsigned k;
public:
    Bloom(size_t n, unsigned bpe, unsigned probes, u64 salt)
        : table((n*bpe+511)/512), seed(salt), k(probes) {
        if (table.empty() || !k) throw std::invalid_argument("empty bloom");
    }
    void insert(u64 key) {
        u64 h = mix(key ^ seed);
        auto &b = table[index_of(h,table.size())];
        for (unsigned i=1; i<=k; ++i) {
            unsigned bit = mix(h+i*step) & 511;
            b.words[bit/64] |= 1ULL << (bit%64);
        }
    }
    bool contains(u64 key) const {
        u64 h = mix(key ^ seed);
        const auto &b = table[index_of(h,table.size())];
        for (unsigned i=1; i<=k; ++i) {
            unsigned bit = mix(h+i*step) & 511;
            if (!(b.words[bit/64] & (1ULL << (bit%64)))) return false;
        }
        return true;
    }
    size_t bytes() const { return sizeof(*this)+table.capacity()*sizeof(Block); }
};

class XorFilter {
    u32 span;
    Packed values;
    u64 seed = 0;
    unsigned mask;
    bool ready = false;
    std::array<u32,3> locations(u64 h) const {
        return {u32(index_of(h,span)), u32(span+index_of(mix(h+step),span)),
                u32(2*span+index_of(mix(h+2*step),span))};
    }
    u16 fingerprint(u64 h) const { return mix(h+3*step) & mask; }
    bool peel(const Keys &keys) {
        const size_t m = 3ULL*span;
        std::vector<u32> degree(m), queue, order;
        Keys parity(m), edges;
        queue.reserve(m);
        order.reserve(keys.size());
        edges.reserve(keys.size());
        for (auto key : keys) {
            auto h = mix(key ^ seed);
            for (auto i : locations(h)) { ++degree[i]; parity[i] ^= h; }
        }
        for (u32 i=0; i<m; ++i) if (degree[i]==1) queue.push_back(i);
        while (!queue.empty()) {
            auto i = queue.back();
            queue.pop_back();
            if (degree[i]!=1) continue;
            u64 h = parity[i];
            edges.push_back(h);
            order.push_back(i);
            for (auto j : locations(h)) {
                parity[j] ^= h;
                if (--degree[j]==1) queue.push_back(j);
            }
        }
        if (order.size()!=keys.size()) return false;
        // Assign each peeled vertex last among its edge's unresolved locations.
        for (size_t p=order.size(); p-- > 0;) {
            u16 v = fingerprint(edges[p]);
            for (auto j : locations(edges[p])) if (j!=order[p]) v ^= values.get(j);
            values.set(order[p],v);
        }
        return true;
    }
public:
    unsigned attempts = 0;
    XorFilter(const Keys &keys, unsigned width, u64 salt, unsigned limit=32)
        : span((keys.size()*125+299)/300 + 16), values(3ULL*span,width),
          mask((1u<<width)-1) {
        while (attempts < limit) {
            seed = mix(salt + step*attempts++);
            if (peel(keys)) { ready=true; break; }
        }
        if (!ready) throw std::runtime_error("XOR peel failed; check uniqueness and salt");
    }
    bool contains(u64 key) const {
        u64 h = mix(key ^ seed);
        auto a = locations(h);
        return (values.get(a[0]) ^ values.get(a[1]) ^ values.get(a[2])) == fingerprint(h);
    }
    size_t bytes() const { return sizeof(*this)+values.bytes(); }
};

class Cuckoo {
    static constexpr unsigned slots = 4;
    u32 buckets;
    Packed table;
    u64 seed, rng;
    unsigned mask;
    size_t stored = 0;
    struct Entry { u32 a,b; u16 f; };
    // Reflection modulo an even bucket count is an involution. Odd offsets
    // ensure the alternate is always different, even for non-power-of-two sizes.
    u32 alternate(u32 i, u16 f) const {
        u32 offset = 2*index_of(mix(f+step),buckets/2)+1;
        return offset >= i ? offset-i : offset+buckets-i;
    }
    Entry entry(u64 key) const {
        u64 h = mix(key ^ seed);
        u32 a = index_of(h,buckets);
        u16 f = 1+index_of(mix(h+step),mask); // zero marks an empty slot
        return {a,alternate(a,f),f};
    }
    int find(u32 bucket, u16 f) const {
        for (unsigned j=0; j<slots; ++j)
            if (table.get(slots*bucket+j)==f) return int(slots*bucket+j);
        return -1;
    }
    bool place(u32 i, u16 f) {
        int pos = find(i,0);
        if (pos<0) return false;
        table.set(pos,f);
        ++stored;
        return true;
    }
public:
    static constexpr unsigned limit = 500;
    u64 kicks=0, failures=0;
    explicit Cuckoo(size_t requested_slots, unsigned width, u64 salt)
        : buckets(2*((requested_slots+7)/8)), table(size_t(buckets)*slots,width),
          seed(salt), rng(mix(salt)), mask((1u<<width)-1) {
        if (!buckets || requested_slots>1000000000)
            throw std::invalid_argument("invalid cuckoo capacity");
    }
    size_t capacity() const { return size_t(buckets)*slots; }
    size_t size() const { return stored; }
    bool contains(u64 key) const {
        auto e = entry(key);
        return find(e.a,e.f)>=0 || find(e.b,e.f)>=0;
    }
    bool insert(u64 key, unsigned budget=limit) {
        auto e = entry(key);
        if (place(e.a,e.f) || place(e.b,e.f)) return true;
        struct Change { u32 pos; u16 old; };
        std::array<Change,limit> undo;
        unsigned used=0;
        u32 bucket = (mix(rng+=step)&1) ? e.a : e.b;
        u16 f=e.f;
        while (used<std::min(budget,limit)) {
            u32 pos = bucket*slots + (mix(rng+=step)&3);
            u16 displaced = table.get(pos);
            undo[used++]={pos,displaced};
            ++kicks;
            table.set(pos,f);
            f = displaced;
            bucket = alternate(bucket,f);
            if (place(bucket,f)) return true;
        }
        // A failed walk must not discard the last displaced member.
        while (used) { auto c=undo[--used]; table.set(c.pos,c.old); }
        ++failures;
        return false;
    }
    // Only erase a key known externally to be present, once per insertion.
    bool erase(u64 key) {
        auto e=entry(key);
        int pos=find(e.a,e.f);
        if (pos<0) pos=find(e.b,e.f);
        if (pos<0) return false;
        table.set(pos,0);
        --stored;
        return true;
    }
    size_t bytes() const { return sizeof(*this)+table.bytes(); }
};
}
