#!/bin/bash
# No provider credentials or model artifacts. Verify bytes before loading.
set -euo pipefail
test "$GITHUB_ACTIONS" = true && test "$RUNNER_ENVIRONMENT" = github-hosted || exit 1
quant=Q4_K_M
case "$1" in
    4B)
        revision=bc640142c66e1fdd12af0bd68f40445458f3869b
        sha=7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5
        ;;
    14B)
        revision=530227a7d994db8eca5ab5ced2fb692b614357fd
        sha=500a8806e85ee9c83f3ae08420295592451379b4f8cf2d0f41c15dffeb6b81f0
        ;;
    *) exit 2 ;;
esac
bash benchmarks/decision/experience/packages.sh python3-venv
python3 -m venv "$RUNNER_TEMP/reader"
export CMAKE_BUILD_PARALLEL_LEVEL=3
"$RUNNER_TEMP/reader/bin/python" -m pip install -q --no-cache-dir llama-cpp-python==0.3.16 numpy==1.26.4 Jinja2==3.1.6
"$RUNNER_TEMP/reader/bin/python" -m pip check
curl -fsSL --retry 3 --retry-delay 3 --max-time 900 "https://huggingface.co/Qwen/Qwen3-$1-GGUF/resolve/$revision/Qwen3-$1-$quant.gguf" \
    -o "$RUNNER_TEMP/reader.gguf"
echo "$sha  $RUNNER_TEMP/reader.gguf" | sha256sum -c -
