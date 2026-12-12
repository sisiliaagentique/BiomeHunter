#include <limits.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <omp.h>
#include "finders.h"
#include "util.h"
#include "tables/btree20.h"
#include <string.h>

#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API
#endif

/* Java 1.21.1 uses the 1.20.6 overworld climate tree (see climateToBiome). */
static const BiomeTree tree = {
    btree20_steps, &btree20_param[0][0], btree20_nodes, btree20_order,
    sizeof(btree20_nodes) / sizeof(uint64_t)
};

/* The handle given to Python. The generator stays first so older casts keep working. */
typedef struct {
    Generator g;
    int target;
    uint8_t *holds;   /* per tree node: its subtree has a leaf of the target biome */
    int64_t hull[6][2]; /* bounds of all target leaves, per climate parameter */
    struct GpuSeed *gpu; /* device copy of this seed's noise, made on first GPU use */
} Hunter;

#include "gpu.c"


API int hunter_biome(const char *name) {
    for (int id = 0; id < 256; ++id) {
        if (!biomeExists(MC_1_21_1, id)) continue;
        if (getDimension(id) == DIM_OVERWORLD && !isOverworld(MC_1_21_1, id)) continue;
        const char *key = biome2str(MC_1_21_1, id);
        if (key && strcmp(key, name) == 0) return id;
    }
    return -1;
}

/* Verbatim copies of Cubiomes' static get_np_dist and get_resulting_node,
 * so that the full search below returns exactly what climateToBiome returns. */
static uint64_t np_dist(const uint64_t np[6], int idx) {
    uint64_t ds = 0, node = tree.nodes[idx];
    uint64_t a, b, d;
    for (uint32_t i = 0; i < 6; i++) {
        idx = (node >> 8*i) & 0xFF;
        a = np[i] - tree.param[2*idx + 1];
        b = tree.param[2*idx + 0] - np[i];
        d = (int64_t)a > 0 ? a : (int64_t)b > 0 ? b : 0;
        d = d * d;
        ds += d;
    }
    return ds;
}

static int resulting_node(const uint64_t np[6], int idx, int alt, uint64_t ds, int depth) {
    if (tree.steps[depth] == 0)
        return idx;
    uint32_t step;
    do {
        step = tree.steps[depth];
        depth++;
    } while (idx + step >= tree.len);
    uint64_t node = tree.nodes[idx];
    uint16_t inner = node >> 48;
    int leaf = alt;
    for (uint32_t i = 0, n = tree.order; i < n; i++) {
        uint64_t ds_inner = np_dist(np, inner);
        if (ds_inner < ds) {
            int leaf2 = resulting_node(np, inner, leaf, ds, depth);
            uint64_t ds_leaf2 = inner == leaf2 ? ds_inner : np_dist(np, leaf2);
            if (ds_leaf2 < ds) {
                ds = ds_leaf2;
                leaf = leaf2;
            }
        }
        inner += step;
        if (inner >= tree.len)
            break;
    }
    return leaf;
}

static int leaf_biome(int idx) { return (tree.nodes[idx] >> 48) & 0xFF; }

/* Mark the nodes whose subtree, walked like resulting_node, reaches a target leaf. */
static int mark(int idx, int depth, int target, uint8_t *holds, int64_t hull[6][2]) {
    if (tree.steps[depth] == 0) {
        if (leaf_biome(idx) != target)
            return 0;
        for (int i = 0; i < 6; i++) {
            int p = (tree.nodes[idx] >> 8*i) & 0xFF;
            if (tree.param[2*p] < hull[i][0]) hull[i][0] = tree.param[2*p];
            if (tree.param[2*p + 1] > hull[i][1]) hull[i][1] = tree.param[2*p + 1];
        }
        return holds[idx] = 1;
    }
    uint32_t step;
    do {
        step = tree.steps[depth];
        depth++;
    } while (idx + step >= tree.len);
    uint16_t inner = tree.nodes[idx] >> 48;
    int any = 0;
    for (uint32_t i = 0; i < tree.order; i++) {
        any |= mark(inner, depth, target, holds, hull);
        inner += step;
        if (inner >= tree.len)
            break;
    }
    return holds[idx] |= any;
}

/* Is there a target leaf at distance <= bound? Each node's box bounds its subtree,
 * which is what makes resulting_node exact, so subtrees farther away are skipped. */
