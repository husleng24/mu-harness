#include "mu_experience.h"
#include "check.h"
#include <string.h>

static void learn(void)
{
    mu_experience_t a = {0}, b = {0};
    char path[1024] = "unchanged";
    char src[] = "team/mint/code.ini";
    CHECK(mu_experience_predict(&a, "sky", path, sizeof(path)) == MU_EXPERIENCE_INSUFFICIENT);
    CHECK(mu_experience_add(&a, "mint", src) == MU_EXPERIENCE_INSUFFICIENT);
    src[0] = 'x';
    CHECK(mu_experience_add(&a, "mint", "team/mint/code.ini") == MU_EXPERIENCE_INSUFFICIENT);
    CHECK(mu_experience_add(&a, "rosebud", "team/rosebud/code.ini") == MU_EXPERIENCE_MATCH);
    CHECK(mu_experience_predict(&a, "../sky", path, sizeof(path)) == MU_EXPERIENCE_INVALID);
    CHECK(mu_experience_predict(&a, "sky", path, strlen("team/sky/code.ini")) == MU_EXPERIENCE_FULL);
    CHECK(!strcmp(path, "unchanged"));
    CHECK(mu_experience_predict(&a, "sky", path, sizeof("team/sky/code.ini")) == MU_EXPERIENCE_MATCH);
    CHECK(!strcmp(path, "team/sky/code.ini"));
    CHECK(mu_experience_add(&b, "rosebud", "alt/rosebud.cfg") == MU_EXPERIENCE_INSUFFICIENT);
    CHECK(mu_experience_add(&b, "mint", "alt/mint.cfg") == MU_EXPERIENCE_MATCH);
    CHECK(mu_experience_predict(&b, "sky", path, sizeof(path)) == MU_EXPERIENCE_MATCH);
    CHECK(!strcmp(path, "alt/sky.cfg"));
    CHECK(mu_experience_add(&a, "dawn", "else/dawn/code.ini") == MU_EXPERIENCE_CONFLICT);
    CHECK(mu_experience_add(&a, "lake", "team/lake/code.ini") == MU_EXPERIENCE_CONFLICT);
    CHECK(mu_experience_predict(&a, "sky", path, sizeof(path)) == MU_EXPERIENCE_CONFLICT);
    CHECK(!strcmp(path, "alt/sky.cfg"));
    CHECK(mu_experience_predict(&b, "blue-sky_2", path, sizeof(path)) == MU_EXPERIENCE_MATCH);
    CHECK(!strcmp(path, "alt/blue-sky_2.cfg"));
}

static void repository_names(void)
{
    mu_experience_t headers = {0}, tests = {0}, ambiguous = {0};
    char path[96];
    CHECK(mu_experience_add(&headers, "workspace_id", "include/mu_workspace_id.h") == MU_EXPERIENCE_INSUFFICIENT);
    CHECK(mu_experience_add(&headers, "memory", "include/mu_memory.h") == MU_EXPERIENCE_MATCH);
    CHECK(mu_experience_predict(&headers, "session", path, sizeof(path)) == MU_EXPERIENCE_MATCH);
    CHECK(!strcmp(path, "include/mu_session.h"));
    CHECK(mu_experience_add(&tests, "run", "tests/test_run.c") == MU_EXPERIENCE_INSUFFICIENT);
    CHECK(mu_experience_add(&tests, "approval", "tests/test_approval.c") == MU_EXPERIENCE_MATCH);
    CHECK(mu_experience_predict(&tests, "run_memory", path, sizeof(path)) == MU_EXPERIENCE_MATCH);
    CHECK(!strcmp(path, "tests/test_run_memory.c"));
    CHECK(mu_experience_add(&ambiguous, "test", "tests/test_test.c") == MU_EXPERIENCE_CONFLICT);
}

static void reject(void)
{
    const char *cases[] = {"x/x.ini", "a/xx", "x-old.ini", "../x", "a/./x", "/x", "x//file", "x/", "x a"};
    mu_experience_t e = {0};
    char path[1025], out[1025] = "untouched", key[130];
    size_t i;
    for (i = 0; i < sizeof(cases)/sizeof(*cases); ++i) {
        mu_experience_t bad = {0};
        CHECK(mu_experience_add(&bad, "x", cases[i]) == MU_EXPERIENCE_CONFLICT);
    }
    CHECK(mu_experience_add(NULL, "x", "x") == MU_EXPERIENCE_INVALID);
    CHECK(mu_experience_add(&e, NULL, "x") == MU_EXPERIENCE_INVALID);
    CHECK(mu_experience_add(&e, "x", "") == MU_EXPERIENCE_INVALID);
    CHECK(mu_experience_predict(&e, "", out, sizeof(out)) == MU_EXPERIENCE_INVALID);
    CHECK(mu_experience_predict(&e, "a.b", out, sizeof(out)) == MU_EXPERIENCE_INVALID);
    memset(key, 'v', 129); key[129] = 0;
    CHECK(mu_experience_predict(&e, key, out, sizeof(out)) == MU_EXPERIENCE_INVALID);
    memset(path, 'a', sizeof(path));
    path[1021] = '/'; path[1022] = 'x'; path[1024] = 0;
    CHECK(mu_experience_add(&e, "x", path) == MU_EXPERIENCE_FULL);
    path[1023] = 0;
    CHECK(mu_experience_add(&e, "x", path) == MU_EXPERIENCE_INSUFFICIENT);
    path[1022] = 'y';
    CHECK(mu_experience_add(&e, "y", path) == MU_EXPERIENCE_MATCH);
    CHECK(mu_experience_predict(&e, "zz", out, sizeof(out)) == MU_EXPERIENCE_FULL);
    CHECK(!strcmp(out, "untouched"));
    CHECK(mu_experience_predict(&e, "z", out, 1024) == MU_EXPERIENCE_MATCH);
    CHECK(out[1022] == 'z' && !out[1023]);
}

int main(void)
{
    learn();
    repository_names();
    reject();
    return 0;
}
