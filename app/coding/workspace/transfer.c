#include "transfer.h"
#include "shared/mutation.h"
#include <stdlib.h>
#include <string.h>

int mu_workspace_transfer(mu_environment_t *env, const char *path, const char *before,
    const char *after, const mu_cancel_t *cancel, mu_changes_t *changes, char receipt[MU_LOCAL_OUTPUT_CAP])
{
    size_t old_size = before ? strlen(before) : 0, size = strlen(after);
    char *change = mu_change_json(path, before ? before : "", old_size, after, size);
    mu_replacement_t result = {.error="result_capacity"};
    int n;
    /* The caller already inspected the approved preimage. The environment
     * compares it again at the actual target. Never borrow model state for
     * a local transfer; request zero denotes the operator in the report. */
    if (change) {
        if (changes && !mu_changes_prepare(changes, path, before, old_size, after, size))
            result.error = "change_report_capacity";
        else {
            result = mu_environment_replace(env, path, before, after, cancel);
            if (changes) mu_changes_finish(changes, 0, result.applied, result.durable, result.cleanup_error != NULL);
        }
    }
    n = mu_write_receipt(receipt, result, change, "");
    free(change);
    return n < 0 || result.error != NULL;
}
