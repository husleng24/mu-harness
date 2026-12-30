#ifndef MU_CONVERSATION_H
#define MU_CONVERSATION_H
#include "agents.h"
#include "task_resources.h"
#include "store/history.h"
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
/** Optional bindings for one model lifetime. A revision requires a history;
 * a child factory and reviewer are required for owned delegation only. */
typedef struct {
    mu_history_t *history; /**< Exclusive borrow through close. No implicit selection. */
    const mu_history_ref_t *revision; /**< Selected fence, borrowed through start only. */
    mu_agent_factory_t child; /**< Constructs a fresh adapter per approved assignment. */
    mu_agent_review_t review; /**< Uses the authorization context of each Run. */
} mu_conversation_binding_t;
/** Derive an instance selection from a workbench's already authorized task.
 * Requires a task receipt. Seed a fresh metered task from requests once; an
 * offline task without delegation or an existing grant remains unmetered.
 * A known offline receipt requires an explicit grant before metered work.
 * A pending plan without an explicitly accepted revision loses effect grants.
 * The accepted plan supplies guidance, never permissions. Returns zero if
 * exhausted, missing a receipt or given one-shot options (repository lease,
 * check supervisor or isolated output). Both outputs remain unchanged on
 * failure. No provider or workspace I/O. */
int mu_conversation_prepare(const mu_task_options_t *task, int metered, const mu_plan_t *accepted,
                            mu_task_options_t *instance);
/** Like mu_conversation_open with explicit history or delegation bindings.
 * No history support means any requested history is rejected. The session
 * closes any delegation queue it creates, never a borrowed queue.
 * A selected history requires the same workspace path and pinned identity.
 * Before binding a revision, reconcile unconfirmed resources and load its
 * receipt with mu_history_receipt if present. Only an explicitly authorized
 * grant may be added. Keep recovered charges, including unsettled holds,
 * and known attempt counts. Continue an outstanding plan read-only at its
 * current or a newer revision, or supply its explicitly accepted revision.
 * Failure creates no turn or model request. */
mu_conversation_t *mu_conversation_start(const mu_task_options_t *options, const mu_model_adapter_t *model,
    const mu_conversation_binding_t *binding, const char **error);
/** Sample idle workbench resources and checkpoint a changed live count or
 * an explicitly requested local update at the bound revision. Pass NULL before
 * starting a session. The receipt must be the one bound to the session. On
 * success saved indicates a revision advance. Never creates a USER or retries. */
const char *mu_conversation_sync(mu_conversation_t *session, const mu_task_resources_t *resources,
    mu_receipt_t *receipt, int force, int *saved);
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
/** Open a new model lifetime with an explicitly selected history. A NULL
 * revision starts a new saved session. Selection may read local metadata but
 * only USER publication creates a turn. Borrows the exclusive history through
 * successful close. Workspace and receipt checks follow mu_conversation_start. */
mu_conversation_t *mu_conversation_open_saved(const mu_task_options_t *options,
    const mu_model_adapter_t *model, mu_history_t *history, const mu_history_ref_t *revision,
    const char **error);
/** Frozen save mode of an idle Conversation. NULL is not recording. */
int mu_conversation_recording(const mu_conversation_t *session);
#endif
/** Check local and (if selected) saved effects when idle. A clear result is
 * not authorization. On error return a diagnostic and leave blocked unchanged. */
const char *mu_conversation_effects(mu_conversation_t *session, int *blocked);
/** Source of a refusal before authorization, not current permission. */
typedef enum {
    MU_REVIEW_NONE, /**< No request denied for pending effects in this Run. */
    MU_REVIEW_LOCAL, /**< Check the volatile task, including operator transfers. */
    MU_REVIEW_HISTORY /**< Check the selected history collection. */
} mu_review_source_t;
/** Source of a pending-effect refusal in the most recent Run. Query only
 * after return. A failed lookup instead stops with an authorization error. */
mu_review_source_t mu_conversation_blocked(const mu_conversation_t *session);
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
 * The application denies further effectful requests before approval while an
 * earlier effect needs reconciliation. Read-only requests still require the
 * caller's policy. On volatile sessions inspect the task receipt or query
 * mu_conversation_effects. Without an external receipt the gate lasts for
 * this instance only. An approval cancelled before dispatch is not an effect.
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
