#define _GNU_SOURCE
#define _POSIX_C_SOURCE 200809L
#define _FILE_OFFSET_BITS 64
#include "shared/mutation.h"
#include "local_internal.h"
#include "versions.h"
#include "shared/json.h"
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include "workspace/target.h"
#include <unistd.h>

#define PATH_CAP 1024u
#define ARG_CAP 8192u
#define WRITE_POOL 131072u

typedef struct {
    size_t request, model, action;
    unsigned char *arguments;
    size_t argument_size;
    mu_workspace_id_t directory;
    struct stat file;
    char *bytes; /* NULL denotes absence, distinct from an empty file. */
    int approved;
} review_t;

typedef enum { OBSERVED_ABSENT, OBSERVED_RANGE, REVIEWED, REPLACED, NEEDS_READ } source_t;
typedef struct version {
    struct version *next;
    char path[PATH_CAP];
    source_t source;
    size_t model, length;
    struct stat file;
    /* The contiguous span inspected at one file identity. A review pins
     * the whole original but is never a model read. For a replacement
     * keep the proposed image as well: a short read must not let a
     * different, unseen suffix pass the guard. */
    uint64_t first, end;
    char bytes[];
} version_t;

struct mu_files {
    mu_env_t *env;
    int track_versions, versions_recycled, native;
    const char *only_output; /* Borrow the selected candidate name through close. */
    review_t review;
    version_t *versions, *candidate;
    size_t version_bytes;
    char output[MU_LOCAL_OUTPUT_CAP];
};
typedef struct mu_files reader_t;
typedef struct { char path[PATH_CAP]; uint64_t offset; size_t length; } range_t;
static int parse(const mu_action_t *action, range_t *range)
{
    mu_json_t json = {0};
    yyjson_val *root, *offset, *length;
    const char *path;
    int ok = 0;
    if (!mu_json_read(&json, action->arguments.data, action->arguments.size, ARG_CAP)) goto done;
    root = yyjson_doc_get_root(json.doc);
    path = mu_json_string(yyjson_obj_get(root, "path"));
    offset = yyjson_obj_get(root, "offset"); length = yyjson_obj_get(root, "length");
    if (!mu_json_object(root) || yyjson_obj_size(root) != 3 || path == NULL || strlen(path) >= PATH_CAP ||
        !mu_local_path(path) || !yyjson_is_uint(offset) || !yyjson_is_uint(length) ||
        yyjson_get_uint(offset) > INT64_MAX || yyjson_get_uint(length) == 0 ||
        yyjson_get_uint(length) > MU_READ_RANGE_CAP) goto done;
    strcpy(range->path, path);
    range->offset = yyjson_get_uint(offset);
    range->length = (size_t)yyjson_get_uint(length);
    ok = 1;
done:
    mu_json_close(&json);
    return ok;
}
mu_files_t *mu_files_create(void) { return calloc(1, sizeof(mu_files_t)); }
static int stopped(const mu_cancel_t *cancel)
{
    return cancel->requested != NULL && cancel->requested(cancel->context);
}
typedef struct {
    const char *code, *message;
} read_failure_t;

static version_t **version_slot(mu_files_t *files, const char *path)
{
    version_t **slot = &files->versions;
    while (*slot && strcmp((*slot)->path, path)) slot = &(*slot)->next;
    return slot;
}

/* A partial read authorizes no extra I/O. Keep only its actual range and
 * descriptor metadata. For our own confirmed replacements we already have
 * every resulting byte, without another racy lookup after rename. */
static int stage_version(mu_files_t *files, const char *path, size_t model, source_t source,
    const struct stat *file, uint64_t offset, const void *bytes, size_t length)
{
    version_t *v;
    if (!files->track_versions) return 1;
    if (files->candidate || length > MU_LOCAL_FILE_CAP || sizeof(*v) + length > MU_LOCAL_VERSION_CAP)
        return 0;
    v = malloc(sizeof(*v) + length);
    if (!v) return 0;
    strcpy(v->path, path);
    v->source = source;
    v->model = model;
    if (file) v->file = *file;
    v->first = offset;
    v->end = offset + (source == OBSERVED_RANGE || source == REVIEWED ? length : 0);
    v->length = length;
    if (length && bytes) memcpy(v->bytes, bytes, length);
    files->candidate = v;
    return 1;
}

