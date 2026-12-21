// cudaMalloc interposer, v5.
// Fixes: RTLD_NEXT cannot see libcudart when it was loaded RTLD_LOCAL as a
// dependency of the Python extension, so resolve the real cudaMalloc through an
// explicit dlopen() handle instead. Also logs raw return PCs plus the load maps
// so symbolization can happen offline (addr2line), keeping the hot path free of
// malloc/backtrace/dladdr (which crashed an earlier version).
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

static alloc_t real_malloc;
static free_t real_free;
static int fd = -1;
static int inited = 0;
static __thread int busy = 0;
static unsigned long minb = 10UL << 20;
static long counter = 0;

static void wrs(const char *s) {
    size_t n = strlen(s);
    if (fd >= 0) { ssize_t r = write(fd, s, n); (void)r; }
}

static void dump_maps(void) {
    int in = open("/proc/self/maps", O_RDONLY);
    if (in < 0) return;
    char buf[8192];
    ssize_t n;
    while ((n = read(in, buf, sizeof buf)) > 0) {
        if (fd >= 0) { ssize_t r = write(fd, buf, (size_t)n); (void)r; }
    }
    close(in);
    wrs("### ENDMAPS\n");
}

static void init(void) {
    if (inited) return;
    inited = 1;
    const char *p = getenv("APX_TRACE_OUT");
    fd = open(p ? p : "/tmp/asr_diag/trace5.txt",
              O_WRONLY | O_CREAT | O_TRUNC, 0644);
    const char *m = getenv("APX_TRACE_MIN");
    if (m) minb = strtoul(m, NULL, 10);
    wrs("### MAPS\n");
    dump_maps();

    // Resolve the real entry points. Try RTLD_NEXT first (works when libcudart
    // is in the global scope), then fall back to an explicit handle, which is
    // what actually happens under CPython (extensions load with RTLD_LOCAL).
    real_malloc = (alloc_t)dlsym(RTLD_NEXT, "cudaMalloc");
    if (!real_malloc) {
        void *h = dlopen("libcudart.so.13", RTLD_NOW | RTLD_GLOBAL);
        if (!h) h = dlopen("libcudart.so", RTLD_NOW | RTLD_GLOBAL);
        if (h) real_malloc = (alloc_t)dlsym(h, "cudaMalloc");
    }
    real_free = (free_t)dlsym(RTLD_NEXT, "cudaFree");
    if (!real_free) {
        void *h = dlopen("libcudart.so.13", RTLD_NOW | RTLD_GLOBAL);
        if (!h) h = dlopen("libcudart.so", RTLD_NOW | RTLD_GLOBAL);
        if (h) real_free = (free_t)dlsym(h, "cudaFree");
    }
    char b[256];
    int n = snprintf(b, sizeof b, "### INIT real_malloc=%p real_free=%p\n",
                     (void *)real_malloc, (void *)real_free);
    if (fd >= 0) { ssize_t r = write(fd, b, (size_t)n); (void)r; }
}

void apx_mark(const char *tag) {
    init();
    char b[256];
    int n = snprintf(b, sizeof b, "### MARK %s\n", tag ? tag : "?");
    if (fd >= 0) { ssize_t r = write(fd, b, (size_t)n); (void)r; }
}

int cudaMalloc(void **ptr, size_t size) {
    init();
    if (!real_malloc) return 1;
    int rc = real_malloc(ptr, size);
    if (rc == 0 && size >= minb && !busy) {
        busy = 1;
        char b[512];
        unsigned long p0 = (unsigned long)__builtin_return_address(0);
        unsigned long p1 = (unsigned long)__builtin_return_address(1);
        unsigned long p2 = (unsigned long)__builtin_return_address(2);
        unsigned long p3 = (unsigned long)__builtin_return_address(3);
        int n = snprintf(b, sizeof b, "A %ld %zu %.4f %lx %lx %lx %lx\n",
                         ++counter, size, (double)size / 1048576.0, p0, p1, p2, p3);
        if (fd >= 0) { ssize_t r = write(fd, b, (size_t)n); (void)r; }
        busy = 0;
    }
    return rc;
}

int cudaFree(void *ptr) {
    init();
    return real_free ? real_free(ptr) : 0;
}
