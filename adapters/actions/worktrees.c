#define _POSIX_C_SOURCE 200809L
#define _FILE_OFFSET_BITS 64
#include "worktrees.h"
#include "git_internal.h"
#include "shared/json.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <unistd.h>

#define RECEIPT "mu-trees.json"
#define TREES 2u
#define RECEIPT_LIMIT (128u*1024u)
typedef struct {
    char name[20];
    place_t at;
    int attempted, removed;
} tree_t;
struct mu_trees {
    git_t git;
    place_t root, area;
    char base[MU_GIT_ID], include[MU_WORKSPACE_PATH_CAP];
    content_t seed, original;
    tree_t trees[TREES];
    size_t count;
    char *dirty, *receipt;
    size_t dirty_size;
    int planned, reserved, failed, lease, uncertain;
    tree_t *selected;
    char path[MU_WORKSPACE_PATH_CAP];
    content_t before, after;
};

static const char changed[] = "Workspace or checkout changed. Inspect again before proceeding";
static const char invalid[] = "Cannot verify this worktree receipt and directory ownership";
static const char conflict[] = "Overlapping child changes. Resolve the path manually before accepting";
static const char drift[] = "Target differs from the approved base. No replacement";
static const char busy[] = "Use an empty private directory outside the workspace for a new batch";
static int matches(const struct stat *st, mu_workspace_id_t id)
{
    return (uintmax_t)st->st_dev == id.device && (uintmax_t)st->st_ino == id.inode;
}
static int bind_place(place_t *p, const char *path, int private)
{
    struct stat st;
    if (!path || strpbrk(path,"\r\n") || path[0]!='/' || strlen(path) >= sizeof(p->path) || !mu_local_path(path+1) ||
        lstat(path,&st) || !S_ISDIR(st.st_mode) ||
        (private && (st.st_uid != geteuid() || (st.st_mode & 077u)))) return 0;
    strcpy(p->path,path);
    p->id = (mu_workspace_id_t){(uintmax_t)st.st_dev,(uintmax_t)st.st_ino};
    return 1;
}
static int below(const char *base, const char *path)
{
    size_t size = strlen(base);
    return !strncmp(base,path,size) && (!path[size] || path[size]=='/');
}

static int valid_path(const char *path)
{
    const char *s = path;
    if (!path || strlen(path) >= MU_WORKSPACE_PATH_CAP || !mu_local_path(path) ||
        !mu_local_text((const unsigned char *)path,strlen(path))) return 0;
    while (s) {
        size_t n = strcspn(s,"/");
        if (n==4 && !memcmp(s,".git",4)) return 0;
        s = s[n] ? s+n+1 : NULL;
    }
    return 1;
}
static int tree_name(mu_trees_t *t, tree_t *tree, const char *name)
{
    int n;
    if (!name || strlen(name)!=18 || strspn(name,"0123456789abcdef")!=16 ||
        name[16]!='-' || (name[17]!='1' && name[17]!='2')) return 0;
    n = snprintf(tree->at.path,sizeof(tree->at.path),"%s/%s",t->area.path,name);
    if (n<=0 || (size_t)n>=sizeof(tree->at.path)) return 0;
    strcpy(tree->name,name);
    return 1;
}
static tree_t *lookup(mu_trees_t *t, const char *name)
{
    size_t i;
    for (i=0; i<t->count; ++i) if (!strcmp(t->trees[i].name,name)) return t->trees+i;
    return NULL;
}

