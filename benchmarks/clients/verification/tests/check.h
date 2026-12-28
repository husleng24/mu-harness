#ifndef MU_TEST_CHECK_H
#define MU_TEST_CHECK_H

#include <stdio.h>
#include <stdlib.h>

/* Storage and tool fixtures intentionally exercise paths without symlinks. */
#ifndef MU_TEST_TMP
#ifdef __APPLE__
#define MU_TEST_TMP "/private/tmp"
#else
#define MU_TEST_TMP "/tmp"
#endif
#endif

/* Unlike assert, these checks also run in optimized/NDEBUG builds. */
#define CHECK(condition) do { \
    if (!(condition)) { \
        fprintf(stderr, "%s:%d: check failed: %s\n", __FILE__, __LINE__, #condition); \
        exit(EXIT_FAILURE); \
    } \
} while (0)

#endif
