#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "agents.h"
#include "shared/json.h"
#include "shared/posix_output.h"
#include <poll.h>
#include <pthread.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* The two readers meet inside model preparation. Sequential scheduling
 * cannot satisfy the rendezvous, regardless of machine speed. */
typedef enum { PARALLEL, SERIAL, REJECT, OVERDRAW, CANCEL, QUEUED, PARTIAL, INVALID, REPEAT } mode_tst;
typedef struct { size_t calls; const char *path; mu_action_t action; } model_t;
static struct {
    mode_tst mode;
    mu_delegation_t *queue;
    pthread_t parent;
    int reviews, entered, created, exited, active, peak;
} probe;
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static const char *left = "left", *right = "right";
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s,strlen(s)}; }
static int equal(mu_bytes_t b, const char *s) { return b.size == strlen(s) && !memcmp(b.data,s,b.size); }
static int open_state(void *owner, void **state) { *state = owner; return 0; }
static int ok(void *owner) { (void)owner; return 0; }
static void discard(void *owner) { (void)owner; }
static size_t attempts(void *owner) { return ((model_t *)owner)->calls; }
static void release(void *owner)
{
    CHECK(!pthread_mutex_lock(&lock));
    ++probe.exited;
    CHECK(!pthread_mutex_unlock(&lock));
    free(owner);
}
static int waiting(void)
{
    int entered;
    CHECK(!pthread_mutex_lock(&lock));
    entered = probe.entered;
    CHECK(!pthread_mutex_unlock(&lock));
    return entered;
}
static int cancel_parent(void *owner)
{
    (void)owner;
    CHECK(pthread_equal(pthread_self(), probe.parent));
    return (probe.mode == CANCEL && waiting() == 2) || (probe.mode == QUEUED && waiting() == 1);
}
static void barrier(const mu_cancel_t *cancel)
{
    uint64_t deadline = mu_posix_now_ms() + 4000;
    CHECK(!pthread_mutex_lock(&lock));
    ++probe.entered; ++probe.active;
    if (probe.peak < probe.active) probe.peak = probe.active;
    CHECK(!pthread_mutex_unlock(&lock));
    while ((probe.mode == PARALLEL && waiting() < 2) ||
           ((probe.mode == QUEUED || probe.mode == CANCEL) && !cancel->requested(cancel->context))) {
        CHECK(mu_posix_now_ms() < deadline);
        (void)poll(NULL,0,1);
    }
    CHECK(!pthread_mutex_lock(&lock));
    --probe.active;
    CHECK(!pthread_mutex_unlock(&lock));
}
static int prepare_child(void *owner, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t count,
                         const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    model_t *m = owner;
    const mu_context_t *h = input->context;
    mu_json_t parsed = {0};
    yyjson_val *root;
    size_t i;
    CHECK(!pthread_equal(pthread_self(),probe.parent) && h->count && h->records[0].kind == MU_RECORD_USER);
    for (i=0; i<count; ++i) CHECK(equal(tools[i].name,"read_file"));
    CHECK(count == 1 && mu_json_read(&parsed,h->records[0].data.user.data,h->records[0].data.user.size,8192));
    root = yyjson_doc_get_root(parsed.doc);
    CHECK(yyjson_equals_str(yyjson_obj_get(root,"task"),m->path) &&
        yyjson_equals_str(yyjson_obj_get(yyjson_obj_get(root,"assignment"),"deliverable"),"answer") &&
        !yyjson_obj_get(root,"handoff") && !yyjson_obj_get(root,"skills"));
    mu_json_close(&parsed);
    *out = (mu_model_output_t){.request_id=request->id};
    if (++m->calls == 1) {
        CHECK(h->count == 1 && request->id == 1);
        barrier(cancel);
        m->action = (mu_action_t){1,bytes("read_file"),bytes(m->path == left ?
            "{\"path\":\"left\",\"offset\":0,\"length\":15}" : "{\"path\":\"right\",\"offset\":0,\"length\":15}")};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS,&m->action,1};
    } else {
        const mu_record_t *last = h->records+h->count-1;
        mu_bytes_t data = last->data.observation.output;
        CHECK(m->calls == 2 && h->count == 4 && last->kind == MU_RECORD_OBSERVATION);
        CHECK(mu_json_read(&parsed,data.data,data.size,8192));
        root = yyjson_doc_get_root(parsed.doc);
        CHECK(yyjson_equals_str(yyjson_obj_get(root,"content"),m->path == left ? "BLUE" : "GREEN"));
        out->decision.kind = MU_DECISION_COMPLETE;
        out->text = bytes(m->path == left ? "saw blue" : "saw green");
        mu_json_close(&parsed);
    }
    return 0;
}
static const char *factory(const mu_task_options_t *options, mu_agent_model_t *model)
{
    model_t *m;
    CHECK(!options->scope.delegate && !options->parallel && !options->scope.write && !options->scope.exec &&
        !options->scope.mcp && !options->scope.jobs && !options->scope.project_skills && !options->receipt);
    if (probe.mode == PARTIAL && !strcmp(options->text,"right")) return "second provider unavailable";
    m = calloc(1,sizeof(*m));
    CHECK(m && !pthread_mutex_lock(&lock));
    ++probe.created;
    CHECK(!pthread_mutex_unlock(&lock));
    m->path = !strcmp(options->text,"left") ? left : right;
    model->adapter = (mu_model_adapter_t){.configuration=m,.max_actions=1,.max_bytes=128,.open=open_state,
        .prepare=prepare_child,.commit=ok,.discard=discard,.close=ok};
    model->owner = m; model->release = release; model->attempts = attempts;
    return NULL;
}
static mu_host_authorization_t review(void *context, const char *note, const mu_request_t *request)
{
    CHECK(pthread_equal(pthread_self(),probe.parent) && context == &probe && request->id == 2);
    CHECK(strstr(note,"read only") && strstr(note,"reserve=5") && strstr(note,"Child 2") && strstr(note,"demo"));
    ++probe.reviews;
    return probe.mode == REJECT ? MU_HOST_AUTH_DENY : MU_HOST_AUTH_ALLOW;
}
static mu_host_authorization_t approve(void *context, const mu_request_t *request)
{
    CHECK(context == &probe);
    return mu_agents_authorize(probe.queue,request);
}
static int parent(void *owner, const mu_model_input_t *input, const mu_tool_spec_t *tools, size_t count,
                  const mu_request_t *request, const mu_cancel_t *cancel, mu_model_output_t *out)
{
    model_t *m = owner;
    const mu_context_t *h = input->context;
    const mu_record_t *last = h->records+h->count-1;
    static const char batch[] = "{\"tasks\":[{\"goal\":\"left\",\"requests\":2,\"mode\":\"read\",\"deliverable\":\"answer\"},"
        "{\"goal\":\"right\",\"requests\":3,\"mode\":\"read\",\"deliverable\":\"answer\"}]}";
    (void)cancel;
    CHECK(count > 1 && equal(tools[count-1].name,"delegate"));
    *out = (mu_model_output_t){.request_id=request->id};
    if (++m->calls == 1 || (m->calls == 2 && probe.mode == REPEAT)) {
        m->action = (mu_action_t){1,bytes("delegate"),bytes(probe.mode == INVALID ? "{\"tasks\":[]}" : batch)};
        out->decision = (mu_decision_t){MU_DECISION_ACTIONS,&m->action,1};
        return 0;
    }
    CHECK(last->kind == MU_RECORD_OBSERVATION);
    if (probe.mode == INVALID) CHECK(last->data.observation.status == MU_ACTION_ERROR);
    else if (probe.mode == REJECT || probe.mode == OVERDRAW || probe.mode == REPEAT)
        CHECK(last->data.observation.status == MU_ACTION_DENIED);
    else {
        mu_bytes_t data = last->data.observation.output;
        mu_json_t parsed = {0};
        yyjson_val *children, *a, *b;
        CHECK(last->data.observation.status == MU_ACTION_OK && mu_json_read(&parsed,data.data,data.size,32768));
        children = yyjson_obj_get(yyjson_doc_get_root(parsed.doc),"children");
        CHECK(yyjson_arr_size(children)==2);
        a = yyjson_arr_get_first(children); b = yyjson_arr_get_last(children);
        CHECK(yyjson_equals_str(yyjson_obj_get(a,"answer"),"saw blue") && !yyjson_is_true(yyjson_obj_get(a,"verified")));
        CHECK(yyjson_get_uint(yyjson_obj_get(a,"used"))==2 && yyjson_get_uint(yyjson_obj_get(b,"granted"))==3);
        CHECK(strcmp(yyjson_get_str(yyjson_obj_get(a,"id")), yyjson_get_str(yyjson_obj_get(b,"id"))));
        if (probe.mode == PARTIAL) CHECK(yyjson_equals_str(yyjson_obj_get(b,"stop"),"second provider unavailable"));
        else CHECK(yyjson_equals_str(yyjson_obj_get(b,"answer"),"saw green"));
        mu_json_close(&parsed);
    }
    out->decision.kind = MU_DECISION_COMPLETE;
    out->text = bytes("reviewed");
    return 0;
}

