// cm6.c — cudaMalloc/cudaFree interposer that reports LIVE device memory per
// stage. Keeps a static open-addressing table (no malloc in the hot path), so
// at each apx_mark() we can print the definitive live inventory: total bytes,
// handle count, and a size histogram. Also dumps /proc/self/maps each mark so
// return PCs can be symbolized offline with addr2line.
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

#define CAP (1u << 18)          /* 262144 slots */
static struct { void *p; size_t n; } tab[CAP];
static size_t live_bytes = 0, live_count = 0, peak_bytes = 0;
static alloc_t real_malloc;
static free_t real_free;
static int fd = -1, inited = 0, histlog = 0;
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
    fd = open(p ? p : "/tmp/asr_diag/live.txt", O_WRONLY | O_CREAT | O_TRUNC, 0644);
    const char *m = getenv("APX_TRACE_MIN");
    if (m) minb = strtoul(m, NULL, 10);
    const char *h = getenv("APX_TRACE_HIST");
    histlog = h ? atoi(h) : 1;
    real_malloc = (alloc_t)dlsym(RTLD_NEXT, "cudaMalloc");
    if (!real_malloc) {
        void *hh = dlopen("libcudart.so.13", RTLD_NOW | RTLD_GLOBAL);
        if (!hh) hh = dlopen("libcudart.so", RTLD_NOW | RTLD_GLOBAL);
        if (hh) real_malloc = (alloc_t)dlsym(hh, "cudaMalloc");
    }
    real_free = (free_t)dlsym(RTLD_NEXT, "cudaFree");
    if (!real_free) {
        void *hh = dlopen("libcudart.so.13", RTLD_NOW | RTLD_GLOBAL);
        if (!hh) hh = dlopen("libcudart.so", RTLD_NOW | RTLD_GLOBAL);
        if (hh) real_free = (free_t)dlsym(hh, "cudaFree");
    }
}

/* --- histogram of live blocks, bucketed by exact size (>= 512 KiB) ------- */
static void dump_hist(void) {
    /* collect live sizes >= 512 KiB into a fixed array, then sort by size */
    enum { MAXN = 4096 };
    static size_t sz[MAXN];
    int n = 0;
    for (size_t i = 0; i < CAP && n < MAXN; i++)
        if (tab[i].p && tab[i].n >= (512u << 10)) sz[n++] = tab[i].n;
    /* insertion sort (n is small) */
    for (int i = 1; i < n; i++) {
        size_t v = sz[i]; int j = i - 1;
        while (j >= 0 && sz[j] > v) { sz[j + 1] = sz[j]; j--; }
        sz[j + 1] = v;
    }
    char b[2048];
    int off = 0;
    for (int i = 0; i < n;) {
        int j = i;
        while (j < n && sz[j] == sz[i]) j++;
        off += snprintf(b + off, sizeof b - off, "H %d %zu %.6f\n",
                        j - i, sz[i], (double)sz[i] / 1048576.0);
        if (off > (int)sizeof b - 128) { wr(b, (size_t)off); off = 0; }
        i = j;
    }
    if (off) wr(b, (size_t)off);
}

void apx_mark(const char *tag) {
    init();
    char b[512];
    int n = snprintf(b, sizeof b, "### MARK %s live=%zu bytes=%.4f MiB peak=%.4f MiB\n",
                     tag ? tag : "?", live_count,
                     (double)live_bytes / 1048576.0, (double)peak_bytes / 1048576.0);
    wr(b, (size_t)n);
    if (histlog) dump_hist();
    wrs("### MAPS\n");
    dump_maps();
}

int cudaMalloc(void **ptr, size_t size) {
    init();
    if (!real_malloc) return 1;
    int rc = real_malloc(ptr, size);
    if (rc == 0 && ptr && *ptr) {
        put(*ptr, size);
        live_bytes += size; live_count++;
        if (live_bytes > peak_bytes) peak_bytes = live_bytes;
        if (size >= minb && !busy) {
            busy = 1;
            char b[512];
            unsigned long p0 = (unsigned long)__builtin_return_address(0);
            unsigned long p1 = (unsigned long)__builtin_return_address(1);
            unsigned long p2 = (unsigned long)__builtin_return_address(2);
            unsigned long p3 = (unsigned long)__builtin_return_address(3);
            int n = snprintf(b, sizeof b, "A %ld %zu %.4f %lx %lx %lx %lx\n",
                             ++counter, size, (double)size / 1048576.0, p0, p1, p2, p3);
            wr(b, (size_t)n);
            busy = 0;
        }
    }
    return rc;
}

int cudaFree(void *ptr) {
    init();
    size_t n = get_del(ptr);
    if (n) { live_bytes -= n; live_count--; }
    return real_free ? real_free(ptr) : 0;
}
