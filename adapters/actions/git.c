#define _POSIX_C_SOURCE 200809L
#define _FILE_OFFSET_BITS 64
#include "git_internal.h"
#include <stdlib.h>
#include <string.h>

const char *mu_git_run(git_t *g, const place_t *at, const mu_cancel_t *cancel, const char *const *args)
{
    const char *argv[32] = {"git","--no-optional-locks","--no-replace-objects","--literal-pathspecs",
        "-c","core.hooksPath=/dev/null","-c","core.fsmonitor=false","-c","protocol.allow=never",
        "-c","submodule.recurse=false","-c","core.quotePath=true","-c","core.untrackedCache=false",
        "-c","core.trustctime=true","-c","core.fileMode=true","-c","core.ignoreStat=false",NULL};
    const char *error;
    mu_capture_t data = {.data=g->data,.capacity=MU_GIT_INVENTORY};
    size_t i = 0;
    while (argv[i]) ++i;
    for (; *args && i+1 < sizeof(argv)/sizeof(*argv); ++args) argv[i++] = *args;
    if (*args || g->files || g->execution) return "Git command owner unavailable";
    g->execution = mu_environment_open(&(mu_environment_config_t){
        .workspace=at->path, .identity=&at->id, .timeout_ms=g->timeout_ms});
    if (!g->execution) return "Git workspace changed or inaccessible";
    error = mu_environment_collect(g->execution, argv, cancel, &data);
    if (mu_environment_close(g->execution)) return "Git workspace cleanup incomplete";
    g->execution = NULL;
    if (error) return error;
    g->size = data.size;
    g->data[g->size] = 0;
    return NULL;
}

int mu_git_oid(const char *s)
{
    size_t n = s ? strlen(s) : 0;
    return (n == 40 || n == 64) && strspn(s,"0123456789abcdef") == n;
}
const char *mu_git_head(git_t *g, const place_t *at, const mu_cancel_t *cancel, char *oid)
{
    const char *error = mu_git_run(g,at,cancel,(const char *[]){"rev-parse","--show-toplevel",
        "--path-format=absolute","--git-common-dir","--verify","HEAD^{commit}",NULL});
    size_t n = strlen(at->path);
    char *path,*commit;
    struct stat st;
    if (error) return error;
    if (g->size <= n+1 || memcmp(g->data,at->path,n) || g->data[n]!='\n')
        return "Workspace must be the Git worktree root";
    if (g->data[g->size-1]!='\n' || strlen(g->data)!=g->size) return "Cannot resolve a fixed HEAD commit";
    g->data[g->size-1] = 0;
    path = g->data+n+1;
    commit = strchr(path,'\n');
    if (!commit || *path != '/' || !mu_git_oid(commit+1)) return "Cannot resolve the Git registry and commit";
    *commit++ = 0;
    if (lstat(path,&st) || !S_ISDIR(st.st_mode) || (g->bound &&
        (g->registry.device!=(uintmax_t)st.st_dev || g->registry.inode!=(uintmax_t)st.st_ino)))
        return "Git registry changed or inaccessible";
    g->registry = (mu_workspace_id_t){(uintmax_t)st.st_dev,(uintmax_t)st.st_ino};
    g->bound = 1;
    strcpy(oid,commit);
    return NULL;
}

