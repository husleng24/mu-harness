#define _POSIX_C_SOURCE 200809L
#include "shared/posix_output.h"
#ifdef MU_WITH_AUTH
#include "models/codex/auth_posix.h"
#include "auth_store.h"
#endif
#ifdef MU_WITH_RUN
#include "run.h"
#endif
#ifdef MU_WITH_STORE
#include "store_cli.h"
#endif
#if defined(MU_WITH_RUN) || defined(MU_WITH_AUTH)
#include <curl/curl.h>
#include <openssl/crypto.h>
#endif
#include <signal.h>
#include <stdlib.h>
#include <string.h>

/* Only the reference executable owns process-wide signal handling. */
static volatile sig_atomic_t stop_requested;

static void stop(int number)
{
    (void)number;
    stop_requested = 1;
}

static mu_posix_result_t say(FILE *stream, const char *text)
{
    uint64_t now = mu_posix_now_ms();
    if (now >= UINT64_MAX - 1000) return MU_POSIX_IO;
    /* Final diagnostics also have a one-second output budget. Cancellation must
     * not suppress its own message, nor turn a full stderr pipe into a hang.
     */
    return mu_posix_notice(stream, text, now + 1000, NULL);
}

static mu_posix_result_t usage(void)
{
    return say(stderr, "Usage:\n"
#ifdef MU_WITH_RUN
               "  mu run [--provider codex|anthropic|kimi|glm|deepseek|doubao|gemini] --model ID --workspace /directory --allow-read\n"
               "         [--allow-write] [--allow-exec] [--command-timeout-ms N (default 120000)]\n"
               "         --requests N [--steps N] [--max-tokens N (not Codex)]\n"
               "         [--memory keep|window|summary|adaptive] [--memory-trigger-groups N --memory-keep-groups N]\n"
#ifdef MU_WITH_STORE
               "         [--store /private/directory [--handoff LATEST_RUN] | --recall DIR KEY VERSION]\n"
#endif
               "         [--reasoning-effort none|low|high|max (DeepSeek only)] -- TASK\n"
               "Write/exec flags enable per-action terminal confirmation, never automatic approval. Noninteractive actions are denied.\n"
               "--allow-read includes loading/sending workspace-root AGENTS.md at task start (up to 16384 bytes); no parent/nested discovery.\n"
               "Omitted --provider selects codex; unavailable providers fail without fallback.\n"
               "--requests is required and shared by main/summary tasks; no retries. Memory is volatile by default; non-keep modes require trigger > keep >= 0.\n"
               "Adaptive requires keep >= 1 and authorizes same-model summaries only when the full progress text exceeds 8192 bytes.\n"
#ifdef MU_WITH_STORE
               "--store saves public task/tool text; --handoff sends selected history to the configured model in a new run.\n"
               "--recall sends one matching note to a read-only, non-persistent task; no fallback on a miss.\n"
#endif
               "API keys: MU_KIMI_API_KEY, MU_GLM_API_KEY, MU_DEEPSEEK_API_KEY, MU_DOUBAO_API_KEY, MU_GEMINI_API_KEY.\n"
#endif
#ifdef MU_WITH_STORE
               "  mu memory inspect|export DIR\n  mu memory artifact DIR RUN RECORD\n"
               "  mu memory review DIR RUN REQUEST --reconciled\n  mu memory delete DIR LATEST_RUN --confirm\n"
               "  mu memory enable|keys DIR WORKSPACE\n  mu memory find DIR WORKSPACE VERSION TEXT\n"
               "  mu memory remember DIR WORKSPACE KEY VERSION EXPECTED UNTIL (-- TEXT | --observation RUN RECORD)\n"
               "  mu memory forget DIR WORKSPACE KEY EXPECTED --confirm\n"
               "EXPECTED is the collection revision from keys. UNTIL is an exclusive Unix second, 0 for no expiry.\n"
#endif
#ifdef MU_WITH_AUTH
               "  mu auth login browser|device\n  mu auth status\n"
               "  mu auth refresh\n  mu auth logout\n"
               "Codex credentials: $MU_AUTH_DIR/codex.json, default $HOME/.mu/codex.json.\n"
#endif
#ifdef MU_WITH_ANTHROPIC
               "Anthropic: MU_ANTHROPIC_API_KEY; optional MU_ANTHROPIC_WORKSPACE_ID. No OAuth/cache discovery.\n"
#endif
#if !defined(MU_WITH_RUN) && !defined(MU_WITH_STORE)
               "This build implements authentication only, not model execution.\n"
#endif
               );
}

static int initialize_runtime(void)
{
    struct sigaction action;
    memset(&action, 0, sizeof(action));
    action.sa_handler = stop;
    if (sigemptyset(&action.sa_mask) != 0 || sigaction(SIGINT, &action, NULL) != 0 ||
        sigaction(SIGTERM, &action, NULL) != 0) { (void)say(stderr, "Cannot install cancellation handler.\n"); return 0; }
    action.sa_handler = SIG_IGN;
    if (sigaction(SIGPIPE, &action, NULL) != 0) { (void)say(stderr, "Cannot handle closed output pipes.\n"); return 0; }
    return 1;
}

