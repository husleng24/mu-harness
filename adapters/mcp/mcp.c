#include "mcp.h"
#include "mcp_schema.h"
#include "actions/jobs.h"
#include "actions/jobs_internal.h"
#include "shared/text.h"
#include "shared/posix_output.h"
#include <inttypes.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>

#define FRAME 49152u
#define PAGES 8u
#define CURSOR 512u
#define PREFIX "io.modelcontextprotocol/"
#define META "\"_meta\":{\"" PREFIX "protocolVersion\":\"" MU_MCP_VERSION "\"," \
             "\"" PREFIX "clientInfo\":{\"name\":\"mu\",\"version\":\"1\"}," \
             "\"" PREFIX "clientCapabilities\":{}}"

typedef struct {
    char name[65], remote[65];
    char *description, *schema;
} tool_t;
struct mu_mcp {
    mu_jobs_t *jobs;
    char id[MU_JOB_HANDLE], name[25];
    char *configuration, *launch;
    uint64_t timeout, expiry, offset, sequence;
    size_t count, used;
    int ready;
    const char *fault;
    char diagnostics[8192];
    unsigned char frame[FRAME];
    tool_t tools[MU_MCP_TOOLS];
};

static const char rpc_error[] = "MCP JSON-RPC error. No retry";
static const char stale[] = "MCP list changed. Stop and explicitly start discovery again";
static const char protocol[] = "MCP protocol error or mismatched response ID. No retry";
static const char timeout[] = "MCP request timed out. Effects unknown. No retry";
static const char stopped[] = "MCP service stopped or unavailable. Inspect /mcp";
static const char cleanup[] = "MCP service cleanup not confirmed";
static const char unsupported[] = "Server does not support MCP " MU_MCP_VERSION " stdio tools";
static mu_bytes_t bytes(const char *value) { return (mu_bytes_t){(const unsigned char *)value, strlen(value)}; }
static int cancelled(const mu_cancel_t *cancel) { return cancel->requested && cancel->requested(cancel->context); }
static int word(const char *name, size_t max)
{
    static const char alphabet[] = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-";
    return name && name[0] && strlen(name) <= max && name[strspn(name, alphabet)] == 0 && !strstr(name, "__");
}
static void release_specs(mu_mcp_t *s)
{
    size_t i;
    for (i = 0; i < s->count; ++i) {
        free(s->tools[i].description);
        free(s->tools[i].schema);
    }
    s->count = 0; s->ready = 0;
}
static int configure(mu_mcp_t *s, const char *configuration)
{
    mu_json_t json = {0};
    yyjson_val *root;
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *copy;
    const char *name;
    int valid = 0, pty;
    size_t n;
    if (!configuration || !mu_json_read(&json, configuration, strlen(configuration), MU_MCP_CONFIGURATION))
        goto done;
    root = yyjson_doc_get_root(json.doc);
    name = mu_json_string(yyjson_obj_get(root, "name"));
    if (!mu_json_object(root) || !mu_json_tree(root) || yyjson_obj_size(root) != 3 ||
        !word(name, sizeof(s->name)-1) || !(s->configuration = yyjson_write_opts(json.doc,
            YYJSON_WRITE_ESCAPE_UNICODE, NULL, &n, NULL)) || n > MU_MCP_CONFIGURATION ||
        !(doc = yyjson_doc_mut_copy(json.doc, NULL))) goto done;
    strcpy(s->name, name);
    copy = yyjson_mut_doc_get_root(doc);
    if (!yyjson_mut_obj_remove_key(copy, "name") || !yyjson_mut_obj_add_bool(doc, copy, "pty", false) ||
        !(s->launch = yyjson_mut_write(doc, 0, NULL))) goto done;
    valid = !mu_process_validate_start(&(mu_action_t){.arguments=bytes(s->launch)}, &pty) && !pty;
done:
    yyjson_mut_doc_free(doc);
    mu_json_close(&json);
    return valid;
}
mu_mcp_t *mu_mcp_open(const char *workspace, const mu_workspace_id_t *id, const char *configuration,
                       uint64_t timeout_ms, const char **error)
{
    mu_mcp_t *s = calloc(1, sizeof(*s));
    *error = "Cannot allocate MCP service";
    if (!s) return NULL;
    if (!configure(s, configuration)) {
        *error = "Invalid --mcp JSON. Specify a short name, argv array and workspace-relative cwd";
        (void)mu_mcp_close(s); return NULL;
    }
    s->jobs = mu_jobs_open(workspace, id, timeout_ms);
    if (!s->jobs) { (void)mu_mcp_close(s); return NULL; }
    /* Reserve a short part of the process lifetime to send cancellation
     * before the independent process supervisor enforces its hard stop. */
    s->timeout = timeout_ms > 500 ? timeout_ms - 250 : timeout_ms / 2;
    *error = NULL;
    return s;
}

