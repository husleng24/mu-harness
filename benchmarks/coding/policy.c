/* Only linked into the disposable test peer. A denied action stays denied. */
#include "approval.h"
#include "shared/json.h"
#include <string.h>
#include <sys/stat.h>

static int project_check(yyjson_val *root)
{
    yyjson_val *argv = yyjson_obj_get(root, "argv");
    return yyjson_equals_str(yyjson_obj_get(root, "cwd"), ".") &&
        yyjson_arr_size(argv) == 3 && yyjson_equals_str(yyjson_arr_get(argv, 1), "-B") &&
        yyjson_equals_str(yyjson_arr_get_first(argv), "python3") &&
        yyjson_equals_str(yyjson_arr_get_last(argv), "check.py");
}

mu_host_authorization_t __wrap_mu_cli_authorize(void *context, const mu_request_t *request)
{
    const mu_approval_t *policy = context;
    const mu_action_t *a = &request->data.action.action;
    mu_local_operation_t op = mu_local_request(a->name, policy->scope);
    mu_json_t args = {0};
    int allow = op == MU_LOCAL_READ;
    if (!allow && mu_json_read(&args, a->arguments.data, a->arguments.size, MU_LOCAL_ARGUMENT_CAP)) {
        yyjson_val *root = yyjson_doc_get_root(args.doc);
        if ((op == MU_LOCAL_EDIT || op == MU_LOCAL_WRITE) && policy->scope.write) {
            /* The only writable source mount contains existing flat Python modules.
             * The independently checked set of affected files is never used here. */
            const char *path = mu_json_string(yyjson_obj_get(root, "path"));
            struct stat info;
            allow = path && !strncmp(path, "src/", 4) && !strchr(path + 4, '/') &&
                strlen(path) > 7 && !strcmp(path + strlen(path) - 3, ".py") &&
                !stat(path, &info) && S_ISREG(info.st_mode);
        } else if (op == MU_LOCAL_PROCESS && policy->scope.exec) {
            allow = project_check(root);
        }
    }
    mu_json_close(&args);
    return allow ? MU_HOST_AUTH_ALLOW : MU_HOST_AUTH_DENY;
}
