#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "mcp/mcp.h"
#include "actions/local_tools.h"
#include "mcp/mcp_schema.h"
#include "shared/posix_output.h"
#include <poll.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static char workspace[] = MU_TEST_TMP "/mu-mcp-XXXXXX";
static const char *python, *server;
static mu_workspace_id_t id;
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s,strlen(s)}; }
static mu_mcp_t *launch(const char *mode, const char *expected)
{
    mu_mcp_t *service;
    const char *error;
    const char *args[] = {python, server, mode};
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *root;
    char *config;
    CHECK(doc && (root = yyjson_mut_obj(doc)));
    CHECK(yyjson_mut_obj_add_str(doc, root, "name", "local") &&
          yyjson_mut_obj_add_str(doc, root, "cwd", ".") &&
          yyjson_mut_obj_add_val(doc, root, "argv", yyjson_mut_arr_with_str(doc, args, 3)));
    config = yyjson_mut_val_write(root, 0, NULL);
    CHECK(config);
    service = mu_mcp_open(workspace, &id, config, !strcmp(mode, "hang") ? 1000 : 6000, &error);
    free(config);
    yyjson_mut_doc_free(doc);
    CHECK(service && !error);
    error = mu_mcp_start(service, &(mu_cancel_t){0});
    if (expected) {
        CHECK(error && strstr(error, expected));
        CHECK(!mu_mcp_close(service));
        return NULL;
    }
    if (error) fprintf(stderr, "launch: %s\n",error);
    CHECK(!error);
    return service;
}

static int trace(const char *value)
{
    char line[256];
    FILE *file = fopen("trace","r");
    int count = 0;
    CHECK(file);
    while (fgets(line,sizeof(line),file)) if (!strcmp(line,value)) ++count;
    CHECK(!ferror(file) && !fclose(file));
    return count;
}

static int cancel_after_dispatch(void *unused)
{
    (void)unused;
    return trace("call cancel\n") != 0;
}

static void call(mu_mcp_t *s, const char *msg, const char *expect, int fail)
{
    mu_request_t req = {.id=157, .kind=MU_ACTION_REQUEST};
    mu_tool_output_t out;
    mu_cancel_t cancel = {0};
    char args[300], buf[MU_LOCAL_OUTPUT_CAP + 1];
    CHECK(snprintf(args,sizeof(args),"{\n\"message\":\"%s\",\r\n\"count\":2}",msg) > 0);
    req.data.action.action = (mu_action_t){1,bytes("mcp__local__echo"),bytes(args)};
    if (!strcmp(msg,"cancel")) cancel.requested = cancel_after_dispatch;
    CHECK(!mu_mcp_validate(s,&req.data.action.action));
    mu_mcp_call(s,&req,&cancel,buf,&out);
    CHECK(out.output.size && out.output.size <= MU_LOCAL_OUTPUT_CAP);
    memmove(buf,out.output.data,out.output.size); buf[out.output.size] = 0;
    if (!strstr(buf,expect)) fprintf(stderr,"expected %s, got %.200s\n",expect,buf);
    CHECK(strstr(buf,expect) && !strstr(buf,"SECRET_META") && !strstr(buf,"LATE_RESPONSE"));
    CHECK(out.request_id == 157 && out.status == (fail ? MU_ACTION_ERROR : MU_ACTION_OK));
}

static void schemas(void)
{
    const char *schema = "{\"type\":\"object\",\"additionalProperties\":false,\"properties\":{\"choices\":"
        "{\"type\":\"array\",\"minItems\":1,\"items\":{\"type\":\"string\",\"enum\":[\"a\",\"b\"]}}},"
        "\"required\":[\"choices\"]}";
    const char *args[] = {"{\"choices\":[\"a\",\"b\"]}", "{\"choices\":[]}", "{\"choices\":[\"x\"]}",
        "{\"choices\":[\"a\"],\"extra\":0}","{\"choices\":[\"a\"],\"choices\":[\"b\"]}"};
    mu_json_t doc = {0};
    size_t i;
    CHECK(mu_json_read(&doc,schema,strlen(schema),4096));
    for (i=0; i<sizeof(args)/sizeof(*args); ++i) {
        mu_json_t arg = {0};
        CHECK(mu_json_read(&arg,args[i],strlen(args[i]),4096));
        CHECK(mu_mcp_schema(yyjson_doc_get_root(doc.doc), yyjson_doc_get_root(arg.doc)) == !i);
        mu_json_close(&arg);
    }
    mu_json_close(&doc);
}