const char *mu_mcp_command(const mu_mcp_t *s) { return s->configuration; }

const char *mu_mcp_show(const mu_mcp_t *s, int command, char *buffer, size_t capacity)
{
    mu_text_t out = {buffer, 0, capacity, 0};
    if (!s) return "No MCP service configured. Use --mcp with an explicit JSON command";
    mu_text_add(&out, "MCP    %s    stdio " MU_MCP_VERSION "    %s\n", s->name,
        s->fault ? s->fault : s->ready ? "ready" : "stopped");
    if (command) mu_text_add(&out, "%s\n", s->configuration);
    mu_text_add(&out, "%s", s->diagnostics);
    if (command) mu_text_add(&out,
        "/mcp start    launch and discover after confirmation\n/mcp stop    disconnect and reap before refresh\n");
    return out.failed ? "MCP status exceeds capacity" : NULL;
}

static uint64_t until(uint64_t ms)
{
    uint64_t now = mu_posix_now_ms();
    return now >= UINT64_MAX-ms ? 0 : now+ms;
}

int mu_mcp_stop(mu_mcp_t *s)
{
    uint64_t end;
    mu_job_status_t state;
    if (!s) return 0;
    s->ready = 0;
    if (!s->id[0]) return 0;
    /* Give a cooperative stdio server a chance to observe EOF. Never
     * wait on a response after cancellation, including a late success. */
    end = until(250);
    while (mu_posix_now_ms() < end && !mu_jobs_status(s->jobs, s->id, &state) && !state.done) {
        if (!state.closed && !state.pending)
            (void)mu_jobs_input(s->jobs, s->id, (mu_bytes_t){0}, 1);
        (void)poll(NULL, 0, 5);
    }
    if (mu_jobs_stop(s->jobs, s->id) || mu_jobs_forget(s->jobs, s->id)) return 1;
    s->id[0] = 0;
    return 0;
}

int mu_mcp_close(mu_mcp_t *s)
{
    if (!s) return 0;
    if (mu_mcp_stop(s) || mu_jobs_close(s->jobs)) return 1;
    release_specs(s);
    free(s->configuration);
    free(s->launch);
    free(s);
    return 0;
}

int mu_mcp_record(mu_mcp_t *s, mu_receipt_t *r)
{
    mu_job_status_t status;
    if (!s || !r) return 0;
    r->service_live = 0;
    if (*s->id) {
        if (mu_jobs_status(s->jobs, s->id, &status)) return 1;
        r->service_live = !status.done || status.cleanup;
        if (status.done) { s->ready = 0; if (!s->fault) s->fault = stopped; }
    }
    (void)snprintf(r->service, sizeof(r->service), "MCP %s %s%s\n", s->name,
        r->service_live ? "running" : "stopped", s->fault ? " (inspect service)" : "");
    return 0;
}

/* Frames are parsed only after a complete line. A gap in the shared
 * collector's byte ring invalidates the transport instead of resyncing
 * to a response whose origin cannot be established. */
static const char *receive(mu_mcp_t *s, mu_json_t *json, int *message)
{
    mu_job_status_t state;
    unsigned char *lf;
    uint64_t first;
    size_t n;
    const char *error;
    *message = 0;
    lf = memchr(s->frame, '\n', s->used);
    if (!lf) {
        error = mu_jobs_read(s->jobs, s->id, 0, s->offset, s->frame + s->used, FRAME - s->used,
                             &first, &n, &state);
        if (error || first != s->offset || state.incomplete) return "MCP transport failed or output overwritten";
        s->offset += n;
        s->used += n;
        lf = memchr(s->frame, '\n', s->used);
        if (!lf) {
            if (s->used == FRAME) return "MCP frame exceeds 48 KiB. Nothing truncated or retried";
            if (state.done) return state.timeout ? timeout : stopped;
            return NULL;
        }
    }
    n = (size_t)(lf - s->frame);
    if (!mu_json_read(json, s->frame, n, FRAME) || !mu_json_object(yyjson_doc_get_root(json->doc)) ||
        !mu_json_tree(yyjson_doc_get_root(json->doc))) return protocol;
    s->used -= n+1;
    memmove(s->frame, lf+1, s->used);
    *message = 1;
    return NULL;
}

