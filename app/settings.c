#define _XOPEN_SOURCE 700
#include "settings.h"
#include "catalog.h"
#include "shared/json.h"
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

int mu_settings_word(const char *text, size_t capacity)
{
    size_t i;
    if (capacity < 2) return 0;
    for (i = 0; text[i]; ++i)
        if (i >= capacity - 1u || (unsigned char)text[i] < 33u || (unsigned char)text[i] > 126u) return 0;
    return i != 0;
}
const char *mu_settings_directory(char path[MU_SETTINGS_PATH])
{
    const char *override = getenv("MU_CONFIG_DIR"), *home = getenv("HOME");
    char next[MU_SETTINGS_PATH];
    int n;
    if (override != NULL && *override) n = snprintf(next, sizeof(next), "%s", override);
    else if (home != NULL && *home) n = snprintf(next, sizeof(next), "%s/.mu", home);
    else return "Settings require HOME or an absolute MU_CONFIG_DIR";
    if (n < 0 || (size_t)n >= sizeof(next) || next[0] != '/') return "Invalid or oversized settings directory";
    memcpy(path, next, (size_t)n + 1u);
    return NULL;
}
static int private_file(const struct stat *s)
{
    return S_ISREG(s->st_mode) && s->st_uid == geteuid() &&
        (s->st_mode & 0777) == 0600 && s->st_nlink == 1;
}
typedef enum { LOOKUP, CREATE_SETTINGS, CREATE_HISTORY } directory_mode_t;

