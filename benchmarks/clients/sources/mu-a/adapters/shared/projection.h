#ifndef MU_PROJECTION_H
#define MU_PROJECTION_H
#include "mu_adapter.h"
#include "json.h"
#include "image_limits.h"

/** @file projection.h
 * @brief Bounded public-evidence encoding, shared by native model protocols.
 */

/** Scratch bytes for one native request, response and history serialization. */
#define MU_PROJECTION_WORKSPACE (8u * 1024u * 1024u)

/** Position of a private native history in the selected public context. */
typedef struct {
    size_t generation; /**< Public context generation used by this history. */
    size_t index; /**< First unconsumed public record. */
    size_t run_id; /**< Run that produced the last decision. */
    size_t model_id; /**< Request within that Run. */
    size_t calls; /**< Number of public actions awaiting observations. */
} mu_projection_cursor_t;
/** Private image linked to a native message until discard or instance close. */
typedef struct {
    size_t message; /**< Position in the append-only native array, independent of request IDs. */
    size_t size; /**< Base64 bytes, excluding JSON quotes and Data URL prefix. */
    char *literal; /**< Owned, generated quoted base64 value, never caller-supplied JSON. */
} mu_native_image_t;
/** Per-instance state, initially zero. Native bytes and ID mappings remain in
 * the protocol. Only commit advances the slot and its corresponding cursor. */
typedef struct {
    mu_projection_cursor_t cursor[2]; /**< One cursor per native history buffer. */
    unsigned current; /**< Index of the committed native buffer. */
    int prepared; /**< Candidate history and cursor are valid. */
    size_t images; /**< Committed prefix. The next slot may be staged. */
    mu_native_image_t image[MU_IMAGE_COUNT]; /**< Private model payloads, separate from textual history. */
} mu_projection_t;
/** One USER (possibly with rebuild evidence) or a complete result batch
 * followed by an optional same-Run user instruction. */
typedef struct {
    yyjson_mut_val *messages; /**< New array or deep copy of committed native history. */
    int fresh; /**< Only a fresh array needs native policy messages. */
    const mu_record_t *user; /**< Borrowed initial or follow-up USER, otherwise NULL. */
    const char *evidence; /**< Writer-owned projection text, only on rebuild. */
    mu_context_t observations; /**< Borrowed complete batch, in source order. */
    mu_bytes_t steering; /**< Borrowed user input after the entire batch, empty if absent. */
} mu_projection_delta_t;
/** Check generation, Run and call association before transport. No private
 * publication. The returned delta borrows input and writer until prepare ends.
 * @param[in,out] writer Open scratch writer.
 * @param[in] projection Committed state, no outstanding preparation.
 * @param[in] input Model input, borrowed for this prepare only.
 * @param[in] request_id Model request this projection is for.
 * @param[in] history Current NUL-terminated native JSON array; ignored on reset.
 * @param[in] limit History byte bound, excluding the terminator.
 * @param[out] delta Use only on success.
 * @return Nonzero on success, zero on invalid context/history or capacity failure.
 */
int mu_projection_begin(mu_json_writer_t *writer, const mu_projection_t *projection,
                        const mu_model_input_t *input, size_t request_id, const char *history, size_t limit,
                        mu_projection_delta_t *delta);
/** Encode one validated observation as a status/output object in the writer pool.
 * @param[in,out] writer Open bounded writer for the result.
 * @param[in] record Validated observation belonging to this call batch.
 * @return Writer-owned object or NULL on failure. No native ID is invented.
 */
yyjson_mut_val *mu_projection_result(mu_json_writer_t *writer, const mu_record_t *record);
/** Same as mu_projection_result, serialized for native text result fields.
 * @param[in,out] writer Open bounded writer for the serialized value.
 * @param[in] record Validated observation belonging to this call batch.
 * @return Writer-owned string or NULL on failure.
 */
const char *mu_projection_result_text(mu_json_writer_t *writer, const mu_record_t *record);
/** Stage the cursor for a successfully serialized native candidate. Input and
 * output are borrowed only for the call; no allocation or publication occurs.
 * @param[in,out] projection Exclusive owner of the candidate cursor.
 * @param[in] input Same nonempty public context used for preparation.
 * @param[in] output Decision corresponding to the serialized candidate.
 * @return Nonzero on success, zero on record count overflow.
 */
int mu_projection_stage(mu_projection_t *projection, const mu_model_input_t *input, const mu_model_output_t *output);
/** Publish the staged buffer and cursor without I/O or allocation.
 * @param[in,out] projection Instance completing its pending preparation.
 * @return Nonzero if the protocol must also publish its prepared native IDs;
 * zero for a normalized failure without a candidate.
 */
int mu_projection_commit(mu_projection_t *projection);
/** Drop only a pending candidate. Safe after partial preparation.
 * @param[in,out] projection Exclusive owner. Releases any staged image.
 */
void mu_projection_discard(mu_projection_t *projection);
/** Release all committed and pending private images before freeing the instance.
 * @param[in,out] projection Exclusive owner, reset to zero on return.
 */
void mu_projection_close(mu_projection_t *projection);

/** @brief Encode derived memory and public records as untrusted historical data.
 * Does not fabricate native tool calls, results, signatures or policy messages.
 * @param[in,out] doc Non-NULL caller-owned bounded JSON document.
 * @param[in] allocator Non-NULL bounded allocator whose lifetime covers the call/output.
 * @param[in] input Valid rebuilt input, with complete groups and source indices.
 * @return Encoded text allocated from allocator, or NULL for malformed data or
 * capacity/encoding failure. Borrow valid until allocator is released; no I/O.
 */
char *mu_projection_text(yyjson_mut_doc *doc, const yyjson_alc *allocator, const mu_model_input_t *input);

/** @brief Encode all public records before a retained suffix as untrusted progress.
 * @param[in,out] doc Caller-owned bounded JSON document.
 * @param[in] allocator Bounded allocator covering the document and returned text.
 * @param[in] source Original USER and complete groups, including any restored prefix.
 * @param[in] cut Absolute first retained index; both prefix and suffix must contain groups.
 * @return Allocator-owned NUL-terminated JSON, or NULL for invalid data, encoding
 * or capacity failure. The source is call-borrowed; no I/O or mutation of it occurs.
 */
char *mu_projection_progress(yyjson_mut_doc *doc, const yyjson_alc *allocator,
                             const mu_context_t *source, size_t cut);

#endif
