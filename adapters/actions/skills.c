#define _POSIX_C_SOURCE 200809L
#include "skills.h"
#include "workspace.h"
#include "local_internal.h"
#include "shared/json.h"
#include "shared/text.h"
#include <dirent.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define SKILLS 32u
#define SKILL_BYTES 16384u
#define DESCRIPTION 4096u
#define PROJECT_PATH ".agents/skills"
#define MANUAL "SKILL.md"

typedef struct {
    const char *root, *name;
    mu_workspace_id_t identity;
    const char *prefix;
} source_t;
typedef struct {
    source_t *source;
    char name[65], *description;
    int active;
} skill_t;
struct mu_skills {
    source_t project, personal;
    skill_t list[SKILLS];
    size_t count;
    char warnings[8192];
};

static int valid_name(const char *name)
{
    size_t i, n = name ? strlen(name) : 0;
    if (!n || n > 64 || name[0] == '-' || name[n-1] == '-' || strstr(name, "--")) return 0;
    for (i = 0; i < n; ++i) {
        char c = name[i];
        if (c != '-' && !(c >= 'a' && c <= 'z') && !(c >= '0' && c <= '9')) return 0;
    }
    return 1;
}

static char *trim(char *p)
{
    size_t n;
    p += strspn(p, " \t");
    n = strlen(p);
    while (n && (p[n-1] == ' ' || p[n-1] == '\t' || p[n-1] == '\r')) p[--n] = 0;
    return p;
}
static char *line(char **cursor)
{
    char *p = *cursor, *end;
    if (!p) return NULL;
    end = strchr(p, '\n');
    *cursor = end ? end + 1 : NULL;
    if (end) *end = 0;
    return p;
}

/* Deliberately parse only the descriptive fields. Support plain and quoted
 * scalars and indented block descriptions. Never resolve YAML tags, aliases,
 * includes or executable declarations. Reject ambiguous required fields. */
static char *scalar(char *value)
{
    size_t n = strlen(value);
    char *p;
    if (!n) return NULL;
    if (value[0] == '"') {
        mu_json_t json = {0};
        const char *str = NULL;
        if (mu_json_read(&json, value, n, SKILL_BYTES))
            str = mu_json_string(yyjson_doc_get_root(json.doc));
        if (str) strcpy(value, str);
        else value = NULL;
        mu_json_close(&json);
        return value;
    }
    if (value[0] == '\'') {
        char *dest = value;
        if (n < 2 || value[n-1] != '\'') return NULL;
        value[n-1] = 0;
        for (p = value+1; *p; ++p) {
            if (*p == '\'' && *++p != '\'') return NULL;
            *dest++ = *p;
        }
        *dest = 0;
        return value;
    }
    if (strchr("!&*{[>|#%", value[0]) || strstr(value, ": ")) return NULL;
    p = strstr(value, " #");
    if (p) *p = 0;
    return trim(value);
}

static int metadata(char *text, const char *name, char description[DESCRIPTION + 1], char **body)
{
    char *cursor = text, *entry;
    int named = 0, described = 0, block = 0;
    size_t used = 0, chars = 0, i;
    if (strcmp(trim(line(&cursor)), "---")) return 0;
    description[0] = 0;
    while ((entry = line(&cursor))) {
        char *key = trim(entry), *colon, *value;
        if (!*key || *key == '#') continue;
        if (key != entry) {
            size_t n;
            if (!block) continue;
            n = strlen(key);
            if (n + !!used > DESCRIPTION - used) return 0;
            if (used) description[used++] = block == '>' ? ' ' : '\n';
            memcpy(description + used, key, n + 1);
            used += n;
            continue;
        }
        block = 0;
        if (!strcmp(key, "---")) {
            if (!named || !described || !used || !cursor) return 0;
            for (i = 0; i < used; ++i)
                if (((unsigned char)description[i] & 0xc0u) != 0x80u) ++chars;
            *body = cursor;
            return chars && chars <= 1024;
        }
        colon = strchr(key, ':');
        if (!colon || (colon[1] && colon[1] != ' ' && colon[1] != '\t')) return 0;
        *colon = 0;
        value = trim(colon + 1);
        if (!strcmp(trim(key), "name")) {
            if (named++ || !(value = scalar(value)) || strcmp(value, name)) return 0;
        } else if (!strcmp(key, "description")) {
            if (described++) return 0;
            if ((*value == '|' || *value == '>') && (!value[1] || !strcmp(value+1, "-") || !strcmp(value+1, "+")))
                block = *value;
            else {
                if (!(value = scalar(value)) || !(used = strlen(trim(value))) || used > DESCRIPTION) return 0;
                strcpy(description, trim(value));
            }
        }
    }
    return 0;
}

