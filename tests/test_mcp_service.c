#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "mcp/mcp.h"
#include "shared/json.h"
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int stopped(void *context) { (void)context; return 1; }
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s,strlen(s)}; }

int main(int argc, char **argv)
{
    char root[] = MU_TEST_TMP "/mu-service-XXXXXX", trace[sizeof(root)+6];
    struct stat st;
    mu_workspace_id_t id;
    mu_mcp_t *s;
    mu_mcp_method_t methods[MU_MCP_TOOLS];
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *value;
    char *config;
    const char *error;
    CHECK(argc == 3 && mkdtemp(root) && !stat(root,&st));
    const char *args[] = {argv[1], argv[2], "ok"};
    id = (mu_workspace_id_t){(uintmax_t)st.st_dev,st.st_ino};
    CHECK(doc && (value = yyjson_mut_obj(doc)) && yyjson_mut_obj_add_str(doc,value,"name","local") &&
          yyjson_mut_obj_add_str(doc,value,"cwd",".") &&
          yyjson_mut_obj_add_val(doc,value,"argv",yyjson_mut_arr_with_str(doc,args,3)));
    config = yyjson_mut_val_write(value,0,NULL);
    CHECK(config && (s = mu_mcp_open(root,&id,config,6000,&error)) && !error);
    free(config);
    yyjson_mut_doc_free(doc);
    strcpy(trace,root); strcat(trace,"/trace");
    CHECK(access(trace,F_OK) && !mu_mcp_methods(s,methods));
    CHECK(!mu_mcp_start(s,&(mu_cancel_t){0}) && !access(trace,F_OK));
    CHECK(mu_mcp_methods(s,methods)==1 && mu_mcp_has(s,methods[0].name) && !mu_mcp_guard(s));
    {
        mu_bytes_t body = bytes("{\"message\":\"ok\",\"count\":2}");
        mu_mcp_result_t result;
        char output[MU_LOCAL_OUTPUT_CAP + 1u], line[64];
        FILE *f;
        CHECK(mu_mcp_accepts(s,methods[0].name,body));
        CHECK(!mu_mcp_accepts(s,methods[0].name,bytes("{")));
        CHECK(mu_mcp_invoke(s,methods[0].name,body,&(mu_cancel_t){0},output,1).failed);
        CHECK(mu_mcp_invoke(s,methods[0].name,body,&(mu_cancel_t){stopped,NULL},output,sizeof(output)).failed);
        result = mu_mcp_invoke(s,methods[0].name,body,&(mu_cancel_t){0},output,sizeof(output));
        CHECK(!result.failed && !result.is_error && result.body.data == (const unsigned char *)output && result.body.size < sizeof(output));
        output[result.body.size] = 0;
        CHECK(strstr(output,"RESPONSE_okok") && !strstr(output,"SECRET_META"));
        body = bytes("{\"message\":\"fail\",\"count\":1}");
        result = mu_mcp_invoke(s,methods[0].name,body,&(mu_cancel_t){0},output,sizeof(output));
        CHECK(!result.failed && result.is_error);
        body = bytes("{\"message\":\"rpc\",\"count\":1}");
        result = mu_mcp_invoke(s,methods[0].name,body,&(mu_cancel_t){0},output,sizeof(output));
        CHECK(result.failed && !result.is_error && result.body.size);
        f = fopen(trace,"r");
        CHECK(f && fgets(line,sizeof(line),f) && !strcmp(line,"start\n"));
        CHECK(fgets(line,sizeof(line),f) && !strcmp(line,"call ok\n"));
        CHECK(fgets(line,sizeof(line),f) && !strcmp(line,"call fail\n"));
        CHECK(fgets(line,sizeof(line),f) && !strcmp(line,"call rpc\n") && fgetc(f) == EOF && !ferror(f) && !fclose(f));
    }
    CHECK(!mu_mcp_stop(s) && !mu_mcp_close(s));
    CHECK(!unlink(trace) && !rmdir(root));
    return 0;
}
