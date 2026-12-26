#define _POSIX_C_SOURCE 200809L
#include "../check.h"
#include "workspace/changes.h"
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

int main(void)
{
    char root[] = MU_TEST_TMP "/mu-verify-XXXXXX", text[16384];
    struct stat st;
    mu_workspace_id_t id;
    mu_changes_t *report;
    mu_environment_t *env;
    mu_cancel_t cancel = {0};
    mu_execution_t facts = {.started=1,.code=7,.error="exit"};
    CHECK(mkdtemp(root) && !chdir(root) && !stat(".",&st));
    id = (mu_workspace_id_t){(uintmax_t)st.st_dev,st.st_ino};
    env = mu_environment_open(&(mu_environment_config_t){.workspace=root,.identity=&id,.write=1});
    report = mu_changes_open(root,&id);
    CHECK(env && report && mu_changes_enter(report));
    CHECK(!mu_environment_replace(env,"ref",NULL,"42",&cancel).error);
    CHECK(!mu_changes_select(report,"out","ref"));
    CHECK(mu_changes_check(report,"out","ref")==MU_CHECK_UNKNOWN);
    CHECK(!mu_environment_replace(env,"out",NULL,"41",&cancel).error);
    CHECK(mu_changes_check(report,"out","ref")==MU_CHECK_FAIL);
    CHECK(!mu_environment_replace(env,"out","41","42",&cancel).error);
    CHECK(mu_changes_check(report,"out","ref")==MU_CHECK_PASS);
    CHECK(!mu_environment_replace(env,"ref","42","41",&cancel).error);
    CHECK(mu_changes_check(report,"out","ref")==MU_CHECK_UNKNOWN);
    mu_changes_command(report,19,&facts);
    CHECK(!mu_changes_report(report,NULL,1,text,sizeof(text),NULL) && strstr(text,"run=1 request=19") && strstr(text,"exit=7"));
    facts = (mu_execution_t){.cancelled=1};
    mu_changes_command(report,20,&facts);
    CHECK(!mu_changes_report(report,NULL,1,text,sizeof(text),NULL) && strstr(text,"request=20") && !strstr(text,"exit=0"));
    facts = (mu_execution_t){.started=1,.code=127,.launch_errno=2};
    mu_changes_command(report,21,&facts);
    CHECK(!mu_changes_report(report,NULL,1,text,sizeof(text),NULL) && strstr(text,"request=21") && strstr(text,"exit=unknown"));
    mu_changes_close(report);
    CHECK(!mu_environment_close(env) && !unlink("out") && !unlink("ref") && !chdir("/") && !rmdir(root));
    return 0;
}
