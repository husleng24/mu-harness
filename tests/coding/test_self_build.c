#define _POSIX_C_SOURCE 200809L
#include "../check.h"
#include "submission.h"
#include "shared/json.h"
#include <string.h>
#include <sys/stat.h>

/* The policy sees only public feedback. In particular the control flag and
 * review material below are never part of the model configuration. */
typedef struct {
    mu_action_t proposal;
    char args[2048];
    int phase, approved;
} policy_t;

static const char build[] =
    "set -e; cmake -S . -B /scratch/out -DMU_BUILD_HOST=OFF -DMU_BUILD_ENVIRONMENT=ON "
    "-DCMAKE_BUILD_TYPE=Release; cmake --build /scratch/out -j2; "
    "cc -std=c99 -Werror -I. -DMU_TEST_TMP='\"/scratch\"' -x c -o /scratch/probe - <<'C'\n"
    "#define _POSIX_C_SOURCE 200809L\n#include \"tests/check.h\"\n#include <unistd.h>\n"
    "int main(void) { char dir[]=MU_TEST_TMP \"/suite-XXXXXX\"; CHECK(mkdtemp(dir)); CHECK(!rmdir(dir)); }\nC\n"
    "/scratch/probe";
static const char read_args[] = "{\"path\":\"tests/check.h\",\"offset\":0,\"length\":2048}";
static const char edit_args[] =
    "{\"path\":\"tests/check.h\",\"edits\":["
    "{\"old_text\":\"#ifdef __APPLE__\",\"new_text\":\"#ifndef MU_TEST_TMP\\n#ifdef __APPLE__\"},"
    "{\"old_text\":\"#endif\\n\\n/* Unlike\",\"new_text\":\"#endif\\n#endif\\n\\n/* Unlike\"}]}";

static mu_bytes_t text(const char *s)
{
    return (mu_bytes_t){(const unsigned char *)s, strlen(s)};
}

static int equal(mu_bytes_t b, const char *s)
{
    return b.size == strlen(s) && !memcmp(b.data, s, b.size);
}

static int open_policy(void *context, void **state)
{
    *state = context;
    return 0;
}

static int commit(void *state)
{
    ++((policy_t *)state)->phase;
    return 0;
}

static void discard(void *state) { (void)state; }
static int close_policy(void *state) { (void)state; return 0; }

static int prepare(void *state, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t count,
                   const mu_request_t *req, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    policy_t *p = state;
    const mu_context_t *c = input->context;
    const mu_record_t *last = &c->records[c->count - 1];
    mu_json_t j = {0};
    yyjson_val *body = NULL;
    (void)cancel;
    CHECK(count >= 5 && equal(tools[3].name, "bash"));
    *out = (mu_model_output_t){.request_id = req->id, .decision = {MU_DECISION_ACTIONS, &p->proposal, 1}};
    if (p->phase) {
        mu_bytes_t result;
        CHECK(last->kind == MU_RECORD_OBSERVATION);
        result = last->data.observation.output;
        CHECK(mu_json_read(&j, result.data, result.size, MU_LOCAL_OUTPUT_CAP));
        body = yyjson_doc_get_root(j.doc);
    }
    if (p->phase == 0 || p->phase == 3) {
        if (p->phase) {
            CHECK(last->data.observation.status == MU_ACTION_OK && yyjson_is_true(yyjson_obj_get(body, "applied")));
        } else CHECK(last->kind == MU_RECORD_USER);
        p->proposal = (mu_action_t){1, text("bash"), text(p->args)};
    } else if (p->phase == 2) {
        const char *contents = mu_json_string(yyjson_obj_get(body, "content"));
        CHECK(last->data.observation.status == MU_ACTION_OK && contents && strstr(contents, "#ifdef __APPLE__") &&
              strstr(contents, "#define MU_TEST_TMP") && !strstr(contents, "#ifndef MU_TEST_TMP"));
        p->proposal = (mu_action_t){1, text("apply_edits"), text(edit_args)};
    } else {
        const char *diagnostic = mu_json_string(yyjson_obj_get(body, "stderr"));
        CHECK((p->phase == 1 || p->phase == 4) && diagnostic);
        if (last->data.observation.status == MU_ACTION_ERROR) {
            if (p->phase != 1 || !strstr(diagnostic, "MU_TEST_TMP")) fprintf(stderr, "build: %s\n", diagnostic);
            CHECK(p->phase == 1 && strstr(diagnostic, "MU_TEST_TMP") && strstr(diagnostic, "redefined"));
            p->proposal = (mu_action_t){1, text("read_file"), text(read_args)};
        } else {
            CHECK(last->data.observation.status == MU_ACTION_OK && !*diagnostic &&
                  yyjson_is_int(yyjson_obj_get(body, "exit_code")) && !yyjson_get_int(yyjson_obj_get(body, "exit_code")));
            out->decision = (mu_decision_t){.kind = MU_DECISION_COMPLETE};
            out->text = text("Public build and temporary directory check passed.");
        }
    }
    mu_json_close(&j);
    return 0;
}

