#include "changes.h"
#include "local_internal.h"
#include "workspace.h"
#include "shared/recheck.h"
#include "shared/text.h"
#include "shared/json.h"
#include <stdlib.h>
#include <string.h>
#include <time.h>

/* Charge both the baseline and all live comparison inputs. Reserve before
 * file replacement, including when an old tip must remain on abort. */
#define PATHS 64u
#define CHECKS 16u
#define BYTE_LIMIT (8u * 1024u * 1024u)
typedef struct { char *data; size_t size; } image_t;
typedef struct {
    char path[MU_WORKSPACE_PATH_CAP];
    image_t base, tip;
    size_t version, count, request, run;
    int selected, drift, uncertain, durable, cleanup;
} file_t;
typedef struct {
    file_t *actual, *reference;
    image_t sample;
    size_t tested;
    mu_check_t result;
    int uncertain;
} check_t;
struct mu_changes {
    char workspace[MU_WORKSPACE_PATH_CAP];
    mu_workspace_id_t id;
    size_t used, count, checks, clock, run;
    struct { size_t run, request, epoch; int returned, code; } command;
    file_t files[PATHS];
    check_t tests[CHECKS];
    file_t *pending;
    image_t next;
    int untracked;
    char git_base[MU_PROCESS_CAPTURE_CAP * 4u + 1u], git_last[MU_PROCESS_CAPTURE_CAP * 4u + 1u];
    int git_gap;
};

