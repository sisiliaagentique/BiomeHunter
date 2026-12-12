/* OpenCL port of the Cubiomes 1.18+ Overworld biome lookup used by hunter_tile.
 *
 * Every function repeats the C code of the pinned Cubiomes commit with the same
 * types and the same order of operations, so that each sample gives exactly the
 * CPU result. Fused multiply-add is disabled. Float division is done in double
 * and rounded once, which equals the correctly rounded float quotient.
 * OpenCL forbids recursion, so the two recursive functions (the spline and the
 * biome tree search) are unrolled into a fixed number of nested levels; the host
 * checks that the data never needs more levels than these. */
#pragma OPENCL EXTENSION cl_khr_fp64 : enable
#pragma OPENCL FP_CONTRACT OFF

/* Octave layout in `od`: a, b, c, amplitude, lacunarity, d2, t2. */
#define OD(p, k) od[(p) * 7 + (k)]
#define NP_SHIFT 4

typedef struct {
    __global const double *od;   /* 7 doubles per Perlin octave */
    __global const uchar *op;    /* 257 permutation bytes per octave */
    __global const int *oh2;     /* h2 per octave */
    __global const int *ci;      /* per climate: octA start, octA count, octB start, octB count */
    __global const double *cd;   /* per climate: amplitude */
    __global const int *si;      /* per spline node: len, typ, 12 children */
    __global const float *sf;    /* per spline node: val, 12 loc, 12 der */
    int root;
} Noise;

typedef struct {
    __global const ulong *nodes;
    __global const int *param;
    __global const uint *steps;
    uint len, order;
} Tree;

typedef struct { float t, h, c, e, w; double off; } Climate;

inline double lerpd(double part, double from, double to) {
    return from + part * (to - from);
}

inline double indexedLerp(uchar idx, double a, double b, double c) {
    switch (idx & 0xf) {
    case 0:  return  a + b;
    case 1:  return -a + b;
    case 2:  return  a - b;
    case 3:  return -a - b;
    case 4:  return  a + c;
    case 5:  return -a + c;
    case 6:  return  a - c;
    case 7:  return -a - c;
    case 8:  return  b + c;
    case 9:  return -b + c;
    case 10: return  b - c;
    case 11: return -b - c;
    case 12: return  a + b;
    case 13: return -b + c;
    case 14: return -a + b;
    default: return -b - c;
    }
}

double samplePerlin(const Noise *n, int p, double d1, double d2, double d3) {
    __global const double *od = n->od;
    uchar h1, h2, h3;
    double t1, t2, t3;
    if (d2 == 0.0) {
        d2 = OD(p, 5);
        h2 = (uchar)n->oh2[p];
        t2 = OD(p, 6);
    } else {
        d2 += OD(p, 1);
        double i2 = floor(d2);
        d2 -= i2;
        h2 = (uchar)(int)i2;
        t2 = d2*d2*d2 * (d2 * (d2*6.0-15.0) + 10.0);
    }
    d1 += OD(p, 0);
    d3 += OD(p, 2);
    double i1 = floor(d1);
    double i3 = floor(d3);
    d1 -= i1;
    d3 -= i3;
    h1 = (uchar)(int)i1;
    h3 = (uchar)(int)i3;
    t1 = d1*d1*d1 * (d1 * (d1*6.0-15.0) + 10.0);
    t3 = d3*d3*d3 * (d3 * (d3*6.0-15.0) + 10.0);

    __global const uchar *idx = n->op + p * 257;
    uchar v1a = idx[h1], v1b = idx[h1+1];
    v1a = (uchar)(v1a + h2);
    v1b = (uchar)(v1b + h2);
    uchar v2a = idx[v1a], v2b = idx[v1a+1];
    uchar v3a = idx[v1b], v3b = idx[v1b+1];
    v2a = (uchar)(v2a + h3);
    v2b = (uchar)(v2b + h3);
    v3a = (uchar)(v3a + h3);
    v3b = (uchar)(v3b + h3);
    uchar v4a = idx[v2a], v4b = idx[v2a+1];
    uchar v5a = idx[v2b], v5b = idx[v2b+1];
    uchar v6a = idx[v3a], v6b = idx[v3a+1];
    uchar v7a = idx[v3b], v7b = idx[v3b+1];

    double l1 = indexedLerp(v4a, d1,   d2,   d3);
    double l5 = indexedLerp(v4b, d1,   d2,   d3-1);
    double l2 = indexedLerp(v6a, d1-1, d2,   d3);
    double l6 = indexedLerp(v6b, d1-1, d2,   d3-1);
    double l3 = indexedLerp(v5a, d1,   d2-1, d3);
    double l7 = indexedLerp(v5b, d1,   d2-1, d3-1);
    double l4 = indexedLerp(v7a, d1-1, d2-1, d3);
    double l8 = indexedLerp(v7b, d1-1, d2-1, d3-1);

    l1 = lerpd(t1, l1, l2);
    l3 = lerpd(t1, l3, l4);
    l5 = lerpd(t1, l5, l6);
    l7 = lerpd(t1, l7, l8);
    l1 = lerpd(t2, l1, l3);
    l5 = lerpd(t2, l5, l7);
    return lerpd(t3, l1, l5);
}

