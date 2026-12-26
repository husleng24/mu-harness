cmake_minimum_required(VERSION 3.16)
project(mu_interfaces LANGUAGES C)
if(NOT APPLE)
    message(FATAL_ERROR "The isolated-output experiment requires macOS")
endif()
# This build is separate from the installed CLI. Keep the normal protocol,
# approvals, effects and delivery; select a smaller registry before Host open.
set(MU_BUILD_DEEPSEEK ON CACHE BOOL "")
set(MU_BUILD_TESTS OFF CACHE BOOL "")
set(CMAKE_SKIP_INSTALL_RULES ON)
add_subdirectory(../../.. runtime)
target_compile_definitions(mu_tools PRIVATE mu_local_select=mu_full_select)
target_sources(mu PRIVATE select.c post.c)
