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
    CHECK(mu_changes_prepare(report,"out","41",2,"42",2));
    CHECK(!mu_environment_replace(env,"out","41","42",&cancel).error);
    mu_changes_finish(report,14,1,1,0);
    CHECK(mu_changes_evidence(report,"out","ref").current == MU_CHECK_UNCHECKED);
    CHECK(mu_changes_check(report,"out","ref")==MU_CHECK_PASS);
    {
        mu_comparison_t e = mu_changes_evidence(report,"out","ref");
        mu_changes_t *copy = mu_changes_open(root,&id);
        mu_receipt_t receipt = {0};
        unsigned char *saved;
        size_t n;
        CHECK(copy && e.current == MU_CHECK_PASS && e.tested > e.version && e.version && e.run == 1 && e.request == 14);
        CHECK(!mu_changes_evidence(report,"ref","out").tested);
        mu_changes_bind(report,&receipt,1);
        CHECK(!receipt.save(receipt.context,&saved,&n) && n);
        mu_changes_bind(copy,&receipt,1);
        CHECK(!receipt.restore(receipt.context,(mu_bytes_t){saved,n}));
        free(saved);
        CHECK(mu_changes_evidence(copy,"out","ref").version == e.version);
        mu_changes_untracked(copy);
        CHECK(!mu_changes_evidence(copy,"out","ref").version && mu_changes_evidence(copy,"out","ref").history == MU_CHECK_PASS);
        CHECK(mu_changes_check(copy,"out","ref")==MU_CHECK_PASS && mu_changes_evidence(copy,"out","ref").tested > e.tested);
        CHECK(!mu_environment_replace(env,"out","42","41",&cancel).error);
        CHECK(!mu_changes_report(copy,NULL,0,text,sizeof(text),NULL) && !strstr(text,"matches_version"));
        CHECK(mu_changes_evidence(copy,"out","ref").current == MU_CHECK_UNKNOWN);
        CHECK(mu_changes_check(copy,"out","ref")==MU_CHECK_FAIL && !mu_changes_evidence(copy,"out","ref").version);
        mu_changes_close(copy);
    }
    CHECK(!mu_environment_replace(env,"ref","42","41",&cancel).error);
    CHECK(mu_changes_check(report,"out","ref")==MU_CHECK_UNKNOWN);
    CHECK(!mu_changes_evidence(report,"out","ref").version && mu_changes_evidence(report,"out","ref").history == MU_CHECK_PASS);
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
