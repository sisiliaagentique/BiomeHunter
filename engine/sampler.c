#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <omp.h>
#include "finders.h"

#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API
#endif

API Generator *hunter_open(int64_t seed, int *sx, int *sz) {
    Generator *g = calloc(1, sizeof(*g));
    if (!g) return NULL;
    setupGenerator(g, MC_1_21_1, 0);
    applySeed(g, DIM_OVERWORLD, (uint64_t)seed);
    Pos pos = estimateSpawn(g, NULL);
    *sx = pos.x;
    *sz = pos.z;
    return g;
}

API void hunter_close(Generator *g) { free(g); }

/* Origin is the first sample, step is in blocks. 0 unknown, 1 other, 2 desert. */
API int hunter_tile(const Generator *g, int x0, int z0, int w, int h, int step,
                    int sx, int sz, int radius, int surface, int workers, uint8_t *mask) {
    int errors = 0;
    #pragma omp parallel for schedule(static) num_threads(workers) reduction(+:errors)
    for (int j = 0; j < h; ++j) {
        for (int i = 0; i < w; ++i) {
            int x = x0 + i * step, z = z0 + j * step;
            int64_t dx = x - sx, dz = z - sz;
            if (dx * dx + dz * dz > (int64_t)radius * radius) {
                mask[j*w+i] = 0;
                continue;
            }
            int y = 64;
            if (surface) {
                float height;
                if (mapApproxHeight(&height, NULL, g, NULL, (int)floor(x/4.0), (int)floor(z/4.0), 1, 1)) {
                    ++errors;
                    continue;
                }
                y = (int)fmax(62, floor(height));
            }
            int biome = getBiomeAt(g, 1, x, y, z);
            if (biome < 0) ++errors;
            mask[j*w+i] = (biome == desert) ? 2 : 1;
        }
    }
    return errors;
}
