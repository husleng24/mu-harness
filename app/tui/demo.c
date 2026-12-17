#include "demo.h"
#include "task.h"
#include "shared/json.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { mu_action_t action; char *arguments; char receipt[96]; } demo_t;
static mu_bytes_t span(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static int open_model(void *configuration, void **state)
{
    (void)configuration; *state = calloc(1, sizeof(demo_t)); return *state == NULL;
}
static int propose(demo_t *d, const char *task, const mu_record_t *read, mu_model_output_t *out)
{
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *root, *paths, *permissions;
    const char *split = !strncmp(task, "write ", 6) ? strchr(task + 6, ' ') : NULL;
    const char *steps[] = {task};
    const char *checks[] = {"Read back the affected file and compare the expected contents."};
    int ok = 0;
    if (!doc) return 0;
    root = yyjson_mut_obj(doc); paths = yyjson_mut_arr(doc); permissions = yyjson_mut_arr(doc);
    if (!root || !paths || !permissions || (split &&
        (!yyjson_mut_arr_add_strn(doc, paths, task + 6, (size_t)(split - task - 6)) ||
         !yyjson_mut_arr_add_str(doc, permissions, "write")))) goto done;
    if (!yyjson_mut_obj_add_val(doc, root, "steps", yyjson_mut_arr_with_str(doc, steps, 1)) ||
        !yyjson_mut_obj_add_val(doc, root, "paths", paths) ||
        !yyjson_mut_obj_add_val(doc, root, "permissions", permissions) ||
        !yyjson_mut_obj_add_val(doc, root, "checks", yyjson_mut_arr_with_str(doc, checks, 1)) ||
        !yyjson_mut_obj_add_val(doc, root, "parallel", yyjson_mut_arr(doc)) ||
        !yyjson_mut_obj_add_uint(doc, root, "requests", 2) ||
        !yyjson_mut_obj_add_str(doc, root, "risks", !read ? "Offline example. Confirm target and scope." :
            read->data.observation.status == MU_ACTION_OK ? "Read succeeded. File may still change." :
            "Read failed. Inspect the target before proceeding.")) goto done;
    d->arguments = yyjson_mut_val_write(root, 0, NULL);
    if (d->arguments && strlen(d->arguments) <= MU_TASK_ACTION_BYTES) {
        out->text = span(d->arguments);
        ok = 1;
    }
done:
    yyjson_mut_doc_free(doc);
    return ok;
}

static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools,
    size_t tool_count, const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    demo_t *d = state;
    const mu_context_t *context = input->context;
    mu_json_t parsed = {0};
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *root;
    const char *task, *path, *space, *name = NULL;
    size_t i, user = context->count, path_len;
    int ok = 0, planning;
    (void)cancel;
    free(d->arguments); d->arguments = NULL;
    *out = (mu_model_output_t){0}; out->request_id = request->id;
    out->decision.kind = MU_DECISION_COMPLETE;
    if (input->user_attachment.size) {
        (void)snprintf(d->receipt, sizeof(d->receipt), "Offline demo received %zu PNG bytes. No visual analysis.",
                       input->user_attachment.size);
        out->text = span(d->receipt);
        return 0;
    }
    for (i = context->count; i != 0; --i) {
        const mu_record_t *r = &context->records[i - 1];
        if (r->kind == MU_RECORD_USER || r->kind == MU_RECORD_STEERING) { user = i - 1; break; }
    }
    if (user == context->count ||
        !mu_json_read(&parsed, context->records[user].data.user.data, context->records[user].data.user.size, MU_TASK_BYTES)) goto done;
    task = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(parsed.doc), "task"));
    if (task == NULL) goto done;
    planning = yyjson_equals_str(yyjson_obj_get(yyjson_obj_get(yyjson_doc_get_root(parsed.doc), "plan"), "mode"), "propose");
    for (i = user; i < context->count; ++i) if (context->records[i].kind == MU_RECORD_OBSERVATION) {
        const mu_record_t *r = &context->records[i];
        if (planning) {
            if (!propose(d, task, r, out)) goto failed;
            goto done;
        }
        out->text = r->data.observation.output;
        if (r->data.observation.status == MU_ACTION_DENIED) out->decision.kind = MU_DECISION_REFUSE;
        goto done;
    }
    out->text = span("Offline demo: read PATH | write PATH TEXT | wait"
#ifdef MU_WITH_STORE
                     " | recall"
#endif
                     ". Commands operate on the current turn.");
    if (planning && strncmp(task, "read ", 5)) {
        if (!propose(d, task, NULL, out)) goto failed;
        goto done;
    }
    if (!strcmp(task, "skill")) {
        yyjson_val *skills = yyjson_obj_get(yyjson_doc_get_root(parsed.doc), "skills");
        yyjson_val *active = yyjson_obj_get(skills, "active");
        const char *text = mu_json_string(yyjson_obj_get(active, "content"));
        out->text = span("No skill selected");
        if (text) {
            d->arguments = malloc(strlen(text) + 1);
            if (!d->arguments) goto failed;
            out->text = span(strcpy(d->arguments, text));
        }
        goto done;
    }
    /* The offline fixture uses exactly the declarations the Host supplied
     * for this decision. Validation and approval still run in the Host. */
    if (!strncmp(task, "tool ", 5) && (space = strchr(task + 5, ' '))) {
        size_t n = (size_t)(space - task - 5), size = strlen(space + 1);
        for (i = 0; i < tool_count; ++i)
            if (tools[i].name.size == n && !memcmp(tools[i].name.data, task + 5, n)) break;
        if (i == tool_count) {
            out->text = span("Tool unavailable in this mode or scope");
            goto done;
        }
        if (n > MU_TASK_ACTION_BYTES || size > MU_TASK_ACTION_BYTES - n ||
            !(d->arguments = malloc(size + 1))) goto failed;
        strcpy(d->arguments, space + 1);
        d->action = (mu_action_t){1, tools[i].name, span(d->arguments)};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &d->action, 1};
        out->text = span("");
        goto done;
    }
    /* Answer from the actual evidence in this USER. No path lookup or tool
     * execution is necessary, even if the original file has since changed. */
    if (!strcmp(task, "recall")) {
        yyjson_val *items = yyjson_obj_get(yyjson_doc_get_root(parsed.doc), "handoff");
        yyjson_val *first = yyjson_arr_get_first(items);
        yyjson_val *records = yyjson_obj_get(first, "records");
#ifndef MU_WITH_STORE
        if (!yyjson_equals_str(yyjson_obj_get(first, "kind"), "mu_local_task")) goto done;
#endif
        out->text = span("No selected historical observation");
        if (!yyjson_equals_str(yyjson_obj_get(first, "kind"), "mu_session_history") &&
            !yyjson_equals_str(yyjson_obj_get(first, "kind"), "mu_local_task")) goto done;
        for (i = yyjson_arr_size(records); i; --i) {
            yyjson_val *record = yyjson_arr_get(records, i - 1);
            const char *body = mu_json_string(yyjson_obj_get(record, "body"));
            if (!yyjson_equals_str(yyjson_obj_get(record, "kind"), "observation") || !body) continue;
            d->arguments = malloc(strlen(body) + 1);
            if (!d->arguments) goto failed;
            strcpy(d->arguments, body);
            out->text = span(d->arguments);
            break;
        }
        goto done;
    }
    doc = yyjson_mut_doc_new(NULL);
    if (doc == NULL) goto failed;
    root = yyjson_mut_obj(doc);
    if (root == NULL) goto failed;
    yyjson_mut_doc_set_root(doc, root);
    if (strncmp(task, "read ", 5) == 0 && task[5] != 0) {
        name = "read_file";
        ok = yyjson_mut_obj_add_str(doc, root, "path", task + 5) &&
            yyjson_mut_obj_add_uint(doc, root, "offset", 0) && yyjson_mut_obj_add_uint(doc, root, "length", 4096);
    } else if (strncmp(task, "write ", 6) == 0 && (space = strchr(task + 6, ' ')) != NULL) {
        name = "write_file"; path = task + 6; path_len = (size_t)(space - path);
        ok = path_len != 0 && yyjson_mut_obj_add_strn(doc, root, "path", path, path_len) &&
            yyjson_mut_obj_add_str(doc, root, "content", space + 1) && yyjson_mut_obj_add_bool(doc, root, "overwrite", 0);
    } else if (strcmp(task, "wait") == 0) {
        yyjson_mut_val *args = yyjson_mut_arr(doc);
        name = "run_process";
        ok = args != NULL && yyjson_mut_arr_add_str(doc, args, "sleep") && yyjson_mut_arr_add_str(doc, args, "30") &&
            yyjson_mut_obj_add_val(doc, root, "argv", args) && yyjson_mut_obj_add_str(doc, root, "cwd", ".");
    } else goto done;
    if (!ok || (d->arguments = yyjson_mut_write(doc, 0, NULL)) == NULL) goto failed;
    if (strlen(d->arguments) > MU_TASK_ACTION_BYTES - strlen(name)) goto failed;
    d->action = (mu_action_t){1, span(name), span(d->arguments)};
    out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &d->action, 1};
    out->text = span("");
    goto done;
failed:
    out->decision.kind = MU_DECISION_FAILURE;
    out->text = span("Offline demo preparation failed or exceeded its byte budget");
done:
    if (doc != NULL) yyjson_mut_doc_free(doc);
    mu_json_close(&parsed); return 0;
}
static int commit(void *state) { (void)state; return 0; }
static void discard(void *state) { (void)state; }
static int close_model(void *state)
{
    demo_t *d = state; free(d->arguments); free(d); return 0;
}
mu_model_adapter_t mu_tui_demo_model(void)
{
    return (mu_model_adapter_t){NULL, 1, MU_TASK_ACTION_BYTES, open_model, prepare, commit, discard, close_model};
}
