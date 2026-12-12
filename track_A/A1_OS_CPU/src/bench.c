#define _GNU_SOURCE
#include "scan.h"
#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <linux/perf_event.h>
#include <pthread.h>
#include <sched.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

static void fail(const char *what) { perror(what); exit(EXIT_FAILURE); }

static void checked(int error, const char *what)
{
    if (error) { errno = error; fail(what); }
}

static uint64_t now_ns(clockid_t clock_id)
{
    struct timespec t;
    if (clock_gettime(clock_id, &t) < 0) fail("clock_gettime");
    return (uint64_t)t.tv_sec * 1000000000ULL + (uint64_t)t.tv_nsec;
}

static uint32_t next_word(uint32_t *state)
{
    uint32_t x = *state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    return *state = x;
}

struct counter {
    int fd, error;
    const char *state;
    struct { uint64_t count, enabled, running; } value;
};

static void counter_error(struct counter *c, const char *where)
{
    c->error = errno;
    c->state = where;
    if (c->fd >= 0) close(c->fd);
    c->fd = -1;
}

static void counter_open(struct counter *c)
{
    struct perf_event_attr attr = {0};
    attr.size = sizeof(attr);
    attr.type = PERF_TYPE_HARDWARE;
    attr.config = PERF_COUNT_HW_CACHE_MISSES;
    attr.disabled = 1;
    attr.exclude_kernel = 1;
    attr.exclude_hv = 1;
    attr.read_format = PERF_FORMAT_TOTAL_TIME_ENABLED | PERF_FORMAT_TOTAL_TIME_RUNNING;
    c->fd = (int)syscall(SYS_perf_event_open, &attr, 0, -1, -1, 0);
    c->state = "ok";
    if (c->fd < 0) counter_error(c, "open_failed");
}

static void counter_start(struct counter *c)
{
    if (c->fd >= 0 && ioctl(c->fd, PERF_EVENT_IOC_ENABLE, 0) < 0)
        counter_error(c, "enable_failed");
}

static void counter_stop(struct counter *c)
{
    if (c->fd < 0) return;
    if (ioctl(c->fd, PERF_EVENT_IOC_DISABLE, 0) < 0) {
        counter_error(c, "disable_failed"); return;
    }
    ssize_t n = read(c->fd, &c->value, sizeof(c->value));
    if (n != (ssize_t)sizeof(c->value)) {
        if (n >= 0) errno = EIO;
        counter_error(c, "read_failed"); return;
    }
    if (!c->value.running || !c->value.enabled ||
        (double)c->value.running / c->value.enabled < 0.90)
        c->state = "low_coverage";
    close(c->fd);
    c->fd = -1;
}

struct worker {
    unsigned id;
    int target, first_cpu, last_cpu, mask_count;
    size_t bytes;
    uint64_t passes, warm_passes;
    uint64_t begin_ns, end_ns, cpu_ns, expected, actual;
    struct rusage before, after;
    struct counter misses;
    pthread_barrier_t *barrier;
};

static void meet(pthread_barrier_t *barrier)
{
    int result = pthread_barrier_wait(barrier);
    if (result != PTHREAD_BARRIER_SERIAL_THREAD) checked(result, "barrier wait");
}

