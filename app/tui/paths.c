#include "paths.h"
#include <string.h>

static int cancelled(void *context)
{
    const volatile sig_atomic_t *const *stop = context;
    return **stop != 0;
}
static char *fragment(char *draft)
{
    char *p, *last = NULL;
    if (*draft == '!' || *draft == '/') return NULL;
    for (p = draft; *p; ++p) {
        if (*p == '\n') last = NULL;
        if (*p == '@' && (p == draft || p[-1] == ' ' || p[-1] == '\n' || p[-1] == '\t')) last = p + 1;
    }
    return last;
}
const char *mu_tui_complete_path(mu_tui_paths_t *paths, mu_tui_menu_t *menu,
    mu_tui_editor_t *editor, const mu_tui_setup_t *setup, const volatile sig_atomic_t *stop)
{
    char draft[MU_CONTEXT_TASK_CAP + 1u], *start;
    const char *name;
    if (editor->cursor != editor->length || !mu_tui_editor_utf8(editor, draft) || !(start = fragment(draft)))
        return "Tab completes slash commands or a final @path prefix";
    if (!setup->options.allow_read) return "Path completion needs read permission";
    if (!mu_tui_workspace_current(setup)) return "Workspace changed or inaccessible";
    if (menu->kind != MU_MENU_PATHS || !menu->count) {
        mu_cancel_t cancel = {cancelled, &stop};
        mu_tui_editor_t check;
        size_t i;
        const char *error = mu_workspace_complete(setup->workspace, &setup->identity, start, &cancel, &paths->names);
        if (error) return error;
        *menu = (mu_tui_menu_t){.items = paths->choices, .kind = MU_MENU_PATHS};
        for (i = 0; i < paths->names.count; ++i) {
            name = paths->names.entries[i];
            /* Reject ambiguous markers too: the next Tab must extend the
             * very same path without remembering how the draft was edited. */
            if (strpbrk(name, "\r\n\t") || strstr(name, " @") || !mu_tui_editor_set(&check, name)) {
                paths->names.partial = 1;
                continue;
            }
            paths->choices[menu->count++] = (mu_tui_choice_t){name, ""};
        }
        if (!menu->count) return paths->names.partial ? "No insertable path; partial listing" : "No matching paths";
        if (paths->names.partial) menu->subject = "(partial)";
        if (menu->count > 1 || paths->names.partial) return NULL;
    }
    name = menu->items[menu->selected].text;
    *menu = (mu_tui_menu_t){0};
    if (strlen(name) > MU_CONTEXT_TASK_CAP - (size_t)(start - draft)) return "Path exceeds draft capacity; unchanged";
    strcpy(start, name);
    if (!mu_tui_editor_set(editor, draft)) return "Cannot insert path; unchanged";
    return "Path filled as text only; nothing sent";
}
