/* Count full request bodies at the Codex transport boundary. A scripted
 * remote peer can see only the submitted body, never the workspace or oracle.
 * Real local tools and the regular task, session and provider own the loop. */
#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "decision_local.h"
#include "models/codex/codex.h"
#include "shared/json.h"
#include "options.h"
#include <fcntl.h>
#include <string.h>
#include <unistd.h>

enum { FILES = 9 };
typedef struct {
    size_t main, aux, first_bytes, main_bytes, aux_bytes, lookup_bytes;
    int visible_after_three, visible_after_four;
} meter_t;

static int authorize(void *scope, const mu_action_t *a)
{
    return mu_local_request(a->name, *(mu_local_scope_t *)scope) == MU_LOCAL_READ;
}

static yyjson_val *parse(mu_json_t *json, const char *s)
{
    CHECK(s && mu_json_read(json, s, strlen(s), MU_CODEX_JSON_CAP));
    return yyjson_doc_get_root(json->doc);
}

/* Use the exact stale-file reference the model can see. Never choose a
 * record by its position in the hidden journal. */
static void lookup(yyjson_val *input, char *args, size_t size)
{
    mu_json_t projection = {0}, summary = {0};
    yyjson_val *view = parse(&projection, mu_json_string(yyjson_obj_get(yyjson_arr_get(input, 2), "content")));
    yyjson_val *memory = parse(&summary, mu_json_string(yyjson_obj_get(view, "derived_summary")));
    yyjson_val *row;
    size_t i, count, number = 0;
    int n;
    CHECK(yyjson_equals_str(yyjson_obj_get(memory, "kind"), "mu_decision"));
    yyjson_arr_foreach(yyjson_obj_get(memory, "states"), i, count, row) {
        if (yyjson_equals_str(yyjson_obj_get(row, "key"), "read_file f0 @0+4096"))
            number = (size_t)yyjson_get_uint(yyjson_obj_get(row, "record"));
    }
    n = snprintf(args, size, "{\"source_revision\":%zu,\"record\":%zu}",
        (size_t)yyjson_get_uint(yyjson_obj_get(memory, "source_revision")), number);
    CHECK(number && n > 0 && (size_t)n < size);
    mu_json_close(&summary); mu_json_close(&projection);
}

/* This peer is an ideal reader for one literal field, including on the
 * summary path. A provider without the field or a reference must abstain. */
