/* Experiment-only selection for a single foreground task. The normal CLI
 * neither links this definition nor interprets the arm variable. */
#include "actions/local_tools.h"
#include <stdlib.h>
#include <string.h>

mu_tool_adapter_t mu_full_select(mu_local_selection_t *, mu_local_scope_t);

mu_tool_adapter_t mu_local_select(mu_local_selection_t *s, mu_local_scope_t scope)
{
    const char *arm = getenv("MU_TEST_ARM");
    mu_tool_adapter_t a = mu_full_select(s, scope);
    size_t i, used = 0;
    /* Refuse other configurations rather than silently widening a comparison.
     * Compact into the same per-selection storage, before any Host borrows it.
     * Removed names are NOT hidden entries that an unsolicited call can use. */
    if (!s->candidate || !scope.write || !scope.exec || !arm ||
        (strcmp(arm, "bash") && strcmp(arm, "read") && strcmp(arm, "edit")) ||
        a.tool_count != 5 || a.hidden_count || a.summary_only_count) abort();
    for (i = 0; i < a.tool_count; ++i) {
        mu_tool_spec_t item = a.tools[i];
        switch (mu_local_observed(item.name)) {
        case MU_LOCAL_PROCESS: {
            /* No arm offers log lookup or full native replacement. */
            static const unsigned char text[] =
                "Restricted Bash in .; single process, no network, pipes or fork. Use builtins or exec /bin/bash, /usr/bin/awk or /bin/cat. "
                "Read staged files; only isolated_output is writable. 5 CPU seconds, 256 KiB file. Approval per script. "
                "First 2048 bytes per stream. No delivery authority.";
            item.description = (mu_bytes_t){text, sizeof(text)-1};
            break;
        }
        case MU_LOCAL_READ:
            if (!strcmp(arm, "bash")) continue;
            break;
        case MU_LOCAL_EDIT: {
            static const unsigned char text[] =
                "Replace unique, disjoint old_text matches in the SAME original. A conflict blocks all edits. "
                "Check applied, durability and cleanup even on error.";
            if (strcmp(arm, "edit")) continue;
            item.description = (mu_bytes_t){text, sizeof(text)-1};
            break;
        }
        default: continue;
        }
        s->private_specs[used++] = item;
    }
    a.tool_count = used;
    return a;
}