int mu_trees_close(mu_trees_t *t)
{
    if (!t) return 0;
    if (mu_environment_close(t->git.execution)) return 1;
    t->git.execution = NULL;
    if (t->git.files && mu_files_close(t->git.files)) return 1;
    t->git.files = NULL;
    if (t->lease>=0) {
        int fd = t->lease;
        t->lease = -1;
        if (close(fd)) return 1;
    }
    free(t->receipt);
    free(t->dirty);
    free(t->git.data);
    free(t);
    return 0;
}
static int area_fd(mu_trees_t *t)
{
    struct stat st;
    int fd;
    if (t->git.files || mu_files_open(&(mu_environment_config_t){.workspace=t->area.path,.identity=&t->area.id}, &t->git.files)) return -1;
    fd = mu_files_directory(t->git.files,".");
    if (mu_files_close(t->git.files)) { if (fd>=0) (void)close(fd); return -1; }
    t->git.files = NULL;
    if (fd>=0 && (fstat(fd,&st) || !matches(&st,t->area.id) || st.st_uid!=geteuid() || (st.st_mode & 077u))) {
        (void)close(fd); return -1;
    }
    return fd;
}

mu_trees_t *mu_trees_open(const char *workspace, const mu_workspace_id_t *expected, const char *directory,
                          uint64_t timeout_ms, const char **error)
{
    mu_trees_t *t = calloc(1,sizeof(*t));
    int fd;
    *error = "Cannot allocate worktree management state";
    if (!t) return NULL;
    t->lease = -1;
    if (!timeout_ms || timeout_ms>3600000 || !(t->git.data=malloc(MU_GIT_INVENTORY+1))) goto fail;
    t->git.timeout_ms = timeout_ms;
    *error = "Choose an existing private worktree directory (0700) separate from the workspace";
    if (!bind_place(&t->root,workspace,0) || !bind_place(&t->area,directory,1) ||
        below(workspace,directory) || below(directory,workspace) ||
        (expected && (expected->device!=t->root.id.device || expected->inode!=t->root.id.inode))) goto fail;
    fd = area_fd(t);
    if (fd<0) goto fail;
    t->lease = fd;
    *error = "Worktree directory in use or lock unavailable";
    if (flock(fd,LOCK_EX|LOCK_NB)) goto fail;
    *error = NULL;
    return t;
fail:
    (void)mu_trees_close(t);
    return NULL;
}
const char *mu_trees_base(const mu_trees_t *t) { return t->base; }

static int empty_area(mu_trees_t *t)
{
    int fd = area_fd(t), empty = 0;
    DIR *dir;
    struct dirent *entry;
    if (fd<0) return 0;
    dir = fdopendir(fd);
    if (!dir) { (void)close(fd); return 0; }
    errno = 0;
    while ((entry = readdir(dir)) != NULL)
        if (strcmp(entry->d_name,".") && strcmp(entry->d_name,"..")) break;
    empty = !entry && !errno;
    return !closedir(dir) && empty;
}
static int same(const content_t *a, const content_t *b)
{
    return a->present==b->present && a->executable==b->executable && !strcmp(a->text,b->text);
}
static const char *read_content(const place_t *at, const char *path, const mu_cancel_t *cancel, content_t *out)
{
    char full[MU_WORKSPACE_PATH_CAP*2];
    const char *error;
    mu_workspace_result_t result;
    struct stat st;
    size_t size;
    *out = (content_t){0};
    result = mu_workspace_read_text(at->path,&at->id,path,cancel,out->text,sizeof(out->text),&size,NULL,&error);
    if (result==MU_WORKSPACE_MISSING) return NULL;
    if (result!=MU_WORKSPACE_OK) return error ? error : "Cannot read selected text";
    if (snprintf(full,sizeof(full),"%s/%s",at->path,path)<0 || lstat(full,&st) || !S_ISREG(st.st_mode)) return changed;
    out->present = 1;
    out->executable = (st.st_mode & S_IXUSR)!=0;
    return NULL;
}
static void preview(mu_text_t *out, const char *path, const content_t *before, const content_t *after)
{
    mu_text_add(out,"Selected file ");
    mu_text_quote(out,path);
    mu_text_add(out,"\n- ");
    if (before->present) mu_text_quote(out,before->text);
    else mu_text_add(out,"(absent)");
    mu_text_add(out,"\n+ ");
    mu_text_quote(out,after->text);
    mu_text_add(out,"\n");
}
static const char *install(mu_trees_t *t, const place_t *at, const char *path, const char *before,
                           const char *after, const mu_cancel_t *cancel, mu_changes_t *changes, mu_text_t *result)
{
    mu_tool_output_t out = {0};
    mu_install_t operation = {path,before,after};
    const char *error = NULL;
    if (t->git.files || mu_files_open(&(mu_environment_config_t){.workspace=at->path,.identity=&at->id,.write=1}, &t->git.files)) return changed;
    if (mu_files_install(t->git.files,&operation,cancel,&out,changes)) error = "Transfer observation unavailable";
    else {
        if (result) mu_text_add(result,"%.*s\n",(int)out.output.size,(const char *)out.output.data);
        if (out.status != MU_ACTION_OK) error = "Transfer not confirmed. Inspect the target and receipt";
    }
    if (mu_files_close(t->git.files)) return "Transfer cleanup incomplete";
    t->git.files = NULL;
    return error;
}

