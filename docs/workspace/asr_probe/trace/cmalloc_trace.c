#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <execinfo.h>
#include <string.h>
#include <unistd.h>
#include <pthread.h>

typedef int (*malloc_t)(void **, size_t);
typedef int (*free_t)(void *);

static malloc_t real_malloc;
static free_t   real_free;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static FILE *out;
static int nthr;
static long min_bytes;
static long counter;

static void init(void) {
    if (!real_malloc) {
        real_malloc = (malloc_t)dlsym(RTLD_NEXT, "cudaMalloc");
        real_free   = (free_t)dlsym(RTLD_NEXT, "cudaFree");
        const char *p = getenv("APX_TRACE_OUT");
        out = fopen(p ? p : "/tmp/asr_diag/cumalloc.trace", "w");
        const char *m = getenv("APX_TRACE_MIN");
        min_bytes = m ? atol(m) : (10L << 20);
        const char *t = getenv("APX_TRACE_NTHREADS");
        nthr = t ? atoi(t) : 40;
    }
}

int cudaMalloc(void **ptr, size_t size) {
    init();
    int rc = real_malloc(ptr, size);
    if (size >= (size_t)min_bytes) {
        pthread_mutex_lock(&lock);
        long id = ++counter;
        fprintf(out, "=== ALLOC #%ld size=%zu (%.4f MiB) rc=%d ptr=%p\n",
                id, size, size / 1048576.0, rc, ptr ? *ptr : NULL);
        void *bt[64];
        int n = backtrace(bt, 64);
        char **syms = backtrace_symbols(bt, n);
        for (int i = 0; i < n && i < nthr; i++) fprintf(out, "   %s\n", syms[i]);
        free(syms);
        fflush(out);
        pthread_mutex_unlock(&lock);
    }
    return rc;
}

int cudaFree(void *ptr) {
    init();
    return real_free(ptr);
}
