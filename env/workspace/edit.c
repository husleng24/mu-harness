#define _POSIX_C_SOURCE 200809L
#include "content.h"
#include "operations.h"
#include <stdlib.h>
#include <string.h>

typedef struct {
    const char *replacement;
    size_t start, length, inserted;
} match_t;

static int stopped(const mu_cancel_t *cancel)
{
    return cancel->requested && cancel->requested(cancel->context);
}

/* Longest pattern prefix still matching after one more byte (KMP). */
static uint32_t advance_prefix(const char *pattern, const uint32_t *prefix, uint32_t matched, char byte)
{
    while (matched && pattern[matched] != byte) matched = prefix[matched - 1];
    if (pattern[matched] == byte) ++matched;
    return matched;
}

static const char *locate(const char *old, size_t size, const char *pattern, match_t *match,
                          const mu_cancel_t *cancel)
{
    enum { DIRECT_BYTES = 64 };
    size_t length = match->length, i, start, position = size;
    size_t head = length < DIRECT_BYTES ? length : DIRECT_BYTES;
    int compared = 0;
    if (length > size) return "no_match";
    for (start = 0; start <= size - length; ++start) {
        if (stopped(cancel)) return "cancelled";
        if (old[start] != pattern[0] || old[start + head - 1] != pattern[head - 1]) continue;
        if (memcmp(old + start, pattern, head)) continue;
        if (head < length) {
            if (compared) break;
            compared = 1;
            if (memcmp(old + start + head, pattern + head, length - head)) continue;
        }
        if (position != size) return "multiple_matches";
        position = start;
    }
    if (start <= size - length) {
        /* A second matching long prefix justifies a table. Resume at the
         * untested start, even if it overlaps a hit. The caller's output
         * may be small or unaligned and is never used as typed scratch. */
        uint32_t *prefix, matched = 0;
        const char *error = NULL;
        if (length > SIZE_MAX / sizeof(*prefix) || !(prefix = malloc(length * sizeof(*prefix))))
            return "allocation";
        prefix[0] = 0;
        for (i = 1; i < length; ++i) {
            if (stopped(cancel)) { error = "cancelled"; break; }
            prefix[i] = advance_prefix(pattern, prefix, prefix[i - 1], pattern[i]);
        }
        for (i = start; !error && i < size; ++i) {
            if (stopped(cancel)) { error = "cancelled"; break; }
            matched = advance_prefix(pattern, prefix, matched, old[i]);
            if (matched != length) continue;
            if (position != size) { error = "multiple_matches"; break; }
            position = i + 1 - length;
            matched = prefix[matched - 1];
        }
        free(prefix);
        if (error) return error;
    }
    if (position == size) return "no_match";
    match->start = position;
    return NULL;
}

mu_edit_result_t mu_edit_text(const char *source, size_t size, const mu_text_edit_t *edits,
    size_t count, const mu_cancel_t *cancel, char *output, size_t capacity)
{
    match_t order[MU_LOCAL_EDITS_CAP];
    mu_edit_result_t r = {.error="invalid_arguments"};
    size_t i, j, total = size, from = 0, to = 0;
    if (!source || !edits || !count || count > MU_LOCAL_EDITS_CAP || !cancel || !output) return r;
    if (stopped(cancel)) return (mu_edit_result_t){.error="cancelled"};
    if (size > MU_LOCAL_FILE_CAP) return (mu_edit_result_t){.error="file_capacity"};
    if (!mu_local_text((const unsigned char *)source,size))
        return (mu_edit_result_t){.error="binary_or_invalid_utf8"};
    for (i = 0; i < count; ++i) {
        const char *old = edits[i].old_text, *next = edits[i].new_text;
        match_t m = {.replacement=next};
        if (!old || !*old || !next) return (mu_edit_result_t){.error="invalid_arguments"};
        m.length = strnlen(old, MU_LOCAL_FILE_CAP + 1u);
        m.inserted = strnlen(next, MU_LOCAL_FILE_CAP + 1u);
        if (m.length > MU_LOCAL_FILE_CAP || m.inserted > MU_LOCAL_FILE_CAP)
            return (mu_edit_result_t){.error="file_capacity"};
        if (!mu_local_text((const unsigned char *)old,m.length) ||
            !mu_local_text((const unsigned char *)next,m.inserted))
            return (mu_edit_result_t){.error="binary_or_invalid_utf8"};
        r.error = locate(source, size, old, &m, cancel);
        if (r.error) {
            if (!strcmp(r.error,"no_match") || !strcmp(r.error,"multiple_matches")) r.conflict = i+1;
            return r;
        }
        /* Keep proposal order for conflict indices, source order for output. */
        for (j = 0; j < i && order[j].start < m.start; ++j) {}
        if ((j && order[j-1].start + order[j-1].length > m.start) ||
            (j < i && m.start + m.length > order[j].start))
            return (mu_edit_result_t){.error="overlapping_edits",.conflict=i+1};
        if (j < i) memmove(order+j+1, order+j, (i-j)*sizeof(*order));
        order[j] = m;
        total -= m.length;
    }
    /* Removing all matches first lets a later contraction pay for an earlier
     * expansion. Do not touch output until the complete result fits. */
    for (i = 0; i < count; ++i) {
        if (order[i].inserted > MU_LOCAL_FILE_CAP - total) return (mu_edit_result_t){.error="file_capacity"};
        total += order[i].inserted;
    }
    if (capacity <= total) return (mu_edit_result_t){.error="file_capacity"};
    if (stopped(cancel)) return (mu_edit_result_t){.error="cancelled"};
    for (i = 0; i < count; ++i) {
        size_t gap = order[i].start - from;
        memcpy(output + to, source + from, gap);
        to += gap;
        memcpy(output + to, order[i].replacement, order[i].inserted);
        to += order[i].inserted;
        from = order[i].start + order[i].length;
    }
    memcpy(output + to, source + from, size - from);
    output[total] = 0;
    return (mu_edit_result_t){.size=total};
}
