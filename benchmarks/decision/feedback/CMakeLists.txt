cmake_minimum_required(VERSION 3.16)
project(mu_feedback_probe LANGUAGES C)

# Build an unchanged source checkout with one shared driver for both arms.
# This executable and its narrowly scoped fixture policy are never installed.
set(CMAKE_C_STANDARD 99)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)
set(MU_BUILD_CODEX ON)
set(MU_BUILD_TESTS OFF)
set(MU_BUILD_EXAMPLE OFF)
add_subdirectory("${MU_SOURCE}" harness EXCLUDE_FROM_ALL)
add_executable(feedback_peer peer.c ../peer.c "${MU_SOURCE}/app/run.c" "${MU_SOURCE}/app/agent_provider.c")
target_compile_definitions(feedback_peer PRIVATE MU_PEER_TRANSPORT_ONLY)
target_include_directories(feedback_peer PRIVATE "${MU_SOURCE}/tests")
target_link_libraries(feedback_peer PRIVATE mu_task mu_approval mu_codex)
target_compile_options(feedback_peer PRIVATE -Wall -Wextra -Wpedantic -Werror)
target_link_options(feedback_peer PRIVATE -Wl,--wrap=mu_cli_authorize)
