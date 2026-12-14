#include "decimal.h"
#include "handoff.h"
#include "shared/json.h"
#include <stdlib.h>
#include <string.h>
#ifdef MU_WITH_STORE
#include "mu_knowledge.h"
#include <time.h>
#endif

void mu_tui_handoff_clear(mu_tui_handoff_t *h)
{
    free(h->json);
    *h = (mu_tui_handoff_t){0};
}

/* Do not send the workspace root, prompts or arguments to establish provenance.
 * Only the selected output may contain workspace data. Request numbers are
 * meaningful within a single source turn, never as replay handles. */
static char *encode(const mu_tui_setup_t *s, const mu_record_t *r, mu_bytes_t tool)
{
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *obj = yyjson_mut_obj(doc);
    mu_bytes_t output = r->data.observation.output;
    char *json = NULL;
    if (obj && yyjson_mut_obj_add_str(doc, obj, "source", "previous TUI observation") &&
        yyjson_mut_obj_add_str(doc, obj, "provider", s->demo ? "offline" : s->options.provider) &&
        yyjson_mut_obj_add_str(doc, obj, "model", s->demo ? "demo" : s->options.model) &&
        yyjson_mut_obj_add_uint(doc, obj, "turn", r->run_id) &&
        yyjson_mut_obj_add_uint(doc, obj, "request", r->request_id) &&
        yyjson_mut_obj_add_uint(doc, obj, "model_request", r->data.observation.model_request_id) &&
        yyjson_mut_obj_add_uint(doc, obj, "action", r->data.observation.action_id) &&
        yyjson_mut_obj_add_strn(doc, obj, "tool", (const char *)tool.data, tool.size) &&
        yyjson_mut_obj_add_str(doc, obj, "status", r->data.observation.status == MU_ACTION_OK ? "ok" : "error") &&
        yyjson_mut_obj_add_str(doc, obj, "coverage", "one historical result only; recheck current state") &&
        yyjson_mut_obj_add_strn(doc, obj, "output", (const char *)output.data, output.size)) {
        yyjson_mut_doc_set_root(doc, obj);
        json = yyjson_mut_write(doc, 0, NULL);
    }
    yyjson_mut_doc_free(doc);
    return json;
}

static const char *select_result(mu_tui_handoff_t *h, const mu_tui_setup_t *s,
    mu_context_t context, size_t turn, size_t request)
{
    size_t i;
    for (i = 0; i < context.count; ++i) {
        const mu_record_t *r = &context.records[i];
        if (r->run_id != turn || r->kind != MU_RECORD_OBSERVATION || r->request_id != request) continue;
        if (r->data.observation.status == MU_ACTION_DENIED) break;
        while (i) {
            const mu_record_t *a = &context.records[--i];
            if (a->run_id != turn || a->kind == MU_RECORD_DECISION) break;
            if (a->kind != MU_RECORD_ACTION || a->request_id != r->data.observation.model_request_id ||
                a->data.action.id != r->data.observation.action_id) continue;
            if (mu_local_request(a->data.action.name, s->options.scope) == MU_LOCAL_UNAVAILABLE) break;
            h->json = encode(s, r, a->data.action.name);
            if (!h->json || strlen(h->json) > MU_CONTEXT_ATTACHMENT_CAP) {
                mu_tui_handoff_clear(h);
                return "Observation encoding failed or exceeded handoff capacity";
            }
            h->preview = 1;
            return NULL;
        }
        break;
    }
    return "No matching committed observation; inspect /activity for turn and request";
}

static char *next(char *p)
{
    char *space = p ? strchr(p, ' ') : NULL;
    if (space) *space++ = 0;
    return space;
}

#ifdef MU_WITH_STORE
static const char *save(const char *json, const mu_tui_setup_t *setup, char *key)
{
    char *version = next(key), *revision = next(version), *directory = next(revision);
    size_t expected;
    mu_store_t *store = NULL;
    mu_knowledge_result_t result;
    mu_knowledge_note_t note = {.text = json, .key = key, .version = version};
    time_t now = time(NULL);
    if (!directory || *directory != '/' || !*key || !*version || !mu_decimal(revision, &expected))
        return "Usage: /handoff save KEY VERSION REVISION /absolute/store";
    if (strlen(json) > 8192) return "Selection exceeds 8192-byte user note limit; nothing saved";
    if (now < 0 || (uintmax_t)now > SIZE_MAX ||
        mu_store_open_checked(directory, setup->workspace, &setup->identity, 0, &store))
        return "Cannot open enabled store for this workspace or obtain current time";
    /* The TUI has no journal record. This is user-accepted text, never a
     * reference to a similarly numbered observation in a CLI run. */
    result = mu_knowledge_save(store, expected, (size_t)now, &note);
    if (mu_store_close(store)) return "Store close failed; inspect keys before trying again";
    if (result == MU_KNOWLEDGE_OK) return "Saved user note locally; nothing sent";
    if (result == MU_KNOWLEDGE_CONFLICT) return "Revision conflict; inspect keys before trying again";
    if (result == MU_KNOWLEDGE_FULL) return "Knowledge quota reached; nothing evicted";
    return "Cannot confirm save; check store enablement, key, version and revision";
}
#endif

const char *mu_tui_handoff_command(mu_tui_handoff_t *h, char *args,
    const mu_tui_setup_t *s, const mu_tui_snapshot_t *v, int fresh, mu_turn_input_t *input)
{
    int preview = h->preview;
    int send = !strncmp(args, "send ", 5), store = !strncmp(args, "save ", 5);
    *input = (mu_turn_input_t){.text = send ? args + 5 : NULL};
    h->preview = 0;
    if (!strcmp(args, "clear")) { mu_tui_handoff_clear(h); return "Selection cleared"; }
    if (!fresh && (!v->done || v->cancelled || v->fault || !v->continuable))
        return "Handoff requires a completed session with successful cleanup";
    if (!mu_tui_workspace_current(s)) {
        mu_tui_handoff_clear(h);
        return "Workspace changed or inaccessible; selection cleared";
    }
    if (*args && !send && !store) {
        size_t turn, request;
        char *second = next(args);
        mu_tui_handoff_clear(h);
        if (!mu_decimal(args, &turn) || !mu_decimal(second, &request) || !turn || !request)
            return "Usage: /handoff TURN REQUEST | clear | send TASK | save KEY VERSION REVISION /store";
        return select_result(h, s, v->committed, turn, request);
    }
    if (!h->json) return "Select with /handoff TURN REQUEST after inspecting /activity";
    if (!*args) { h->preview = 1; return NULL; }
    if (send && !fresh) return "Use /new, confirm access and preview with /handoff first";
    if (!preview) return "Preview with /handoff before saving or sending";
    if (store) {
#ifdef MU_WITH_STORE
        return save(h->json, s, args + 5);
#else
        return "Saving requires a Store build; nothing saved";
#endif
    }
    if (!args[5]) return "Usage: /handoff send TASK";
    input->source = MU_INPUT_HANDOFF; input->attachment = h->json;
    return NULL;
}
