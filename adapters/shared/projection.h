#ifndef MU_PROJECTION_H
#define MU_PROJECTION_H
#include "mu_adapter.h"
#include "yyjson.h"

/** @file projection.h
 * @brief Bounded public-evidence encoding, shared by native model protocols.
 */

/** @brief Check a model generation before any transport or private publication.
 * @param[in] input Borrowed model input with readable context/spans.
 * @param[in] generation Last committed generation, initially zero.
 * @return -1 for invalid generation/input, 0 for same-generation append, 1 for
 * a validated rebuild. Does not allocate, mutate or perform I/O.
 */
int mu_projection_transition(const mu_model_input_t *input, size_t generation);

/** @brief Encode derived memory and public records as untrusted historical data.
 * Does not fabricate native tool calls, results, signatures or policy messages.
 * @param[in,out] doc Non-NULL caller-owned bounded JSON document.
 * @param[in] allocator Non-NULL bounded allocator whose lifetime covers the call/output.
 * @param[in] input Valid rebuilt input, with complete groups and source indices.
 * @return Encoded text allocated from allocator, or NULL for malformed data or
 * capacity/encoding failure. Borrow valid until allocator is released; no I/O.
 */
char *mu_projection_text(yyjson_mut_doc *doc, const yyjson_alc *allocator, const mu_model_input_t *input);

#endif
