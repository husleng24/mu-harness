#include "fake_adapters.h"

#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Private state deliberately overwrites prepared buffers on commit/close. A host
 * retaining borrowed adapter output instead of copying it fails the same tests.
 */
typedef struct {
    mu_fake_fixture_t *fixture;
    mu_action_t actions[MU_FAKE_ACTIONS];
    unsigned char name[16];
    unsigned char arguments[16];
    char text[128];
    int close_failed;
} fake_model_t;

typedef struct {
    mu_fake_fixture_t *fixture;
    char text[128];
    int close_failed;
} fake_tool_t;

static mu_bytes_t text_span(const char *text)
{
    mu_bytes_t span;
    span.data = (const unsigned char *)text;
    span.size = strlen(text);
    return span;
}

void mu_fake_init(mu_fake_fixture_t *fixture, int value)
{
    memset(fixture, 0, sizeof(*fixture));
    fixture->value = value;
    fixture->actions = 1;
}

static int model_open(void *configuration, void **state)
{
    mu_fake_fixture_t *fixture = configuration;
    fake_model_t *model;
    *state = NULL;
    if (fixture->model_open_failure || fixture->actions > MU_FAKE_ACTIONS) return 1;
    model = calloc(1, sizeof(*model));
    if (model == NULL) return 1;
    model->fixture = fixture;
    ++fixture->model_stats.opened;
    *state = model;
    return 0;
}

static int model_prepare(void *state, const mu_model_input_t *input,
                         const mu_tool_spec_t *tools, size_t tool_count,
                         const mu_request_t *request, const mu_cancel_t *cancel,
                         mu_model_output_t *output)
{
    const mu_context_t *context = input->context;
    fake_model_t *model = state;
    mu_fake_fixture_t *fixture = model->fixture;
    mu_fake_stats_t *stats = &fixture->model_stats;
    size_t i, observations = 0, required = 1;
    long sum = 1;
    int failed = 0, denied = 0, repeat = 0;
    (void)tools;
    stats->advertised = tool_count;
    (void)cancel;
    if (stats->id_count == MU_FAKE_TRACE) return 1;
    stats->ids[stats->id_count++] = request->id;
    if (input->user_attachment.size) return 1;
    ++stats->prepared;
    if (fixture->cancel_prepare) fixture->cancel = 1;
    if (fixture->prepare_failure) return 1;
    *output = (mu_model_output_t){0};
    output->request_id = fixture->wrong_model_id ? 0 : request->id;
    output->decision.kind = MU_DECISION_COMPLETE;
    if (fixture->model_failure) {
        output->decision.kind = MU_DECISION_FAILURE;
        output->text = text_span("model failed");
        return 0;
    }
    if (fixture->refuse) {
        output->decision.kind = MU_DECISION_REFUSE;
        output->text = text_span("refused");
        return 0;
    }
    /* Only a fresh trailing instruction applies. Choose the initial value
     * before arithmetic so an exact LONG_MAX total can be represented. */
    if (context->count && context->records[context->count - 1].kind == MU_RECORD_STEERING) {
        const mu_record_t *note = context->records + context->count - 1;
        mu_bytes_t input_text = note->data.user;
        if (note->request_id != request->id) return 1;
        if (input_text.size == 3 && !memcmp(input_text.data, "sum", 3)) sum = 0;
        if (input_text.size == 6 && !memcmp(input_text.data, "repeat", 6)) repeat = 1;
    }
    for (i = 0; i < context->count; ++i) {
        const mu_record_t *record = &context->records[i];
        /* "twice" asks for two new readings in this turn. Keep earlier
         * readings in the sum to expose accidental session resets. */
        if (record->kind == MU_RECORD_USER && record->data.user.size == 5 &&
            !memcmp(record->data.user.data, "twice", 5)) required = observations + 2;
        if (record->kind == MU_RECORD_OBSERVATION) {
            mu_bytes_t bytes = record->data.observation.output;
            char number[64], *end;
            long value;
            ++observations;
            if (record->data.observation.status == MU_ACTION_DENIED) { denied = 1; continue; }
            if (record->data.observation.status == MU_ACTION_ERROR) { failed = 1; continue; }
            if (bytes.size == 0 || bytes.size >= sizeof(number)) return 1;
            memcpy(number, bytes.data, bytes.size);
            number[bytes.size] = '\0';
            value = strtol(number, &end, 10);
            if (*end != '\0' || value < 0 || value > INT_MAX || value > LONG_MAX - sum) return 1;
            sum += value;
        }
    }
    if (fixture->direct) {
        output->text = text_span("direct answer");
    } else if (observations < required || repeat) {
        const char *name = fixture->unknown_tool ? "missing" : "lookup";
        const char *arguments = fixture->invalid_arguments ? "invalid" : "{}";
        memcpy(model->name, name, strlen(name));
        memcpy(model->arguments, arguments, strlen(arguments));
        for (i = 0; i < fixture->actions; ++i) {
            model->actions[i].id = i + 1;
            model->actions[i].name.data = model->name;
            model->actions[i].name.size = strlen(name);
            model->actions[i].arguments.data = model->arguments;
            model->actions[i].arguments.size = strlen(arguments);
        }
        output->decision.kind = MU_DECISION_ACTIONS;
        output->decision.actions = model->actions;
        output->decision.count = fixture->actions;
    } else {
        int length = snprintf(model->text, sizeof(model->text), "%ld", sum);
        if (length < 0 || (size_t)length >= sizeof(model->text)) return 1;
        output->text = text_span(denied ? "tool denied" : failed ? "tool failed" : model->text);
    }
    if (fixture->oversize_model) {
        memset(model->text, 'x', sizeof(model->text));
        output->text.data = (const unsigned char *)model->text;
        output->text.size = sizeof(model->text);
    }
    return 0;
}

