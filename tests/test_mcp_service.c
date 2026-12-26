#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "mcp/mcp.h"
#include "shared/json.h"
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    char root[] = MU_TEST_TMP "/mu-service-XXXXXX", trace[sizeof(root)+6];
    struct stat st;
    mu_workspace_id_t id;
    mu_mcp_t *s;
    mu_tool_spec_t specs[MU_MCP_TOOLS];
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
    CHECK(access(trace,F_OK) && !mu_mcp_specs(s,specs));
    CHECK(!mu_mcp_start(s,&(mu_cancel_t){0}) && !access(trace,F_OK));
    CHECK(mu_mcp_specs(s,specs)==1 && mu_mcp_has(s,specs[0].name) && !mu_mcp_guard(s));
    CHECK(!mu_mcp_stop(s) && !mu_mcp_close(s));
    CHECK(!unlink(trace) && !rmdir(root));
    return 0;
}