static const char *read_text(const source_t *source, const char *name, const char *file, const mu_cancel_t *cancel,
                             char data[SKILL_BYTES + 1])
{
    char path[MU_WORKSPACE_PATH_CAP];
    const char *error;
    int n = snprintf(path, sizeof(path), "%s%s/%s", source->prefix, name, file);
    size_t size;
    if (n <= 0 || (size_t)n >= sizeof(path)) return "Skill path too long";
    if (mu_workspace_read_text(source->root, &source->identity, path, cancel, data,
        SKILL_BYTES + 1, &size, NULL, &error) != MU_WORKSPACE_OK)
        return error ? error : "Missing skill file";
    return NULL;
}

static const char *scan(mu_skills_t *s, source_t *source, const mu_cancel_t *cancel, mu_text_t *warnings)
{
    mu_environment_t *env;
    struct stat st;
    int fd;
    DIR *dir;
    const char *error = NULL;
    size_t scanned = 0;
    env = mu_environment_open(&(mu_environment_config_t){.workspace=source->root,
        .identity=*source->prefix ? &source->identity : NULL});
    if (!env) return "Cannot open authorized skill root";
    fd = mu_workspace_directory(env, *source->prefix ? PROJECT_PATH : ".");
    if (mu_environment_close(env)) {
        (void)mu_environment_close(env);
        if (fd >= 0) (void)close(fd);
        return "Skill root cleanup failed";
    }
    if (fd < 0) return "Cannot open selected skill directory. Check path, permissions and links";
    if (fstat(fd, &st) || !(dir = fdopendir(fd))) {
        (void)close(fd); return "Cannot list selected skill directory";
    }
    if (!*source->prefix) source->identity = (mu_workspace_id_t){(uintmax_t)st.st_dev, st.st_ino};
    for (;;) {
        struct dirent *entry;
        char data[SKILL_BYTES + 1], desc[DESCRIPTION + 1], *body;
        skill_t *item;
        const char *name, *problem;
        errno = 0;
        entry = readdir(dir);
        if (!entry) { if (errno) error = "Skill directory read failed"; break; }
        if (cancel->requested && cancel->requested(cancel->context)) { error = "Skill scan cancelled"; break; }
        name = entry->d_name;
        if (++scanned > 256) { error = "Skill directory exceeds 256 entries"; break; }
        if (name[0] == '.') continue;
        if (!valid_name(name)) {
            mu_text_add(warnings, "Invalid %s skill directory name ", source->name);
            mu_text_quote(warnings, name);
            mu_text_add(warnings, "\n");
            continue;
        }
        problem = read_text(source, name, MANUAL, cancel, data);
        if (problem || !metadata(data, name, desc, &body)) {
            mu_text_add(warnings, "Skipped %s:%s    %s\n", source->name, name,
                problem ? problem : "Invalid or unsupported frontmatter");
            continue;
        }
        if (s->count == SKILLS) { error = "More than 32 valid skills in selected roots"; break; }
        item = &s->list[s->count++];
        strcpy(item->name, name);
        item->source = source;
        item->description = malloc(strlen(desc) + 1);
        if (!item->description) { error = "Cannot allocate skill description"; break; }
        strcpy(item->description, desc);
    }
    if (closedir(dir)) return "Skill directory cleanup failed";
    return warnings->failed ? "Too many invalid skills to report" : error;
}

static int compare(const void *left, const void *right)
{
    const skill_t *a = left, *b = right;
    int order = strcmp(a->name, b->name);
    return order ? order : strcmp(a->source->name, b->source->name);
}

void mu_skills_close(mu_skills_t *s)
{
    size_t i;
    if (!s) return;
    for (i = 0; i < s->count; ++i) free(s->list[i].description);
    free(s);
}