mu_changes_t *mu_changes_open(const char *workspace, const mu_workspace_id_t *id)
{
    mu_changes_t *s;
    if (!workspace || workspace[0] != '/' || strlen(workspace) >= MU_WORKSPACE_PATH_CAP || !id) return NULL;
    s = calloc(1, sizeof(*s));
    if (s) { strcpy(s->workspace, workspace); s->id = *id; }
    return s;
}
static void discard(mu_changes_t *s, image_t *img)
{
    if (img->data) { s->used -= img->size + 1; free(img->data); }
    *img = (image_t){0};
}
void mu_changes_close(mu_changes_t *s)
{
    size_t i;
    if (!s) return;
    for (i = 0; i < s->count; ++i) {
        discard(s, &s->files[i].base);
        discard(s, &s->files[i].tip);
    }
    for (i = 0; i < s->checks; ++i) discard(s, &s->tests[i].sample);
    discard(s, &s->next);
    free(s);
}
static int same(image_t a, image_t b)
{
    if (!a.data || !b.data) return a.data == b.data;
    return a.size == b.size && !memcmp(a.data, b.data, a.size);
}
static int copy(mu_changes_t *s, image_t *dst, const char *data, size_t size)
{
    if (!data) return size == 0;
    if (size >= BYTE_LIMIT - s->used || !(dst->data = malloc(size + 1))) return 0;
    memcpy(dst->data, data, size); dst->data[size] = 0; dst->size = size;
    s->used += size + 1;
    return 1;
}
static file_t *lookup(mu_changes_t *s, const char *path)
{
    size_t i;
    for (i = 0; i < s->count; ++i) if (!strcmp(s->files[i].path, path)) return &s->files[i];
    return NULL;
}
static file_t *remember(mu_changes_t *s, const char *path, const char *data, size_t size, int selected)
{
    file_t *file;
    if (s->count == PATHS || strlen(path) >= MU_WORKSPACE_PATH_CAP) return NULL;
    file = &s->files[s->count];
    if (!copy(s, &file->base, data, size)) return NULL;
    strcpy(file->path, path);
    file->selected = selected;
    ++s->count;
    return file;
}
static const char *read_image(mu_changes_t *s, const char *path, char *buffer, image_t *img)
{
    const char *error;
    mu_workspace_result_t rc;
    *img = (image_t){0};
    rc = mu_workspace_read_bytes(s->workspace, &s->id, path, &(mu_cancel_t){0},
        buffer, MU_LOCAL_FILE_CAP + 1u, &img->size, NULL, &error);
    if (rc == MU_WORKSPACE_OK) img->data = buffer;
    else if (rc != MU_WORKSPACE_MISSING) return error ? error : "Cannot inspect file";
    return NULL;
}
const char *mu_changes_track(mu_changes_t *s, const char *path)
{
    image_t img;
    char *buffer;
    const char *error;
    if (!s || !path) return "Invalid selection";
    if (lookup(s, path)) return NULL;
    buffer = malloc(MU_LOCAL_FILE_CAP + 1u);
    if (!buffer) return "Cannot allocate baseline";
    error = read_image(s, path, buffer, &img);
    if (!error && !remember(s, path, img.data, img.size, 1)) error = "Baseline capacity exhausted";
    free(buffer);
    return error;
}
const char *mu_changes_select(mu_changes_t *s, const char *actual, const char *reference)
{
    const char *error;
    if (!actual || !reference || !strcmp(actual, reference)) return "Choose a distinct reference";
    error = mu_changes_track(s, reference);
    if (error) return error;
    if (!lookup(s, reference)->base.data) return "Reference absent from baseline";
    return mu_changes_track(s, actual);
}
static image_t latest(const file_t *file) { return file->count ? file->tip : file->base; }
static void observe(mu_changes_t *s, file_t *f, image_t img)
{
    size_t i;
    if (!same(latest(f), img)) f->drift = 1;
    /* A conflicting observation matters even if the pending write aborts
     * and another process restores the old bytes before the next report. */
    for (i = 0; i < s->checks; ++i) {
        check_t *c = &s->tests[i];
        if (c->actual->version > c->tested || c->reference->version > c->tested) continue;
        if ((c->actual == f && !same(c->sample, img)) ||
            (c->reference == f && !same(f->base, img))) c->uncertain = 1;
    }
}
int mu_changes_enter(mu_changes_t *s)
{
    if (!s) return 1;
    if (s->run == (size_t)-1 || s->pending) return 0;
    ++s->run;
    return 1;
}
void mu_changes_command(mu_changes_t *s, size_t id, const mu_tool_output_t *out)
{
    mu_json_t doc = {0};
    time_t now;
    if (!s) return;
    now = time(NULL);
    s->command.run = s->run;
    s->command.request = id;
    s->command.epoch = now > 0 ? (size_t)now : 0;
    s->command.returned = 0;
    if (out && mu_json_read(&doc, out->output.data, out->output.size, MU_LOCAL_OUTPUT_CAP)) {
        yyjson_val *root = yyjson_doc_get_root(doc.doc);
        yyjson_val *code = yyjson_obj_get(root, "exit_code");
        if (yyjson_is_true(yyjson_obj_get(root, "started")) && yyjson_is_uint(code) &&
            yyjson_get_uint(code) <= 255) {
            s->command.returned = 1;
            s->command.code = (int)yyjson_get_uint(code);
        }
    }
    mu_json_close(&doc);
}
int mu_changes_prepare(mu_changes_t *s, const char *path, const char *old, size_t old_size,
                       const char *next, size_t new_size)
{
    file_t *f = lookup(s, path);
    if (s->pending || s->clock == (size_t)-1 || !copy(s, &s->next, next, new_size)) return 0;
    if (!f) f = remember(s, path, old, old_size, 0);
    if (!f) { discard(s, &s->next); return 0; }
    observe(s, f, (image_t){(char *)old, old_size});
    s->pending = f;
    return 1;
}
void mu_changes_finish(mu_changes_t *s, size_t request, int applied, int durable, int cleanup)
{
    file_t *f = s->pending;
    s->pending = NULL;
    if (!f) return;
    if (applied == 1) {
        discard(s, &f->tip);
        f->tip = s->next; s->next = (image_t){0};
        f->version = ++s->clock; f->request = request; f->run = s->run;
        ++f->count;
        f->durable = durable;
    } else {
        if (applied < 0) { f->uncertain = 1; mu_changes_untracked(s); }
        discard(s, &s->next);
    }
    if (cleanup) f->cleanup = 1;
}
void mu_changes_untracked(mu_changes_t *s)
{
    size_t i;
    if (!s) return;
    s->untracked = 1;
    for (i = 0; i < s->checks; ++i) s->tests[i].uncertain = 1;
}
const char *mu_changes_git(mu_changes_t *s, const char *report)
{
    mu_json_t doc = {0};
    if (!s) return "Task report unavailable";
    s->git_gap = 1;
    if (report && mu_json_read(&doc, (const unsigned char *)report, strlen(report), MU_LOCAL_OUTPUT_CAP)) {
        yyjson_val *root = yyjson_doc_get_root(doc.doc);
        const char *text = mu_json_string(yyjson_obj_get(root, "stdout"));
        const char *diagnostic = mu_json_string(yyjson_obj_get(root, "stderr"));
        const char *error = mu_json_string(yyjson_obj_get(root, "error"));
        if (error && !strcmp(error, "none") && text && !strncmp(text, "# branch.oid ", 13) &&
            strlen(text) < sizeof(s->git_last) && diagnostic && !*diagnostic &&
            yyjson_is_false(yyjson_obj_get(root, "stdout_truncated")) &&
            yyjson_is_false(yyjson_obj_get(root, "output_incomplete"))) {
            strcpy(*s->git_base ? s->git_last : s->git_base, text);
            s->git_gap = 0;
        }
    }
    mu_json_close(&doc);
    return s->git_gap ? "Git status unavailable or incomplete. Inspect /shell" : NULL;
}
mu_check_t mu_changes_check(mu_changes_t *s, const char *actual, const char *reference)
{
    size_t i;
    check_t *c;
    image_t data;
    char *buffer;
    if (!s || mu_changes_select(s, actual, reference)) return MU_CHECK_UNKNOWN;
    for (i = 0; i < s->checks; ++i)
        if (!strcmp(s->tests[i].actual->path, actual) && !strcmp(s->tests[i].reference->path, reference)) break;
    if (i == CHECKS) return MU_CHECK_UNKNOWN;
    c = &s->tests[i];
    if (i == s->checks) {
        c->actual = lookup(s, actual); c->reference = lookup(s, reference);
        ++s->checks;
    }
    discard(s, &c->sample);
    c->uncertain = 1;
    buffer = malloc(MU_LOCAL_FILE_CAP + 1u);
    if (buffer && s->clock != (size_t)-1 && c->reference->base.data &&
        !read_image(s, reference, buffer, &data) && same(data, c->reference->base) &&
        !read_image(s, actual, buffer, &data) && data.data && copy(s, &c->sample, data.data, data.size)) {
        observe(s, c->actual, data);
        c->tested = ++s->clock;
        c->uncertain = 0;
        c->result = same(c->sample, c->reference->base) ? MU_CHECK_PASS : MU_CHECK_FAIL;
    }
    free(buffer);
    return c->uncertain ? MU_CHECK_UNKNOWN : c->result;
}
static mu_check_t applicable(mu_changes_t *s, check_t *c, char *buf)
{
    image_t data;
    size_t version = c->actual->version > c->reference->version ? c->actual->version : c->reference->version;
    if (c->uncertain || c->result == MU_CHECK_UNKNOWN) return MU_CHECK_UNKNOWN;
    if (mu_recheck_kind(version, c->tested, 1, 1) == MU_EVIDENCE_UNCHECKED) return MU_CHECK_UNCHECKED;
    if (read_image(s, c->actual->path, buf, &data) || !same(data, c->sample) ||
        read_image(s, c->reference->path, buf, &data) || !same(data, c->reference->base)) {
        c->uncertain = 1;
        return MU_CHECK_UNKNOWN;
    }
    return c->result;
}

