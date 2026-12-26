#define _POSIX_C_SOURCE 200809L
#include "check.h"
#include "workspace/changes.h"
#include "workspace/worktrees.h"
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#define ONE "d0a5ba51c61fe382-1"
#define TWO "d0a5ba51c61fe382-2"
static char text[98304];
static const char *names[] = {ONE,TWO};
static const mu_cancel_t cancel = {0};
static void expect(const char *error)
{
    if (error) fprintf(stderr,"Unexpected worktree error: %s\n",error);
    CHECK(!error);
}
static void put(const char *dir, const char *name, const char *value)
{
    char path[2048];
    FILE *f;
    CHECK(snprintf(path,sizeof(path),"%s/%s",dir,name)>0);
    if (!value) { CHECK(!unlink(path)); return; }
    f = fopen(path,"w");
    CHECK(f && fputs(value,f)>=0 && !fclose(f));
}
static void check(const char *dir, const char *name, const char *value)
{
    char path[2048], buffer[100];
    FILE *f;
    CHECK(snprintf(path,sizeof(path),"%s/%s",dir,name)>0);
    if (!value) { CHECK(access(path,F_OK)); return; }
    f = fopen(path,"r");
    CHECK(f && fgets(buffer,sizeof(buffer),f) && !fclose(f) && !strcmp(buffer,value));
}
static void review(mu_trees_t *t, const char *cmd, const char *error)
{
    int pending = -1;
    const char *message = mu_trees_review(t,cmd,&cancel,text,sizeof(text),&pending);
    if (error) {
        if (!message || !strstr(message,error)) fprintf(stderr,"Review error expected %s, got %s\n",error,message ? message : text);
        CHECK(message && strstr(message,error) && !pending);
    } else { expect(message); CHECK(pending==!!*cmd); }
}
int main(int argc, char **argv)
{
    const char *error, *a, *b;
    char first[1024], second[1024], moved[1050];
    mu_trees_t *t;
    struct stat st;
    mu_workspace_id_t main, id;
    mu_changes_t *changes;
    CHECK(argc==5 && !stat(argv[1],&st));
    main = (mu_workspace_id_t){(uintmax_t)st.st_dev,(uintmax_t)st.st_ino};
    CHECK(!mu_trees_open(argv[1],&main,argv[1],10000,&error));
    CHECK(!chmod(argv[4],0755) && !mu_trees_open(argv[1],&main,argv[4],10000,&error) && !chmod(argv[4],0700));
    t = mu_trees_open(argv[1],&main,argv[4],10000,&error);
    CHECK(t);
    expect(mu_trees_plan(t,names,1,"shared file",&cancel,text,sizeof(text)));
    put(argv[1],"shared file","changed after approval");
    CHECK(mu_trees_create(t,ONE,&cancel,&a,&id) && !mu_trees_close(t));
    check(argv[4],"mu-trees.json",NULL);
    put(argv[1],"shared file","my draft");
    t = mu_trees_open(argv[1],&main,argv[2],10000,&error);
    CHECK(t && !mu_trees_open(argv[1],&main,argv[2],10000,&error));
    expect(mu_trees_plan(t,names,2,"shared file",&cancel,text,sizeof(text)));
    CHECK(strstr(text,argv[3]) && strstr(text,"my draft") && strstr(text,"base") &&
        strstr(text,"staged") && strstr(text,"untracked"));
    expect(mu_trees_create(t,ONE,&cancel,&a,&id));
    CHECK(mu_trees_create(t,ONE,&cancel,&a,&id));
    expect(mu_trees_create(t,TWO,&cancel,&b,&id));
    strcpy(first,a); strcpy(second,b);
    CHECK(strcmp(first,second));
    check(first,"shared file","my draft"); check(second,"shared file","my draft");
    check(first,"staged","clean"); check(second,"untracked",NULL);
    put(first,"answer","after"); put(second,"answer","other result");
    put(first,"shared file","merged");
    expect(mu_trees_changes(t,ONE,&cancel,text,sizeof(text)));
    CHECK(strstr(text,"answer") && strstr(text,"shared file"));
    CHECK(!mu_trees_close(t));

    /* A fresh owner must verify the stored claim. It cannot act on an old
     * in-memory preview, an unrelated checkout or a user's pre-existing edit. */
    t = mu_trees_open(argv[1],&main,argv[2],10000,&error);
    CHECK(t);
    review(t,"",NULL);
    CHECK(strstr(text,ONE) && strstr(text,TWO) && strstr(text,"answer"));
    review(t,"apply " ONE " answer","Overlapping");
    review(t,"apply " ONE " staged","differs");
    review(t,"apply " ONE " .git","Use apply");
    review(t,"remove " ONE,"not clean");
    check(argv[1],"answer","before");
    put(second,"answer","before");
    review(t,"apply " ONE " answer",NULL);
    CHECK(strstr(text,"before") && strstr(text,"after"));
    put(argv[1],"answer","late parent");
    CHECK(mu_trees_accept(t,NULL,&cancel,text,sizeof(text)));
    check(argv[1],"answer","late parent");
    put(argv[1],"answer","before");
    review(t,"apply " ONE " answer",NULL);
    put(first,"answer","late child");
    CHECK(mu_trees_accept(t,NULL,&cancel,text,sizeof(text)));
    check(argv[1],"answer","before");
    put(first,"answer","after");
    changes = mu_changes_open(argv[1],&main);
    CHECK(changes && mu_changes_check(changes,"answer","reference")==MU_CHECK_PASS);
    review(t,"apply " ONE " answer",NULL);
    expect(mu_trees_accept(t,changes,&cancel,text,sizeof(text)));
    CHECK(strstr(text,"\"applied\":true") && strstr(text,"\"durability_confirmed\":true"));
    CHECK(mu_trees_accept(t,changes,&cancel,text,sizeof(text)));
    expect(mu_changes_report(changes,NULL,1,text,sizeof(text),NULL));
    CHECK(strstr(text,"snapshot=UNCHECKED") && strstr(text,"before") && strstr(text,"after"));
    CHECK(mu_changes_check(changes,"answer","reference")==MU_CHECK_FAIL);
    review(t,"apply " ONE " shared file",NULL);
    CHECK(strstr(text,"my draft") && strstr(text,"merged"));
    expect(mu_trees_accept(t,changes,&cancel,text,sizeof(text)));
    put(first,"added","new");
    review(t,"apply " ONE " added",NULL);
    expect(mu_trees_accept(t,changes,&cancel,text,sizeof(text)));
    mu_changes_close(changes);
    put(second,"shared file","base");
    put(second,"ignored","untracked build result");
    review(t,"remove " TWO,"not clean");
    put(second,"ignored",NULL);
    review(t,"remove " TWO,NULL);
    put(second,"late","preserve");
    CHECK(mu_trees_accept(t,NULL,&cancel,text,sizeof(text)));
    check(second,"late","preserve");
    put(second,"late",NULL);
    CHECK(snprintf(moved,sizeof(moved),"%s.moved",second)>0);
    CHECK(!rename(second,moved));
    put(first,"another","new");
    review(t,"apply " ONE " another","ownership");
    CHECK(!mkdir(second,0700));
    review(t,"remove " TWO,"ownership");
    CHECK(!rmdir(second) && !rename(moved,second));
    review(t,"remove " TWO,NULL);
    expect(mu_trees_accept(t,NULL,&cancel,text,sizeof(text)));
    CHECK(access(second,F_OK) && !access(first,F_OK));
    review(t,"remove " TWO,"retired");
    review(t,"apply " ONE " another",NULL);
    put(argv[2],"mu-trees.json","{}");
    CHECK(mu_trees_accept(t,NULL,&cancel,text,sizeof(text)));
    check(argv[1],"another",NULL);
    CHECK(!mu_trees_close(t));
    return 0;
}
