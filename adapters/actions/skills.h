#ifndef MU_SKILLS_H
#define MU_SKILLS_H
#include "local_tools.h"

/** @file skills.h
 * @brief Explicitly enabled directories of instructions. No script execution
 * or additional permission is implied by any part of a skill.
 */
#define MU_SKILL_ID 73u /**< project: prefix, name and terminator. */
/** Discover metadata in opted-in directories only. Pin the roots and
 * retain names, descriptions and source, never scripts or body text.
 * Borrow workspace and scope.skills_dir through close. All operations
 * are serialized. Returns NULL on success. On failure *out is NULL. */
const char *mu_skills_open(const char *workspace, const mu_workspace_id_t *id, mu_local_scope_t scope,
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
/** Nonzero for invalid load_skill arguments. No I/O or activation. */
int mu_skills_validate(const mu_action_t *action);
/** Read SKILL.md or an activated skill's references/ file. The output
 * borrows buffer (MU_LOCAL_OUTPUT_CAP bytes) or static diagnostic text. */
void mu_skills_execute(mu_skills_t *s, const mu_request_t *r, const mu_cancel_t *cancel,
                       char *buffer, mu_tool_output_t *out);
#endif
