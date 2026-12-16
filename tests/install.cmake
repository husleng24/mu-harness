# Stage the actual install rule without replacing the default install manifest.
string(RANDOM LENGTH 20 ALPHABET 0123456789abcdef nonce)
set(stage "${CMAKE_CURRENT_BINARY_DIR}/install-test-${nonce}")
if(EXISTS "${stage}" OR IS_SYMLINK "${stage}")
    message(FATAL_ERROR "Temporary install directory already exists")
endif()
execute_process(COMMAND "${CMAKE_COMMAND}" -E env --unset=DESTDIR --unset=CMAKE_INSTALL_MODE
    "${CMAKE_COMMAND}" --install . --component "${COMPONENT}" --config "${CONFIG}" --prefix "${stage}/prefix"
    RESULT_VARIABLE status TIMEOUT 15)
if(NOT "${status}" STREQUAL "0" OR NOT EXISTS "${stage}/prefix/bin/mu")
    message(FATAL_ERROR "Failed to stage bin/mu")
endif()
file(RENAME "${stage}/prefix" "${stage}/moved prefix")
# Help must work after relocation without a TTY, credentials or settings.
execute_process(COMMAND "${CMAKE_COMMAND}" -E env "HOME=${stage}" "MU_CONFIG_DIR=${stage}/settings"
    "MU_AUTH_DIR=${stage}/auth" "MU_DEEPSEEK_API_KEY=synthetic-secret-marker"
    "${stage}/moved prefix/bin/mu" --help WORKING_DIRECTORY "${stage}"
    RESULT_VARIABLE status OUTPUT_VARIABLE output ERROR_VARIABLE help TIMEOUT 10)
string(REGEX MATCHALL "Compiled model providers:" labels "${help}")
list(LENGTH labels label_count)
if(NOT "${status}" STREQUAL "0" OR NOT "${output}" STREQUAL "" OR NOT label_count EQUAL 1
   OR NOT "${help}" MATCHES "\nCompiled model providers:${EXPECTED}\n$"
   OR "${help}" MATCHES "synthetic-secret-marker" OR EXISTS "${stage}/settings" OR EXISTS "${stage}/auth")
    message(FATAL_ERROR "Installed help failed or did not describe the selected providers${EXPECTED}")
endif()
execute_process(COMMAND "${CMAKE_COMMAND}" -E env "HOME=${stage}" "MU_CONFIG_DIR=${stage}/settings"
    "MU_AUTH_DIR=${stage}/auth" "${stage}/moved prefix/bin/mu" --version
    RESULT_VARIABLE status OUTPUT_VARIABLE output ERROR_VARIABLE error TIMEOUT 5)
if(NOT "${status}" STREQUAL "0" OR NOT "${output}" STREQUAL "mu ${VERSION} (${ORIGIN})\n"
   OR NOT "${error}" STREQUAL "" OR EXISTS "${stage}/settings" OR EXISTS "${stage}/auth")
    message(FATAL_ERROR "Installed version command failed: ${status} ${output} ${error}")
endif()
if(ORIGIN STREQUAL "source")
    foreach(option "" "--check" "--unknown")
        execute_process(COMMAND "${CMAKE_COMMAND}" -E env "HOME=${stage}" "MU_CONFIG_DIR=relative"
            "${stage}/moved prefix/bin/mu" update ${option}
            RESULT_VARIABLE status OUTPUT_VARIABLE output ERROR_VARIABLE error TIMEOUT 5)
        if(option STREQUAL "--unknown")
            if(NOT "${status}" STREQUAL "2" OR NOT error MATCHES "Usage:")
                message(FATAL_ERROR "Unexpected update option accepted")
            endif()
        elseif(NOT "${status}" STREQUAL "1" OR NOT error MATCHES "source build" OR NOT "${output}" STREQUAL "")
            message(FATAL_ERROR "Source installation was not identified: ${status} ${error}")
        endif()
    endforeach()
endif()
file(REMOVE_RECURSE "${stage}")
