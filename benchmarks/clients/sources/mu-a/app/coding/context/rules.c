#include "rules.h"
#include "workspace/operations.h"
#include <stdlib.h>
#include <string.h>

#define RULE_TEXT 16384u
#define RULE_TOTAL 131072u
#define RULE_FILE "AGENTS.md"

typedef mu_rule_version_t version_t;
struct mu_rules {
    const char *workspace;
    const mu_workspace_id_t *identity;
    const mu_rule_view_t *view;
    size_t count, bytes;
    version_t entries[MU_DIRECTORY_RULE_CAP];
};
static char *copy(const char *value)
{
    char *out = malloc(strlen(value) + 1);
    return out ? strcpy(out, value) : NULL;
}
static void release(version_t *p)
{
    free(p->path);
    free(p->text);
}
void mu_rules_close(mu_rules_t *r)
{
    size_t i;
    if (!r) return;
    for (i = 0; i < r->count; ++i) release(&r->entries[i]);
    free(r);
}

mu_rules_t *mu_rules_open(const char *workspace, const mu_workspace_id_t *identity, const char *root,
                          const mu_rule_view_t *view)
{
    mu_rules_t *r;
    if (!workspace || !identity || (root && strlen(root) > RULE_TEXT)) return NULL;
    r = calloc(1, sizeof(*r));
    if (!r) return NULL;
    r->workspace = workspace;
    r->identity = identity;
    r->view = view;
    if (root) {
        r->count = 1;
        r->bytes = strlen(root);
        r->entries[0] = (version_t){copy(RULE_FILE), copy(root), 0};
        if (!r->entries[0].path || !r->entries[0].text) {
            mu_rules_close(r); return NULL;
        }
    }
    return r;
}

static version_t *find(mu_rules_t *r, const char *path)
{
    size_t i;
    for (i = 0; i < r->count; ++i)
        if (!strcmp(r->entries[i].path, path)) return &r->entries[i];
    return NULL;
}
static const char *check_path(mu_rules_t *r, const char *path, const char *target, size_t model,
                              const mu_cancel_t *cancel, mu_rule_updates_t *updates)
{
    static const char limit[] = "Directory rule capacity exceeded. Shorten or split AGENTS.md and read again.";
    const char *error, *content, *old;
    char data[RULE_TEXT + 1u];
    size_t size;
    version_t *next, *current = find(r, path);
    mu_workspace_result_t read = mu_workspace_read_text(r->workspace, r->identity, path, cancel,
        data, sizeof(data), &size, NULL, &error);
    if (read != MU_WORKSPACE_OK && read != MU_WORKSPACE_MISSING)
        return "Cannot verify AGENTS.md. Inspect workspace identity, permissions, links, size and encoding.";
    content = read == MU_WORKSPACE_OK ? data : NULL;
    old = current ? current->text : NULL;
    if (content == old || (old && content && !strcmp(content, old))) {
        /* Reading in an action batch cannot teach the model that issued
         * that same batch. Only a later decision can see the observation. */
        if (!updates && current && current->model == model)
            return "Read the new directory rules in the previous observation before proposing this action again.";
        /* The initial root remains in USER. After a cut, an older version
         * needs its exact source body, even when disk bytes never changed. */
        if (!current || !current->model || current->model == model || !r->view ||
            r->view->complete_prefix || current->model >= r->view->first_model ||
            (r->view->shown && r->view->shown(r->view->context, model, path, old))) return NULL;
        if (!updates)
            return "AGENTS.md is no longer visible. Read the target at offset 0 before proposing this action.";
        /* Keep the page budget on continuations and partial requests for
         * the source itself. A fragment cannot reestablish visibility. */
        if (!updates->read_prefix || (old && !strcmp(target, path) && updates->read_prefix < strlen(old)))
            return NULL;
    }
    if (!updates)
        return "New or changed AGENTS.md. Use read_file on the target or its directory's AGENTS.md, then reconsider.";
    if (updates->count == MU_DIRECTORY_RULE_CAP || (!current && ++updates->additions > MU_DIRECTORY_RULE_CAP - r->count) ||
        size > RULE_TEXT - updates->fresh) return limit;
    updates->bytes -= old ? strlen(old) : 0;
    if (size > RULE_TOTAL - updates->bytes) return limit;
    updates->bytes += size;
    updates->fresh += size;
    next = &updates->list[updates->count++];
    *next = (version_t){copy(path), content ? copy(content) : NULL, model};
    if (!next->path || (content && !next->text)) return "Cannot prepare directory rules";
    return NULL;
}

const char *mu_rules_inspect(mu_rules_t *r, const char *target, int command, size_t model,
    const mu_cancel_t *cancel, mu_rule_updates_t *updates)
{
    char path[MU_WORKSPACE_PATH_CAP];
    const char *at, *error;
    size_t depth = 0;
    if (!model || !target || strlen(target) >= sizeof(path) ||
        (!(command && !strcmp(target, ".")) && !mu_local_path(target)))
        return "Cannot verify the proposed rule scope";
    if (updates) updates->bytes = r->bytes;
    error = check_path(r, RULE_FILE, target, model, cancel, updates);
    if (error || !strcmp(target, ".")) return error;
    for (at = target; ; ++at) {
        size_t prefix;
        if (*at && *at != '/') continue;
        if (!*at && !command) break;
        prefix = (size_t)(at - target);
        if (++depth >= MU_DIRECTORY_RULE_CAP || prefix + 1 + sizeof(RULE_FILE) > sizeof(path))
            return "Directory rule path or depth exceeds capacity";
        memcpy(path, target, prefix);
        memcpy(path + prefix, "/" RULE_FILE, sizeof("/" RULE_FILE));
        error = check_path(r, path, target, model, cancel, updates);
        if (error || !*at) break;
    }
    return error;
}

void mu_rules_settle(mu_rules_t *r, mu_rule_updates_t *updates, int publish)
{
    size_t i;
    for (i = 0; i < updates->count; ++i) {
        version_t *next = &updates->list[i], *entry;
        if (!publish) { release(next); continue; }
        entry = find(r, next->path);
        if (entry) release(entry);
        else entry = &r->entries[r->count++];
        *entry = *next;
    }
    if (publish) r->bytes = updates->bytes;
    updates->count = 0;
}
