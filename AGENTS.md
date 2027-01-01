# AGENTS.md — Implementation and review guidelines for mu-harness

These rules govern AI-assisted design, implementation, testing, and review in this repository. Complete the task correctly while making the system as a whole easier to understand, change, and verify.

Before starting, check the repository status, read this file and the [architecture](docs/design.md), then inspect the relevant code and tests. Follow the [module references](docs/design.md#9-extension-boundaries) and public headers for the specific contracts involved. For the Environment First refactor, follow the current stage of the [architecture completion plan](docs/environment-completion.md). Consult the [historical plan](docs/implementation-plan.md) only for a specific past decision or result.

Keep each rule in one authoritative place. This file guides implementation; the architecture defines cross-module responsibilities and invariants. Keep local behavior in module specifications, C calling contracts in headers, and stage-specific results in the applicable plan. Do not mistake a proposal or historical result for the current implementation.

## 1. Reason from first principles

Describe the user's goal and the evidence of success in terms that would still make sense if the current implementation disappeared. Respect explicit requirements, including a required method. When the method is open, treat a suggested fix as one possible solution.

- **Keep investigations tied to the user's goal.** Before pursuing a subproblem, ask what would change for the user if it were solved completely. What evidence supports that connection? If the link is unclear, return to the broader problem and test the connection before going deeper. Judge progress against the original acceptance criteria.
- **Distinguish constraints from choices.** Identify the inputs, expected behavior, stopping conditions, and applicable contracts. Separate observed facts from assumptions about their cause. Check why a convention or historical decision exists before treating it as a requirement.
- **Reassess every threshold and budget you encounter, including those in tests and experiments.** Identify the resource or authority it protects and what would go wrong without it. Trace its units, scope, source, enforcement, and effect on the outcome. Keep binding limits in force. For a discretionary cutoff, check whether it is needed, can be derived from an actual constraint, or changes the conclusion on the same evidence. Report what was achieved before a stop and what remains unknown. Never tune a cutoff to obtain a preferred result.
- **Challenge the explanation.** When the cause is uncertain, look for a case where plausible explanations predict different outcomes. Run the smallest authorized check that can distinguish them. If evidence contradicts the explanation, revise it before adding an exception. State what remains unknown.
- **Reconsider the design for recurring problems or major changes.** Given the same requirements and constraints, what would you build today? Check whether related failures share a cause that can be removed. Weigh the benefit against compatibility, migration cost, and scope.
- **Choose the simplest sufficient change.** A local fix is enough when it restores the contract across the affected cases. Before adding an interface, abstraction, dependency, setting, limit, or recovery path, explain why the existing capabilities or a simpler change cannot meet the goal. If the goal is already met, show the evidence and leave the code alone.

Keep the explanation proportional to the impact. Before changing the architecture or a public contract, or introducing a mechanism, explain the rationale, trade-offs, and how to verify the main path and relevant boundaries. Define the goal and measurement method before optimizing. Support performance claims with measurements. If the contracts leave a critical ambiguity unresolved, propose the smallest clarification and ask for confirmation.

### Environment first

**Design the environment, not the workflow. Provide primitives, not prescriptions.**

- Reuse capabilities already available in the authorized environment when they meet the contract.
- Offer composable primitives instead of enumerating every operation.
- Compute near the data. Do not make the model shuttle intermediate results between calls.
- Let the agent check earlier conclusions against the original observations, subject to access limits. Preserve their source and scope. Distinguish what ran, what changed, and whether the user's goal was met.
- Enforce limits in the execution environment. Do not rely on the model to obey a prompt.
- Justify every new tool, interface, or mechanism. A particular tool count is not a goal.

When designing or reviewing changes, follow the affected task through the system. Check [programmability, observability, enforceable constraints, verifiability, and recoverability](docs/design.md#2-architectural-principles). Use the [design review criteria](docs/design.md#10-architecture-decision-criteria) to explain which layer owns the change and how to verify it.

## 2. Meet foundational contracts from the start

Meet these requirements as part of the relevant implementation. Do not defer them to get a demo running or weaken them for speed or simplicity. The design defines the exact semantics.

- **Architecture and portability.** Use a portable subset of C99. `mukernel` has no third-party dependencies. It only advances state, correlates requests with results, manages lifecycles, and enforces essential budgets. It must not implicitly allocate heap memory, create threads, use global mutable state, perform external I/O, or invoke model or action callbacks. Keep model protocols, tools, context policy, retries, and platform capabilities in the host or adapters.
- **Memory safety.** Check lengths, capacities, and integer overflow. Respect C object access and alignment rules. Make ownership and buffer lifetimes explicit. Never rely on undefined behavior.
- **State correctness.** Match results to requests. Duplicate, mismatched, late, or out-of-phase events must not incorrectly advance state. Issue no new model or action requests after cancellation or termination.
- **Bounded resources.** Respect memory, queue, and step budgets. Report exhaustion explicitly as the contract requires. Never silently truncate or drop data, or allow unbounded growth.
- **Visible errors.** Distinguish API misuse, external execution failures, and fatal runtime errors. Do not swallow errors, fabricate success, or hide defects with implicit recovery. Protocol completion does not prove that the user's goal was met.
- **Explicit authority.** Model output is not authorization. The host must validate and authorize actions before execution. Cancellation does not undo side effects. A microkernel is not a sandbox.

## 3. Use clean code and deep modules to reduce the caller's burden

Favor correctness, clear contracts, and low overall complexity over mechanical rules about function size, parameter counts, or layers.

- **Express meaning in code.** Use names, types, and control flow that reflect responsibilities and state. Name shared interfaces using the [core concepts](docs/design.md#3-core-concepts) rather than the vocabulary of a particular provider. Minimize implicit conventions and invalid field combinations. Do not use long comments to compensate for confusing structure, or a macro system to simulate an object framework.
- **Express intent in interfaces and behavior in contracts.** Expose what a module does, not its internal steps. Commands request work; results report facts. Specify preconditions, inputs, outputs, state changes on error, ownership, validity, concurrency, and side effects. Distinguish requesting, accepting, executing, and completing an operation.
- **Hide complexity behind a small conceptual interface.** Callers should need only the public contract, not internal layouts, algorithms, or protocols. Neither function counts nor line counts measure module depth. Even a few entry points can be shallow if they require many modes, flags, or implicit sequences. Hide implementation details, not necessary failure or lifetime constraints.
- **Keep responsibilities cohesive and give each fact one authority.** Do not redefine state, request correlation, budgets, or completion across layers. The host does not recompute kernel state or interpret provider protocols. Modules maintain their own invariants instead of making callers repair them. A deep module does not collect unrelated responsibilities.
- **Abstract only real commonality and variation.** Extract code to encapsulate a rule, isolate change, or simplify use. Avoid empty forwarding layers, forced sharing based on superficial similarity, and frameworks for hypothetical extensions. Before adding a kernel capability, show why the host or an adapter cannot naturally own it.
- **Review from the call site.** Start with a minimal calling sequence or test. Look for leaked internal knowledge, duplicated rules, or manual coordination of private steps. Specify necessary cross-module ordering in contracts and keep internal sequencing private. Fix responsibilities and ownership before adding wrappers that mask coupling.

## 4. Design top-down, implement breadth-first, and verify end-to-end

For new systems and substantial architectural changes, establish the overall structure before working through individual modules. Localized fixes do not require an architectural redesign.

### Design top-down

Start with the system's purpose and acceptance criteria. Identify module responsibilities, boundaries, and dependency direction. Make the directory layout reflect those decisions rather than letting existing files dictate the design. Derive each interface from what its callers need before designing its internals.

### Implement breadth-first

1. Implement the interfaces, control flow, resource ownership, cleanup, and error handling across the current level before following any one branch deeper.
2. Define only the next-level functions those callers need. Specify their names, signatures, and contracts. Use temporary placeholders only when necessary. They must fail explicitly, never report success or bypass a constraint.
3. Review the current level as a whole for missing responsibilities, inconsistent contracts, and unnecessary complexity. Test the completed contracts, then repeat at the next level. Revisit earlier decisions when implementation evidence contradicts an assumption.

### Verify end-to-end

Compilation and isolated tests cannot establish end-to-end success. Verify the integrated path with the required implementations in place, not placeholders.

1. **Verify the smallest complete loop.** Define the inputs, outputs, state, and responsibilities for context → decision → action → feedback → next decision → completion. First close the loop offline with a Fake policy and actions. Feedback must affect the next decision; never script the final success.
2. **Use the same execution path.** Fake and real models share one adapter contract and the generic Host. Do not build a separate test loop. OpenAI is the first live integration; the coding CLI is a reference application, not the center of the architecture. Keep provider differences in wiring and adapters.
3. **Find the cause before adding mechanisms.** Use reproducible tests to record input events, output requests, IDs, state changes, and the point of failure. Determine whether the cause lies in the state machine, context, protocol, action execution, or an existing constraint. Do not pile on retries, fallbacks, or recovery, then relax limits, add exceptions, or suppress errors to make the main path work. Document each setting's units, purpose, source, and scope.
4. **Retest the original failure case and rerun the main path.** Give each change one verifiable goal. If it introduces false rejections, duplicate execution, stalls, or more cross-layer coordination, fix the responsibilities and state model before adding more patches.

Write tests before or alongside implementation. Prioritizing the main path does not mean testing only success. Foundational contracts, language rules, and known risks are sufficient reasons to act before a production incident.

## 5. Use comments to explain contracts and reasoning

- **Write all code comments in English.** This includes Doxygen, block and end-of-line comments, TODO/FIXME notes, and annotations in directory examples across source files, headers, tests, build files, scripts, and documentation code samples. This rule does not apply to Markdown prose, user text, or test data.
- **Document public contracts with Doxygen.** A caller should be able to use the API correctly from the header alone. Cover the relevant semantics from section 3. Avoid empty templates and do not duplicate the same interface description in the declaration and implementation.
- **Explain non-obvious decisions near the implementation.** Borrow from literate programming to explain ordering, trade-offs, and invariants, especially for state transitions, cancellation, budgets, memory, and protocol conversion. Do not narrate simple code line by line. Update comments with the logic and do not promise untested invariants.

There is no comment quota. Do not introduce a literate programming toolchain. Doxygen generation is optional and must not become a build or runtime dependency.

## 6. Verify, review, and deliver

- **Verify actual behavior.** Use deterministic inputs for kernel and Fake-driven Host tests, without a network, credentials, or live models. Test behavior changes. For defects, first write a regression case that exposes the old failure whenever possible. Cover design acceptance criteria and relevant error, cancellation, capacity, and lifecycle boundaries. Test all core invariants.
- **Never weaken evidence to manufacture success.** Do not remove valid assertions, skip failing cases, or relax limits without justification. If a test is wrong, explain which contract it contradicts before correcting it.
- **Use real verification entry points.** Run the repository's actual build and test commands. Enable compiler warnings and memory and undefined-behavior checks for C when supported. Distinguish deterministic tests, live model experiments, and unverified environments. A design walkthrough or feasibility probe is not implementation verification.
- **Review outcomes and complexity.** Check the main path and the user's goal first, then foundational contracts, responsibility boundaries, and caller burden. Finally, decide whether added mechanisms or optimizations are justified. Interface counts, function length, test counts, and abstraction layers cannot answer those questions.
- **Test claims about better decisions.** Hold the goal fixed and vary a fact that should change the action. Also vary an incidental implementation detail that should leave the required behavior unchanged. Compare outcomes under equivalent permissions and budgets. A Fake can verify which evidence reaches the model. Claims about model behavior need model trials.
- **Control scope.** Protect user changes. Avoid unrelated refactoring, formatting, dependencies, and build migrations. Do not copy reference projects wholesale. Update the relevant specification, comments, and tests with behavioral or interface changes. Change the architecture document when a cross-module decision changes. Revise drafts based on evidence, but explicitly propose changes to confirmed architecture or public contracts. Never change them silently or rewrite documentation to excuse a defect.
- **Report accurately.** Summarize changes, rationale, commands actually run, results, risks, and unverified items. Explain why any verification was not possible. Do not claim code verification for documentation-only work. Once build and usage commands exist, maintain them in the README or module documentation, not here.
