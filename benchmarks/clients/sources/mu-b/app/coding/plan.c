#include "plan.h"
#include "shared/json.h"
#include "shared/text.h"
#include "workspace/snapshot.h"
#include <stdlib.h>
#include <string.h>

#define PROPOSAL_CAP 16384u

void mu_plan_clear(mu_plan_t *p)
{
    free(p->proposal); free(p->accepted);
    *p = (mu_plan_t){0};
}

int mu_plan_begin(mu_plan_t *p, const char *goal, size_t previous)
{
    if (p->executing || previous == SIZE_MAX || p->revision == SIZE_MAX) return 0;
    if (goal) {
        if (!*goal || strlen(goal) > MU_CONTEXT_TASK_CAP) return 0;
        mu_plan_clear(p);
        strcpy(p->goal, goal);
        p->revision = previous;
    }
    if (!*p->goal) return 0;
    free(p->proposal); p->proposal = NULL;
    free(p->accepted); p->accepted = NULL;
    p->extra = 0;
    ++p->revision;
    return 1;
}

int mu_plan_resume(mu_plan_t *p, const char *history, size_t previous)
{
    mu_json_t json = {0};
    int ok = 0;
    if (mu_json_read(&json, history, strlen(history), MU_CONTEXT_ATTACHMENT_CAP)) {
        yyjson_val *rows = yyjson_obj_get(yyjson_doc_get_root(json.doc), "records");
        yyjson_val *row = yyjson_arr_get_first(rows);
        const char *goal = mu_json_string(yyjson_obj_get(row, "body"));
        ok = goal && yyjson_equals_str(yyjson_obj_get(row, "kind"), "user") && mu_plan_begin(p, goal, previous);
    }
    mu_json_close(&json);
    return ok;
}

static int list(yyjson_val *array, int paths, int required)
{
    yyjson_val *item;
    size_t i, n;
    if (!yyjson_is_arr(array) || (required && !yyjson_arr_size(array)) || yyjson_arr_size(array) > 64) return 0;
    yyjson_arr_foreach(array, i, n, item) {
        const char *text = mu_json_string(item);
        if (!text || !text[strspn(text, " \n\t\r")]) return 0;
        if (paths && (strlen(text) >= MU_WORKSPACE_PATH_CAP || *text == '/' || text[strlen(text)-1] == '/' ||
            strstr(text, "//") || strpbrk(text, "\r\n"))) return 0;
    }
    return 1;
}

static int valid(yyjson_val *root)
{
    yyjson_val *calls = yyjson_obj_get(root, "requests");
    const char *risks = mu_json_string(yyjson_obj_get(root, "risks"));
    return mu_json_object(root) && mu_json_tree(root) && yyjson_obj_size(root) == 7 &&
        list(yyjson_obj_get(root, "steps"), 0, 1) && list(yyjson_obj_get(root, "paths"), 1, 0) &&
        list(yyjson_obj_get(root, "checks"), 0, 1) && list(yyjson_obj_get(root, "permissions"), 0, 0) &&
        list(yyjson_obj_get(root, "parallel"), 0, 0) && risks && risks[strspn(risks, " \r\n\t")] &&
        yyjson_is_uint(calls) && yyjson_get_uint(calls) && yyjson_get_uint(calls) <= SIZE_MAX;
}

const char *mu_plan_capture(mu_plan_t *p, const mu_context_t *context)
{
    const mu_record_t *last;
    mu_json_t json = {0};
    mu_bytes_t answer;
    int ok;
    if (p->executing || p->accepted || !p->revision) return "No editable plan";
    free(p->proposal); p->proposal = NULL;
    if (!context || !context->count || (last = &context->records[context->count-1])->kind != MU_RECORD_DECISION ||
        last->data.decision.kind != MU_DECISION_COMPLETE) return "Plan incomplete. Revise or discard";
    answer = last->data.decision.text;
    ok = mu_json_read(&json, answer.data, answer.size, PROPOSAL_CAP) && valid(yyjson_doc_get_root(json.doc));
    mu_json_close(&json);
    if (!ok) return "Invalid plan. Use /plan revise to request the required JSON fields";
    p->proposal = malloc(answer.size + 1);
    if (!p->proposal) return "Cannot store proposal";
    memcpy(p->proposal, answer.data, answer.size);
    p->proposal[answer.size] = 0;
    return NULL;
}

