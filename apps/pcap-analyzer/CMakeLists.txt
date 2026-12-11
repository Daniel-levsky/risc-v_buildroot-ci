cmake_minimum_required(VERSION 3.16)
project(pcap-analyzer VERSION 1.0.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

option(PCAP_ANALYZER_BUILD_TESTS "Build unit tests" ON)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

# Core logic as a static library: linked into the tool and into the tests.
add_library(pcapcore STATIC src/pcap_reader.cpp src/decoder.cpp src/stats.cpp)
target_include_directories(pcapcore PUBLIC src)
target_compile_options(pcapcore PRIVATE -Wall -Wextra -Wpedantic -Wconversion -Wshadow)

add_executable(pcap-analyzer src/main.cpp)
target_link_libraries(pcap-analyzer PRIVATE pcapcore)
target_compile_options(pcap-analyzer PRIVATE -Wall -Wextra -Wpedantic)

install(TARGETS pcap-analyzer RUNTIME DESTINATION bin)

if(PCAP_ANALYZER_BUILD_TESTS)
  enable_testing()
  add_executable(unit_tests tests/unit_tests.cpp)
  target_link_libraries(unit_tests PRIVATE pcapcore)
  add_test(NAME unit_tests COMMAND unit_tests)
  # End-to-end check of the CLI on the committed sample capture.
  add_test(NAME cli_sample_json
           COMMAND pcap-analyzer --json ${CMAKE_CURRENT_SOURCE_DIR}/tests/data/sample.pcap)
  set_tests_properties(cli_sample_json PROPERTIES
           PASS_REGULAR_EXPRESSION "\"packets\": 12, ")
  add_test(NAME cli_rejects_garbage COMMAND pcap-analyzer ${CMAKE_CURRENT_SOURCE_DIR}/CMakeLists.txt)
  set_tests_properties(cli_rejects_garbage PROPERTIES WILL_FAIL TRUE)
endif()