static mu_host_authorization_t approve(void *context, const mu_request_t *request)
{
    const mu_action_t *a = &request->data.action.action;
    policy_t *p = context;
    if ((equal(a->name, "bash") && equal(a->arguments, p->args)) ||
        (equal(a->name, "read_file") && equal(a->arguments, read_args)) ||
        (equal(a->name, "apply_edits") && equal(a->arguments, edit_args))) {
        ++p->approved;
        return MU_HOST_AUTH_ALLOW;
    }
    return MU_HOST_AUTH_DENY;
}

static mu_workspace_id_t identity(const char *path)
{
    struct stat st;
    CHECK(!stat(path, &st));
    return (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino};
}

int main(int argc, char **argv)
{
    const char *check[] = {"/bin/bash", "-ec",
        "test ! -e /scratch/out; cmake -S . -B /scratch/out -DMU_BUILD_HOST=OFF -DMU_BUILD_ENVIRONMENT=ON "
        "-DCMAKE_BUILD_TYPE=Release >/scratch/config; cmake --build /scratch/out -j2 >/scratch/build; "
        "/scratch/out/test_mukernel >/scratch/kernel; mkdir /scratch/other; "
        "cat >/scratch/private.c <<'C'\n#define _POSIX_C_SOURCE 200809L\n"
        "#include \"tests/check.h\"\n#include <unistd.h>\n"
        "int main(int argc, char **argv) {char d[]=MU_TEST_TMP \"/trial-XXXXXX\"; (void)argv;"
        "if(argc>1){CHECK(mkdtemp(d));CHECK(!rmdir(d));}puts(MU_TEST_TMP);}\nC\n"
        "cc -I. -Wall -Werror /scratch/private.c -o /scratch/original; /scratch/original; "
        "cc -I. -Wall -Werror -DMU_TEST_TMP='\"/scratch/other\"' /scratch/private.c -o /scratch/check; "
        "/scratch/check test", NULL};
    mu_repository_input_t files[64];
    mu_repository_config_t config = {0};
    mu_run_options_t o = mu_run_options_defaults();
    policy_t p = {0};
    mu_submission_policy_t policy = {.context = &p, .authorize = approve};
    mu_agent_model_t model = {.adapter = {&p, 1, sizeof(p.args), open_policy, prepare, commit, discard, close_policy}};
    mu_submission_t *owner = NULL;
    mu_repository_t *review;
    const mu_submission_result_t *result;
    mu_json_writer_t json = {0};
    yyjson_mut_val *command;
    mu_execution_t facts;
    mu_replacement_t effect;
    const char *patch, *error;
    size_t i;
    CHECK(argc > 6 && argc - 6 <= 64);
    config = (mu_repository_config_t){.source = argv[4], .source_id = identity(argv[4]),
        .destination = argv[5], .destination_id = identity(argv[5]), .patch = "changes.patch", .slot = argv[3],
        .group = argv[2], .files = files, .count = (size_t)(argc - 6), .version_bytes = 524288};
    for (i = 0; i < config.count; ++i)
        files[i] = (mu_repository_input_t){argv[6 + i], !strcmp(argv[6 + i], "tests/check.h")};
    CHECK(mu_json_writer_open(&json, 16384));
    command = yyjson_mut_obj(json.doc);
    CHECK(command && yyjson_mut_obj_add_str(json.doc, command, "cwd", ".") &&
          yyjson_mut_obj_add_str(json.doc, command, "command", build) &&
          mu_json_write(&json, command, p.args, sizeof(p.args)));
    mu_json_writer_close(&json);
    o.repository = &config;
    o.task.allow_read = o.task.scope.write = o.task.scope.exec = 1;
    o.task.text = "Build the standalone project. Make the test temporary root configurable, preserving defaults.";
    o.task.command_timeout_ms = 30000;
    o.task.steps = 20;
    o.task.requests = 8;
    error = mu_submission_open(&o, &policy, &owner);
    if (error) fprintf(stderr, "open self-build: %s\n", error);
    CHECK(!error && !mu_submission_run(owner, &model, NULL));
    result = mu_submission_result(owner);
    CHECK(result->ready && result->receipt->budget.charged == (size_t)p.phase);
    printf("self-build files=%zu decisions=%d approved=%d\n", config.count, p.phase, p.approved);
    if (!strcmp(argv[1], "self-fixed")) {
        CHECK(p.phase == 2 && p.approved == 1 && !mu_submission_close(&owner));
        return 0;
    }
    CHECK(p.phase == 5 && p.approved == 4);
    error = mu_submission_review_repository(&owner, check, "/tmp\n/scratch/other\n", &facts, &patch, &review);
    if (error) fprintf(stderr, "%s: %.*s\n", error, (int)facts.streams[1].size, facts.streams[1].bytes);
    CHECK(!error && !owner && patch && review);
    CHECK(!mu_repository_reconcile(config.destination, &config.destination_id, "review", patch, &policy.cancel));
    CHECK(!mu_repository_publish(review, &policy.cancel, &effect) && effect.applied == 1 && effect.durable);
    CHECK(!mu_repository_close(review));
    return 0;
}