const char *mu_plan_accept(mu_plan_t *p)
{
    yyjson_mut_doc *doc;
    yyjson_mut_val *root;
    if (!p->proposal || p->executing || p->accepted) return "Review a new completed proposal before accepting";
    doc = yyjson_mut_doc_new(NULL);
    if (doc) {
        root = yyjson_mut_obj(doc);
        if (root && yyjson_mut_obj_add_str(doc, root, "mode", "execute") &&
            yyjson_mut_obj_add_uint(doc, root, "revision", p->revision) &&
            yyjson_mut_obj_add_str(doc, root, "goal", p->goal) &&
            yyjson_mut_obj_add_val(doc, root, "proposal", yyjson_mut_raw(doc, p->proposal)))
            p->accepted = yyjson_mut_val_write(root, 0, NULL);
        yyjson_mut_doc_free(doc);
    }
    return p->accepted ? NULL : "Cannot freeze this revision";
}

const char *mu_plan_show(const mu_plan_t *p, mu_local_scope_t scope, mu_budget_t budget,
                         char *buffer, size_t capacity)
{
    mu_text_t out = {buffer, 0, capacity, 0};
    if (!p->revision) return "Use /plan GOAL in an empty task for a read-only proposal";
    mu_text_add(&out, "Plan revision %zu    %s\nGoal    %s\n", p->revision,
        p->executing ? "execution started" : p->accepted ? "accepted locally" : "read-only", p->goal);
    if (!p->proposal) mu_text_add(&out, "No valid proposal. Use /plan revise TEXT or /plan discard\n");
    else {
        mu_json_t json = {0};
        char *pretty = NULL;
        if (mu_json_read(&json, p->proposal, strlen(p->proposal), PROPOSAL_CAP))
            pretty = yyjson_write(json.doc, YYJSON_WRITE_PRETTY, NULL);
        mu_json_close(&json);
        if (!pretty) return "Cannot display proposal";
        mu_text_add(&out, "%s\n", pretty);
        free(pretty);
    }
    mu_text_add(&out, "Available on start    read%s%s%s%s\nEach effect still requires its own approval.\n",
        scope.search ? ", search" : "", scope.write ? ", write" : "", scope.exec ? ", commands" : "",
        scope.project_skills || scope.skills_dir ? ", skills" : "");
    if (budget.granted) {
        if (p->extra && !mu_budget_add(&budget, p->extra)) return "Request allowance overflow";
        mu_text_add(&out, "Requests    %zu remaining", mu_budget_left(budget));
        if (!p->executing)
            mu_text_add(&out, " including %zu staged    /plan add N before starting", p->extra);
        mu_text_add(&out, "\n");
    }
    if (p->proposal && !p->executing) mu_text_add(&out, "%s    /plan revise TEXT    /plan discard\n",
        p->accepted ? "/plan start" : "/plan accept");
    return out.failed ? "Plan display capacity exceeded" : NULL;
}

int mu_plan_expands(const mu_plan_t *p, mu_local_operation_t op, mu_bytes_t arguments)
{
    mu_json_t proposal = {0}, args = {0};
    int match = 0, permission = 0;
    if (!p || !p->accepted) return 0;
    if (op != MU_LOCAL_EDIT && op != MU_LOCAL_WRITE) return 1;
    if (mu_json_read(&proposal, p->proposal, strlen(p->proposal), PROPOSAL_CAP) &&
        mu_json_read(&args, arguments.data, arguments.size, MU_LOCAL_ARGUMENT_CAP)) {
        yyjson_val *root = yyjson_doc_get_root(proposal.doc), *value;
        yyjson_val *paths = yyjson_obj_get(root, "paths"), *access = yyjson_obj_get(root, "permissions");
        const char *path = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(args.doc), "path"));
        size_t i, n;
        if (path) yyjson_arr_foreach(paths, i, n, value) if (yyjson_equals_str(value, path)) match = 1;
        yyjson_arr_foreach(access, i, n, value) if (yyjson_equals_str(value, "write")) permission = 1;
    }
    mu_json_close(&args);
    mu_json_close(&proposal);
    return !(match && permission);
}
