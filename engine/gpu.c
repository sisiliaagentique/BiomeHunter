/* GPU sampling through OpenCL, included by sampler.c.
 *
 * OpenCL.dll ships with the graphics driver: it is loaded at run time, so the
 * engine builds and runs without any GPU SDK and falls back to the CPU when no
 * suitable device is present. The kernel (engine/gpu.cl) is compiled by the
 * driver the first time hunter_gpu_init is called. */
#ifdef _WIN32
#include <windows.h>
#define CLAPI __stdcall
#else
#include <dlfcn.h>
#define CLAPI
#endif
#include <stdio.h>

typedef int32_t cl_int;
typedef uint32_t cl_uint;
typedef uint64_t cl_bitfield;
typedef void *cl_handle;

#define CL_DEVICE_TYPE_GPU (1 << 2)
#define CL_MEM_READ_ONLY (1 << 2)
#define CL_MEM_WRITE_ONLY (1 << 1)
#define CL_MEM_COPY_HOST_PTR (1 << 5)
#define CL_DEVICE_NAME 0x102B
#define CL_DEVICE_EXTENSIONS 0x1030
#define CL_PROGRAM_BUILD_LOG 0x1183

static struct {
    int state; /* 0 not tried, 1 ready, -1 unavailable */
    char info[1024];
    cl_handle device, context, program, nodes, param, steps;
    cl_int (CLAPI *GetPlatformIDs)(cl_uint, cl_handle *, cl_uint *);
    cl_int (CLAPI *GetDeviceIDs)(cl_handle, cl_bitfield, cl_uint, cl_handle *, cl_uint *);
    cl_int (CLAPI *GetDeviceInfo)(cl_handle, cl_uint, size_t, void *, size_t *);
    cl_handle (CLAPI *CreateContext)(const intptr_t *, cl_uint, const cl_handle *, void *, void *, cl_int *);
    cl_handle (CLAPI *CreateCommandQueue)(cl_handle, cl_handle, cl_bitfield, cl_int *);
    cl_handle (CLAPI *CreateProgramWithSource)(cl_handle, cl_uint, const char **, const size_t *, cl_int *);
    cl_int (CLAPI *BuildProgram)(cl_handle, cl_uint, const cl_handle *, const char *, void *, void *);
    cl_int (CLAPI *GetProgramBuildInfo)(cl_handle, cl_handle, cl_uint, size_t, void *, size_t *);
    cl_handle (CLAPI *CreateKernel)(cl_handle, const char *, cl_int *);
    cl_handle (CLAPI *CreateBuffer)(cl_handle, cl_bitfield, size_t, void *, cl_int *);
    cl_int (CLAPI *SetKernelArg)(cl_handle, cl_uint, size_t, const void *);
    cl_int (CLAPI *EnqueueWriteBuffer)(cl_handle, cl_handle, cl_uint, size_t, size_t, const void *, cl_uint, const void *, void *);
    cl_int (CLAPI *EnqueueNDRangeKernel)(cl_handle, cl_handle, cl_uint, const size_t *, const size_t *, const size_t *, cl_uint, const void *, void *);
    cl_int (CLAPI *EnqueueReadBuffer)(cl_handle, cl_handle, cl_uint, size_t, size_t, void *, cl_uint, const void *, void *);
    cl_int (CLAPI *ReleaseMemObject)(cl_handle);
    cl_int (CLAPI *ReleaseKernel)(cl_handle);
    cl_int (CLAPI *ReleaseCommandQueue)(cl_handle);
} cl;

/* Everything the kernel needs for one seed, kept on the device. */
struct GpuSeed {
    int failed;
    cl_handle queue, kernel, data[7], origins, mask;
    size_t tiles, points; /* what the origins and mask buffers hold */
};

static void *cl_symbol(void *lib, const char *name) {
#ifdef _WIN32
    return (void *)GetProcAddress((HMODULE)lib, name);
#else
    return dlsym(lib, name);
#endif
}

static int gpu_fail(const char *what, cl_int code) {
    snprintf(cl.info, sizeof cl.info, "%s (OpenCL %d)", what, code);
    cl.state = -1;
    return 0;
}