static void trial(mode_tst mode, const char *workspace, const mu_workspace_id_t *id)
{
    mu_task_options_t o = mu_task_options_defaults();
    mu_receipt_t receipt = {0};
    model_t state = {0};
    mu_model_adapter_t model = {.configuration=&state,.max_actions=1,.max_bytes=512,.open=open_state,
        .prepare=parent,.commit=ok,.discard=discard,.close=ok};
    mu_task_t *task;
    const char *error;
    mu_session_result_t result;
    mu_memory_options_t memory = {0};
    mu_session_config_t config = {.host=mu_task_host_config(9),.policy=mu_memory_policy(&memory)};
    int children = mode == OVERDRAW || mode == REJECT || mode == INVALID ? 0 :
        mode == PARTIAL || mode == QUEUED ? 1 : 2;
    int cancelled = mode == CANCEL || mode == QUEUED;
    memset(&probe,0,sizeof(probe)); probe.mode = mode; probe.parent = pthread_self();
    o.workspace = workspace; o.workspace_id = id; o.allow_read = 1; o.text = "PRIVATE PARENT";
    o.scope.write = o.scope.exec = 1;
    o.requests = config.model_requests = mode == OVERDRAW ? 6u : 7u;
    o.receipt = &receipt; receipt.budget.granted = o.requests;
    o.parallel = mode == SERIAL || mode == QUEUED ? 1 : 2;
    config.host.cancel = (mu_cancel_t){cancel_parent,NULL};
    config.host.authorize_request = approve; config.host.authorization_context = &probe;
    o.scope.delegate = probe.queue = mu_agents_open(&o,id,factory,review,&error);
    CHECK(o.scope.delegate && !error);
    CHECK(mu_task_open(&o,&config.host,&task,&error)==MU_CONTEXT_OK);
    CHECK(mu_task_run(task,&config,&model,NULL,&result)==MU_OK);
    CHECK(result.error==MU_SESSION_OK && result.has_main && result.main.has_finish);
    CHECK(result.main.finish == (cancelled ? MU_CANCELLED : MU_COMPLETED));
    CHECK(probe.reviews == (mode == OVERDRAW || mode == INVALID ? 0 : 1));
    CHECK(probe.created == children && probe.exited == children);
    CHECK((mu_agents_report(probe.queue)!=NULL) == (children!=0));
    CHECK(state.calls == (cancelled ? 1u : mode == REPEAT ? 3u : 2u));
    CHECK(receipt.budget.held==0 && receipt.budget.http == (size_t)children*(cancelled ? 1u : 2u));
    CHECK(receipt.budget.charged == receipt.budget.http + state.calls && receipt.budget.charged <= o.requests);
    if (mode == PARALLEL || mode == CANCEL) CHECK(probe.peak==2);
    if (mode == SERIAL || mode == QUEUED) CHECK(probe.peak==1);
    if (cancelled) CHECK(strstr(mu_agents_report(probe.queue),"cancelled"));
    if (mode == QUEUED) CHECK(strstr(mu_agents_report(probe.queue),"cancelled in queue"));
    CHECK(!mu_task_close(task) && !mu_agents_close(probe.queue));
}
int main(void)
{
    char workspace[] = MU_TEST_TMP "/mu-agents-XXXXXX", previous[4096];
    struct stat st;
    mu_workspace_id_t id;
    mode_tst mode;
    FILE *file;
    CHECK(getcwd(previous,sizeof(previous)) && mkdtemp(workspace) && !chdir(workspace) && !stat(".",&st));
    id = (mu_workspace_id_t){(uintmax_t)st.st_dev,(uintmax_t)st.st_ino};
    file = fopen("left","w"); CHECK(file && fputs("BLUE",file)>=0 && !fclose(file));
    file = fopen("right","w"); CHECK(file && fputs("GREEN",file)>=0 && !fclose(file));
    for (mode=PARALLEL; mode<=REPEAT; ++mode) trial(mode,workspace,&id);
    CHECK(!unlink(left) && !unlink(right) && !chdir(previous) && !rmdir(workspace));
    return 0;
}
