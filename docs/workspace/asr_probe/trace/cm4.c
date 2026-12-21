// Safe cudaMalloc interposer: no malloc, no backtrace(), no dladdr() in the hot
// path. It records (size, return PCs) and dumps /proc/self/maps once at init.
// Symbolization happens offline with addr2line, so nothing here can recurse
// into the allocator or the loader and crash the process.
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
static int mapsfd = -1;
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
    real_malloc = (alloc_t)dlsym(RTLD_NEXT, "cudaMalloc");
    real_free = (free_t)dlsym(RTLD_NEXT, "cudaFree");
    (void)mapsfd;
    const char *p = getenv("APX_TRACE_OUT");
    fd = open(p ? p : "/tmp/asr_diag/trace4.txt",
              O_WRONLY | O_CREAT | O_TRUNC, 0644);
    const char *m = getenv("APX_TRACE_MIN");
    if (m) minb = strtoul(m, NULL, 10);
    wrs("### MAPS\n");
    dump_maps();
}

// Called from Python (via ctypes) to delimit a stage in the log.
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