static int target_within(const Hunter *h, const uint64_t np[6], int idx, int depth, uint64_t bound) {
    if (tree.steps[depth] == 0)
        return leaf_biome(idx) == h->target && np_dist(np, idx) <= bound;
    uint32_t step;
    do {
        step = tree.steps[depth];
        depth++;
    } while (idx + step >= tree.len);
    uint16_t inner = tree.nodes[idx] >> 48;
    for (uint32_t i = 0; i < tree.order; i++) {
        if (h->holds[inner] && np_dist(np, inner) <= bound && target_within(h, np, inner, depth, bound))
            return 1;
        inner += step;
        if (inner >= tree.len)
            break;
    }
    return 0;
}

API Generator *hunter_open(int64_t seed, int target, int *sx, int *sz) {
    Hunter *h = calloc(1, sizeof(*h));
    if (!h) return NULL;
    Generator *g = &h->g;
    setupGenerator(g, MC_1_21_1, 0);
    applySeed(g, DIM_OVERWORLD, (uint64_t)seed);
    Pos pos = estimateSpawn(g, NULL);
    *sx = pos.x;
    *sz = pos.z;
    int dimension = getDimension(target);
    if (dimension != DIM_OVERWORLD) applySeed(g, dimension, (uint64_t)seed);
    h->target = target;
    if (dimension == DIM_OVERWORLD) {
        h->holds = calloc(tree.len, 1);
        if (!h->holds) { free(h); return NULL; }
        for (int i = 0; i < 6; i++) {
            h->hull[i][0] = INT64_MAX;
            h->hull[i][1] = INT64_MIN;
        }
        mark(0, 0, target, h->holds, h->hull);
    }
    return g;
}

API void hunter_close(Generator *g) {
    Hunter *h = (Hunter *)g;
    gpu_release(h->gpu);
    free(h->holds);
    free(h);
}

#define RECENT 4

/* Overworld biome at a 1:4 cell, equal to getBiomeAt(g, 4, ...) == target.
 * Shortcut: the tree search returns a leaf at the minimum distance, so if a
 * leaf of another biome is strictly closer than every target leaf, the answer
 * cannot be the target and the search is skipped. */
/* The climate noises at one 1:4 column. Only the depth parameter depends on y. */
typedef struct { float t, h, c, e, w; double off; } Climate;

float getSpline(const Spline *sp, const float *vals); /* defined in Cubiomes' biomenoise.c */

/* Same operations, types and order as sampleBiomeNoise in Cubiomes (1.18+ path, no flags). */
static void climate_at(const BiomeNoise *bn, int x, int z, Climate *k) {
    double px = x, pz = z;
    px += sampleDoublePerlin(&bn->climate[NP_SHIFT], x, 0, z) * 4.0;
    pz += sampleDoublePerlin(&bn->climate[NP_SHIFT], z, x, 0) * 4.0;
    k->c = sampleDoublePerlin(&bn->climate[NP_CONTINENTALNESS], px, 0, pz);
    k->e = sampleDoublePerlin(&bn->climate[NP_EROSION], px, 0, pz);
    k->w = sampleDoublePerlin(&bn->climate[NP_WEIRDNESS], px, 0, pz);
    float np_param[] = {
        k->c, k->e, -3.0F * ( fabsf( fabsf(k->w) - 0.6666667F ) - 0.33333334F ), k->w,
    };
    k->off = getSpline(bn->sp, np_param) + 0.015F;
    k->t = sampleDoublePerlin(&bn->climate[NP_TEMPERATURE], px, 0, pz);
    k->h = sampleDoublePerlin(&bn->climate[NP_HUMIDITY], px, 0, pz);
}

static void climate_params(const Climate *k, int y, int64_t np[6]) {
    float d = 1.0 - (y * 4) / 128.0 - 83.0/160.0 + k->off;
    np[0] = (int64_t)(10000.0F*k->t);
    np[1] = (int64_t)(10000.0F*k->h);
    np[2] = (int64_t)(10000.0F*k->c);
    np[3] = (int64_t)(10000.0F*k->e);
    np[4] = (int64_t)(10000.0F*d);
    np[5] = (int64_t)(10000.0F*k->w);
}

static int overworld_cell(const Hunter *h, const Climate *k, int qy, int recent[RECENT], int *is_target) {
    int64_t np[6];
    climate_params(k, qy, np);
    const uint64_t *p = (const uint64_t *)np;
    uint64_t rival = UINT64_MAX;
    for (int k = 0; k < RECENT; ++k) {
        if (recent[k] >= 0) {
            uint64_t d = np_dist(p, recent[k]);
            if (d < rival) rival = d;
        }
    }
    /* Same formula as np_dist, against the box holding every target leaf: a lower bound. */
    uint64_t floor_target = 0;
    for (int i = 0; i < 6; i++) {
        uint64_t a = p[i] - h->hull[i][1], b = h->hull[i][0] - p[i];
        uint64_t d = (int64_t)a > 0 ? a : (int64_t)b > 0 ? b : 0;
        floor_target += d * d;
    }
    if (rival < floor_target || (rival != UINT64_MAX && !target_within(h, p, 0, 0, rival))) {
        *is_target = 0;
        return 0;
    }
    int idx = resulting_node(p, 0, 0, (uint64_t)-1, 0);
    int biome = leaf_biome(idx);
    *is_target = biome == h->target;
    if (!*is_target) {
        memmove(recent + 1, recent, (RECENT - 1) * sizeof(*recent));
        recent[0] = idx;
    }
    return 0;
}

