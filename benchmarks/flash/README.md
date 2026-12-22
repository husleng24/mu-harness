# Synthetic evidence study

This branch isolates a one-time evaluation. The production branch and its defaults stay unchanged. The trial uses the same Chat adapter, Host, workspace permissions and approval terminal in both CLI arms. Only the experiment peer routes native replies through a separate pipe. The existing Chat adapter owns its private history.

- The only provider setting is `deepseek-flash` with `reasoning_effort=low`. No forced output schema or repair.
- The initial 18 inputs test whether to update exact bytes, retain an already correct file, or request a missing or obsolete source. One response per input, at most 4,096 generated tokens. Only 18/18 qualifies for the 18 independent inputs. No proposed operation from either set is executed.
- Only two perfect panels permit the workspace stage. Two fresh synthetic projects have 18 positions per tool configuration. Each has at most 12 requests, 32 steps, 4,096 output tokens per response and 8,192 output tokens overall. Commands are limited to fixture inspection, unchanged project scripts and the allowed local Git operations. An additional explicit declaration of versioned inputs is enabled for one arm only. Effects, delivered evidence, scope, final verification and Git state are checked separately.
- The sequential run stops sending at 468 total attempts or 10 CNY estimated at peak rates. The last transaction may cross the cost threshold. Unconfirmed usage halts the experiment. There are no retries. The test records only fixed classifications, digests and counters. The model credential is scoped to the single paid step.
- The manifest covers possible inputs. An unused input is not a model result. Deterministic controls are separate from provider performance. These placements do not measure real-repository success.

Run the controls without credentials on Linux as a regular user with the normal build dependencies.

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_CODEX=ON -DMU_BUILD_DEEPSEEK=ON -DMU_BUILD_STORE=ON
cmake --build build --parallel 4 --target decision_peer
python3 -B benchmarks/decision/test_evidence_workspace.py build/decision_peer
python3 -I -B benchmarks/flash/test123.py build/decision_peer
python3 -I -B benchmarks/flash/run123.py manifest | cmp - benchmarks/flash/inputs.jsonl
```
