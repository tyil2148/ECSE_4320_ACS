#include "scan.h"

/* Unsigned addition has defined wraparound. This translation unit can be
 * vectorized, while callers cannot eliminate repeated sweeps (no LTO). */
uint32_t scan_words(const uint32_t *data, size_t words)
{
    uint32_t total = 0;
    for (size_t i = 0; i < words; ++i)
        total += data[i];
    return total;
}