static const char *notification(mu_mcp_t *s, yyjson_val *root)
{
    const char *method = mu_json_string(yyjson_obj_get(root, "method"));
    if (!yyjson_equals_str(yyjson_obj_get(root, "jsonrpc"), "2.0") || !method ||
        strncmp(method, "notifications/", 14) || yyjson_obj_get(root, "id") ||
        yyjson_obj_get(root, "result") || yyjson_obj_get(root, "error")) return protocol;
    if (!strcmp(method, "notifications/tools/list_changed")) {
        s->ready = 0;
        s->fault = stale;
    }
    return NULL;
}
const char *mu_mcp_guard(mu_mcp_t *s)
{
    size_t i;
    if (!s || !s->ready) return s && s->fault ? s->fault : stopped;
    for (i = 0; i < 32; ++i) {
        mu_json_t json = {0};
        int message;
        const char *error = receive(s, &json, &message);
        if (!error && message) error = notification(s, yyjson_doc_get_root(json.doc));
        mu_json_close(&json);
        if (error) { s->ready = 0; s->fault = error; }
        if (!s->ready || !message) return s->fault;
    }
    s->ready = 0;
    return s->fault = "MCP notification capacity exceeded";
}

static int send_line(mu_mcp_t *s, const char *line, size_t n)
{
    return n <= MU_JOB_INPUT && !mu_jobs_input(s->jobs, s->id, (mu_bytes_t){(const unsigned char *)line,n}, 0);
}

static void notify_cancel(mu_mcp_t *s)
{
    char line[512];
    uint64_t deadline = until(100);
    int n = snprintf(line, sizeof(line), "{\"jsonrpc\":\"2.0\",\"method\":\"notifications/cancelled\","
        "\"params\":{\"requestId\":%" PRIu64 ",\"reason\":\"Request stopped\"}}\n", s->sequence);
    if (n <= 0 || (size_t)n >= sizeof(line)) return;
    while (mu_posix_now_ms() < deadline) {
        mu_job_status_t state;
        if (mu_jobs_status(s->jobs, s->id, &state) || state.done || state.closed) break;
        if (!state.pending) { (void)send_line(s, line, (size_t)n); return; }
        (void)poll(NULL, 0, 5);
    }
}

/* params is generated from validated application values. An RPC is sent
 * exactly once. Errors are terminal for this stream except an ordinary
 * server error with the matching ID, which remains an action observation. */
static const char *rpc(mu_mcp_t *s, const char *method, const char *params, const mu_cancel_t *cancel,
                       mu_json_t *reply, yyjson_val **result)
{
    char *line;
    uint64_t end = until(10000);
    size_t bytes_needed = strlen(params)+512;
    int n, pending = 0, messages = 0;
    const char *error;
    *result = NULL;
    if (cancelled(cancel)) return "MCP cancelled before dispatch";
    if (s->expiry < end) end = s->expiry;
    if (mu_posix_now_ms() >= end) {
        s->fault = timeout;
        return mu_mcp_stop(s) ? cleanup : timeout;
    }
    if (!end || s->sequence == UINT64_MAX || bytes_needed > MU_JOB_INPUT ||
        !(line = malloc(bytes_needed))) return "Cannot reserve MCP request";
    n = snprintf(line, bytes_needed, "{\"jsonrpc\":\"2.0\",\"id\":%" PRIu64 ",\"method\":\"%s\","
        "\"params\":{" META "%s}}\n", ++s->sequence, method, params);
    pending = n > 0 && (size_t)n < bytes_needed && send_line(s, line, (size_t)n);
    free(line);
    if (!pending) return "MCP request not queued";
    for (;;) {
        yyjson_val *root, *id, *type, *fault;
        int message;
        if (cancelled(cancel) || mu_posix_now_ms() >= end) {
            error = cancelled(cancel) ? "MCP cancelled. Effects unknown" : timeout;
            notify_cancel(s);
            break;
        }
        error = receive(s, reply, &message);
        if (error) break;
        if (!message) { (void)poll(NULL, 0, 5); continue; }
        root = yyjson_doc_get_root(reply->doc);
        if (yyjson_obj_get(root, "method")) {
            error = notification(s, root);
            if (++messages > 32) error = "MCP notification capacity exceeded";
            if (error) break;
            mu_json_close(reply);
            continue;
        }
        error = protocol;
        id = yyjson_obj_get(root, "id");
        if (!yyjson_equals_str(yyjson_obj_get(root, "jsonrpc"), "2.0") || !yyjson_is_uint(id) ||
            yyjson_get_uint(id) != s->sequence) break;
        fault = yyjson_obj_get(root, "error");
        if (fault) {
            yyjson_val *code = yyjson_obj_get(fault, "code");
            if (yyjson_obj_get(root, "result") || !yyjson_is_int(code) ||
                !mu_json_string(yyjson_obj_get(fault, "message"))) break;
            return yyjson_get_sint(code) == -32022 ? unsupported : rpc_error;
        }
        *result = yyjson_obj_get(root, "result");
        if (!mu_json_object(*result)) break;
        type = yyjson_obj_get(*result, "resultType");
        if (type && !yyjson_equals_str(type, "complete")) {
            error = "Unsupported MCP result type"; break;
        }
        return NULL;
    }
    s->ready = 0;
    s->fault = error;
    return mu_mcp_stop(s) ? cleanup : error;
}

