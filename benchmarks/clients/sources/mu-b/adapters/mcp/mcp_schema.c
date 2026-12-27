#include "mcp_schema.h"
#include <string.h>

/* The same strict subset is used on every transport. Keep the original
 * declaration intact. Unknown keywords could narrow the accepted input. */
static int keywords(yyjson_val *schema, const char *type)
{
    size_t i, n;
    yyjson_val *key, *value;
    yyjson_obj_foreach(schema, i, n, key, value) {
        const char *k = yyjson_get_str(key);
        if (!strcmp(k, "type")) continue;
        if ((!strcmp(k, "description") || !strcmp(k, "title")) && mu_json_string(value)) continue;
        if (!strcmp(type, "object") && (!strcmp(k, "properties") || !strcmp(k, "required") ||
            !strcmp(k, "additionalProperties"))) continue;
        if (!strcmp(type, "array") && (!strcmp(k, "items") ||
            ((!strcmp(k, "minItems") || !strcmp(k, "maxItems")) && yyjson_is_uint(value)))) continue;
        if (!strcmp(type, "string") && (!strcmp(k, "enum") ||
            ((!strcmp(k, "minLength") || !strcmp(k, "maxLength")) && yyjson_is_uint(value)))) continue;
        if (!strcmp(type, "integer") && (!strcmp(k, "minimum") || !strcmp(k, "maximum")) && yyjson_is_int(value) &&
            (!yyjson_is_uint(value) || yyjson_get_uint(value) <= INT64_MAX)) continue;
        return 0;
    }
    return 1;
}

static int length(yyjson_val *schema, const char *min, const char *max, size_t size, int checking)
{
    yyjson_val *lo = yyjson_obj_get(schema, min), *hi = yyjson_obj_get(schema, max);
    uint64_t lower = lo ? yyjson_get_uint(lo) : 0, upper = hi ? yyjson_get_uint(hi) : UINT64_MAX;
    return lower <= upper && (!checking || (lower <= size && size <= upper));
}

static int node(yyjson_val *schema, yyjson_val *arg, size_t depth)
{
    const char *type;
    size_t i, count;
    yyjson_val *v;
    if (depth > 8 || !mu_json_object(schema) || !(type = mu_json_string(yyjson_obj_get(schema, "type"))) ||
        !keywords(schema, type)) return 0;
    if (!strcmp(type, "object")) {
        yyjson_val *properties = yyjson_obj_get(schema, "properties"), *required = yyjson_obj_get(schema, "required");
        yyjson_val *key;
        size_t size = yyjson_obj_size(properties);
        if (!mu_json_object(properties) || !yyjson_is_arr(required) || yyjson_arr_size(required) != size ||
            !yyjson_is_false(yyjson_obj_get(schema,"additionalProperties")) ||
            (arg && (!mu_json_object(arg) || yyjson_obj_size(arg) != size))) return 0;
        yyjson_obj_foreach(properties, i, count, key, v) {
            const char *name = yyjson_get_str(key);
            yyjson_val *field, *actual = arg ? yyjson_obj_get(arg, name) : NULL;
            size_t j, n, matches = 0;
            yyjson_arr_foreach(required, j, n, field) if (yyjson_equals_str(field, name)) ++matches;
            if (!*name || matches != 1 || (arg && !actual) || !node(v, actual, depth+1)) return 0;
        }
        return 1;
    }
    if (!depth) return 0;
    if (!strcmp(type, "array")) {
        yyjson_val *items = yyjson_obj_get(schema, "items");
        if (!length(schema, "minItems", "maxItems", yyjson_arr_size(arg), !!arg) ||
            (arg && !yyjson_is_arr(arg)) || !node(items, NULL, depth+1)) return 0;
        if (arg) yyjson_arr_foreach(arg, i, count, v) if (!node(items, v, depth+1)) return 0;
        return 1;
    }
    if (!strcmp(type, "string")) {
        yyjson_val *values = yyjson_obj_get(schema, "enum");
        size_t chars = 0;
        int found = !values || !arg;
        if (arg) {
            const unsigned char *str = (const unsigned char *)mu_json_string(arg);
            if (!str) return 0;
            for (; *str; ++str) if ((*str & 0xc0u) != 0x80u) ++chars;
        }
        if (values) {
            if (!yyjson_arr_size(values) || yyjson_arr_size(values) > 64) return 0;
            yyjson_arr_foreach(values, i, count, v) {
                const char *choice = mu_json_string(v);
                size_t j;
                if (!choice) return 0;
                for (j = 0; j < i; ++j)
                    if (yyjson_equals_str(yyjson_arr_get(values, j), choice)) return 0;
                if (arg && yyjson_equals_str(arg, choice)) found = 1;
            }
        }
        return found && length(schema, "minLength", "maxLength", chars, !!arg);
    }
    if (!strcmp(type, "integer")) {
        yyjson_val *min = yyjson_obj_get(schema, "minimum"), *max = yyjson_obj_get(schema, "maximum");
        int64_t low = min ? yyjson_get_sint(min) : INT64_MIN, high = max ? yyjson_get_sint(max) : INT64_MAX;
        if (arg && yyjson_is_uint(arg) && yyjson_get_uint(arg) > INT64_MAX) return !max;
        return low <= high && (!arg || (yyjson_is_int(arg) && yyjson_get_sint(arg) >= low && yyjson_get_sint(arg) <= high));
    }
    if (!strcmp(type, "number")) return !arg || yyjson_is_num(arg);
    return !strcmp(type, "boolean") && (!arg || yyjson_is_bool(arg));
}

int mu_mcp_schema(yyjson_val *schema, yyjson_val *arguments)
{
    return mu_json_tree(schema) && (!arguments || mu_json_tree(arguments)) && node(schema, arguments, 0);
}