static int gpu_setup(const char *source) {
#ifdef _WIN32
    void *lib = (void *)LoadLibraryA("OpenCL.dll");
#elif defined(__APPLE__)
    void *lib = dlopen("/System/Library/Frameworks/OpenCL.framework/OpenCL", RTLD_NOW);
#else
    void *lib = dlopen("libOpenCL.so.1", RTLD_NOW);
#endif
    if (!lib)
        return gpu_fail("No OpenCL driver", 0);
#define LOAD(name) if (!(*(void **)&cl.name = cl_symbol(lib, "cl" #name))) return gpu_fail("Missing cl" #name, 0)
    LOAD(GetPlatformIDs); LOAD(GetDeviceIDs); LOAD(GetDeviceInfo); LOAD(CreateContext);
    LOAD(CreateCommandQueue); LOAD(CreateProgramWithSource); LOAD(BuildProgram);
    LOAD(GetProgramBuildInfo); LOAD(CreateKernel); LOAD(CreateBuffer); LOAD(SetKernelArg);
    LOAD(EnqueueWriteBuffer); LOAD(EnqueueNDRangeKernel); LOAD(EnqueueReadBuffer);
    LOAD(ReleaseMemObject); LOAD(ReleaseKernel); LOAD(ReleaseCommandQueue);
#undef LOAD
    cl_handle platforms[8];
    cl_uint count = 0;
    cl_int err = cl.GetPlatformIDs(8, platforms, &count);
    if (err || !count)
        return gpu_fail("No OpenCL platform", err);
    char name[256] = "";
    for (cl_uint p = 0; p < count && p < 8 && !cl.device; p++) {
        cl_handle devices[8];
        cl_uint n = 0;
        if (cl.GetDeviceIDs(platforms[p], CL_DEVICE_TYPE_GPU, 8, devices, &n))
            continue;
        for (cl_uint d = 0; d < n && d < 8; d++) {
            char ext[8192] = "";
            cl.GetDeviceInfo(devices[d], CL_DEVICE_EXTENSIONS, sizeof ext - 1, ext, NULL);
            if (strstr(ext, "cl_khr_fp64")) { /* the noise is computed in double precision */
                cl.device = devices[d];
                cl.GetDeviceInfo(devices[d], CL_DEVICE_NAME, sizeof name - 1, name, NULL);
                break;
            }
        }
    }
    if (!cl.device)
        return gpu_fail("No GPU with double precision", 0);
    cl.context = cl.CreateContext(NULL, 1, &cl.device, NULL, NULL, &err);
    if (err)
        return gpu_fail("Cannot create an OpenCL context", err);
    cl.program = cl.CreateProgramWithSource(cl.context, 1, &source, NULL, &err);
    if (err)
        return gpu_fail("Cannot load the GPU kernel", err);
    err = cl.BuildProgram(cl.program, 1, &cl.device, "", NULL, NULL);
    if (err) {
        char log[600] = "";
        cl.GetProgramBuildInfo(cl.program, cl.device, CL_PROGRAM_BUILD_LOG, sizeof log - 1, log, NULL);
        snprintf(cl.info, sizeof cl.info, "GPU kernel build failed (OpenCL %d): %s", err, log);
        cl.state = -1;
        return 0;
    }
    cl.nodes = cl.CreateBuffer(cl.context, CL_MEM_READ_ONLY | CL_MEM_COPY_HOST_PTR,
                               tree.len * sizeof(uint64_t), (void *)tree.nodes, &err);
    if (!err)
        cl.param = cl.CreateBuffer(cl.context, CL_MEM_READ_ONLY | CL_MEM_COPY_HOST_PTR,
                                   sizeof btree20_param, (void *)tree.param, &err);
    if (!err)
        cl.steps = cl.CreateBuffer(cl.context, CL_MEM_READ_ONLY | CL_MEM_COPY_HOST_PTR,
                                   sizeof btree20_steps, (void *)tree.steps, &err);
    if (err)
        return gpu_fail("Cannot upload the biome tree", err);
    snprintf(cl.info, sizeof cl.info, "%s", name);
    cl.state = 1;
    return 1;
}

/* Compile the kernel once. Returns 1 when the GPU is usable; `info` gets the
 * device name or the reason it is not. Call it before sampling in parallel. */
API int hunter_gpu_init(const char *source, char *info, int capacity) {
    #pragma omp critical(hunter_gpu)
    {
        if (cl.state == 0)
            gpu_setup(source);
    }
    if (info && capacity > 0)
        snprintf(info, capacity, "%s", cl.info);
    return cl.state == 1;
}

