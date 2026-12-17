#define _POSIX_C_SOURCE 200809L
#include "auth_fixture.h"
#include "check.h"
#include "models/codex/auth_posix.h"
#include "shared/http.h"
#include "shared/json.h"
#ifdef MU_WITH_STORE
#include "shared/posix_output.h"
#endif
#include <curl/curl.h>
#include <errno.h>
#include <openssl/evp.h>
#include <png.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <termios.h>
#include <time.h>
#include <unistd.h>

/* Fail one specific terminal handoff, never the final restoration attempt. */
int __real_tcsetattr(int fd, int when, const struct termios *mode);
int __wrap_tcsetattr(int fd, int when, const struct termios *mode)
{
    const char *fault = getenv("MU_TEST_WRITE");
    if (fault != NULL && !(mode->c_lflag & ECHO)) {
        struct termios current;
        CHECK(tcgetattr(fd, &current) == 0);
        if (((mode->c_lflag & ICANON) && strcmp(fault, "begin-prompt") == 0) ||
            (!(mode->c_lflag & ICANON) && !(current.c_lflag & ECHO) && strcmp(fault, "end-prompt") == 0)) {
            errno = EIO;
            return -1;
        }
    }
    return __real_tcsetattr(fd, when, mode);
}

/* Keep the real POSIX prompt, clock, entropy, polling and credential store.
 * Force the manual browser path without reserving a port on the test host. */
int __wrap_bind(int fd, const struct sockaddr *address, socklen_t length)
{
    (void)fd; (void)address; (void)length;
    errno = EADDRINUSE;
    return -1;
}
CURLcode __wrap_curl_easy_perform(CURL *curl)
{
    (void)curl;
    CHECK(0 && "unexpected transport in offline login test");
    return CURLE_FAILED_INIT;
}
static mu_auth_result_t post(void *context, const char *url, const char *type, const char *body,
    uint64_t deadline, char *response, size_t capacity, size_t *size, long *status)
{
    const char *reply;
    (void)context; (void)type; (void)deadline;
    if (strstr(url, "/deviceauth/usercode")) {
        reply = "{\"device_auth_id\":\"fixture-id\",\"user_code\":\"TEST-CODE\",\"interval\":1}";
    } else if (strstr(url, "/deviceauth/token")) {
        CHECK(strstr(body, "fixture-id") && strstr(body, "TEST-CODE"));
        reply = AUTH_TEST_CODE;
    } else {
        CHECK(strstr(url, "/oauth/token"));
        if (strstr(body, "code=PRIVATE_MANUAL_CODE"))
            reply = "{\"access_token\":\"" AUTH_TEST_ACCESS "\",\"refresh_token\":\"browser-fixture\",\"expires_in\":3600}";
        else {
            CHECK(strstr(body, "code=test-code"));
            reply = AUTH_TEST_TOKEN;
        }
    }
    *status = 200; *size = strlen(reply);
    CHECK(*size < capacity);
    memcpy(response, reply, *size + 1);
    return MU_AUTH_OK;
}
mu_auth_io_t __real_mu_auth_posix_io(mu_auth_posix_t *platform);
mu_auth_io_t __wrap_mu_auth_posix_io(mu_auth_posix_t *platform)
{
    mu_auth_io_t io = __real_mu_auth_posix_io(platform);
    io.post = post;
    return io;
}
#ifdef MU_WITH_STORE
/* Replace the fixture directory only after the frontend has confirmed the
 * selection. The second collection is already bound to the replacement. */
char *__real_realpath(const char *, char *);
char *__wrap_realpath(const char *path, char *resolved)
{
    const char *fault = getenv("MU_TEST_WRITE");
    const char *base = strrchr(path, '/');
    if (fault && !strcmp(fault, "swap-store") && base && !strcmp(base, "/swap-store")) {
        CHECK(!unsetenv("MU_TEST_WRITE"));
        CHECK(!rename("../root", "../old-root") && !rename("../replacement", "../root"));
    }
    return __real_realpath(path, resolved);
}
mu_posix_result_t __real_mu_posix_notice(FILE *, const char *, uint64_t, const volatile sig_atomic_t *);
mu_posix_result_t __wrap_mu_posix_notice(FILE *out, const char *text, uint64_t deadline, const volatile sig_atomic_t *cancel)
{
    const char *fault = getenv("MU_TEST_WRITE");
    if (fault && !strcmp(fault, "review-notice") && !strncmp(text, "unresolved_effect ", 18))
        return MU_POSIX_TIMEOUT;
    return __real_mu_posix_notice(out, text, deadline, cancel);
}

