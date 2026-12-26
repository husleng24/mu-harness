#ifndef MU_CAPTURE_LAYOUT_H
#define MU_CAPTURE_LAYOUT_H
#include "environment.h"
/* The offline comparison fixes capacity and varies only the retained range.
 * The ordinary build keeps the original prefix and string-valued streams. */
#ifdef MU_EXPERIMENT_HEAD_BYTES
#if MU_EXPERIMENT_HEAD_BYTES != 0 && MU_EXPERIMENT_HEAD_BYTES != 1024 && MU_EXPERIMENT_HEAD_BYTES != 2048
#error "Use one of the three fixed 2048-byte capture layouts"
#endif
enum { HEAD_BYTES = MU_EXPERIMENT_HEAD_BYTES, CAPTURE_BYTES = MU_PROCESS_CAPTURE_CAP, SEGMENTED = 1 };
#else
enum { HEAD_BYTES = MU_PROCESS_CAPTURE_CAP, CAPTURE_BYTES = HEAD_BYTES + MU_PROCESS_FAILURE_TAIL_CAP, SEGMENTED = 0 };
#endif

#endif
