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
    const char *text[FILES];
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
    size_t version_bytes;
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

static int contents(const root_t *root, const mu_repository_config_t *c)
{
    const char *paths[FILES] = {0};
    size_t i, count = c ? c->count : 0;
    for (i = 0; i < count; ++i) paths[i] = c->files[i].path;
    return mu_workspace_exact(root->path, &root->id, paths, count);
}

static size_t read_capacity(size_t remaining)
{
    return (remaining < MU_LOCAL_FILE_CAP ? remaining : MU_LOCAL_FILE_CAP) + 1;
}

static int sample(const mu_repository_t *r, const char *root, const mu_workspace_id_t *id, version_t *out,
                  const version_t *expected, const mu_cancel_t *cancel)
{
    const mu_repository_config_t *c = r->config;
    size_t i, remaining = r->version_bytes;
    char *text = out->bytes;
    for (i = 0; i < c->count; ++i) {
        size_t n;
        const char *why;
        if (mu_workspace_read_text(root, id, c->files[i].path, cancel, text, read_capacity(remaining),
                                   &n, NULL, &why) != MU_WORKSPACE_OK)
            return 0;
        remaining -= n;
        if (expected) {
            /* Rechecks reuse the same file buffer for the entire manifest. */
            if (strcmp(text, expected->text[i])) return 0;
        } else {
            out->text[i] = text;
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
    for (i = 0; i < r->config->count; ++i) {
        const char *path = r->config->files[i].path;
        mu_replacement_t result;
        if (!mu_workspace_parents(r->active, path)) return 0;
        result = mu_environment_replace(r->active, path, NULL, v->text[i], cancel);
        if (result.error || result.cleanup_error || !result.durable || result.applied != 1) return 0;
    }
    return !release(r) && contents(root, r->config);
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
    size_t i, j, limit, stride;
    const char *error;
    *owner = NULL;
    if (!c || !cancel || !c->slot || !c->source || !c->destination || !c->files || !c->count || c->count > FILES ||
        nested(c->source, c->destination) || nested(c->destination, c->source) || nested(c->source, c->slot) ||
        nested(c->destination, c->slot) || !valid_name(c->patch) || strchr(c->patch, '/') ||
        same(c->source_id, c->destination_id) || c->version_bytes > MAX_BYTES)
        return "Invalid repository selection";
    for (i = 0; i < c->count; ++i) {
        if (!valid_name(c->files[i].path)) return "Invalid repository input";
        for (j = 0; j < i; ++j)
            if (!strcmp(c->files[i].path, c->files[j].path)) return "Duplicate repository input";
    }
    /* Each version needs a terminator per file, even when the last file is
     * empty and the preceding files consumed the entire byte allowance. */
    limit = c->version_bytes ? c->version_bytes : DEFAULT_BYTES;
    if (limit > SIZE_MAX - c->count) return "Invalid repository capacity";
    stride = limit + c->count;
    if (stride > (SIZE_MAX - sizeof(*r)) / 2) return "Invalid repository capacity";
    r = calloc(1, sizeof(*r) + 2 * stride);
    if (!r) return "Cannot reserve repository snapshots";
    *owner = r;
    r->config = c;
    r->version_bytes = limit;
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
    if (!contents(&r->work, NULL) || !contents(&r->frozen, NULL) || !contents(&scratch, NULL) ||
        !contents(&check, NULL))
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

static int difference(mu_repository_t *r)
{
    size_t i, used = 0;
    for (i = 0; i < r->config->count; ++i) {
        const mu_repository_input_t *file = &r->config->files[i];
        const char *a = r->base.text[i], *b = r->checked.text[i];
        int n;
        size_t j, left = 0, right = 0, old = strlen(a), current = strlen(b);
        if (!strcmp(a, b)) continue;
        if (!file->editable) return 0;
        n = snprintf(r->patch + used, sizeof(r->patch) - used, "--- a/%s\n+++ b/%s\n@@ -%d,%zu +%d,%zu @@\n",
                     file->path, file->path, !!*a, lines(a), !!*b, lines(b));
        if (n <= 0 || (size_t)n >= sizeof(r->patch) - used) return 0;
        used += (size_t)n;
        /* Keep common complete lines as context, not apparent mutations.
         * The middle is one replacement, even for separated edits. */
        for (j = 0; j < old && j < current && a[j] == b[j]; ++j)
            if (a[j] == '\n') left = j + 1;
        for (j = 1; j <= old - left && j <= current - left && a[old - j] == b[current - j]; ++j)
            if ((old - j == left || a[old - j - 1] == '\n') && (current - j == left || b[current - j - 1] == '\n'))
                right = j;
        if (!image(r->patch, &used, ' ', a, left) || !image(r->patch, &used, '-', a + left, old - left - right) ||
            !image(r->patch, &used, '+', b + left, current - left - right) ||
            !image(r->patch, &used, ' ', a + old - right, right))
            return 0;
    }
    return used != 0;
}

static int unchanged(mu_repository_t *r, const mu_cancel_t *cancel)
{
    const mu_repository_config_t *c = r->config;
    version_t v = {.bytes = malloc(read_capacity(r->version_bytes))};
    int ok = v.bytes && contents(&r->work, c) && contents(&r->frozen, c) &&
             sample(r, c->source, &c->source_id, &v, &r->base, cancel) &&
             sample(r, r->work.path, &r->work.id, &v, &r->checked, cancel) &&
             sample(r, r->frozen.path, &r->frozen.id, &v, &r->checked, cancel);
    free(v.bytes);
    return ok;
}

const char *mu_repository_review(mu_repository_t *r, const char *const *argv, const char *expected,
                                 const mu_cancel_t *cancel, mu_execution_t *facts, const char **patch)
{
    int failed;
    *patch = NULL;
    *facts = (mu_execution_t){.code = -1, .error = "not_executed"};
    if (!r || !r->admitted || r->sealed || !cancel || !expected || strlen(expected) > MU_PROCESS_CAPTURE_CAP)
        return "No repository review available";
    r->sealed = 1;
    if (!contents(&r->work, r->config) ||
        !sample(r, r->work.path, &r->work.id, &r->checked, NULL, cancel) || !difference(r))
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
    free(r);
    return 0;
}
