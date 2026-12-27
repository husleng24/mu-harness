#ifndef MU_VISION_H
#define MU_VISION_H
#include "shared/projection.h"
/** @file vision.h
 * @brief Native request encoding for session USER images.
 */
typedef enum {
    MU_IMAGE_RESPONSES, MU_IMAGE_MESSAGES, MU_IMAGE_CHAT, MU_IMAGE_GEMINI
} mu_image_format_t;
/** Open request scratch and stage a private copy of a new validated PNG.
 * The sender must already have verified that this model accepts images.
 * Empty attachment preserves text-only behavior. Close the writer and
 * commit/discard the projection even on partial failure. No publication. */
int mu_vision_open(mu_json_writer_t *writer, mu_projection_t *projection,
                   const mu_model_input_t *input, mu_image_format_t format);
/** Encode the completed native request, expanding private images on a copy
 * of its message array. Call once after projection_begin and native append.
 * The original messages stay text-only for response processing and commit.
 * Returns writer-owned text until writer close, NULL on failure. If supplied,
 * capacity is set only when the encoded non-image budget exceeded limit. */
const char *mu_vision_encode(mu_json_writer_t *writer, mu_projection_t *projection,
    yyjson_mut_val *root, mu_image_format_t format, size_t limit, int *capacity);
#endif
