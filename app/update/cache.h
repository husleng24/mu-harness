#ifndef MU_UPDATE_CACHE_H
#define MU_UPDATE_CACHE_H
#include <stdint.h>
#include <sys/stat.h>
/** @file cache.h
 * @brief Advisory startup metadata, never authority to install or download.
 */
typedef struct {
    uint64_t time, retry; /**< Attempt in Unix seconds and server delay in seconds. */
    char version[33]; /**< Empty for a failed attempt. */
    int matched; /**< A signed entry existed for this platform. */
} mu_update_record_t;

/** Private noncopyable owner of one automatic check. */
typedef struct {
    int dir, exists;
    struct stat original;
} mu_update_cache_t;

/** Acquire a nonblocking user-directory lock and read the last result.
 * Return NULL on success or a static error. A zero record time means stale
 * or missing. Always call close, including when open fails. */
const char *mu_update_cache_open(mu_update_cache_t *cache, uint64_t now, mu_update_record_t *record);
/** Replace only a previously validated cache under lock. Return nonzero on
 * success. Input is a verified result or a failed attempt with empty version. */
int mu_update_cache_save(mu_update_cache_t *cache, const mu_update_record_t *record);
/** Release the lock. Returns zero on cleanup failure. */
int mu_update_cache_close(mu_update_cache_t *cache);
#endif
