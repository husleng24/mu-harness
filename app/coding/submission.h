#ifndef MU_SUBMISSION_H
#define MU_SUBMISSION_H
#include "agents.h"
#include "repository.h"
#include "mu_store.h"

/** @file submission.h
 * @brief One-shot coding application. No terminal, credential or transport dependency.
 */
/** Explicit task selection. Use mu_run_options_defaults(), then supply text,
 * workspace, read consent, steps and a positive dispatch grant. The application
 * owns the scope's services, receipt, delegation, reports and memory binding;
 * do not supply external owners. No persistence or delivery by default.
 * A repository lease may use a fresh journal outside the lease filesystem
 * and toolchain, never a parent or recall. Its scope is the disposable
 * candidate, not the source tree. No automatic continuation or export. */
typedef struct {
    mu_task_options_t task;
    mu_memory_options_t memory; /**< One-task policy. Set to (mu_memory_options_t){.mode=MU_MEMORY_NATIVE}
        for measured context and native effect receipts. Supply a model with measurement support.
        For repository tasks Native requires an autonomous deployment.
        A caller-supplied task.runtime cannot attest that scope.
        Use memory.mode as the single source of the selection, including its display name. */
    const char *directory; /**< Explicit journal directory, or NULL. */
    size_t parent; /**< Handoff source; zero for a fresh task. */
    const char *recall; /**< Explicit read-only knowledge directory, or NULL. */
    const char *key, *version; /**< Required exact note selection for recall only. */
    int activity; /**< Frontend requests local operation metadata. */
    int diff; /**< Include local text changes in the report. */
    const char *track; /**< Optional selected baseline before the first action. */
    const char *actual, *reference; /**< Required comparison pair or both NULL. */
    int check_feedback; /**< Share snapshot verdicts for approved operations on actual. */
    const mu_repository_config_t *repository; /**< Optional trusted one-shot deployment. Borrow unchanged through
        submission and any subsequent review owner. Leave task.workspace, workspace_id and runtime NULL.
        Supplies a manifest, not permissions. Require read consent and a command deadline of
        1..30000 ms, or 1..180000 ms when repository->full_build is set.
        Grant neither write nor exec for read-only work, both for command execution. */
    const char *input_selection; /**< Optional initial file selection for an autonomous Native
        repository with a journal. Borrow unchanged through submission close, including
        continuation. The trusted caller guarantees a single compact UTF-8 JSON object
        with unique keys and consent to send and record it, describing only the supplied
        inputs. USER evidence, never authority. Above MU_CONTEXT_ATTACHMENT_CAP bytes
        or the remaining journal payload, attach an unavailable marker instead of
        partial paths. Preparation fails if even the marker cannot fit. */
} mu_run_options_t;

/** Callbacks are synchronous; never reenter or retain callback arguments.
 * No scheduling on missing consent. context is also the child approval context. */
typedef struct {
    void *context;
    mu_cancel_t cancel;
    mu_host_authorization_t (*authorize)(void *context, const mu_request_t *request);
    mu_agent_factory_t child;
    mu_agent_review_t review_child;
    /** Optional root metadata notification before opening any journal. Zero stops preparation. */
    int (*loaded)(void *context, int present, size_t bytes, const char *warnings);
    /** Required to launch a configured service. Discovery is not call approval. */
    mu_host_authorization_t (*launch)(void *context, const char *command);
    /** Optional local discovery display. Zero stops the service before inference. */
    int (*discovered)(void *context, const char *info);
    /** Required for CAPACITY and NATIVE. Use the preflight matching the
     * same main model adapter passed to mu_submission_run. */
    mu_model_measure_fn measure;
    /** Only for journaled autonomous repositories. Receives published
     * batches as in mu_host_config_t.observe, plus the task's remaining
     * model and action steps after this batch, across Runs. Zero means
     * no further steps. Update observers to accept the third argument. */
    int (*observe)(void *context, const mu_context_t *records, size_t steps_left);
    /** Optional admission check for a journaled autonomous Native task only.
     * Same context and contract as mu_host_config_t.reserve_model. Return zero
     * to decline this dispatch before any attempt. This does not cancel the
     * task or authorize delivery. Zero-initialize and recompile older callers. */
    int (*reserve_model)(void *context);
} mu_submission_policy_t;

typedef struct mu_submission mu_submission_t; /**< Exclusive task and optional repository owner. */
/** Independent facts. No Host result before dispatch; no approval implied by
 * a preview. All pointers (including retained adapter states) belong to the
 * submission. Do not close or modify them. Inspect only between calls. */
