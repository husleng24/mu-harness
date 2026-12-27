#ifndef MU_MODEL_FIELDS_H
#define MU_MODEL_FIELDS_H
#include "mu_adapter.h"
#include "shared/json.h"
#include <string.h>

/* Protocols share the byte limit, but decide which fields require an ID
 * and where it must be unique. The limit includes the terminator. */
#define MU_MODEL_ID_CAP 128u

static inline int identifier(const char *value)
{
    size_t i;
    if (value == NULL) return 0;
    for (i = 0; i < MU_MODEL_ID_CAP; ++i) {
        unsigned char c = (unsigned char)value[i];
        if (!c) return i != 0;
        if (c < 33 || c > 126) return 0;
    }
    return 0;
}
static inline int has_visible_text(const char *value)
{
    for (; *value; ++value) if ((unsigned char)*value > 32 && (unsigned char)*value != 127) return 1;
    return 0;
}
static inline const char *string(yyjson_val *obj, const char *key)
{
    return mu_json_string(yyjson_obj_get(obj, key));
}
static inline int equal(yyjson_val *obj, const char *key, const char *value)
{
    return yyjson_equals_str(yyjson_obj_get(obj, key), value);
}
/* Keys are literals. Copy dynamic strings and spans into the writer's pool. */
static inline int add(yyjson_mut_doc *doc, yyjson_mut_val *obj, const char *key, yyjson_mut_val *value)
{
    yyjson_mut_val *name = yyjson_mut_str(doc, key);
    return name != NULL && value != NULL && yyjson_mut_obj_add(obj, name, value);
}
static inline int text(yyjson_mut_doc *doc, yyjson_mut_val *obj, const char *key, const char *value)
{
    return add(doc, obj, key, yyjson_mut_strcpy(doc, value));
}
static inline yyjson_mut_val *json_span(yyjson_mut_doc *doc, mu_bytes_t value)
{
    return yyjson_mut_strncpy(doc, value.size ? (const char *)value.data : "", value.size);
}

/* Only the cursor is local to parsing. Published spans borrow the adapter's
 * storage. Text fragments form a single prefix before the action fields. */
typedef struct {
    unsigned char *data;
    size_t capacity, used;
} mu_model_buffer_t;

static inline int copy_output(mu_model_buffer_t *buffer, const char *value, mu_bytes_t *out)
{
    size_t size = strlen(value);
    if (size > buffer->capacity - buffer->used) return 0;
    memcpy(buffer->data + buffer->used, value, size);
    if (out != NULL) *out = (mu_bytes_t){ buffer->data + buffer->used, size };
    buffer->used += size;
    return 1;
}
static inline int copy_action_fields(mu_model_buffer_t *buffer, mu_action_t *action,
                                     const char *name, const char *arguments)
{
    return arguments != NULL && copy_output(buffer, name, &action->name) &&
        copy_output(buffer, arguments, &action->arguments);
}
#endif