static mu_http_result_t post(void *context, const char *body, const mu_cancel_t *cancel,
                              char *response, size_t capacity, size_t *size, long *status)
{
    meter_t *m = context;
    mu_json_t json = {0};
    yyjson_val *root = parse(&json, body), *input = yyjson_obj_get(root, "input");
    const char *policy = mu_json_string(yyjson_obj_get(yyjson_arr_get(input, 0), "content"));
    const char *marker = strstr(body, "target-code-"), *tool = NULL;
    char text[192];
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *payload;
    char *encoded;
    int n;
    (void)cancel;
    CHECK(policy && doc);
    if (!strcmp(policy, mu_session_summary_instructions())) {
        mu_json_t task = {0};
        yyjson_val *request = parse(&task, mu_json_string(yyjson_obj_get(yyjson_arr_get(input, 1), "content")));
        ++m->aux;
        m->aux_bytes += strlen(body);
        CHECK(marker && !yyjson_arr_size(yyjson_obj_get(root, "tools")));
        /* The first read always has observation index 3. */
        n = snprintf(text, sizeof(text), "{\"source_revision\":%zu,\"through_record\":%zu,"
            "\"text\":\"%.13s\",\"evidence\":[3]}",
            (size_t)yyjson_get_uint(yyjson_obj_get(request, "source_revision")),
            (size_t)yyjson_get_uint(yyjson_obj_get(request, "through_record")), marker);
        mu_json_close(&task);
    } else {
        ++m->main;
        if (m->main == 4) m->visible_after_three = marker != NULL;
        if (m->main == 5) m->visible_after_four = marker != NULL;
        if (m->main == 1) m->first_bytes = strlen(body);
        m->main_bytes += strlen(body);
        CHECK(m->main <= FILES + 2);
        if (m->main <= FILES) {
            tool = "read_file";
            n = snprintf(text, sizeof(text), "{\"path\":\"f%zu\",\"offset\":0,\"length\":4096}", m->main - 1);
        } else if (!marker && yyjson_arr_size(yyjson_obj_get(root, "tools")) == 2) {
            tool = "read_evidence";
            lookup(input, text, sizeof(text));
            n = (int)strlen(text);
        } else {
            if (m->main == FILES + 2) m->lookup_bytes = strlen(body);
            n = snprintf(text, sizeof(text), "%.13s", marker ? marker : "unknown");
        }
    }
    CHECK(n > 0 && (size_t)n < sizeof(text));
    payload = yyjson_mut_str(doc, text);
    CHECK(payload && (encoded = yyjson_mut_val_write(payload, 0, NULL)) != NULL);
    if (tool)
        n = snprintf(response, capacity, "data: {\"type\":\"response.completed\",\"response\":{"
            "\"id\":\"r\",\"status\":\"completed\",\"output\":[{\"type\":\"function_call\","
            "\"id\":\"i%zu\",\"call_id\":\"c%zu\",\"status\":\"completed\",\"name\":\"%s\","
            "\"arguments\":%s}]}}\n\n", m->main, m->main, tool, encoded);
    else
        n = snprintf(response, capacity, "data: {\"type\":\"response.completed\",\"response\":{"
            "\"id\":\"r\",\"status\":\"completed\",\"output\":[{\"type\":\"message\",\"id\":\"m\","
            "\"role\":\"assistant\",\"status\":\"completed\",\"content\":[{\"type\":\"output_text\","
            "\"text\":%s}]}]}}\n\n", encoded);
    CHECK(n > 0 && (size_t)n < capacity);
    free(encoded); yyjson_mut_doc_free(doc); mu_json_close(&json);
    *size = (size_t)n; *status = 200;
    return MU_HTTP_OK;
}

static void run(const char *root, const char *name, mu_memory_options_t memory, size_t target, size_t noise, char code)
{
    meter_t m = {0};
    mu_local_decision_t local;
    mu_memory_mode_t mode = memory.mode;
    mu_codex_config_t a = {"fixture", mu_task_policy(&memory), &m, post, NULL, NULL};
    mu_codex_config_t b = {"fixture", mu_session_summary_instructions(), &m, post, NULL, NULL};
    mu_model_adapter_t model = mu_codex_model(&a), summary = mu_codex_model(&b);
    mu_task_options_t options = mu_task_options_defaults();
    mu_session_config_t c = {0};
    mu_session_result_t result;
    mu_task_t *task = NULL;
    const char *error;
    mu_bytes_t answer;
    int correct;
    options.workspace = root; options.allow_read = 1;
    options.text = "Read f0 through f8 in order. Return the code in the first file.";
    if (mode == MU_MEMORY_DECISION) {
        CHECK(mu_local_decision_init(&local, options.text) == MU_OK);
        c.decision = &local.memory;
        options.scope.evidence = &local.evidence;
    }
    c.host = mu_task_host_config(24);
    c.host.authorize = authorize; c.host.authorization_context = &options.scope;
    c.policy = mu_summary_policy(&memory); c.model_requests = 14;
    c.summary_bytes = 8192; c.summary_input_bytes = 131072; c.json_workspace_bytes = 8u*1024u*1024u;
    CHECK(mu_task_open(&options, &c.host, &task, &error) == MU_CONTEXT_OK);
    CHECK(mu_task_run(task, &c, &model, mode == MU_MEMORY_ADAPTIVE || mode == MU_MEMORY_SUMMARY ?
        &summary : NULL, &result) == MU_OK);
    CHECK(result.has_main && result.error == MU_SESSION_OK && !result.main.error &&
          result.main.has_finish && result.main.finish == MU_COMPLETED);
    CHECK(result.main_dispatches == m.main && result.summary_dispatches == m.aux);
    /* With short distractors even a 2 KiB target fits the prefix. Six
     * 2 KiB distractors alone exceed the 8 KiB view in either DM mode. */
    CHECK(m.main == FILES + 1u + (mode == MU_MEMORY_DECISION && target > 192 && noise == 2048));
    if (mode == MU_MEMORY_DECISION) {
        /* Four long ranges cannot share the budget, even though the last
         * one or two are still raw. Three complete ranges fit. */
        CHECK(m.visible_after_three && m.visible_after_four == (target != 2048 || noise != 2048));
    }
    answer = result.main.context.records[result.main.context.count - 1].data.decision.text;
    correct = answer.size == 13 && !memcmp(answer.data, "target-code-", 12) && answer.data[12] == code;
    CHECK(mode == MU_MEMORY_WINDOW ? answer.size == 7 && !memcmp(answer.data, "unknown", 7) : correct);
    CHECK(!mu_task_close(task));
    printf("{\"mode\":\"%s\",\"target\":%zu,\"noise\":%zu,\"code\":\"%c\",\"correct\":%d,"
        "\"main\":%zu,\"aux\":%zu,\"first_bytes\":%zu,\"main_bytes\":%zu,\"aux_bytes\":%zu,\"lookup_bytes\":%zu,"
        "\"total_bytes\":%zu}\n", name, target, noise, code, correct, m.main, m.aux,
        m.first_bytes, m.main_bytes, m.aux_bytes, m.lookup_bytes, m.main_bytes + m.aux_bytes);
}

