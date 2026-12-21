#define _GNU_SOURCE
#include <dlfcn.h>
#include <link.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <stdint.h>

typedef int (*alloc_t)(void **, size_t);
typedef int (*free_t)(void *);

static alloc_t rt_malloc, dv_malloc_v2, dv_malloc;
static free_t  rt_free;
static int fd = -1;
static int inited = 0;
static __thread int busy = 0;
static unsigned long minb = 10UL << 20;
static long counter = 0;

static void wr(const char *s, int n) { if (fd >= 0) { ssize_t r = write(fd, s, (size_t)n); (void)r; } }

static void init(void) {
    if (inited) return;
    inited = 1;
    rt_malloc    = (alloc_t)dlsym(RTLD_NEXT, "cudaMalloc");
    rt_free      = (free_t) dlsym(RTLD_NEXT, "cudaFree");
    dv_malloc_v2 = (alloc_t)dlsym(RTLD_NEXT, "cuMemAlloc_v2");
    dv_malloc    = (alloc_t)dlsym(RTLD_NEXT, "cuMemAlloc");
    const char *p = getenv("APX_TRACE_OUT");
    fd = open(p ? p : "/tmp/asr_diag/trace.txt",
              O_WRONLY | O_CREAT | O_TRUNC, 0644);
    const char *m = getenv("APX_TRACE_MIN");
    if (m) minb = strtoul(m, NULL, 10);
}

static void emit(const char *who, void *ptr, size_t size) {
    if (size < minb) return;
    if (busy) return;
    busy = 1;
    char buf[8192];
    int off = 0;
    long id = ++counter;
    off += snprintf(buf + off, sizeof buf - off,
                    "A %ld %.4f %zu %s %p\n", id, (double)size / 1048576.0, size, who, ptr);
    void *bt[48];
    int n = backtrace(bt, 48);
    for (int i = 1; i < n && off < (int)sizeof buf - 400; i++) {
        Dl_info di;
        if (dladdr(bt[i], &di) && di.dli_fname) {
            const char *base = strrchr(di.dli_fname, '/');
            base = base ? base + 1 : di.dli_fname;
            unsigned long o = (unsigned long)((char *)bt[i] - (char *)di.dli_fbase);
            if (di.dli_sname)
                off += snprintf(buf + off, sizeof buf - off, "  %s!%s+0x%lx\n",
                                base, di.dli_sname, o - (unsigned long)((char*)di.dli_saddr - (char*)di.dli_fbase));
            else
                off += snprintf(buf + off, sizeof buf - off, "  %s+0x%lx\n", base, o);
        } else {
            off += snprintf(buf + off, sizeof buf - off, "  ?? %p\n", bt[i]);
        }
    }
    wr(buf, off);
    busy = 0;
}

int cudaMalloc(void **ptr, size_t size) {
    init();
    if (!rt_malloc) return 1;
    int rc = rt_malloc(ptr, size);
    if (!busy && rc == 0) emit("cudaMalloc", ptr ? *ptr : NULL, size);
    return rc;
}
int cudaFree(void *ptr) { init(); return rt_free ? rt_free(ptr) : 0; }

int cuMemAlloc_v2(void **ptr, size_t size) {
    init();
    if (!dv_malloc_v2) return 1;
    int rc = dv_malloc_v2(ptr, size);
    if (!busy && rc == 0) emit("cuMemAlloc_v2", ptr ? *ptr : NULL, size);
    return rc;
}
