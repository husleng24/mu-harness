#define _GNU_SOURCE
#include "actions/local_tools.h"
#include "workspace/changes.h"
#include "shared/json.h"
#include "check.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/xattr.h>
#include <unistd.h>

static int sync_fault, write_fault, short_write, close_fault, unlink_fault, create_race, cancel_after_sync, cancelled_flag, uncertain_rename;
static int directory_close_fault, closed_directory, read_close_fault, reopen_fault;
static int grow_on_reopen;
static size_t cancel_queries, cancel_at;
static size_t fail_allocation;
static const char *change_on_sync;
void *__real_malloc(size_t size);
ssize_t __real_write(int fd, const void *data, size_t size);
int __real_fsync(int fd);
int __real_close(int fd);
int __real_unlinkat(int fd, const char *path, int flags);
#ifdef MU_TEST_RENAME_SYSCALL
#include <sys/syscall.h>
long __real_syscall(long number, ...);
static int __real_renameat2(int a, const char *old, int b, const char *next, unsigned int flags)
{
    return (int)__real_syscall(SYS_renameat2, a, old, b, next, flags);
}
#else
int __real_renameat2(int a, const char *old, int b, const char *next, unsigned int flags);
#endif

void *__wrap_malloc(size_t size)
{
    if (fail_allocation && !--fail_allocation) return NULL;
    return __real_malloc(size);
}

ssize_t __wrap_write(int fd, const void *data, size_t size)
{
    if (write_fault) { write_fault = 0; errno = ENOSPC; return -1; }
    if (short_write && size > 1) { short_write = 0; return __real_write(fd, data, 1); }
    return __real_write(fd, data, size);
}
int __wrap_fsync(int fd)
{
    struct stat info;
    CHECK(fstat(fd, &info) == 0);
    if (change_on_sync != NULL && S_ISREG(info.st_mode)) {
        int target = open(change_on_sync, O_WRONLY | O_TRUNC);
        change_on_sync = NULL;
        CHECK(target >= 0 && __real_write(target, "external\n", 9) == 9 && __real_close(target) == 0);
    }
    if ((sync_fault == 1 && S_ISREG(info.st_mode)) || (sync_fault == 2 && S_ISDIR(info.st_mode))) {
        sync_fault = 0; errno = EIO; return -1;
    }
    if (cancel_after_sync && S_ISDIR(info.st_mode)) { cancel_after_sync = 0; cancelled_flag = 1; }
    return __real_fsync(fd);
}
#ifdef MU_TEST_OPEN
#define __real_open64 __real_open
#define __wrap_open64 __wrap_open
#endif
int __real_open64(const char *path, int flags, ...);
int __wrap_open64(const char *path, int flags, ...)
{
    mode_t mode = 0;
    if (reopen_fault && !strncmp(path, "/proc/self/fd/", 14)) { errno = EIO; return -1; }
    if (grow_on_reopen && !strncmp(path, "/proc/self/fd/", 14)) {
        int fd = __real_open64(path, O_WRONLY | O_APPEND);
        grow_on_reopen = 0;
        CHECK(fd >= 0 && __real_write(fd, "more", 4) == 4 && !__real_close(fd));
    }
    if (flags & O_CREAT || (flags & O_TMPFILE) == O_TMPFILE) {
        va_list ap;
        va_start(ap, flags); mode = va_arg(ap, mode_t); va_end(ap);
    }
    return __real_open64(path, flags, mode);
}
int __wrap_close(int fd)
{
    struct stat info;
    if (reopen_fault && (fcntl(fd, F_GETFL) & O_PATH)) {
        reopen_fault = 0;
        CHECK(__real_close(fd) == 0);
        errno = EIO; return -1;
    }
    if (directory_close_fault && fstat(fd, &info) == 0 && S_ISDIR(info.st_mode)) {
        directory_close_fault = 0; closed_directory = fd;
        CHECK(__real_close(fd) == 0);
        errno = EIO; return -1;
    }
    if ((close_fault || read_close_fault) && fstat(fd, &info) == 0 && S_ISREG(info.st_mode) &&
        (fcntl(fd, F_GETFL) & (O_ACCMODE | O_PATH)) == (read_close_fault ? O_RDONLY : O_RDWR)) {
        close_fault = read_close_fault = 0;
        CHECK(__real_close(fd) == 0);
        errno = EIO; return -1;
    }
    return __real_close(fd);
}
int __wrap_unlinkat(int fd, const char *path, int flags)
{
    if (unlink_fault && strncmp(path, ".mu-write-", 10) == 0) { --unlink_fault; errno = EACCES; return -1; }
    return __real_unlinkat(fd, path, flags);
}
int __wrap_renameat2(int a, const char *old, int b, const char *next, unsigned int flags)
{
    if (create_race) {
        int fd = openat(b, next, O_CREAT | O_EXCL | O_WRONLY, 0600);
        create_race = 0;
        CHECK(fd >= 0 && __real_write(fd, "other", 5) == 5 && __real_close(fd) == 0);
    }
    if (uncertain_rename) {
        uncertain_rename = 0;
        CHECK(__real_renameat2(a, old, b, next, flags) == 0);
        errno = EIO; return -1;
    }
    return __real_renameat2(a, old, b, next, flags);
}
#ifdef MU_TEST_RENAME_SYSCALL
/* This fixture only launches file operations. Intercept the same exclusive
 * creation syscall on libc implementations without a renameat2 wrapper. */
