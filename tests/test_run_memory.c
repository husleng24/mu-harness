#define _POSIX_C_SOURCE 200809L
#include "run.h"
#include "provider.h"
#include "mu_session.h"
#include "shared/json.h"
#include "check.h"
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* Only provider assembly is replaced. CLI/session/Host/context/file execution
 * and summary serialization are production code; no network transport is linked.
 */
struct mu_provider {
    int auxiliary, calls, opened, closed, released;
    mu_action_t action;
    char output[512];
};
static struct mu_provider main_provider, auxiliary_provider;
static size_t allowance;
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static int value(const char *s)
{
    char *end; long n = strtol(s, &end, 10);
    CHECK(*end == 0 && n >= 0 && n <= 1000); return (int)n;
}
static int observation(const char *s)
{
    mu_json_t json = {0}; const char *content; int n;
    CHECK(mu_json_read(&json, s, strlen(s), 4096));
    content = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(json.doc), "content")); CHECK(content != NULL);
    n = value(content); mu_json_close(&json); return n;
}
static int open_model(void *configuration, void **state)
{
    struct mu_provider *f = configuration;
    CHECK(!f->opened); f->opened = 1; *state = f; return 0;
}
static int close_model(void *state) { struct mu_provider *f = state; CHECK(!f->closed); f->closed = 1; return 0; }
static int commit(void *state) { (void)state; return 0; }
static void discard(void *state) { (void)state; }
static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t tool_count,
                   const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    struct mu_provider *f = state;
    (void)tools; (void)cancel;
    ++f->calls; *out = (mu_model_output_t){0}; out->request_id = request->id;
    if (f->auxiliary) {
        mu_json_t task = {0}, evidence = {0};
        yyjson_val *root, *records, *record; const char *encoded; size_t i, count, observed = 0; int sum = 0;
        mu_bytes_t text = input->context->records[0].data.user;
        CHECK(tool_count == 0 && f->calls == 1 && main_provider.calls == 2 && request->id == 1);
        CHECK(mu_json_read(&task, text.data, text.size, 8192)); root = yyjson_doc_get_root(task.doc);
        CHECK(yyjson_get_uint(yyjson_obj_get(root, "source_revision")) == 7 && yyjson_get_uint(yyjson_obj_get(root, "through_record")) == 7);
        encoded = mu_json_string(yyjson_obj_get(root, "historical_evidence")); CHECK(encoded != NULL);
        CHECK(mu_json_read(&evidence, encoded, strlen(encoded), 8192));
        records = yyjson_obj_get(yyjson_doc_get_root(evidence.doc), "records");
        yyjson_arr_foreach(records, i, count, record) {
            if (yyjson_equals_str(yyjson_obj_get(record, "kind"), "observation")) {
                const char *output = mu_json_string(yyjson_obj_get(record, "output")); CHECK(output != NULL);
                CHECK(yyjson_equals_str(yyjson_obj_get(record, "status"), "ok"));
                sum += observation(output); ++observed;
            }
        }
        CHECK(observed == 2);
        CHECK(snprintf(f->output, sizeof(f->output), "{\"source_revision\":7,\"through_record\":7,\"text\":\"%d\",\"evidence\":[3,6]}", sum) > 0);
        out->decision.kind = MU_DECISION_COMPLETE;
        mu_json_close(&evidence); mu_json_close(&task);
    } else {
        CHECK(tool_count == 1);
        if (f->calls <= 2) {
            const char *arguments = f->calls == 1 ? "{\"path\":\"facts\",\"offset\":0,\"length\":1}" :
                "{\"path\":\"facts\",\"offset\":2,\"length\":2}";
            f->action = (mu_action_t){1, bytes("read_file"), bytes(arguments)};
            out->decision = (mu_decision_t){MU_DECISION_ACTIONS, &f->action, 1};
        } else {
            mu_json_t summary = {0}; const char *text;
            CHECK(f->calls == 3 && auxiliary_provider.closed && input->generation == 1 && input->context->count == 1);
            CHECK(mu_json_read(&summary, input->summary.data, input->summary.size, 512));
            text = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(summary.doc), "text")); CHECK(text != NULL);
            CHECK(snprintf(f->output, sizeof(f->output), "VERIFIED_SUM=%d", value(text)) > 0);
            out->decision.kind = MU_DECISION_COMPLETE; mu_json_close(&summary);
        }
    }
    out->text = bytes(f->output); return 0;
}
mu_provider_t *mu_provider_open(const mu_provider_options_t *options, mu_model_adapter_t *adapter, const char **error)
{
    struct mu_provider *f;
    CHECK(strcmp(options->name, "deepseek") == 0 && strcmp(options->model, "fixture-model") == 0 && options->requests == allowance);
    f = strcmp(options->instructions, mu_session_summary_instructions()) == 0 ? &auxiliary_provider : &main_provider;
    if (!f->auxiliary) {
        CHECK(strstr(options->instructions, "user-level project guidance") != NULL);
        CHECK(strstr(options->instructions, "mu_context_projection") != NULL);
        CHECK(strstr(options->instructions, "derived_summary") != NULL);
    }
    *adapter = (mu_model_adapter_t){f, 1, 512, open_model, prepare, commit, discard, close_model};
    *error = NULL; return f;
}
mu_provider_report_t mu_provider_report(const mu_provider_t *provider)
{
    CHECK(provider == &main_provider || provider == &auxiliary_provider); return (mu_provider_report_t){0, 0};
}
void mu_provider_close(mu_provider_t *provider)
{
    if (!provider) return;
    CHECK((provider == &main_provider || provider == &auxiliary_provider) && (!provider->opened || provider->closed) && !provider->released);
    provider->released = 1;
}
int main(void)
{
    char workspace[] = "/tmp/mu-memory-cli-XXXXXX", path[256], output[8192];
    volatile sig_atomic_t cancel = 0;
    int saved_out = dup(STDOUT_FILENO), saved_err = dup(STDERR_FILENO), fd, i;
    FILE *capture = tmpfile(); size_t size;
    char *args[] = {"--provider", "deepseek", "--model", "fixture-model", "--workspace", workspace, "--allow-read", "--requests", "4",
        "--steps", "8", "--memory", "summary", "--memory-trigger-groups", "1", "--memory-keep-groups", "0", "--", "sum observations"};
    CHECK(saved_out >= 0 && saved_err >= 0 && capture && mkdtemp(workspace));
    CHECK(snprintf(path, sizeof(path), "%s/facts", workspace) > 0);
    CHECK(dup2(fileno(capture), STDOUT_FILENO) >= 0 && dup2(fileno(capture), STDERR_FILENO) >= 0);
    for (i = 0; i < 3; ++i) {
        const char *data = i == 1 ? "9\n13\n" : "7\n11\n";
        main_provider = (struct mu_provider){0}; auxiliary_provider = (struct mu_provider){0}; auxiliary_provider.auxiliary = 1;
        allowance = i == 2 ? 3u : 4u; args[8] = i == 2 ? "3" : "4";
        fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0600); CHECK(fd >= 0);
        CHECK(write(fd, data, 5) == 5 && close(fd) == 0);
        CHECK(mu_run_command((int)(sizeof(args) / sizeof(args[0])), args, &cancel) == (i == 2 ? 1 : 0));
        CHECK(main_provider.calls == (i == 2 ? 2 : 3) && auxiliary_provider.calls == 1);
        CHECK(main_provider.closed && auxiliary_provider.closed && main_provider.released && auxiliary_provider.released);
        fd = open(path, O_RDONLY); CHECK(fd >= 0 && read(fd, output, 6) == 5 && !memcmp(output, data, 5) && close(fd) == 0);
    }
    CHECK(dup2(saved_out, STDOUT_FILENO) >= 0 && dup2(saved_err, STDERR_FILENO) >= 0);
    CHECK(close(saved_out) == 0 && close(saved_err) == 0);
    CHECK(fseek(capture, 0, SEEK_SET) == 0); size = fread(output, 1, sizeof(output) - 1, capture); output[size] = 0;
    CHECK(!ferror(capture) && feof(capture) && fclose(capture) == 0);
    CHECK(strstr(output, "VERIFIED_SUM=18") && strstr(output, "VERIFIED_SUM=22"));
    CHECK(strstr(output, "memory=summary generation=1 main_dispatches=3 summary_dispatches=1 memory_error=none"));
    CHECK(strstr(output, "memory=summary generation=0 main_dispatches=2 summary_dispatches=1 memory_error=budget"));
    CHECK(strstr(output, "source_revision") == NULL && strstr(output, "derived_summary") == NULL);
    CHECK(unlink(path) == 0 && rmdir(workspace) == 0);
    puts("CLI memory: actual file observations change auxiliary summary and final answer; shared explicit budget, no network"); return 0;
}