static int directory_open(const char *path, directory_mode_t mode, const char **error)
{
    char copy[MU_SETTINGS_PATH], *part;
    struct stat st;
    int fd;
    size_t n = strlen(path);
    *error = "Unsafe or inaccessible settings directory";
    if (n <= 1 || n >= sizeof(copy) || path[0] != '/' || path[n - 1] == '/') return -1;
    memcpy(copy, path, n + 1u);
    /* Validate the whole syntax before treating a missing prefix as absence. */
    part = copy + 1;
    for (;;) {
        char *slash = strchr(part, '/');
        if (slash != NULL) *slash = 0;
        if (!*part || strcmp(part, ".") == 0 || strcmp(part, "..") == 0) return -1;
        if (slash == NULL) break;
        part = slash + 1;
    }
    memcpy(copy, path, n + 1u);
    fd = open("/", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd < 0) return -1;
    part = copy + 1;
    for (;;) {
        char *slash = strchr(part, '/');
        int next;
        if (slash != NULL) *slash = 0;
        if (!*part || strcmp(part, ".") == 0 || strcmp(part, "..") == 0) break;
        /* A history directory must never be created in a checkout. Check
         * the parent chain before mkdir, including a worktree's .git file.
         * The database opener rechecks the complete path on every use. */
        if (mode == CREATE_HISTORY) {
            if (!fstatat(fd, ".git", &st, AT_SYMLINK_NOFOLLOW) || errno != ENOENT) {
                *error = "Choose a private MU_CONFIG_DIR outside a Git checkout";
                break;
            }
            if (fstat(fd, &st) || (st.st_uid != geteuid() && st.st_uid != 0) ||
                ((st.st_mode & 0022) && !(st.st_mode & S_ISVTX))) break;
        }
        if (mode != LOOKUP && slash == NULL) {
            if (mkdirat(fd, part, 0700) == 0) {
                if (fsync(fd) != 0) break;
            } else if (errno != EEXIST) break;
        }
        next = openat(fd, part, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        if (next < 0) {
            if (mode == LOOKUP && errno == ENOENT) *error = NULL;
            break;
        }
        if (close(fd) != 0) { (void)close(next); return -1; }
        fd = next;
        if (slash == NULL) {
            if (fstat(fd, &st) != 0 || st.st_uid != geteuid() || (st.st_mode & 0777) != 0700) break;
            *error = NULL; return fd;
        }
        part = slash + 1;
    }
    if (close(fd) != 0) *error = "Cannot close settings directory";
    return -1;
}
const char *mu_settings_ensure_history_directory(const char *directory)
{
    const char *error;
    int fd = directory_open(directory, CREATE_HISTORY, &error);
    if (fd < 0) return error;
    return close(fd) ? "Cannot close private directory" : NULL;
}
static int decode(const char *text, size_t size, mu_settings_t *out)
{
    mu_json_t json = {0};
    mu_settings_t next = *out;
    yyjson_val *root, *key, *value;
    yyjson_obj_iter iter;
    const char *provider, *model;
    int ok = 0;
    if (!mu_json_read(&json, text, size, MU_SETTINGS_BYTES)) goto done;
    root = yyjson_doc_get_root(json.doc);
    if (!mu_json_object(root)) goto done;
    iter = yyjson_obj_iter_with(root);
    while ((key = yyjson_obj_iter_next(&iter)) != NULL) {
        const char *name = yyjson_get_str(key);
        if (strcmp(name, "version") && strcmp(name, "provider") && strcmp(name, "model") &&
            strcmp(name, "requests") && strcmp(name, "steps") && strcmp(name, "effort")) goto done;
    }
    value = yyjson_obj_get(root, "version");
    if (!yyjson_is_uint(value) || yyjson_get_uint(value) != 1) goto done;
    provider = mu_json_string(yyjson_obj_get(root, "provider"));
    model = mu_json_string(yyjson_obj_get(root, "model"));
    if (provider == NULL || model == NULL || !mu_settings_word(provider, sizeof(next.provider)) ||
        !mu_settings_word(model, sizeof(next.model))) goto done;
    strcpy(next.provider, provider); strcpy(next.model, model);
    next.effort[0] = 0;
    value = yyjson_obj_get(root, "effort");
    if (value != NULL) {
        const char *level = mu_json_string(value);
        if (!level || !mu_settings_word(level, sizeof(next.effort)) || !mu_catalog_accepts(provider, model, level)) goto done;
        strcpy(next.effort, level);
    }
    value = yyjson_obj_get(root, "requests");
    if (value != NULL) {
        if (!yyjson_is_uint(value) || yyjson_get_uint(value) < 1 || yyjson_get_uint(value) > 128) goto done;
        next.requests = (size_t)yyjson_get_uint(value);
    }
    value = yyjson_obj_get(root, "steps");
    if (value != NULL) {
        if (!yyjson_is_uint(value) || yyjson_get_uint(value) < 1 || yyjson_get_uint(value) > 128) goto done;
        next.steps = (size_t)yyjson_get_uint(value);
    }
    if (next.requests < 1 || next.requests > 128 || next.steps < 1 || next.steps > 128) goto done;
    *out = next; ok = 1;
done:
    mu_json_close(&json); return ok;
}
const char *mu_settings_load(const char *path, mu_settings_t *out, int *present)
{
    const char *error;
    char text[MU_SETTINGS_BYTES + 1u];
    mu_settings_t next = *out;
    struct stat st;
    size_t used = 0;
    int directory, fd;
    *present = 0;
    directory = directory_open(path, LOOKUP, &error);
    if (directory < 0) return error;
    fd = openat(directory, "settings.json", O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) {
        error = errno == ENOENT ? NULL : "Cannot open settings.json without following links";
        if (close(directory) != 0) error = "Cannot close settings directory";
        return error;
    }
    error = "Unsafe settings.json: expected owned single-link mode-0600 regular file";
    if (fstat(fd, &st) != 0 || !private_file(&st)) goto done;
    error = "Settings exceed 1024 bytes or cannot be read";
    if (st.st_size < 0 || st.st_size > MU_SETTINGS_BYTES) goto done;
    for (;;) {
        ssize_t n = read(fd, text + used, sizeof(text) - used);
        if (n < 0) { if (errno == EINTR) continue; goto done; }
        if (n == 0) break;
        used += (size_t)n;
        if (used > MU_SETTINGS_BYTES) goto done;
    }
    error = decode(text, used, &next) ? NULL : "Invalid settings.json (version, fields, IDs or limits); no fallback";
done:
    if (close(fd) != 0) error = "Cannot close settings.json";
    if (close(directory) != 0) error = "Cannot close settings directory";
    if (error == NULL) { *out = next; *present = 1; }
    return error;
}
static int encode(const mu_settings_t *s, char text[MU_SETTINGS_BYTES], size_t *size)
{
    void *pool = malloc(8192);
    yyjson_alc allocator;
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *root;
    char *encoded;
    int ok = 0;
    if (pool == NULL || !yyjson_alc_pool_init(&allocator, pool, 8192) ||
        (doc = yyjson_mut_doc_new(&allocator)) == NULL) goto done;
    root = yyjson_mut_obj(doc);
    if (root == NULL || !yyjson_mut_obj_add_uint(doc, root, "version", 1) ||
        !yyjson_mut_obj_add_str(doc, root, "provider", s->provider) ||
        !yyjson_mut_obj_add_str(doc, root, "model", s->model) ||
        (s->effort[0] && !yyjson_mut_obj_add_str(doc, root, "effort", s->effort)) ||
        !yyjson_mut_obj_add_uint(doc, root, "requests", s->requests) ||
        !yyjson_mut_obj_add_uint(doc, root, "steps", s->steps)) goto done;
    yyjson_mut_doc_set_root(doc, root);
    encoded = yyjson_mut_write_opts(doc, 0, &allocator, size, NULL);
    if (encoded == NULL || *size > MU_SETTINGS_BYTES) goto done;
    memcpy(text, encoded, *size); ok = 1;
done:
    if (doc != NULL) yyjson_mut_doc_free(doc);
    free(pool); return ok;
}
const char *mu_settings_save(const char *path, const mu_settings_t *s)
{
    const char *error;
    char text[MU_SETTINGS_BYTES];
    size_t size, used = 0;
    int directory, fd = -1, created = 0;
    struct stat st;
    if (!mu_settings_word(s->provider, sizeof(s->provider)) || !mu_settings_word(s->model, sizeof(s->model)) ||
        (s->effort[0] && (!mu_settings_word(s->effort, sizeof(s->effort)) || !mu_catalog_accepts(s->provider, s->model, s->effort))) ||
        s->requests < 1 || s->requests > 128 || s->steps < 1 || s->steps > 128)
        return "Select a valid model and bounded limits before saving";
    if (!encode(s, text, &size)) return "Cannot encode bounded settings";
    directory = directory_open(path, CREATE_SETTINGS, &error);
    if (directory < 0) return error;
    error = "Settings are busy or the directory lock failed";
    if (flock(directory, LOCK_EX | LOCK_NB) != 0) goto done;
    error = "Unsafe or inaccessible existing settings.json";
    if (fstatat(directory, "settings.json", &st, AT_SYMLINK_NOFOLLOW) == 0) {
        if (!private_file(&st)) goto done;
    } else if (errno != ENOENT) goto done;
    error = "Settings save failed; temporary or replaced file may remain";
    fd = openat(directory, ".settings.tmp", O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
    if (fd < 0) goto done;
    created = 1;
    if (fchmod(fd, 0600) != 0) goto done;
    while (used < size) {
        ssize_t n = write(fd, text + used, size - used);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) goto done;
        used += (size_t)n;
    }
    if (fsync(fd) != 0) goto done;
    if (close(fd) != 0) { fd = -1; goto done; }
    fd = -1;
    /* Only after rename is the new selection visible. A later failure must not
     * be described as an unchanged file, and must never trigger an implicit retry. */
    if (renameat(directory, ".settings.tmp", directory, "settings.json") != 0) goto done;
    created = 0;
    if (fsync(directory) == 0) error = NULL;
done:
    if (fd >= 0 && close(fd) != 0) error = "Cannot close settings temporary file";
    if (created && unlinkat(directory, ".settings.tmp", 0) != 0) error = "Cannot remove settings temporary file";
    if (close(directory) != 0) error = "Cannot close settings directory; file may have changed";
    return error;
}
