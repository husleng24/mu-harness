#ifndef MU_TEST_CHECK_H
#define MU_TEST_CHECK_H

#include <stdio.h>
#include <stdlib.h>

/* Unlike assert, these checks also run in optimized/NDEBUG builds. */
#define CHECK(condition) do { \
    if (!(condition)) { \
        fprintf(stderr, "%s:%d: check failed: %s\n", __FILE__, __LINE__, #condition); \
        exit(EXIT_FAILURE); \
    } \
} while (0)

#endif
