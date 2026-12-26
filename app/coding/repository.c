#define _POSIX_C_SOURCE 200809L
#include "repository.h"
#include "workspace/operations.h"
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

enum { FILES = 64, DEFAULT_BYTES = 65536, MAX_BYTES = 524288, DEPTH = 12, NAME = 256 };

typedef struct {
    char *bytes;
    const char **text;
} version_t;

typedef struct {
    char path[MU_WORKSPACE_PATH_CAP];
    mu_workspace_id_t id;
} root_t;

struct mu_repository {
    const mu_repository_config_t *config;
    root_t work, frozen;
    mu_runtime_t *candidate, *verifier;
    mu_environment_t *active;
    int admitted, sealed, reviewed;
    size_t version_bytes, count, operation_count;
    const char **paths, **visible;
    mu_repository_path_t *operations;
    version_t base, checked;
    char patch[MU_LOCAL_FILE_CAP + 1];
    char snapshots[];
};

static int valid_name(const char *path)
{
    const char *p = path;
    size_t depth = 0;
    if (!path || strlen(path) >= NAME || !mu_local_path(path)) return 0;
    while (*p) {
        if (*p == '.' || *p == '-' || ++depth > DEPTH) return 0;
        p += strspn(p, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-");
        if (*p && *p++ != '/') return 0;
    }
    return 1;
}

static int same(mu_workspace_id_t a, mu_workspace_id_t b)
{
    return a.device == b.device && a.inode == b.inode;
}

/* Roots are canonical component paths (enforced by mu_workspace_root).
 * The trusted deployment must also exclude bind aliases and private mounts. */
static int nested(const char *a, const char *b)
{
    size_t n = strlen(a);
    return !strncmp(a, b, n) && (!b[n] || b[n] == '/');
}

static int child(root_t *root, const char *slot, const char *name)
{
    int fd, n = snprintf(root->path, sizeof(root->path), "%s/%s", slot, name);
    if (n <= 0 || (size_t)n >= sizeof(root->path)) return 0;
    fd = mu_workspace_root(root->path, NULL, &root->id);
    return fd >= 0 && !close(fd);
}

/* Validate the complete set before looking at the filesystem. In particular,
 * an absent target cannot alias an input, even one slated for removal. */
static size_t path_count(const mu_repository_config_t *c)
{
    size_t i, j, count = c->count;
    if (c->transition_count > FILES || (c->transition_count && !c->transitions)) return 0;
    for (i = 0; i < c->count; ++i) {
        const char *name = c->files[i].path;
        if (!valid_name(name)) return 0;
        for (j = 0; j < i; ++j) {
            const char *other = c->files[j].path;
            if (c->transition_count ? mu_workspace_conflict(name, other) : !strcmp(name, other)) return 0;
        }
    }
    for (i = 0; i < c->transition_count; ++i) {
        const char *src = c->transitions[i].before, *dst = c->transitions[i].after;
        if (!src && !dst) return 0;
        if (src) {
            for (j = 0; j < c->count && strcmp(src, c->files[j].path); ++j) {}
            if (j == c->count) return 0;
        }
        if (dst) {
            if (!valid_name(dst) || count == FILES) return 0;
            ++count;
            for (j = 0; j < c->count; ++j)
                if (mu_workspace_conflict(dst, c->files[j].path)) return 0;
        }
        for (j = 0; j < i; ++j) {
            const mu_repository_path_t *prior = &c->transitions[j];
            if ((src && prior->before && !strcmp(src, prior->before)) ||
                (dst && prior->after && mu_workspace_conflict(dst, prior->after))) return 0;
        }
    }
    return count;
}

static int contents(const root_t *root, mu_repository_t *r, const version_t *v)
{
    size_t i, count = 0;
    if (!v) return mu_workspace_exact(root->path, &root->id, NULL, 0);
    for (i = 0; i < r->count; ++i)
        if (v->text[i]) r->visible[count++] = r->paths[i];
    return mu_workspace_exact(root->path, &root->id, r->visible, count);
}

static size_t read_capacity(size_t remaining)
{
    return (remaining < MU_LOCAL_FILE_CAP ? remaining : MU_LOCAL_FILE_CAP) + 1;
}

/* NULL denotes absence. Empty files still have a distinct terminator in
 * the version buffer. Rechecks reuse one scratch buffer across all paths. */
static int sample(const mu_repository_t *r, const char *root, const mu_workspace_id_t *id, version_t *v,
                  char *scratch, const mu_cancel_t *cancel)
{
    size_t i, remaining = r->version_bytes;
    char *text = scratch ? scratch : v->bytes;
    for (i = 0; i < r->count; ++i) {
        size_t n;
        const char *why;
        mu_workspace_result_t status;
        if (v == &r->base && i >= r->config->count) {
            if (!mu_workspace_vacant(root, id, r->paths[i], cancel)) return 0;
            continue;
        }
        status = mu_workspace_read_text(root, id, r->paths[i], cancel, text, read_capacity(remaining),
                                        &n, NULL, &why);
        if (status == MU_WORKSPACE_MISSING && v != &r->base) {
            if (scratch && v->text[i]) return 0;
            continue;
        }
        if (status != MU_WORKSPACE_OK) return 0;
        remaining -= n;
        if (scratch) {
            if (!v->text[i] || strcmp(text, v->text[i])) return 0;
        } else {
            v->text[i] = text;
            text += n + 1;
        }
    }
    return 1;
}

static int release(mu_repository_t *r)
{
    if (mu_environment_close(r->active)) return 1;
    r->active = NULL;
    return 0;
}

static int populate(mu_repository_t *r, const root_t *root, const version_t *v, const mu_cancel_t *cancel)
{
    size_t i;
    r->active =
        mu_environment_open(&(mu_environment_config_t){.workspace = root->path, .identity = &root->id, .write = 1});
    if (!r->active) return 0;
    for (i = 0; i < r->count; ++i) {
        const char *path = r->paths[i];
        mu_replacement_t result;
        if (!v->text[i]) continue;
        if (!mu_workspace_parents(r->active, path)) return 0;
        result = mu_environment_replace(r->active, path, NULL, v->text[i], cancel);
        if (result.error || result.cleanup_error || !result.durable || result.applied != 1) return 0;
    }
    return !release(r) && contents(root, r, v);
}

static int absent(const mu_repository_config_t *c, const mu_cancel_t *cancel)
{
    char byte;
    size_t n;
    const char *why;
    return mu_workspace_read_bytes(c->destination, &c->destination_id, c->patch, cancel, &byte, 1, &n, NULL,
                                   &why) == MU_WORKSPACE_MISSING;
}

const char *mu_repository_open(const mu_repository_config_t *c, const mu_cancel_t *cancel, mu_repository_t **owner)
{
    mu_repository_t *r;
    root_t scratch, check;
    size_t i, count, limit, stride;
    const char *error;
    *owner = NULL;
    if (!c || !cancel || !c->slot || !c->source || !c->destination || !c->files || !c->count || c->count > FILES ||
        nested(c->source, c->destination) || nested(c->destination, c->source) || nested(c->source, c->slot) ||
        nested(c->destination, c->slot) || !valid_name(c->patch) || strchr(c->patch, '/') ||
        same(c->source_id, c->destination_id) || c->version_bytes > MAX_BYTES)
        return "Invalid repository selection";
    count = path_count(c);
    if (!count) return "Invalid repository input or path change";
    /* Each version needs a terminator per file, even when the last file is
     * empty and the preceding files consumed the entire byte allowance. */
    limit = c->version_bytes ? c->version_bytes : DEFAULT_BYTES;
    if (limit > SIZE_MAX - count) return "Invalid repository capacity";
    stride = limit + count;
    if (stride > (SIZE_MAX - sizeof(*r)) / 2 || count > SIZE_MAX / (4 * sizeof(*r->paths)))
        return "Invalid repository capacity";
    r = calloc(1, sizeof(*r) + 2 * stride);
    if (!r) return "Cannot reserve repository snapshots";
    *owner = r;
    r->config = c;
    r->version_bytes = limit;
    r->paths = calloc(4 * count, sizeof(*r->paths));
    r->operations = calloc(count, sizeof(*r->operations));
    if (!r->paths || !r->operations) return "Cannot reserve repository manifest";
    r->visible = r->paths + count;
    r->base.text = r->visible + count;
    r->checked.text = r->base.text + count;
    for (i = 0; i < c->count; ++i) r->paths[r->count++] = c->files[i].path;
    for (i = 0; i < c->transition_count; ++i)
        if (c->transitions[i].after) r->paths[r->count++] = c->transitions[i].after;
    r->base.bytes = r->snapshots;
    r->checked.bytes = r->snapshots + stride;
    if (!child(&r->work, c->slot, "workspace") || !child(&r->frozen, c->slot, "frozen") ||
        !child(&scratch, c->slot, "scratch") || !child(&check, c->slot, "check") ||
        r->work.id.device == c->source_id.device || r->work.id.device == c->destination_id.device ||
        r->work.id.device != r->frozen.id.device || same(r->work.id, r->frozen.id) || same(scratch.id, check.id) ||
        same(r->work.id, check.id) || same(r->frozen.id, scratch.id))
        return "Require a separate repository slot";
    r->candidate = mu_runtime_open(r->work.path, scratch.path, c->group, 0, &error);
    if (!r->candidate) return error;
    r->verifier = mu_runtime_open(r->frozen.path, check.path, c->group, 1, &error);
    if (!r->verifier) return error;
    if (!contents(&r->work, NULL, NULL) || !contents(&r->frozen, NULL, NULL) || !contents(&scratch, NULL, NULL) ||
        !contents(&check, NULL, NULL))
        return "Require fresh repository directories";
    if (!absent(c, cancel)) return "Patch target exists or is inaccessible";
    if (!sample(r, c->source, &c->source_id, &r->base, NULL, cancel) || !populate(r, &r->work, &r->base, cancel))
        return "Cannot capture repository inputs";
    r->admitted = 1;
    return NULL;
}

mu_runtime_t *mu_repository_candidate(mu_repository_t *r, const char **workspace, const mu_workspace_id_t **id)
{
    if (!r || !r->admitted || r->sealed) return NULL;
    *workspace = r->work.path;
    *id = &r->work.id;
    return r->candidate;
}

/* Whole-file hunks make every removed byte part of the reviewed preimage.
 * No external diff configuration, attributes, filters or Git index. */
static size_t lines(const char *text)
{
    size_t n = 0;
    while (*text) {
        if (*text == '\n' || !text[1]) ++n;
        ++text;
    }
    return n;
}

static int image(char *patch, size_t *used, char sign, const char *s, size_t length)
{
    static const char last[] = "\n\\ No newline at end of file\n";
    while (length) {
        const char *next = memchr(s, '\n', length);
        size_t n = next ? (size_t)(next - s) : length;
        int lf = next != NULL;
        if (n + 1 + (lf ? 1 : sizeof(last) - 1) > MU_LOCAL_FILE_CAP - *used) return 0;
        patch[(*used)++] = sign;
        memcpy(patch + *used, s, n);
        *used += n;
        if (lf)
            patch[(*used)++] = '\n';
        else {
            memcpy(patch + *used, last, sizeof(last) - 1);
            *used += sizeof(last) - 1;
        }
        s += n + (size_t)lf;
        length -= n + (size_t)lf;
    }
    patch[*used] = 0;
    return 1;
}

/* Structural operations need Git headers even when the files are empty
 * or have identical content. Use them on all sections of a mixed patch. */
static int emit(mu_repository_t *r, size_t *used, const mu_repository_path_t *op, const char *a, const char *b)
{
    const char *from = op->before, *to = op->after;
    size_t j, left = 0, right = 0, old = strlen(a), current = strlen(b);
    int n;
    if (r->config->transition_count) {
        n = snprintf(r->patch + *used, sizeof(r->patch) - *used, "diff --git a/%s b/%s\n",
                     from ? from : to, to ? to : from);
        if (n <= 0 || (size_t)n >= sizeof(r->patch) - *used) return 0;
        *used += (size_t)n;
        if (!from || !to || strcmp(from, to)) {
            if (!from || !to)
                n = snprintf(r->patch + *used, sizeof(r->patch) - *used, "%s file mode 100644\n",
                             from ? "deleted" : "new");
            else
                n = snprintf(r->patch + *used, sizeof(r->patch) - *used, "%srename from %s\nrename to %s\n",
                             !strcmp(a, b) ? "similarity index 100%\n" : "", from, to);
            if (n <= 0 || (size_t)n >= sizeof(r->patch) - *used) return 0;
            *used += (size_t)n;
            if (!strcmp(a, b)) return 1;
        }
    }
    n = snprintf(r->patch + *used, sizeof(r->patch) - *used, "--- %s%s\n+++ %s%s\n@@ -%d,%zu +%d,%zu @@\n",
                 from ? "a/" : "", from ? from : "/dev/null", to ? "b/" : "", to ? to : "/dev/null",
                 !!*a, lines(a), !!*b, lines(b));
    if (n <= 0 || (size_t)n >= sizeof(r->patch) - *used) return 0;
    *used += (size_t)n;
    /* Keep common complete lines as context, not apparent mutations.
     * The middle is one replacement, even for separated edits. */
    for (j = 0; j < old && j < current && a[j] == b[j]; ++j)
        if (a[j] == '\n') left = j + 1;
    for (j = 1; j <= old - left && j <= current - left && a[old - j] == b[current - j]; ++j)
        if ((old - j == left || a[old - j - 1] == '\n') && (current - j == left || b[current - j - 1] == '\n'))
            right = j;
    return image(r->patch, used, ' ', a, left) && image(r->patch, used, '-', a + left, old - left - right) &&
           image(r->patch, used, '+', b + left, current - left - right) &&
           image(r->patch, used, ' ', a + old - right, right);
}

static int difference(mu_repository_t *r, size_t *count)
{
    const mu_repository_config_t *c = r->config;
    size_t i, j, used = 0, dst = c->count;
    for (i = 0; i < c->count; ++i) {
        const mu_repository_input_t *file = &c->files[i];
        const char *a = r->base.text[i], *b = r->checked.text[i];
        mu_repository_path_t op = {file->path, file->path};
        if (!b) {
            for (j = 0; j < c->transition_count; ++j) {
                op = c->transitions[j];
                if (op.before && !strcmp(op.before, file->path)) break;
            }
            if (j == c->transition_count) return 0;
            if (op.after) {
                for (j = c->count; j < r->count && strcmp(r->paths[j], op.after); ++j) {}
                if (j == r->count || !(b = r->checked.text[j])) return 0;
            }
        } else if (!strcmp(a, b)) continue;
        if (b && !file->editable && strcmp(a, b)) return 0;
        if (!emit(r, &used, &op, a, b ? b : "")) return 0;
        r->operations[(*count)++] = op;
    }
    for (i = 0; i < c->transition_count; ++i) {
        const mu_repository_path_t *op = &c->transitions[i];
        const char *b;
        if (!op->after) continue;
        b = r->checked.text[dst++];
        if (!b) continue;
        if (op->before) {
            /* An authorized rename cannot be used to create a copy. */
            for (j = 0; j < c->count; ++j)
                if (!strcmp(op->before, r->paths[j]) && r->checked.text[j]) return 0;
            continue;
        }
        if (!emit(r, &used, op, "", b)) return 0;
        r->operations[(*count)++] = *op;
    }
    return used != 0;
}

size_t mu_repository_operations(const mu_repository_t *r, const mu_repository_path_t **operations)
{
    *operations = r && r->operation_count ? r->operations : NULL;
    return r ? r->operation_count : 0;
}

static int unchanged(mu_repository_t *r, const mu_cancel_t *cancel)
{
    const mu_repository_config_t *c = r->config;
    char *scratch = malloc(read_capacity(r->version_bytes));
    int ok = scratch && contents(&r->work, r, &r->checked) && contents(&r->frozen, r, &r->checked) &&
             sample(r, c->source, &c->source_id, &r->base, scratch, cancel) &&
             sample(r, r->work.path, &r->work.id, &r->checked, scratch, cancel) &&
             sample(r, r->frozen.path, &r->frozen.id, &r->checked, scratch, cancel);
    free(scratch);
    return ok;
}

const char *mu_repository_review(mu_repository_t *r, const char *const *argv, const char *expected,
                                 const mu_cancel_t *cancel, mu_execution_t *facts, const char **patch)
{
    int failed;
    size_t operations = 0;
    *patch = NULL;
    *facts = (mu_execution_t){.code = -1, .error = "not_executed"};
    if (!r || !r->admitted || r->sealed || !cancel || !expected || strlen(expected) > MU_PROCESS_CAPTURE_CAP)
        return "No repository review available";
    r->sealed = 1;
    if (!sample(r, r->work.path, &r->work.id, &r->checked, NULL, cancel) ||
        !contents(&r->work, r, &r->checked) || !difference(r, &operations))
        return "Empty, unsupported or unauthorized repository difference";
    if (!populate(r, &r->frozen, &r->checked, cancel) || !unchanged(r, cancel))
        return "Cannot freeze repository version";
    r->active = mu_environment_open(&(mu_environment_config_t){
        .workspace = r->frozen.path, .identity = &r->frozen.id, .runtime = r->verifier, .timeout_ms = 30000});
    if (!r->active) return "Cannot bind verifier";
    failed = mu_environment_run(r->active, ".", argv, cancel, facts);
    if (release(r) || failed) return "Verifier cleanup incomplete";
    if (facts->error || !facts->started || facts->code || facts->incomplete || facts->streams[0].omitted ||
        facts->streams[1].size || facts->streams[1].omitted || facts->streams[0].size != strlen(expected) ||
        memcmp(facts->streams[0].bytes, expected, strlen(expected)))
        return "Independent repository check failed";
    if (!unchanged(r, cancel) || !absent(r->config, cancel)) return "Repository or destination changed";
    r->reviewed = 1;
    r->operation_count = operations;
    *patch = r->patch;
    return NULL;
}

const char *mu_repository_reconcile(const char *dst, const mu_workspace_id_t *id, const char *name,
                                    const char *approved, const mu_cancel_t *cancel)
{
    char *bytes = malloc(MU_LOCAL_FILE_CAP + 1);
    const char *why;
    size_t n;
    int match = bytes && cancel && approved && *approved && id && valid_name(name) && !strchr(name, '/') &&
                mu_workspace_read_bytes(dst, id, name, cancel, bytes, MU_LOCAL_FILE_CAP + 1, &n, NULL, &why) ==
                    MU_WORKSPACE_OK &&
                n == strlen(approved) && !memcmp(bytes, approved, n);
    free(bytes);
    return match ? NULL : "Patch missing, changed or unreadable; inspect before proceeding";
}

const char *mu_repository_publish(mu_repository_t *r, const mu_cancel_t *cancel, mu_replacement_t *effect)
{
    const mu_repository_config_t *c;
    *effect = (mu_replacement_t){.error = "not_published"};
    if (!r || !r->reviewed) return "No pending verified patch";
    r->reviewed = 0;
    c = r->config;
    if (!cancel || !unchanged(r, cancel) || !absent(c, cancel)) return "Repository or destination changed";
    r->active = mu_environment_open(
        &(mu_environment_config_t){.workspace = c->destination, .identity = &c->destination_id, .write = 1});
    if (!r->active) return "Cannot bind delivery destination";
    *effect = mu_environment_replace(r->active, c->patch, NULL, r->patch, cancel);
    if (release(r)) return "Delivery environment cleanup incomplete; inspect publication facts";
    if (effect->error || effect->cleanup_error || effect->applied != 1 || !effect->durable)
        return "Patch delivery unconfirmed; inspect publication facts";
    return mu_repository_reconcile(c->destination, &c->destination_id, c->patch, r->patch, cancel);
}

int mu_repository_close(mu_repository_t *r)
{
    if (!r) return 0;
    r->admitted = 0;
    r->reviewed = 0;
    if (release(r) || mu_runtime_close(r->verifier)) return 1;
    r->verifier = NULL;
    if (mu_runtime_close(r->candidate)) return 1;
    free(r->operations);
    free(r->paths);
    free(r);
    return 0;
}
