# Flash / low command approval study

This isolated branch runs one controlled comparison on two new synthetic Git repositories. The only intended difference is whether the task envelope shows the host's command policy. The rules for execution, Git state, checking and all separate action approvals are identical. The existing file tools are used in both arms. No version declaration feature is enabled.

Each project has four positions. The data select one of two possible targets in current-only and mixed-order tasks. Each task requires an actual correction, project check, commit and clean final tree. The first request in each condition is pinned. Alternating which condition starts first balances project and target order. No expected target or contents are supplied to the agent.

Each position is limited to 12 requests, 32 steps, 4,096 generated tokens per request and 8,192 generated tokens in total. The model is `deepseek-flash` with `reasoning_effort=low`. No repair of an answer, provider retries, or reassignment of positions is allowed. Stop on unconfirmed usage. This study is limited to 192 attempts and the unused portion of the existing 10 CNY peak-rate threshold. The earlier study consumed 264 attempts and an estimated 0.49516976 CNY. Check before each send. The final transaction may exceed the threshold.

Record original strict outcomes along with successful checks before and after commit, the actual Git tree, command categories and approval outcomes. Retain no raw conversation, command arguments, credentials or reasoning. Advancement requires a net gain in strict repairs, all old successes preserved, no additional denials or scope violations, and no regression in real Git delivery. This is a short synthetic study with no claim about other repositories or agents.

Run the unmetered controls on Linux as a regular user using the project build dependencies.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_STORE=ON
cmake --build build --parallel 4 --target decision_peer
python3 -B benchmarks/decision/test_evidence_workspace.py build/decision_peer
python3 -B benchmarks/decision/test_command_scope.py build/decision_peer
python3 -I -B benchmarks/flash/test125.py build/decision_peer
python3 -I -B benchmarks/flash/run125.py manifest | cmp - benchmarks/flash/inputs.jsonl
```
