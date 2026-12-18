#ifndef MU_MUTATION_DETAIL_H
#define MU_MUTATION_DETAIL_H
#include "shared/json.h"
#include "shared/text.h"
#include "tools/local_tools.h"
#include <inttypes.h>
#include <string.h>

/* One rendering for the decision event and terminal activity. Only local
 * diagnostic identifiers and bounded positions belong here. The caller
 * reports effects separately, even when the execution status is an error. */
static inline mu_result_t mu_mutation_detail(mu_text_t *out, yyjson_val *root, mu_action_status_t status)
{
    yyjson_val *applied = yyjson_obj_get(root, "applied");
    yyjson_val *hits = yyjson_obj_get(root, "first_two_match_offsets");
    yyjson_val *matches = yyjson_obj_get(root, "matches_pinned_reference");
    yyjson_val *difference = yyjson_obj_get(root, "first_difference_byte");
    const char *fields[] = {"error", "cleanup_error"};
    size_t i;
    for (i = 0; i < sizeof(fields)/sizeof(*fields); ++i) {
        yyjson_val *field = yyjson_obj_get(root, fields[i]);
        const char *code;
        if (!field || yyjson_equals_str(field, "none")) continue;
        code = mu_json_string(field);
        if (!code || !*code || code[strspn(code, "abcdefghijklmnopqrstuvwxyz0123456789_")])
            return MU_INVALID_ARGUMENT;
        mu_text_add(out, " %s=%s", fields[i], code);
    }
    if (hits) {
        yyjson_val *first = yyjson_arr_get(hits, 0), *second = yyjson_arr_get(hits, 1);
        if (status != MU_ACTION_ERROR || !yyjson_is_false(applied) ||
            !yyjson_equals_str(yyjson_obj_get(root, "error"), "multiple_matches") ||
            yyjson_arr_size(hits) != 2 || !yyjson_is_uint(first) || !yyjson_is_uint(second) ||
            yyjson_get_uint(first) >= yyjson_get_uint(second) || yyjson_get_uint(second) >= MU_LOCAL_FILE_CAP)
            return MU_INVALID_ARGUMENT;
        mu_text_add(out, " first_two_match_offsets=%" PRIu64 ",%" PRIu64,
                    yyjson_get_uint(first), yyjson_get_uint(second));
    }
    if (matches || difference) {
        if (status != MU_ACTION_OK || !yyjson_is_bool(applied) || !yyjson_is_bool(matches) ||
            !mu_json_string(yyjson_obj_get(yyjson_obj_get(root, "change"), "path")) ||
            !yyjson_equals_str(yyjson_obj_get(root, "error"), "none")) return MU_INVALID_ARGUMENT;
        if (yyjson_is_true(matches)) {
            if (difference) return MU_INVALID_ARGUMENT;
            mu_text_add(out, " matches_pinned_reference=yes");
        } else {
            if (!yyjson_is_uint(difference) || yyjson_get_uint(difference) > MU_LOCAL_FILE_CAP)
                return MU_INVALID_ARGUMENT;
            mu_text_add(out, " matches_pinned_reference=no first_difference_byte=%" PRIu64, yyjson_get_uint(difference));
        }
    }
    return out->failed ? MU_STORAGE_TOO_SMALL : MU_OK;
}
#endif
