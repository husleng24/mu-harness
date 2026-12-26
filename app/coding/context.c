#include "context.h"
#include "shared/image_limits.h"
#include "workspace/snapshot.h"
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
    return mu_task_context_load_turn(workspace, NULL, (mu_turn_input_t){.text = task}, cancel, context, error);
}
mu_context_result_t mu_task_context_load_turn(const char *workspace, const mu_workspace_id_t *expected, mu_turn_input_t input,
    const mu_cancel_t *cancel, mu_task_context_t *context, const char **error)
{
    const char *task = input.text;
    mu_json_t fact = {0};
    size_t extra = input.attachment ? strlen(input.attachment) : 0;
    size_t pool;
    char *rules = NULL, *copy = NULL;
    const char *encoded;
    void *memory = NULL;
    size_t task_size, rules_size = 0, size;
    mu_workspace_result_t read_result;
    mu_workspace_id_t opened;
    mu_context_result_t result = MU_CONTEXT_ERROR;
    yyjson_alc allocator;
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *root, *project;
    *context = (mu_task_context_t){0};
    *error = "Task is empty or exceeds context capacity";
    if (task == NULL || (task_size = strlen(task)) == 0 || task_size > MU_CONTEXT_TASK_CAP) return result;
    *error = "Invalid or oversized user attachment";
    if (input.png.size && (input.png.size > MU_IMAGE_BYTES || !input.png.data || input.source != MU_INPUT_PLAIN))
        return result;
    if (extra > MU_CONTEXT_ATTACHMENT_CAP || (input.source == MU_INPUT_PLAIN) != (input.attachment == NULL) ||
        (input.source != MU_INPUT_PLAIN && input.source != MU_INPUT_HANDOFF && input.source != MU_INPUT_SHELL)) return result;
    /* The validated object is borrowed raw. The writer's geometric growth
     * can retain previous buffers in the pool. Budget both growth and final
     * output, without charging ordinary inputs for a maximum-size handoff. */
    pool = CONTEXT_POOL + 4 * extra;
    *error = "Context loading cancelled";
    if (cancel->requested != NULL && cancel->requested(cancel->context)) return MU_CONTEXT_CANCELLED;
    *error = "Context allocation failed";
    rules = malloc(MU_CONTEXT_RULES_CAP + 1u);
    if (rules == NULL) goto done;
    read_result = mu_workspace_read_text(workspace, expected, "AGENTS.md", cancel, rules,
                                        MU_CONTEXT_RULES_CAP + 1u, &rules_size, &opened, error);
    if (read_result == MU_WORKSPACE_CANCELLED) { result = MU_CONTEXT_CANCELLED; goto done; }
    if (read_result == MU_WORKSPACE_ERROR) goto done;
    *error = "Context allocation failed";
    memory = malloc(pool);
    if (memory == NULL || !yyjson_alc_pool_init(&allocator, memory, pool) ||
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
    if (input.png.size && !yyjson_mut_obj_add_uint(doc, root, "png_bytes", input.png.size)) goto done;
    if (input.attachment) {
        yyjson_mut_val *item;
        *error = "Invalid or oversized user attachment";
        if (!mu_json_read(&fact, input.attachment, extra, MU_CONTEXT_ATTACHMENT_CAP) ||
            !yyjson_is_obj(yyjson_doc_get_root(fact.doc)) || !mu_json_tree(yyjson_doc_get_root(fact.doc)) ||
            !(item = yyjson_mut_rawn(doc, input.attachment, extra))) goto done;
        if (input.source == MU_INPUT_HANDOFF) {
            yyjson_mut_val *items = yyjson_mut_arr(doc);
            if (!items || !yyjson_mut_arr_append(items, item) || !yyjson_mut_obj_add_val(doc, root, "handoff", items)) goto done;
        } else if (!yyjson_mut_obj_add_val(doc, root, "user_shell", item)) goto done;
    }
    yyjson_mut_doc_set_root(doc, root);
    *error = "Task/context is invalid UTF-8 or exceeds encoding capacity";
    encoded = yyjson_mut_write_opts(doc, 0, &allocator, &size, NULL);
    if (encoded == NULL || size > CONTEXT_CAP + extra) goto done;
    *error = "Context allocation failed";
    copy = malloc(size + 1);
    if (copy == NULL) goto done;
    memcpy(copy, encoded, size); copy[size] = 0;
    *error = "Context loading cancelled";
    if (cancel->requested != NULL && cancel->requested(cancel->context)) { result = MU_CONTEXT_CANCELLED; goto done; }
    context->input = (mu_bytes_t){(const unsigned char *)copy, size}; copy = NULL;
    context->workspace_id = opened;
    context->rules_bytes = rules_size; context->rules_present = read_result == MU_WORKSPACE_OK;
    if (context->rules_present) { context->root_rules = rules; rules = NULL; }
    result = MU_CONTEXT_OK; *error = NULL;
done:
    mu_json_close(&fact);
    free(copy);
    if (doc != NULL) yyjson_mut_doc_free(doc);
    free(memory); free(rules);
    return result;
}
int mu_task_context_steer(const char *text, mu_task_context_t *context)
{
    yyjson_mut_doc *doc;
    yyjson_mut_val *root;
    size_t size;
    char *encoded = NULL;
    *context = (mu_task_context_t){0};
    if (!text || !*text || strlen(text) > MU_CONTEXT_TASK_CAP) return 0;
    /* Two fields and one bounded string. A JSON-shaped task cannot inject
     * a second set of rules or another attachment into this Run. */
    doc = yyjson_mut_doc_new(NULL);
    if (!doc) return 0;
    root = yyjson_mut_obj(doc);
    if (root && yyjson_mut_obj_add_str(doc, root, "task", text) &&
        yyjson_mut_obj_add_bool(doc, root, "steering", true))
        encoded = yyjson_mut_val_write(root, 0, &size);
    yyjson_mut_doc_free(doc);
    if (!encoded) return 0;
    context->input = (mu_bytes_t){(const unsigned char *)encoded, size};
    return 1;
}
int mu_task_context_add(mu_task_context_t *context, const char *key, const char *value)
{
    mu_bytes_t original = context->input;
    size_t k = strlen(key), n = strlen(value), cap = CONTEXT_CAP + MU_CONTEXT_ATTACHMENT_CAP, size;
    unsigned char *text, *at;
    if (!k || k > 32 || strspn(key, "abcdefghijklmnopqrstuvwxyz_") != k ||
        !original.size || original.size > cap || original.data[original.size-1] != '}' ||
        n < 2 || n > cap || value[0] != '{' || value[n-1] != '}' ||
        original.size + k + n + 4 > cap) return 0;
    size = original.size + k + n + 4;
    text = realloc((void *)original.data, size + 1);
    if (!text) return 0;
    at = text + original.size - 1;
    *at++ = ','; *at++ = '"';
    memcpy(at, key, k); at += k;
    *at++ = '"'; *at++ = ':';
    memcpy(at, value, n); at += n;
    *at++ = '}'; *at = 0;
    context->input = (mu_bytes_t){text, size};
    return 1;
}
void mu_task_context_close(mu_task_context_t *context)
{
    if (context != NULL) { free((void *)context->input.data); free(context->root_rules); *context = (mu_task_context_t){0}; }
}
