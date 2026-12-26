#ifndef MU_SKILLS_H
#define MU_SKILLS_H
#include "environment.h"
typedef struct mu_skills mu_skills_t;
#define MU_SKILL_MANUAL "SKILL.md"

/** @file skills.h
 * @brief Explicitly enabled directories of instructions. No script execution
 * or additional permission is implied by any part of a skill.
 */
#define MU_SKILL_ID 73u /**< project: prefix, name and terminator. */
/** Discover metadata in opted-in directories only. Pin the roots and
 * retain names, descriptions and source, never scripts or body text.
 * Borrow workspace and personal through close. All operations
 * are serialized. Returns NULL on success. On failure *out is NULL. */
const char *mu_skills_open(const char *workspace, const mu_workspace_id_t *id, int project, const char *personal,
                           const mu_cancel_t *cancel, mu_skills_t **out);
/** Release one owner, NULL allowed. */
void mu_skills_close(mu_skills_t *s);
/** Serialize catalog metadata and optionally one selected skill into an
 * owned JSON object for USER. Validate again when loading selected text.
 * On success return NULL and transfer a string to the caller (free).
 * On failure return a static diagnostic and leave *out NULL. */
const char *mu_skills_context(mu_skills_t *s, const char *selection, const mu_cancel_t *cancel, char **out);
/** Return escaped discovery diagnostics or an empty string. Borrow until close. */
const char *mu_skills_warnings(const mu_skills_t *s);
/** Render local directory grants, warnings and available names, or one
 * explicitly selected body. Return NULL or a static error, ignoring output
 * on failure. buffer is caller-owned; capacity includes the terminator. */
const char *mu_skills_show(mu_skills_t *s, const char *name, const mu_cancel_t *cancel, char *buffer, size_t capacity);
/** Load one explicitly requested document under the active catalog policy.
 * Copy the material into the supplied byte span, activating the skill only
 * on success. A diagnostic leaves size zero. No script execution. */
const char *mu_skills_material(mu_skills_t *s, const char *id, const char *file,
    const mu_cancel_t *cancel, char *buffer, size_t capacity, size_t *size);
#endif