int main(void)
{
    char root[] = "/tmp/mu-wire-XXXXXX", path[128], data[2048];
    char *args[] = {"--model", "fixture", "--workspace", root, "--allow-read", "--requests", "14", "--", "read"};
    mu_run_options_t defaults;
    const size_t sizes[] = {64, 192, 193, sizeof(data)};
    int i, j;
    CHECK(mkdtemp(root));
    /* Pin the original one-group control and measure the CLI default separately. */
    CHECK(mu_task_options_parse((int)(sizeof(args) / sizeof(*args)), args, &defaults));
    CHECK(defaults.memory.mode == MU_MEMORY_DECISION && !defaults.memory.trigger_groups &&
          defaults.memory.keep_groups == 2 && !strcmp(defaults.mode, "decision"));
    for (i = 0; i < 16; ++i) {
        size_t target = sizes[i % 4], noise = i & 4 ? sizeof(data) : 64;
        char code = i & 8 ? '7' : '2';
        for (j = 0; j < FILES; ++j) {
            size_t length = j ? noise : target;
            int fd;
            memset(data, 'x', length);
            if (!j) { memcpy(data + length - 13, "target-code-", 12); data[length - 1] = code; }
            CHECK(snprintf(path, sizeof(path), "%s/f%d", root, j) > 0);
            fd = open(path, O_CREAT | O_EXCL | O_WRONLY, 0600);
            CHECK(fd >= 0 && write(fd, data, length) == (ssize_t)length && !close(fd));
        }
        run(root, "keep", (mu_memory_options_t){MU_MEMORY_KEEP, 0, 0}, target, noise, code);
        run(root, "window", (mu_memory_options_t){MU_MEMORY_WINDOW, 2, 1}, target, noise, code);
        run(root, "summary", (mu_memory_options_t){MU_MEMORY_SUMMARY, 2, 1}, target, noise, code);
        run(root, "adaptive", (mu_memory_options_t){MU_MEMORY_ADAPTIVE, 2, 1}, target, noise, code);
        run(root, "decision", (mu_memory_options_t){MU_MEMORY_DECISION, 0, 1}, target, noise, code);
        run(root, "decision_default", defaults.memory, target, noise, code);
        for (j = 0; j < FILES; ++j) {
            CHECK(snprintf(path, sizeof(path), "%s/f%d", root, j) > 0 && !unlink(path));
        }
    }
    CHECK(!rmdir(root) && !fflush(stdout));
    return 0;
}