static const tool_t *lookup(const mu_mcp_t *s, mu_bytes_t name)
{
    size_t i;
    if (!s || !name.data || !name.size) return NULL;
    for (i=0; i<s->count; ++i)
        if (name.size == strlen(s->tools[i].name) && !memcmp(s->tools[i].name, name.data, name.size))
            return &s->tools[i];
    return NULL;
}
int mu_mcp_has(const mu_mcp_t *s, mu_bytes_t name) { return lookup(s, name) != NULL; }
size_t mu_mcp_specs(const mu_mcp_t *s, mu_tool_spec_t *out)
{
    size_t i;
    if (!s || !s->ready) return 0;
    for (i=0; i<s->count; ++i) {
        const tool_t *t = &s->tools[i];
        out[i] = (mu_tool_spec_t){bytes(t->name),bytes(t->description),bytes(t->schema)};
    }
    return i;
}
static const char *offer(mu_mcp_t *s, yyjson_val *item, mu_text_t *report, size_t *declared)
{
    const char *name = mu_json_string(yyjson_obj_get(item, "name"));
    const char *description = mu_json_string(yyjson_obj_get(item, "description"));
    yyjson_val *schema = yyjson_obj_get(item, "inputSchema");
    tool_t next = {0};
    size_t size;
    int n;
    if (!word(name, 64)) {
        mu_text_add(report, "Excluded tool with unsupported name\n");
        return NULL;
    }
    n = snprintf(next.name, sizeof(next.name), "mcp__%s__%s", s->name, name);
    if (n < 0 || (size_t)n >= sizeof(next.name)) {
        mu_text_add(report, "Excluded %s    namespace exceeds 64 bytes\n", name);
        return NULL;
    }
    if (!mu_mcp_schema(schema, NULL) || yyjson_obj_get(item, "outputSchema")) {
        mu_text_add(report, "Excluded %s    unsupported strict input or output schema\n", name);
        return NULL;
    }
    if (s->count == MU_MCP_TOOLS) return "MCP catalog exceeds tool capacity";
    if (!description || !*description) description = "Local MCP tool. Explicit approval required.";
    if (strlen(description) > 2048) {
        mu_text_add(report, "Excluded %s    description exceeds 2048 bytes\n", name);
        return NULL;
    }
    next.schema = yyjson_val_write(schema, 0, &size);
    if (!next.schema) return "Cannot encode MCP schema";
    size += strlen(description) + (size_t)n;
    if (size > MU_LOCAL_OUTPUT_CAP - *declared) {
        free(next.schema);
        return "MCP declarations exceed 32 KiB";
    }
    *declared += size;
    next.description = malloc(strlen(description)+1);
    if (!next.description) { free(next.schema); return "Cannot copy MCP tool"; }
    strcpy(next.remote, name);
    strcpy(next.description, description);
    s->tools[s->count++] = next;
    mu_text_add(report, "Tool    %s\n", next.name);
    return NULL;
}