double sampleOctave(const Noise *n, int start, int count, double x, double y, double z) {
    __global const double *od = n->od;
    double v = 0;
    for (int i = 0; i < count; i++) {
        int p = start + i;
        double lf = OD(p, 4);
        double ax = x * lf;
        double ay = y * lf;
        double az = z * lf;
        double pv = samplePerlin(n, p, ax, ay, az);
        v += OD(p, 3) * pv;
    }
    return v;
}

double sampleDoublePerlin(const Noise *n, int k, double x, double y, double z) {
    const double f = 337.0 / 331.0;
    double v = 0;
    v += sampleOctave(n, n->ci[4*k], n->ci[4*k+1], x, y, z);
    v += sampleOctave(n, n->ci[4*k+2], n->ci[4*k+3], x*f, y*f, z*f);
    return v * n->cd[k];
}

/* getSpline, one function per nesting level. */
#define SPLINE(L, NEXT) \
float spline##L(const Noise *n, int s, const float *vals) { \
    int len = n->si[14*s]; \
    if (len == 1) \
        return n->sf[25*s]; \
    float f = vals[n->si[14*s+1]]; \
    __global const float *loc = n->sf + 25*s + 1, *der = n->sf + 25*s + 13; \
    __global const int *val = n->si + 14*s + 2; \
    int i; \
    for (i = 0; i < len; i++) \
        if (loc[i] >= f) \
            break; \
    if (i == 0 || i == len) { \
        if (i) i--; \
        float v = NEXT(n, val[i], vals); \
        return v + der[i] * (f - loc[i]); \
    } \
    float g = loc[i-1]; \
    float h = loc[i]; \
    float k = (float)((double)(f - g) / (double)(h - g)); \
    float l = der[i-1]; \
    float m = der[i]; \
    float o1 = NEXT(n, val[i-1], vals); \
    float o2 = NEXT(n, val[i], vals); \
    float p = l * (h - g) - (o2 - o1); \
    float q = -m * (h - g) + (o2 - o1); \
    return (float)(lerpd(k, o1, o2) + (double)(k * (1.0F - k)) * lerpd(k, p, q)); \
}

/* Deepest level: only constant splines may appear here (checked by the host). */
float spline8(const Noise *n, int s, const float *vals) { return n->sf[25*s]; }
SPLINE(7, spline8)
SPLINE(6, spline7)
SPLINE(5, spline6)
SPLINE(4, spline5)
SPLINE(3, spline4)
SPLINE(2, spline3)
SPLINE(1, spline2)
SPLINE(0, spline1)