/* Inspect the native request. Neither the script nor !! output belongs to
 * the model. Only a real, attached process result can select the answer. */
static int shell_task(const char *body, size_t calls, char *response, size_t capacity)
{
    mu_json_t request = {0}, task = {0};
    yyjson_val *items, *root, *report, *last, *item;
    const char *text, *answer = "NO_SHELL_REPORT";
    size_t i, count;
    int n;
    CHECK(!strstr(body, "LOCAL_ONLY") && !strstr(body, "PRIVATE_SCRIPT") && !strstr(body, "DROP_ON_RESET"));
    CHECK(mu_json_read(&request, body, strlen(body), 262144));
    items = yyjson_obj_get(yyjson_doc_get_root(request.doc), "input");
    yyjson_arr_foreach(items, i, count, item) {
        CHECK(!yyjson_equals_str(yyjson_obj_get(item, "type"), "function_call"));
        CHECK(!yyjson_equals_str(yyjson_obj_get(item, "type"), "function_call_output"));
    }
    last = yyjson_arr_get_last(items);
    CHECK(yyjson_equals_str(yyjson_obj_get(last, "role"), "user"));
    text = mu_json_string(yyjson_obj_get(last, "content"));
    CHECK(text && mu_json_read(&task, text, strlen(text), 131072));
    root = yyjson_doc_get_root(task.doc);
    report = yyjson_obj_get(root, "user_shell");
    if (yyjson_equals_str(yyjson_obj_get(root, "task"), "SHELL-CHECK reset")) {
        CHECK(!calls && !report && !strstr(body, "token-A") && !strstr(body, "token-B"));
    } else if (yyjson_equals_str(yyjson_obj_get(root, "task"), "SHELL-CHECK followup")) {
        CHECK(calls == 2 && !report && strstr(body, "FROM_A") && strstr(body, "FROM_B"));
    } else {
        CHECK(calls < 2 && yyjson_obj_size(report) == 13 && yyjson_get_sint(yyjson_obj_get(report, "exit_code")) == 7);
        text = mu_json_string(yyjson_obj_get(report, "stdout"));
        CHECK(text && (!strcmp(text, "token-A") || !strcmp(text, "token-B")));
        answer = !strcmp(text, "token-A") ? "FROM_A" : "FROM_B";
    }
    n = snprintf(response, capacity,
        "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"r%zu\",\"status\":\"completed\","
        "\"output\":[{\"type\":\"message\",\"id\":\"m%zu\",\"role\":\"assistant\",\"status\":\"completed\","
        "\"content\":[{\"type\":\"output_text\",\"text\":\"%s\"}]}]}}\n\n", calls, calls, answer);
    mu_json_close(&task); mu_json_close(&request);
    return n;
}
/* Each new CLI task consumes the last real native observation. */
static int reconcile(const char *body, size_t calls, char *response, size_t capacity)
{
    mu_json_t request = {0}, task = {0}, result = {0}, observation = {0};
    yyjson_val *items, *last, *root, *output = NULL;
    const char *name = NULL, *args = NULL, *text;
    int n;
    CHECK(calls < 2 && mu_json_read(&request, body, strlen(body), 262144));
    items = yyjson_obj_get(yyjson_doc_get_root(request.doc), "input");
    text = mu_json_string(yyjson_obj_get(yyjson_arr_get(items, 1), "content"));
    CHECK(text && mu_json_read(&task, text, strlen(text), 131072));
    root = yyjson_doc_get_root(task.doc);
    if (calls) {
        last = yyjson_arr_get_last(items);
        CHECK(yyjson_equals_str(yyjson_obj_get(last, "type"), "function_call_output"));
        text = mu_json_string(yyjson_obj_get(last, "output"));
        CHECK(text && mu_json_read(&result, text, strlen(text), 65536));
        text = mu_json_string(yyjson_obj_get(yyjson_doc_get_root(result.doc), "output"));
        CHECK(text && mu_json_read(&observation, text, strlen(text), 32768));
        output = yyjson_doc_get_root(observation.doc);
    }
    if (yyjson_equals_str(yyjson_obj_get(root, "task"), "RECONCILE-agents") ||
        yyjson_equals_str(yyjson_obj_get(root, "task"), "RECONCILE-crash")) {
        if (!calls) {
            CHECK(strstr(body, "delegate"));
            name = "delegate";
            args = yyjson_equals_str(yyjson_obj_get(root, "task"), "RECONCILE-crash") ?
                "{\"tasks\":[{\"goal\":\"RECONCILE-wait\",\"requests\":2,\"mode\":\"read\",\"deliverable\":\"answer\"},"
                "{\"goal\":\"RECONCILE-b\",\"requests\":3,\"mode\":\"read\",\"deliverable\":\"answer\"}]}" :
                "{\"tasks\":[{\"goal\":\"RECONCILE-a\",\"requests\":2,\"mode\":\"read\",\"deliverable\":\"answer\"},"
                "{\"goal\":\"RECONCILE-b\",\"requests\":3,\"mode\":\"read\",\"deliverable\":\"answer\"}]}";
        } else {
            yyjson_val *children = yyjson_obj_get(output,"children"), *item;
            size_t i, count;
            CHECK(yyjson_arr_size(children) == 2);
            yyjson_arr_foreach(children,i,count,item) {
                if (!yyjson_is_true(yyjson_obj_get(item, "completed")))
                    fprintf(stderr, "Child stopped with %s after %llu dispatches\n", yyjson_get_str(yyjson_obj_get(item,"stop")),
                        (unsigned long long)yyjson_get_uint(yyjson_obj_get(item,"used")));
                CHECK(yyjson_is_true(yyjson_obj_get(item,"completed")) && yyjson_get_uint(yyjson_obj_get(item,"used")) == 2);
                CHECK(yyjson_equals_str(yyjson_obj_get(item,"answer"),"Evidence checked"));
            }
        }
    } else if (yyjson_obj_get(root,"assignment")) {
        int a = yyjson_equals_str(yyjson_obj_get(root,"task"), "RECONCILE-a");
        CHECK(a || yyjson_equals_str(yyjson_obj_get(root,"task"), "RECONCILE-b"));
        CHECK(!strstr(body,"RECONCILE-agents") && !strstr(body,"RECONCILE-crash") &&
            !strstr(body,"\"name\":\"delegate\"") && !strstr(body,"\"name\":\"run_process\""));
        if (!calls) {
            name = "read_file";
            args = a ? "{\"path\":\"a\",\"offset\":0,\"length\":16}" : "{\"path\":\"b\",\"offset\":0,\"length\":16}";
        } else CHECK(yyjson_equals_str(yyjson_obj_get(output,"content"),a ? "FROM_ONE" : "FROM_TWO"));
    } else if (yyjson_equals_str(yyjson_obj_get(root, "task"), "RECONCILE-mcp")) {
        CHECK(strstr(body, "mcp__local__echo") && !strstr(body, "mcp_server.py") &&
            !strstr(body, "SECRET_META") && !strstr(body, "mcp__local__unsafe"));
        if (!calls) { name = "mcp__local__echo"; args = "{\"message\":\"realwire\",\"count\":2}"; }
        else CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_arr_get_first(yyjson_obj_get(output, "content")), "text"),
            "RESPONSE_realwirerealwire"));
    } else if (yyjson_equals_str(yyjson_obj_get(root, "task"), "RECONCILE-test")) {
        if (!calls) {
            name = "run_process"; args = "{\"argv\":[\"sh\",\"-c\",\"printf x >> attempts; exit 1\"],\"cwd\":\".\"}";
        } else {
            CHECK(yyjson_get_uint(yyjson_obj_get(output, "exit_code")) == 1);
            name = "edit_file";
        }
    } else if (yyjson_equals_str(yyjson_obj_get(root, "task"), "RECONCILE-select")) {
        CHECK(!yyjson_obj_get(root, "handoff") && strstr(body, "OLD-RULE"));
        if (!calls) { name = "read_file"; args = "{\"path\":\"fact\",\"offset\":0,\"length\":16}"; }
        else CHECK(yyjson_equals_str(yyjson_obj_get(output, "content"), "public-fact"));
    } else if (yyjson_equals_str(yyjson_obj_get(root, "task"), "RECONCILE-use")) {
        yyjson_val *array = yyjson_obj_get(root, "handoff"), *item = yyjson_arr_get_first(array);
        CHECK(yyjson_arr_size(array) == 1 && !strstr(body, "OLD-RULE") && !strstr(body, "RECONCILE-select"));
        CHECK(!strstr(body, "write_file") && !strstr(body, "run_process") && strstr(body, "NEW-RULE"));
        CHECK(yyjson_get_uint(yyjson_obj_get(item, "turn")) == 1 && yyjson_get_uint(yyjson_obj_get(item, "request")) == 2);
        CHECK(yyjson_equals_str(yyjson_obj_get(item, "tool"), "read_file") && strstr(body, "public-fact"));
        if (!calls) { name = "read_file"; args = "{\"path\":\"fact\",\"offset\":0,\"length\":16}"; }
        else CHECK(yyjson_equals_str(yyjson_obj_get(output, "content"), "current-fact"));
    } else if (yyjson_equals_str(yyjson_obj_get(root, "task"), "RECONCILE-fresh")) {
        CHECK(!calls && !yyjson_obj_get(root, "handoff") && !strstr(body, "public-fact"));
    } else if (yyjson_equals_str(yyjson_obj_get(root, "task"), "RECONCILE-read")) {
        CHECK(yyjson_is_arr(yyjson_obj_get(root, "handoff")));
        if (!calls) { name = "read_file"; args = "{\"path\":\"attempts\",\"offset\":0,\"length\":16}"; }
        else CHECK(yyjson_equals_str(yyjson_obj_get(output, "content"), "x"));
    } else {
        CHECK(yyjson_equals_str(yyjson_obj_get(root, "task"), "RECONCILE-fix"));
        if (!calls) name = "edit_file";
        else CHECK(yyjson_is_true(yyjson_obj_get(output, "applied")));
    }
    if (name) {
        yyjson_mut_val value = {0};
        char *encoded;
        if (!args) args = "{\"path\":\"code\",\"old_text\":\"before\",\"new_text\":\"after\"}";
        CHECK(yyjson_mut_set_strn(&value, args, strlen(args)));
        encoded = yyjson_mut_val_write(&value, 0, NULL);
        CHECK(encoded);
        n = snprintf(response, capacity,
            "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"r%zu\",\"status\":\"completed\","
            "\"output\":[{\"type\":\"function_call\",\"id\":\"m%zu\",\"status\":\"completed\","
            "\"call_id\":\"c%zu\",\"name\":\"%s\",\"arguments\":%s}]}}\n\n", calls, calls, calls, name, encoded);
        free(encoded);
    } else n = snprintf(response, capacity,
        "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"r1\",\"status\":\"completed\","
        "\"output\":[{\"type\":\"message\",\"id\":\"m1\",\"role\":\"assistant\",\"status\":\"completed\","
        "\"content\":[{\"type\":\"output_text\",\"text\":\"Evidence checked\"}]}]}}\n\n");
    mu_json_close(&observation); mu_json_close(&result); mu_json_close(&task); mu_json_close(&request);
    return n;
}
#endif

