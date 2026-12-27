#include "rules.h"
#include "shared/json.h"
#include <stdlib.h>
#include <string.h>

static const char *inspect(mu_rules_t *rules, mu_local_operation_t op, const mu_request_t *req,
                           const mu_cancel_t *cancel, mu_rule_updates_t *updates)
{
    mu_json_t json = {0};
    mu_bytes_t args = req->data.action.action.arguments;
    const char *error = "Cannot verify the proposed rule scope";
    int command = op == MU_LOCAL_PROCESS || op == MU_LOCAL_START;
    if (mu_json_read(&json, args.data, args.size, MU_LOCAL_ARGUMENT_CAP)) {
        yyjson_val *root = yyjson_doc_get_root(json.doc);
        const char *target = mu_json_string(yyjson_obj_get(root, command ? "cwd" : "path"));
        if (updates && !yyjson_get_uint(yyjson_obj_get(root, "offset"))) {
            uint64_t length = yyjson_get_uint(yyjson_obj_get(root, "length"));
            if (length <= MU_READ_RANGE_CAP) updates->read_prefix = (size_t)length;
        }
        error = mu_rules_inspect(rules, target, command, req->data.action.model_request_id, cancel, updates);
    }
    mu_json_close(&json);
    return error;
}

const char *mu_rules_check(mu_rules_t *r, mu_local_operation_t op, const mu_request_t *req,
                           const mu_cancel_t *cancel)
{
    if (!r || (op != MU_LOCAL_WRITE && op != MU_LOCAL_EDIT && op != MU_LOCAL_PROCESS && op != MU_LOCAL_START))
        return NULL;
    return inspect(r, op, req, cancel, NULL);
}

int mu_rules_read(mu_rules_t *r, mu_files_t *files, const mu_request_t *req,
                  const mu_cancel_t *cancel, char *buffer, mu_tool_output_t *output)
{
    static const char field[] = ",\"directory_rules\":";
    mu_rule_updates_t pending = {0};
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *items;
    char *json = NULL;
    const char *error;
    size_t i, n = 0, used, reserved = 0;
    int rc = 0;
    if (!r) return mu_files_read(files, req, cancel, 0, output);
    error = inspect(r, MU_LOCAL_READ, req, cancel, &pending);
    if (error) goto done;
    if (pending.count) {
        error = "Cannot encode directory guidance";
        doc = yyjson_mut_doc_new(NULL);
        if (!doc || !(items = yyjson_mut_arr(doc))) goto done;
        for (i = 0; i < pending.count; ++i) {
            const mu_rule_version_t *v = &pending.list[i];
            yyjson_mut_val *item = yyjson_mut_obj(doc);
            if (!item || !yyjson_mut_obj_add_str(doc, item, "source", v->path) ||
                !(v->text ? yyjson_mut_obj_add_str(doc, item, "content", v->text)
                          : yyjson_mut_obj_add_null(doc, item, "content")) ||
                !yyjson_mut_arr_append(items, item)) goto done;
        }
        json = yyjson_mut_val_write(items, 0, &n);
        if (!json || n > MU_LOCAL_OUTPUT_CAP - (sizeof(field) - 1)) {
            error = "Cannot fit directory guidance. Shorten or split AGENTS.md and read again.";
            goto done;
        }
        reserved = n + sizeof(field) - 1;
        error = NULL;
    }
    rc = mu_files_read(files, req, cancel, reserved, output);
    if (rc || !pending.count) goto done;
    used = output->output.size;
    /* A failed read may still carry independently observed guidance. */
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
done:
    if (error) *output = (mu_tool_output_t){req->id, MU_ACTION_ERROR, {(const unsigned char *)error, strlen(error)}};
    free(json);
    yyjson_mut_doc_free(doc);
    mu_rules_settle(r, &pending, !error && !rc);
    return rc;
}