static int model_commit(void *state)
{
    fake_model_t *model = state;
    if (model->fixture->commit_failure > 0 &&
        model->fixture->model_stats.committed + 1 == (size_t)model->fixture->commit_failure) return 1;
    ++model->fixture->model_stats.committed;
    memset(model->name, '?', sizeof(model->name));
    memset(model->arguments, '?', sizeof(model->arguments));
    memset(model->text, '?', sizeof(model->text));
    if (model->fixture->cancel_commit) model->fixture->cancel = 1;
    return 0;
}

static void model_discard(void *state)
{
    fake_model_t *model = state;
    ++model->fixture->model_stats.discarded;
    memset(model->text, '?', sizeof(model->text));
}

static int model_close(void *state)
{
    fake_model_t *model = state;
    ++model->fixture->model_stats.close_calls;
    if (model->fixture->model_close_failure && !model->close_failed) {
        model->close_failed = 1;
        return 1;
    }
    ++model->fixture->model_stats.closed;
    memset(model, 0, sizeof(*model));
    free(model);
    return 0;
}

static int tool_open(void *configuration, void **state)
{
    mu_fake_fixture_t *fixture = configuration;
    fake_tool_t *tool;
    *state = NULL;
    if (fixture->tool_open_failure || fixture->value < 0) return 1;
    tool = calloc(1, sizeof(*tool));
    if (tool == NULL) return 1;
    tool->fixture = fixture;
    ++fixture->tool_stats.opened;
    *state = tool;
    return 0;
}

static int tool_validate(void *state, const mu_action_t *action)
{
    fake_tool_t *tool = state;
    ++tool->fixture->tool_stats.validated;
    return action->arguments.size != 2 || memcmp(action->arguments.data, "{}", 2) != 0;
}

static int tool_execute(void *state, const mu_request_t *request,
                        const mu_cancel_t *cancel, mu_tool_output_t *output)
{
    fake_tool_t *tool = state;
    mu_fake_fixture_t *fixture = tool->fixture;
    mu_fake_stats_t *stats = &fixture->tool_stats;
    int length;
    (void)cancel;
    if (stats->id_count == MU_FAKE_TRACE) return 1;
    stats->ids[stats->id_count++] = request->id;
    ++stats->executed;
    if (fixture->cancel_execute) fixture->cancel = 1;
    if (fixture->execute_failure) return 1;
    output->request_id = fixture->wrong_tool_id ? 0 : request->id;
    output->status = fixture->tool_failure ? MU_ACTION_ERROR : MU_ACTION_OK;
    length = snprintf(tool->text, sizeof(tool->text), "%d", fixture->value);
    if (length < 0 || (size_t)length >= sizeof(tool->text)) return 1;
    output->output = text_span(fixture->tool_failure ? "fixture failure" : tool->text);
    if (fixture->oversize_tool) {
        memset(tool->text, 'x', sizeof(tool->text));
        output->output.data = (const unsigned char *)tool->text;
        output->output.size = sizeof(tool->text);
    }
    return 0;
}

static int tool_close(void *state)
{
    fake_tool_t *tool = state;
    ++tool->fixture->tool_stats.close_calls;
    if (tool->fixture->tool_close_failure && !tool->close_failed) {
        tool->close_failed = 1;
        return 1;
    }
    ++tool->fixture->tool_stats.closed;
    memset(tool, 0, sizeof(*tool));
    free(tool);
    return 0;
}

mu_model_adapter_t mu_fake_model(mu_fake_fixture_t *fixture)
{
    mu_model_adapter_t adapter = {0};
    adapter.configuration = fixture;
    adapter.max_actions = fixture->actions;
    adapter.max_bytes = 64;
    adapter.open = model_open;
    adapter.prepare = model_prepare;
    adapter.commit = model_commit;
    adapter.discard = model_discard;
    adapter.close = model_close;
    return adapter;
}

mu_tool_adapter_t mu_fake_tools(mu_fake_fixture_t *fixture)
{
    static const unsigned char name[] = "lookup";
    static const unsigned char description[] = "Read the fixture value";
    static const unsigned char schema[] = "{\"type\":\"object\",\"properties\":{},\"additionalProperties\":false}";
    static const mu_tool_spec_t specs[] = {
        { { name, sizeof(name) - 1 }, { description, sizeof(description) - 1 },
          { schema, sizeof(schema) - 1 } }
    };
    mu_tool_adapter_t adapter = {0};
    adapter.configuration = fixture;
    adapter.tools = specs;
    adapter.tool_count = sizeof(specs) / sizeof(specs[0]);
    adapter.max_output_bytes = 32;
    adapter.open = tool_open;
    adapter.validate = tool_validate;
    adapter.execute = tool_execute;
    adapter.close = tool_close;
    return adapter;
}

int mu_fake_cancelled(void *context)
{
    return ((mu_fake_fixture_t *)context)->cancel;
}

int mu_fake_authorize(void *context, const mu_action_t *action)
{
    (void)context;
    return action->name.size == 6 && memcmp(action->name.data, "lookup", 6) == 0;
}