/* A read can establish a first observation, confirm an existing basis,
 * or supply part of a new one. After drift only a full, consistent span
 * can replace the old basis. This is private accounting; never read ahead
 * on disk to fill a gap in the model's actual observations. */
static int stage_read(mu_files_t *files, const range_t *range, size_t model,
    const struct stat *file, const unsigned char *bytes, size_t length)
{
    const version_t *old;
    const char *prior = NULL;
    uint64_t size = (uint64_t)file->st_size;
    uint64_t first = range->offset, end = first + length;
    uint64_t start = first, stop = end;
    int same, join = 0;
    if (!files->track_versions) return 1;
    if (end > size) return 0;
    old = *version_slot(files, range->path);
    if ((!first && end == size) || (!old && !files->versions_recycled))
        return stage_version(files, range->path, model, OBSERVED_RANGE, file, first, bytes, length);

    same = old && (old->source == OBSERVED_RANGE || old->source == REVIEWED || old->first < old->end)
        && mu_local_same_file(&old->file, file);
    if (same && old->first < old->end && first <= old->end && end >= old->first) {
        uint64_t from = old->first > first ? old->first : first;
        uint64_t to = old->end < end ? old->end : end;
        prior = old->bytes + (old->source == REPLACED ? (size_t)old->first : 0);
        if (to > from && memcmp(prior + (size_t)(from - old->first), bytes + (size_t)(from - first),
                                (size_t)(to - from))) {
            same = 0;
        } else if (size <= MU_LOCAL_FILE_CAP) {
            if (old->first < start) start = old->first;
            if (old->end > stop) stop = old->end;
            join = 1;
        }
    }
    if (old && old->source == REPLACED && size == old->length &&
        (!length || !memcmp(old->bytes + (size_t)first, bytes, length))) {
        /* All reread bytes still agree with the known image. Keep that
         * image until a complete fresh span supersedes it. */
        source_t source = !start && stop == size ? OBSERVED_RANGE : REPLACED;
        if (!stage_version(files, range->path, model, source, file, 0, old->bytes, old->length)) return 0;
    } else {
        source_t source = (!start && stop == size) ||
            (same && (old->source == OBSERVED_RANGE || old->source == REVIEWED)) ? OBSERVED_RANGE : NEEDS_READ;
        if (!stage_version(files, range->path, model, source, file, start, NULL, (size_t)(stop - start))) return 0;
        if (join) memcpy(files->candidate->bytes + (size_t)(old->first - start), prior,
                         (size_t)(old->end - old->first));
        if (length) memcpy(files->candidate->bytes + (size_t)(first - start), bytes, length);
    }
    files->candidate->first = start;
    files->candidate->end = stop;
    return 1;
}

static void discard_version(mu_files_t *files, version_t **slot)
{
    version_t *old = *slot;
    *slot = old->next;
    files->version_bytes -= sizeof(*old) + old->length;
    free(old);
}

static void settle_version(mu_files_t *files, int publish)
{
    version_t *v = files->candidate;
    if (!v) return;
    files->candidate = NULL;
    if (publish) {
        version_t **slot = version_slot(files, v->path);
        if (*slot) discard_version(files, slot);
        while (*slot) slot = &(*slot)->next;
        v->next = NULL;
        *slot = v;
        files->version_bytes += sizeof(*v) + v->length;
        /* Only an overwrite relies on this history. Keep reads and exact
         * edits available under pressure, but never treat a missing entry
         * as a first encounter after any eviction. */
        while (files->version_bytes > MU_LOCAL_VERSION_CAP) {
            discard_version(files, &files->versions);
            files->versions_recycled = 1;
        }
    } else free(v);
}

void mu_files_finish_read(mu_files_t *files, mu_action_status_t status)
{
    settle_version(files, status == MU_ACTION_OK ||
        (files->candidate && files->candidate->source == OBSERVED_ABSENT));
}

/* Budget the text in a JSON result, quoted as observation output and
 * again as message content. A quote costs 2 -> 4 -> 8 bytes, a newline
 * 2 -> 3 -> 5 and a long control escape 6 -> 7 -> 9. Leave room for at
 * least one scalar even with extensive guidance. The final combined
 * observation still has to fit. mu_text_prefix validates a partial scalar. */
