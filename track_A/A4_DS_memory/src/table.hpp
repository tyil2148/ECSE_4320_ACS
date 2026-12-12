#pragma once
#include <algorithm>
#include <array>
#include <cstdint>
#include <mutex>
#include <stdexcept>
#include <utility>
#include <vector>

namespace a4 {
using Key = std::uint32_t;
using Value = std::uint64_t;
using Entry = std::pair<Key, Value>;
enum class Op { Find, Insert, Erase, Update };
struct Request { Op op; Key key; Value value; };
struct Reply {
    bool ok;
    Value value; // meaningful only for a successful find
    bool operator==(const Reply& r) const { return ok==r.ok && value==r.value; }
};
inline std::uint64_t mix(std::uint64_t x) {
    x += 0x9e3779b97f4a7c15ULL;
    x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9ULL;
    x = (x ^ (x >> 27)) * 0x94d049bb133111ebULL;
    return x ^ (x >> 31);
}
struct alignas(64) Gate { std::mutex mutex; };
struct NoTrace { void operator()(Request,Reply) const noexcept {} };

// The bucket array never resizes. Every access to a chain takes its owner
// mutex, including searches that could overlap erase or vector reallocation.
template<std::size_t Locks>
class Table {
    static_assert(Locks && !(Locks & (Locks-1)), "power of two required");
    std::array<Gate,Locks> gates_;
    std::vector<std::vector<Entry>> chains_;
public:
    explicit Table(std::size_t buckets): chains_(buckets) {
        if (!buckets || (buckets & (buckets-1))) throw std::invalid_argument("bucket count");
    }
    std::size_t bucket(Key k) const { return mix(k) & (chains_.size()-1); }
    std::size_t stripe(Key k) const { return bucket(k) & (Locks-1); }
    // Only tests pass an observer. It may append to a preallocated stripe
    // log under this lock. It must never re-enter the table or take a lock.
    template<class Observer=NoTrace>
    Reply apply(Request q, Observer record={}) {
        auto b=bucket(q.key);
        std::lock_guard<std::mutex> guard(gates_[b & (Locks-1)].mutex);
        auto &v=chains_[b];
        auto it=std::find_if(v.begin(),v.end(),[&](const Entry& e){return e.first==q.key;});
        const bool found=it!=v.end();
        Reply r{found,0};
        switch(q.op) {
            case Op::Find: if(found) r.value=it->second; break;
            case Op::Insert:
                r.ok=!found;
                if(!found) v.emplace_back(q.key,q.value);
                break;
            case Op::Update: if(found) it->second=q.value; break;
            case Op::Erase: if(found) { *it=v.back(); v.pop_back(); } break;
        }
        record(q,r);
        return r;
    }
    bool insert(Key k,Value v) { return apply({Op::Insert,k,v}).ok; }
    Reply find(Key k) { return apply({Op::Find,k,0}); }
    bool erase(Key k) { return apply({Op::Erase,k,0}).ok; }
    bool update(Key k,Value v) { return apply({Op::Update,k,v}).ok; }
    // Quiescent only. The driver joins all workers before inspection.
    std::vector<Entry> snapshot() const {
        std::vector<Entry> out;
        for(std::size_t i=0;i<chains_.size();++i)
            for(auto e:chains_[i]) {
                if(bucket(e.first)!=i) throw std::logic_error("misplaced key");
                out.push_back(e);
            }
        std::sort(out.begin(),out.end());
        return out;
    }
};
using Global=Table<1>;
using Striped=Table<256>;
}