const char *mu_trees_plan(mu_trees_t *t, const char *const *names, size_t count, const char *include,
                          const mu_cancel_t *cancel, char *note, size_t capacity)
{
    size_t i, files, bytes;
    mu_text_t out = {note,0,capacity,0};
    const char *error;
    if (t->count || !count || count>TREES || !empty_area(t)) return busy;
    for (i=0; i<count; ++i) {
        if (!tree_name(t,t->trees+i,names[i]) || lookup(t,names[i])) return invalid;
        ++t->count;
    }
    error = mu_git_head(&t->git,&t->root,cancel,t->base);
    if (!error) error = mu_git_inventory(&t->git,&t->root,cancel,t->base,&files,&bytes);
    if (error) return error;
    mu_text_add(&out,"Detached Git worktrees in ");
    mu_text_quote(&out,t->area.path);
    mu_text_add(&out,"\nBase %s   %zu entries   %zu blob bytes per checkout\n"
        "Share Git metadata. No sandbox, merge or automatic deletion.\n"
        "Main changes (index/worktree, ?? untracked) excluded except the explicit selection below:\n",t->base,files,bytes);
    error = mu_git_status(&t->git,&t->root,cancel,0,&out);
    if (error) return error;
    t->dirty_size = t->git.size;
    if (t->dirty_size) {
        t->dirty = malloc(t->dirty_size);
        if (!t->dirty) return "Cannot retain Git review";
        memcpy(t->dirty,t->git.data,t->dirty_size);
    }
    if (include) {
        if (!valid_path(include)) return "Invalid --include file";
        strcpy(t->include,include);
        error = mu_git_blob(&t->git,&t->root,cancel,t->base,include,&t->original);
        if (!error) error = read_content(&t->root,include,cancel,&t->seed);
        if (error) return error;
        if (!t->seed.present || t->seed.executable != t->original.executable || same(&t->seed,&t->original))
            return "Select one changed or new text file without mode changes";
        mu_text_add(&out,"Copy this selection to every write child and save its plaintext in " RECEIPT ":\n");
        preview(&out,include,&t->original,&t->seed);
    }
    if (out.failed) return "Worktree preview exceeds capacity";
    t->planned = 1;
    return NULL;
}

