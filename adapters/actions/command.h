#ifndef MU_ACTION_COMMAND_H
#define MU_ACTION_COMMAND_H
#include "env.h"
#include "shared/json.h"

/** @file command.h
 * @brief Read-only Bash identity shared by dispatch and historical reports.
 */
/** Decode an exact foreground proposal. On success return nonzero, borrow
 * cwd and script from root and copy the selected span (zero length if none).
 * A boolean test marker is optional metadata, never part of command identity.
 * No authorization, lookup of live logs, runtime or command execution. */
int mu_bash_decode(yyjson_val *root, const char **cwd, const char **script, mu_log_span_t *source);
/** Compare explicit selections, including the no-source case. */
int mu_bash_same_source(const mu_log_span_t *a, const mu_log_span_t *b);
/** Check a historical result against the selection. A nonempty span requires
 * a prepared copy covered by the complete sampled log. Never proves consumption. */
int mu_bash_disclosed(const mu_log_span_t *source, yyjson_val *result);
#endif
