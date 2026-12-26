#define _POSIX_C_SOURCE 200809L
#include "../check.h"
#include "candidate.h"
#include "workspace/transfer.h"
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

int main(void)
{
    char root[] = MU_TEST_TMP "/mu-stage-XXXXXX", dest[] = MU_TEST_TMP "/mu-export-XXXXXX";
    char text[MU_LOCAL_OUTPUT_CAP+1], data[20];
    struct stat st;
    mu_workspace_id_t id;
    mu_candidate_t *c;
    mu_environment_t *env;
    mu_candidate_config_t config = {.output="answer",.destination=dest,.reference="ref"};
    mu_cancel_t cancel = {0};
    size_t n;
    const char *error;
    CHECK(mkdtemp(root) && mkdtemp(dest) && !stat(root,&st));
    id = (mu_workspace_id_t){(uintmax_t)st.st_dev,st.st_ino};
    env = mu_environment_open(&(mu_environment_config_t){.workspace=dest,.write=1});
    CHECK(env && !mu_workspace_transfer(env,"ref",NULL,"42\n",&cancel,NULL,text));
    c = mu_candidate_open(root,&id,&config,&cancel,&error);
#ifdef __APPLE__
    CHECK(c && !error && mu_candidate_review(c,&cancel,text,sizeof(text)));
    CHECK(!chdir(root));
    {
        FILE *f = fopen("answer","w");
        CHECK(f && fputs("42\n",f)>=0 && !fclose(f));
    }
    CHECK(mu_candidate_accept(c,&cancel,text,sizeof(text)));
    CHECK(!mu_candidate_review(c,&cancel,text,sizeof(text)) && strstr(text,"42"));
    CHECK(!mu_candidate_close(c) && !unlink("answer")); /* Refuse this preview. */
    CHECK(mu_environment_read(env,"answer",&cancel,data,sizeof(data),&n,&error)==MU_WORKSPACE_MISSING);
    c = mu_candidate_open(root,&id,&config,&cancel,&error);
    CHECK(c && !error);
    {
        FILE *f = fopen("answer","w");
        CHECK(f && fputs("42\n",f)>=0 && !fclose(f));
    }
    CHECK(!mu_candidate_review(c,&cancel,text,sizeof(text)));
    CHECK(!mu_candidate_accept(c,&cancel,text,sizeof(text)) && !mu_candidate_close(c) && !unlink("answer"));
#else
    CHECK(!c && error && strstr(error,"backend unavailable"));
    CHECK(!mu_workspace_transfer(env,"answer",NULL,"42\n",&cancel,NULL,text));
#endif
    CHECK(mu_workspace_transfer(env,"answer",NULL,"other",&cancel,NULL,text));
    CHECK(mu_workspace_transfer(env,"answer","drift","other",&cancel,NULL,text));
    CHECK(mu_environment_read(env,"answer",&cancel,data,sizeof(data),&n,&error)==MU_WORKSPACE_OK && n==3 && !memcmp(data,"42\n",3));
    CHECK(!mu_environment_close(env) && !chdir(dest) && !unlink("ref") && !unlink("answer"));
    CHECK(!chdir("/") && !rmdir(root) && !rmdir(dest));
    return 0;
}