int main(int argc, char **argv)
{
    struct stat st;
    char previous[4096], report[MU_LOCAL_OUTPUT_CAP];
    const char *bad[] = {"{}", "{\"message\":\"\", \"count\":1}", "{\"message\":\"a\", \"count\":4}",
        "{\"message\":\"b\", \"count\":2.5}", "{\"message\":\"b\", \"count\":true}",
        "{\"message\":\"ok\",\"count\":1,\"extra\":false}", "{\"message\":\"ok\",\"count\":1,\"count\":2}"};
    const char *error;
    size_t i;
    mu_mcp_t *s;
    mu_tool_spec_t specs[MU_MCP_TOOLS];
    mu_local_selection_t selection = {0};
    mu_tool_adapter_t tools;
    uint64_t deadline;
    CHECK(argc == 3);
    python = argv[1];
    server = argv[2];
    schemas();
    CHECK(getcwd(previous,sizeof(previous)) && mkdtemp(workspace) && !chdir(workspace) && !stat(".",&st));
    id = (mu_workspace_id_t){(uintmax_t)st.st_dev,st.st_ino};
    /* An incomplete document can allocate a reader pool before failing. */
    CHECK(!mu_mcp_open(workspace,&id,"{\"name\":",100,&error));
    CHECK(error && strstr(error,"Invalid --mcp JSON"));
    CHECK(!mu_mcp_open(workspace,&id,"{\"name\":\"bad\",\"argv\":[\"sh\"],\"cwd\":\"..\"}",100,&error));
    CHECK(access("trace",F_OK));
    s = launch("ok",NULL);
    CHECK(trace("start\n")==1 && mu_mcp_specs(s,specs)==1);
    CHECK(!mu_mcp_show(s,1,report,sizeof(report)) && strstr(report,"Excluded unsafe") &&
        strstr(report,"Excluded hidden") && strstr(report,"mcp__local__echo"));
    CHECK(!mu_local_is_reader(specs[0].name));
    CHECK(mu_local_request(specs[0].name,(mu_local_scope_t){.exec=1,.mcp=s})==MU_LOCAL_MCP);
    CHECK(mu_local_request(specs[0].name,(mu_local_scope_t){.mcp=s})==MU_LOCAL_UNAVAILABLE);
    tools = mu_local_select(&selection,(mu_local_scope_t){.exec=1,.mcp=s});
    CHECK(tools.guard && tools.tool_count > tools.hidden_count && !mu_mcp_guard(s));
    for (i=0; i<sizeof(bad)/sizeof(*bad); ++i)
        CHECK(mu_mcp_validate(s,&(mu_action_t){1,specs[0].name,bytes(bad[i])}));
    call(s,"ok","RESPONSE_okok",0);
    call(s,"fail","RESPONSE_failfail",1);
    call(s,"rpc","JSON-RPC error -32602",1);
    call(s,"overflow","exceeds 32 KiB",1);
    call(s,"notify","RESPONSE_notify",0);
    CHECK(mu_mcp_guard(s) && !mu_mcp_specs(s,specs));
    call(s,"unused","list changed",1);
    CHECK(!trace("call unused\n") && trace("call ok\n")==1 && !mu_mcp_close(s));
    s = launch("invalidate",NULL);
    deadline = mu_posix_now_ms()+800;
    while (!mu_mcp_guard(s) && mu_posix_now_ms()<deadline) (void)poll(NULL,0,5);
    CHECK(mu_mcp_guard(s) && !mu_mcp_close(s));
    s = launch("ok",NULL); call(s,"mismatch","mismatched",1); CHECK(!mu_mcp_close(s));
    s = launch("ok",NULL); call(s,"frame","48 KiB",1); CHECK(!mu_mcp_close(s));
    s = launch("ok",NULL); call(s,"invalid","Unsupported MCP result",1); CHECK(!mu_mcp_close(s));
    s = launch("ok",NULL); call(s,"cancel","cancelled",1); CHECK(!mu_mcp_close(s));
    CHECK(trace("call cancel\n")==1 && trace("cancel\n")==1);
    (void)launch("duplicate","Duplicate");
    (void)launch("ambiguous","Duplicate");
    (void)launch("hang","timed out");
    CHECK(trace("cancel-start\n")==1);
    (void)launch("cycle","Repeated");
    (void)launch("unsupported","does not support");
    (void)launch("reject","No representable");
    CHECK(!unlink("trace") && !chdir(previous) && !rmdir(workspace));
    return 0;
}