static size_t page_limit(const unsigned char *bytes, size_t limit, size_t guidance)
{
    size_t i, room = guidance < MU_READ_RANGE_CAP - 9u ? MU_READ_RANGE_CAP - guidance : 9u;
    if (limit <= room / 9u) return limit;
    for (i = 0; i < limit; ++i) {
        size_t width;
        switch (bytes[i]) {
        case '"': case '\\':
            width = 8;
            break;
        case '\b': case '\f': case '\n': case '\r': case '\t':
            width = 5;
            break;
        default:
            width = bytes[i] < 32 ? 9u : 1u;
        }
        if (width > room) break;
        room -= width;
    }
    return i;
}

int mu_files_read(reader_t *r, const mu_request_t *request, const mu_cancel_t *cancel,
                  size_t guidance_bytes, mu_tool_output_t *out)
{
    range_t range;
    mu_file_range_t sample;
    /* The encoded result lives in a separate pool until staging is complete.
     * Borrow the idle output slot for the raw range and its lookahead. */
    unsigned char *content = (unsigned char *)r->output;
    size_t used, limit, length, encoded_size, pool_size;
    const char *cleanup = "none";
    char size_field[64] = "", digest[65];
    read_failure_t failure = {"read_arguments", "Cannot parse read_file arguments."};
    void *memory = NULL;
    yyjson_alc allocator;
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *root;
    char *encoded;
    *out = (mu_tool_output_t){ request->id, MU_ACTION_ERROR, {NULL, 0} };
    if (!parse(&request->data.action.action, &range) || range.length >= sizeof(r->output)) goto done;
    sample = mu_env_range(r->env, range.path, range.offset, cancel, content, range.length + 1);
    if (sample.cleanup_error) cleanup = sample.cleanup_error;
    switch (sample.status) {
    case MU_RANGE_OK: break;
    case MU_RANGE_INVALID: goto done;
    case MU_RANGE_MISSING:
    case MU_RANGE_OPEN:
        failure = (read_failure_t){"read_open",
            "Check the relative path. Only regular, single-link files inside the workspace are readable."};
        if (sample.status == MU_RANGE_MISSING && !stage_version(r, range.path, request->data.action.model_request_id,
            OBSERVED_ABSENT, NULL, 0, NULL, 0))
            failure = (read_failure_t){"read_resource", "Cannot retain the absent write target."};
        goto done;
    case MU_RANGE_CANCELLED:
        failure = (read_failure_t){"read_cancelled", "Read cancelled."};
        goto done;
    case MU_RANGE_DIRECTORY:
        failure = (read_failure_t){"read_directory",
            "This path is a directory. Choose a regular file. "
            "If available, use find_paths with this directory and pattern * to list entries."};
        goto done;
    case MU_RANGE_REOPEN:
#ifdef __APPLE__
        failure = (read_failure_t){"read_open", "cannot duplicate inspected file"};
#else
        failure = (read_failure_t){"read_open", "cannot reopen inspected file; /proc/self/fd is required"};
#endif
        goto done;
    case MU_RANGE_IO:
        failure = (read_failure_t){"read_io", "File read failed."};
        goto done;
    case MU_RANGE_CHANGED:
        failure = (read_failure_t){"read_changed", "File changed during read. Discard stale offsets."};
        goto done;
    case MU_RANGE_OFFSET: {
        int n = snprintf(size_field, sizeof(size_field), ",\"size_bytes\":%llu", (unsigned long long)sample.file.st_size);
        failure = (read_failure_t){"read_offset", "Use a byte offset no greater than size_bytes."};
        if (n < 0 || (size_t)n >= sizeof(size_field)) {
            size_field[0] = 0;
            failure = (read_failure_t){"read_resource", "Cannot encode the file size."};
        }
        goto done;
    }
    case MU_RANGE_CLOSE:
        failure = (read_failure_t){"read_close", "file close failed"};
        goto done;
    }
    used = sample.size;
    limit = used > range.length ? range.length : used;
    limit = page_limit(content, limit, guidance_bytes);
    length = mu_text_prefix(content, limit, (uint64_t)sample.file.st_size - range.offset);
    if (limit && !length) {
        failure = memchr(content, 0, limit) ?
            (read_failure_t){"read_nul", "Range contains NUL. For binary data use an authorized format-aware reader or report the limitation."} :
            (read_failure_t){"read_utf8", "Range is not valid UTF-8. Check both byte boundaries and the file encoding."};
        goto done;
    }
    failure = (read_failure_t){"read_resource", "Cannot allocate or encode the read result."};
    /* yyjson reserves up to six bytes per input byte. Keep space for
     * the document and worst-case path in addition to the actual range. */
    pool_size = WRITE_POOL / 2u + 6u * length;
    if (pool_size < WRITE_POOL) pool_size = WRITE_POOL;
    memory = malloc(pool_size);
    if (memory == NULL || !yyjson_alc_pool_init(&allocator, memory, pool_size) ||
        (doc = yyjson_mut_doc_new(&allocator)) == NULL || (root = yyjson_mut_obj(doc)) == NULL) goto done;
    yyjson_mut_doc_set_root(doc, root);
    if (!yyjson_mut_obj_add_str(doc, root, "path", range.path) ||
        !yyjson_mut_obj_add_uint(doc, root, "offset", range.offset) ||
        !yyjson_mut_obj_add_uint(doc, root, "bytes", length) ||
        (r->native && (mu_file_digest(content, length, digest) ||
         !yyjson_mut_obj_add_str(doc, root, "range_sha256", digest))) ||
        !yyjson_mut_obj_add_bool(doc, root, "more", used > length) ||
        !yyjson_mut_obj_add_strn(doc, root, "content", (const char *)content, length) ||
        (used > length && !yyjson_mut_obj_add_uint(doc, root, "next_offset", range.offset + length))) goto done;
    encoded = yyjson_mut_write_opts(doc, 0, &allocator, &encoded_size, NULL);
    if (!encoded || encoded_size > sizeof(r->output)) goto done;
    if (!stage_read(r, &range, request->data.action.model_request_id, &sample.file, content, length)) {
        failure = (read_failure_t){"read_resource", "Cannot retain the read version for overwrite review."};
        goto done;
    }
    memcpy(r->output, encoded, encoded_size);
    out->status = MU_ACTION_OK;
    out->output = (mu_bytes_t){ (const unsigned char *)r->output, encoded_size };
done:
    if (doc != NULL) yyjson_mut_doc_free(doc);
    free(memory);
    if (out->status == MU_ACTION_ERROR) {
        /* Keep diagnostics available even on allocation failure. Only fixed,
         * JSON-safe literals and a checked decimal size enter these fields. */
        int n = snprintf(r->output, sizeof(r->output),
            "{\"code\":\"%s\",\"error\":\"%s\",\"cleanup_error\":\"%s\"%s}",
            failure.code, failure.message, cleanup, size_field);
        if (n < 0 || (size_t)n >= sizeof(r->output)) return 1;
        out->output = (mu_bytes_t){ (const unsigned char *)r->output, (size_t)n };
    }
    return 0;
}
static void release_review(review_t *review)
{
    free(review->arguments);
    free(review->bytes);
    *review = (review_t){0};
}
void mu_files_close(mu_files_t *r)
{
    if (!r) return;
    release_review(&r->review);
    settle_version(r, 0);
    while (r->versions) discard_version(r, &r->versions);
    free(r);
}

