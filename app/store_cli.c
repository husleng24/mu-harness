#include "decimal.h"
#include "store_cli.h"
#include "store/receipt.h"
#include "mu_knowledge.h"
#include "mu_experience.h"
#include <time.h>
#include "shared/json.h"
#include "shared/posix_output.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* History and notes are explicitly selected USER fields. Do not import old
 * task envelopes, tool registrations, model configuration or authorizations. */
typedef struct {
    yyjson_mut_doc *doc;
    yyjson_mut_val *items;
    size_t used;
} handoff_t;

static int append_item(void *context, const char *json)
{
    handoff_t *h = context;
    size_t n = strlen(json);
    mu_json_t item = {0};
    yyjson_mut_val *copy;
    if (n >= MU_CONTEXT_ATTACHMENT_CAP - h->used) return 1;
    if (!mu_json_read(&item, json, n, MU_CONTEXT_ATTACHMENT_CAP)) { mu_json_close(&item); return 1; }
    copy = yyjson_val_mut_copy(h->doc, yyjson_doc_get_root(item.doc));
    mu_json_close(&item);
    if (!copy || !yyjson_mut_arr_append(h->items, copy)) return 1;
    h->used += n + 1;
    return 0;
}

static int now_seconds(size_t *out)
{
    time_t now = time(NULL);
    if (now < 0 || (uintmax_t)now > SIZE_MAX) return 0;
    *out = (size_t)now;
    return 1;
}

static int attach(mu_store_t *store, size_t parent, const char *key, const char *version,
                  const char *candidate, mu_task_context_t *task)
{
    mu_json_t initial = {0};
    handoff_t h = {0};
    char *encoded;
    size_t size;
    int error = 1;
    if (!mu_json_read(&initial, task->input.data, task->input.size, task->input.size)) goto done;
    h.doc = yyjson_doc_mut_copy(initial.doc, NULL);
    if (!h.doc || !(h.items = yyjson_mut_arr(h.doc)) ||
        !yyjson_mut_obj_add_val(h.doc, yyjson_mut_doc_get_root(h.doc), key ? "knowledge" : "handoff", h.items)) goto done;
    if (candidate) {
        yyjson_mut_val *hint = yyjson_mut_obj(h.doc);
        if (!hint || !yyjson_mut_obj_add_str(h.doc, hint, "kind", "experience") ||
            !yyjson_mut_obj_add_str(h.doc, hint, "source", "previous read_file examples") ||
            !yyjson_mut_obj_add_bool(h.doc, hint, "verified", 0) ||
            !yyjson_mut_obj_add_str(h.doc, hint, "candidate_path", candidate) ||
            !yyjson_mut_arr_append(h.items, hint)) goto done;
    } else if (key) {
        size_t now;
        if (!now_seconds(&now) || mu_knowledge_recall(store, key, version, now, append_item, &h) != MU_KNOWLEDGE_OK)
            goto done;
    } else if (mu_store_visit(store, MU_STORE_HANDOFF, parent, 0, append_item, &h)) goto done;
    encoded = yyjson_mut_write(h.doc, 0, &size);
    if (!encoded) goto done;
    free((void *)task->input.data);
    task->input = (mu_bytes_t){(unsigned char *)encoded, size};
    error = 0;
done:
    if (h.doc) yyjson_mut_doc_free(h.doc);
    mu_json_close(&initial);
    return error;
}

int mu_cli_handoff(mu_store_t *store, size_t parent, mu_task_context_t *task)
{
    return attach(store, parent, NULL, NULL, NULL, task);
}

int mu_cli_recall(mu_store_t *store, const char *key, const char *version, mu_task_context_t *task)
{
    return !key || attach(store, 0, key, version, NULL, task);
}

static int learn_path(void *context, const char *line)
{
    mu_json_t note = {0}, output = {0};
    yyjson_val *root;
    const char *key, *text, *path;
    mu_experience_result_t rc = MU_EXPERIENCE_INVALID;
    if (!mu_json_read(&note, line, strlen(line), MU_CONTEXT_ATTACHMENT_CAP)) goto done;
    root = yyjson_doc_get_root(note.doc);
    key = mu_json_string(yyjson_obj_get(root, "key"));
    text = mu_json_string(yyjson_obj_get(root, "text"));
    if (!text || !mu_json_read(&output, text, strlen(text), 8192)) goto done;
    root = yyjson_doc_get_root(output.doc);
    if (!mu_json_object(root)) goto done;
    path = mu_json_string(yyjson_obj_get(root, "path"));
    /* Only the relation from the accepted key to its observed location
     * survives this callback. Neither file contents nor old rules do. */
    rc = mu_experience_add(context, key, path);
done:
    mu_json_close(&output);
    mu_json_close(&note);
    return rc == MU_EXPERIENCE_INVALID || rc == MU_EXPERIENCE_FULL;
}

int mu_cli_experience(mu_store_t *store, const char *subject, const char *version,
                      mu_task_context_t *task, const char **notice)
{
    mu_experience_t memory = {0};
    char path[sizeof(memory.sample)];
    size_t now;
    if (!notice || !task || !now_seconds(&now) ||
        mu_knowledge_examples(store, "read_file", version, now, learn_path, &memory) != MU_KNOWLEDGE_OK)
        return 1;
    switch (mu_experience_predict(&memory, subject, path, sizeof(path))) {
    case MU_EXPERIENCE_INSUFFICIENT: *notice = "experience=insufficient\n"; return 0;
    case MU_EXPERIENCE_CONFLICT: *notice = "experience=conflict\n"; return 0;
    case MU_EXPERIENCE_MATCH:
        if (attach(store, 0, subject, version, path, task)) return 1;
        *notice = "experience=candidate\n";
        return 0;
    default: return 1;
    }
}