const char *mu_git_inventory(git_t *g, const place_t *at, const mu_cancel_t *cancel,
                             const char *oid, size_t *files, size_t *bytes)
{
    size_t offset = 0;
    const size_t total = 256u*1024u*1024u;
    const char *error = mu_git_run(g,at,cancel,(const char *[]){"ls-tree","-rlz","--full-tree",oid,NULL});
    *files = *bytes = 0;
    if (error) return error;
    /* Bound the declared contents before any checkout. This is a limit
     * on Git blobs, not a filesystem quota or a bound on external filters. */
    while (offset < g->size) {
        char *row = g->data+offset, *end = memchr(row,0,g->size-offset);
        char *tab, *p;
        size_t size = 0;
        if (!end || !(tab = strchr(row,'\t')) || tab-row < 16 || strncmp(row+7,"blob ",5))
            return "Unsupported Git entry or submodule. Checkout withheld";
        p = tab;
        while (p>row && p[-1]>='0' && p[-1]<='9') --p;
        if (p==tab || p==row || p[-1]!=' ') return "Unknown Git blob size";
        for (; p<tab; ++p) {
            size_t digit = (size_t)(*p-'0');
            if (size > (total-digit)/10) return "Git blob exceeds checkout allowance";
            size = size*10+digit;
        }
        if (++*files > 32768 || size > total - *bytes) return "Checkout exceeds 32768 entries or 256 MiB";
        *bytes += size;
        offset = (size_t)(end-g->data)+1;
    }
    return NULL;
}
const char *mu_git_status(git_t *g, const place_t *at, const mu_cancel_t *cancel, int ignored, mu_text_t *out)
{
    size_t offset = 0;
    const char *error = mu_git_run(g,at,cancel,(const char *[]){"ls-files","-v","-z",NULL});
    if (error) return error;
    /* status and even unforced worktree removal can miss local edits
     * on assume-unchanged and skip-worktree entries. Do not claim a
     * complete review or authorize cleanup with those index flags. */
    while (offset < g->size) {
        const char *row = g->data+offset, *end = memchr(row,0,g->size-offset);
        if (!end || end-row < 3 || row[0]!='H' || row[1]!=' ')
            return "Git index has hidden or unmerged entries. Check git ls-files -v";
        offset = (size_t)(end-g->data)+1;
    }
    offset = 0;
    error = mu_git_run(g,at,cancel,(const char *[]){"status","--porcelain=v1","-z",
        "--no-renames","--untracked-files=all","--ignore-submodules=none",ignored ? "--ignored" : NULL,NULL});
    if (error) return error;
    if (!g->size && out) mu_text_add(out,"clean\n");
    while (offset < g->size) {
        const char *row = g->data+offset, *end = memchr(row,0,g->size-offset);
        if (!end || end-row < 4 || row[2] != ' ' || !strchr(" MADTCU?!",row[0]) ||
            !strchr(" MADTCU?!",row[1])) return "Unsupported Git status";
        if (out) {
            mu_text_add(out,"%c%c ",row[0],row[1]);
            mu_text_quote(out,row+3);
            mu_text_add(out,"\n");
            if (out->failed) return "Git status exceeds review capacity. No partial list accepted";
        }
        offset = (size_t)(end-g->data)+1;
    }
    return NULL;
}

const char *mu_git_blob(git_t *g, const place_t *at, const mu_cancel_t *cancel,
                        const char *oid, const char *path, content_t *out)
{
    const char *error = mu_git_run(g,at,cancel,(const char *[]){"ls-tree","-z",oid,"--",path,NULL});
    char *tab;
    char hash[MU_GIT_ID];
    *out = (content_t){0};
    if (error || !g->size) return error;
    tab = strchr(g->data,'\t');
    if (!tab || tab-g->data < 12 || strlen(g->data)+1 != g->size || strcmp(tab+1,path) ||
        (strncmp(g->data,"100644 blob ",12) && strncmp(g->data,"100755 blob ",12)))
        return "Only ordinary text blobs at an exact path can be transferred";
    *tab = 0;
    if (!mu_git_oid(g->data+12)) return "Unknown Git blob identity";
    strcpy(hash,g->data+12);
    out->executable = g->data[3]=='7';
    error = mu_git_run(g,at,cancel,(const char *[]){"cat-file","blob",hash,NULL});
    if (error) return error;
    if (g->size > MU_TRANSFER_BYTES || !mu_local_text((const unsigned char *)g->data,g->size))
        return "Git transfer requires NUL-free UTF-8 within 16 KiB";
    out->present = 1;
    memcpy(out->text,g->data,g->size+1);
    return NULL;
}