typedef struct {
    mu_json_t json;
    const char *path, *content;
    int overwrite;
    size_t count;
    mu_text_edit_t edits[MU_LOCAL_EDITS_CAP];
} mutation_t;

static int edit_parse(yyjson_val *item, mu_text_edit_t *edit)
{
    edit->old_text = mu_json_string(yyjson_obj_get(item, "old_text"));
    edit->new_text = mu_json_string(yyjson_obj_get(item, "new_text"));
    return edit->old_text && *edit->old_text && edit->new_text;
}

static int mutation_parse(const mu_action_t *action, mu_local_operation_t operation, mutation_t *m)
{
    yyjson_val *root, *overwrite, *array, *item;
    size_t i, count;
    if (operation != MU_LOCAL_WRITE && operation != MU_LOCAL_EDIT) return 0;
    if (!mu_json_read(&m->json, action->arguments.data, action->arguments.size, MU_LOCAL_ARGUMENT_CAP)) return 0;
    root = yyjson_doc_get_root(m->json.doc);
    if (!mu_json_object(root)) return 0;
    m->path = mu_json_string(yyjson_obj_get(root, "path"));
    if (m->path == NULL || strlen(m->path) >= PATH_CAP || !mu_local_path(m->path)) return 0;
    if (operation == MU_LOCAL_WRITE) {
        m->content = mu_json_string(yyjson_obj_get(root, "content"));
        overwrite = yyjson_obj_get(root, "overwrite");
        if (yyjson_obj_size(root) != 3 || !m->content || !yyjson_is_bool(overwrite)) return 0;
        m->overwrite = yyjson_get_bool(overwrite);
        return 1;
    }
    m->overwrite = 1;
    array = yyjson_obj_get(root, "edits");
    m->count = yyjson_arr_size(array);
    if (yyjson_obj_size(root) != 2 || !m->count || m->count > MU_LOCAL_EDITS_CAP) return 0;
    yyjson_arr_foreach(array, i, count, item) {
        if (!mu_json_object(item) || yyjson_obj_size(item) != 2 || !edit_parse(item, m->edits+i)) return 0;
    }
    return 1;
}

