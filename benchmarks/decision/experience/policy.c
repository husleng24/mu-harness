/* A disposable hosted fixture. Only this target substitutes the approval UI. */
#include "approval.h"
#include "check.h"
#include "run.h"
#include "shared/json.h"
#include <string.h>

mu_host_authorization_t __wrap_mu_cli_authorize(void *context, const mu_request_t *request)
{
    const mu_approval_t *policy = context;
    const mu_action_t *a = &request->data.action.action;
    mu_local_operation_t op = mu_local_request(a->name, policy->scope);
    mu_json_t doc = {0};
    int allow = op == MU_LOCAL_READ || op == MU_LOCAL_FIND || op == MU_LOCAL_SEARCH;
    if ((op == MU_LOCAL_WRITE || op == MU_LOCAL_EDIT) && policy->scope.write &&
        mu_json_read(&doc, a->arguments.data, a->arguments.size, MU_LOCAL_ARGUMENT_CAP)) {
        yyjson_val *root = yyjson_doc_get_root(doc.doc);
        allow = mu_json_object(root) && yyjson_equals_str(yyjson_obj_get(root, "path"), "target.ini");
    }
    mu_json_close(&doc);
    if (!allow) fputs("fixture_denied\n", stderr);
    return allow ? MU_HOST_AUTH_ALLOW : MU_HOST_AUTH_DENY;
}

int main(int argc, char **argv)
{
    const char *temp = getenv("RUNNER_TEMP");
    const char *hosted = getenv("RUNNER_ENVIRONMENT");
    volatile sig_atomic_t cancel = 0;
    char *args[24] = {"--model", "local", "--workspace", NULL, "--allow-read", "--allow-search",
                      "--requests", "8", "--steps", "48"};
    int n = 10;
    CHECK((argc == 8 || argc == 9) && temp && *temp && hosted && !strcmp(hosted, "github-hosted"));
    CHECK(!strncmp(argv[1], temp, strlen(temp)) && !strncmp(argv[1] + strlen(temp), "/mu-exp-", 8));
    CHECK(!strchr(argv[1] + strlen(temp) + 1, '/'));
    args[3] = argv[1];
    if (argc == 8) { args[n++] = "--memory"; args[n++] = "keep"; }
    else if (!strcmp(argv[8], "checkpoint")) {
        /* Reuse the documented 8/2 configuration to preserve native
         * interaction through the eight requests of this comparison. */
        args[n++] = "--memory"; args[n++] = "checkpoint";
        args[n++] = "--memory-trigger-groups"; args[n++] = "8";
        args[n++] = "--memory-keep-groups"; args[n++] = "2";
    }
    else CHECK(!strcmp(argv[8], "default"));
    if (!strcmp(argv[2], "edit")) args[n++] = "--allow-write";
    else CHECK(!strcmp(argv[2], "read"));
    if (!strcmp(argv[3], "store")) {
        args[n++] = "--store"; args[n++] = argv[4];
    } else if (!strcmp(argv[3], "experience") || !strcmp(argv[3], "recall")) {
        args[n++] = !strcmp(argv[3], "experience") ? "--experience" : "--recall";
        args[n++] = argv[4]; args[n++] = argv[5]; args[n++] = argv[6];
    } else CHECK(!strcmp(argv[3], "cold"));
    args[n++] = "--"; args[n++] = argv[7];
    return mu_run_command(n, args, &cancel);
}
