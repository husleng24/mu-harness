#define _POSIX_C_SOURCE 200809L
#include "shared/posix_output.h"
#ifdef MU_UPDATE_TARGET
#include "update/update.h"
#define MU_BUILD_ORIGIN "official, " MU_UPDATE_TARGET
#else
#define MU_BUILD_ORIGIN "source"
#endif
#ifdef MU_WITH_AUTH
#include "models/codex/auth_posix.h"
#include "auth_store.h"
#endif
#ifdef MU_WITH_RUN
#include "provider.h"
#include "run.h"
#ifdef MU_WITH_RESTRICTED
#include "runtime/command.h"
#endif
#endif
#ifdef MU_WITH_TUI
#include "tui/tui.h"
#endif
#ifdef MU_WITH_STORE
#include "store_cli.h"
#endif
#ifdef MU_WITH_HTTPS
#include <curl/curl.h>
#include <openssl/crypto.h>
#endif
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#if defined(__APPLE__) && defined(MU_WITH_AUTH) && defined(MU_WITH_TUI)
#include <termios.h>
#include <unistd.h>
#endif

/* Only the reference executable owns process-wide signal handling. */
static volatile sig_atomic_t stop_requested;
#if defined(MU_WITH_AUTH) && defined(MU_WITH_TUI)
static volatile sig_atomic_t process_stop;
#endif