int mu_files_validate(const mu_files_t *files, const mu_action_t *action, mu_local_operation_t operation)
{
    mutation_t m = {0};
    range_t range;
    int valid;
    if (operation == MU_LOCAL_READ) return parse(action, &range) ? 0 : 1;
    if (operation == MU_LOCAL_FIND || operation == MU_LOCAL_SEARCH) return mu_discovery_validate(operation, action);
    valid = mutation_parse(action, operation, &m) && (!files->only_output || !strcmp(m.path, files->only_output));
    mu_json_close(&m.json);
    return valid ? 0 : 1;
}

void mu_files_bind(mu_files_t *files, mu_env_t *env, int write, const char *only_output, int native)
{
    files->env = env;
    files->track_versions = write;
    files->native = native;
    files->only_output = only_output;
}

static int same_request(const review_t *review, const mu_request_t *request)
{
    const mu_action_t *a = &request->data.action.action;
    return review->arguments && review->request == request->id &&
        review->model == request->data.action.model_request_id && review->action == a->id &&
        review->argument_size == a->arguments.size &&
        !memcmp(review->arguments, a->arguments.data, a->arguments.size);
}

static int same_target(const review_t *review, const struct stat *dir, const struct stat *file, const char *bytes)
{
    if (review->directory.device != (uintmax_t)dir->st_dev || review->directory.inode != (uintmax_t)dir->st_ino)
        return 0;
    if (!file || !review->bytes) return !file && !review->bytes;
    return mu_local_same_file(&review->file, file) && !memcmp(review->bytes, bytes, (size_t)file->st_size);
}

static int version_matches(const version_t *v, const struct stat *file, const char *bytes)
{
    size_t offset = 0;
    if (!v || v->source == NEEDS_READ) return 0;
    if (v->source == OBSERVED_ABSENT) return !file;
    if (!file) return 0;
    if (v->source == OBSERVED_RANGE || v->source == REVIEWED) {
        if (!mu_local_same_file(&v->file, file) || v->first > (uint64_t)file->st_size ||
            v->length > (uint64_t)file->st_size - v->first) return 0;
        offset = (size_t)v->first;
    } else if ((uint64_t)file->st_size != v->length) return 0;
    return !v->length || !memcmp(v->bytes, bytes + offset, v->length);
}

static const char *check_version(mu_files_t *files, const char *path, size_t model,
                                 const struct stat *file, const char *bytes)
{
    static const char changed[] = "Write target changed since observation. Read the entire file before proposing an overwrite.";
    const version_t *v = *version_slot(files, path);
    if (!v) return files->versions_recycled ?
        "Earlier write evidence exceeded capacity. Read the entire file before proposing an overwrite." : NULL;
    if (model && v->model == model)
        return "An earlier action in this batch observed or changed this target. Review its result before overwriting.";
    if (v->source == NEEDS_READ)
        return "Unverified file contents. Read the entire file before proposing an overwrite.";
    return version_matches(v, file, bytes) ? NULL : changed;
}

