# mu-harness architecture

> **Design the environment, not the workflow. Provide primitives, not prescriptions.**

This document defines the responsibilities and guarantees that span modules. See the [public headers](../include/) for exact C calling contracts, [extension boundaries](#9-extension-boundaries) for the specifications of individual capabilities, the [Environment First plan](environment-completion.md) for current acceptance, and the [historical plan](implementation-plan.md) for earlier milestones and limitations.

[Long-term goal](#long-term-goal) · [Principles](#2-architectural-principles) · [Concepts](#3-core-concepts) · [Dependencies](#4-architecture-and-dependencies) · [Execution](#5-execution-model) · [Commit protocol](#62-commit-protocol) · [Failures](#72-error-categories) · [Security](#8-execution-environment-and-security) · [Review](#10-architecture-decision-criteria)

<a name="1-定位与设计哲学"></a>

## 1. Purpose and design philosophy

**mu-harness (μ) is a minimal agent harness in C.** It gives an agent an environment in which to devise, execute, and verify a solution within explicit permissions and budgets. The application defines the user's goal, acceptance criteria, and mandatory constraints. The agent chooses how to proceed from the evidence it receives.

The kernel advances state. The host performs the work. A user may require a plan, a particular test, or approval before a change. The application enforces those requirements without turning one project's workflow into the generic execution algorithm.

The coding CLI is a reference application, not the definition of an agent. OpenAI is the first live integration, not an architectural dependency. The same kernel can serve an editor, server, or embedded application. The kernel requires a compatible C compiler, sufficient storage, and standard memory operations or verified equivalents. A complete application also needs a host that supplies its external capabilities.

Use `mu-harness` for the project, `mu` for the CLI, and `mukernel` for the microkernel module. Use ASCII in identifiers and paths, `mu_` for the public C API, `MU_` for project constants, macros, environment variables, and build options, and `μ` for the logo. Preserve third-party names. The public API does not imply a stable ABI.

### Long-term goal

> **Give the agent the freedom to reason, the means to experiment, and the evidence to correct itself.**

An agent should be able to question its initial explanation while staying faithful to the user's goal and constraints. When several explanations fit the facts, μ should let the agent choose a check that can distinguish them, run it within the granted permissions and budget, and trace the result back to the inputs it tested.

For example, a failed test may point to a defect in the code or an outdated expectation in the test. Can the agent inspect the relevant contract, reproduce the behavior, and revise its diagnosis before changing either one?

<a name="11-核心原则"></a>

## 2. Architectural principles

These principles apply to the whole system, from context selection to execution and verification, not just to the tools advertised to a model.

1. **Environment first.** Reuse authorized programs, libraries, and services when they meet the contract. Adding a project utility should not require a new branch in the Host or a change to the model protocol.
2. **Primitives over enumeration.** Offer composable ways to execute, observe, and control work. Combine deterministic steps, but preserve decision points that require judgment, new authority, or confirmation of irreversible effects.
3. **Computation near data.** Filter, aggregate, and transform data where access is authorized. Return bounded evidence for the next decision rather than passing every intermediate value through the model.
4. **Evidence over output.** Tie observations to requests and inputs. Distinguish what ran, what changed, and whether the user's goal was met. Context, presentation, and recovery draw on the same facts within their respective permissions.
5. **Constrain the environment.** Authorization decides whether an operation may start. The execution environment must enforce any promised restrictions while it runs. State what cannot be enforced.
6. **Earn every tool.** Justify each new interface or mechanism by a missing guarantee or a measured improvement in completing the task. Neither a single shell nor a fixed catalog is a design goal.

### Five properties to check on a real task

| Property | Question for the design |
| --- | --- |
| **Programmability** | Can the agent combine capabilities and adapt to feedback? If it can create a temporary program, can it test and reuse it without implicitly gaining installation, persistence, or sharing rights? |
| **Observability** | Can a caller distinguish a proposal, denial, attempt, and confirmed result? Can it identify missing output and inspect retained evidence without repeating the work? |
| **Enforceable constraints** | Who enforces permissions and resource limits for composed operations, children, and delegates? Can the host refuse before execution if a required limit is unavailable? |
| **Verifiability** | Can someone independently check the outcome against the user's criteria for the actual inputs, distinguishing a current result from a historical pass or an unknown? |
| **Recoverability** | If execution stops before confirmation, who owns cleanup and reconciliation? Can the task resume with checked state, permissions, and budget, or stop explicitly without replaying effects? |

These properties are shared across layers. They do not require every tool to implement a runtime or every host to provide a shell, persistence, or a sandbox.

## 3. Core concepts

Use these questions to trace an interaction. The concepts do not require a separate module, type, or interface for each one.

| Concept | Question | Meaning in μ |
| --- | --- | --- |
| **Environment** | Where does the agent operate? | The resources, information, interfaces, and constraints that determine what the agent can see and do. |
| **Capability** | What does the environment support? | An ability such as reading a file or executing a program. Support does not grant permission to use it. |
| **Context** | What can inform the next decision? | The task and selected history, including observations. The policy need not see every record. |
| **Policy** | How is the next step chosen? | A rule, local program, language model, or test double that maps context to a decision. A model is not the whole agent. |
| **Decision** | What did the policy choose? | A proposal for one or more actions, a declaration of completion, a refusal, or a report of failure. |
| **Action** | What exactly was requested? | A specific request to use a capability. A proposal proves neither authorization nor execution. |
| **Observation** | What feedback did the request produce? | A bounded report tied to the action request. It can report a local rejection without execution or the result of an attempt. |
| **Evidence** | What supports or contradicts a claim? | Information traceable to its source and scope, such as a test log for a particular revision. An observation can include evidence or point to it. |
| **Runner** | What advances the loop? | The mechanism that uses an explicit state machine to coordinate decisions, actions, and feedback. It need not be a thread, service, or blocking loop. |

```text
Context → Policy → Decision ──┬── Finish
   ▲                          └── Action → Observation
   └────────────────────────────────────────────┘
```

A policy can finish without requesting any actions. Otherwise, committed observations, including failures and denials, can inform the next decision.

In a model protocol, a **tool** is an interface for requesting actions. A tool call conveys a proposal; a tool result conveys an observation. Tools and capabilities do not correspond one to one. For example, `read_file` and `bash` can both read a file, but `bash` can also modify it. Permission to read the file does not authorize a shell command.

Planning is a policy choice. Memory selects or preserves context. Skills organize capabilities. Applications compose workflows and multiple agents without introducing a planner, workflow language, or scheduler into the kernel.

A **Run** is one kernel instance from initialization through termination or abandonment. A **session** can retain committed history and a model instance across Runs. An application **task** can span Runs and instances while retaining its workspace, goal, and shared allowance. Keep these scopes distinct when correlating results or accounting for resources.

<a name="3-架构与依赖方向"></a>

## 4. Architecture and dependencies

An application composes the Host, adapters, and the authorized environment. It chooses concrete adapters and policies. The generic Host depends on the kernel API and adapter contracts. It takes requests from the kernel, invokes adapters, and feeds normalized events back. The kernel never calls the Host or an adapter.

<a name="11-目录结构与扩展归属"></a>

### 4.1 Module layout

```text
mu-harness/
├── include/       # Public C contracts
├── mukernel/      # Execution state machine
├── host/          # Generic Host and optional context coordinators
├── env/           # Local workspace, execution, evidence and OS constraints
├── adapters/      # Model, action, service and storage protocols
├── app/           # Coding application, process entry, CLI and TUI
├── examples/      # Integration examples
├── tests/         # Contract and integration tests
└── docs/          # Architecture and module specifications
```

Environment First is the default architecture across frontends. It grants no permissions and implies no sandbox. The CLI and TUI submit tasks to the coding application, which manages change tracking, jobs, and MCP in [`mu_task_resources_t`](../app/coding/task_resources.h). The application lends action adapters scoped access to these resources and to the local execution environment [`mu_env_t`](../env/env.h). It decides how to verify and deliver results.

The Host dispatches through adapter contracts without creating the local environment or knowing its operations. An action adapter translates between requests and environment operations. Local callers can use those operations without a model, kernel requests, adapter callbacks, or tool JSON. Only an authorized caller may supply the resources for an operation. Execution facts do not grant further access.

The application owns service lifetimes, project guidance, baseline selection, verification and delivery. Git and MCP use environment operations rather than model action messages to run programs. Local verification and delivery must not require an action adapter. For new work, derive application reports and wire observations from the same execution facts. Only the Host commits observations; a local receipt is not a second public history. Reading a historical wire record still requires its original decoder.

A directory is not a new abstraction or link dependency. Keep provider-specific code in model adapters, independent of tools. Share a protocol only where the semantics agree. Extract mechanisms into `adapters/shared/` only after real reuse; do not put endpoint selection, credential policy, or agent scheduling there. See [provider boundaries](providers.md) and [build and embedding](build.md) for concrete modules and targets.

<a name="4-mukernel-职责"></a>

### 4.2 Kernel and host

`mukernel` owns only control state, request correlation, the Run lifecycle, and essential capacity and step checks. Its transition is **current state + input event → next state + pending request**. It does not own task text, history, credentials, operating system permissions, or application success criteria.

Use a portable subset of C99 with no third-party kernel dependencies. The kernel performs no implicit heap allocation, external I/O, clock reads, thread creation, or model or action callbacks. It has no global mutable state. It must be possible to build and test it using only events and requests, without an operating system service, model, or network.

The Host owns dispatch order, normalized public records, authorization checks, and cleanup. It does not infer the next request from a status value, edit kernel storage, or parse provider messages. Applications supply configuration, storage, policies, and any longer-lived resource owners. The generic loop has no provider or tool-name branches.

### 4.3 Adapter contracts

| Adapter | Input → output | Private responsibility |
| --- | --- | --- |
| Model | Selected committed context, tool descriptions, and request → complete decision or explicit failure | Native messages, reasoning associations, signatures, call ID mappings, and the staged protocol projection |
| Action (`mu_tool_adapter_t`) | Validated, authorized action request → bounded execution result | Action validation, binding to scoped operations, and result encoding |
| Platform or transport | I/O request, limits, deadline, and cancellation query → data and explicit status | Platform calls, connections, and handles |

[Model and action adapters](../include/mu_adapter.h) use separate function tables and opaque state. Model calls follow `open → prepare → commit/discard → close`. The action adapter follows `open → validate → execute → close` with Host authorization and optional precondition checks before execution. The Host forms observations from execution results or local rejections. Opening an adapter grants no action permission. A model adapter can use a transport but cannot dispatch actions.

Fake and live providers use the same Host and tools. Replacing a provider changes wiring and adapters, not the kernel, generic loop, or tool implementation. This does not imply live provider switching, private history migration, or automatic failover.

## 5. Execution model

### 5.1 Events and requests

`mu_init` starts an instance waiting for input. `mu_feed` submits one event. `mu_next` retrieves one pending request or terminal notification. `mu_get_status` is read-only. The [kernel API](../include/mu.h) defines argument validation and exact result codes. The table uses event and request names without the `MU_` prefix.

| Phase | Operation | Result |
| --- | --- | --- |
| Initialized, not started | `USER_INPUT` | Start once. Queue `MODEL_REQUEST` or determine termination under the budget. |
| Initialized, not started | `CANCEL` | Return `MU_INVALID_STATE` without changing the instance. |
| External request pending | `mu_next` | Return the request once, charge one step, and wait for its matching result. |
| Waiting for a model | `MODEL_RESULT` | Accept a complete normalized decision. Queue the first action or determine termination. |
| Waiting for an action | `ACTION_RESULT` | Accept the matching status. Queue the next action or, after the batch, the next model request, subject to the budget. |
| Waiting for input or a result | `mu_next` | Return `MU_NO_REQUEST` without changing state. |
| Started, not yet terminal | `CANCEL` | Invalidate pending and in-flight requests and leave only `FINISH` with reason `CANCELLED`. |
| Terminal notification pending | `mu_next` | Return `FINISH` once. Its reason is already immutable. |
| Terminal notification pending or taken | Any event | Return `MU_INVALID_STATE` without changing the outcome. |
| Terminal notification taken | `mu_next` | Return `MU_INVALID_STATE`. |

`MU_WAITING` covers initial input and outstanding results. `MU_READY` means a request or notification is available. Taking `FINISH` leaves `MU_DONE` for `COMPLETED`, `REFUSED`, or `CANCELLED`, and `MU_ERROR` for `MODEL_FAILURE`, `BUDGET_EXHAUSTED`, `CAPACITY_EXHAUSTED`, or `RUNTIME_ERROR`. No terminal state emits more work.

### 5.2 Correlation and serial execution

One Run has at most one external request in flight. Each retrieved model or action request has an increasing, nonzero `size_t` ID that is never reused in the Run. Each result must match the outstanding request's kind and ID. Reject mismatched, duplicate, late, and out-of-phase results without advancing. `USER_INPUT`, `CANCEL`, and `FINISH` use ID zero. `FINISH` expects no reply and costs no step.

A model decision completes, refuses, reports failure, or proposes a nonempty batch of actions. Validate the entire response before dispatch. Partial tool arguments, streamed text, and empty or malformed decisions never start work. The kernel checks the action count before accessing the array, then validates the batch and accumulates name and argument bytes with overflow checks before copying it. Capacity and validation checks precede the next step check. An oversized batch terminates with `CAPACITY_EXHAUSTED` without issuing any of its actions.

Execute an admitted batch in order. Tool success, error, and denial can all advance to the next action. No fresh decision intervenes within a batch. An earlier action cannot retroactively supply the rationale for an already generated proposal. Check each action independently at execution time. The batch is not a transaction: stopping midway does not undo earlier effects.

An action ID is nonzero and unique **within its batch**. Identify a proposal by `(model_request_id, action.id)` and its observation by the action request ID plus the originating proposal. Across Runs, include `run_id` in both keys. The one-shot Host uses zero; session Runs start at one and increase. Provider-native call IDs stay private. Persistent stores must also distinguish sessions, turns, and auxiliary streams where IDs can repeat.

<a name="53-宿主最小调用样例"></a>

### 5.3 A complete feedback loop

The [minimal example](../examples/minimal.c) supplies storage, authorization, and Fake adapters to `mu_host_run`. The application does not coordinate private adapter steps. The [Host test](../tests/test_host.c) exercises the same path:

| Retrieved request | Work performed by the Host | Observable result |
| --- | --- | --- |
| `MODEL_REQUEST` 1 | Prepare a decision from the initial USER record. | A proposal to call `lookup`, not an execution. |
| `ACTION_REQUEST` 2 | Reserve result space, validate, authorize, and call the tool once. | An observation containing the actual fixture value `v`. |
| `MODEL_REQUEST` 3 | Prepare a decision using the committed observation. | The answer `v + 1` and a fixed `COMPLETED` outcome. |
| `FINISH` | Retrieve the outcome, clean up, and return the Host result. | A terminal reason and a separate cleanup result. |

Changing the fixture from 7 to 9 changes the answer from 8 to 10. This demonstrates feedback, not a hard-coded final answer. If reservation fails at request 2, the tool must not run. If the tool runs but its result is rejected, retain diagnostic evidence, stop, and never replay the call.

### 5.4 Pausing at a model boundary

The blocking and pausable drivers share one engine. `mu_host_start` and `mu_host_advance` let the application coordinate context outside callbacks. At a model boundary the Host has retrieved and charged the request, but has not yet called `prepare`. Advancing again continues that request once; it is not polling. Use `mu_host_set_context` for a proposed view, never edit returned records. Drive to `STOPPED` or explicitly abandon the Host with `mu_host_abort`. A pause is neither a new Run nor a persistent checkpoint.

## 6. Ownership and lifecycle

### 6.1 Storage and borrows

The caller supplies three disjoint storage regions to the [Host](../include/mu_host.h): a kernel byte arena, an aligned `mu_record_t` array, and a payload byte pool. The Host does not allocate heap storage for the execution loop. Adapters and applications own their resources separately. Serialize calls on one instance; independent instances can run concurrently. Callbacks are synchronous and must not reenter the same Host.

The kernel arena is a stationary `unsigned char` array, not an arbitrary object cast to an internal structure. Access representations through character operations and `memcpy`. Store bounded values and offsets, not pointers. This hides the layout without extra alignment requirements, at the cost of explicit copies and bounds checks. Never assume pointer width, padding, byte order, or a persistent in-memory layout.

- Compute capacity with `mu_storage_size`. Check arithmetic for overflow. Never bypass the budget with variable-length stack arrays. Initialization rejects short storage without creating partial state. Subsequent calls check that the fixed header fits before reading it, then check the total size and each region before access. The caller supplies real accessible lengths and must not move, edit, free, or reuse live storage.
- Use pointer-length spans, not implicit NUL termination. `mu_feed` copies retained control data. Action spans from `mu_next` expire at the next feed, retrieval, or initialization. Copy them before retaining them longer.
- Do not retain callback input borrows. The Host copies model output before commit or discard and tool output before the next tool callback or close. A longer-lived job owns the data it needs. Keep descriptors and borrowed configuration valid and immutable through successful close.
- Result views borrow caller storage. Release or copy them before reuse, the next admitted session Run, or session close, as applicable. Do not copy a live session or suspended Host.

<a name="32-上下文与私有状态的所有权"></a>

### 6.2 Commit protocol

A model boundary can optionally be measured before reservation. The Host supplies the exact pending request, selected records, generation and visible tools to [the model adapter](../include/mu_adapter.h). Measurement leaves the request pending. It consumes no dispatch, stages no native state, performs no external work and cannot authorize any action. The adapter distinguishes a measured window or byte excess from a failure to measure. The session policy may test several views. Only the selected view enters the following protocol.

The kernel owns control state, the Host owns committed public history, and the model adapter owns its native projection. None may independently rewrite another's facts. The following order is authoritative for task input and model and action results:

1. **Reservation.** Before `prepare`, reserve the declared worst-case decision and action records and bytes. Before validating or authorizing an action, reserve room for its bounded result, including a local rejection. If capacity is insufficient, stop before dispatch. Reservation changes no history.
2. **Staging.** Copy user input, a complete normalized decision and its proposals, or an observation into uncommitted space. The model adapter stages its own changes privately. An operation may already have affected the outside world; staging is not proof that its result was accepted.
3. **Acceptance.** Feed the corresponding `USER_INPUT`, `MODEL_RESULT`, or `ACTION_RESULT`. Only `MU_OK` advances the kernel. Acceptance may determine a terminal budget or capacity outcome. Unexpected rejection stops the Host; discard uncommitted model state and preserve available diagnostics.
4. **Commit.** After acceptance, commit any prepared model state, then publish the local record cursors. This bounded segment must not allocate, perform I/O, introduce fallible validation, take another request, or handle a new cancellation. A detected commit violation stops the Host without rolling back the advanced kernel or fabricating public history.

Discard must handle partial or failed preparation. It releases staged resources, not external effects. A valid failure decision or tool error uses the same acceptance and commit path as any other result.

### 6.3 Publication and cleanup

Local commit, durable publication, and delivery to an observer are distinct. With journaling enabled, `ATTEMPT` precedes external work and is not proof that it ran. `OBSERVED` records an associated staged result, not acceptance. Local validation and permission rejections do not create tool attempts.

After local commit, attempt `PUBLISHED` when journaling is enabled. Then offer the new committed batch to the optional synchronous observer, even if durable publication failed. Reclaim an eligible archived prefix only after both configured steps succeed. Either failure stops scheduling. Preserve the first error and the local commit; never retry delivery or claim an unretrieved `FINISH`. Observers do not receive private protocol state, pending diagnostics, or the final cleanup result.

An unsuccessful `open` releases partial resources. At the end of each owner's lifetime, discard outstanding preparation and close its resources. A failed `close` leaves a valid handle for explicit cleanup only. Return or retain that owner as specified by the API. Keep its configuration and backing storage alive until cleanup succeeds. Never resume work through a failed owner.

## 7. Resources, errors, and cancellation

### 7.1 Independent budgets

| Owner | Limit and accounting rule |
| --- | --- |
| Kernel | `max_steps` counts retrieved model and action requests. Cancelling an untaken request costs no step. If the next request would exceed the budget, issue only `FINISH` with `BUDGET_EXHAUSTED`. `max_actions` and `action_bytes` bound one batch. Zero is legal; no hidden defaults. |
| Host | Reserve record and payload capacity using the adapter's `max_actions`, `max_bytes`, and `max_output_bytes`. These bounds are independent of how many actions the kernel will admit. |
| Application | Set task-wide model allowances, context and storage limits, and any cost or time budgets. A dispatch, an HTTP attempt, and reported token usage are different facts. |
| Adapters and platform | Enforce declared input, output, time, and resource limits. Bound buffers and queues. Report partial coverage explicitly; never silently truncate arguments or discard required evidence. |

The optional `reserve_model` check runs after local capacity checks and before a model attempt. Refusal stops the Host with `MU_HOST_BUDGET`, not a model decision. Charge a dispatch at most once, even when it produces no HTTP request. Share the task allowance across participating Runs, auxiliary models, and delegates. Starting a fresh kernel does not replenish it.

<a name="72-错误分类"></a>

### 7.2 Error categories

| Category | Required behavior |
| --- | --- |
| API misuse | Reject an invalid call, wrong phase, or mismatched ID without modifying the kernel instance. A malformed batch or arithmetic overflow is not capacity exhaustion. |
| Representable external failure | Return a tool error or denial as an observation. A model or protocol failure becomes a failed decision and `MODEL_FAILURE`. Neither is automatically a Host failure. |
| Kernel termination | Deliver the immutable `FINISH` reason. Budget and capacity exhaustion are valid terminal outcomes. `RUNTIME_ERROR` is reserved for a kernel failure the kernel can still report safely. |
| Host failure | Stop scheduling on initialization, reservation, correlation, adapter contract, authorization channel, commit, journal, observer, or cleanup failure. Do not synthesize an action result, cancellation, or kernel finish to conceal it. |

Inspect the Host result separately from the API return. A kernel finish result requires retrieval of `FINISH` and successful required cleanup. A Host failure can coexist with an already retrieved terminal reason. Report both without overwriting the first failure stage, error, kernel code, request identity, or evidence of tool invocation.

The minimal failure report must fit even when history is full. `context` contains committed records; `pending` contains uncommitted diagnostics, never resumable history. If an executed tool cannot supply a valid bounded observation, set `observation_missing`. Neither a missing observation nor failure proves absence of effects. No automatic retry is part of the reference loop.

<a name="73-取消"></a>

### 7.3 Cancellation

The first accepted event to determine a terminal outcome wins. Determining the outcome and taking its notification are separate operations. Cancellation after a terminal decision is an expected rejection, not a Host failure. Take the original notification if it is still pending.

Signals notify the host; they do not manipulate kernel state. Cancellation is cooperative and sticky. The Host polls at safe boundaries, including after approval. Adapters cooperate to stop in-flight work, clean up, and report unresolved effects. Cancellation cannot preempt an arbitrary blocking system call. Never feed a late result for a cancelled request. Preserve available side-effect evidence as diagnostics only. Cancellation is not rollback.

When the Host itself cannot continue, abandon that instance and report failure. Do not drive it again or edit its arena to manufacture termination. Cleanup failures remain visible even after cancellation.

## 8. Execution environment and security

**Model output is an untrusted proposal.** An advertised capability, a valid schema, a plan, a previous approval, and an observation are not permission to execute. The host must enforce authority in code, not in prompts.

For each action, after reserving result space:

1. Resolve the name against the registered tool set and validate arguments without producing action effects. Unknown tools and invalid arguments do not execute.
2. Check any applicable preconditions using only already authorized inputs. Ask the configured authorization policy about this specific request. Without an authorizer, deny execution. Bind interactive replies to both the application Run and kernel request ID.
3. Recheck cancellation and applicable preconditions after approval. A changed target may invalidate the proposal. Denial is an observation; a broken approval channel is a Host failure. Approval does not guarantee execution.
4. Only then may the Host dispatch the tool once. Report known effects separately from attempted work, persistence, and cleanup. A failed write may already have replaced a file.

**Approval is not isolation.** An in-process tool has the process's privileges. A shell can access resources outside its initial working directory. A filtered environment, process group, Git worktree, or command allowlist is not a sandbox. Use a platform boundary that enforces the required file, network, identity, and resource restrictions, or decline work that depends on unavailable guarantees. Do not grant arbitrary execution to satisfy a read-only request.

For a [restricted repository](repository-runtime.md), separate the authorized input snapshot, writable candidate, task-local scratch, read-only toolchain, and any explicitly disclosed evidence ranges. Keep private verification criteria, original evidence, and publication targets outside candidate authority. Verify a fixed version and authorize the actual difference from the selected inputs, including any authorized uncommitted work. Exporting a patch does not apply it.

For an explicitly [deployed task](restricted.md), the frontend owns terminal decisions, the host model transport and creation of the final output. The disposable Linux supervisor owns physical provisioning and reclamation even if the frontend disappears. A dedicated unprivileged worker owns one Submission and the process-local leases. Only a fresh, correlated reply can advance a pending interaction. Reject a missing deployment, stale channel, lost confinement or unknown cleanup. Never retry by executing the project on the frontend. A build lease has separate opt-in resource limits and the same confinement checks as a small lease.

An [isolated Flash task](isolated.md) selects an autonomous profile before launch. One capture supplies the uploaded bytes, input report and editability. The report is bounded USER evidence. It cannot grant authority or pin a later capture. The controller enforces cost and development time across Runs. It reserves a turn's maximum charge before transmission and releases a hold only with unambiguous usage or proof that transmission never started. A transient snapshot constrains both measurement and encoding. The controller checks the actual outgoing request. Supervisor, command and transport deadlines apply independently.

Authorize and correlate each action within that lease. Bind changes sampled in a quiescent repository to the published attempt and revision. Only the execution environment can attest that a failed command left the lease reusable. Freeze the candidate and release development scratch before an independent check with fresh scratch. Failed cleanup or a mismatch during reconstruction prevents publication. A failed or omitted check must remain visible when separately approving an export.

**Verification is independent.** Separate the proposal, execution result, observed changes, and acceptance of the user's goal. A zero exit code or `COMPLETED` proves neither a particular change nor a passing check on current inputs. Bind evidence to the checked object, scope, inputs, and time or order required by the task. Distinguish a historical match from an actual retest after a change. Report unknown, stale, partial, or unchecked results explicitly.

**Candidate changes are not delivery authority.** When an application separates [staging and delivery](tools.md#受限候选区与交付), keep the target and independent acceptance inputs outside the candidate's write scope. Require separate authorization for the actual difference. Recheck the inputs and target, reject conflicts without overwriting user changes, and verify the delivered state. A failed final check does not undo publication.

<a name="9-扩展边界"></a>

## 9. Extension boundaries

Keep the following boundaries stable. Follow the linked specifications for current options, formats, limits, and platform behavior.

### 9.1 Models and transports

A service binds endpoint and identity. A protocol defines messages and completion semantics. A model and mode determine available parameters. Authentication, credentials, HTTP, TLS, and any bounded retry policy stay outside the kernel. Authentication is not an agent action or evidence of a working loop. See [providers](providers.md) and the [OpenAI reference application](openai-agent.md).

<a name="92-本地工具集合"></a>

### 9.2 Tool sets and discovery

Registration, visibility, and authorization are independent. The registry is immutable during a Run. The Host advertises a prefix: hidden entries never appear and summary-only entries appear only with a nonempty derived summary. Validate even unsolicited proposals against the full registry. A visible lookup tool does not make a reference valid.

Use existing programs for general computation. Keep dedicated operations where they provide distinct permissions, precise mutation preconditions, or verifiable receipts. A partial scan cannot establish absence outside its coverage. Inspect retained evidence rather than repeat an effect to recover output. See [local tool contracts](tools.md) and [coding tool trade-offs](coding-tools.md).

<a name="93-根工作区规则与初始上下文"></a>

### 9.3 Workspace rules and initial context

The coding application, not the kernel, generic Host, or model adapter, loads root `AGENTS.md` with read-and-send consent before inference. It preserves the original task as a string and supplies sourced rules or explicit absence in the USER envelope. An empty file differs from absence. Unsafe, invalid, unreadable, oversized, or incomplete snapshots fail explicitly. A snapshot is not a lock against external writers or directory replacement.

Path-specific observations can update or remove guidance. Nearer rules take precedence within project guidance. Preserve independently observed sources when replacing a file range. Recheck applicable rules before and after approval. For one-shot work, the proposing decision must have the [current rule text](environment-context.md) in its selected input. A read in the same batch cannot supply it retroactively. Rules never override trusted policy or the explicit task, expand permissions, or authorize access to secrets. See [initial input and limits](../app/coding/context.h), [CLI consent](cli.md), and [directory rules](task-usage.md).

<a name="94-交互入口与配置"></a>

### 9.4 Application entry points

The [text CLI](cli.md) and [workbench](workbench.md) share task setup and Host execution, not implicit permissions. Choose a [submission](../app/coding/submission.h) for one-shot work or a [conversation](../app/coding/conversation.h) for follow-ups. Neither requires a terminal. A submission binds one policy before dispatch and settles its checks and journal before offering delivery. A trusted deployment may bind a [repository manifest](repository-runtime.md) to the same submission. End task access before independently checking a frozen copy. Only a successful review transfers the repository for a separate publication decision. A conversation pins its workspace across Runs and retains only the services its scope permits. Keep settings, credentials, user consent, and per-action approval separate. Do not silently switch providers or turn an interactive failure into unattended execution. Authentication and [updates](update-design.md) are explicit application operations outside the agent loop.

Task checks execution modes. Submission combines them with the selected history. One context selection determines the one-shot policy, native effect handling and frontend mode label. A conversation rejects one-shot options before funding or binding a journal. The environment still verifies the actual workspace, lease and descriptors at admission.

For an interrupted model call, provider wiring correlates the committed diagnostic with that dispatch’s transport counters. Submission checks whether the recorded failure, journal and outstanding effects allow a manual review hint. The CLI suppresses the hint on cancellation or incomplete display. No hint authorizes a new dispatch.

<a name="95-有界会话与单-run-的分离"></a>

### 9.5 Sessions and steering

`mu_host_run` closes the one-shot model. `mu_host_session_run` starts a fresh kernel and tools per Run but retains the native model instance and append-only public history until session close. Only a retrieved `COMPLETED` with successful cleanup permits a follow-up. Other outcomes freeze the owner for cleanup. Do not reopen a model and call that native continuation.

An [isolated submission](isolated.md) owns its disposable lease across a settled Run boundary. A committed model failure ends that Run. With a separate user instruction authorized before launch, the application may prepare one fresh Run under the same journal lock, original scope, deadline and remaining request and step allowances. Only bounded public evidence and the existing filesystem carry over. Recheck current rules and authorize every action anew. A failure code is diagnostic only. Without a follow-up, a settled candidate may still enter independent review, keeping the interruption visible even when verification passes. Unresolved effects, cancellation or failed cleanup preclude either path.

A follow-up USER requires a higher `run_id` and no pending tool calls. Before the next decision in a Run, append exactly one correlated observation per proposal in the preceding batch. An opted-in session may accept at most one `STEERING` instruction per Run, after a complete committed batch and only for an actual next model request. Publish it separately before preparation. It adds no step, Run, or authorization. Local publication does not prove provider delivery. See the [session API](../include/mu_host.h) and [native projections](providers.md).

### 9.6 Frontends

The [TUI](tui.md) renders committed snapshots, not mutable Host storage. Keep drafts, recall, and queued work out of history until submission. A preview is not a commit. Generate trusted role markers from state, never from rendered text. Approval requires the actual proposal, not an abbreviated display. Explicit user shell reports and private attachments are user inputs, not model actions or grants. Private attachment bytes stay out of public records and journals. An adapter that cannot handle them must fail explicitly.

### 9.7 Jobs and external services

Long-lived work requires an explicit owner, bounded observation, cancellation, and cleanup. The coding application owns task resources independently of any one Run. A fresh adapter borrows the resources in scope; closing that adapter does not end the task. If a conversation cannot continue, stop its processes even when the next Run failed to start. Process startup is not readiness. Treat service startup, discovery, and each call as separate decisions. Saved state does not authorize reconnection or disclosure. See [processes, skills, and MCP](task-usage.md).

Keep retained originals outside the writable workspace. Identify the execution, stream, and byte range behind each [log page](tools.md#read_job). Distinguish capture gaps from eviction. Retaining evidence does not require granting control over background processes. A historical observation neither extends a handle’s life nor grants access to another page.

<a name="98-memory-扩展边界"></a>

### 9.8 Memory and persistence

The Store preserves published facts, [context policy](../include/mu_memory.h) selects evidence, the Host orders publication, and model adapters project native history. Summaries are derived, untrusted evidence. Each [evidence reference](../include/mu_decision.h) is scoped to a task, revision, and allowed records. A descriptor may retain superseded readings for historical lookup. The frozen Native view rejects descriptors requiring dynamic revocation. Each lookup still requires authorization. A lookup neither re-executes the action nor proves that the result still applies.

The local Decision adapter can identify a refused shell command in a historical event. It keeps [short proposals](memory.md#123-本地进程的短报告) intact and marks larger arguments as omitted. The event remains a denial. Each subsequent proposal still requires its own authorization.

Unlike a multi-turn session, the [single-task coordinator](../include/mu_session.h) `mu_session_run` can select a new view at a model boundary. Keep the original USER and complete correlated groups. Within one generation the existing prefix and summary are immutable. Rebuild the next generation from committed sources, never a partial old prefix, private reasoning, or fabricated native calls. Activate the candidate only with a successfully committed nonfailure decision. Auxiliary summarization uses a separate instance; its completion never advances the primary kernel.

Ordinary tasks default to Decision. Capacity uses the current request's byte classification to select a view with a fixed recent suffix on overflow. With [Native Flash](native-chat.md), first measure an append. Under measured pressure, rebuild with the entire active public suffix, then remove one complete group at a time. The original task and latest group remain mandatory. Measure each candidate with its own index and visible tools. Stop at the first fit or fail without dispatch. The adapter owns token estimation, output reserve, byte limits and final encoding. Neither policy retries a failed dispatch.

Single-task and multi-turn journals have different identities and cannot be substituted. Saving, selecting, and sending history require separate decisions. On [resume](environment-recovery.md), check the selected workspace identity, receipt revision, pending plan and remaining grant before starting a new instance with current instructions and permissions. Reconcile uncertain effects before permitting further effects. Independently authorized reads can help establish the outcome. A failed command confined to a disposable candidate can inform further approved work only within the proven boundary. For exact edits, only a proven match conflict or a missing final target under a validated parent before replacement can settle the corresponding failure after clean teardown. The receipt must match the request, operation and published observation. A journal also requires durable publication. Volatile Native receipts protect only that Run. Ordinary shell exit status alone cannot establish absence of effects. On explicit Native handoff, compare the latest recorded replacements with the current workspace. Matching bytes cannot validate an old check against today's inputs. Later actions still require independent authorization. Never reconstruct private state, replay old calls, or infer authorization from public history. See [Memory](memory.md), [policy usage](memory-usage.md), and [session management](session-management.md).

A resumable single-task run may route all foreground commands through a [trusted isolated check supervisor](check-supervisor.md). Only the current supervisor can confirm normal exit, unchanged input and complete cleanup. Bind that fact to an approved check and its exact published failure in one transaction. A new run must bind its own supervisor. The failure remains evidence for the next decision.

<a name="99-任务执行验证与恢复"></a>

### 9.9 Task execution and delegation

The application owns the task budget, workspace identity, and final verification. Plan acceptance fixes a revision, not permission to execute. Delegates run independent Hosts with explicit inputs, authority, and cancellation. The parent coordinates approvals and shared accounting. A child report is evidence, not acceptance of changes in the main workspace. Recheck selected changes and verify the integrated result. See [task design](task-execution.md) and [task operations](task-usage.md).

<a name="12-后续设计的判断标准"></a>

## 10. Architecture decision criteria

Start with a real task. State the required outcome, the evidence that would establish it, and the authority needed. Trace the simplest existing path before adding a mechanism. Compare alternatives under equivalent permissions and budgets. Check independent delivery and failure behavior first, then resource use, repeatability, and human effort.

For example, if a failed test's assertion disappears after a context rebuild, determine whether it was captured, retained, and selected. Recover the evidence where possible rather than adding a wrapper for every test runner. Vary the failure to prove that the next decision changes, then check the repaired behavior independently. A read-only investigation must not run project code without permission.

Before expanding `mukernel`, answer all five questions:

1. What concrete task cannot be implemented correctly through the existing Host or adapters?
2. Is the missing behavior a portable execution mechanism rather than application policy?
3. Which module should own the invariant, and can callers use it without coordinating private steps?
4. Can memory, execution, and failure paths remain bounded without new kernel dependencies or hidden state?
5. Can event and request tests demonstrate success, rejection, exhaustion, cancellation, and isolation between instances?

If a capability fits naturally outside the kernel, keep it there. Verify cross-module behavior through the [kernel tests](../tests/test_mukernel.c), [Host tests](../tests/test_host.c), [boundary tests](../tests/test_host_boundary.c), and the same adapters used by applications. See [build and test instructions](build.md). Record measurements and milestone results separately from architectural guarantees.