#ifdef MU_WITH_AUTH
static mu_auth_result_t auth_say(FILE *stream, const char *text)
{
    switch (say(stream, text)) {
    case MU_POSIX_OK: return MU_AUTH_OK;
    case MU_POSIX_TIMEOUT: return MU_AUTH_TIMEOUT;
    default: return MU_AUTH_IO;
    }
}
static int auth_command(int argc, char **argv)
{
    const char *operation, *override, *home;
    char path[4096];
    int length, login, result = 1;
    mu_auth_method_t method = MU_AUTH_BROWSER;
    mu_auth_store_t store = { -1, -1 };
    mu_auth_posix_t platform = { &stop_requested, stdin, stderr, 0 };
    mu_auth_io_t io = mu_auth_posix_io(&platform);
    mu_auth_credential_t *credential;
    mu_auth_result_t rc, closed;
    if (argc < 3 || strcmp(argv[1], "auth") != 0) { usage(); return 2; }
    operation = argv[2];
    login = strcmp(operation, "login") == 0;
    if (login) {
        if (argc != 4 || (strcmp(argv[3], "browser") != 0 && strcmp(argv[3], "device") != 0)) { usage(); return 2; }
        method = strcmp(argv[3], "device") == 0 ? MU_AUTH_DEVICE : MU_AUTH_BROWSER;
    } else if (argc != 3 || (strcmp(operation, "status") != 0 && strcmp(operation, "refresh") != 0 &&
                            strcmp(operation, "logout") != 0)) { usage(); return 2; }
    override = getenv("MU_AUTH_DIR");
    home = getenv("HOME");
    if (override != NULL && *override != 0) length = snprintf(path, sizeof(path), "%s", override);
    else if (home != NULL && *home != 0) length = snprintf(path, sizeof(path), "%s/.mu", home);
    else { (void)say(stderr, "HOME or an absolute MU_AUTH_DIR is required.\n"); return 2; }
    if (length < 0 || (size_t)length >= sizeof(path)) { (void)say(stderr, "Authentication path is too long.\n"); return 2; }
    credential = calloc(1, sizeof(*credential));
    if (credential == NULL) return 1;
    rc = mu_auth_store_open(path, login, &store);
    if (rc == MU_AUTH_NOT_FOUND && strcmp(operation, "logout") == 0) rc = MU_AUTH_OK;
    else if (rc == MU_AUTH_OK) {
        if (strcmp(operation, "logout") == 0) rc = mu_auth_store_logout(&store);
        else {
            rc = mu_auth_store_load(&store, credential);
            if (login && (rc == MU_AUTH_OK || rc == MU_AUTH_NOT_FOUND)) {
                rc = mu_auth_login(&io, method, credential);
                if (rc == MU_AUTH_OK && stop_requested) rc = MU_AUTH_CANCELLED;
                if (rc == MU_AUTH_OK) rc = mu_auth_store_save(&store, credential);
            } else if (rc == MU_AUTH_OK && strcmp(operation, "refresh") == 0) {
                rc = mu_auth_refresh(&io, credential, credential);
                if (rc == MU_AUTH_OK && stop_requested) rc = MU_AUTH_CANCELLED;
                if (rc == MU_AUTH_OK) rc = mu_auth_store_save(&store, credential);
            } else if (rc == MU_AUTH_OK) {
                uint64_t now = io.unix_seconds(io.context);
                if (now == UINT64_MAX) rc = MU_AUTH_IO;
                else rc = auth_say(stdout, credential->expires_at <= now ?
                    "Codex login stored (expired; refresh required). Model permissions and quota not checked.\n" :
                    "Codex login stored (not locally expired). Model permissions and quota not checked.\n");
            }
        }
        closed = mu_auth_store_close(&store);
        if (rc == MU_AUTH_OK) rc = closed;
    }
    if (rc == MU_AUTH_OK) {
        if (login || strcmp(operation, "refresh") == 0)
            rc = auth_say(stderr, "Credential saved in mu's private store. No model request was sent.\n");
        else if (strcmp(operation, "logout") == 0)
            rc = auth_say(stderr, "No local mu credential remains; the provider grant was not revoked.\n");
        result = rc == MU_AUTH_OK ? 0 : 1;
    } else {
        char message[256];
        (void)snprintf(message, sizeof(message), "%s.\n", mu_auth_message(rc));
        (void)say(stderr, message);
        if (rc == MU_AUTH_HTTP && platform.http_status != 0) {
            (void)snprintf(message, sizeof(message), "HTTP status: %ld (response body suppressed).\n", platform.http_status);
            (void)say(stderr, message);
        }
        if (strcmp(operation, "refresh") == 0)
            (void)say(stderr, "The server may already have rotated the token. No automatic retry; log in again if needed.\n");
        if (rc == MU_AUTH_CANCELLED) result = 130;
    }
    OPENSSL_cleanse(credential, sizeof(*credential));
    free(credential);
    return result;
}
#endif

int main(int argc, char **argv)
{
    int result;
    if (argc == 2 && strcmp(argv[1], "--help") == 0) return usage() == MU_POSIX_OK ? 0 : 1;
    if (!initialize_runtime()) return 1;
#ifdef MU_WITH_STORE
    if (argc > 1 && strcmp(argv[1], "memory") == 0) {
        result = mu_memory_command(argc - 2, argv + 2, &stop_requested);
        if (result == 2) (void)usage();
        if (result == 1) (void)say(stderr, "Memory operation failed. Check path, permissions, lock, version and IDs; discard partial output.\n");
        return result;
    }
#endif
#if defined(MU_WITH_RUN) || defined(MU_WITH_AUTH)
    if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) { (void)say(stderr, "Cannot initialize HTTPS.\n"); return 1; }
#endif
#ifdef MU_WITH_RUN
    if (argc > 1 && strcmp(argv[1], "run") == 0)
        result = mu_run_command(argc - 2, argv + 2, &stop_requested);
    else
#endif
#ifdef MU_WITH_AUTH
    if (argc > 1 && strcmp(argv[1], "auth") == 0)
        result = auth_command(argc, argv);
    else
#endif
    { (void)usage(); result = 2; }
#if defined(MU_WITH_RUN) || defined(MU_WITH_AUTH)
    curl_global_cleanup();
#endif
    return result;
}
