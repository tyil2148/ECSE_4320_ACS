#pragma once
#include <linux/perf_event.h>
#include <sys/syscall.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include <cerrno>
#include <cstdint>
#include <string>
#include <array>

namespace a4 {
// Each descriptor belongs to the calling Linux thread, user mode only.
// Keep unavailable events missing and record the reason per event.
struct Event {
    int fd=-1;
    std::string error;
    double count=0;
    double min_fraction=1;
    ~Event(){ if(fd>=0) close(fd); }
    void fail(const char* step) {
        int saved=errno;
        error=std::string(step)+"_errno_"+std::to_string(saved);
        if(fd>=0) close(fd);
        fd=-1;
    }
    void init(unsigned type, std::uint64_t config) {
        perf_event_attr a{};
        a.type=type; a.size=sizeof(a); a.config=config;
        a.disabled=1; a.exclude_kernel=1; a.exclude_hv=1;
        a.read_format=PERF_FORMAT_TOTAL_TIME_ENABLED|PERF_FORMAT_TOTAL_TIME_RUNNING;
        fd=int(syscall(SYS_perf_event_open,&a,0,-1,-1,PERF_FLAG_FD_CLOEXEC));
        if(fd<0) fail("open");
    }
    void start() {
        if(fd>=0 && ioctl(fd,PERF_EVENT_IOC_ENABLE,0)<0) fail("enable");
    }
    void stop() {
        if(fd>=0 && ioctl(fd,PERF_EVENT_IOC_DISABLE,0)<0) fail("disable");
    }
    void finish() {
        struct { std::uint64_t value,enabled,running; } x{};
        if(fd<0) return;
        if(read(fd,&x,sizeof x)!=sizeof x) {fail("read");return;}
        if(!x.running||!x.enabled) {error="never_scheduled"; return;}
        min_fraction=double(x.running)/x.enabled;
        count=double(x.value)*x.enabled/x.running;
    }
};
constexpr const char* names[]={"cycles","cache_refs","cache_misses","llc_load_misses"};
struct Counters {
    std::array<Event,4> events;
    void init(){
        events[0].init(PERF_TYPE_HARDWARE,PERF_COUNT_HW_CPU_CYCLES);
        events[1].init(PERF_TYPE_HARDWARE,PERF_COUNT_HW_CACHE_REFERENCES);
        events[2].init(PERF_TYPE_HARDWARE,PERF_COUNT_HW_CACHE_MISSES);
        events[3].init(PERF_TYPE_HW_CACHE, PERF_COUNT_HW_CACHE_LL |
            (PERF_COUNT_HW_CACHE_OP_READ<<8) | (PERF_COUNT_HW_CACHE_RESULT_MISS<<16));
    }
    void start(){for(auto& e:events)e.start();}
    void stop(){for(auto& e:events)e.stop();}
    void finish(){for(auto& e:events)e.finish();}
};
}
