#include "skills.h"
#include "shared/json.h"
#include "workspace/operations.h"
#include <string.h>

static int parse(mu_bytes_t args, mu_json_t *json, const char **id, const char **file)
{
    yyjson_val *root;
    if (!mu_json_read(json, args.data, args.size, MU_LOCAL_ARGUMENT_CAP)) return 0;
    root = yyjson_doc_get_root(json->doc);
    *id = mu_json_string(yyjson_obj_get(root, "skill"));
    *file = mu_json_string(yyjson_obj_get(root, "file"));
    return mu_json_object(root) && yyjson_obj_size(root) == 2 && *id && **id && strlen(*id) < MU_SKILL_ID &&
        *file && strlen(*file) < MU_WORKSPACE_PATH_CAP && mu_local_path(*file) &&
        (!strcmp(*file, MU_SKILL_MANUAL) || !strncmp(*file, "references/", 11));
}
int mu_skills_validate(const mu_action_t *action)
{
    mu_json_t json = {0};
    const char *id, *file;
    int valid = parse(action->arguments, &json, &id, &file);
    mu_json_close(&json);
    return !valid;
}
void mu_skills_execute(mu_skills_t *s, const mu_request_t *r, const mu_cancel_t *cancel,
                       char *buffer, mu_tool_output_t *out)
{
    mu_json_t json = {0};
    const char *id, *file, *error = "Invalid skill request";
    size_t n = 0;
    if (s && parse(r->data.action.action.arguments, &json, &id, &file))
        error = mu_skills_material(s, id, file, cancel, buffer, MU_LOCAL_OUTPUT_CAP, &n);
    mu_json_close(&json);
    *out = (mu_tool_output_t){r->id, error ? MU_ACTION_ERROR : MU_ACTION_OK,
        {(const unsigned char *)(error ? error : buffer), error ? strlen(error) : n}};
}