#define SPLINE_LEVELS 8 /* spline0..spline7 evaluate splines, spline8 only constants */

typedef struct {
    const Spline *ptr[256];
    int len[256], typ[256], child[256][12];
    float val[256], loc[256][12], der[256][12];
    int count, ok;
} SplineTable;

static int spline_add(SplineTable *t, const Spline *sp, int level) {
    if (!sp || sp->len <= 0 || sp->len >= 12) {
        t->ok = 0;
        return 0;
    }
    if (sp->len == 1) {
        if (level > SPLINE_LEVELS) t->ok = 0;
    } else if (level >= SPLINE_LEVELS) {
        t->ok = 0;
    }
    for (int i = 0; i < t->count; i++)
        if (t->ptr[i] == sp) {
            if (sp->len > 1) /* still walk the children: this visit may be deeper */
                for (int k = 0; k < sp->len; k++)
                    spline_add(t, sp->val[k], level + 1);
            return i;
        }
    if (t->count >= 256) {
        t->ok = 0;
        return 0;
    }
    int s = t->count++;
    t->ptr[s] = sp;
    t->len[s] = sp->len;
    if (sp->len == 1) {
        t->val[s] = ((const FixSpline *)sp)->val;
        return s;
    }
    t->typ[s] = sp->typ;
    for (int k = 0; k < sp->len; k++) {
        t->loc[s][k] = sp->loc[k];
        t->der[s][k] = sp->der[k];
        t->child[s][k] = spline_add(t, sp->val[k], level + 1);
    }
    return s;
}

static void gpu_release(struct GpuSeed *s) {
    if (!s) return;
    for (int i = 0; i < 7; i++)
        if (s->data[i]) cl.ReleaseMemObject(s->data[i]);
    if (s->origins) cl.ReleaseMemObject(s->origins);
    if (s->mask) cl.ReleaseMemObject(s->mask);
    if (s->kernel) cl.ReleaseKernel(s->kernel);
    if (s->queue) cl.ReleaseCommandQueue(s->queue);
    free(s);
}

/* Upload the noise of one seed and bind the arguments that never change. */
static struct GpuSeed *gpu_seed(const Hunter *h) {
    const BiomeNoise *bn = &h->g.bn;
    enum { OCT = sizeof(bn->oct) / sizeof(bn->oct[0]) };
    static double od[OCT * 7];
    static uint8_t op[OCT * 257];
    static int oh2[OCT], ci[NP_MAX * 4], si_flat[256 * 14];
    static double cd[NP_MAX];
    static float sf_flat[256 * 25];
    static SplineTable t;
    struct GpuSeed *s = calloc(1, sizeof *s);
    if (!s) return NULL;
    int ok = 1, root = 0;
    cl_int err = 0;
    /* The static staging arrays are shared: build and upload one seed at a time. */
    #pragma omp critical(hunter_gpu_stage)
    {
        for (int p = 0; p < OCT; p++) {
            const PerlinNoise *q = &bn->oct[p];
            double v[7] = {q->a, q->b, q->c, q->amplitude, q->lacunarity, q->d2, q->t2};
            memcpy(od + 7*p, v, sizeof v);
            memcpy(op + 257*p, q->d, 257);
            oh2[p] = q->h2;
        }
        for (int k = 0; k < NP_MAX; k++) {
            const DoublePerlinNoise *d = &bn->climate[k];
            const OctaveNoise *o[2] = {&d->octA, &d->octB};
            for (int a = 0; a < 2; a++) {
                ptrdiff_t start = o[a]->octaves - bn->oct;
                if (start < 0 || start + o[a]->octcnt > OCT) ok = 0;
                ci[4*k + 2*a] = (int)start;
                ci[4*k + 2*a + 1] = o[a]->octcnt;
            }
            cd[k] = d->amplitude;
        }
        memset(&t, 0, sizeof t);
        t.ok = 1;
        root = spline_add(&t, bn->sp, 0);
        ok = ok && t.ok;
        for (int i = 0; i < t.count; i++) {
            si_flat[14*i] = t.len[i];
            si_flat[14*i + 1] = t.typ[i];
            memcpy(si_flat + 14*i + 2, t.child[i], sizeof t.child[i]);
            sf_flat[25*i] = t.val[i];
            memcpy(sf_flat + 25*i + 1, t.loc[i], sizeof t.loc[i]);
            memcpy(sf_flat + 25*i + 13, t.der[i], sizeof t.der[i]);
        }
        void *src[7] = {od, op, oh2, ci, cd, si_flat, sf_flat};
        size_t size[7] = {sizeof od, sizeof op, sizeof oh2, sizeof ci, sizeof cd,
                          (size_t)(t.count ? t.count : 1) * 14 * sizeof(int),
                          (size_t)(t.count ? t.count : 1) * 25 * sizeof(float)};
        for (int i = 0; ok && i < 7 && !err; i++)
            s->data[i] = cl.CreateBuffer(cl.context, CL_MEM_READ_ONLY | CL_MEM_COPY_HOST_PTR, size[i], src[i], &err);
    }
    if (!ok || err) {
        gpu_release(s);
        return NULL;
    }
    s->queue = cl.CreateCommandQueue(cl.context, cl.device, 0, &err);
    if (!err)
        s->kernel = cl.CreateKernel(cl.program, "tiles", &err);
    if (err) {
        gpu_release(s);
        return NULL;
    }
    cl_uint len = tree.len, order = tree.order;
    uint64_t sha = h->g.sha;
    cl_handle fixed[3] = {cl.nodes, cl.param, cl.steps};
    for (int i = 0; i < 3; i++) err |= cl.SetKernelArg(s->kernel, i, sizeof(cl_handle), &fixed[i]);
    err |= cl.SetKernelArg(s->kernel, 3, sizeof len, &len);
    err |= cl.SetKernelArg(s->kernel, 4, sizeof order, &order);
    for (int i = 0; i < 7; i++) err |= cl.SetKernelArg(s->kernel, 5 + i, sizeof(cl_handle), &s->data[i]);
    err |= cl.SetKernelArg(s->kernel, 12, sizeof root, &root);
    err |= cl.SetKernelArg(s->kernel, 13, sizeof sha, &sha);
    if (err) {
        gpu_release(s);
        return NULL;
    }
    return s;
}

