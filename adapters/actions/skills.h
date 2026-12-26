#ifndef MU_SKILL_ACTION_H
#define MU_SKILL_ACTION_H
#include "local_tools.h"

/** Nonzero for invalid load_skill arguments. No I/O or activation. */
int mu_skills_validate(const mu_action_t *action);
/** Read SKILL.md or an activated skill's references/ file. The output
 * borrows buffer (MU_LOCAL_OUTPUT_CAP bytes) or static diagnostic text. */
void mu_skills_execute(mu_skills_t *s, const mu_request_t *r, const mu_cancel_t *cancel,
                       char *buffer, mu_tool_output_t *out);
#endif
