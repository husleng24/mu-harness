/* Only linked into the disposable test peer. A denied action stays denied. */
#include "approval.h"
#include "shared/json.h"
#include <string.h>

static int project_check(yyjson_val *root)
{
    yyjson_val *argv = yyjson_obj_get(root, "argv");
    size_t n = yyjson_arr_size(argv);
    return yyjson_equals_str(yyjson_obj_get(root, "cwd"), ".") &&
        (n == 2 || (n == 3 && yyjson_equals_str(yyjson_arr_get(argv, 1), "-B"))) &&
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
            yyjson_val *path = yyjson_obj_get(root, "path");
            allow = yyjson_equals_str(path, "src/core.py") || yyjson_equals_str(path, "src/format.py");
        } else if (op == MU_LOCAL_PROCESS && policy->scope.exec) {
            allow = project_check(root);
        }
    }
    mu_json_close(&args);
    return allow ? MU_HOST_AUTH_ALLOW : MU_HOST_AUTH_DENY;
}