static int released(const mu_cancel_t *cancel)
{
    size_t i;
    struct timespec delay = {0, 10000000};
    for (i = 0; i < 700 && access("release", F_OK); ++i) {
        if (cancel->requested(cancel->context)) return 0;
        nanosleep(&delay, NULL);
    }
    CHECK(!access("release", F_OK));
    return 1;
}
/* Inspect the actual native order. The instruction changes the answer only
 * when both the real read and a separately denied mutation are present. */
static int steer_task(const char *body, size_t calls, char *response, size_t capacity)
{
    const char *answer = "NO_BOUNDARY";
    CHECK(strstr(body, "steering=true") && strstr(body, "retains this turn's workspace rules"));
    CHECK(!strstr(body, "UNSENT") && !strstr(body, "DUPLICATE") && !strstr(body, "APPROVAL_TEXT"));
    if (strstr(body, "STEER-BATCH")) {
        mu_json_t request = {0}, note = {0};
        yyjson_val *items, *read, *denial, *last, *root;
        const char *content;
        if (!calls) return snprintf(response, capacity,
            "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"r0\",\"status\":\"completed\","
            "\"output\":[{\"type\":\"function_call\",\"id\":\"m0\",\"status\":\"completed\","
            "\"call_id\":\"c0\",\"name\":\"read_file\",\"arguments\":\"{\\\"path\\\":\\\"fact\\\",\\\"offset\\\":0,\\\"length\\\":16}\"},"
            "{\"type\":\"function_call\",\"id\":\"m1\",\"status\":\"completed\","
            "\"call_id\":\"c1\",\"name\":\"write_file\",\"arguments\":\"{\\\"path\\\":\\\"forbidden\\\","
            "\\\"content\\\":\\\"NEVER\\\",\\\"overwrite\\\":false}\"}]}}\n\n");
        CHECK(calls == 1 && mu_json_read(&request, body, strlen(body), 262144));
        items = yyjson_obj_get(yyjson_doc_get_root(request.doc), "input");
        read = yyjson_arr_get(items, 4); denial = yyjson_arr_get(items, 5);
        CHECK(yyjson_equals_str(yyjson_obj_get(read, "call_id"), "c0") &&
              yyjson_equals_str(yyjson_obj_get(denial, "call_id"), "c1"));
        content = mu_json_string(yyjson_obj_get(read, "output"));
        CHECK(content && strstr(content, "value-9"));
        content = mu_json_string(yyjson_obj_get(denial, "output"));
        CHECK(content && strstr(content, "denied"));
        answer = "READ_NINE";
        if (yyjson_arr_size(items) != 6) {
            last = yyjson_arr_get_last(items);
            CHECK(yyjson_arr_size(items) == 7 && yyjson_equals_str(yyjson_obj_get(last, "role"), "user"));
            content = mu_json_string(yyjson_obj_get(last, "content"));
            CHECK(content && mu_json_read(&note, content, strlen(content), 131072));
            root = yyjson_doc_get_root(note.doc);
            CHECK(yyjson_obj_size(root) == 2 && yyjson_is_true(yyjson_obj_get(root, "steering")));
            CHECK(yyjson_equals_str(yyjson_obj_get(root, "task"), "加二 \"原文\""));
            answer = "ELEVEN_AFTER_BOTH";
        }
        mu_json_close(&note); mu_json_close(&request);
    } else CHECK(!calls && !strstr(body, "\\\"steering\\\""));
    return snprintf(response, capacity,
        "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"answer\",\"status\":\"completed\","
        "\"output\":[{\"type\":\"message\",\"id\":\"final\",\"role\":\"assistant\",\"status\":\"completed\","
        "\"content\":[{\"type\":\"output_text\",\"text\":\"%s\"}]}]}}\n\n", answer);
}
/* The PTY test releases the final event only after observing a provisional
 * frame. A real cancellation also ends the wait, without synthesizing text. */
