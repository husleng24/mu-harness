#!/usr/bin/env bash
set -euo pipefail
# Build only in a fresh export. The normal executable and its tests remain unmodified.
cat >> CMakeLists.txt <<'EOF'

add_executable(mu_vision_check app/cli.c vision/observe.c app/run.c)
target_compile_definitions(mu_vision_check PRIVATE MU_WITH_TUI MU_WITH_RUN MU_WITH_HTTPS)
target_link_libraries(mu_vision_check PRIVATE mu_tui mu_task mu_provider mu_approval mu_posix_output CURL::libcurl OpenSSL::Crypto)
target_link_options(mu_vision_check PRIVATE -Wl,--wrap=mu_deepseek_post)
EOF
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Debug -DCURL_LIBRARY=/usr/lib/$(gcc -print-multiarch)/libcurl.so -DCURL_INCLUDE_DIR=/usr/include/$(gcc -print-multiarch) -DMU_BUILD_TUI=ON -DMU_BUILD_DEEPSEEK=ON
cmake --build build --parallel 4
ctest --test-dir build -R '^(tui_images|tui_models|projection|models)$' --output-on-failure --no-tests=error
sha256sum build/mu build/mu_vision_check