const char *mu_skills_open(const char *workspace, const mu_workspace_id_t *id, mu_local_scope_t scope,
                           const mu_cancel_t *cancel, mu_skills_t **out)
{
    mu_skills_t *s;
    mu_text_t warnings;
    const char *error = NULL;
    *out = NULL;
    if (!workspace || !id || !cancel || (!scope.project_skills && !scope.skills_dir)) return "Skill directories disabled";
    s = calloc(1, sizeof(*s));
    if (!s) return "Cannot allocate skill catalog";
    warnings = (mu_text_t){s->warnings, 0, sizeof(s->warnings), 0};
    if (scope.project_skills) {
        s->project = (source_t){workspace,"project",*id,PROJECT_PATH "/"};
        error = scan(s, &s->project, cancel, &warnings);
    }
    if (!error && scope.skills_dir) {
        s->personal = (source_t){scope.skills_dir,"user",{0},""};
        error = scan(s, &s->personal, cancel, &warnings);
    }
    if (error) { mu_skills_close(s); return error; }
    qsort(s->list, s->count, sizeof(skill_t), compare);
    *out = s;
    return NULL;
}

static const char *resolve(mu_skills_t *s, const char *id, skill_t **found)
{
    const char *name = strchr(id, ':');
    size_t i;
    *found = NULL;
    for (i = 0; i < s->count; ++i) {
        skill_t *item = s->list + i;
        const char *source = item->source->name;
        if (name && ((size_t)(name-id) != strlen(source) || strncmp(id, source, strlen(source)))) continue;
        if (strcmp(name ? name + 1 : id, item->name)) continue;
        if (*found) return "Ambiguous skill. Choose project:name or user:name";
        *found = item;
    }
    return *found ? NULL : "Skill not found in enabled directories. Check /skills";
}

static const char *load(skill_t *skill, const char *file, const mu_cancel_t *cancel,
                        char storage[SKILL_BYTES+1], char **body)
{
    char desc[DESCRIPTION + 1];
    const char *error;
    int manual = !strcmp(file, MANUAL);
    if (!manual && (!skill->active || strncmp(file, "references/", 11) || !mu_local_path(file)))
        return "Load SKILL.md before requesting a relative references/ file";
    error = read_text(skill->source, skill->name, file, cancel, storage);
    if (error) return error;
    *body = storage;
    if (manual && (!metadata(storage, skill->name, desc, body) || strcmp(desc, skill->description)))
        return "Skill metadata changed. Refresh the catalog on the next turn";
    return NULL;
}

static yyjson_mut_val *identity(yyjson_mut_doc *doc, const skill_t *skill)
{
    yyjson_mut_val *item = yyjson_mut_obj(doc);
    return item && yyjson_mut_obj_add_str(doc, item, "name", skill->name) &&
        yyjson_mut_obj_add_str(doc, item, "source", skill->source->name) ? item : NULL;
}
static yyjson_mut_val *material(yyjson_mut_doc *doc, const skill_t *skill, const char *file, const char *body)
{
    yyjson_mut_val *item = identity(doc, skill);
    return item && yyjson_mut_obj_add_str(doc, item, "file", file) &&
        yyjson_mut_obj_add_str(doc, item, "content", body) ? item : NULL;
}

const char *mu_skills_context(mu_skills_t *s, const char *selection, const mu_cancel_t *cancel, char **out)
{
    char data[SKILL_BYTES + 1], *body = NULL;
    skill_t *skill = NULL;
    yyjson_mut_doc *doc;
    yyjson_mut_val *root, *catalog;
    const char *error = NULL;
    size_t i, size;
    *out = NULL;
    if (selection) {
        error = resolve(s, selection, &skill);
        if (!error) error = load(skill, MANUAL, cancel, data, &body);
        if (error) return error;
    }
    error = "Skill context exceeds 32 KiB or cannot be encoded";
    doc = yyjson_mut_doc_new(NULL);
    if (!doc) return error;
    root = yyjson_mut_obj(doc);
    catalog = yyjson_mut_arr(doc);
    if (!root || !catalog || !yyjson_mut_obj_add_val(doc, root, "available", catalog)) goto done;
    for (i = 0; i < s->count; ++i) {
        yyjson_mut_val *item = identity(doc, s->list + i);
        if (!item || !yyjson_mut_obj_add_str(doc, item, "description", s->list[i].description) ||
            !yyjson_mut_arr_append(catalog, item)) goto done;
    }
    if (skill && !yyjson_mut_obj_add_val(doc, root, "active", material(doc, skill, MANUAL, body))) goto done;
    *out = yyjson_mut_val_write(root, 0, &size);
    if (*out && size <= MU_LOCAL_OUTPUT_CAP) {
        if (skill) skill->active = 1;
        error = NULL;
    } else { free(*out); *out = NULL; }
done:
    yyjson_mut_doc_free(doc);
    return error;
}

