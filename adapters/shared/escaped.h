#ifndef MU_ESCAPED_H
#define MU_ESCAPED_H
#include <stddef.h>

/* The escaped-bytes representation preserves line layout. The caller
 * reserves four bytes per input byte plus a terminator. */
static inline size_t mu_escaped_bytes(const unsigned char *bytes, size_t size, char *text)
{
    static const char hex[] = "0123456789abcdef";
    size_t i, n = 0;
    for (i = 0; i < size; ++i) {
        unsigned char ch = bytes[i];
        if (ch == '\\') { text[n++] = '\\'; text[n++] = '\\'; }
        else if ((ch >= 32 && ch < 127) || ch == '\n' || ch == '\r' || ch == '\t') text[n++] = (char)ch;
        else { text[n++] = '\\'; text[n++] = 'x'; text[n++] = hex[ch >> 4]; text[n++] = hex[ch & 15]; }
    }
    text[n] = 0;
    return n;
}
#endif
