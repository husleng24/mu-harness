#include "changes_internal.h"
#include "local_internal.h"
#include <stdlib.h>
#include <string.h>

/* Portable length-prefixed bytes preserve missing, empty and binary files.
 * No C object representation, workspace identity, pointer or permission is
 * serialized. The Store independently fences workspace and source revision. */
typedef struct { unsigned char *bytes; size_t used; int gap; } writer_t;
typedef struct { const unsigned char *data; size_t left; int invalid; } reader_t;

static void put(writer_t *w, const void *bytes, size_t size)
{
    if (w->gap || size > MU_RECEIPT_CAP - w->used) { w->gap = 1; return; }
    if (size) memcpy(w->bytes + w->used, bytes, size);
    w->used += size;
}
static void number(writer_t *w, size_t value)
{
    unsigned char bytes[8];
    size_t i;
    for (i = 0; i < sizeof(bytes); ++i) { bytes[i] = (unsigned char)value; value >>= 8; }
    put(w, bytes, sizeof(bytes));
}
static void string(writer_t *w, const char *s)
{
    number(w, strlen(s));
    put(w, s, strlen(s));
}
static void image(writer_t *w, image_t img)
{
    number(w, img.data ? img.size + 1 : 0);
    put(w, img.data, img.size);
}

static int save(void *context, unsigned char **data, size_t *size)
{
    const mu_changes_t *s = context;
    size_t i;
    writer_t w = {0};
    *data = NULL;
    *size = 0;
    if (!s || s->pending) return 1;
    if (s->used > MU_RECEIPT_CAP) return 0;
    w.bytes = malloc(MU_RECEIPT_CAP);
    if (!w.bytes) return 1;
    put(&w, "MU01", 4);
    number(&w, s->run); number(&w, s->clock);
    number(&w, s->count); number(&w, s->checks);
    number(&w, (size_t)s->untracked); number(&w, (size_t)s->gap);
    number(&w, s->command.run); number(&w, s->command.request); number(&w, s->command.epoch);
    number(&w, (size_t)s->command.returned); number(&w, (size_t)s->command.code);
    string(&w, s->git_base); string(&w, s->git_last); number(&w, (size_t)s->git_gap);
    for (i = 0; i < s->count; ++i) {
        const file_t *f = &s->files[i];
        string(&w, f->path);
        image(&w, f->base); image(&w, f->tip);
        number(&w, f->version); number(&w, f->count); number(&w, f->request); number(&w, f->run);
        number(&w, (size_t)f->selected); number(&w, (size_t)f->drift);
        number(&w, (size_t)f->uncertain); number(&w, (size_t)f->durable); number(&w, (size_t)f->cleanup);
    }
    for (i = 0; i < s->checks; ++i) {
        const check_t *c = &s->tests[i];
        number(&w, (size_t)(c->actual - s->files)); number(&w, (size_t)(c->reference - s->files));
        image(&w, c->sample);
        number(&w, c->tested); number(&w, (size_t)c->result); number(&w, (size_t)c->uncertain);
    }
    if (w.gap) free(w.bytes);
    else { *data = w.bytes; *size = w.used; }
    return 0;
}

static size_t get(reader_t *r, size_t max)
{
    uint64_t n = 0;
    size_t i;
    if (r->invalid || r->left < 8) { r->invalid = 1; return 0; }
    for (i = 0; i < 8; ++i) n |= (uint64_t)r->data[i] << (8 * i);
    r->left -= 8; r->data += 8;
    if (n > max) { r->invalid = 1; return 0; }
    return (size_t)n;
}
static int flag(reader_t *r) { return (int)get(r, 1); }

