// cm8.c — cm7 + correct caller PC capture.
// cm7 recorded __builtin_return_address(0) from inside note(), which is the
// return address into cudaMalloc itself (a constant inside this shim). Here the
// caller PC is taken in the interposed entry point and passed down.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <stdint.h>
#include <fcntl.h>

typedef int (*alloc_t)(void **, size_t);
typedef int (*free_t)(void *);

#define CAP (1u << 19)
static struct { void *p; size_t n; } tab[CAP];
static size_t live_bytes = 0, live_count = 0, peak_bytes = 0;
static alloc_t rt_malloc, dv_alloc_v2, dv_alloc;
static free_t rt_free;
static int fd = -1, inited = 0;
static __thread int busy = 0;
static unsigned long minb = 0;
static long counter = 0;

static void wr(const char *s, size_t n) { if (fd >= 0) { ssize_t r = write(fd, s, n); (void)r; } }
static void wrs(const char *s) { wr(s, strlen(s)); }

static size_t slot(void *p) {
    uint64_t x = (uint64_t)(uintptr_t)p;
    x ^= x >> 33; x *= 0xff51afd7ed558ccdULL; x ^= x >> 33;
    return (size_t)(x & (CAP - 1));
}
static void put(void *p, size_t n) {
    if (!p) return;
    size_t i = slot(p);
    for (size_t k = 0; k < 64; k++) {
        size_t j = (i + k) & (CAP - 1);
        if (tab[j].p == NULL) { tab[j].p = p; tab[j].n = n; return; }
        if (tab[j].p == p) { tab[j].n = n; return; }
    }
}
static size_t get_del(void *p) {
    if (!p) return 0;
    size_t i = slot(p);
    for (size_t k = 0; k < 64; k++) {
        size_t j = (i + k) & (CAP - 1);
        if (tab[j].p == NULL) return 0;
        if (tab[j].p == p) { size_t n = tab[j].n; tab[j].p = NULL; tab[j].n = 0; return n; }
    }
    return 0;
}

static void dump_maps(void) {
    int in = open("/proc/self/maps", O_RDONLY);
    if (in < 0) return;
    char buf[8192]; ssize_t n;
    while ((n = read(in, buf, sizeof buf)) > 0) wr(buf, (size_t)n);
    close(in);
    wrs("### ENDMAPS\n");
}

static void init(void) {
    if (inited) return;
    inited = 1;
    const char *p = getenv("APX_TRACE_OUT");
    fd = open(p ? p : "/tmp/asr_diag/live8.txt", O_WRONLY | O_CREAT | O_TRUNC, 0644);
    const char *m = getenv("APX_TRACE_MIN");
    if (m) minb = strtoul(m, NULL, 10);
    void *h = dlopen("libcudart.so.13", RTLD_NOW | RTLD_GLOBAL);
    if (!h) h = dlopen("libcudart.so", RTLD_NOW | RTLD_GLOBAL);
    rt_malloc = (alloc_t)dlsym(h ? h : RTLD_NEXT, "cudaMalloc");
    rt_free = (free_t)dlsym(h ? h : RTLD_NEXT, "cudaFree");
    void *d = dlopen("libcuda.so.1", RTLD_NOW | RTLD_GLOBAL);
    if (d) {
        dv_alloc_v2 = (alloc_t)dlsym(d, "cuMemAlloc_v2");
        dv_alloc = (alloc_t)dlsym(d, "cuMemAlloc");
    }
}

static void note(const char *who, void *ptr, size_t size, int rc, void *caller) {
    if (rc != 0 || !ptr) return;
    put(ptr, size);
    live_bytes += size; live_count++;
    if (live_bytes > peak_bytes) peak_bytes = live_bytes;
    if (size >= minb && !busy) {
        busy = 1;
        char b[512];
        int n = snprintf(b, sizeof b, "A %ld %zu %.4f %lx %s\n",
                         ++counter, size, (double)size / 1048576.0,
                         (unsigned long)caller, who);
        wr(b, (size_t)n);
        busy = 0;
    }
}

void apx_mark(const char *tag) {
    init();
    char b[512];
    int n = snprintf(b, sizeof b, "### MARK %s live=%zu bytes=%.4f MiB peak=%.4f MiB\n",
                     tag ? tag : "?", live_count,
                     (double)live_bytes / 1048576.0, (double)peak_bytes / 1048576.0);
    wr(b, (size_t)n);
    wrs("### MAPS\n");
    dump_maps();
}

int cudaMalloc(void **ptr, size_t size) {
    init();
    void *c = __builtin_return_address(0);
    if (!rt_malloc) return 1;
    int rc = rt_malloc(ptr, size);
    if (rc == 0 && ptr) note("cudaMalloc", *ptr, size, rc, c);
    return rc;
}

int cudaFree(void *ptr) {
    init();
    size_t n = get_del(ptr);
    if (n) {
        live_bytes -= n;
        if (live_count) live_count--;
    }
    return rt_free ? rt_free(ptr) : 0;
}

int cuMemAlloc_v2(void **ptr, size_t size) {
    init();
    void *c = __builtin_return_address(0);
    if (!dv_alloc_v2) return 1;
    int rc = dv_alloc_v2(ptr, size);
    if (rc == 0 && ptr) note("cuMemAlloc_v2", *ptr, size, rc, c);
    return rc;
}

int cuMemAlloc(void **ptr, size_t size) {
    init();
    void *c = __builtin_return_address(0);
    if (!dv_alloc) return 1;
    int rc = dv_alloc(ptr, size);
    if (rc == 0 && ptr) note("cuMemAlloc", *ptr, size, rc, c);
    return rc;
}