const char *mu_skills_warnings(const mu_skills_t *s) { return s ? s->warnings : ""; }

const char *mu_skills_show(mu_skills_t *s, const char *name, const mu_cancel_t *cancel, char *buffer, size_t capacity)
{
    mu_text_t text = {buffer, 0, capacity, 0};
    size_t i;
    if (name && *name) {
        char data[SKILL_BYTES + 1], *body;
        skill_t *skill;
        const char *error = resolve(s, name, &skill);
        if (!error) error = load(skill, MANUAL, cancel, data, &body);
        if (error) return error;
        mu_text_add(&text, "%s:%s    SKILL.md    instructions only\n", skill->source->name, skill->name);
        mu_text_add(&text, "%s\n", body);
    } else {
        mu_text_add(&text, "Skills    %zu available    metadata sent on submit, bodies on request\n", s->count);
        if (s->project.root) mu_text_add(&text, "project    " PROJECT_PATH "/\n");
        if (s->personal.root) {
            mu_text_add(&text, "user       ");
            mu_text_quote(&text, s->personal.root);
            mu_text_add(&text, "\n");
        }
        for (i = 0; i < s->count; ++i)
            mu_text_add(&text, "%s:%s    %s\n", s->list[i].source->name, s->list[i].name, s->list[i].description);
        mu_text_add(&text, "%s/skills ID    preview locally\n/skills use ID TASK    send body and task\n", s->warnings);
    }
    return text.failed ? "Skills panel capacity exceeded" : NULL;
}

static int parse(mu_bytes_t args, mu_json_t *json, const char **id, const char **file)
{
    yyjson_val *root;
    if (!mu_json_read(json, args.data, args.size, MU_LOCAL_ARGUMENT_CAP)) return 0;
    root = yyjson_doc_get_root(json->doc);
    *id = mu_json_string(yyjson_obj_get(root, "skill"));
    *file = mu_json_string(yyjson_obj_get(root, "file"));
    return mu_json_object(root) && yyjson_obj_size(root) == 2 && *id && **id && strlen(*id) < MU_SKILL_ID &&
        *file && strlen(*file) < MU_WORKSPACE_PATH_CAP && mu_local_path(*file) &&
        (!strcmp(*file, MANUAL) || !strncmp(*file, "references/", 11));
}
int mu_skills_validate(const mu_action_t *action)
{
    mu_json_t json = {0};
    const char *id, *file;
    int valid = parse(action->arguments, &json, &id, &file);
    mu_json_close(&json);
    return !valid;
}
void mu_skills_execute(mu_skills_t *s, const mu_request_t *r, const mu_cancel_t *cancel,
                       char *buffer, mu_tool_output_t *out)
{
    mu_json_t json = {0};
    const char *id, *file, *error = "Invalid skill request";
    char data[SKILL_BYTES + 1], *body, *encoded = NULL;
    skill_t *skill;
    size_t size;
    yyjson_mut_doc *doc = NULL;
    yyjson_mut_val *item;
    *out = (mu_tool_output_t){.request_id=r->id,.status=MU_ACTION_ERROR};
    if (!s || !parse(r->data.action.action.arguments, &json, &id, &file)) goto done;
    error = resolve(s, id, &skill);
    if (!error) error = load(skill, file, cancel, data, &body);
    if (error) goto done;
    error = "Skill output exceeds capacity or cannot be encoded";
    doc = yyjson_mut_doc_new(NULL);
    if (!doc || !(item = material(doc, skill, file, body))) goto done;
    encoded = yyjson_mut_val_write(item, 0, &size);
    if (!encoded || size > MU_LOCAL_OUTPUT_CAP) goto done;
    memcpy(buffer, encoded, size);
    out->output = (mu_bytes_t){(const unsigned char *)buffer, size};
    out->status = MU_ACTION_OK;
    skill->active = 1;
    error = NULL;
done:
    if (error) out->output = (mu_bytes_t){(const unsigned char *)error, strlen(error)};
    free(encoded);
    yyjson_mut_doc_free(doc);
    mu_json_close(&json);
}