static int add_identity(yyjson_mut_doc *d, yyjson_mut_val *item, mu_workspace_id_t id)
{
    return item && yyjson_mut_obj_add_uint(d,item,"device",id.device) &&
        yyjson_mut_obj_add_uint(d,item,"inode",id.inode);
}
static const char *save_receipt(mu_trees_t *t, const mu_cancel_t *cancel)
{
    yyjson_mut_doc *d = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *info, *items;
    const char *error = "Cannot save worktree receipt";
    char *text = NULL;
    size_t i, n;
    if (!d) return error;
    info = yyjson_mut_obj(d);
    if (!add_identity(d,info,t->root.id) || !yyjson_mut_obj_add_uint(d,info,"format",1) ||
        !add_identity(d,yyjson_mut_obj_add_obj(d,info,"registry"),t->git.registry) ||
        !yyjson_mut_obj_add_str(d,info,"base",t->base) ||
        !yyjson_mut_obj_add_str(d,info,"include",t->include) ||
        !yyjson_mut_obj_add_str(d,info,"seed",t->seed.text) ||
        !(items = yyjson_mut_obj_add_arr(d,info,"trees"))) goto done;
    for (i=0; i<t->count; ++i) {
        tree_t *tree = t->trees+i;
        yyjson_mut_val *item = yyjson_mut_arr_add_obj(d,items);
        if (!add_identity(d,item,tree->at.id) || !yyjson_mut_obj_add_str(d,item,"name",tree->name) ||
            !yyjson_mut_obj_add_bool(d,item,"removed",tree->removed!=0)) goto done;
    }
    text = yyjson_mut_val_write(info,0,&n);
    if (text && n<=RECEIPT_LIMIT) error = install(t,&t->area,RECEIPT,t->receipt,text,cancel,NULL,NULL);
done:
    free(text);
    yyjson_mut_doc_free(d);
    return error;
}
static int identity(yyjson_val *record, mu_workspace_id_t *id)
{
    yyjson_val *dev = yyjson_obj_get(record,"device"), *ino = yyjson_obj_get(record,"inode");
    if (!yyjson_is_uint(dev) || !yyjson_is_uint(ino)) return 0;
    *id = (mu_workspace_id_t){yyjson_get_uint(dev),yyjson_get_uint(ino)};
    return 1;
}
static const char *load_receipt(mu_trees_t *t, const mu_cancel_t *cancel)
{
    yyjson_val *root, *trees, *item;
    mu_json_t doc = {0};
    mu_workspace_id_t id;
    size_t size, i, n;
    int fd = area_fd(t);
    const char *base, *path, *seed, *error;
    if (fd<0 || close(fd)) return invalid;
    if (mu_workspace_read_text(t->area.path,&t->area.id,RECEIPT,cancel,t->git.data,RECEIPT_LIMIT+1,&size,NULL,&error)
        !=MU_WORKSPACE_OK) return "Cannot read " RECEIPT " in the selected directory";
    error = invalid;
    if (!mu_json_read(&doc,t->git.data,size,RECEIPT_LIMIT)) goto done;
    root = yyjson_doc_get_root(doc.doc);
    trees = yyjson_obj_get(root,"trees");
    path = mu_json_string(yyjson_obj_get(root,"include"));
    seed = mu_json_string(yyjson_obj_get(root,"seed"));
    base = mu_json_string(yyjson_obj_get(root,"base"));
    if (!mu_json_tree(root) || yyjson_obj_size(root)!=8 || yyjson_get_uint(yyjson_obj_get(root,"format"))!=1 ||
        !identity(yyjson_obj_get(root,"registry"),&t->git.registry) ||
        !identity(root,&id) || id.device!=t->root.id.device || id.inode!=t->root.id.inode ||
        !mu_git_oid(base) || !path || (*path && !valid_path(path)) || !seed || strlen(seed)>MU_TRANSFER_BYTES ||
        (!*path && *seed) || !yyjson_arr_size(trees) || yyjson_arr_size(trees)>TREES) goto done;
    t->git.bound = 1;
    strcpy(t->base,base);
    strcpy(t->include,path);
    strcpy(t->seed.text,seed);
    t->seed.present = !!*path;
    t->count = 0;
    yyjson_arr_foreach(trees,i,n,item) {
        tree_t *tree = t->trees+i;
        yyjson_val *removed = yyjson_obj_get(item,"removed");
        if (yyjson_obj_size(item)!=4 || !yyjson_is_bool(removed) || !identity(item,&tree->at.id) ||
            !tree_name(t,tree,mu_json_string(yyjson_obj_get(item,"name"))) || lookup(t,tree->name)) goto done;
        tree->removed = yyjson_is_true(removed);
        ++t->count;
    }
    free(t->receipt);
    t->receipt = strdup(t->git.data);
    if (!t->receipt) goto done;
    error = NULL;
done:
    mu_json_close(&doc);
    return error;
}