static int gpu_tiles(Hunter *h, int n, const int *origins, int w, int hgt, int step, int sx, int sz,
                     int radius, int surface, int target, int sample_y, uint8_t *mask) {
    if (!h->gpu) {
        h->gpu = gpu_seed(h);
        if (!h->gpu) return 0;
    }
    struct GpuSeed *s = h->gpu;
    if (s->failed) return 0;
    cl_int err = 0;
    size_t points = (size_t)n * w * hgt;
    if ((size_t)n > s->tiles || points > s->points) {
        if (s->origins) cl.ReleaseMemObject(s->origins);
        if (s->mask) cl.ReleaseMemObject(s->mask);
        s->origins = cl.CreateBuffer(cl.context, CL_MEM_READ_ONLY, (size_t)n * 2 * sizeof(int), NULL, &err);
        if (!err)
            s->mask = cl.CreateBuffer(cl.context, CL_MEM_WRITE_ONLY, points, NULL, &err);
        if (err) {
            s->origins = s->mask = NULL;
            s->tiles = s->points = 0;
            s->failed = 1;
            return 0;
        }
        s->tiles = n;
        s->points = points;
        err |= cl.SetKernelArg(s->kernel, 14, sizeof(cl_handle), &s->origins);
        err |= cl.SetKernelArg(s->kernel, 25, sizeof(cl_handle), &s->mask);
    }
    int args[10] = {n, w, hgt, step, sx, sz, radius, surface, target, sample_y};
    for (int i = 0; i < 10; i++)
        err |= cl.SetKernelArg(s->kernel, 15 + i, sizeof(int), &args[i]);
    err |= cl.EnqueueWriteBuffer(s->queue, s->origins, 1, 0, (size_t)n * 2 * sizeof(int), origins, 0, NULL, NULL);
    size_t global = (points + 255) / 256 * 256;
    err |= cl.EnqueueNDRangeKernel(s->queue, s->kernel, 1, NULL, &global, NULL, 0, NULL, NULL);
    err |= cl.EnqueueReadBuffer(s->queue, s->mask, 1, 0, points, mask, 0, NULL, NULL);
    if (err) {
        s->failed = 1;
        return 0;
    }
    return 1;
}