static const char *discover(mu_mcp_t *s, const mu_cancel_t *cancel)
{
    mu_text_t report = {s->diagnostics, 0, sizeof(s->diagnostics), 0};
    mu_json_t json = {0};
    yyjson_val *result, *versions, *value;
    char params[CURSOR*6+32] = "", cursors[PAGES][CURSOR+1];
    size_t i, count, page, declared = 0, scanned = 0;
    int version = 0;
    char names[64][65];
    const char *error = rpc(s, "server/discover", "", cancel, &json, &result);
    if (error) goto done;
    versions = yyjson_obj_get(result, "supportedVersions");
    yyjson_arr_foreach(versions, i, count, value) if (yyjson_equals_str(value, MU_MCP_VERSION)) version = 1;
    if (!version || !mu_json_object(yyjson_obj_get(yyjson_obj_get(result,"capabilities"), "tools"))) {
        error = unsupported;
        goto done;
    }
    for (page=0; page<PAGES; ++page) {
        yyjson_val *items, *next;
        const char *cursor;
        char *quoted;
        int n;
        mu_json_close(&json);
        error = rpc(s, "tools/list", params, cancel, &json, &result);
        if (error) goto done;
        items = yyjson_obj_get(result, "tools");
        if (!yyjson_is_arr(items)) { error = protocol; goto done; }
        yyjson_arr_foreach(items, i, count, value) {
            const char *name = mu_json_string(yyjson_obj_get(value, "name"));
            size_t j;
            if (scanned == 64) { error = "MCP discovery exceeds 64 entries"; goto done; }
            if (word(name, 64)) {
                for (j = 0; j < scanned; ++j) {
                    if (!strcmp(name, names[j])) { error = "Duplicate MCP tool name"; goto done; }
                }
                strcpy(names[scanned], name);
            } else names[scanned][0] = 0;
            ++scanned;
            error = offer(s, value, &report, &declared);
            if (report.failed) error = "MCP discovery diagnostics exceed capacity";
            if (error) goto done;
        }
        next = yyjson_obj_get(result, "nextCursor");
        if (!next) {
            if (!s->count) error = "No representable MCP tools. Inspect discovery diagnostics";
            if (s->fault) error = s->fault;
            goto done;
        }
        cursor = mu_json_string(next);
        if (!cursor || !*cursor || strlen(cursor) > CURSOR) { error = "Invalid MCP list cursor"; goto done; }
        for (i=0; i<page; ++i)
            if (!strcmp(cursors[i], cursor)) { error = "Repeated MCP list cursor"; goto done; }
        strcpy(cursors[page], cursor);
        quoted = yyjson_val_write(next, 0, NULL);
        if (!quoted) { error = "Cannot encode MCP cursor"; goto done; }
        n = snprintf(params, sizeof(params), ",\"cursor\":%s", quoted);
        free(quoted);
        if (n <= 0 || (size_t)n >= sizeof(params)) { error = "MCP list cursor exceeds capacity"; goto done; }
    }
    error = "MCP discovery exceeds eight pages";
done:
    mu_json_close(&json);
    return error;
}

const char *mu_mcp_start(mu_mcp_t *s, const mu_cancel_t *cancel)
{
    const char *error;
    if (!s || !cancel) return stopped;
    if (*s->id) return "Stop the current MCP process before starting another";
    release_specs(s);
    s->used = 0; s->offset = 0; s->fault = NULL;
    *s->diagnostics = 0;
    s->expiry = until(s->timeout);
    error = mu_jobs_start(s->jobs, bytes(s->launch), cancel, s->id);
    if (!error) error = discover(s, cancel);
    if (error) {
        s->fault = error;
        return mu_mcp_stop(s) ? cleanup : error;
    }
    s->ready = 1;
    return NULL;
}

int mu_mcp_validate(const mu_mcp_t *s, const mu_action_t *action)
{
    const tool_t *tool = lookup(s, action->name);
    mu_json_t schema = {0}, args = {0};
    int valid = tool && mu_json_read(&schema, tool->schema, strlen(tool->schema), MU_LOCAL_OUTPUT_CAP) &&
        mu_json_read(&args, action->arguments.data, action->arguments.size, MU_LOCAL_OUTPUT_CAP) &&
        mu_mcp_schema(yyjson_doc_get_root(schema.doc), yyjson_doc_get_root(args.doc));
    mu_json_close(&schema);
    mu_json_close(&args);
    return !valid;
}