static mu_http_result_t stream_task(mu_http_state_t *state, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status, const mu_http_receiver_t *receiver)
{
    static const char prefix[] =
        "data: {\"type\":\"response.created\",\"response\":{\"id\":\"r%d\"}}\r\n\r\n"
        "data: {\"type\":\"response.reasoning_summary_text.delta\",\"delta\":\"PRIVATE_REASON\"}\n\n"
        "data: {\"type\":\"response.function_call_arguments.delta\",\"delta\":\"PRIVATE_ARG\"}\n\n"
        "data: {\"type\":\"response.output_item.added\",\"output_index\":0,\"item\":{\"id\":\"m%d\","
            "\"type\":\"message\",\"role\":\"assistant\",\"status\":\"in_progress\"}}\n\n"
        "data: {\"type\":\"response.content_part.added\",\"item_id\":\"m%d\",\"output_index\":0,\"content_index\":0,"
            "\"part\":{\"type\":\"output_text\",\"text\":\"\"}}\n\n"
        "data: {\"type\":\"response.output_text.delta\",\"item_id\":\"m%d\",\"output_index\":0,\"content_index\":0,"
            "\"delta\":\"%s\\u001b[2J\"}\n\n";
    static const char tail[] =
        "data: {\"type\":\"response.output_text.delta\",\"item_id\":\"m%d\",\"output_index\":0,\"content_index\":0,"
            "\"delta\":\"FINISHED\"}\n\n"
        "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"r%d\",\"status\":\"completed\","
            "\"output\":[{\"type\":\"message\",\"id\":\"m%d\",\"role\":\"assistant\",\"status\":\"completed\","
            "\"content\":[{\"type\":\"output_text\",\"text\":\"公开\\u001b[2J%sFINISHED\"}]}]}}\n\n";
    static const char chunk[] =
        "data: {\"type\":\"response.output_text.delta\",\"item_id\":\"m1\",\"output_index\":0,\"content_index\":0,"
            "\"delta\":\"z\"}\n\n";
    char fill[513];
    size_t burst = strstr(body, "STREAM-BURST") ? sizeof(fill) - 1 : 0;
    int next = strstr(body, "STREAM-NEXT") != NULL;
    const char *label = !next && strstr(body, "STREAM-MISMATCH") ? "暂存" : "公开";
    size_t i, used;
    int n;
    CHECK(receiver && state->calls == (size_t)next);
    if (next) CHECK(!strstr(body, "暂存") && strstr(body, "公开") && strstr(body, "FINISHED"));
    n = snprintf(response, capacity, prefix, next + 1, next + 1, next + 1, next + 1, label);
    CHECK(n > 0 && (size_t)n + burst * sizeof(chunk) + sizeof(tail) < capacity);
    used = (size_t)n;
    ++state->calls;
    for (i = 0; i < used; ++i) {
        receiver->received(receiver->context, i + 1);
    }
    /* The producer must not depend on one render or acknowledgment per event. */
    for (i = 0; i < burst; ++i) {
        memcpy(response + used, chunk, sizeof(chunk) - 1);
        used += sizeof(chunk) - 1;
    }
    if (burst) receiver->received(receiver->context, used);
    if (!released(cancel)) return MU_HTTP_CANCELLED;
    if (strstr(body, "STREAM-DROP")) return MU_HTTP_ERROR;
    if (strstr(body, "STREAM-LIMIT")) return MU_HTTP_CAPACITY;
    memset(fill, 'z', burst);
    fill[burst] = 0;
    n = snprintf(response + used, capacity - used, tail, next + 1, next + 1, next + 1, fill);
    CHECK(n > 0 && (size_t)n < capacity - used);
    *size = used + (size_t)n;
    receiver->received(receiver->context, *size);
    *status = state->status = 200;
    return MU_HTTP_OK;
}
/* Derive the answer from the pixels received over the native wire. */
static const char *pixel(const char *body)
{
    mu_json_t request = {0}, envelope = {0};
    yyjson_val *messages, *content;
    const char *answer = "NO_IMAGE", *text;
    CHECK(mu_json_read(&request, body, strlen(body), 262144));
    messages = yyjson_obj_get(yyjson_doc_get_root(request.doc), "input");
    CHECK(yyjson_arr_size(messages) == 2);
    content = yyjson_obj_get(yyjson_arr_get(messages, 1), "content");
    text = mu_json_string(yyjson_is_str(content) ? content : yyjson_obj_get(yyjson_arr_get(content, 0), "text"));
    CHECK(text && mu_json_read(&envelope, text, strlen(text), 16384));
    CHECK(yyjson_equals_str(yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "task"), "ASK_PIXEL"));
    if (yyjson_is_arr(content)) {
        png_image image = {.version = PNG_IMAGE_VERSION};
        unsigned char bytes[1024], rgba[4];
        yyjson_val *part = yyjson_arr_get(content, 1);
        const char *data = mu_json_string(yyjson_obj_get(part, "image_url"));
        size_t length;
        int size;
        CHECK(yyjson_arr_size(content) == 2 && yyjson_equals_str(yyjson_obj_get(part, "type"), "input_image"));
        CHECK(data && !strncmp(data, "data:image/png;base64,", 22));
        data += 22; length = strlen(data);
        CHECK(length >= 4 && length < sizeof(bytes) && length % 4 == 0);
        size = EVP_DecodeBlock(bytes, (const unsigned char *)data, (int)length);
        CHECK(size > 2);
        size -= (data[length - 1] == '=') + (data[length - 2] == '=');
        CHECK((uint64_t)size == yyjson_get_uint(yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "png_bytes")));
        CHECK(png_image_begin_read_from_memory(&image, bytes, (size_t)size));
        CHECK(image.width == 1 && image.height == 1);
        image.format = PNG_FORMAT_RGBA;
        CHECK(png_image_finish_read(&image, NULL, rgba, 0, NULL));
        png_image_free(&image);
        if (!memcmp(rgba, "\xff\0\0\xff", 4)) answer = "PIXEL_RED";
        else if (!memcmp(rgba, "\0\xff\0\xff", 4)) answer = "PIXEL_GREEN";
        else answer = "OTHER_PIXEL";
    } else CHECK(!yyjson_obj_get(yyjson_doc_get_root(envelope.doc), "png_bytes"));
    mu_json_close(&envelope); mu_json_close(&request);
    return answer;
}
mu_http_result_t __wrap_mu_http_post(mu_http_state_t *state, const char *url,
    const char *const *headers, size_t count, const char *body, const mu_cancel_t *cancel,
    char *response, size_t capacity, size_t *size, long *status, const mu_http_receiver_t *receiver)
{
    int n;
    int followup = strstr(body, "check again") != NULL;
    CHECK(state->calls < state->limit && count >= 2 && strstr(url, "/codex/responses"));
    CHECK(strcmp(headers[0], "Authorization: Bearer " AUTH_TEST_ACCESS) == 0);
    CHECK(strcmp(headers[1], "ChatGPT-Account-ID: test-account") == 0);
    if (strstr(body, "ASK_PIXEL")) {
        CHECK(!state->calls);
        n = snprintf(response, capacity,
            "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"r\",\"status\":\"completed\","
            "\"output\":[{\"type\":\"message\",\"id\":\"m\",\"role\":\"assistant\",\"status\":\"completed\","
            "\"content\":[{\"type\":\"output_text\",\"text\":\"%s\"}]}]}}\n\n", pixel(body));
        CHECK(n > 0 && (size_t)n < capacity);
        ++state->calls;
        *status = state->status = 200; *size = (size_t)n;
        return MU_HTTP_OK;
    }
    if (strstr(body, "STREAM-"))
        return stream_task(state, body, cancel, response, capacity, size, status, receiver);
    if (strstr(body, "STEER-")) {
        if (!state->calls && strstr(body, "STEER-BATCH")) {
            FILE *ready = fopen("post-ready", "w");
            CHECK(ready && !fclose(ready));
        }
        if (!released(cancel)) return MU_HTTP_CANCELLED;
        n = steer_task(body, state->calls, response, capacity);
        CHECK(n > 0 && (size_t)n < capacity);
        ++state->calls;
        *status = state->status = 200; *size = (size_t)n;
        return MU_HTTP_OK;
    }
#ifdef MU_WITH_STORE
    if (strstr(body, "RECONCILE-wait")) {
        FILE *waiting = fopen("child-waiting","w");
        CHECK(waiting && !fclose(waiting));
        CHECK(!released(cancel));
        return MU_HTTP_CANCELLED;
    }
    if (strstr(body, "RECONCILE-") || strstr(body, "SHELL-CHECK")) {
        n = strstr(body, "SHELL-CHECK") ? shell_task(body, state->calls, response, capacity) :
            reconcile(body, state->calls, response, capacity);
        CHECK(n > 0 && (size_t)n < capacity);
        ++state->calls;
        *status = state->status = 200; *size = (size_t)n;
        return MU_HTTP_OK;
    }
#endif
    CHECK(state->calls == (size_t)followup);
    CHECK(strstr(body, "check fixture") && !strstr(body, "PRIVATE_MANUAL_CODE") && !strstr(body, "TEST-CODE"));
    CHECK(strstr(body, "\"model\":\"gpt-6.3-astra\"") && strstr(body, "\"reasoning\":{\"effort\":\"high\"}"));
    CHECK(!strstr(body, "reasoning_effort"));
    CHECK(strstr(body, "write_file") && strstr(body, "edit_file") && strstr(body, "run_process"));
    CHECK(!strstr(body, "input_tokens") && !strstr(body, "output_tokens"));
    n = snprintf(response, capacity,
        "data: {\"type\":\"response.completed\",\"response\":{\"id\":\"r%zu\",\"status\":\"completed\","
        "\"usage\":{\"input_tokens\":%d,\"output_tokens\":%d},"
        "\"output\":[{\"type\":\"message\",\"id\":\"m%zu\",\"role\":\"assistant\",\"status\":\"completed\","
        "\"content\":[{\"type\":\"output_text\",\"text\":\"STORED_LOGIN_USED\"}]}]}}\n\n",
        state->calls, followup ? 2500 : 1200, followup ? 80 : 50, state->calls);
    CHECK(n > 0 && (size_t)n < capacity);
    ++state->calls;
    *status = state->status = 200;
    *size = (size_t)n;
    return MU_HTTP_OK;
}