static int read_string(reader_t *r, char *dest, size_t cap, int git)
{
    size_t i, n = get(r, cap - 1);
    if (r->invalid || r->left < n || memchr(r->data, 0, n)) return 0;
    if (git) for (i = 0; i < n; ++i) {
        unsigned char c = r->data[i];
        if (c != '\n' && c != '\t' && (c < 32 || c >= 127)) return 0;
    }
    memcpy(dest, r->data, n); dest[n] = 0;
    r->left -= n; r->data += n;
    return 1;
}
static int read_image(reader_t *r, mu_changes_t *s, image_t *img)
{
    size_t n = get(r, MU_LOCAL_FILE_CAP + 1u);
    if (r->invalid) return 0;
    if (!n) return 1;
    --n;
    if (r->left < n || !mu_changes_copy(s, img, (const char *)r->data, n)) return 0;
    r->left -= n; r->data += n;
    return 1;
}
static int restore(void *context, mu_bytes_t data)
{
    mu_changes_t *s = context;
    reader_t r = {data.data, data.size, 0};
    size_t files, checks, i, j;
    if (!s || s->pending || s->run || s->count || s->checks || !r.data || r.left < 4 ||
        r.left > MU_RECEIPT_CAP || memcmp(r.data, "MU01", 4)) return 1;
    r.data += 4; r.left -= 4;
    s->run = get(&r, SIZE_MAX); s->clock = get(&r, SIZE_MAX);
    files = get(&r, PATHS); checks = get(&r, CHECKS);
    s->untracked = flag(&r); s->gap = flag(&r);
    s->command.run = get(&r, s->run); s->command.request = get(&r, SIZE_MAX);
    s->command.epoch = get(&r, SIZE_MAX);
    s->command.returned = flag(&r); s->command.code = (int)get(&r, 255);
    if (!read_string(&r, s->git_base, sizeof(s->git_base), 1) ||
        !read_string(&r, s->git_last, sizeof(s->git_last), 1)) return 1;
    s->git_gap = flag(&r);
    for (i = 0; i < files; ++i) {
        file_t *f = &s->files[s->count++];
        if (!read_string(&r, f->path, sizeof(f->path), 0) || !mu_local_path(f->path) ||
            !read_image(&r, s, &f->base) || !read_image(&r, s, &f->tip)) return 1;
        for (j = 0; j < i; ++j) if (!strcmp(s->files[j].path, f->path)) return 1;
        f->version = get(&r, s->clock); f->count = get(&r, f->version);
        f->request = get(&r, SIZE_MAX); f->run = get(&r, s->run);
        f->selected = flag(&r); f->drift = flag(&r); f->uncertain = flag(&r);
        f->durable = flag(&r); f->cleanup = flag(&r);
        if (r.invalid || !!f->count != !!f->tip.data || !!f->count != !!f->version) return 1;
    }
    if (checks && !files) return 1;
    for (i = 0; i < checks; ++i) {
        check_t *c = &s->tests[s->checks++];
        c->actual = &s->files[get(&r, files - 1)];
        c->reference = &s->files[get(&r, files - 1)];
        if (c->actual == c->reference || !c->reference->base.data || !read_image(&r, s, &c->sample)) return 1;
        c->tested = get(&r, s->clock); c->result = (mu_check_t)get(&r, MU_CHECK_PASS); c->uncertain = flag(&r);
        if (r.invalid || c->result == MU_CHECK_UNCHECKED ||
            (!c->uncertain && (!c->sample.data || !c->tested || c->result == MU_CHECK_UNKNOWN))) return 1;
        if (c->sample.data) {
            image_t ref = c->reference->base;
            int equal = c->sample.size == ref.size && !memcmp(c->sample.data, ref.data, ref.size);
            if (equal != (c->result == MU_CHECK_PASS)) return 1;
        }
    }
    return r.invalid || r.left != 0;
}

void mu_changes_bind(mu_changes_t *s, mu_receipt_t *receipt, int snapshots)
{
    receipt->context = s;
    receipt->save = s && snapshots ? save : NULL;
    receipt->restore = s && snapshots ? restore : NULL;
}
void mu_changes_resume(mu_changes_t *s, const mu_receipt_t *receipt)
{
    if (!s) return;
    if (!receipt->known || receipt->gap || !receipt->restore) s->gap = 1;
    if (receipt->uncertain || receipt->live) mu_changes_untracked(s);
}
