# Coding environment E1/E2 acceptance

One batch, not a comparison of models or a replacement for deterministic tests. Runtime: `ee1ac64669202796885f80ff674f4d575d0b65b2` (parent `0384976`) plus the malformed MCP configuration cleanup found by LeakSanitizer in preflight. The batch records the exact commit tested. The Linux settings fixture wraps both `read` and glibc's fortified `__read_chk`. The experimental workflow and transport live only on the acceptance refs. It does not install a provider or change the CLI. Linux first builds and tests the normal binaries with all providers, TUI and Store in Release and sanitizer configurations.

The probe links a local `mu_deepseek_post` into a separate executable. The application, PTY, protocol serialization and parsing, context selection, user approval prompts, Host, jobs, tools and SQLite journals use their normal implementations. Only the parent makes an HTTPS request, directly to `api.deepseek.com/chat/completions`, forwarding the original bytes and returning the unmodified 200 body. Thus this exercise does **not** test the normal libcurl transport, cancellation during HTTP or credentials in the app. The child is exec'd with the PTY fixture's clean environment and a placeholder key. No unrestricted model command is approved. A private socket in a temporary HOME is not a security sandbox.

## Fixed acceptance criteria

Each case uses a fresh synthetic workspace, random values, separate HOME, no project or user settings and no saved credentials. The offline control reads actual observations, including projected ones. Paid responses are not repaired, retried or replaced with scripted decisions. A protocol finish alone never passes a case.

| Case | Requests at most | Independent checks |
| --- | ---: | --- |
| read | 3 | Only read_file initially. Read the generated invoice; compare ticket and arithmetic with the independent calculation; no file changes. |
| deny | 3 | Request one command. Decline it via the PTY. Check the denial, absence of execution attempt, unchanged tree and exact answer. |
| issue | 3 | Identical first request bytes and inputs as deny. Approve only `sh issue.sh` in `.` once after comparing the script bytes. Check attempt, exit, stdout, computed answer and exact new file. No file-edit declarations. |
| repair | 8 | Read generated instructions and original configuration; apply an approved edit only to rates.conf; run `sh check.sh` in `.` after editing. Check exit and PASS, plus independently compare all final bytes, including untouched lines and the operator note. |
| session | 7 shared | Read a random code. Remove its file. Start real sleep and MCP children as the operator with separate confirmations. Read a second code and combine both across turns. Check declarations before/after discovery, actual children, job handle, usage and durable history. Make the next turn fail during rule loading. Require both children reaped before inspection, live=0, two saved turns, no new dispatch, one service launch, no MCP calls, and rejection of the old handle after /new. |

CLI approvals are matched to journaled operations by request, model request, action, name and arguments. The judge also checks physical turn identity, published observations, actual effect attempts and task request counters. Only authorized fixed scripts run; no command inferred from a model's prose is executed. The TUI child processes are user operations, not model-initiated calls.

## Reproduce without a key

From the repository root with the normal TUI/Store dependencies and `pgrep`:

```sh
cmake -S benchmarks/env-accept -B probe -DCMAKE_BUILD_TYPE=Release
cmake --build probe --target mu --parallel 3
python3 -I -B benchmarks/env-accept/gates.py probe/runtime/mu
python3 -I -B benchmarks/env-accept/verify.py probe/runtime/mu offline offline.jsonl
```

The output file must be new. The negative controls replace the send function locally, and check request and cost cutoffs, usage validity, duplicate keys, script integrity, authorization and the independent judge. The offline run makes no HTTP requests; its mock usage is for accounting tests only.

The [workflow](../../.github/workflows/coding-env-e12.yml) limits the paid step to first creation of a separate named ref by the authorized actor, after an exact-SHA preflight. Limit: 24 dispatches total, `deepseek-flash`, effort `low`, 2048 output tokens each. Before each send, stop if estimated cumulative cost has reached CNY 1; the last response can exceed that threshold. Estimates use CNY 0.04/2/8 per million cache hit/miss/output tokens, not an invoice. `units` is cumulative, 100,000,000 units per CNY. Unconfirmed spending stops the batch. Only redacted JSON lines and offline CTest reports are published, not prompts, model text, reasoning, credentials, PTY transcripts or databases. An attempt without corresponding usage is not free and must not be silently repeated.