void climate_at(const Noise *n, int x, int z, Climate *k) {
    double px = x, pz = z;
    px += sampleDoublePerlin(n, NP_SHIFT, x, 0, z) * 4.0;
    pz += sampleDoublePerlin(n, NP_SHIFT, z, x, 0) * 4.0;
    k->c = (float)sampleDoublePerlin(n, 2, px, 0, pz);
    k->e = (float)sampleDoublePerlin(n, 3, px, 0, pz);
    k->w = (float)sampleDoublePerlin(n, 5, px, 0, pz);
    float np_param[4] = {
        k->c, k->e, -3.0F * ( fabs( fabs(k->w) - 0.6666667F ) - 0.33333334F ), k->w,
    };
    k->off = spline0(n, n->root, np_param) + 0.015F;
    k->t = (float)sampleDoublePerlin(n, 0, px, 0, pz);
    k->h = (float)sampleDoublePerlin(n, 1, px, 0, pz);
}

void climate_params(const Climate *k, int y, ulong np[6]) {
    float d = 1.0 - (y * 4) / 128.0 - 83.0/160.0 + k->off;
    np[0] = (ulong)(long)(10000.0F*k->t);
    np[1] = (ulong)(long)(10000.0F*k->h);
    np[2] = (ulong)(long)(10000.0F*k->c);
    np[3] = (ulong)(long)(10000.0F*k->e);
    np[4] = (ulong)(long)(10000.0F*d);
    np[5] = (ulong)(long)(10000.0F*k->w);
}

ulong np_dist(const Tree *t, const ulong *np, int idx) {
    ulong ds = 0, node = t->nodes[idx];
    ulong a, b, d;
    for (uint i = 0; i < 6; i++) {
        idx = (node >> 8*i) & 0xFF;
        a = np[i] - (ulong)(long)t->param[2*idx + 1];
        b = (ulong)(long)t->param[2*idx + 0] - np[i];
        d = (long)a > 0 ? a : (long)b > 0 ? b : 0;
        d = d * d;
        ds += d;
    }
    return ds;
}

/* get_resulting_node, one function per nesting level. */
#define RESULT(L, NEXT) \
int result##L(const Tree *t, const ulong *np, int idx, int alt, ulong ds, int depth) { \
    if (t->steps[depth] == 0) \
        return idx; \
    uint step; \
    do { \
        step = t->steps[depth]; \
        depth++; \
    } while (idx + step >= t->len); \
    ulong node = t->nodes[idx]; \
    ushort inner = node >> 48; \
    int leaf = alt; \
    for (uint i = 0, n = t->order; i < n; i++) { \
        ulong ds_inner = np_dist(t, np, inner); \
        if (ds_inner < ds) { \
            int leaf2 = NEXT(t, np, inner, leaf, ds, depth); \
            ulong ds_leaf2 = inner == leaf2 ? ds_inner : np_dist(t, np, leaf2); \
            if (ds_leaf2 < ds) { \
                ds = ds_leaf2; \
                leaf = leaf2; \
            } \
        } \
        inner += step; \
        if (inner >= t->len) \
            break; \
    } \
    return leaf; \
}

/* Never reached: every call adds at least one level and the steps end with 0. */
int result7(const Tree *t, const ulong *np, int idx, int alt, ulong ds, int depth) { return idx; }
RESULT(6, result7)
RESULT(5, result6)
RESULT(4, result5)
RESULT(3, result4)
RESULT(2, result3)
RESULT(1, result2)
RESULT(0, result1)

inline ulong mcStepSeed(ulong s, ulong salt) {
    return s * (s * 6364136223846793005UL + 1442695040888963407UL) + salt;
}

