#ifndef MU_SESSION_H
#define MU_SESSION_H
#include "task.h"
/** @file session.h
 * @brief Application-owned bounded conversation; no second Agent loop.
 */
typedef struct mu_session mu_session_t; /**< Exclusive owner; all calls serialized. */
/** Run assembly outcome, separate from the returned Host/task outcome. */
typedef enum {
    MU_SESSION_RESULT, /**< A Host result is available, even for unsuccessful tasks. */
    MU_SESSION_CANCELLED, /**< Cancelled before Host execution; no new decision. */
    MU_SESSION_ERROR /**< Assembly/API failure without a Host result; diagnostic set. */
} mu_session_result_t;
/** Allocate existing bounded storage, without model/credential/tool/rule I/O.
 * Options and model descriptor are copied; their strings/configuration must stay
 * immutable/live until successful close. text is supplied separately per run.
 * @return Owned session, or NULL with a static diagnostic and no retained resources.
 */
mu_session_t *mu_session_open(const mu_task_options_t *options,
    const mu_model_adapter_t *model, const char **error);
/** Execute an explicit user message through shared task assembly and Host.
 * config and callback state are borrowed only through return. Host record views
 * borrow storage until next Run/close; static error may also report retained cleanup.
 * All unsuccessful outcomes freeze the session. Subsequent calls then perform
 * no work until an explicit new session is created after close.
 * @return Assembly result; inspect the Host result only for MU_SESSION_RESULT.
 */
mu_session_result_t mu_session_run(mu_session_t *session, const char *text,
    const mu_host_config_t *config, mu_host_result_t *result, const char **error);
/** @return Whether a new user Run can be admitted; query only when no run is active. */
int mu_session_ready(const mu_session_t *session);
/** @return Committed-only borrowed prefix; query only when no run is active. */
mu_context_t mu_session_context(const mu_session_t *session);
/** Release retained task cleanup, then the native model and storage; NULL succeeds.
 * Nonzero retains the entire owner and its external configuration for explicit
 * cleanup only. Never replay work. Successful close invalidates all borrows.
 */
int mu_session_close(mu_session_t *session);
#endif
