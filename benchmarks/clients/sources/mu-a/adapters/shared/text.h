#ifndef MU_TEXT_H
#define MU_TEXT_H
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

/* Bounded, NUL-terminated local reports. A failed append poisons the entire
 * view. Untrusted values enter through escaping, never as a format string. */
typedef struct { char *data; size_t size, capacity; int failed; } mu_text_t;
static inline void mu_text_add(mu_text_t *out, const char *fmt, ...)
{
    va_list args;
    int n;
    if (out->failed) return;
    va_start(args, fmt);
    n = vsnprintf(out->data + out->size, out->capacity - out->size, fmt, args);
    va_end(args);
    if (n < 0 || (size_t)n >= out->capacity - out->size) out->failed = 1;
    else out->size += (size_t)n;
}
static inline int mu_text_needs_escape(unsigned char c)
{
    return c < ' ' || c >= 127 || c == '\\' || c == '"';
}
static inline void mu_text_escape(mu_text_t *out, const char *data, size_t size)
{
    static const char hex[] = "0123456789abcdef";
    size_t i;
    for (i = 0; i < size && !out->failed; ++i) {
        unsigned char c = (unsigned char)data[i];
        int escape = mu_text_needs_escape(c);
        if (out->capacity - out->size <= (escape ? 4u : 1u)) { out->failed = 1; break; }
        if (escape) {
            out->data[out->size++] = '\\';
            out->data[out->size++] = 'x';
            out->data[out->size++] = hex[c >> 4];
            out->data[out->size++] = hex[c & 15u];
        } else out->data[out->size++] = (char)c;
    }
    if (!out->failed && out->capacity) out->data[out->size] = 0;
}
static inline void mu_text_quote(mu_text_t *out, const char *value)
{
    mu_text_add(out, "\"");
    mu_text_escape(out, value, strlen(value));
    mu_text_add(out, "\"");
}
#endif