const char *mu_files_review(mu_files_t *files, const mu_request_t *request, const mu_cancel_t *cancel)
{
    static const char changed[] = "Write target changed during approval. Read the entire file before proposing an overwrite.";
    const char *error = "Cannot inspect the write target for approval";
    const mu_action_t *action = &request->data.action.action;
    review_t *review = &files->review;
    mutation_t m = {0};
    struct stat dir, file;
    char path[PATH_CAP], *leaf, *bytes = NULL;
    int parent = -1, target = -1;
    /* A denial need not reach execute. Never borrow across callbacks, or
     * carry an abandoned proposal into a later request. */
    if (review->request != request->id) release_review(review);
    if (!mutation_parse(action, MU_LOCAL_WRITE, &m)) goto done;
    if (!m.overwrite) { error = NULL; goto done; }
    if (stopped(cancel)) { error = "Write review cancelled"; goto done; }
    parent = mu_target_parent(files->env, m.path, path, &leaf);
    if (parent == MU_FD_CLOSE_FAILED) error = "Write review directory close failed";
    if (parent < 0 || fstat(parent, &dir)) goto done;
    target = mu_local_inspect(parent, leaf);
    if (target < 0) {
        if (target == MU_FILE_CLOSE_FAILED) { error = "Write review file close failed"; goto done; }
        if (errno != ENOENT) goto done;
    } else {
        if (fstat(target, &file) || !S_ISREG(file.st_mode) || file.st_nlink != 1 || file.st_size < 0) goto done;
        error = "Write review file exceeds capacity";
        if ((uint64_t)file.st_size > MU_LOCAL_FILE_CAP) goto done;
        error = "Cannot allocate write review";
        if (!(bytes = malloc((size_t)file.st_size + 1))) goto done;
        if (mu_binary_snapshot(target, &file, cancel, bytes, &error) != MU_TEXT_OK) goto done;
    }
    if (review->arguments) {
        error = changed;
        if (review->approved || !same_request(review, request) ||
            !same_target(review, &dir, bytes ? &file : NULL, bytes)) goto done;
        review->approved = 1;
    } else {
        unsigned char *arguments;
        error = check_version(files, m.path, request->data.action.model_request_id,
                              bytes ? &file : NULL, bytes);
        if (error) goto done;
        arguments = malloc(action->arguments.size);
        error = "Cannot allocate write review";
        if (!arguments) goto done;
        memcpy(arguments, action->arguments.data, action->arguments.size);
        review->arguments = arguments;
        /* A first, blind approval is still bound to the inspected file.
         * Keep this constraint beyond rejection or a failed install. It
         * gives no new read result to the model or a subsequent edit. */
        if (!*version_slot(files, m.path)) {
            if (!stage_version(files, m.path, 0, bytes ? REVIEWED : OBSERVED_ABSENT,
                               bytes ? &file : NULL, 0, bytes, bytes ? (size_t)file.st_size : 0)) goto done;
            settle_version(files, 1);
        }
        review->argument_size = action->arguments.size;
        review->request = request->id;
        review->model = request->data.action.model_request_id;
        review->action = action->id;
        review->directory = (mu_workspace_id_t){(uintmax_t)dir.st_dev, dir.st_ino};
        if (bytes) review->file = file;
        review->bytes = bytes;
        bytes = NULL;
    }
    error = NULL;
done:
    if (target >= 0 && close(target)) error = "Write review file close failed";
    if (parent >= 0 && close(parent)) error = "Write review directory close failed";
    if (error || !m.overwrite) release_review(review);
    free(bytes);
    mu_json_close(&m.json);
    return error;
}

