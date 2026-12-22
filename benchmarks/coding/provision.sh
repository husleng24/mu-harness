#!/bin/bash
# Only disposable GitHub runners may fetch or load these weights.
set -euo pipefail
test "${GITHUB_ACTIONS:-}" = true && test "${RUNNER_ENVIRONMENT:-}" = github-hosted || exit 1
project="Qwen3-$1-GGUF"
file="Qwen3-$1-Q4_K_M.gguf"
case "$1" in
    4B)
        revision=bc640142c66e1fdd12af0bd68f40445458f3869b
        sha=7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5
        ;;
    14B)
        revision=530227a7d994db8eca5ab5ced2fb692b614357fd
        sha=500a8806e85ee9c83f3ae08420295592451379b4f8cf2d0f41c15dffeb6b81f0
        ;;
    Coder14B)
        project=Qwen2.5-Coder-14B-Instruct-GGUF
        file=qwen2.5-coder-14b-instruct-q4_k_m.gguf
        revision=d0a692ef765eefbf2fabb130b3cb2e8917e3d225
        sha=c1e659736d89ac1065fb495330fb824d94001974a4bfa78e7270e43476a8d940
        ;;
    *) exit 2 ;;
esac
python3 -m venv "$RUNNER_TEMP/reader"
export CMAKE_BUILD_PARALLEL_LEVEL=3
"$RUNNER_TEMP/reader/bin/python" -m pip install -q --no-cache-dir llama-cpp-python==0.3.16 numpy==1.26.4 Jinja2==3.1.6
"$RUNNER_TEMP/reader/bin/python" -m pip check
curl -fsSL --retry 3 --retry-delay 3 --max-time 900 "https://huggingface.co/Qwen/$project/resolve/$revision/$file" -o "$RUNNER_TEMP/reader.gguf"
echo "$sha  $RUNNER_TEMP/reader.gguf" | sha256sum -c -
