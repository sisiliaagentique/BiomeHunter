#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <omp.h>
#include "finders.h"
#include "util.h"
#include <string.h>

#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API
#endif

API int hunter_biome(const char *name) {
    for (int id = 0; id < 256; ++id) {
        if (!biomeExists(MC_1_21_1, id)) continue;
        if (getDimension(id) == DIM_OVERWORLD && !isOverworld(MC_1_21_1, id)) continue;
        const char *key = biome2str(MC_1_21_1, id);
        if (key && strcmp(key, name) == 0) return id;
    }
    return -1;
}

API Generator *hunter_open(int64_t seed, int target, int *sx, int *sz) {
    Generator *g = calloc(1, sizeof(*g));
    if (!g) return NULL;
    setupGenerator(g, MC_1_21_1, 0);
    applySeed(g, DIM_OVERWORLD, (uint64_t)seed);
    Pos pos = estimateSpawn(g, NULL);
    *sx = pos.x;
    *sz = pos.z;
    int dimension = getDimension(target);
    if (dimension != DIM_OVERWORLD) applySeed(g, dimension, (uint64_t)seed);
    return g;
}

API void hunter_close(Generator *g) { free(g); }

/* Values are 0 outside, 1 other biome, 2 selected biome. */
API int hunter_tile(const Generator *g, int x0, int z0, int w, int h, int step,
                    int sx, int sz, int radius, int surface, int workers,
                    int target, int sample_y, uint8_t *mask) {
    int errors = 0;
    /* Rows outside the circle or over flat terrain cost far less: hand them out one at a time. */
    #pragma omp parallel for schedule(dynamic, 1) num_threads(workers) reduction(+:errors)
    for (int j = 0; j < h; ++j) {
        for (int i = 0; i < w; ++i) {
            int x = x0 + i * step, z = z0 + j * step;
            int64_t dx = x - sx, dz = z - sz;
            if (dx * dx + dz * dz > (int64_t)radius * radius) {
                mask[j*w+i] = 0;
                continue;
            }
            int y = sample_y;
            if (surface) {
                float height;
                if (mapApproxHeight(&height, NULL, g, NULL, (int)floor(x/4.0), (int)floor(z/4.0), 1, 1)) {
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
            int biome = getBiomeAt(g, 4, qx, qy, qz);
            if (biome < 0) ++errors;
            mask[j*w+i] = (biome == target) ? 2 : 1;
        }
    }
    return errors;
}
