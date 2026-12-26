#include "candidate.h"
#include "actions/local_internal.h"
#include "shared/text.h"
#include <stdlib.h>
#include <string.h>
#include <strings.h>

/* Only the coding application has access to the oracle and destination. */
enum { LEAF = 256, TRANSFER = 16384 };
struct mu_candidate {
    mu_stage_t *stage;
    char root[MU_WORKSPACE_PATH_CAP], output[LEAF], destination[MU_WORKSPACE_PATH_CAP], reference[LEAF];
    mu_workspace_id_t identity, target;
    int reviewed, attempted;
    char expected[TRANSFER + 1], checked[TRANSFER + 1];
    mu_files_t *publisher;
};

static const char conflict[] = "Delivery target exists or is inaccessible. No overwrite";
static const char changed[] = "Local reference or delivery directory changed";
int mu_candidate_valid(const mu_candidate_config_t *config)
{
    if (!config || !mu_stage_leaf(config->output) || !strcasecmp(config->output, "AGENTS.md")) return 0;
    if (!config->destination) return !config->reference;
    return config->destination[0] == '/' && strlen(config->destination) < MU_WORKSPACE_PATH_CAP &&
        mu_local_path(config->destination + 1) && mu_stage_leaf(config->reference) &&
        strcasecmp(config->output, config->reference) != 0;
}
static int same(mu_workspace_id_t a, mu_workspace_id_t b)
{
    return a.device == b.device && a.inode == b.inode;
}
mu_stage_t *mu_candidate_stage(mu_candidate_t *c) { return c->stage; }
const char *mu_candidate_output(const mu_candidate_t *c) { return mu_stage_output(c->stage); }
const char *mu_candidate_check(mu_candidate_t *c, const mu_cancel_t *cancel)
{
    return mu_stage_check(c->stage, cancel);
}

static int absent(const mu_candidate_t *c, const mu_cancel_t *cancel)
{
    char byte;
    size_t n;
    const char *error;
    return mu_workspace_read_bytes(c->destination, &c->target, c->output, cancel, &byte, 1, &n, NULL, &error)
        == MU_WORKSPACE_MISSING;
}
int mu_candidate_close(mu_candidate_t *c)
{
    if (!c) return 0;
    if (c->publisher && mu_files_close(c->publisher)) return 1;
    c->publisher = NULL;
    if (mu_stage_close(c->stage)) return 1;
    free(c);
    return 0;
}
mu_candidate_t *mu_candidate_open(const char *root, const mu_workspace_id_t *id,
    const mu_candidate_config_t *config, const mu_cancel_t *cancel, const char **error)
{
    mu_candidate_t *c;
    const char *why;
    size_t size;
    *error = "Invalid isolated output name, workspace or delivery selection";
    if (!mu_candidate_valid(config)) return NULL;
    *error = "Cannot reserve candidate input snapshots";
    c = calloc(1, sizeof(*c));
    if (!c) return NULL;
    c->stage = mu_stage_open(root, id, config->output, cancel, error);
    if (!c->stage) { free(c); return NULL; }
    c->identity = *id;
    strcpy(c->root, root);
    strcpy(c->output, config->output);
    if (config->destination) {
        strcpy(c->destination, config->destination);
        strcpy(c->reference, config->reference);
        *error = "Require a separate delivery directory and a complete local text reference";
        if (mu_workspace_read_text(c->destination, NULL, c->reference, cancel, c->expected, sizeof(c->expected),
            &size, &c->target, &why) != MU_WORKSPACE_OK || same(c->identity, c->target)) goto fail;
        *error = conflict;
        if (!absent(c, cancel)) goto fail;
    }
    *error = NULL;
    return c;
fail:
    if (mu_stage_close(c->stage)) {
        *error = "Candidate lease cleanup failed";
        (void)mu_stage_close(c->stage);
    }
    free(c);
    return NULL;
}

/* Every pass samples the whole input set and both sides of the comparison.
 * Only the freshly checked candidate is a publication source. The reference
 * never supplies missing output and never enters an action or observation. */
static const char *verify(mu_candidate_t *c, const mu_cancel_t *cancel, int delivered)
{
    char local[TRANSFER + 1];
    size_t n;
    const char *error = mu_candidate_check(c, cancel);
    if (error) return error;
    if (mu_workspace_read_text(c->destination, &c->target, c->reference, cancel, local, sizeof(local),
                               &n, NULL, &error) != MU_WORKSPACE_OK || strcmp(local, c->expected)) return changed;
    if (mu_workspace_read_text(c->root, &c->identity, c->output, cancel, c->checked, sizeof(c->checked),
                               &n, NULL, &error) != MU_WORKSPACE_OK) return "candidate_check=UNKNOWN (missing or incomplete text)";
    if (strcmp(c->checked, c->expected)) return "candidate_check=FAIL";
    if (!delivered) return absent(c, cancel) ? NULL : conflict;
    if (mu_workspace_read_text(c->destination, &c->target, c->output, cancel, local, sizeof(local),
                               &n, NULL, &error) != MU_WORKSPACE_OK) return "final_check=UNKNOWN";
    return strcmp(local, c->expected) ? "final_check=FAIL" : NULL;
}
const char *mu_candidate_review(mu_candidate_t *c, const mu_cancel_t *cancel, char *text, size_t capacity)
{
    mu_text_t note = {text, 0, capacity, 0};
    const char *error;
    c->reviewed = 0;
    if (c->attempted || !*c->destination || !text || !capacity) return "No delivery available";
    error = verify(c, cancel, 0);
    if (error) return error;
    mu_text_add(&note, "candidate_check=PASS   Create ");
    mu_text_quote(&note, c->output);
    mu_text_add(&note, " in ");
    mu_text_quote(&note, c->destination);
    mu_text_add(&note, "\nLocal reference ");
    mu_text_quote(&note, c->reference);
    mu_text_add(&note, "   Complete new text (escaped bytes)\n");
    mu_text_quote(&note, c->checked);
    mu_text_add(&note, "\n");
    if (note.failed) return "Cannot display complete delivery preview";
    c->reviewed = 1;
    return NULL;
}
const char *mu_candidate_accept(mu_candidate_t *c, const mu_cancel_t *cancel, char *text, size_t capacity)
{
    const char *error;
    mu_tool_output_t out = {0};
    mu_install_t op = {c->output, NULL, c->checked};
    if (text && capacity) *text = 0;
    if (!c->reviewed) return "No pending delivery preview";
    c->reviewed = 0;
    c->attempted = 1;
    if (!text || capacity <= MU_LOCAL_OUTPUT_CAP) return "Cannot reserve delivery receipt";
    error = verify(c, cancel, 0);
    if (error) return error;
    /* The complete reviewed bytes equal the immutable pinned image. Never
     * reopen a mutable path as the source after the final comparison. NULL
     * preimage requires exclusive creation even if the name races this call. */
    if (mu_files_open(&(mu_environment_config_t){.workspace=c->destination, .identity=&c->target, .write=1}, &c->publisher)) return changed;
    if (mu_files_install(c->publisher, &op, cancel, &out, NULL)) return "Delivery receipt unavailable. Inspect target";
    memcpy(text, out.output.data, out.output.size);
    text[out.output.size] = 0;
    if (out.status != MU_ACTION_OK) return "Delivery unconfirmed. Inspect target and receipt";
    return verify(c, cancel, 1);
}
