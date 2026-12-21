#include "mu_experience.h"
#include <string.h>

static const char alphabet[] = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-";

static int identifier(const char *s)
{
    return s && *s && strlen(s) <= 128 && !s[strspn(s, alphabet)];
}

/* In test_run_memory.c the subject may be run_memory. Match the entire
 * supplied identifier before testing its boundaries. Multiple matches
 * would silently assume which part stays fixed, so abstain instead. */
static const char *slot(const char *path, const char *key, size_t length)
{
    const char *p = path, *found = NULL;
    if (!identifier(key)) return NULL;
    while (*p) {
        size_t i, n = strspn(p, alphabet);
        if (!n) return NULL;
        for (i = 0; i + length <= n; ++i) {
            if ((i && p[i-1] != '_') || (i + length < n && p[i + length] != '_') ||
                memcmp(p + i, key, length)) continue;
            if (found) return NULL;
            found = p + i;
        }
        p += n;
        if (!*p) break;
        if ((*p != '.' && *p != '/') || !p[1]) return NULL;
        ++p;
    }
    return found;
}

mu_experience_result_t mu_experience_add(mu_experience_t *m, const char *key, const char *path)
{
    size_t n, k;
    const char *at;
    if (!m || !key || !*key || !path || !*path) return MU_EXPERIENCE_INVALID;
    n = strlen(path);
    if (n >= sizeof(m->sample)) return MU_EXPERIENCE_FULL;
    if (m->state == MU_EXPERIENCE_CONFLICT) return m->state;
    k = strlen(key);
    at = slot(path, key, k);
    if (!at) m->state = MU_EXPERIENCE_CONFLICT;
    else if (!m->sample[0]) {
        m->start = (size_t)(at - path);
        m->length = k;
        memcpy(m->sample, path, n + 1);
    } else if ((size_t)(at - path) != m->start || memcmp(m->sample, path, m->start) ||
               strcmp(m->sample + m->start + m->length, at + k)) {
        m->state = MU_EXPERIENCE_CONFLICT;
    } else if (k != m->length || memcmp(at, m->sample + m->start, k)) {
        m->state = MU_EXPERIENCE_MATCH;
    }
    return m->state;
}

mu_experience_result_t mu_experience_predict(const mu_experience_t *m, const char *key, char *out, size_t cap)
{
    size_t n, k;
    if (!m || !out || !identifier(key)) return MU_EXPERIENCE_INVALID;
    if (m->state != MU_EXPERIENCE_MATCH) return m->state;
    /* The stored sample and subject are bounded before addition. */
    k = strlen(key);
    n = strlen(m->sample) - m->length + k;
    if (n >= cap || n >= sizeof(m->sample)) return MU_EXPERIENCE_FULL;
    memcpy(out, m->sample, m->start);
    memcpy(out + m->start, key, k);
    memcpy(out + m->start + k, m->sample + m->start + m->length, n + 1 - m->start - k);
    return MU_EXPERIENCE_MATCH;
}
