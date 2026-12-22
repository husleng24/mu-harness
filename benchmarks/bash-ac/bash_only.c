/* Linux experiment fixture, not a new production option. GNU ld wraps only
 * the candidate executable's local selection. The production libraries and
 * baseline executable are identical. Registration, not just visibility, is
 * reduced, so Host rejects undeclared native tools before their callbacks.
 * This deliberately depends on the pinned selection's private spec storage;
 * it is not a portable extension API or a change to the public contract. */
#include "tools/local_tools.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

mu_tool_adapter_t __real_mu_local_select(mu_local_selection_t *, mu_local_scope_t);
mu_tool_adapter_t __wrap_mu_local_select(mu_local_selection_t *selection, mu_local_scope_t scope);

mu_tool_adapter_t __wrap_mu_local_select(mu_local_selection_t *selection, mu_local_scope_t scope)
{
    static const unsigned char guide[] =
        "Bash with pipefail in . or a relative cwd. Approval per script. "
        "No sandbox, stdin or services. PATH=/usr/bin:/bin, locale C. Check exit. "
        "First 2048 bytes per stream, possible failure tail. Escaped bytes use \\\\ and \\xHH. "
        "This is the only tool; read_job and native file APIs are unavailable. "
        "Scenarios: discover paths with rg --files -g '*.py' src/; "
        "find literal text with rg -n -F -- 'text' src/; "
        "inspect a range with sed -n '120,200p' path. "
        "Modify files with Python or standard text tools: inspect current text, "
        "check replacement preconditions and preserve unrelated content. "
        "Run the project's check and distinguish its exit from goal completion. "
        "For large output, save it to .scratch/ or /tmp and inspect selected ranges "
        "rather than rerunning a changing command. Look up uncommon options as needed.";
    mu_tool_adapter_t adapter = __real_mu_local_select(selection, scope);
    size_t i;
    for (i = 0; i < adapter.tool_count; ++i) {
        mu_tool_spec_t spec = adapter.tools[i];
        if (spec.name.size == 4 && !memcmp(spec.name.data, "bash", 4)) {
            spec.description = (mu_bytes_t){guide, sizeof(guide) - 1};
            selection->private_specs[0] = spec;
            adapter.tool_count = 1;
            adapter.hidden_count = adapter.summary_only_count = 0;
            return adapter;
        }
    }
    /* A misassembled study must fail, never fall back to the full registry. */
    fputs("Bash-only fixture requires an execution grant\n", stderr);
    exit(2);
}