static void stop(int number)
{
    (void)number;
#if defined(MU_WITH_AUTH) && defined(MU_WITH_TUI)
    process_stop = 1;
#endif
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
    static const char guide[] = "Usage:\n"
               "  mu --version\n"
               "  mu update [--check]\n"
#ifdef MU_UPDATE_TARGET
               "Managed installations check GitHub on interactive startup. Set MU_NO_UPDATE_CHECK=1 to disable.\n"
#else
               "This source build must be rebuilt and installed manually. No update checks are sent.\n"
#endif
#ifdef MU_WITH_RUN
               "  mu run [--provider NAME] --model ID --workspace /directory --allow-read\n"
               MU_RUN_OPTIONS
#ifdef MU_WITH_RESTRICTED
#ifdef MU_WITH_ISOLATED
               "  mu run --runtime isolated [--deployment /trusted/dir] [--workspace .] [--path PATH] [--add PATH]\n"
               "    [--budget-cny AMOUNT] [--max-tokens N|auto] [--work-seconds N] [--requests N] [--steps N]\n"
               "    [--verify SCRIPT] [--output PATCH] [--preview-inputs] -- TASK\n"
               "    --preview-inputs lists local inputs without an API key or guest launch.\n"
               "    --max-tokens auto requires --budget-cny and adjusts output to the remaining balance.\n"
               "    DeepSeek Flash / high in a disposable Linux workspace. See docs/isolated.md.\n"
#endif
               "  mu run --runtime restricted --deployment /trusted/dir --manifest /inputs.json [--full-build]\n"
               "    --provider stdio --model ID --workspace /directory --allow-read --requests N [options] -- TASK\n"
#ifdef MU_WITH_TUI
               "  mu tui --runtime restricted (same options, optional -- TASK to prefill the editor)\n"
#endif
               "    Operator-installed Linux guest required. Never retries locally. See docs/restricted.md.\n"
#endif
               "  mu tree DIR --workspace /directory --allow-read --allow-exec [--allow-write (apply ID PATH | remove ID)]\n"
#ifdef MU_WITH_STORE
               "  mu report DIR --workspace /directory --allow-read [PATH]\n"
#endif
               "Effort if compiled: Codex (listed models) low|medium|high|xhigh|max (not max on gpt-5.5); DeepSeek none|low|high|max.\n"
               "Write/exec flags enable per-action terminal confirmation, never automatic approval. Noninteractive actions are denied.\n"
               "--allow-read includes loading/sending workspace-root AGENTS.md at task start and directory AGENTS.md on read_file (16384 bytes total per read).\n"
               "--allow-search permits listing paths, scanning file contents and sending matches. Requires --allow-read.\n"
               "--activity lists operation IDs, observed change paths and command exits on stderr after the task.\n"
               "Omitted --provider selects codex; unavailable providers fail without fallback.\n"
               "Ordinary runs require --requests, shared by main/summary tasks. No retries. Memory is volatile by default.\n"
               MU_RUN_HELP
#endif
               "";
    /* Keep each concatenated literal within C99's 4095-byte guarantee
     * even when every optional command is enabled. */
    static const char local[] =
#ifdef MU_WITH_RUN
#ifdef MU_WITH_STORE
               "--store saves public task/tool text; --handoff sends selected history to the configured model in a new run.\n"
               "--recall sends one matching note to a read-only, non-persistent task; no fallback on a miss.\n"
#endif
               "API keys if compiled: MU_KIMI_API_KEY, MU_GLM_API_KEY, MU_DEEPSEEK_API_KEY, MU_DOUBAO_API_KEY, MU_GEMINI_API_KEY.\n"
#endif
#ifdef MU_WITH_STORE
               "  mu memory inspect|export DIR\n  mu memory artifact DIR RUN RECORD\n"
               "  mu memory review DIR RUN REQUEST --reconciled\n  mu memory resources DIR LATEST_RUN --reconciled\n"
               "  mu memory delete DIR LATEST_RUN --confirm\n"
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
#ifdef MU_WITH_TUI
               "  mu [tui] [--demo] [-C DIRECTORY | --workspace DIRECTORY] [--provider NAME] [--model ID]\n"
#ifdef MU_WITH_STORE
               "           [-c | --continue | --resume [ID]] [--save-snapshots]\n"
#endif
               "           [--allow-read] [--allow-search] [--allow-write] [--allow-exec [--jobs] [--mcp JSON]] [--agents [--parallel 2] [--worktrees DIR [--include PATH]]] [--command-timeout-ms N]\n"
               "           [--skills] [--skills-dir /personal/directory]\n"
               "           [--requests N] [--steps N] [--max-tokens N] [--reasoning-effort LEVEL] [-- DRAFT]\n"
               "With a foreground TTY, mu opens the workbench in the current directory. Non-TTY never implies model execution.\n"
#ifdef MU_WITH_STORE
               "Use /sessions to opt in. -c previews the latest session locally. --resume selects one.\n"
#endif
               "Use /model, /thinking, /permissions, /login, /status and /settings save for setup. No task is submitted on startup.\n"
               "TUI defaults: read/send on for submitted tasks (including root and nested AGENTS.md); writes and commands ask every time.\n"
               "Use /permissions to review access, /permissions none to disable it.\n"
               "User defaults: $MU_CONFIG_DIR/settings.json, otherwise $HOME/.mu/settings.json. No project settings or saved grants.\n"
               "Completed runs accept follow-ups; /new clears session. --demo is offline and must be the first TUI option.\n"
#elif !defined(MU_WITH_RUN) && !defined(MU_WITH_STORE)
               "This build implements authentication only, not model execution.\n"
#endif
#ifndef MU_WITH_RUN
               "Compiled model providers: none\n";
    char text[sizeof(guide) + sizeof(local)];
    memcpy(text, guide, sizeof(guide)-1);
    memcpy(text + sizeof(guide)-1, local, sizeof(local));
    return say(stderr, text);
#else
               "Compiled model providers:";
    /* Use the same registry as the picker. Bound the whole diagnostic by
     * one write deadline, regardless of how many providers are enabled. */
    char text[sizeof(guide) + sizeof(local) + 128u];
    size_t count, i, used = sizeof(guide) - 1;
    const mu_provider_choice_t *providers = mu_provider_choices(&count);
    memcpy(text, guide, used);
    memcpy(text + used, local, sizeof(local)-1);
    used += sizeof(local)-1;
    for (i = 0; i < count; ++i) {
        int n = snprintf(text + used, sizeof(text) - used, " %s", providers[i].name);
        if (n < 0 || (size_t)n >= sizeof(text) - used) return MU_POSIX_IO;
        used += (size_t)n;
    }
    if (sizeof(text) - used < 2) return MU_POSIX_IO;
    strcpy(text + used, "\n");
    return say(stderr, text);
#endif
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
/* Both entry points keep the lock from validation through replacement. Only
 * the selected platform sees prompt I/O; callers only receive safe diagnostics. */
static mu_auth_result_t auth_operation(const char *operation, mu_auth_method_t method,
                                      mu_auth_posix_t *platform, const char **usage_error)
{
    const char *override = getenv("MU_AUTH_DIR"), *home = getenv("HOME");
    char path[4096];
    int length, login = strcmp(operation, "login") == 0;
    mu_auth_store_t store = { -1, -1 };
    mu_auth_io_t io = mu_auth_posix_io(platform);
    mu_auth_credential_t *credential;
    mu_auth_result_t rc, closed;
    *usage_error = NULL;
    if (*platform->cancel) return MU_AUTH_CANCELLED;
    if (override != NULL && *override != 0) length = snprintf(path, sizeof(path), "%s", override);
    else if (home != NULL && *home != 0) length = snprintf(path, sizeof(path), "%s/.mu", home);
    else { *usage_error = "HOME or an absolute MU_AUTH_DIR is required."; return MU_AUTH_INVALID; }
    if (length < 0 || (size_t)length >= sizeof(path)) { *usage_error = "Authentication path is too long."; return MU_AUTH_INVALID; }
    credential = calloc(1, sizeof(*credential));
    if (credential == NULL) return MU_AUTH_MEMORY;
    rc = mu_auth_store_open(path, login, &store);
    if (rc == MU_AUTH_NOT_FOUND && strcmp(operation, "logout") == 0) rc = MU_AUTH_OK;
    else if (rc == MU_AUTH_OK) {
        if (strcmp(operation, "logout") == 0) rc = mu_auth_store_logout(&store);
        else {
            rc = mu_auth_store_load(&store, credential);
            if ((login && (rc == MU_AUTH_OK || rc == MU_AUTH_NOT_FOUND)) ||
                (rc == MU_AUTH_OK && strcmp(operation, "refresh") == 0)) {
                rc = login ? mu_auth_login(&io, method, credential) : mu_auth_refresh(&io, credential, credential);
                if (rc == MU_AUTH_OK && *platform->cancel) rc = MU_AUTH_CANCELLED;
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
    OPENSSL_cleanse(credential, sizeof(*credential));
    free(credential);
    return rc;
}
#ifdef MU_WITH_TUI
#ifdef __APPLE__
/* Darwin can report identical siginfo for tty VINTR and kill(SIGINT). Route
 * Ctrl-C through a separate line-discipline slot during sign-in only. The
 * handler must be active before the slot is enabled and until it is reset. */
static void interrupt(int number)
{
    (void)number;
    stop_requested = 1;
}
#else
/* Linux generates SI_KERNEL for the line discipline's VINTR. An explicit
 * kill(SIGINT) is still a process stop, never cleared by a login cancellation. */
static void interrupt(int number, siginfo_t *info, void *context)
{
    (void)context;
    if (info->si_code == SI_KERNEL) stop_requested = 1;
    else stop(number);
}
#endif
static const char *tui_login(mu_auth_method_t method)
{
    mu_auth_posix_t platform = { .cancel = &stop_requested, .input = stdin, .output = stdout, .fullscreen = 1 };
    const char *error;
    mu_auth_result_t rc;
#ifdef __APPLE__
    struct termios prompt, line;
    struct sigaction action = {0}, previous;
    sigset_t blocked;
    action.sa_handler = interrupt;
    if (tcgetattr(STDIN_FILENO, &prompt) || sigprocmask(SIG_BLOCK, NULL, &blocked) ||
        sigismember(&blocked, SIGQUIT) || sigemptyset(&action.sa_mask) || sigaction(SIGQUIT, &action, &previous))
        return "Cannot prepare sign-in interrupt";
    line = prompt;
    line.c_cc[VINTR] = _POSIX_VDISABLE;
    line.c_cc[VQUIT] = 3;
    if (tcsetattr(STDIN_FILENO, TCSANOW, &line) == 0)
        rc = auth_operation("login", method, &platform, &error);
    else { error = "Cannot prepare sign-in interrupt"; rc = MU_AUTH_IO; }
    if (tcsetattr(STDIN_FILENO, TCSANOW, &prompt) || sigaction(SIGQUIT, &previous, NULL)) {
        stop(SIGQUIT);
        return "Cannot restore sign-in interrupt";
    }
#else
    rc = auth_operation("login", method, &platform, &error);
#endif
    /* Only this foreground thread is live. Consume keyboard cancellation after
     * the operation, then recheck the sticky flag so a racing stop cannot be lost. */
    stop_requested = 0;
    if (process_stop) stop_requested = 1;
    if (error != NULL) return error;
    return rc == MU_AUTH_OK ? NULL : mu_auth_message(rc);
}
#endif
static int auth_command(int argc, char **argv)
{
    const char *operation, *error;
    int login, result = 1;
    mu_auth_method_t method = MU_AUTH_BROWSER;
    mu_auth_posix_t platform = { .cancel = &stop_requested, .input = stdin, .output = stderr };
    mu_auth_result_t rc;
    if (argc < 3 || strcmp(argv[1], "auth") != 0) { usage(); return 2; }
    operation = argv[2];
    login = strcmp(operation, "login") == 0;
    if (login) {
        if (argc != 4 || (strcmp(argv[3], "browser") != 0 && strcmp(argv[3], "device") != 0)) { usage(); return 2; }
        method = strcmp(argv[3], "device") == 0 ? MU_AUTH_DEVICE : MU_AUTH_BROWSER;
    } else if (argc != 3 || (strcmp(operation, "status") != 0 && strcmp(operation, "refresh") != 0 &&
                            strcmp(operation, "logout") != 0)) { usage(); return 2; }
    rc = auth_operation(operation, method, &platform, &error);
    if (error != NULL) { (void)say(stderr, error); (void)say(stderr, "\n"); return 2; }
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
    return result;
}
#endif

#ifdef MU_WITH_TUI
static int workbench(int argc, char **argv)
{
    struct sigaction action;
    mu_tui_login_fn login = NULL;
#ifdef MU_UPDATE_TARGET
    mu_tui_updates_t updates = { .poll = mu_update_tick };
#else
    mu_tui_updates_t updates = { .status = "Updates   mu " MU_VERSION " (source)   Rebuild manually" };
#endif
    memset(&action, 0, sizeof(action)); action.sa_handler = stop;
    /* A job-control stop must not strand the terminal in raw mode. */
    if (sigemptyset(&action.sa_mask) != 0 || sigaction(SIGTSTP, &action, NULL) != 0 ||
        sigaction(SIGHUP, &action, NULL) != 0) {
        (void)say(stderr, "Cannot install TUI job-control handler.\n"); return 1;
    }
#ifdef MU_WITH_AUTH
    login = tui_login;
#ifndef __APPLE__
    action.sa_sigaction = interrupt; action.sa_flags = SA_SIGINFO;
    if (sigaction(SIGINT, &action, NULL) != 0) {
        (void)say(stderr, "Cannot install TUI interrupt handler.\n"); return 1;
    }
#endif
#endif
    return mu_tui_command(argc, argv, &stop_requested, login, &updates);
}
#endif

int main(int argc, char **argv)
{
    int result;
    /* Help uses the same nonblocking writer and must restore shared flags
     * even when a pipe reader has already gone away. */
    if (!initialize_runtime()) return 1;
#ifdef MU_WITH_RESTRICTED
    if (argc >= 3 && (!strcmp(argv[1], "run")
#ifdef MU_WITH_TUI
        || !strcmp(argv[1], "tui")
#endif
        ) && !strcmp(argv[2], "--runtime")) {
        if (argc < 4) return 2;
#ifdef MU_WITH_ISOLATED
        if (!strcmp(argv[3], "isolated") && !strcmp(argv[1], "run"))
            return mu_isolated_command(argc - 4, argv + 4, &stop_requested);
#endif
        if (!strcmp(argv[3], "restricted"))
            return mu_repository_command(argc - 4, argv + 4, !strcmp(argv[1], "tui"), &stop_requested);
        if (strcmp(argv[3], "local")) return 2;
        memmove(argv + 2, argv + 4, (size_t)(argc - 3) * sizeof(*argv));
        argc -= 2;
        if (say(stderr, "runtime=local\n") != MU_POSIX_OK) return 1;
    }
#endif
    if (argc == 2 && strcmp(argv[1], "--version") == 0)
        return say(stdout, "mu " MU_VERSION " (" MU_BUILD_ORIGIN ")\n") == MU_POSIX_OK ? 0 : 1;
    if (argc >= 2 && !strcmp(argv[1], "update")) {
        if (argc > 3 || (argc == 3 && strcmp(argv[2], "--check"))) {
            (void)usage(); return 2;
        }
#ifndef MU_UPDATE_TARGET
        (void)say(stderr, "This is a source build. Rebuild with your original CMake options and install prefix.\n");
        return 1;
#else
        /* Cancellation must still release a staged file on hangup or job
         * control. Report file size limits via write() and normal cleanup. */
        struct sigaction action = {0};
        action.sa_handler = stop;
        if (sigemptyset(&action.sa_mask) || sigaction(SIGHUP, &action, NULL) || sigaction(SIGTSTP, &action, NULL))
            return 1;
        action.sa_handler = SIG_IGN;
        if (sigaction(SIGXFSZ, &action, NULL)) return 1;
#endif
    }
    if (argc == 2 && strcmp(argv[1], "--help") == 0) return usage() == MU_POSIX_OK ? 0 : 1;
#ifdef MU_WITH_TUI
    if (argc == 3 && strcmp(argv[1], "tui") == 0 && strcmp(argv[2], "--help") == 0)
        return usage() == MU_POSIX_OK ? 0 : 1;
#endif
#ifdef MU_WITH_STORE
#ifdef MU_WITH_RUN
    if (argc > 1 && !strcmp(argv[1], "report")) {
        result = mu_report_command(argc - 2, argv + 2);
        if (result == 2) (void)usage();
        if (result == 1) (void)say(stderr, "Cannot inspect task. Check the journal, workspace and selection.\n");
        return result;
    }
#endif
    if (argc > 1 && strcmp(argv[1], "memory") == 0) {
        result = mu_memory_command(argc - 2, argv + 2, &stop_requested);
        if (result == 2) (void)usage();
        if (result == 1) (void)say(stderr, "Memory operation failed. Check path, permissions, lock, version and IDs; discard partial output.\n");
        return result;
    }
#endif
#ifdef MU_WITH_HTTPS
    if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK) { (void)say(stderr, "Cannot initialize HTTPS.\n"); return 1; }
#endif
#ifdef MU_UPDATE_TARGET
    if (argc >= 2 && !strcmp(argv[1], "update"))
        result = mu_update_command(argc == 3, &stop_requested);
    else
#endif
#ifdef MU_WITH_RUN
    if (argc > 1 && !strcmp(argv[1],"tree")) {
        result = mu_tree_command(argc-2,argv+2,&stop_requested);
        if (result == 2) (void)usage();
    } else if (argc > 1 && strcmp(argv[1], "run") == 0)
        result = mu_run_command(argc - 2, argv + 2, &stop_requested);
    else
#endif
#ifdef MU_WITH_TUI
    if (argc == 1 || strcmp(argv[1], "tui") == 0 || argv[1][0] == '-') {
        int first = argc > 1 && strcmp(argv[1], "tui") == 0 ? 2 : 1;
        result = workbench(argc - first, argv + first);
    }
    else
#endif
#ifdef MU_WITH_AUTH
    if (argc > 1 && strcmp(argv[1], "auth") == 0)
        result = auth_command(argc, argv);
    else
#endif
    { (void)usage(); result = 2; }
#ifdef MU_WITH_HTTPS
    curl_global_cleanup();
#endif
    return result;
}
