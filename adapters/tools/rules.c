#include "rules.h"
#include "local_internal.h"
#include "shared/json.h"
#include "workspace.h"
#include <stdlib.h>
#include <string.h>

#define RULE_TEXT 16384u
#define RULE_TOTAL 131072u
#define RULE_FILE "AGENTS.md"

typedef struct {
    char *path, *text;
    size_t model;
} version_t;
struct mu_rules {
    const char *workspace;
    const mu_workspace_id_t *identity;
    size_t count, bytes;
    version_t entries[MU_DIRECTORY_RULE_CAP];
};
static char *copy(const char *value)
{
    char *out = malloc(strlen(value) + 1);
    return out ? strcpy(out, value) : NULL;
}
static void release(version_t *p)
{
    free(p->path);
    free(p->text);
}
void mu_rules_close(mu_rules_t *r)
{
    size_t i;
    if (!r) return;
    for (i = 0; i < r->count; ++i) release(&r->entries[i]);
    free(r);
}

mu_rules_t *mu_rules_open(const char *workspace, const mu_workspace_id_t *identity, const char *root)
{
    mu_rules_t *r;
    if (!workspace || !identity || (root && strlen(root) > RULE_TEXT)) return NULL;
    r = calloc(1, sizeof(*r));
    if (!r) return NULL;
    r->workspace = workspace;
    r->identity = identity;
    if (root) {
        r->count = 1;
        r->bytes = strlen(root);
        r->entries[0] = (version_t){copy(RULE_FILE), copy(root), 0};
        if (!r->entries[0].path || !r->entries[0].text) {
            mu_rules_close(r); return NULL;
        }
    }
    return r;
}

static version_t *find(mu_rules_t *r, const char *path)
{
    size_t i;
    for (i = 0; i < r->count; ++i)
        if (!strcmp(r->entries[i].path, path)) return &r->entries[i];
    return NULL;
}

typedef struct {
    yyjson_mut_doc *doc;
    yyjson_mut_val *items;
    size_t count, additions, bytes, fresh;
    int same_batch;
    version_t list[MU_DIRECTORY_RULE_CAP];
} updates_t;

static const char *check_path(mu_rules_t *r, const char *path, size_t model,
                              const mu_cancel_t *cancel, updates_t *updates)
{
    static const char limit[] = "Directory rule capacity exceeded. Shorten or split AGENTS.md and read again.";
    const char *error, *content, *old;
    char data[RULE_TEXT + 1u];
    size_t size;
    version_t *next, *current = find(r, path);
    yyjson_mut_doc *doc;
    yyjson_mut_val *item;
    mu_workspace_result_t read = mu_workspace_read_text(r->workspace, r->identity, path, cancel,
        data, sizeof(data), &size, NULL, &error);
    if (read != MU_WORKSPACE_OK && read != MU_WORKSPACE_MISSING)
        return "Cannot verify AGENTS.md. Inspect workspace identity, permissions, links, size and encoding.";
    content = read == MU_WORKSPACE_OK ? data : NULL;
    old = current ? current->text : NULL;
    if (content == old || (old && content && !strcmp(content, old))) {
        /* Reading in an action batch cannot teach the model that issued
         * that same batch. Only a later decision can see the observation. */
        if (current && current->model == model) updates->same_batch = 1;
        return NULL;
    }
    if (updates->count == MU_DIRECTORY_RULE_CAP || (!current && ++updates->additions > MU_DIRECTORY_RULE_CAP - r->count) ||
        size > RULE_TEXT - updates->fresh) return limit;
    updates->bytes -= old ? strlen(old) : 0;
    if (size > RULE_TOTAL - updates->bytes) return limit;
    updates->bytes += size;
    updates->fresh += size;
    next = &updates->list[updates->count++];
    *next = (version_t){copy(path), content ? copy(content) : NULL, model};
    doc = updates->doc;
    item = yyjson_mut_obj(doc);
    if (!next->path || (content && !next->text) || !item ||
        !yyjson_mut_obj_add_str(doc, item, "source", next->path) ||
        !(content ? yyjson_mut_obj_add_str(doc, item, "content", next->text)
                  : yyjson_mut_obj_add_null(doc, item, "content")) ||
        !yyjson_mut_arr_append(updates->items, item)) return "Cannot prepare directory rules";
    return NULL;
}

static const char *inspect(mu_rules_t *r, mu_local_operation_t op, const mu_request_t *req,
                           const mu_cancel_t *cancel, updates_t *updates)
{
    mu_json_t json = {0};
    mu_bytes_t args = req->data.action.action.arguments;
    size_t model = req->data.action.model_request_id;
    char path[MU_WORKSPACE_PATH_CAP];
    const char *at, *target, *error = "Cannot verify the proposed rule scope";
    size_t depth = 0;
    int command = op == MU_LOCAL_PROCESS || op == MU_LOCAL_START;
    if (!model || !mu_json_read(&json, args.data, args.size, MU_LOCAL_ARGUMENT_CAP)) return error;
    target = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(json.doc), command ? "cwd" : "path"));
    if (!target || strlen(target) >= sizeof(path) || (!(command && !strcmp(target, ".")) && !mu_local_path(target)))
        goto done;
    error = check_path(r, RULE_FILE, model, cancel, updates);
    if (!error && strcmp(target, ".")) {
        for (at = target; ; ++at) {
            size_t prefix;
            if (*at && *at != '/') continue;
            if (!*at && !command) break;
            prefix = (size_t)(at - target);
            if (++depth >= MU_DIRECTORY_RULE_CAP || prefix + 1 + sizeof(RULE_FILE) > sizeof(path)) {
                error = "Directory rule path or depth exceeds capacity";
                break;
            }
            memcpy(path, target, prefix);
            memcpy(path + prefix, "/" RULE_FILE, sizeof("/" RULE_FILE));
            error = check_path(r, path, model, cancel, updates);
            if (error || !*at) break;
        }
    }
