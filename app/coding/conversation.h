#ifndef MU_CONVERSATION_H
#define MU_CONVERSATION_H
#include "task.h"
/** @file conversation.h
 * @brief Application-owned bounded conversation; no second Agent loop.
 */
typedef struct mu_conversation mu_conversation_t; /**< Exclusive owner; all calls serialized. */
/** Run assembly outcome, separate from the returned Host/task outcome. */
typedef enum {
    MU_CONVERSATION_RESULT, /**< A Host result is available, even for unsuccessful tasks. */
    MU_CONVERSATION_CANCELLED, /**< Cancelled before Host execution; no new decision. */
    MU_CONVERSATION_ERROR /**< Assembly/API failure without a Host result; diagnostic set. */
} mu_conversation_result_t;
/** Allocate existing bounded storage, without model/credential/tool/rule I/O.
 * Requires read/send consent. Pins the opened workspace identity, checks any
 * supplied identity, narrows planning grants and prepares cross-Run resources.
 * No one-shot candidate, service launch or implicit execution permission.
 * Options and model descriptor are copied. Keep borrowed strings, model
 * configuration, optional receipt and any supplied scope owners live through
 * successful close. Missing resources (including foreground logs with exec)
 * belong to this conversation. Supply text per Run.
 * @return Owned session, or NULL with a static diagnostic and no retained resources.
 */
mu_conversation_t *mu_conversation_open(const mu_task_options_t *options,
    const mu_model_adapter_t *model, const char **error);
#ifdef MU_WITH_STORE
#include "store/history.h"
/** Open a new model lifetime with an explicitly selected history. A NULL
 * revision starts a new saved session. Selection may read local metadata but
 * only USER publication creates a turn. Borrows the exclusive history through
 * successful close. All other ownership rules follow mu_conversation_open. */
mu_conversation_t *mu_conversation_open_saved(const mu_task_options_t *options,
    const mu_model_adapter_t *model, mu_history_t *history, const mu_history_ref_t *revision,
    const char **error);
/** Frozen save mode of an idle Conversation. NULL is not recording. */
int mu_conversation_recording(const mu_conversation_t *session);
/** For the worker during authorization only. Check whether a prior unresolved
 * effect prevents requesting a new approval. A clear result grants no
 * authority. On error return a diagnostic and leave blocked unchanged. */
const char *mu_conversation_effects(mu_conversation_t *session, int *blocked);
#endif
/** Borrow the session's frozen task options through close. text is always NULL.
 * Use these options for per-turn approval, never a second mutable setup copy.
 */
const mu_task_options_t *mu_conversation_options(const mu_conversation_t *session);
/** Execute an explicit user message through shared task assembly and Host.
 * A selected historical observation is accepted only on a fresh session.
 * Input, config and callback state are borrowed only through return. A
 * funded receipt or delegated tasks own the Host dispatch gate. HTTP attempts
 * are counted separately from the grant consumed before model preparation.
 * Host record views borrow storage until the next Run or close. The static
 * diagnostic may also report retained cleanup.
 * All unsuccessful outcomes freeze the session and request cleanup of borrowed
 * job and MCP processes, even on failure before USER publication. Their owners
 * retain the terminal evidence. An existing saved receipt can advance without
 * a new turn. Subsequent calls perform no work until a new session is created.
 * @return Assembly result; inspect the Host result only for MU_CONVERSATION_RESULT.
 */
mu_conversation_result_t mu_conversation_run(mu_conversation_t *session, mu_turn_input_t input,
    const mu_host_config_t *config, mu_host_result_t *result, const char **error);
/** @return Whether a new user Run can be admitted; query only when no run is active. */
int mu_conversation_ready(const mu_conversation_t *session);
/** @return Committed-only borrowed prefix; query only when no run is active. */
mu_context_t mu_conversation_context(const mu_conversation_t *session);
/** Stop owned processes, settle their receipt, then release retained task
 * cleanup, the native model, owned resources and storage. NULL succeeds.
 * Failed persistence is reported once, never retried by another close.
 * Nonzero retains the entire owner and its external configuration for explicit
 * cleanup only. Never replay work. Successful close invalidates all borrows.
 */
int mu_conversation_close(mu_conversation_t *session);
#endif
