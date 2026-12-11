#include "context.h"
#include "tools/workspace.h"
#include "shared/json.h"
#include <stdlib.h>
#include <string.h>

/* Two 16 KiB inputs expand to at most six JSON bytes per input byte. The pool
 * covers that encoding, its temporary growth and the fixed handful of nodes. */
#define CONTEXT_POOL 524288u
#define CONTEXT_CAP (6u * (MU_CONTEXT_TASK_CAP + MU_CONTEXT_RULES_CAP) + 256u)

mu_context_result_t mu_task_context_load(const char *workspace, const char *task,
    const mu_cancel_t *cancel, mu_task_context_t *context, const char **error)
{
    char *rules = NULL, *copy = NULL;
    const char *encoded;
    void *memory = NULL;
    size_t task_size, rules_size = 0, size;
    mu_workspace_result_t read_result;
    mu_context_result_t result = MU_CONTEXT_ERROR;
    yyjson_alc allocator;
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *root, *project;
    *context = (mu_task_context_t){0};
    *error = "Task is empty or exceeds context capacity";
    if (task == NULL || (task_size = strlen(task)) == 0 || task_size > MU_CONTEXT_TASK_CAP) return result;
    *error = "Context loading cancelled";
    if (cancel->requested != NULL && cancel->requested(cancel->context)) return MU_CONTEXT_CANCELLED;
    *error = "Context allocation failed";
    rules = malloc(MU_CONTEXT_RULES_CAP + 1u);
    if (rules == NULL) goto done;
    read_result = mu_workspace_read_text(workspace, "AGENTS.md", cancel, rules, MU_CONTEXT_RULES_CAP + 1u, &rules_size, error);
    if (read_result == MU_WORKSPACE_CANCELLED) { result = MU_CONTEXT_CANCELLED; goto done; }
    if (read_result == MU_WORKSPACE_ERROR) goto done;
    *error = "Context allocation failed";
    memory = malloc(CONTEXT_POOL);
    if (memory == NULL || !yyjson_alc_pool_init(&allocator, memory, CONTEXT_POOL) ||
        (doc = yyjson_mut_doc_new(&allocator)) == NULL) goto done;
    /* Always frame the task, even without rules: a user's JSON-shaped task
     * must not masquerade as the application's provenance envelope. */
    root = yyjson_mut_obj(doc);
    project = read_result == MU_WORKSPACE_OK ? yyjson_mut_obj(doc) : yyjson_mut_null(doc);
    if (root == NULL || project == NULL || !yyjson_mut_obj_add_str(doc, root, "task", task) ||
        !yyjson_mut_obj_add_val(doc, root, "workspace_rules", project)) goto done;
    if (read_result == MU_WORKSPACE_OK &&
        (!yyjson_mut_obj_add_str(doc, project, "source", "workspace-root/AGENTS.md") ||
         !yyjson_mut_obj_add_strn(doc, project, "content", rules, rules_size))) goto done;
    yyjson_mut_doc_set_root(doc, root);
    *error = "Task/context is invalid UTF-8 or exceeds encoding capacity";
    encoded = yyjson_mut_write_opts(doc, 0, &allocator, &size, NULL);
    if (encoded == NULL || size > CONTEXT_CAP) goto done;
    *error = "Context allocation failed";
    copy = malloc(size + 1);
    if (copy == NULL) goto done;
    memcpy(copy, encoded, size); copy[size] = 0;
    *error = "Context loading cancelled";
    if (cancel->requested != NULL && cancel->requested(cancel->context)) { result = MU_CONTEXT_CANCELLED; goto done; }
    context->input = (mu_bytes_t){(const unsigned char *)copy, size}; copy = NULL;
    context->rules_bytes = rules_size; context->rules_present = read_result == MU_WORKSPACE_OK;
    result = MU_CONTEXT_OK; *error = NULL;
done:
    free(copy);
    if (doc != NULL) yyjson_mut_doc_free(doc);
    free(memory); free(rules);
    return result;
}
void mu_task_context_close(mu_task_context_t *context)
{
    if (context != NULL) { free((void *)context->input.data); *context = (mu_task_context_t){0}; }
}
