cmake_minimum_required(VERSION 3.16)
project(mu_refactor_acceptance LANGUAGES C)
set(MU_BUILD_STORE ON CACHE BOOL "")
set(MU_BUILD_DEEPSEEK ON CACHE BOOL "")
set(MU_BUILD_TESTS OFF CACHE BOOL "")
add_subdirectory(../.. runtime)
# The normal provider uses a private metered socket instead of a credential.
target_sources(mu PRIVATE post.c)
