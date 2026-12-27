#include "local_internal.h"
#include "workspace/discovery.h"
#include "shared/json.h"
#include <stdio.h>
#include <string.h>

/* Reserve a fully escaped 1023-byte gap path, keys and decimal counts. */
#define TRAILER (6u * 1024u + 512u)
typedef struct { char *output; size_t used, matches; } rows_t;

static int parse(mu_local_operation_t op, const mu_action_t *action, mu_scan_query_t *query)
{
    mu_json_t json = {0};
    yyjson_val *root;
    const char *directory, *pattern;
    int ok = 0;
    if (!mu_json_read(&json, action->arguments.data, action->arguments.size, 8192)) goto done;
    root = yyjson_doc_get_root(json.doc);
    directory = mu_json_string(yyjson_obj_get(root, "directory"));
    if (!mu_json_object(root) || !directory || !*directory || strlen(directory) >= sizeof(query->directory)) goto done;
    while (!strncmp(directory, "./", 2)) directory += 2;
    if (!*directory) directory = ".";
    if (op == MU_LOCAL_SEARCH) {
        const char *literal = mu_json_string(yyjson_obj_get(root, "query"));
        if (yyjson_obj_size(root) != 3 || !literal || !*literal || strlen(literal) >= sizeof(query->literal)) goto done;
        strcpy(query->literal, literal);
        pattern = mu_json_string(yyjson_obj_get(root, "file_pattern"));
        query->recursive = 1;
    } else {
        pattern = mu_json_string(yyjson_obj_get(root, "pattern"));
        if (yyjson_obj_size(root) != 2 || !pattern) goto done;
        query->recursive = !strncmp(pattern, "**/", 3);
        if (query->recursive) pattern += 3;
    }
    if (!pattern || strlen(pattern) >= sizeof(query->pattern)) goto done;
    strcpy(query->directory, directory);
    strcpy(query->pattern, pattern);
    ok = mu_scan_valid(query);
done:
    mu_json_close(&json);
    return ok;
}

int mu_discovery_validate(mu_local_operation_t op, const mu_action_t *action)
{
    mu_scan_query_t query = {0};
    return !parse(op, action, &query);
}

/* Commit whole rows only. A size limit is a coverage gap, not an I/O error. */
static int append(void *context, const char *path, int directory, const mu_scan_hit_t *hit)
{
    rows_t *s = context;
    mu_json_writer_t w;
    yyjson_mut_val *row;
    char *text;
    size_t size;
    int ok = -1;
    if (!mu_json_writer_open(&w, 32768)) goto done;
    row = yyjson_mut_obj(w.doc);
    if (!row || !yyjson_mut_obj_add_str(w.doc, row, "path", path) ||
        !yyjson_mut_obj_add_str(w.doc, row, "type", directory ? "directory" : "file")) goto done;
    if (hit && (!yyjson_mut_obj_add_uint(w.doc, row, "line", hit->line) ||
        !yyjson_mut_obj_add_uint(w.doc, row, "match_offset", hit->position) ||
        !yyjson_mut_obj_add_uint(w.doc, row, "offset", hit->offset) ||
        !yyjson_mut_obj_add_uint(w.doc, row, "length", hit->length) ||
        !yyjson_mut_obj_add_strn(w.doc, row, "snippet", hit->snippet, hit->size))) goto done;
    text = yyjson_mut_val_write_opts(row, 0, &w.allocator, &size, NULL);
    if (!text) goto done;
    if (s->matches == MU_WORKSPACE_MATCH_LIMIT || size + (s->matches != 0) > MU_LOCAL_OUTPUT_CAP - TRAILER - s->used)
        ok = 0;
    else {
        if (s->matches) s->output[s->used++] = ',';
        memcpy(s->output + s->used, text, size);
        s->used += size; ++s->matches;
        ok = 1;
    }
done:
    mu_json_writer_close(&w);
    return ok;
}

static int finish(rows_t *rows, const mu_scan_result_t *s)
{
    int n = snprintf(rows->output + rows->used, TRAILER,
        "],\"complete\":%s,\"scanned\":%zu,\"excluded\":%zu,\"skipped\":%zu,\"node_modules_pruned\":%zu,"
        "\"entry_limit\":%s,\"depth_limit\":%s,\"byte_limit\":%s,\"truncated\":%s,\"first_gap\":",
        s->gap_reason ? "false" : "true", s->scanned, s->excluded, s->skipped, s->pruned,
        s->entry_limit ? "true" : "false", s->depth_limit ? "true" : "false",
        s->byte_limit ? "true" : "false", s->truncated ? "true" : "false");
    if (n < 0 || (size_t)n >= TRAILER - 5) return 0;
    rows->used += (size_t)n;
    if (s->gap_reason) {
        mu_json_writer_t w;
        yyjson_mut_val *value;
        int ok = mu_json_writer_open(&w, 32768) && (value = yyjson_mut_obj(w.doc)) &&
            yyjson_mut_obj_add_str(w.doc, value, "path", s->gap_path) &&
            yyjson_mut_obj_add_str(w.doc, value, "reason", s->gap_reason) &&
            mu_json_write(&w, value, rows->output + rows->used, MU_LOCAL_OUTPUT_CAP - rows->used);
        mu_json_writer_close(&w);
        if (!ok) return 0;
        rows->used += strlen(rows->output + rows->used);
    } else {
        memcpy(rows->output + rows->used, "null", 4); rows->used += 4;
    }
    rows->output[rows->used++] = '}';
    return 1;
}

int mu_discovery_execute(mu_environment_t *env, mu_local_operation_t op, const mu_request_t *request, const mu_cancel_t *cancel,
                         char output[MU_LOCAL_OUTPUT_CAP], mu_tool_output_t *out)
{
    static const char header[] = "{\"matches\":[";
    rows_t rows = {output, sizeof(header) - 1, 0};
    mu_scan_query_t query = {0};
    mu_scan_result_t result;
    const char *error = "invalid discovery arguments";
    if (parse(op, &request->data.action.action, &query)) {
        memcpy(output, header, rows.used);
        error = mu_workspace_scan(env, &query, cancel, append, &rows, &result);
        if (result.directory_close) error = "{\"error\":\"directory close failed\",\"cleanup_error\":\"directory_close\"}";
        else if (result.file_close) error = "{\"error\":\"file close failed\",\"cleanup_error\":\"file_close\"}";
        if (!error && !finish(&rows, &result)) error = "cannot encode scan result";
    }
    *out = (mu_tool_output_t){request->id, error ? MU_ACTION_ERROR : MU_ACTION_OK,
        {(const unsigned char *)(error ? error : output), error ? strlen(error) : rows.used}};
    return 0;
}
