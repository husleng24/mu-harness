#ifndef MU_MODEL_USAGE_H
#define MU_MODEL_USAGE_H
#include "mu_adapter.h"
#include "shared/json.h"

/* Optional accounting must not invalidate a completed decision or turn a
 * missing, duplicate or overflowing count into a plausible usage report. */
static inline int mu_usage_add(size_t *count, yyjson_val *value)
{
    if (!yyjson_is_uint(value) || yyjson_get_uint(value) > (size_t)-1 - *count) return 0;
    *count += (size_t)yyjson_get_uint(value);
    return 1;
}
static inline mu_token_usage_t mu_usage_pair(yyjson_val *object, const char *input, const char *output)
{
    mu_token_usage_t usage = {0};
    if (!mu_json_object(object) || !mu_usage_add(&usage.input, yyjson_obj_get(object, input)) ||
        !mu_usage_add(&usage.output, yyjson_obj_get(object, output))) return (mu_token_usage_t){0};
    usage.known = 1;
    return usage;
}
static inline mu_token_usage_t mu_usage_checked(mu_token_usage_t usage, yyjson_val *total)
{
    if (!usage.known || usage.input > (size_t)-1 - usage.output ||
        (total && (!yyjson_is_uint(total) || yyjson_get_uint(total) != usage.input + usage.output)))
        return (mu_token_usage_t){0};
    return usage;
}
#endif