static int mutate(mu_files_t *files, mu_local_operation_t operation, const mu_request_t *request,
                   const mu_cancel_t *cancel, mu_tool_output_t *out, const mu_local_scope_t *scope)
{
    mu_changes_t *changes = scope->changes;
    mutation_t m = {0};
    mu_target_t target = {.parent=-1, .fd=-1, .inspected=-1};
    mu_replacement_t result;
    char *old, *next = NULL, *change = NULL;
    char feedback[96] = "", before[65], after[65];
    const char *error = "invalid_arguments";
    int exists, n;
    size_t old_size, new_size = 0, conflict = 0;
    *out = (mu_tool_output_t){request->id, MU_ACTION_ERROR, {NULL, 0}};
    if (!mutation_parse(&request->data.action.action, operation, &m)) goto done;
    if (files->only_output && strcmp(m.path, files->only_output)) goto done;
    if (operation == MU_LOCAL_WRITE && m.overwrite) {
        error = "missing_write_review";
        if (!files->review.approved || !same_request(&files->review, request)) goto done;
    }
    error = mu_target_open(files->env, &target, m.path, operation != MU_LOCAL_EDIT, m.overwrite, cancel);
    if (error) goto done;
    exists = target.exists; old = target.old; old_size = target.size;
    error = "allocation";
    next = malloc(MU_LOCAL_FILE_CAP + 1u);
    if (!next) goto done;
    if (operation == MU_LOCAL_WRITE && m.overwrite) {
        struct stat dir;
        error = "reviewed_target_changed";
        if (fstat(target.parent, &dir) || !same_target(&files->review, &dir, exists ? &target.before : NULL, old)) goto done;
    }
    if (operation == MU_LOCAL_WRITE) {
        error = "binary_or_invalid_utf8";
        if (!mu_local_text((const unsigned char *)old, old_size)) goto done;
        new_size = strlen(m.content);
        error = "file_capacity";
        if (new_size > MU_LOCAL_FILE_CAP) goto done;
        memcpy(next, m.content, new_size);
    } else {
        mu_edit_result_t edit = mu_edit_text(old, old_size, m.edits, m.count, cancel, next, MU_LOCAL_FILE_CAP + 1u);
        conflict = edit.conflict;
        error = edit.error;
        if (error) goto done;
        new_size = edit.size;
    }
    next[new_size] = 0;
    /* Bind evidence to the actual preimage and proposal before publishing.
     * The outer applied flag alone says whether this replacement took effect. */
    error = "version_hash";
    if (files->native && ((exists && mu_file_digest(old, old_size, before)) ||
                          mu_file_digest(next, new_size, after))) goto done;
    error = "result_capacity";
    change = mu_change_json(m.path, old, old_size, next, new_size,
                            files->native && exists ? before : NULL, files->native ? after : NULL,
                            scope->sampler ? MU_SAMPLE_RESERVE : 0u);
    if (change == NULL) goto done;
    if (exists && new_size == old_size && memcmp(old, next, old_size) == 0) { error = NULL; goto done; }
    {
        /* An exact edit may preserve user changes outside its match, even
         * outside the reported preview. Only carry a prior observation
         * forward if the original really matched it. A full write supplies
         * the whole replacement itself. */
        const version_t *prior = *version_slot(files, m.path);
        int known = operation == MU_LOCAL_WRITE ||
            (prior && prior->source != REVIEWED && version_matches(prior, &target.before, old));
        error = "write_version_capacity";
        if (!stage_version(files, m.path, request->data.action.model_request_id,
                           known ? REPLACED : NEEDS_READ, NULL, 0, next, known ? new_size : 0)) goto done;
    }
    error = "change_report_capacity";
    if (changes && !mu_changes_prepare(changes, m.path, exists ? old : NULL, old_size, next, new_size)) goto done;
    error = mu_target_publish(files->env, &target, next, new_size, cancel);
done:
    result = mu_target_finish(files->env, &target, error);
    settle_version(files, result.applied == 1);
    if (changes) mu_changes_finish(changes, request->id, result.applied, result.durable, result.cleanup_error != NULL);
    if (conflict) {
        n = snprintf(feedback, sizeof(feedback), ",\"edit_index\":%zu", conflict);
        if (n < 0 || (size_t)n >= sizeof(feedback)) { n = -1; goto release; }
    } else if (changes && change) {
        const char *verdict = mu_changes_feedback(changes, m.path, result.applied, result.error != NULL, cancel);
        if (verdict) {
            n = snprintf(feedback, sizeof(feedback), ",\"check_snapshot\":{\"after_request\":%zu,\"verdict\":\"%s\"}",
                         request->id, verdict);
            if (n < 0 || (size_t)n >= sizeof(feedback)) { n = -1; goto release; }
        }
    }
    n = mu_write_receipt(files->output, result, change, feedback);
release:
    release_review(&files->review);
    free(change); free(next); mu_json_close(&m.json);
    if (n < 0) return 1;
    /* Both signals originate before publication. A missing leaf never
     * reached the matcher. Neither can settle a failed cleanup. */
    if (operation == MU_LOCAL_EDIT && result.error && !result.applied && !result.pending &&
        !result.cleanup_error && scope->receipt && scope->receipt->edit_attempt == request->id) {
        if (conflict) scope->receipt->conflict_request = request->id;
        if (target.missing) scope->receipt->missing_request = request->id;
    }
    out->status = result.error == NULL ? MU_ACTION_OK : MU_ACTION_ERROR;
    out->output = (mu_bytes_t){ (const unsigned char *)files->output, (size_t)n };
    return 0;
}

int mu_files_execute(mu_files_t *files, mu_local_operation_t operation, const mu_request_t *request,
                     const mu_cancel_t *cancel, mu_tool_output_t *out, const mu_local_scope_t *scope)
{
    if (operation == MU_LOCAL_FIND || operation == MU_LOCAL_SEARCH)
        return mu_discovery_execute(files->env, operation, request, cancel, files->output, out);
    return mutate(files, operation, request, cancel, out, scope);
}