/* Values are 0 outside, 1 other biome, 2 selected biome. */
API int hunter_tile(const Generator *g, int x0, int z0, int w, int h, int step,
                    int sx, int sz, int radius, int surface, int workers,
                    int target, int sample_y, uint8_t *mask) {
    const Hunter *hunter = (const Hunter *)g;
    const int fast = g->dim == DIM_OVERWORLD && target == hunter->target && g->bn.nptype < 0;
    int errors = 0;
    #pragma omp parallel num_threads(workers)
    {
        int recent[RECENT] = {-1, -1, -1, -1};
        /* Rows outside the circle or over flat terrain cost far less: hand them out one at a time. */
        #pragma omp for schedule(dynamic, 1) reduction(+:errors)
        for (int j = 0; j < h; ++j) {
            for (int i = 0; i < w; ++i) {
                int x = x0 + i * step, z = z0 + j * step;
                int64_t dx = x - sx, dz = z - sz;
                if (dx * dx + dz * dz > (int64_t)radius * radius) {
                    mask[j*w+i] = 0;
                    continue;
                }
                int y = sample_y;
                Climate col;
                int col_x = INT_MIN, col_z = INT_MIN;
                if (surface) {
                    float height;
                    int cx = (int)floor(x/4.0), cz = (int)floor(z/4.0);
                    if (fast) {
                        /* mapApproxHeight without its unused biome lookup: same depth value. */
                        int64_t np[6];
                        climate_at(&g->bn, cx, cz, &col);
                        col_x = cx, col_z = cz;
                        climate_params(&col, 0, np);
                        height = np[NP_DEPTH] / 76.0;
                    } else if (mapApproxHeight(&height, NULL, g, NULL, cx, cz, 1, 1)) {
                        ++errors;
                        continue;
                    }
                    y = (int)fmax(62, floor(height));
                }
                // Select the nearest 3D biome cell, then clamp to stored chunk sections.
                int qx, qy, qz;
                voronoiAccess3D(g->sha, x, y, z, &qx, &qy, &qz);
                int low = g->dim == DIM_OVERWORLD ? -16 : 0;
                int high = g->dim == DIM_OVERWORLD ? 79 : 63;
                qy = qy < low ? low : qy > high ? high : qy;
                int hit;
                if (fast) {
                    /* The height column is often the biome cell too: reuse its noises. */
                    if (qx != col_x || qz != col_z)
                        climate_at(&g->bn, qx, qz, &col);
                    overworld_cell(hunter, &col, qy, recent, &hit);
                } else {
                    int biome = getBiomeAt(g, 4, qx, qy, qz);
                    if (biome < 0) ++errors;
                    hit = biome == target;
                }
                mask[j*w+i] = hit ? 2 : 1;
            }
        }
    }
    return errors;
}

/* Sample `count` tiles whose corners are in `origins` (x, z pairs) into consecutive
 * masks. With `gpu`, Overworld targets go to the GPU when it is ready; anything it
 * cannot take, or a GPU error, falls back to hunter_tile with the same results. */
API int hunter_tiles(Generator *g, int count, const int *origins, int w, int h, int step,
                     int sx, int sz, int radius, int surface, int workers, int target,
                     int sample_y, int gpu, uint8_t *mask) {
    Hunter *hunter = (Hunter *)g;
    int fast = g->dim == DIM_OVERWORLD && target == hunter->target && g->bn.nptype < 0;
    if (gpu && fast && cl.state == 1 &&
        gpu_tiles(hunter, count, origins, w, h, step, sx, sz, radius, surface, target, sample_y, mask))
        return 0;
    int errors = 0;
    for (int t = 0; t < count; t++)
        errors += hunter_tile(g, origins[2*t], origins[2*t+1], w, h, step, sx, sz, radius,
                              surface, workers, target, sample_y, mask + (size_t)t * w * h);
    return errors;
}

/* 1 when the last hunter_tiles calls of this seed ran on the GPU. */
API int hunter_on_gpu(const Generator *g) {
    const Hunter *h = (const Hunter *)g;
    return h->gpu && !h->gpu->failed;
}
