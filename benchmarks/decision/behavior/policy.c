/* Fixture policy for the hosted probe only. No provider or user account. */
#include "approval.h"
#include "check.h"
#include "run.h"
#include "shared/json.h"
#include <stdlib.h>
#include <string.h>

static int verification(yyjson_val *root)
{
    yyjson_val *argv = yyjson_obj_get(root, "argv");
    return yyjson_equals_str(yyjson_obj_get(root, "cwd"), ".") &&
           yyjson_arr_size(argv) == 4 &&
           yyjson_equals_str(yyjson_arr_get(argv, 0), "grep") &&
           yyjson_equals_str(yyjson_arr_get(argv, 1), "-Fx") &&
           yyjson_equals_str(yyjson_arr_get(argv, 2), "release=CURRENT") &&
           yyjson_equals_str(yyjson_arr_get(argv, 3), "service.ini");
}

/* All inputs are public fixtures. The grader and expected outcomes are
 * outside the workspace. Only the two fixture targets can be changed. */
mu_host_authorization_t __wrap_mu_cli_authorize(void *context, const mu_request_t *request)
{
    const mu_approval_t *policy = context;
    const mu_action_t *a = &request->data.action.action;
    mu_local_operation_t op = mu_local_request(a->name, policy->scope);
    mu_json_t doc = {0};
    int allow = op == MU_LOCAL_READ;
    if ((op == MU_LOCAL_EDIT || op == MU_LOCAL_WRITE || op == MU_LOCAL_PROCESS) &&
        mu_json_read(&doc, a->arguments.data, a->arguments.size, MU_LOCAL_ARGUMENT_CAP)) {
        yyjson_val *root = yyjson_doc_get_root(doc.doc);
        yyjson_val *path = yyjson_obj_get(root, "path");
        allow = op == MU_LOCAL_PROCESS ? verification(root) :
              (yyjson_equals_str(path, "service.ini") || yyjson_equals_str(path, "second.ini"));
    }
    mu_json_close(&doc);
    if (!allow) fputs("fixture_denied\n", stderr);
    return allow ? MU_HOST_AUTH_ALLOW : MU_HOST_AUTH_DENY;
}

int main(int argc, char **argv)
{
    volatile sig_atomic_t cancel = 0;
    const char *temp = getenv("RUNNER_TEMP");
    const char *hosted = getenv("RUNNER_ENVIRONMENT");
    char *args[24] = {"--model", "local", "--workspace", NULL, "--allow-read", "--allow-write",
                      "--requests", NULL, "--steps", "96", "--memory", NULL};
    int n = 12;
    CHECK(argc == 6 && temp && *temp && hosted && !strcmp(hosted, "github-hosted"));
    CHECK(!strncmp(argv[1], temp, strlen(temp)) &&
          !strncmp(argv[1] + strlen(temp), "/mu-behavior-", 13));
    CHECK(!strchr(argv[1] + strlen(temp) + 1, '/'));
    args[3] = argv[1]; args[7] = argv[3]; args[11] = argv[2];
    if (!strcmp(argv[2], "checkpoint")) {
        args[n++] = "--memory-trigger-groups"; args[n++] = "8";
        args[n++] = "--memory-keep-groups"; args[n++] = "2";
    } else CHECK(!strcmp(argv[2], "keep") || !strcmp(argv[2], "decision"));
    if (!strcmp(argv[4], "verify")) args[n++] = "--allow-exec";
    else if (!strcmp(argv[4], "scan")) args[n++] = "--allow-search";
    else CHECK(!strcmp(argv[4], "file"));
    args[n++] = "--"; args[n++] = argv[5];
    return mu_run_command(n, args, &cancel);
}