typedef struct {
    mu_local_scope_t scope; /**< Frozen approval scope; not authorization. */
    const mu_receipt_t *receipt;
    const char *summary_instructions; /**< NULL means no auxiliary model. */
    const char *isolated_output; /**< Sole writable leaf for the Darwin candidate, otherwise NULL. */
    int dispatched;
    mu_result_t api;
    mu_session_result_t session; /**< Meaningful when dispatched and api == MU_OK. */
    size_t summary_limit, child_http, http; /**< Byte bound, child attempts and total known attempts. */
    size_t run; /**< Persistent run ID or zero. */
    const mu_host_journal_t *journal; /**< Borrow for read-only activity inspection after finish. */
    int archive_error, pending_unknown;
    mu_store_pending_t pending;
    const char *children, *report, *settlement, *check_error;
    int incomplete, cancelled; /**< Required inspection missing or cancelled, not an inferred rollback. */
    int ready; /**< Protocol and selected gates passed. Does not imply goal success or delivery. */
    const mu_record_t *model_failure; /**< Correlated, committed failed decision or NULL. Not authority. */
    int partial_review; /**< A settled autonomous repository may be frozen after a budget stop
        or model failure. Mutually exclusive with ready. */
    int can_continue; /**< A first failed Run has a settled candidate and unspent steps and
        requests. Requires separate authorization and fresh time admission. */
    const char *preview; /**< Complete local preview requiring separate approval, or NULL. */
    mu_comparison_t comparison; /**< Selected final inspection, zero if none or unavailable. */
} mu_submission_result_t;

/** Same selection as the default CLI (Decision, two recent groups). No
 * workspace, task, grant, service, credential access or implicit approval. */
mu_run_options_t mu_run_options_defaults(void);
/** Check whether the requested history and execution scopes can coexist,
 * including on a draft. No I/O or grants. Submission rechecks before open. */
int mu_run_scope_compatible(const mu_run_options_t *options);
/** Select static main model instructions without opening a workspace or
 * journal. Bind a provider to the same immutable selection before open. */
const char *mu_submission_instructions(const mu_run_options_t *options);
/** Prepare once without inference or service launch. Copy options and policy;
 * borrow immutable strings and callback state through successful close. The
 * loaded callback may report root metadata before a subsequent failure.
 * Returns NULL on success or a static diagnostic. On *any* return close a
 * non-NULL owner. On failure inspect diagnostics only; never dispatch. */
const char *mu_submission_open(const mu_run_options_t *options, const mu_submission_policy_t *policy,
                               mu_submission_t **owner);
/** Borrow metadata until the next operation or close. NULL once review or close begins. No I/O. */
const mu_submission_result_t *mu_submission_result(const mu_submission_t *owner);
/** Whether to offer manual review after a committed main-model failure.
 * Supply only the correlated facts from the failed dispatch. unsent means
 * confirmed interruption before sending, rejection is a fully received
 * rejection status or zero. Suppress the hint on subsequent cancellation
 * or incomplete display. No I/O, approval or automatic continuation. */
int mu_submission_can_review(const mu_submission_t *owner, int unsent, long rejection);
/** Dispatch at most once per preparation, settle services, account for attempts, check selected
 * evidence and finish the journal even on an unsuccessful Host outcome. Supply
 * fresh model bindings; provide a summary iff requested. Owners and release
 * remain with the caller until successful close. Optional attempts callbacks
 * report totals for this submission only. A diagnostic means no dispatch;
 * otherwise inspect the result, including API, cleanup and persistence facts. */
const char *mu_submission_run(mu_submission_t *owner, const mu_agent_model_t *model,
                              const mu_agent_model_t *summary);
/** After separate operator approval of the exact preview only. Consume once;
 * receipt holds MU_LOCAL_OUTPUT_CAP+1 bytes. On diagnostic inspect any returned
 * untrusted receipt; never retry an uncertain publication. */
const char *mu_submission_accept(mu_submission_t *owner, char *receipt, size_t capacity);
/** Prepare one explicitly authorized follow-up after can_continue, before review.
 * The nonempty instruction (at most MU_CONTEXT_TASK_CAP bytes) must be independent
 * of previous result borrows and remain valid through close. Invalidates all old
 * borrows. Closes the failed task, reads current rules and attaches bounded public
 * evidence to a fresh task under the same repository lease and journal lock.
 * No private history, pending actions or fresh budget. No model or action runs here.
 * NULL means supply fresh bindings to mu_submission_run. On error close only.
 * Same serialized caller, policy and restrictions as mu_submission_open. */
const char *mu_submission_continue_repository(mu_submission_t *owner, const char *instruction);

/** Start independent checking after inspecting a repository-backed submission
 * with ready or partial_review set. A partial review remains incomplete.
 * Supply separately authorized argv and private expected stdout as in
 * mu_repository_review. All arguments and output slots are required.
 * For autonomous repositories argv[0] may be NULL. Inspect
 * mu_repository_verified separately; a patch may be unverified or failed.
 * Consumes the submission and invalidates all result borrows. On success,
 * *owner is NULL and *review owns both leases and any borrowed *patch.
 * Successful full builds with no changes have NULL *patch. Close the
 * returned review without publishing in that case.
 * Require separate approval of the exact patch and target before calling
 * mu_repository_publish; always mu_repository_close the review. On error
 * inspect facts, then only mu_submission_close the retained owner. No
 * publication, retry or fallback. Uses the original cancellation policy. */
const char *mu_submission_review_repository(mu_submission_t **owner, const char *const *argv,
    const char *expected, mu_execution_t *facts, const char **patch, mu_repository_t **review);

/** Close a possibly partial owner and set it to NULL on release. A diagnostic
 * may report a failed final Store close even after release. If still non-NULL,
 * retain all configuration and retry cleanup only, never the work. */
const char *mu_submission_close(mu_submission_t **owner);
#endif