static const char *reserve(mu_trees_t *t, const mu_cancel_t *cancel)
{
    char head[MU_GIT_ID];
    size_t i;
    int fd;
    const char *error = mu_git_head(&t->git,&t->root,cancel,head);
    if (error || strcmp(head,t->base) || !empty_area(t)) return changed;
    error = mu_git_status(&t->git,&t->root,cancel,0,NULL);
    if (error || t->dirty_size!=t->git.size ||
        (t->dirty_size && memcmp(t->dirty,t->git.data,t->dirty_size))) return changed;
    if (*t->include) {
        content_t current;
        if (read_content(&t->root,t->include,cancel,&current) || !same(&current,&t->seed)) return changed;
    }
    /* Reserve identities before invoking Git. A crash can leave an empty
     * directory. It cannot turn an arbitrary existing checkout into ours. */
    fd = area_fd(t);
    if (fd<0) return changed;
    for (i=0; i<t->count; ++i) {
        tree_t *tree = t->trees+i;
        struct stat st;
        if (mkdirat(fd,tree->name,0700) || fstatat(fd,tree->name,&st,AT_SYMLINK_NOFOLLOW) ||
            !S_ISDIR(st.st_mode) || st.st_uid != geteuid()) break;
        tree->at.id = (mu_workspace_id_t){(uintmax_t)st.st_dev, (uintmax_t)st.st_ino};
    }
    if (close(fd) || i!=t->count) return "Cannot reserve private directories. Inspect partial entries";
    error = save_receipt(t,cancel);
    if (!error) t->reserved = 1;
    return error;
}

static const char *verify(mu_trees_t *t, tree_t *tree, const mu_cancel_t *cancel)
{
    char head[MU_GIT_ID];
    const char *error;
    size_t offset = 0;
    struct stat st;
    if (tree->removed || lstat(tree->at.path,&st) || !S_ISDIR(st.st_mode) || st.st_uid != geteuid() || !matches(&st,tree->at.id))
        return invalid;
    error = mu_git_head(&t->git,&tree->at,cancel,head);
    if (error || strcmp(head,t->base)) return changed;
    error = mu_git_run(&t->git,&t->root,cancel,(const char *[]){"worktree","list","--porcelain",NULL});
    if (error) return error;
    if (strlen(t->git.data)!=t->git.size) return invalid;
    /* Older Git versions do not offer -z for the registry. Accept only
     * canonical, single-line roots and a complete detached record. */
    for (offset=0; offset<t->git.size; ++offset)
        if (t->git.data[offset]=='\n') t->git.data[offset] = 0;
    offset = 0;
    while (offset<t->git.size) {
        const char *row = t->git.data+offset;
        size_t n = strlen(row);
        if (n>=t->git.size-offset) break;
        offset += n+1;
        if (!strncmp(row,"worktree ",9) && !strcmp(row+9,tree->at.path)) {
            const char *oid = t->git.data+offset;
            if (strncmp(oid,"HEAD ",5) || strcmp(oid+5,t->base)) return invalid;
            offset += strlen(oid)+1;
            return offset<t->git.size && !strcmp(t->git.data+offset,"detached") ? NULL : invalid;
        }
    }
    return invalid;
}

