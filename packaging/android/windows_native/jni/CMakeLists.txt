cmake_minimum_required(VERSION 3.22.1)
project(solidwriting_android LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

if(NOT DEFINED SW_ANDROID_ABI)
    set(SW_ANDROID_ABI "arm64-v8a")
endif()

if(NOT DEFINED PYTHON_INCLUDE_DIR)
    message(FATAL_ERROR "PYTHON_INCLUDE_DIR must be provided")
endif()
if(NOT DEFINED PYTHON_LIBRARY)
    message(FATAL_ERROR "PYTHON_LIBRARY must be provided")
endif()

add_library(solidwriting_${SW_ANDROID_ABI} SHARED
    solidwriting_android_main.cpp
)

set_target_properties(solidwriting_${SW_ANDROID_ABI} PROPERTIES
    PREFIX "lib"
    OUTPUT_NAME "solidwriting_${SW_ANDROID_ABI}"
    SUFFIX ".so"
)

target_include_directories(solidwriting_${SW_ANDROID_ABI} PRIVATE
    "${PYTHON_INCLUDE_DIR}"
)

target_link_options(solidwriting_${SW_ANDROID_ABI} PRIVATE
    -Wl,-z,max-page-size=16384
)

find_library(ANDROID_LOG_LIB log)
find_library(ANDROID_NATIVE_LIB android)

target_link_libraries(solidwriting_${SW_ANDROID_ABI} PRIVATE
    "${PYTHON_LIBRARY}"
    "${ANDROID_LOG_LIB}"
    "${ANDROID_NATIVE_LIB}"
)