/* A single replacement hunk is linear even on long generated files. Keep
 * complete lines and mark missing newlines. This is a review, not a patch. */
static void lines(mu_text_t *out, image_t img, size_t start, size_t end, char sign)
{
    while (start < end && !out->failed) {
        size_t at = start;
        while (at < end && img.data[at] != '\n') ++at;
        mu_text_add(out, "%c", sign);
        mu_text_escape(out, img.data + start, at - start);
        mu_text_add(out, at == end ? "\n\\ No newline at end of file\n" : "\n");
        start = at + 1;
    }
}
static void hunk(mu_text_t *out, image_t a, image_t b)
{
    size_t first = 0, line = 1, i = 0, suffix = 0;
    if ((a.data && !mu_local_text((const unsigned char *)a.data, a.size)) ||
        (b.data && !mu_local_text((const unsigned char *)b.data, b.size))) {
        mu_text_add(out, "  Binary or non-UTF-8, text omitted\n"); return;
    }
    while (i < a.size && i < b.size && a.data[i] == b.data[i]) {
        if (a.data[i++] == '\n') { first = i; ++line; }
    }
    i = 0;
    while (i < a.size - first && i < b.size - first && a.data[a.size-1-i] == b.data[b.size-1-i]) {
        ++i;
        if ((a.size == i || a.data[a.size-1-i] == '\n') &&
            (b.size == i || b.data[b.size-1-i] == '\n')) suffix = i;
    }
    mu_text_add(out, "@@ line %zu @@\n", line);
    lines(out, a, first, a.size - suffix, '-');
    lines(out, b, first, b.size - suffix, '+');
}
const char *mu_changes_report(mu_changes_t *s, const char *path, int detail, char *text, size_t capacity)
{
    static const char *const names[] = {"UNKNOWN", "UNCHECKED", "FAIL", "PASS"};
    mu_text_t out = {text, 0, capacity, 0};
    char *buffer;
    size_t i;
    if (!s || !text || !capacity) return "Report unavailable";
    if (path && !lookup(s, path)) return "No baseline for this path";
    buffer = malloc(MU_LOCAL_FILE_CAP + 1u);
    if (!buffer) return "Cannot allocate file snapshot";
    mu_text_add(&out, "Task changes   %zu tracked   %zu checks   coverage=selected paths only\n", s->count, s->checks);
    if (detail && !path && (*s->git_base || s->git_gap)) {
        mu_text_add(&out, "Git observations   XY = index/worktree   ? = untracked   /git to refresh\n");
        if (*s->git_base) mu_text_add(&out, "Git baseline\n%s", s->git_base);
        if (*s->git_last) mu_text_add(&out, "Git last complete refresh\n%s", s->git_last);
        if (s->git_gap) mu_text_add(&out, "Git coverage incomplete at last attempt\n");
    }
    if (s->untracked) mu_text_add(&out, "Other operations may have changed untracked inputs. Command exits are historical only.\n");
    if (s->command.run) {
        mu_text_add(&out, "last command run=%zu request=%zu observed_unix_s=%zu exit=",
                    s->command.run, s->command.request, s->command.epoch);
        if (s->command.returned) mu_text_add(&out, "%d", s->command.code);
        else mu_text_add(&out, "unknown");
        mu_text_add(&out, " snapshot=UNKNOWN (inputs not established, see activity)\n");
    }
    for (i = 0; i < s->checks; ++i) {
        check_t *check = &s->tests[i];
        mu_check_t current = applicable(s, check, buffer);
        mu_text_add(&out, "check snapshot=%s history=%s actual=", names[current], names[check->result]);
        mu_text_quote(&out, check->actual->path);
        mu_text_add(&out, " reference="); mu_text_quote(&out, check->reference->path);
        mu_text_add(&out, " (exact bytes)\n");
    }
    for (i = 0; i < s->count && !out.failed; ++i) {
        file_t *f = &s->files[i];
        image_t now;
        const char *error;
        int equal;
        if (path && strcmp(path, f->path)) continue;
        error = read_image(s, f->path, buffer, &now);
        equal = !error && same(f->base, now);
        if (!error && !same(latest(f), now)) f->drift = 1;
        mu_text_quote(&out, f->path);
        mu_text_add(&out, " net=%s baseline=%s replacements=%zu drift=%s",
            error ? "unknown" : equal ? "unchanged" : !now.data ? "deleted" : !f->base.data ? "created" : "modified",
            f->selected ? "selected" : "before-first-write", f->count, error ? "unknown" : f->drift ? "yes" : "no");
        if (f->count) mu_text_add(&out, " last_run=%zu last_request=%zu durable=%s", f->run, f->request, f->durable ? "yes" : "no");
        if (f->uncertain) mu_text_add(&out, " replacement=uncertain");
        if (f->cleanup) mu_text_add(&out, " cleanup=reported");
        if (error) mu_text_add(&out, " %s", error);
        mu_text_add(&out, "\n");
        if (detail && !error && !equal && !out.failed) hunk(&out, f->base, now);
    }
    free(buffer);
    return out.failed ? "Diff exceeds display capacity. View a single path or a summary" : NULL;
}
