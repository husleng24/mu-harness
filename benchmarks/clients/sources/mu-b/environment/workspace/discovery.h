#ifndef MU_DISCOVERY_H
#define MU_DISCOVERY_H
#include "environment.h"
/** @file discovery.h
 * @brief Bounded workspace reads on Linux and macOS without an agent/tool request.
 */
#define MU_WORKSPACE_MATCH_LIMIT 128u /**< Maximum matches in one discovery result. */
typedef struct {
    char directory[MU_WORKSPACE_PATH_CAP];
    char pattern[257], literal[257];
    int recursive;
} mu_scan_query_t;
typedef struct {
    size_t line, position, offset, length;
    const char *snippet;
    size_t size;
} mu_scan_hit_t;
typedef struct {
    size_t scanned, skipped, excluded, pruned;
    int entry_limit, depth_limit, truncated, byte_limit;
    char gap_path[MU_WORKSPACE_PATH_CAP];
    const char *gap_reason;
    int file_close, directory_close;
} mu_scan_result_t;
/** Synchronously consume one borrowed entry (hit is NULL for name scans).
 * Return 1 to accept, 0 to report a result limit, negative to abort. Never
 * reenter this environment. Discard all entries if the scan returns an error. */
typedef int (*mu_scan_visit_t)(void *context, const char *path, int directory, const mu_scan_hit_t *hit);
/** Nonzero for a valid scan specification. No I/O or authorization. */
int mu_scan_valid(const mu_scan_query_t *query);
/** Scan an authorized directory in byte order. Query strings are terminated
 * UTF-8; a basename uses '*' as its only wildcard. An empty literal selects
 * names only. A nonempty single-line literal opts into file reads. Skip
 * hidden names, links, special files and nested node_modules. A gap limits
 * coverage even on success. Inspect cleanup flags on any static diagnostic. */
const char *mu_workspace_scan(mu_environment_t *env, const mu_scan_query_t *query,
    const mu_cancel_t *cancel, mu_scan_visit_t visit, void *context, mu_scan_result_t *result);
/** A single directory listing. Do not move the owner while using its entries. */
typedef struct {
    size_t count; /**< Number of available entries, possibly zero. */
    int partial; /**< Scan or result limits, or entries that could not be inspected. */
    const char *entries[MU_WORKSPACE_MATCH_LIMIT]; /**< Borrow storage until the next call. */
    char storage[32768]; /**< NUL-terminated relative UTF-8 paths, unsafe for raw terminal output. */
} mu_workspace_paths_t;
/** List literal prefix matches in byte order of the original directory names.
 * Prefix is a relative UTF-8 path fragment, possibly empty or ending with /.
 * Asterisk is literal. Directory results end with /. Uses find_paths metadata
 * checks and scan budget. No file contents, hidden paths, links or special
 * files are read. If supplied, expected must match the opened root directory.
 * All other arguments are non-NULL, disjoint and borrowed for this call.
 * @param[in] workspace Authorized absolute root.
 * @param[in] expected Optional required root identity.
 * @param[in] prefix Relative directory and final name prefix.
 * @param[in] cancel Cooperative cancellation descriptor.
 * @param[out] paths Owns the returned entries until reuse.
 * @return NULL on success (check partial), otherwise a static diagnostic
 * with zero entries. Cancellation discards all matches.
 */
const char *mu_workspace_complete(const char *workspace, const mu_workspace_id_t *expected, const char *prefix,
    const mu_cancel_t *cancel, mu_workspace_paths_t *paths);
#endif
