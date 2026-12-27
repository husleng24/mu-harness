#include "json.h"
#include <stdlib.h>
#include <string.h>

int mu_json_writer_open(mu_json_writer_t *writer, size_t bytes)
{
    *writer = (mu_json_writer_t){0};
    writer->memory = malloc(bytes);
    if (!writer->memory || !yyjson_alc_pool_init(&writer->allocator, writer->memory, bytes)) return 0;
    writer->doc = yyjson_mut_doc_new(&writer->allocator);
    return writer->doc != NULL;
}
void mu_json_writer_close(mu_json_writer_t *writer)
{
    if (writer->doc) yyjson_mut_doc_free(writer->doc);
    free(writer->memory);
    *writer = (mu_json_writer_t){0};
}
int mu_json_write(mu_json_writer_t *writer, yyjson_mut_val *value, char *out, size_t capacity)
{
    size_t size;
    char *encoded = yyjson_mut_val_write_opts(value, 0, &writer->allocator, &size, NULL);
    if (!encoded || size >= capacity) return 0;
    memcpy(out, encoded, size + 1);
    return 1;
}

int mu_json_read(mu_json_t *json, const void *text, size_t size, size_t limit)
{
    yyjson_alc allocator;
    size_t capacity;
    *json = (mu_json_t){0};
    if (text == NULL || size == 0 || size > limit) return 0;
    capacity = yyjson_read_max_memory_usage(size, 0);
    if (capacity == 0 || (json->memory = malloc(capacity)) == NULL) return 0;
    if (!yyjson_alc_pool_init(&allocator, json->memory, capacity)) return 0;
    json->doc = yyjson_read_opts((char *)text, size, 0, &allocator, NULL);
    return json->doc != NULL;
}
void mu_json_close(mu_json_t *json)
{
    if (json->doc != NULL) yyjson_doc_free(json->doc);
    free(json->memory);
    *json = (mu_json_t){0};
}
const char *mu_json_string(yyjson_val *value)
{
    const char *text = yyjson_get_str(value);
    return text != NULL && strlen(text) == yyjson_get_len(value) ? text : NULL;
}
static int tree(yyjson_val *value, unsigned depth)
{
    yyjson_val *key, *child;
    size_t i, count;
    if (value == NULL || depth == 0) return 0;
    if (yyjson_is_str(value)) return mu_json_string(value) != NULL;
    if (yyjson_is_obj(value)) {
        if (!mu_json_object(value)) return 0;
        yyjson_obj_foreach(value, i, count, key, child) {
            (void)key;
            if (!tree(child, depth - 1)) return 0;
        }
    } else if (yyjson_is_arr(value)) {
        yyjson_arr_foreach(value, i, count, child) if (!tree(child, depth - 1)) return 0;
    }
    return 1;
}
int mu_json_tree(yyjson_val *value) { return tree(value, 64); }
int mu_json_object(yyjson_val *value)
{
    size_t i, j, count = yyjson_obj_size(value);
    yyjson_val *key, *child;
    const char *keys[64];
    if (!yyjson_is_obj(value) || count > 64) return 0;
    yyjson_obj_foreach(value, i, count, key, child) {
        (void)child;
        keys[i] = mu_json_string(key);
        if (keys[i] == NULL) return 0;
        for (j = 0; j < i; ++j) if (strcmp(keys[j], keys[i]) == 0) return 0;
    }
    return 1;
}