done:
    mu_json_close(&json);
    return error;
}

static void commit(mu_rules_t *r, updates_t *pending)
{
    size_t i;
    for (i = 0; i < pending->count; ++i) {
        version_t *entry = find(r, pending->list[i].path);
        if (entry) release(entry);
        else entry = &r->entries[r->count++];
        *entry = pending->list[i];
    }
    r->bytes = pending->bytes;
    pending->count = 0;
}
static void close_updates(updates_t *pending)
{
    size_t i;
    for (i = 0; i < pending->count; ++i) release(&pending->list[i]);
    yyjson_mut_doc_free(pending->doc);
}

const char *mu_rules_check(mu_rules_t *r, mu_local_operation_t op, const mu_request_t *req,
                           const mu_cancel_t *cancel, char *buffer)
{
    static const char prefix[] = "{\"error\":\"directory_rules_changed\",\"executed\":false,"
        "\"message\":\"Directory rules changed. Reconsider this action in a later decision.\",\"directory_rules\":";
    updates_t pending = {0};
    const char *error = "Cannot prepare directory rules";
    char *json = NULL;
    size_t n = 0;
    if (!r || (op != MU_LOCAL_WRITE && op != MU_LOCAL_EDIT && op != MU_LOCAL_PROCESS && op != MU_LOCAL_START))
        return NULL;
    pending.bytes = r->bytes;
    pending.doc = yyjson_mut_doc_new(NULL);
    if (!pending.doc || !(pending.items = yyjson_mut_arr(pending.doc))) goto done;
    error = inspect(r, op, req, cancel, &pending);
    if (error) goto done;
    if (!pending.count) {
        if (pending.same_batch)
            error = "Read the new directory rules in the previous observation before proposing this action again.";
        goto done;
    }
    json = yyjson_mut_val_write(pending.items, 0, &n);
    if (!json || n > MU_LOCAL_OUTPUT_CAP - sizeof(prefix) - 1) {
        error = "Cannot fit directory guidance. Shorten or split AGENTS.md and reconsider.";
        goto done;
    }
    memcpy(buffer, prefix, sizeof(prefix) - 1);
    memcpy(buffer + sizeof(prefix) - 1, json, n);
    buffer[sizeof(prefix) - 1 + n] = '}';
    buffer[sizeof(prefix) + n] = 0;
    /* The host already reserved this refusal. Publish only after the entire
     * scope fits, and keep its originating batch blocked. If observation
     * publication fails, the host closes this instance rather than resuming. */
    commit(r, &pending);
    error = buffer;
done:
    free(json);
    close_updates(&pending);
    return error;
}

int mu_rules_read(mu_rules_t *r, mu_files_t *files, const mu_request_t *req,
                  const mu_cancel_t *cancel, char *buffer, mu_tool_output_t *output)
{
    static const char field[] = ",\"directory_rules\":";
    updates_t pending = {0};
    char *json = NULL;
    const char *error = "Cannot encode directory guidance";
    size_t n = 0, used, reserved = 0;
    int rc = 0;
    if (!r) return mu_files_read(files, req, cancel, 0, output);
    pending.bytes = r->bytes;
    pending.doc = yyjson_mut_doc_new(NULL);
    if (!pending.doc || !(pending.items = yyjson_mut_arr(pending.doc))) goto done;
    error = inspect(r, MU_LOCAL_READ, req, cancel, &pending);
    if (error) goto done;
    if (pending.count) {
        json = yyjson_mut_val_write(pending.items, 0, &n);
        if (!json || n > MU_LOCAL_OUTPUT_CAP - (sizeof(field) - 1)) {
            error = "Cannot fit directory guidance. Shorten or split AGENTS.md and read again.";
            goto done;
        }
        reserved = n + sizeof(field) - 1;
    }
    rc = mu_files_read(files, req, cancel, reserved, output);
    if (rc || !pending.count) goto done;
    used = output->output.size;
    /* Both success and errors are internal JSON objects. Keep the existing
     * fields intact; install new versions only after the whole result fits. */
    if (!used || output->output.data[used - 1] != '}' || used > MU_LOCAL_OUTPUT_CAP - reserved) {
        error = "Directory rules and read result exceed capacity. Request a smaller range.";
        goto done;
    }
    memcpy(buffer, output->output.data, used - 1);
    memcpy(buffer + used - 1, field, sizeof(field) - 1);
    used += sizeof(field) - 1;
    memcpy(buffer + used - 1, json, n);
    buffer[used + n - 1] = '}';
    output->output = (mu_bytes_t){(unsigned char *)buffer, used + n};
    commit(r, &pending);
done:
    if (error) {
        output->request_id = req->id;
        output->status = MU_ACTION_ERROR;
        output->output = (mu_bytes_t){(const unsigned char *)error, strlen(error)};
    }
    free(json);
    close_updates(&pending);
    return rc;
}