const char *mu_trees_create(mu_trees_t *t, const char *name, const mu_cancel_t *cancel,
                            const char **root, mu_workspace_id_t *id)
{
    tree_t *tree = lookup(t,name);
    const char *error;
    if (!t->planned || !tree || tree->attempted || t->failed) return "No unused approval for this worktree";
    tree->attempted = 1;
    if (!t->reserved && (error=reserve(t,cancel))!=NULL) { t->failed = 1; return error; }
    error = mu_git_run(&t->git,&t->root,cancel,
        (const char *[]){"worktree","add","--detach","--",tree->at.path,t->base,NULL});
    if (error) return "Git checkout incomplete. Inspect the reserved directory";
    error = verify(t,tree,cancel);
    if (!error && *t->include)
        error = install(t,&tree->at,t->include,t->original.present ? t->original.text : NULL,t->seed.text,cancel,NULL,NULL);
    if (error) return error;
    *root = tree->at.path; *id = tree->at.id;
    return NULL;
}
const char *mu_trees_changes(mu_trees_t *t, const char *name, const mu_cancel_t *cancel, char *text, size_t capacity)
{
    mu_text_t out = {text,0,capacity,0};
    tree_t *tree = lookup(t,name);
    const char *error = tree ? verify(t,tree,cancel) : invalid;
    if (!error) error = mu_git_status(&t->git,&tree->at,cancel,0,&out);
    return error;
}

static const char *clean(mu_trees_t *t, tree_t *tree, const mu_cancel_t *cancel)
{
    char head[MU_GIT_ID];
    const char *error = mu_git_head(&t->git,&t->root,cancel,head);
    if (!error) error = verify(t,tree,cancel);
    if (!error) error = mu_git_status(&t->git,&tree->at,cancel,1,NULL);
    if (error) return error;
    return t->git.size ? "Checkout is not clean, including untracked or ignored files. Retained" : NULL;
}

/* Compare all three byte sequences even if Git reports a clean index.
 * A selected local seed is part of the reviewed baseline for both children.
 * Sharing a changed path is a conflict even for identical child results. */
static const char *compare(mu_trees_t *t, const mu_cancel_t *cancel, content_t *before, content_t *after)
{
    content_t baseline, other;
    tree_t *tree = t->selected;
    char head[MU_GIT_ID];
    const char *error = mu_git_head(&t->git,&t->root,cancel,head);
    size_t i;
    if (error || strcmp(t->base,head)) return changed;
    if ((error = verify(t,tree,cancel))!=NULL ||
        (error = mu_git_blob(&t->git,&t->root,cancel,t->base,t->path,&baseline))!=NULL ||
        (error = read_content(&t->root,t->path,cancel,before))!=NULL ||
        (error = read_content(&tree->at,t->path,cancel,after))!=NULL) return error;
    if (!strcmp(t->include,t->path)) {
        t->seed.executable = baseline.executable;
        baseline = t->seed;
    }
    if (!same(before,&baseline)) return drift;
    if (!after->present || after->executable != baseline.executable)
        return "Missing file or executable mode change. Review manually";
    if (same(after,before)) return "No child content change relative to the selected base";
    for (i=0; i<t->count; ++i) {
        tree_t *sibling = t->trees+i;
        struct stat st;
        if (sibling==tree) continue;
        if (sibling->removed && lstat(sibling->at.path,&st) && errno==ENOENT) continue;
        if ((error=verify(t,sibling,cancel))!=NULL ||
            (error=read_content(&sibling->at,t->path,cancel,&other))!=NULL) return error;
        if (!same(&other,&baseline)) return conflict;
    }
    return NULL;
}
const char *mu_trees_review(mu_trees_t *t, const char *args, const mu_cancel_t *cancel,
                            char *text, size_t capacity, int *pending)
{
    const char *error, *path = NULL, *id;
    static const char usage[] = "Use apply ID PATH or remove ID. Omit arguments to list worktrees";
    mu_text_t out = {text,0,capacity,0};
    char name[20];
    size_t i;
    *pending = 0;
    if (t->planned) return busy;
    t->selected = NULL; t->path[0] = 0;
    error = load_receipt(t,cancel);
    if (error) return error;
    mu_text_add(&out,"Git worktrees   base %s\nDirectory ",t->base);
    mu_text_quote(&out,t->area.path);
    mu_text_add(&out,"\n");
    if (*t->include) {
        mu_text_add(&out,"Included file ");
        mu_text_quote(&out,t->include);
        mu_text_add(&out,"\n");
    }
    if (!*args) {
        for (i=0; i<t->count; ++i) {
            tree_t *tree = t->trees+i;
            mu_text_add(&out,"Child %s\n",tree->name);
            if (tree->removed) { mu_text_add(&out,"Removed after confirmation\n"); continue; }
            error = verify(t,tree,cancel);
            if (!error) error = mu_git_status(&t->git,&tree->at,cancel,0,&out);
            if (error) mu_text_add(&out,"UNVERIFIED   %s\n",error);
        }
        mu_text_add(&out,"apply ID PATH   preview one file\nremove ID   review a clean checkout\n");
    } else {
        if (!strncmp(args,"apply ",6)) {
            id = args+6;
            path = strchr(id,' ');
            if (!path || path-id != 18 || !valid_path(++path)) return usage;
        } else if (!strncmp(args,"remove ",7) && strlen(args+7)==18) id = args+7;
        else return usage;
        memcpy(name,id,18); name[18] = 0;
        t->selected = lookup(t,name);
        if (!t->selected || t->selected->removed) { t->selected = NULL; return "Unknown or retired child ID"; }
        mu_text_add(&out,"Child %s\n",name);
        if (path) {
            strcpy(t->path,path);
            error = compare(t,cancel,&t->before,&t->after);
            if (error) goto fail;
            mu_text_add(&out,"Replace in main workspace ");
            mu_text_quote(&out,t->root.path);
            mu_text_add(&out,"\nIndex unchanged. Recheck the integrated result.\n");
            preview(&out,path,&t->before,&t->after);
        } else {
            error = clean(t,t->selected,cancel);
            if (error) goto fail;
            mu_text_add(&out,"Remove clean detached checkout ");
            mu_text_quote(&out,t->selected->at.path);
            mu_text_add(&out,"\nThe receipt and other worktrees will remain.\n");
        }
    }
    if (out.failed) { error = "Cannot display complete review"; goto fail; }
    *pending = t->selected != NULL;
    return NULL;
fail:
    t->selected = NULL;
    return error;
}

