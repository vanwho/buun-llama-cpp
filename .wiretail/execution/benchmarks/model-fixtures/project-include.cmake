# Loaded at project() through CMAKE_PROJECT_INCLUDE. Register the fixtures
# after the libraries and server targets have been declared.
if(NOT CMAKE_CURRENT_SOURCE_DIR STREQUAL CMAKE_SOURCE_DIR)
    return()
endif()

function(wiretail_add_aco_model_fixtures)
    set(fixture_dir "${CMAKE_CURRENT_FUNCTION_LIST_DIR}")
    add_executable(test-kv-pager-model EXCLUDE_FROM_ALL "${fixture_dir}/test-kv-pager-model.cpp")
    target_link_libraries(test-kv-pager-model PRIVATE llama llama-common)
    target_include_directories(test-kv-pager-model PRIVATE "${CMAKE_SOURCE_DIR}/src")

    add_executable(test-server-query-replay EXCLUDE_FROM_ALL "${fixture_dir}/test-server-query-replay.cpp")
    target_compile_definitions(server-context PRIVATE LLAMA_SERVER_QUERY_REPLAY_FIXTURE)
    target_compile_definitions(test-server-query-replay PRIVATE LLAMA_SERVER_QUERY_REPLAY_FIXTURE)
    target_link_libraries(test-server-query-replay PRIVATE server-context mtmd llama llama-common)
    target_include_directories(test-server-query-replay PRIVATE
        "${CMAKE_SOURCE_DIR}/tools/server" "${CMAKE_SOURCE_DIR}/tools/mtmd" "${CMAKE_SOURCE_DIR}/src")
    target_compile_features(test-server-query-replay PRIVATE cxx_std_17)
endfunction()

cmake_language(DEFER CALL wiretail_add_aco_model_fixtures)