static int id(const char *p, size_t *out)
{
    return mu_decimal(p, out) && *out != 0;
}

typedef struct {
    uint64_t deadline;
    const volatile sig_atomic_t *stop;
} output_t;

static int emit(void *context, const char *line)
{
    output_t *out = context;
    return mu_posix_notice(stdout, line, out->deadline, out->stop) != MU_POSIX_OK ||
           mu_posix_notice(stdout, "\n", out->deadline, out->stop) != MU_POSIX_OK;
}

static int knowledge_command(int argc, char **argv, output_t *output)
{
    mu_store_t *store = NULL;
    mu_knowledge_note_t note = {0};
    size_t expected = 0, now;
    mu_knowledge_result_t rc = MU_KNOWLEDGE_ERROR;
    int enable = !strcmp(argv[0], "enable"), keys = !strcmp(argv[0], "keys");
    int find = !strcmp(argv[0], "find"), forget = !strcmp(argv[0], "forget");
    if (argc < 3 || argv[2][0] != '/') return 2;
    if (enable || keys) {
        if (argc != 3) return 2;
    } else if (find) {
        if (argc != 5) return 2;
    } else if (forget) {
        if (argc != 6 || !mu_decimal(argv[4], &expected) || strcmp(argv[5], "--confirm")) return 2;
    } else if (!strcmp(argv[0], "remember")) {
        if (argc < 9 || !mu_decimal(argv[5], &expected) || !mu_decimal(argv[6], &note.expires_at)) return 2;
        note.key = argv[3]; note.version = argv[4];
        if (argc == 9 && !strcmp(argv[7], "--")) note.text = argv[8];
        else if (argc != 10 || strcmp(argv[7], "--observation") || !id(argv[8], &note.run) || !id(argv[9], &note.record)) return 2;
    } else return 2;
    if (mu_store_open(argv[1], argv[2], enable, &store)) return 1;
    if (!*output->stop && now_seconds(&now)) {
        if (enable) rc = mu_knowledge_enable(store);
        else if (keys) rc = mu_knowledge_keys(store, emit, output);
        else if (find) rc = mu_knowledge_find(store, argv[3], argv[4], now, emit, output);
        else if (forget) rc = mu_knowledge_forget(store, expected, argv[3]);
        else rc = mu_knowledge_save(store, expected, now, &note);
    }
    if (mu_store_close(store)) return 1;
    if (*output->stop) return 130;
    if (rc == MU_KNOWLEDGE_OK && !keys && !find) {
        char line[96];
        (void)snprintf(line, sizeof(line), "{\"kind\":\"collection\",\"revision\":%zu}", enable ? 0 : expected+1);
        return emit(output, line);
    }
    const char *message;
    switch (rc) {
    case MU_KNOWLEDGE_OK: return 0;
    case MU_KNOWLEDGE_CONFLICT: message = "Knowledge revision conflict. Inspect keys; no automatic merge.\n"; break;
    case MU_KNOWLEDGE_MISSING: message = "No matching knowledge key.\n"; break;
    case MU_KNOWLEDGE_FULL: message = "Knowledge limit reached; no keys evicted.\n"; break;
    case MU_KNOWLEDGE_INVALID: message = "Check knowledge enablement, bounds, expiry and evidence source.\n"; break;
    default: message = "Knowledge read or update failed. Inspect before proceeding.\n"; break;
    }
    (void)mu_posix_notice(stderr, message, output->deadline, output->stop);
    return 1;
}

int mu_memory_command(int argc, char **argv, const volatile sig_atomic_t *stop)
{
    mu_store_t *store = NULL;
    size_t run = 0, record = 0;
    int remove = 0, review = 0, error = 1;
    mu_store_view_t view = MU_STORE_INSPECT;
    output_t output = {mu_posix_now_ms(), stop};
    if (argc < 2 || argv[1][0] != '/') return 2;
    if (*stop) return 130;
    if (output.deadline > UINT64_MAX - 30000) return 1;
    output.deadline += 30000;
    if (argc == 2 && !strcmp(argv[0], "export")) view = MU_STORE_EXPORT;
    else if (argc == 4 && !strcmp(argv[0], "artifact") && id(argv[2], &run) && id(argv[3], &record)) view = MU_STORE_ARTIFACT;
    else if (argc == 4 && !strcmp(argv[0], "delete") && id(argv[2], &run) && !strcmp(argv[3], "--confirm")) remove = 1;
    else if (argc == 4 && !strcmp(argv[0], "resources") && id(argv[2], &run) && !strcmp(argv[3], "--reconciled")) review = 2;
    else if (argc == 5 && !strcmp(argv[0], "review") && id(argv[2], &run) && id(argv[3], &record) &&
             !strcmp(argv[4], "--reconciled")) review = 1;
    else if (argc != 2 || strcmp(argv[0], "inspect")) return knowledge_command(argc, argv, &output);
    if (!mu_store_open(argv[1], NULL, 0, &store)) {
        if (!*stop) {
            if (remove) error = mu_store_delete(store, run);
            else if (review == 2) error = mu_store_review_jobs(store, run);
            else if (review) error = mu_store_review(store, run, record);
            else error = mu_store_visit(store, view, run, record, emit, &output);
        }
        if (mu_store_close(store)) return 1;
    }
    return *stop ? 130 : error;
}
