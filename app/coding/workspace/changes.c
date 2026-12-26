#include "changes_internal.h"
#include "shared/recheck.h"
#include "shared/text.h"
#include "shared/escaped.h"
#include <stdlib.h>
#include <string.h>
#include <time.h>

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
int mu_changes_copy(mu_changes_t *s, image_t *dst, const char *data, size_t size)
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
    if (!mu_changes_copy(s, &file->base, data, size)) return NULL;
    strcpy(file->path, path);
    file->selected = selected;
    ++s->count;
    return file;
}
static const char *read_image(mu_changes_t *s, const char *path, char *buffer, image_t *img,
                              const mu_cancel_t *cancel)
{
    const char *error;
    mu_workspace_result_t rc;
    *img = (image_t){0};
    rc = mu_workspace_read_bytes(s->workspace, &s->id, path, cancel,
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
    error = read_image(s, path, buffer, &img, &(mu_cancel_t){0});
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
const char *mu_changes_select_feedback(mu_changes_t *s, const char *actual, const char *reference)
{
    const char *error;
    if (!s || s->pending || s->feedback_actual) return "Select a single feedback pair before the run";
    error = mu_changes_select(s, actual, reference);
    if (error) return error;
    /* Stable entries hold the paths copied at selection. A proposal never
     * chooses a new comparison or replaces the pinned reference. */
    s->feedback_actual = lookup(s, actual);
    s->feedback_reference = lookup(s, reference);
    return NULL;
}
static image_t latest(const file_t *file) { return file->count ? file->tip : file->base; }
/* Every sample of an input is evidence for all checks that use it, even
 * when it was read as the reference of a different comparison. NULL means
 * the read failed. A missing file is a successful read of an empty image. */
static void observe(mu_changes_t *s, file_t *f, const image_t *img, mu_report_status_t *status)
{
    size_t i;
    if (img && !f->drift && !same(latest(f), *img)) {
        f->drift = 1;
        if (status) status->updated = 1;
    }
    for (i = 0; i < s->checks; ++i) {
        check_t *c = &s->tests[i];
        if (c->uncertain || c->actual->version > c->tested || c->reference->version > c->tested) continue;
        if ((c->actual == f && (!img || !same(c->sample, *img))) ||
            (c->reference == f && (!img || !same(f->base, *img)))) {
            c->uncertain = 1;
            if (status) status->updated = status->incomplete = 1;
        }
    }
}
static const char *inspect(mu_changes_t *s, file_t *f, char *buffer, image_t *img, mu_report_status_t *status,
                           const mu_cancel_t *cancel)
{
    const char *error = read_image(s, f->path, buffer, img, cancel);
    if (error && status) status->incomplete = 1;
    observe(s, f, error ? NULL : img, status);
    return error;
}
int mu_changes_enter(mu_changes_t *s)
{
    if (!s) return 1;
    if (s->run == (size_t)-1 || s->pending) return 0;
    ++s->run;
    return 1;
}
void mu_changes_command(mu_changes_t *s, size_t id, const mu_execution_t *facts)
{
    time_t now;
    if (!s) return;
    now = time(NULL);
    s->command.run = s->run;
    s->command.request = id;
    s->command.epoch = now > 0 ? (size_t)now : 0;
    /* The child may have exited 127 while reporting exec failure. That is
     * not the exit code of the requested program. */
    s->command.returned = facts && facts->started && !facts->launch_errno && facts->code >= 0 && facts->code <= 255;
    s->command.code = s->command.returned ? facts->code : 0;
}
int mu_changes_prepare(mu_changes_t *s, const char *path, const char *old, size_t old_size,
                       const char *next, size_t new_size)
{
    file_t *f = lookup(s, path);
    if (s->pending || s->clock == (size_t)-1 || !mu_changes_copy(s, &s->next, next, new_size)) return 0;
    if (!f) f = remember(s, path, old, old_size, 0);
    if (!f) { discard(s, &s->next); return 0; }
    observe(s, f, &(image_t){(char *)old, old_size}, NULL);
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
const char *mu_changes_git(mu_changes_t *s, const mu_execution_t *facts)
{
    if (!s) return "Task report unavailable";
    s->git_gap = 1;
    if (facts && facts->started && !facts->error && !facts->code && !facts->incomplete &&
        !facts->streams[1].size && !facts->streams[1].omitted) {
        const mu_stream_t *data = &facts->streams[0];
        if (!data->omitted && data->size >= 13 && data->size <= MU_PROCESS_CAPTURE_CAP &&
            !memcmp(data->bytes, "# branch.oid ", 13)) {
            (void)mu_escaped_bytes(data->bytes, data->size, *s->git_base ? s->git_last : s->git_base);
            s->git_gap = 0;
        }
    }
    return s->git_gap ? "Git status unavailable or incomplete. Inspect /shell" : NULL;
}
static mu_check_t compare(mu_changes_t *s, const char *actual, const char *reference, const mu_cancel_t *cancel)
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
        !inspect(s, c->reference, buffer, &data, NULL, cancel) && same(data, c->reference->base) &&
        !inspect(s, c->actual, buffer, &data, NULL, cancel) && data.data && mu_changes_copy(s, &c->sample, data.data, data.size)) {
        c->tested = ++s->clock;
        c->uncertain = 0;
        c->result = same(c->sample, c->reference->base) ? MU_CHECK_PASS : MU_CHECK_FAIL;
    }
    free(buffer);
    return c->uncertain ? MU_CHECK_UNKNOWN : c->result;
}
mu_check_t mu_changes_check(mu_changes_t *s, const char *actual, const char *reference)
{
    return compare(s, actual, reference, &(mu_cancel_t){0});
}
const char *mu_changes_feedback(mu_changes_t *s, const char *path, int applied, int failed,
                                const mu_cancel_t *cancel)
{
    mu_check_t verdict;
    if (!s || !s->feedback_actual || strcmp(path, s->feedback_actual->path)) return NULL;
    /* Record the mutation first. Neither an uncertain replacement nor a
     * cleanup error can be turned into a successful edit by a comparison. */
    if (applied < 0) return "unknown";
    if (failed || (cancel->requested && cancel->requested(cancel->context)))
        return applied ? "unchecked" : NULL;
    verdict = compare(s, path, s->feedback_reference->path, cancel);
    return verdict == MU_CHECK_PASS ? "pass" : verdict == MU_CHECK_FAIL ? "fail" : "unknown";
}
static mu_check_t applicable(const check_t *c)
{
    size_t version = c->actual->version > c->reference->version ? c->actual->version : c->reference->version;
    if (c->uncertain || c->result == MU_CHECK_UNKNOWN) return MU_CHECK_UNKNOWN;
    if (mu_recheck_kind(version, c->tested, 1, 1) == MU_EVIDENCE_UNCHECKED) return MU_CHECK_UNCHECKED;
    return c->result;
}

static mu_comparison_t evidence(const check_t *c)
{
    const file_t *actual = c->actual;
    mu_comparison_t result = {.history=c->result, .current=applicable(c), .tested=c->tested};
    if ((result.current == MU_CHECK_PASS || result.current == MU_CHECK_FAIL) && actual->version &&
        actual->version < c->tested && !actual->uncertain && same(c->sample, actual->tip)) {
        result.version = actual->version;
        result.run = actual->run;
        result.request = actual->request;
    }
    return result;
}
mu_comparison_t mu_changes_evidence(const mu_changes_t *s, const char *actual, const char *reference)
{
    size_t i;
    if (s && actual && reference) for (i = 0; i < s->checks; ++i) {
        const check_t *c = &s->tests[i];
        if (!strcmp(c->actual->path,actual) && !strcmp(c->reference->path,reference)) return evidence(c);
    }
    return (mu_comparison_t){0};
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
const char *mu_changes_report(mu_changes_t *s, const char *path, int detail, char *text, size_t capacity,
                              mu_report_status_t *status)
{
    static const char *const names[] = {"UNKNOWN", "UNCHECKED", "FAIL", "PASS"};
    mu_text_t out = {text, 0, capacity, 0};
    int needed[PATHS] = {0};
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
    if (s->gap) mu_text_add(&out, "Earlier snapshots unavailable. Previous coverage UNKNOWN.\n");
    if (s->untracked) mu_text_add(&out, "Other operations may have changed untracked inputs. Command exits are historical only.\n");
    if (s->command.run) {
        mu_text_add(&out, "last command run=%zu request=%zu observed_unix_s=%zu exit=",
                    s->command.run, s->command.request, s->command.epoch);
        if (s->command.returned) mu_text_add(&out, "%d", s->command.code);
        else mu_text_add(&out, "unknown");
        mu_text_add(&out, " snapshot=UNKNOWN (inputs not established, see activity)\n");
    }
    /* Sample each path once. A path filter restricts the diff, but all
     * reported checks still need their inputs. */
    for (i = 0; i < s->checks; ++i) {
        needed[s->tests[i].actual - s->files] = 1;
        needed[s->tests[i].reference - s->files] = 1;
    }
    for (i = 0; i < s->count && !out.failed; ++i) {
        file_t *f = &s->files[i];
        image_t now;
        const char *error;
        int show = !path || !strcmp(path, f->path);
        int equal;
        if (!show && !needed[i]) continue;
        error = inspect(s, f, buffer, &now, status, &(mu_cancel_t){0});
        if (!show) continue;
        equal = !error && same(f->base, now);
        mu_text_quote(&out, f->path);
        mu_text_add(&out, " net=%s baseline=%s replacements=%zu drift=%s",
            error ? "unknown" : equal ? "unchanged" : !now.data ? "deleted" : !f->base.data ? "created" : "modified",
            f->selected ? "selected" : "before-first-write", f->count, error ? "unknown" : f->drift ? "yes" : "no");
        if (f->count) {
            if (f->request) mu_text_add(&out, " last_run=%zu last_request=%zu", f->run, f->request);
            else mu_text_add(&out, " last_source=worktree");
            mu_text_add(&out, " durable=%s", f->durable ? "yes" : "no");
        }
        if (f->uncertain) mu_text_add(&out, " replacement=uncertain");
        if (f->cleanup) mu_text_add(&out, " cleanup=reported");
        if (error) mu_text_add(&out, " %s", error);
        mu_text_add(&out, "\n");
        if (detail && !error && !equal && !out.failed) hunk(&out, f->base, now);
    }
    for (i = 0; i < s->checks; ++i) {
        check_t *check = &s->tests[i];
        mu_comparison_t sample = evidence(check);
        mu_text_add(&out, "check snapshot=%s history=%s actual=", names[sample.current], names[sample.history]);
        mu_text_quote(&out, check->actual->path);
        mu_text_add(&out, " reference="); mu_text_quote(&out, check->reference->path);
        mu_text_add(&out, " (exact bytes)");
        if (sample.tested) mu_text_add(&out, " sample=%zu", sample.tested);
        if (sample.version) mu_text_add(&out, " matches_version=%zu run=%zu request=%zu",
            sample.version, sample.run, sample.request);
        mu_text_add(&out, "\n");
    }
    free(buffer);
    return out.failed ? "Diff exceeds display capacity. View a single path or a summary" : NULL;
}