static const char *observation(yyjson_val *result, char *buffer, mu_tool_output_t *out)
{
    yyjson_val *items = yyjson_obj_get(result, "content"), *item;
    yyjson_val *failed = yyjson_obj_get(result, "isError"), *structured = yyjson_obj_get(result,"structuredContent");
    yyjson_mut_doc *doc;
    yyjson_mut_val *body, *content;
    char *encoded;
    size_t i, n;
    if ((failed && !yyjson_is_bool(failed)) || !yyjson_is_arr(items) || (structured && !yyjson_is_obj(structured)))
        return protocol;
    yyjson_arr_foreach(items, i, n, item) {
        if (!yyjson_equals_str(yyjson_obj_get(item, "type"), "text") || !mu_json_string(yyjson_obj_get(item,"text")))
            return "MCP response contains unsupported non-text content. Effects unknown";
    }
    /* Transport metadata may be private to the caller. Only the declared
     * tool content and structured result may reach the model. */
    doc = yyjson_mut_doc_new(NULL);
    if (!doc) return "Cannot allocate tool observation";
    body = yyjson_mut_obj(doc);
    if (!body || !yyjson_mut_obj_add_bool(doc, body, "isError", yyjson_is_true(failed)) ||
        !(content = yyjson_mut_obj_add_arr(doc, body, "content")) ||
        (structured && !yyjson_mut_obj_add_val(doc, body, "structuredContent", yyjson_val_mut_copy(doc, structured)))) {
        yyjson_mut_doc_free(doc); return "Cannot copy MCP tool output";
    }
    yyjson_arr_foreach(items, i, n, item) {
        yyjson_mut_val *entry = yyjson_mut_arr_add_obj(doc, content);
        if (!entry || !yyjson_mut_obj_add_str(doc, entry, "type", "text") ||
            !yyjson_mut_obj_add_str(doc, entry, "text", yyjson_get_str(yyjson_obj_get(item, "text")))) {
            yyjson_mut_doc_free(doc); return "Cannot copy MCP text";
        }
    }
    encoded = yyjson_mut_val_write(body, 0, &n);
    yyjson_mut_doc_free(doc);
    if (!encoded || n > MU_LOCAL_OUTPUT_CAP) {
        free(encoded); return "MCP tool output exceeds 32 KiB or cannot be encoded. Output withheld, effects unknown";
    }
    memcpy(buffer, encoded, n);
    free(encoded);
    out->output = (mu_bytes_t){(const unsigned char *)buffer, n};
    out->status = yyjson_is_true(failed) ? MU_ACTION_ERROR : MU_ACTION_OK;
    return NULL;
}

void mu_mcp_call(mu_mcp_t *s, const mu_request_t *request, const mu_cancel_t *cancel,
                 char *buffer, mu_tool_output_t *out)
{
    const mu_action_t *a = &request->data.action.action;
    const tool_t *tool = lookup(s, a->name);
    const char *error = "Invalid MCP arguments or tool";
    mu_json_t json = {0};
    yyjson_val *result;
    char *params;
    int length;
    size_t i, used;
    *out = (mu_tool_output_t){.request_id=request->id, .status=MU_ACTION_ERROR};
    if (!tool || mu_mcp_validate(s, a)) goto done;
    error = mu_mcp_guard(s);
    if (error) goto done;
    error = "Cannot allocate MCP arguments";
    params = malloc(a->arguments.size + 128);
    if (!params) goto done;
    length = snprintf(params, 128, ",\"name\":\"%s\",\"arguments\":", tool->remote);
    if (length <= 0 || length >= 128) { free(params); goto done; }
    used = (size_t)length;
    /* After strict JSON validation, literal CR and LF can occur only
     * between tokens. Preserve number spellings and escaped string data. */
    for (i=0; i<a->arguments.size; ++i) {
        unsigned char c = a->arguments.data[i];
        if (c != '\r' && c != '\n') params[used++] = (char)c;
    }
    params[used] = 0;
    error = rpc(s, "tools/call", params, cancel, &json, &result);
    free(params);
    if (!error) error = observation(result, buffer, out);
    else if (json.doc && error == rpc_error) {
        yyjson_val *fault = yyjson_obj_get(yyjson_doc_get_root(json.doc), "error");
        mu_text_t diagnostic = {buffer, 0, MU_LOCAL_OUTPUT_CAP, 0};
        mu_text_add(&diagnostic, "MCP JSON-RPC error %" PRId64 " (no retry): ", yyjson_get_sint(yyjson_obj_get(fault, "code")));
        mu_text_quote(&diagnostic, yyjson_get_str(yyjson_obj_get(fault, "message")));
        if (!diagnostic.failed) error = buffer;
    }
done:
    if (error) out->output = bytes(error);
    mu_json_close(&json);
}