int mu_trees_uncertain(const mu_trees_t *t) { return t->uncertain; }

const char *mu_trees_accept(mu_trees_t *t, mu_changes_t *changes, const mu_cancel_t *cancel,
                            char *text, size_t capacity)
{
    mu_text_t out = {text,0,capacity,0};
    const char *error = NULL;
    tree_t *tree = t->selected;
    size_t n;
    if (capacity) *text = 0;
    if (!tree) return "No pending worktree approval";
    if (capacity<=MU_LOCAL_OUTPUT_CAP) { t->selected = NULL; return "Receipt capacity unavailable"; }
    if (mu_workspace_read_text(t->area.path,&t->area.id,RECEIPT,cancel,t->git.data,RECEIPT_LIMIT+1,&n,NULL,&error)
        !=MU_WORKSPACE_OK || !t->receipt || strcmp(t->git.data,t->receipt)) {
        t->selected = NULL;
        return invalid;
    }
    if (t->path[0]) {
        content_t before, after;
        error = compare(t,cancel,&before,&after);
        t->selected = NULL;
        if (error) return error;
        if (!same(&t->before,&before) || !same(&t->after,&after)) return changed;
        t->uncertain = 1;
        error = install(t,&t->root,t->path,before.present ? before.text : NULL,after.text,cancel,changes,&out);
    } else {
        t->selected = NULL;
        error = clean(t,tree,cancel);
        if (error) return error;
        t->uncertain = 1;
        error = mu_git_run(&t->git,&t->root,cancel,
            (const char *[]){"worktree","remove","--",tree->at.path,NULL});
        if (error) return "Worktree removal not confirmed. Inspect directory and Git registration";
        tree->removed = 1;
        if (save_receipt(t,cancel)) return "Worktree removed. Receipt update unconfirmed. Inspect before continuing";
        mu_text_add(&out,"Removed clean worktree %s. Local receipt retained.\n",tree->name);
    }
    if (!error && !out.failed) t->uncertain = 0;
    return out.failed ? "Receipt incomplete. Inspect the result" : error;
}
