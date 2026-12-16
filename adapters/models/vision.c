#include "vision.h"
#include <openssl/evp.h>
#include <stdlib.h>
#include <string.h>

/* Both the prefix and the RFC 4648 alphabet contain no JSON metacharacters.
 * Quoting this generated value once lets yyjson copy it as raw JSON without
 * reserving six escape bytes per already encoded character. */
static int encode_png(mu_native_image_t *image, mu_bytes_t png, int url)
{
    static const unsigned char signature[] = {137, 80, 78, 71, 13, 10, 26, 10};
    static const char prefix[] = "data:image/png;base64,";
    size_t head = url ? sizeof(prefix) - 1 : 0;
    int n;
    if (!png.data || png.size < sizeof(signature) || png.size > MU_IMAGE_BYTES ||
        memcmp(png.data, signature, sizeof(signature))) return 0;
    image->size = 4 * ((png.size + 2) / 3);
    image->literal = malloc(head + image->size + 3);
    if (!image->literal) return 0;
    image->literal[0] = '"';
    memcpy(image->literal + 1, prefix, head);
    n = EVP_EncodeBlock((unsigned char *)image->literal + 1 + head, png.data, (int)png.size);
    if (n < 0 || (size_t)n != image->size) return 0;
    image->literal[head + image->size + 1] = '"';
    image->literal[head + image->size + 2] = 0;
    return 1;
}

static size_t image_bytes(const mu_projection_t *p)
{
    size_t i, size = 0;
    for (i = 0; i < MU_IMAGE_COUNT && p->image[i].literal; ++i) size += p->image[i].size;
    return size;
}

int mu_vision_open(mu_json_writer_t *w, mu_projection_t *p, const mu_model_input_t *input, mu_image_format_t format)
{
    if (!input || p->prepared || (p->images < MU_IMAGE_COUNT && p->image[p->images].literal)) return 0;
    if (input->user_attachment.size) {
        if (p->images >= MU_IMAGE_COUNT || !encode_png(p->image + p->images, input->user_attachment,
            format == MU_IMAGE_RESPONSES || format == MU_IMAGE_CHAT)) return 0;
    }
    /* The writer can retain geometrically grown buffers. This allowance
     * scales only with the actual encoded data of at most four images. */
    return mu_json_writer_open(w, MU_PROJECTION_WORKSPACE + 4 * image_bytes(p));
}

static int attach(yyjson_mut_doc *d, yyjson_mut_val *user, const char *literal, mu_image_format_t format)
{
    yyjson_mut_val *image = yyjson_mut_obj(d), *source = yyjson_mut_obj(d);
    yyjson_mut_val *data = yyjson_mut_raw(d, literal), *parts;
    if (!yyjson_mut_equals_str(yyjson_mut_obj_get(user, "role"), "user") || !image || !source || !data) return 0;
    if (format == MU_IMAGE_GEMINI) {
        parts = yyjson_mut_obj_get(user, "parts");
        if (!yyjson_mut_obj_add_str(d, source, "mimeType", "image/png") ||
            !yyjson_mut_obj_add_val(d, source, "data", data) ||
            !yyjson_mut_obj_add_val(d, image, "inlineData", source)) return 0;
    } else {
        yyjson_mut_val *text = yyjson_mut_obj(d), *value = yyjson_mut_obj_remove_key(user, "content");
        parts = yyjson_mut_arr(d);
        if (!yyjson_mut_is_str(value) || !text || !parts ||
            !yyjson_mut_obj_add_str(d, text, "type", format == MU_IMAGE_RESPONSES ? "input_text" : "text") ||
            !yyjson_mut_obj_add_val(d, text, "text", value) || !yyjson_mut_arr_append(parts, text) ||
            !yyjson_mut_obj_add_val(d, user, "content", parts)) return 0;
        if (format == MU_IMAGE_MESSAGES) {
            if (!yyjson_mut_obj_add_str(d, image, "type", "image") ||
                !yyjson_mut_obj_add_str(d, source, "type", "base64") ||
                !yyjson_mut_obj_add_str(d, source, "media_type", "image/png") ||
                !yyjson_mut_obj_add_val(d, source, "data", data) ||
                !yyjson_mut_obj_add_val(d, image, "source", source)) return 0;
        } else {
            if (format == MU_IMAGE_CHAT && !yyjson_mut_obj_add_val(d, source, "url", data)) return 0;
            if (!yyjson_mut_obj_add_str(d, image, "type", format == MU_IMAGE_CHAT ? "image_url" : "input_image") ||
                !yyjson_mut_obj_add_val(d, image, "image_url", format == MU_IMAGE_CHAT ? source : data)) return 0;
        }
    }
    return yyjson_mut_arr_size(parts) == 1 && yyjson_mut_arr_append(parts, image);
}

const char *mu_vision_encode(mu_json_writer_t *w, mu_projection_t *p, yyjson_mut_val *root,
    mu_image_format_t format, size_t limit, int *capacity)
{
    size_t i, size, extra = image_bytes(p);
    const char *body;
    if (extra) {
        const char *key = format == MU_IMAGE_GEMINI ? "contents" : format == MU_IMAGE_RESPONSES ? "input" : "messages";
        yyjson_mut_val *original = yyjson_mut_obj_remove_key(root, key);
        yyjson_mut_val *messages = yyjson_mut_val_mut_copy(w->doc, original);
        if (!yyjson_mut_arr_size(messages) || !yyjson_mut_obj_add_val(w->doc, root, key, messages)) return NULL;
        for (i = 0; i < MU_IMAGE_COUNT && p->image[i].literal; ++i) {
            mu_native_image_t *im = p->image + i;
            /* A validated new USER is always the final native item. Never
             * look for a marker inside user text or prior tool results. */
            if (i == p->images) im->message = yyjson_mut_arr_size(messages) - 1;
            if (!attach(w->doc, yyjson_mut_arr_get(messages, im->message), im->literal, format)) return NULL;
        }
    }
    body = yyjson_mut_val_write_opts(root, 0, &w->allocator, &size, NULL);
    if (body && size > limit + extra) {
        if (capacity) *capacity = 1;
        return NULL;
    }
    return body;
}