long __wrap_syscall(long number, ...)
{
    va_list args;
    char *old, *next;
    int a, b;
    unsigned int flags;
    CHECK(number == SYS_renameat2);
    va_start(args, number);
    a = va_arg(args,int); old = va_arg(args,char *);
    b = va_arg(args,int); next = va_arg(args,char *);
    flags = va_arg(args,unsigned int);
    va_end(args);
    return __wrap_renameat2(a,old,b,next,flags);
}
#endif
static mu_bytes_t bytes(const char *s) { return (mu_bytes_t){(const unsigned char *)s, strlen(s)}; }
static void save(const char *path, const void *text, size_t size)
{
    int fd = open(path, O_CREAT | O_TRUNC | O_WRONLY, 0600);
    CHECK(fd >= 0 && __real_write(fd, text, size) == (ssize_t)size && __real_close(fd) == 0);
}
static void contents(const char *path, const char *expected)
{
    char data[8192];
    int fd = open(path, O_RDONLY);
    ssize_t n;
    CHECK(fd >= 0);
    n = read(fd, data, sizeof(data));
    CHECK(n >= 0 && (size_t)n == strlen(expected) && memcmp(data, expected, (size_t)n) == 0 && close(fd) == 0);
}
static char *arguments(const char *path, const char *before, const char *after, int overwrite)
{
    yyjson_mut_doc *doc = yyjson_mut_doc_new(NULL);
    yyjson_mut_val *root;
    char *result;
    CHECK(doc != NULL && (root = yyjson_mut_obj(doc)) != NULL);
    yyjson_mut_doc_set_root(doc, root);
    CHECK(yyjson_mut_obj_add_str(doc, root, "path", path));
    if (before != NULL) {
        yyjson_mut_val *edits = yyjson_mut_arr(doc), *item = yyjson_mut_obj(doc);
        CHECK(edits && item && yyjson_mut_obj_add_val(doc, root, "edits", edits));
        CHECK(yyjson_mut_arr_add_val(edits, item));
        CHECK(yyjson_mut_obj_add_str(doc, item, "old_text", before));
        CHECK(yyjson_mut_obj_add_str(doc, item, "new_text", after));
    } else {
        CHECK(yyjson_mut_obj_add_str(doc, root, "content", after));
        CHECK(yyjson_mut_obj_add_bool(doc, root, "overwrite", overwrite != 0));
    }
    result = yyjson_mut_write(doc, 0, NULL);
    CHECK(result != NULL);
    yyjson_mut_doc_free(doc);
    return result;
}
static int cancel_now(void *context) { (void)context; return 1; }
static int cancel_flag(void *context)
{
    (void)context;
    return cancelled_flag || (cancel_at != 0 && ++cancel_queries >= cancel_at);
}
static mu_tool_output_t invoke(mu_tool_adapter_t *tools, void *state, const char *name, const char *args, int cancelled)
{
    mu_request_t request = {0};
    mu_cancel_t cancel = {cancelled ? cancel_now : cancel_flag, NULL};
    mu_tool_output_t out;
    request.kind = MU_ACTION_REQUEST; request.id = 91;
    request.data.action.action = (mu_action_t){1, bytes(name), bytes(args)};
    CHECK(tools->validate(state, &request.data.action.action) == 0);
    if (tools->guard) {
        mu_cancel_t active = {0};
        CHECK(!tools->guard(state, &request, &active).size);
        CHECK(!tools->guard(state, &request, &active).size);
    }
    /* Inject execution cancellation only after both review checks passed. */
    CHECK(tools->execute(state, &request, &cancel, &out) == 0);
    CHECK(out.request_id == 91 && out.output.size <= tools->max_output_bytes);
    return out;
}
static mu_tool_output_t mutate(mu_tool_adapter_t *tools, void *state, const char *path, const char *before, const char *after, int overwrite)
{
    char *args = arguments(path, before, after, overwrite);
    mu_tool_output_t out = invoke(tools, state, before == NULL ? "write_file" : "apply_edits", args, 0);
    free(args);
    return out;
}
static void result(mu_tool_output_t out, mu_action_status_t status, int applied, int durable, const char *error)
{
    mu_json_t json = {0};
    yyjson_val *root;
    CHECK(out.status == status && mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    root = yyjson_doc_get_root(json.doc);
    CHECK(yyjson_is_bool(yyjson_obj_get(root, "applied")) && yyjson_get_bool(yyjson_obj_get(root, "applied")) == (applied != 0));
    CHECK(yyjson_get_bool(yyjson_obj_get(root, "durability_confirmed")) == (durable != 0));
    CHECK(yyjson_equals_str(yyjson_obj_get(root, "error"), error));
    mu_json_close(&json);
}
/* Refused overwrites do not reach installation. Check both the review
 * and the same target checks exercised independently by exact edits. */
static void unsafe_target(mu_tool_adapter_t *tools, void *state, const char *path, const char *reason)
{
    mu_request_t r = {.kind = MU_ACTION_REQUEST, .id = 92};
    mu_cancel_t active = {0};
    mu_tool_output_t out;
    char *args = arguments(path, NULL, "x", 1);
    r.data.action.action = (mu_action_t){1, bytes("write_file"), bytes(args)};
    CHECK(!tools->validate(state, &r.data.action.action));
    CHECK(tools->guard(state, &r, &active).size);
    CHECK(!tools->execute(state, &r, &active, &out));
    result(out, MU_ACTION_ERROR, 0, 0, "missing_write_review");
    free(args);
    result(mutate(tools, state, path, "aaa", "x", 1), MU_ACTION_ERROR, 0, 0, reason);
}

static void observe_fixture(mu_tool_adapter_t *tools, void *state)
{
    mu_tool_output_t out = invoke(tools, state, "read_file", "{\"path\":\"f\",\"offset\":0,\"length\":24576}", 0);
    CHECK(out.status == MU_ACTION_OK);
}

static void check_preview(mu_tool_output_t out, size_t start, const char *before, size_t left,
                          const char *after, size_t right)
{
    mu_json_t json = {0};
    yyjson_val *change, *a, *b;
    result(out, MU_ACTION_OK, 1, 1, "none");
    CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    change = yyjson_obj_get(yyjson_doc_get_root(json.doc), "change");
    a = yyjson_obj_get(change, "before_preview"); b = yyjson_obj_get(change, "after_preview");
    CHECK(yyjson_get_uint(yyjson_obj_get(change, "before_bytes")) == strlen(before));
    CHECK(yyjson_get_uint(yyjson_obj_get(change, "after_bytes")) == strlen(after));
    CHECK(yyjson_is_true(yyjson_obj_get(change, "preview_truncated")));
    CHECK(yyjson_get_uint(yyjson_obj_get(change, "preview_offset")) == start);
    CHECK(yyjson_get_len(a) == left && !memcmp(yyjson_get_str(a), before + start, left));
    CHECK(yyjson_get_len(b) == right && !memcmp(yyjson_get_str(b), after + start, right));
    mu_json_close(&json);
}
static size_t temporaries(const char *root)
{
    DIR *directory = opendir(root);
    struct dirent *entry;
    size_t n = 0;
    CHECK(directory != NULL);
    while ((entry = readdir(directory)) != NULL) if (strncmp(entry->d_name, ".mu-write-", 10) == 0) ++n;
    CHECK(closedir(directory) == 0);
    return n;
}
static void discovery_cleanup(const char *root)
{
    mu_local_selection_t selection = {.workspace = root, .process_timeout_ms = 0};
    mu_tool_adapter_t tools = mu_local_select(&selection, (mu_local_scope_t){.search = 1});
    mu_tool_output_t out;
    mu_json_t json = {0};
    void *state = NULL;
    CHECK(!tools.open(tools.configuration, &state));
    read_close_fault = 1;
    out = invoke(&tools, state, "search_text", "{\"directory\":\".\",\"file_pattern\":\"*\",\"query\":\"failed\"}", 0);
    CHECK(!read_close_fault && out.status == MU_ACTION_ERROR &&
          mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_error"), "file_close"));
    mu_json_close(&json);
    /* Closing the parent fails even when the child itself is absent. */
    directory_close_fault = 1;
    out = invoke(&tools, state, "find_paths", "{\"directory\":\"absent\",\"pattern\":\"*\"}", 0);
    CHECK(!directory_close_fault && out.status == MU_ACTION_ERROR &&
          mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_error"), "directory_close"));
    mu_json_close(&json);
    CHECK(!tools.close(state));
}
static void snapshot(mu_tool_output_t out, const char *expected)
{
    mu_json_t json = {0};
    yyjson_val *check;
    CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
    check = yyjson_obj_get(yyjson_doc_get_root(json.doc), "check_snapshot");
    if (expected) {
        CHECK(yyjson_obj_size(check) == 2 && yyjson_get_uint(yyjson_obj_get(check, "after_request")) == 91);
        CHECK(yyjson_equals_str(yyjson_obj_get(check, "verdict"), expected));
    } else CHECK(!check);
    mu_json_close(&json);
}

static void feedback(const char *root, const char *path, const char *reference)
{
    struct stat info;
    mu_workspace_id_t id;
    mu_changes_t *changes;
    mu_local_selection_t selection = {.workspace = root, .process_timeout_ms = 2000};
    mu_tool_adapter_t tools;
    mu_tool_output_t out;
    void *state;
    CHECK(!stat(root, &info));
    id = (mu_workspace_id_t){info.st_dev, info.st_ino};
    save(reference, "good", 4);
    changes = mu_changes_open(root, &id);
    CHECK(changes && mu_changes_select_feedback(changes, "f", "f"));
    CHECK(!mu_changes_select_feedback(changes, "f", "link"));
    CHECK(mu_changes_select_feedback(changes, "different", "link"));
    selection.expected = &id;
    tools = mu_local_select(&selection, (mu_local_scope_t){.write = 1, .changes = changes});
    CHECK(!tools.open(tools.configuration, &state));
    uncertain_rename = 1;
    out = mutate(&tools, state, "f", NULL, "good", 0);
    CHECK(out.status == MU_ACTION_ERROR);
    snapshot(out, "unknown");
    contents(path, "good");
    out = mutate(&tools, state, "f", NULL, "good", 1);
    result(out, MU_ACTION_OK, 0, 0, "none");
    snapshot(out, "pass");
    sync_fault = 2;
    out = mutate(&tools, state, "f", NULL, "bad", 1);
    result(out, MU_ACTION_ERROR, 1, 0, "directory_sync");
    snapshot(out, "unchecked");
    cancel_after_sync = 1;
    out = mutate(&tools, state, "f", NULL, "good", 1);
    result(out, MU_ACTION_ERROR, 1, 1, "cancelled_after_replace");
    snapshot(out, "unchecked");
    cancelled_flag = 0;
    out = mutate(&tools, state, "f", "absent", "replacement", 1);
    result(out, MU_ACTION_ERROR, 0, 0, "no_match");
    snapshot(out, NULL);
    CHECK(!tools.close(state));
    /* Saving the report must not carry the disclosure permission forward. */
    {
        mu_receipt_t receipt = {.known = 1};
        unsigned char *data = NULL;
        size_t size = 0;
        mu_changes_bind(changes, &receipt, 1);
        CHECK(!receipt.save(changes, &data, &size) && size);
        mu_changes_close(changes);
        changes = mu_changes_open(root, &id);
        CHECK(changes && !receipt.restore(changes, (mu_bytes_t){data, size}));
        free(data);
        mu_changes_resume(changes, &receipt);
        tools = mu_local_select(&selection, (mu_local_scope_t){.write = 1, .changes = changes});
        CHECK(!tools.open(tools.configuration, &state));
        out = mutate(&tools, state, "f", NULL, "next", 1);
        result(out, MU_ACTION_OK, 1, 1, "none");
        snapshot(out, NULL);
        CHECK(!tools.close(state));
    }
    mu_changes_close(changes);
    CHECK(!unlink(path) && !unlink(reference));
}

static void review_allocations(const char *root, const char *path)
{
    mu_local_selection_t selection = {.workspace = root, .process_timeout_ms = 2000};
    mu_tool_adapter_t tools = mu_local_select(&selection, (mu_local_scope_t){.write = 1});
    mu_request_t r = {.kind=MU_ACTION_REQUEST, .id=2};
    mu_action_t read = {1, bytes("read_file"), bytes("{\"path\":\"f\",\"offset\":0,\"length\":10}")};
    mu_action_t write = {1, bytes("write_file"), bytes("{\"path\":\"f\",\"content\":\"mine\",\"overwrite\":true}")};
    mu_cancel_t cancel = {0};
    mu_tool_output_t out;
    void *owner;
    int read_fault = 0, version_fault = 0;
    save(path, "base", 4);
    /* The first review has to retain an independent constraint even
     * before any model read. Start with a fresh owner at each fault. */
    r.data.action.action = write;
    for (size_t i = 1; ; ++i) {
        mu_bytes_t denial;
        CHECK(!tools.open(tools.configuration, &owner));
        fail_allocation = i;
        denial = tools.guard(owner, &r, &cancel);
        if (fail_allocation) {
            fail_allocation = 0;
            CHECK(!denial.size && !tools.close(owner));
            break;
        }
        CHECK(denial.size && !tools.execute(owner, &r, &cancel, &out));
        result(out, MU_ACTION_ERROR, 0, 0, "missing_write_review");
        contents(path, "base");
        CHECK(!tools.close(owner));
    }
    CHECK(!tools.open(tools.configuration, &owner));
    r.data.action.action = read;
    CHECK(!tools.execute(owner, &r, &cancel, &out) && out.status == MU_ACTION_OK);
    save(path, "user", 4);
    /* Walk the allocation sites without depending on their order. A failed
     * observation must neither replace nor erase the original evidence. */
    for (size_t i = 1; ; ++i) {
        r.data.action.action = read;
        ++r.id;
        fail_allocation = i;
        CHECK(!tools.execute(owner, &r, &cancel, &out));
        if (fail_allocation) {
            fail_allocation = 0;
            CHECK(out.status == MU_ACTION_OK);
            break;
        }
        CHECK(out.status == MU_ACTION_ERROR);
        if (memmem(out.output.data, out.output.size, "Cannot retain", sizeof("Cannot retain")-1)) read_fault = 1;
        r.data.action.action = write;
        ++r.id;
        CHECK(tools.guard(owner, &r, &cancel).size);
    }
    CHECK(read_fault);
    r.data.action.action = write;
    for (size_t i = 1; ; ++i) {
        mu_bytes_t denial;
        ++r.id;
        fail_allocation = i;
        denial = tools.guard(owner, &r, &cancel);
        if (!denial.size) denial = tools.guard(owner, &r, &cancel);
        if (fail_allocation) {
            fail_allocation = 0;
            CHECK(!denial.size);
            break;
        }
        CHECK(denial.size && !tools.execute(owner, &r, &cancel, &out));
        result(out, MU_ACTION_ERROR, 0, 0, "missing_write_review");
    }
    for (size_t i = 1; ; ++i) {
        ++r.id;
        CHECK(!tools.guard(owner, &r, &cancel).size && !tools.guard(owner, &r, &cancel).size);
        fail_allocation = i;
        CHECK(!tools.execute(owner, &r, &cancel, &out));
        if (fail_allocation) {
            fail_allocation = 0;
            result(out, MU_ACTION_OK, 1, 1, "none");
            break;
        }
        CHECK(out.status == MU_ACTION_ERROR);
        contents(path, "user");
        if (memmem(out.output.data, out.output.size, "write_version_capacity", sizeof("write_version_capacity")-1))
            version_fault = 1;
    }
    CHECK(version_fault && !tools.close(owner));
    contents(path, "mine");
    CHECK(!unlink(path));
}

static void batch_edits(const char *root, const char *path)
{
    mu_local_selection_t selection = {.workspace = root, .process_timeout_ms = 2000};
    mu_receipt_t receipt = {0};
    mu_local_scope_t scope = {.write=1, .receipt=&receipt};
    mu_tool_adapter_t tools = mu_local_select(&selection, scope);
    const char *name = "apply_edits";
    const char *invalid[] = {
        "{\"path\":\"f\",\"edits\":[]}",
        "{\"path\":\"f\",\"edits\":[1]}",
        "{\"path\":\"f\",\"edits\":[{\"old_text\":\"\",\"new_text\":\"n\"}]}",
        "{\"path\":\"f\",\"edits\":[{\"old_text\":\"a\",\"old_text\":\"b\"}]}",
        "{\"path\":\"f\",\"edits\":[{\"old_text\":\"a\",\"new_text\":\"b\",\"x\":1}]}",
        "{\"path\":\"f\",\"edits\":[{\"old_text\":\"a\",\"new_text\":\"\\u0000\"}]}",
        "{\"path\":\"f\",\"old_text\":\"abc\",\"new_text\":\"abc\"}",
        "{\"path\":\"f\",\"edits\":[{\"old_text\":\"a\",\"new_text\":\"b\"},null]}"
    };
    const char *conflicts[][3] = {
        {"miss", "x", "no_match"},
        {"aa", "x", "multiple_matches"},
        {"ba", "ab", "overlapping_edits"},
        {"ab", "ba", "overlapping_edits"},
        {"abc", "abc", "overlapping_edits"}
    };
    const char *pairs = "{\"path\":\"f\",\"edits\":[{\"old_text\":\"cd\",\"new_text\":\"!\"},"
        "{\"old_text\":\"ab\",\"new_text\":\"cd\"},{\"old_text\":\"ef\",\"new_text\":\"\"}]}";
    void *state = NULL;
    mu_tool_output_t out;
    size_t i;
    CHECK(!tools.open(tools.configuration, &state));
    CHECK(mu_local_request(bytes(name), scope) == MU_LOCAL_EDIT);
    CHECK(mu_local_request(bytes("edit_file"), scope) == MU_LOCAL_UNAVAILABLE);
    CHECK(mu_local_observed(bytes(name)) == MU_LOCAL_EDIT);
    CHECK(tools.validate(state, &(mu_action_t){1, bytes("edit_file"), bytes(invalid[6])}));
    for (i = 0; i < sizeof(invalid)/sizeof(*invalid); ++i)
        CHECK(tools.validate(state, &(mu_action_t){1, bytes(name), bytes(invalid[i])}));
    {
        const char *order = "527406138";
        char args[512] = "{\"path\":\"f\",\"edits\":[";
        size_t used = strlen(args);
        save(path, "012345678", 9);
        for (i = 0; i < 9; ++i) {
            int n = snprintf(args+used, sizeof(args)-used, "%s{\"old_text\":\"%c\",\"new_text\":\"%c\"}]}",
                             i ? "," : "", order[i], "ABCDEFGHI"[order[i]-'0']);
            CHECK(n > 2 && (size_t)n < sizeof(args)-used);
            used += (size_t)n-2;
            if (i == 7) {
                result(invoke(&tools, state, name, args, 0), MU_ACTION_OK, 1, 1, "none");
                contents(path, "ABCDEFGH8");
            }
        }
        CHECK(tools.validate(state, &(mu_action_t){1, bytes(name), bytes(args)}));
        contents(path, "ABCDEFGH8");
    }
    for (i = 0; i < sizeof(conflicts)/sizeof(*conflicts); ++i) {
        char args[192];
        struct stat before, after;
        mu_json_t json = {0};
        int n = snprintf(args, sizeof(args), "{\"path\":\"f\",\"edits\":[{\"old_text\":\"%s\",\"new_text\":\"N\"},"
                         "{\"old_text\":\"%s\",\"new_text\":\"M\"}]}", conflicts[i][1], conflicts[i][0]);
        CHECK(n > 0 && (size_t)n < sizeof(args));
        save(path, "abaaa", 5);
        if (i < 2) save(path, "axyzaaa", 7);
        if (i == 4) save(path, "abcde", 5);
        CHECK(!stat(path, &before));
        receipt.edit_attempt = 91;
        out = invoke(&tools, state, name, args, 0);
        result(out, MU_ACTION_ERROR, 0, 0, conflicts[i][2]);
        CHECK(receipt.conflict_request == 91);
        mu_receipt_reset_attempt(&receipt);
        CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_get_uint(yyjson_obj_get(yyjson_doc_get_root(json.doc), "edit_index")) == 2);
        mu_json_close(&json);
        CHECK(!stat(path, &after) && before.st_ino == after.st_ino && !temporaries(root));
        contents(path, i < 2 ? "axyzaaa" : i == 4 ? "abcde" : "abaaa");
    }
    /* The same no-match observation cannot settle another attempt or
     * certify cleanup after an error while closing the inspected file. */
    receipt.edit_attempt = 90;
    result(mutate(&tools, state, "f", "missing", "replacement", 1), MU_ACTION_ERROR, 0, 0, "no_match");
    CHECK(!receipt.conflict_request);
    receipt.edit_attempt = 91;
    read_close_fault = 1;
    out = mutate(&tools, state, "f", "missing", "replacement", 1);
    result(out, MU_ACTION_ERROR, 0, 0, "no_match");
    CHECK(!read_close_fault && !receipt.conflict_request);
    mu_receipt_reset_attempt(&receipt);
    /* A missing leaf is distinct from a conflict in a readable file.
     * Cleanup failure, unsafe targets and missing parents remain unresolved. */
    CHECK(!unlink(path));
    receipt.edit_attempt = 90;
    result(mutate(&tools, state, "f", "old", "new", 1), MU_ACTION_ERROR, 0, 0, "target_missing");
    CHECK(!mu_receipt_claims(&receipt));
    receipt.edit_attempt = 91;
    directory_close_fault = 1;
    result(mutate(&tools, state, "f", "old", "new", 1), MU_ACTION_ERROR, 0, 0, "target_missing");
    CHECK(!directory_close_fault && !mu_receipt_claims(&receipt));
    result(mutate(&tools, state, "absent/f", "old", "new", 1), MU_ACTION_ERROR, 0, 0, "parent_directory");
    CHECK(!mu_receipt_claims(&receipt));
    CHECK(!symlink("absent", path));
    result(mutate(&tools, state, "f", "old", "new", 1), MU_ACTION_ERROR, 0, 0, "target_type_or_permissions");
    CHECK(!mu_receipt_claims(&receipt) && !unlink(path));
    save(path, "old", 3);
    CHECK(!chmod(path, 0400));
    result(mutate(&tools, state, "f", "old", "new", 1), MU_ACTION_ERROR, 0, 0, "target_type_or_permissions");
    contents(path, "old");
    CHECK(!mu_receipt_claims(&receipt) && !unlink(path));
    result(mutate(&tools, state, "f", "old", "new", 1), MU_ACTION_ERROR, 0, 0, "target_missing");
    CHECK(receipt.missing_request == 91 && mu_receipt_claims(&receipt) == 1);
    CHECK(access(path, F_OK) && errno == ENOENT && !temporaries(root));
    mu_receipt_reset_attempt(&receipt);
    {
        char repeated[100], needle[70], output[32] = "unchanged";
        mu_text_edit_t edit = {needle,"replacement"};
        mu_edit_result_t r;
        memset(repeated,'x',sizeof(repeated)); memset(needle,'x',sizeof(needle)); needle[69] = 0;
        fail_allocation = 1;
        r = mu_edit_text(repeated,sizeof(repeated),&edit,1,&(mu_cancel_t){0},output,sizeof(output));
        CHECK(!fail_allocation && r.error && !strcmp(r.error,"allocation") && !r.conflict && !strcmp(output,"unchanged"));
    }
    save(path, "abcdef", 6);
    result(invoke(&tools, state, name, pairs, 1), MU_ACTION_ERROR, 0, 0, "cancelled");
    contents(path, "abcdef");
    write_fault = 1;
    result(invoke(&tools, state, name, pairs, 0), MU_ACTION_ERROR, 0, 0, "write");
    contents(path, "abcdef");
    change_on_sync = path;
    result(invoke(&tools, state, name, pairs, 0), MU_ACTION_ERROR, 0, 0, "target_changed");
    contents(path, "external\n");
    save(path, "abcdef", 6);
    sync_fault = 2;
    result(invoke(&tools, state, name, pairs, 0), MU_ACTION_ERROR, 1, 0, "directory_sync");
    contents(path, "cd!");
    /* At the size limit, order must not force an intermediate oversized image. */
    {
        char *full = malloc(MU_LOCAL_FILE_CAP);
        struct stat st;
        int fd;
        CHECK(full);
        memset(full, 'X', MU_LOCAL_FILE_CAP);
        full[0] = 'a'; full[MU_LOCAL_FILE_CAP-1] = 'z';
        save(path, full, MU_LOCAL_FILE_CAP);
        result(invoke(&tools, state, name, "{\"path\":\"f\",\"edits\":[{\"old_text\":\"a\",\"new_text\":\"xy\"}]}",
                      0), MU_ACTION_ERROR, 0, 0, "file_capacity");
        result(invoke(&tools, state, name, "{\"path\":\"f\",\"edits\":[{\"old_text\":\"a\",\"new_text\":\"xy\"},"
                      "{\"old_text\":\"z\",\"new_text\":\"\"}]}", 0), MU_ACTION_OK, 1, 1, "none");
        CHECK(!stat(path, &st) && st.st_size == MU_LOCAL_FILE_CAP);
        fd = open(path, O_RDONLY);
        CHECK(fd >= 0 && read(fd, full, MU_LOCAL_FILE_CAP) == MU_LOCAL_FILE_CAP && !close(fd));
        CHECK(!memcmp(full, "xy", 2));
        for (i = 2; i < MU_LOCAL_FILE_CAP; ++i) CHECK(full[i] == 'X');
        free(full);
    }
    CHECK(!tools.close(state) && !unlink(path) && !temporaries(root));
}

int main(void)
{
    char root[] = "/tmp/mu-mutations-XXXXXX", path[256], link_path[256];
    mu_local_selection_t config = {0};
    mu_tool_adapter_t tools, read_only;
    void *state = NULL, *reader = NULL, *bad = (void *)1;
    mu_tool_output_t out;
    struct stat info, original;
    size_t i;
    const char *invalid[] = {"{}", "{\"path\":\"f\",\"content\":\"x\"}",
        "{\"path\":\"f\",\"content\":\"x\",\"overwrite\":1}",
        "{\"path\":\"f\",\"content\":\"x\",\"overwrite\":false,\"extra\":1}",
        "{\"path\":\"f\",\"path\":\"g\",\"content\":\"x\",\"overwrite\":false}",
        "{\"path\":\"f\",\"content\":\"\\u0000\",\"overwrite\":false}"};
    CHECK(mkdtemp(root) != NULL);
    CHECK(snprintf(path, sizeof(path), "%s/f", root) > 0 && snprintf(link_path, sizeof(link_path), "%s/link", root) > 0);
    feedback(root, path, link_path);
    review_allocations(root, path);
    batch_edits(root, path);
    config.workspace = root;
    config.process_timeout_ms = 2000;
    tools = mu_local_select(&config, (mu_local_scope_t){.write = 1, .exec = 1});
    CHECK(tools.tool_count == 5 && tools.open(tools.configuration, &state) == 0 && state != NULL);
    for (i = 0; i < tools.tool_count; ++i) {
        mu_json_t json = {0}; size_t j;
        CHECK(mu_json_read(&json, tools.tools[i].parameters_schema.data, tools.tools[i].parameters_schema.size, 8192));
        CHECK(yyjson_is_false(yyjson_obj_get(yyjson_doc_get_root(json.doc), "additionalProperties")));
        mu_json_close(&json);
        for (j = 0; j < i; ++j) CHECK(tools.tools[i].name.size != tools.tools[j].name.size ||
            memcmp(tools.tools[i].name.data, tools.tools[j].name.data, tools.tools[i].name.size) != 0);
    }
    for (i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i) {
        mu_action_t action = {1, bytes("write_file"), bytes(invalid[i])};
        CHECK(tools.validate(state, &action) != 0);
    }
    {
        const char *paths[] = {"../f", "/tmp/f", "a//f", "a/./f", "a/../f", "f/", ""};
        for (i = 0; i < sizeof(paths) / sizeof(paths[0]); ++i) {
            char *args = arguments(paths[i], NULL, "x", 0);
            mu_action_t action = {1, bytes("write_file"), bytes(args)};
            CHECK(tools.validate(state, &action) != 0); free(args);
        }
    }
    mu_local_selection_t readers = {.workspace = root};
    read_only = mu_local_select(&readers, (mu_local_scope_t){0});
    CHECK(read_only.open(read_only.configuration, &reader) == 0);
    { mu_action_t action = {1, bytes("write_file"), bytes("{}")} ; CHECK(read_only.validate(reader, &action) != 0); }
    CHECK(read_only.close(reader) == 0);
    {
        const char *args = "{\"path\":\"f\",\"offset\":0,\"length\":128}";
        mu_json_t json = {0};
        save(path, "file close failed", 17);
        discovery_cleanup(root);
        out = invoke(&tools, state, "read_file", args, 0);
        CHECK(out.status == MU_ACTION_OK && mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "content"), "file close failed"));
        CHECK(!yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_error"));
        mu_json_close(&json);
        read_close_fault = 1;
        out = invoke(&tools, state, "read_file", args, 0);
        CHECK(!read_close_fault && out.status == MU_ACTION_ERROR &&
              mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_error"), "file_close"));
        mu_json_close(&json);
        directory_close_fault = 1;
        out = invoke(&tools, state, "read_file", args, 0);
        CHECK(!directory_close_fault && out.status == MU_ACTION_ERROR &&
              mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_error"), "directory_close"));
        mu_json_close(&json);
        reopen_fault = 1;
        out = invoke(&tools, state, "read_file", args, 0);
        CHECK(!reopen_fault && out.status == MU_ACTION_ERROR &&
              mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "error"),
                                "cannot reopen inspected file; /proc/self/fd is required"));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "code"), "read_open"));
        CHECK(!yyjson_obj_get(yyjson_doc_get_root(json.doc), "size_bytes"));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_error"), "file_close"));
        mu_json_close(&json);
        reopen_fault = 1;
        out = invoke(&tools, state, "read_file", "{\"path\":\"f\",\"offset\":50,\"length\":1}", 0);
        CHECK(!reopen_fault && out.status == MU_ACTION_ERROR &&
              mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "code"), "read_open"));
        CHECK(!yyjson_obj_get(yyjson_doc_get_root(json.doc), "size_bytes"));
        mu_json_close(&json);
        grow_on_reopen = 1;
        out = invoke(&tools, state, "read_file", "{\"path\":\"f\",\"offset\":18,\"length\":1}", 0);
        CHECK(!grow_on_reopen && out.status == MU_ACTION_ERROR &&
              mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "code"), "read_changed"));
        CHECK(!yyjson_obj_get(yyjson_doc_get_root(json.doc), "size_bytes"));
        mu_json_close(&json);
        CHECK(!unlink(path));
    }
    {
        mode_t mask = umask(0777);
        out = mutate(&tools, state, "f", NULL, "one\ntwo\n", 0);
        (void)umask(mask);
        result(out, MU_ACTION_OK, 1, 1, "none");
    }
    CHECK(stat(path, &info) == 0 && (info.st_mode & 0777) == 0600);
    result(mutate(&tools, state, "f", NULL, "wrong", 0), MU_ACTION_ERROR, 0, 0, "already_exists");
    contents(path, "one\ntwo\n"); CHECK(chmod(path, 0750) == 0);
    result(mutate(&tools, state, "f", "two", "three", 0), MU_ACTION_OK, 1, 1, "none");
    contents(path, "one\nthree\n"); CHECK(stat(path, &info) == 0 && (info.st_mode & 0777) == 0750);
    original = info;
    result(mutate(&tools, state, "f", "three", "three", 0), MU_ACTION_OK, 0, 0, "none");
    CHECK(stat(path, &info) == 0 && info.st_ino == original.st_ino);
    result(mutate(&tools, state, "f", "absent", "x", 0), MU_ACTION_ERROR, 0, 0, "no_match");
    {
        const size_t sizes[] = {63, 64, 65, 255, 256, 257, 4096};
        char text[4096 + 201], pattern[4096 + 1];
        size_t j;
        for (j = 0; j < sizeof(sizes) / sizeof(sizes[0]); ++j) {
            size_t length = sizes[j];
            memset(text, 'a', length + 200); text[length + 200] = 0;
            memset(pattern, 'a', length); pattern[length] = 0;
            save(path, text, length + 200);
            result(mutate(&tools, state, "f", pattern, "x", 1), MU_ACTION_ERROR, 0, 0, "multiple_matches");
            pattern[length - 1] = 'b';
            result(mutate(&tools, state, "f", pattern, "x", 1), MU_ACTION_ERROR, 0, 0, "no_match");
            cancel_queries = 0; cancel_at = 100;
            result(mutate(&tools, state, "f", pattern, "x", 1), MU_ACTION_ERROR, 0, 0, "cancelled");
            CHECK(cancel_queries >= cancel_at); cancel_at = 0;
            contents(path, text); CHECK(temporaries(root) == 0);
            /* A long partial match must not hide the only match at EOF. */
            text[length + 199] = 'b';
            save(path, text, length + 200);
            result(mutate(&tools, state, "f", pattern, "x", 1), MU_ACTION_OK, 1, 1, "none");
            text[200] = 'x'; text[201] = 0;
            contents(path, text);
        }
        /* The first matching prefix fails. Both full hits overlap later. */
        memset(pattern, 'a', 65); pattern[65] = 0;
        memset(text, 'a', 131); text[64] = 'b'; text[131] = 0;
        save(path, text, 131);
        result(mutate(&tools, state, "f", pattern, "x", 1), MU_ACTION_ERROR, 0, 0, "multiple_matches");
        contents(path, text);
    }
    save(path, "aaa", 3);
    result(mutate(&tools, state, "f", "aa", "x", 0), MU_ACTION_ERROR, 0, 0, "multiple_matches"); contents(path, "aaa");
    CHECK(symlink(path, link_path) == 0);
    unsafe_target(&tools, state, "link", "target_type_or_permissions"); contents(path, "aaa");
    CHECK(unlink(link_path) == 0 && link(path, link_path) == 0);
    unsafe_target(&tools, state, "f", "target_type_or_permissions");
    CHECK(unlink(link_path) == 0 && mkfifo(link_path, 0600) == 0);
    unsafe_target(&tools, state, "link", "target_type_or_permissions");
    CHECK(unlink(link_path) == 0 && symlink(root, link_path) == 0);
    unsafe_target(&tools, state, "link/f", "parent_directory"); CHECK(unlink(link_path) == 0);
    CHECK(chmod(path, 0400) == 0);
    observe_fixture(&tools, state);
    result(mutate(&tools, state, "f", NULL, "x", 1), MU_ACTION_ERROR, 0, 0, "target_type_or_permissions");
    CHECK(chmod(path, 0600) == 0);
    CHECK(setxattr(path, "user.mu-test", "x", 1, 0) == 0);
    observe_fixture(&tools, state);
    result(mutate(&tools, state, "f", NULL, "x", 1), MU_ACTION_ERROR, 0, 0, "extended_attributes_unsupported");
    CHECK(removexattr(path, "user.mu-test") == 0);
    /* In a fresh task even the first approved replacement of an invalid
     * target must fail on the descriptor used for installation. */
    for (i = 0; i < 2; ++i) {
        void *fresh = NULL;
        save(path, i ? "\xc0\x80" : "a\0b", i ? 2 : 3);
        CHECK(!tools.open(tools.configuration, &fresh));
        result(mutate(&tools, fresh, "f", NULL, "x", 1), MU_ACTION_ERROR, 0, 0, "binary_or_invalid_utf8");
        CHECK(!tools.close(fresh));
    }
    save(path, "old", 3);
    observe_fixture(&tools, state);
    {
        char *args = arguments("f", NULL, "new", 1);
        result(invoke(&tools, state, "write_file", args, 1), MU_ACTION_ERROR, 0, 0, "cancelled"); free(args);
    }
    contents(path, "old");
    short_write = 1;
    result(mutate(&tools, state, "f", NULL, "complete", 1), MU_ACTION_OK, 1, 1, "none"); contents(path, "complete");
    write_fault = 1;
    result(mutate(&tools, state, "f", NULL, "partial", 1), MU_ACTION_ERROR, 0, 0, "write"); contents(path, "complete");
    sync_fault = 1;
    result(mutate(&tools, state, "f", NULL, "failed", 1), MU_ACTION_ERROR, 0, 0, "file_sync"); contents(path, "complete");
    close_fault = 1;
    result(mutate(&tools, state, "f", NULL, "failed", 1), MU_ACTION_ERROR, 0, 0, "temporary_close"); contents(path, "complete");
    change_on_sync = path;
    result(mutate(&tools, state, "f", NULL, "lost-update", 1), MU_ACTION_ERROR, 0, 0, "target_changed"); contents(path, "external\n");
    observe_fixture(&tools, state);
    sync_fault = 2;
    result(mutate(&tools, state, "f", NULL, "applied", 1), MU_ACTION_ERROR, 1, 0, "directory_sync"); contents(path, "applied");
    cancel_after_sync = 1;
    result(mutate(&tools, state, "f", NULL, "after-cancel", 1), MU_ACTION_ERROR, 1, 1, "cancelled_after_replace");
    contents(path, "after-cancel"); cancelled_flag = 0;
    CHECK(temporaries(root) == 0);
    create_race = 1;
    result(mutate(&tools, state, "link", NULL, "mine", 0), MU_ACTION_ERROR, 0, 0, "replace"); contents(link_path, "other");
    CHECK(unlink(link_path) == 0);
    uncertain_rename = 1;
    out = mutate(&tools, state, "link", NULL, "committed-but-unconfirmed", 0);
    {
        mu_json_t json = {0}; yyjson_val *value;
        CHECK(out.status == MU_ACTION_ERROR && mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
        value = yyjson_doc_get_root(json.doc);
        CHECK(yyjson_is_null(yyjson_obj_get(value, "applied")));
        CHECK(yyjson_equals_str(yyjson_obj_get(value, "error"), "replace"));
        CHECK(yyjson_is_false(yyjson_obj_get(value, "durability_confirmed")) && yyjson_is_false(yyjson_obj_get(value, "cleanup_pending")));
        mu_json_close(&json);
    }
    contents(link_path, "committed-but-unconfirmed"); CHECK(unlink(link_path) == 0);
    {
        char text[1024], actual[1024]; int fd;
        memset(text, 'a', sizeof(text)); save(path, text, sizeof(text));
        cancel_queries = 0; cancel_at = 100;
        result(mutate(&tools, state, "f", "b", "c", 1), MU_ACTION_ERROR, 0, 0, "cancelled");
        CHECK(cancel_queries >= cancel_at); cancel_at = 0;
        fd = open(path, O_RDONLY);
        CHECK(fd >= 0 && read(fd, actual, sizeof(actual)) == (ssize_t)sizeof(actual) && close(fd) == 0);
        CHECK(memcmp(actual, text, sizeof(text)) == 0 && temporaries(root) == 0);
    }
    {
        /* Linux POSIX ACL xattrs use a little-endian wire format. A named user
         * entry keeps the inherited ACL nontrivial even when masked by 0600. */
        unsigned char acl[] = {
            2,0,0,0,
            1,0,7,0,255,255,255,255,
            2,0,6,0,0,0,0,0,
            4,0,0,0,255,255,255,255,
            16,0,6,0,255,255,255,255,
            32,0,0,0,255,255,255,255
        };
        uint32_t uid = (uint32_t)geteuid(); size_t index;
        for (index = 0; index < 4; ++index) acl[16 + index] = (unsigned char)(uid >> (index * 8));
        save(path, "before-acl", 10); CHECK(chmod(path, 0660) == 0 && listxattr(path, NULL, 0) == 0);
        CHECK(setxattr(root, "system.posix_acl_default", acl, sizeof(acl), 0) == 0);
        observe_fixture(&tools, state);
        write_fault = 1;
        result(mutate(&tools, state, "f", NULL, "forbidden", 1), MU_ACTION_ERROR, 0, 0, "temporary_attributes");
        CHECK(write_fault == 1); write_fault = 0;
        contents(path, "before-acl"); CHECK(listxattr(path, NULL, 0) == 0);
        result(mutate(&tools, state, "link", NULL, "forbidden", 0), MU_ACTION_ERROR, 0, 0, "temporary_attributes");
        CHECK(access(link_path, F_OK) != 0 && errno == ENOENT && temporaries(root) == 0);
        CHECK(removexattr(root, "system.posix_acl_default") == 0 && chmod(path, 0600) == 0);
    }
    {
        char *large = malloc(MU_LOCAL_FILE_CAP + 2u);
        char changed[6003];
        CHECK(large != NULL); memset(large, 'a', MU_LOCAL_FILE_CAP + 1u); large[MU_LOCAL_FILE_CAP + 1u] = 0;
        save(path, large, MU_LOCAL_FILE_CAP + 1u);
        unsafe_target(&tools, state, "f", "file_capacity");
        CHECK(stat(path, &info) == 0 && info.st_size == (off_t)(MU_LOCAL_FILE_CAP + 1u));
        large[0] = 'b'; save(path, large, MU_LOCAL_FILE_CAP);
        result(mutate(&tools, state, "f", "b", "bb", 0), MU_ACTION_ERROR, 0, 0, "file_capacity");
        memset(large, 'a', 2047); large[2047] = (char)0xc3; large[2048] = (char)0xa9; large[3000] = 0;
        save(path, "old", 3);
        observe_fixture(&tools, state);
        out = mutate(&tools, state, "f", NULL, large, 1);
        result(out, MU_ACTION_OK, 1, 1, "none");
        { mu_json_t json = {0}; yyjson_val *change;
          CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
          change = yyjson_obj_get(yyjson_doc_get_root(json.doc), "change");
          CHECK(yyjson_is_true(yyjson_obj_get(change, "preview_truncated")));
          CHECK(yyjson_get_len(yyjson_obj_get(change, "after_preview")) == 2047); mu_json_close(&json); }
        /* A late edit must be visible. Both naive 64-byte context edges
         * land inside multibyte characters shared by the two versions. */
        memset(large, 'x', 6000); large[6000] = 0;
        memcpy(large + 2935, "甲", 3);
        memcpy(large + 3000, "OLD", 3);
        memcpy(large + 3066, "乙", 3);
        save(path, large, 6000);
        observe_fixture(&tools, state);
        memcpy(changed, large, 6001); memcpy(changed + 3000, "NEW", 3);
        check_preview(mutate(&tools, state, "f", "OLD", "NEW", 0), 2938, large, 128, changed, 128);
        contents(path, changed);
        memcpy(large, changed, 6000); memcpy(large + 6000, "!\n", 3);
        check_preview(mutate(&tools, state, "f", NULL, large, 1), 5936, changed, 64, large, 66);
        check_preview(mutate(&tools, state, "f", "!\n", "", 0), 5936, large, 66, changed, 64);
        large[6000] = 0; large[0] = 'z';
        check_preview(mutate(&tools, state, "f", NULL, large, 1), 0, changed, 65, large, 65);
        contents(path, large);
        free(large);
    }
    sync_fault = 1; unlink_fault = 2;
    out = mutate(&tools, state, "f", NULL, "failed", 1);
    result(out, MU_ACTION_ERROR, 0, 0, "file_sync");
    { mu_json_t json = {0};
      CHECK(mu_json_read(&json, out.output.data, out.output.size, MU_LOCAL_OUTPUT_CAP));
      CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_error"), "temporary_cleanup"));
      CHECK(yyjson_is_true(yyjson_obj_get(yyjson_doc_get_root(json.doc), "cleanup_pending"))); mu_json_close(&json); }
    CHECK(temporaries(root) == 1);
    result(mutate(&tools, state, "f", NULL, "blocked", 1), MU_ACTION_ERROR, 0, 0, "previous_temporary_cleanup_pending");
    CHECK(tools.close(state) != 0 && tools.close(state) == 0 && temporaries(root) == 0);
    CHECK(tools.open(tools.configuration, &state) == 0);
    directory_close_fault = 1;
    CHECK(tools.close(state) != 0);
    {
        int spare = open(root, O_RDONLY | O_DIRECTORY), reused;
        CHECK(spare >= 0);
        reused = spare == closed_directory ? spare : fcntl(spare, F_DUPFD_CLOEXEC, closed_directory);
        CHECK(reused == closed_directory && tools.close(state) == 0 && fcntl(reused, F_GETFD) >= 0);
        CHECK(close(reused) == 0);
        if (spare != reused) CHECK(close(spare) == 0);
    }
    config.process_timeout_ms = 0;
    CHECK(tools.open(tools.configuration, &bad) != 0 && bad == NULL);
    CHECK(unlink(path) == 0 && rmdir(root) == 0);
    puts("mutations: exact edits, boundaries, atomic creation, observed conflicts and post-effect failures passed");
    return 0;
}
