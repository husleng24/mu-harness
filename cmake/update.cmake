# Release builds are explicit. Optimization flags or an install prefix alone
# never opt a user's local build into network checks or binary replacement.
set(MU_UPDATE_PUBLIC_KEY "" CACHE STRING "Official release Ed25519 public key (64 lowercase hex digits)")
set(MU_UPDATE_APPLE_TEAM_ID "" CACHE STRING "Developer ID team of the official macOS CLI")
set(mu_fixture_key "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
set(mu_update_sources app/update/update.c app/update/cache.c app/update/install.c)
set(mu_full_cli ON)
foreach(service IN LISTS MU_MODEL_SERVICES)
    if(NOT MU_BUILD_${service})
        set(mu_full_cli OFF)
    endif()
endforeach()
if(NOT MU_BUILD_STORE OR NOT MU_BUILD_TUI)
    set(mu_full_cli OFF)
endif()
if(CMAKE_SYSTEM_NAME STREQUAL "Darwin")
    set(mu_release_target "macos-universal2-full-v1")
else()
    set(mu_release_target "linux-x86_64-gnu-full-v1")
endif()

if(NOT MU_UPDATE_PUBLIC_KEY STREQUAL "")
    string(LENGTH "${MU_UPDATE_PUBLIC_KEY}" key_length)
    if(NOT mu_full_cli OR NOT key_length EQUAL 64 OR NOT MU_UPDATE_PUBLIC_KEY MATCHES "^[0-9a-f]+$"
       OR MU_UPDATE_PUBLIC_KEY STREQUAL mu_fixture_key OR MU_UPDATE_PUBLIC_KEY MATCHES "^0+$")
        message(FATAL_ERROR "Official updates require the full CLI and a 32-byte lowercase hex Ed25519 public key")
    endif()
    if(CMAKE_SYSTEM_NAME STREQUAL "Darwin")
        string(LENGTH "${MU_UPDATE_APPLE_TEAM_ID}" team_length)
        if(NOT team_length EQUAL 10 OR NOT MU_UPDATE_APPLE_TEAM_ID MATCHES "^[A-Z0-9]+$" OR
           NOT "arm64" IN_LIST CMAKE_OSX_ARCHITECTURES OR NOT "x86_64" IN_LIST CMAKE_OSX_ARCHITECTURES)
            message(FATAL_ERROR "Official macOS updates require a universal binary and a 10-character Apple team ID")
        endif()
    elseif(NOT CMAKE_SYSTEM_PROCESSOR MATCHES "^(x86_64|amd64|AMD64)$")
        message(FATAL_ERROR "Official Linux updates require x86_64 glibc")
    else()
        include(CheckCSourceCompiles)
        check_c_source_compiles("
            #include <features.h>
            #if !defined(__x86_64__) || defined(__ILP32__) || !__GLIBC_PREREQ(2, 34)
            #error Incompatible release toolchain
            #endif
            int main(void) { return 0; }
        " MU_UPDATE_LINUX_ABI)
        if(NOT MU_UPDATE_LINUX_ABI)
            message(FATAL_ERROR "Official Linux updates require x86_64 and glibc 2.34 or newer")
        endif()
    endif()
    set(mu_origin "official, ${mu_release_target}")
endif()

if((MU_BUILD_TESTS AND MU_BUILD_MODELS) OR NOT MU_UPDATE_PUBLIC_KEY STREQUAL "")
    add_library(mu_update_manifest STATIC app/update/manifest.c)
    target_include_directories(mu_update_manifest PUBLIC app)
    target_link_libraries(mu_update_manifest PUBLIC mu_json OpenSSL::Crypto)
    add_library(mu_update_http STATIC app/update/transport.c)
    target_link_libraries(mu_update_http PUBLIC mu_update_manifest mu_posix_output CURL::libcurl)
endif()

if(MU_BUILD_TESTS AND MU_BUILD_MODELS)
    add_executable(test_update_manifest tests/test_update_manifest.c)
    target_link_libraries(test_update_manifest PRIVATE mu_update_manifest)
    add_test(NAME update_manifest COMMAND test_update_manifest)
    add_executable(test_update_http tests/test_update_http.c)
    target_link_libraries(test_update_http PRIVATE mu_update_http)
    add_test(NAME update_http COMMAND test_update_http)
    if(mu_full_cli)
        add_executable(test_update_install tests/test_update_install.c app/update/install.c)
        target_compile_definitions(test_update_install PRIVATE MU_UPDATE_INSTALL_TEST MU_UPDATE_INSTALL_FAULTS)
        target_link_libraries(test_update_install PRIVATE mu_update_manifest mu_posix_output)
        add_test(NAME update_install COMMAND test_update_install)
        set_tests_properties(update_install PROPERTIES TIMEOUT 40)

        # Exercise the ordinary CLI with two versions. Replace only GET at
        # link time and use a public test vector for the release signature.
        find_package(Python3 REQUIRED COMPONENTS Interpreter)
        get_target_property(mu_cli_libraries mu LINK_LIBRARIES)
        get_target_property(mu_cli_defs mu COMPILE_DEFINITIONS)
        function(mu_update_fixture target version)
            add_executable(${target} app/main.c app/cli/run.c ${mu_update_sources} tests/update_transport.c)
            target_compile_definitions(${target} PRIVATE ${mu_cli_defs} MU_VERSION="${version}"
                MU_UPDATE_TARGET="${mu_release_target}" MU_UPDATE_PUBLIC_KEY="${mu_fixture_key}"
                MU_UPDATE_INSTALL_TEST)
            target_link_libraries(${target} PRIVATE ${mu_cli_libraries} mu_update_manifest)
        endfunction()
        mu_update_fixture(test_update_cli_a 0.1.0)
        mu_update_fixture(test_update_cli_b 0.2.0)
        add_test(NAME update_cli COMMAND ${Python3_EXECUTABLE} ${CMAKE_CURRENT_SOURCE_DIR}/tests/update_cli.py
            $<TARGET_FILE:test_update_cli_a> $<TARGET_FILE:test_update_cli_b>)
        set_tests_properties(update_cli PROPERTIES TIMEOUT 90)
    endif()
endif()

if(NOT MU_UPDATE_PUBLIC_KEY STREQUAL "")
    target_sources(mu PRIVATE ${mu_update_sources})
    target_compile_definitions(mu PRIVATE MU_UPDATE_TARGET="${mu_release_target}"
        MU_UPDATE_PUBLIC_KEY="${MU_UPDATE_PUBLIC_KEY}")
    target_link_libraries(mu PRIVATE mu_update_http)
    if(CMAKE_SYSTEM_NAME STREQUAL "Darwin")
        target_compile_definitions(mu PRIVATE MU_UPDATE_APPLE_TEAM_ID="${MU_UPDATE_APPLE_TEAM_ID}")
        target_link_libraries(mu PRIVATE "-framework Security" "-framework CoreFoundation")
    endif()
endif()