static void *run_worker(void *arg)
{
    struct worker *w = arg;
    cpu_set_t mask;
    if (w->target >= 0) {
        CPU_ZERO(&mask);
        CPU_SET(w->target, &mask);
        if (sched_setaffinity(0, sizeof(mask), &mask) < 0) fail("set affinity");
    }
    if (sched_getaffinity(0, sizeof(mask), &mask) < 0) fail("get affinity");
    w->mask_count = CPU_COUNT(&mask);
    if (w->target >= 0 && (w->mask_count != 1 || !CPU_ISSET(w->target, &mask))) {
        fputs("Worker affinity readback failed\n", stderr); exit(EXIT_FAILURE);
    }

    uint32_t *data;
    checked(posix_memalign((void **)&data, 64, w->bytes), "allocate private buffer");
    size_t words = w->bytes / sizeof(*data);
    uint32_t state = 0x4135a7d9U + w->id;
    uint32_t reference = 0;
    for (size_t i = 0; i < words; ++i) {
        data[i] = next_word(&state);
        reference += data[i];
    }
    uint64_t warm = 0;
    for (uint64_t i = 0; i < w->warm_passes; ++i)
        warm += scan_words(data, words);
    if (warm != (uint64_t)reference * w->warm_passes) {
        fputs("Warmup checksum failed\n", stderr); exit(EXIT_FAILURE);
    }
    w->expected = (uint64_t)reference * w->passes;
    counter_open(&w->misses);
    meet(w->barrier); /* All allocations, first touches and warmups finished. */
    meet(w->barrier); /* The coordinator has now timestamped the common start. */
    w->first_cpu = sched_getcpu();
    if (w->first_cpu < 0) fail("sched_getcpu");
    if (getrusage(RUSAGE_THREAD, &w->before) < 0) fail("getrusage");
    uint64_t cpu_start = now_ns(CLOCK_THREAD_CPUTIME_ID);
    counter_start(&w->misses);
    w->begin_ns = now_ns(CLOCK_MONOTONIC);
    uint64_t actual = 0;
    for (uint64_t i = 0; i < w->passes; ++i)
        actual += scan_words(data, words);
    w->end_ns = now_ns(CLOCK_MONOTONIC);
    counter_stop(&w->misses);
    w->cpu_ns = now_ns(CLOCK_THREAD_CPUTIME_ID) - cpu_start;
    if (getrusage(RUSAGE_THREAD, &w->after) < 0) fail("getrusage");
    w->last_cpu = sched_getcpu();
    if (w->last_cpu < 0) fail("sched_getcpu");
    w->actual = actual;
    /* Keep both buffers allocated until everyone's timed work has ended. */
    meet(w->barrier);
    free(data);
    return NULL;
}

static uint64_t number(const char *s, uint64_t limit, const char *name)
{
    char *end;
    errno = 0;
    unsigned long long value = strtoull(s, &end, 10);
    if (errno || *s < '0' || *s > '9' || *end || value > limit) {
        fprintf(stderr, "Invalid %s: %s\n", name, s); exit(EXIT_FAILURE);
    }
    return value;
}

