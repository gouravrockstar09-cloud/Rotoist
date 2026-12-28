cmake_minimum_required(VERSION 3.24)
project(Rotoist VERSION 1.2.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
add_compile_definitions(ROTOIST_VERSION="${PROJECT_VERSION}")

get_filename_component(ROTOIST_ROOT "${CMAKE_CURRENT_SOURCE_DIR}" ABSOLUTE)
set(ROTOIST_VCPKG "${ROTOIST_ROOT}/third_party/vcpkg_installed/x64-windows")
set(ROTOIST_ORT_ROOT "${ROTOIST_ROOT}/third_party/onnxruntime/onnxruntime-win-x64-gpu_cuda12-1.32.0")
list(APPEND CMAKE_PREFIX_PATH "${ROTOIST_VCPKG}")

add_subdirectory(src/core)
add_subdirectory(src/cli)
add_subdirectory(src/ofx)
