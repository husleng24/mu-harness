#!/bin/bash
# Standalone worker only: no CLI replacement or provider credentials.
set -euo pipefail
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DMU_BUILD_TOOLS=ON -DMU_BUILD_TESTS=OFF
cmake --build build --target mu_task --parallel 3
cc -static -O3 -std=c99 -pedantic -Wall -Wextra -Wconversion -Wshadow -Wstrict-prototypes -Werror \
  -Iinclude -Ienvironment -Iadapters -Iapp -Iapp/coding -isystem third_party/yyjson \
  benchmarks/harbor/worker.c adapters/models/protocols/chat_completions/chat.c adapters/models/vision.c \
  -Lbuild -lmu_task -lmu_session -lmu_context -lmu_tools -lmu_worktrees -lmu_candidate -lmu_git \
  -lmu_mcp -lmu_guidance -lmu_verification -lmu_mutation -lmu_host -lmukernel \
  -lmu_projection -lmu_memory -lmu_posix_output -lmu_environment -lmu_clock -lmu_json -lmu_yyjson -lcrypto -lm -pthread -o build/mu-worker
sha256sum build/mu-worker