static int self_test(void)
{
    uint32_t data[1026], seed = 0x74c15f23U;
    const uint32_t known[] = {UINT32_MAX, 2, 3};
    if (scan_words(known, 3) != 4 || scan_words(known, 0) != 0) return 1;
    for (unsigned test = 0; test < 256; ++test) {
        size_t n = next_word(&seed) % 1025, offset = test % 2;
        uint64_t reference = 0;
        for (size_t i = 0; i < n; ++i) {
            data[i + offset] = next_word(&seed);
            reference += data[i + offset];
        }
        if (scan_words(data + offset, n) != (uint32_t)reference) return 1;
    }
    puts("PASS: zero length, known wraparound, 256 seeded reference comparisons");
    return 0;
}

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "--self-test")) return self_test();
    if (argc != 7) {
        fputs("Usage: bench MODE KIB WORK_MIB WARM_MIB CPU_A CPU_B\n", stderr); return 2;
    }
    const char *mode = argv[1];
    bool solo = !strcmp(mode, "solo"), packed = !strcmp(mode, "packed");
    bool spread = !strcmp(mode, "spread"), automatic = !strcmp(mode, "default");
    if (!solo && !packed && !spread && !automatic) return 2;
    uint64_t kib = number(argv[2], 1024 * 1024, "working set (KiB)");
    uint64_t work = number(argv[3], 1024 * 1024, "work (MiB)") * 1048576;
    uint64_t warm = number(argv[4], 1024 * 1024, "warmup (MiB)") * 1048576;
    int a = (int)number(argv[5], CPU_SETSIZE - 1, "CPU A");
    int b = (int)number(argv[6], CPU_SETSIZE - 1, "CPU B");
    size_t bytes = (size_t)kib * 1024;
    if (!bytes || !work || !warm || work % bytes || warm % bytes || a == b) {
        fputs("Use distinct CPUs and whole nonzero sweeps.\n", stderr); return 2;
    }
    int count = solo ? 1 : 2;
    pthread_barrier_t barrier;
    checked(pthread_barrier_init(&barrier, NULL, (unsigned)count + 1), "barrier init");
    struct worker workers[2] = {0};
    pthread_t threads[2];
    for (int i = 0; i < count; ++i) {
        struct worker *w = &workers[i];
        w->id = (unsigned)i;
        w->target = automatic ? -1 : (spread && i == 1 ? b : a);
        w->bytes = bytes;
        w->passes = work / bytes;
        w->warm_passes = warm / bytes;
        w->barrier = &barrier;
        checked(pthread_create(&threads[i], NULL, run_worker, w), "create worker");
    }
    meet(&barrier);
    uint64_t release = now_ns(CLOCK_MONOTONIC);
    meet(&barrier);
    meet(&barrier);
    uint64_t last = release;
    for (int i = 0; i < count; ++i) {
        checked(pthread_join(threads[i], NULL), "join worker");
        struct worker *w = &workers[i];
        if (w->expected != w->actual || (w->target >= 0 &&
            (w->first_cpu != w->target || w->last_cpu != w->target))) {
            fputs("Timed checksum or placement failed\n", stderr); return 1;
        }
        if (w->end_ns > last) last = w->end_ns;
    }
    checked(pthread_barrier_destroy(&barrier), "barrier destroy");
    printf("{\"wall_ns\":%" PRIu64 ",\"workers\":[", last - release);
    for (int i = 0; i < count; ++i) {
        struct worker *w = &workers[i];
        struct counter *p = &w->misses;
        char count_json[24] = "null", enabled_json[24] = "null", running_json[24] = "null";
        if (!strcmp(p->state, "ok") || !strcmp(p->state, "low_coverage")) {
            snprintf(count_json, sizeof(count_json), "%" PRIu64, p->value.count);
            snprintf(enabled_json, sizeof(enabled_json), "%" PRIu64, p->value.enabled);
            snprintf(running_json, sizeof(running_json), "%" PRIu64, p->value.running);
        }
        printf("%s{\"id\":%d,\"target\":%d,\"mask_count\":%d,\"first_cpu\":%d,\"last_cpu\":%d,"
               "\"set_bytes\":%zu,\"passes\":%" PRIu64 ",\"bytes\":%" PRIu64 ","
               "\"warm_passes\":%" PRIu64 ",\"expected\":%" PRIu64 ",\"actual\":%" PRIu64 ","
               "\"start_delay_ns\":%" PRIu64 ",\"finish_ns\":%" PRIu64 ",\"cpu_ns\":%" PRIu64 ","
               "\"nvcsw\":%ld,\"nivcsw\":%ld,\"minflt\":%ld,\"majflt\":%ld,"
               "\"perf_state\":\"%s\",\"perf_errno\":%d,\"miss_count\":%s,"
               "\"perf_enabled_ns\":%s,\"perf_running_ns\":%s}",
               i ? "," : "", i, w->target, w->mask_count, w->first_cpu, w->last_cpu,
               w->bytes, w->passes, work, w->warm_passes, w->expected, w->actual,
               w->begin_ns - release, w->end_ns - release, w->cpu_ns,
               w->after.ru_nvcsw - w->before.ru_nvcsw, w->after.ru_nivcsw - w->before.ru_nivcsw,
               w->after.ru_minflt - w->before.ru_minflt, w->after.ru_majflt - w->before.ru_majflt,
               p->state, p->error, count_json, enabled_json, running_json);
    }
    puts("]}");
    return 0;
}