void getVoronoiCell(ulong sha, int a, int b, int c, int *x, int *y, int *z) {
    ulong s = sha;
    s = mcStepSeed(s, (ulong)(long)a);
    s = mcStepSeed(s, (ulong)(long)b);
    s = mcStepSeed(s, (ulong)(long)c);
    s = mcStepSeed(s, (ulong)(long)a);
    s = mcStepSeed(s, (ulong)(long)b);
    s = mcStepSeed(s, (ulong)(long)c);
    *x = ((int)((s >> 24) & 1023) - 512) * 36;
    s = mcStepSeed(s, sha);
    *y = ((int)((s >> 24) & 1023) - 512) * 36;
    s = mcStepSeed(s, sha);
    *z = ((int)((s >> 24) & 1023) - 512) * 36;
}

void voronoiAccess3D(ulong sha, int x, int y, int z, int *x4, int *y4, int *z4) {
    x -= 2;
    y -= 2;
    z -= 2;
    int pX = x >> 2;
    int pY = y >> 2;
    int pZ = z >> 2;
    int dx = (x & 3) * 10240;
    int dy = (y & 3) * 10240;
    int dz = (z & 3) * 10240;
    int ax = 0, ay = 0, az = 0;
    ulong dmin = (ulong)-1;
    for (int i = 0; i < 8; i++) {
        int bx = (i & 4) != 0;
        int by = (i & 2) != 0;
        int bz = (i & 1) != 0;
        int cx = pX + bx;
        int cy = pY + by;
        int cz = pZ + bz;
        int rx, ry, rz;
        getVoronoiCell(sha, cx, cy, cz, &rx, &ry, &rz);
        rx += dx - 40*1024*bx;
        ry += dy - 40*1024*by;
        rz += dz - 40*1024*bz;
        ulong d = (ulong)(long)rx*(ulong)(long)rx + (ulong)(long)ry*(ulong)(long)ry + (ulong)(long)rz*(ulong)(long)rz;
        if (d < dmin) {
            dmin = d;
            ax = cx;
            ay = cy;
            az = cz;
        }
    }
    *x4 = ax;
    *y4 = ay;
    *z4 = az;
}

/* One work-item per sample; same output as hunter_tile: 0 outside, 1 other biome, 2 target. */
__kernel void tiles(__global const ulong *nodes, __global const int *param, __global const uint *steps,
                    uint tree_len, uint tree_order,
                    __global const double *od, __global const uchar *op, __global const int *oh2,
                    __global const int *ci, __global const double *cd,
                    __global const int *si, __global const float *sf, int root, ulong sha,
                    __global const int *origins, int count, int w, int h, int step,
                    int sx, int sz, int radius, int surface, int target, int sample_y,
                    __global uchar *mask) {
    int gid = get_global_id(0);
    int per = w * h;
    if (gid >= count * per)
        return;
    int tile = gid / per, r = gid % per;
    int i = r % w, j = r / w;
    Noise n = {od, op, oh2, ci, cd, si, sf, root};
    Tree t = {nodes, param, steps, tree_len, tree_order};
    int x = origins[2*tile] + i * step, z = origins[2*tile+1] + j * step;
    long dx = x - sx, dz = z - sz;
    if (dx * dx + dz * dz > (long)radius * radius) {
        mask[gid] = 0;
        return;
    }
    int y = sample_y;
    Climate col;
    int col_x = INT_MIN, col_z = INT_MIN;
    if (surface) {
        int cx = (int)floor(x/4.0), cz = (int)floor(z/4.0);
        ulong np[6];
        climate_at(&n, cx, cz, &col);
        col_x = cx, col_z = cz;
        climate_params(&col, 0, np);
        float height = (long)np[4] / 76.0;
        y = (int)fmax(62.0, floor((double)height));
    }
    int qx, qy, qz;
    voronoiAccess3D(sha, x, y, z, &qx, &qy, &qz);
    qy = qy < -16 ? -16 : qy > 79 ? 79 : qy;
    if (qx != col_x || qz != col_z)
        climate_at(&n, qx, qz, &col);
    ulong np[6];
    climate_params(&col, qy, np);
    int leaf = result0(&t, np, 0, 0, (ulong)-1, 0);
    mask[gid] = ((nodes[leaf] >> 48) & 0xFF) == target ? 2 : 1;
}
