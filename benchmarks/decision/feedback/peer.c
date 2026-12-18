/* Only for disposable fixtures on hosted CI. The operator supplies a task,
 * never arbitrary CLI flags. No shell, search, store, network or credentials. */
#include "approval.h"
#include "check.h"
#include "run.h"
#include "shared/json.h"
#include <string.h>

/* Host still validates and requests authorization for every proposal.
 * The only permitted file is the public input/output. In particular, the
 * local verifier's reference is inaccessible even when its name is guessed. */
mu_host_authorization_t __wrap_mu_cli_authorize(void *context, const mu_request_t *request)
{
    const mu_approval_t *approval = context;
    const mu_action_t *a = &request->data.action.action;
    mu_local_operation_t op = mu_local_request(a->name, approval->scope);
    mu_json_t doc = {0};
    int allow = 0;
    if (op == MU_LOCAL_READ && a->name.size == 13 && !memcmp(a->name.data, "read_evidence", 13))
        return MU_HOST_AUTH_ALLOW;
    if ((op == MU_LOCAL_READ || op == MU_LOCAL_EDIT || op == MU_LOCAL_WRITE) &&
        mu_json_read(&doc, a->arguments.data, a->arguments.size, MU_LOCAL_ARGUMENT_CAP))
        allow = yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(doc.doc), "path"), "service.ini");
    mu_json_close(&doc);
    if (!allow) fputs("fixture_denied\n", stderr);
    return allow ? MU_HOST_AUTH_ALLOW : MU_HOST_AUTH_DENY;
}

int main(int argc, char **argv)
{
    volatile sig_atomic_t cancel = 0;
    const char *tmp = getenv("RUNNER_TEMP");
    char *args[20] = {"--model", "local", "--workspace", NULL, "--allow-read", "--allow-write",
                      "--requests", NULL, "--steps", "32", "--check", "service.ini", "reference.bin"};
    int n = 13;
    CHECK((argc == 5 || argc == 6) && tmp && *tmp && getenv("GITHUB_ACTIONS"));
    CHECK(!strncmp(argv[1], tmp, strlen(tmp)) && !strncmp(argv[1] + strlen(tmp), "/mu-feedback-", 13));
    CHECK(!strchr(argv[1] + strlen(tmp) + 1, '/'));
    args[3] = argv[1]; args[7] = argv[3];
    if (!strcmp(argv[2], "feedback")) args[n++] = "--check-feedback";
    else CHECK(!strcmp(argv[2], "plain"));
    if (argc == 6 && !strcmp(argv[5], "raw")) {
        /* Ten groups span the six setup and four free calls. Keep the
         * production DM policy text and tools while retaining all records. */
        args[n++] = "--memory"; args[n++] = "decision";
        args[n++] = "--memory-keep-groups"; args[n++] = "10";
    } else if (argc == 6) {
        CHECK(!strcmp(argv[5], "keep") || !strcmp(argv[5], "decision"));
        args[n++] = "--memory"; args[n++] = argv[5];
    }
    args[n++] = "--"; args[n++] = argv[4];
    return mu_run_command(n, args, &cancel);
}
