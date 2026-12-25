cmake_minimum_required(VERSION 3.16)
project(env_accept LANGUAGES C)
# Use application and protocol sources unchanged. Satisfy the one HTTPS
# transport symbol before the static libraries; only the parent has a key.
set(MU_BUILD_STORE ON CACHE BOOL "")
set(MU_BUILD_TUI ON CACHE BOOL "")
set(MU_BUILD_DEEPSEEK ON CACHE BOOL "")
set(MU_BUILD_TESTS OFF CACHE BOOL "")
add_subdirectory(../.. runtime)
target_sources(mu PRIVATE post.c)
