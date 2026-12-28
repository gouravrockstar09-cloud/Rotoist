cmake_minimum_required(VERSION 3.24)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreadedDLL")   # must match rotoist_core + vcpkg OIIO (/MD)

get_filename_component(ROTOIST_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../.." ABSOLUTE)
set(ROTOIST_OFX_INCLUDE "${ROTOIST_ROOT}/third_party/openfx/include")
set(ROTOIST_ORT_ROOT "${ROTOIST_ROOT}/third_party/onnxruntime/onnxruntime-win-x64-gpu_cuda12-1.32.0")
set(ROTOIST_VCPKG_BIN "${ROTOIST_ROOT}/third_party/vcpkg_installed/x64-windows/bin")

# =================================================================================================
# M2 — Rotoist.ofx (real node): dist/ofx/Rotoist.ofx.bundle/Contents/Win64/Rotoist.ofx + DLLs
# =================================================================================================
set(ROTOIST_BUNDLE_DIR "${ROTOIST_ROOT}/dist/ofx/Rotoist.ofx.bundle/Contents/Win64")
set(ROTOIST_BUNDLE_LICENSES "${ROTOIST_ROOT}/dist/ofx/Rotoist.ofx.bundle/Contents/Resources/Licenses")
add_library(Rotoist MODULE Rotoist.cpp engine.cpp ck_client.cpp)
target_include_directories(Rotoist PRIVATE "${ROTOIST_OFX_INCLUDE}" "${ROTOIST_ORT_ROOT}/include")
target_compile_definitions(Rotoist PRIVATE _CRT_SECURE_NO_WARNINGS UNICODE _UNICODE NOMINMAX)
target_link_libraries(Rotoist PRIVATE rotoist_core delayimp)
if(MSVC)
  target_compile_options(Rotoist PRIVATE /W3 /O2 /EHsc /utf-8 /bigobj)
  # Nuke already has its own onnxruntime.dll (1.17.1) + OIIO *_Foundry DLLs loaded, and it may not search the bundle
  # dir for static imports. So every DLL shipped in our bundle is delay-loaded; the plugin preloads
  # OpenImageIO.dll + rotoist_ort.dll (+ providers) explicitly from its own bundle dir in onLoad.
  file(GLOB _vcpkg_dlls "${ROTOIST_VCPKG_BIN}/*.dll")
  set(_delay_opts "/DELAYLOAD:rotoist_ort.dll")
  foreach(_d ${_vcpkg_dlls})
    get_filename_component(_n "${_d}" NAME)
    list(APPEND _delay_opts "/DELAYLOAD:${_n}")
  endforeach()
  target_link_options(Rotoist PRIVATE ${_delay_opts} /IGNORE:4199)
endif()
set_target_properties(Rotoist PROPERTIES PREFIX "" SUFFIX ".ofx" OUTPUT_NAME "Rotoist")
set(_stage_cmds)
foreach(_d ${_vcpkg_dlls})
  list(APPEND _stage_cmds COMMAND ${CMAKE_COMMAND} -E copy_if_different "${_d}" "${ROTOIST_BUNDLE_DIR}/")
endforeach()
add_custom_command(TARGET Rotoist POST_BUILD
  COMMAND ${CMAKE_COMMAND} -E make_directory "${ROTOIST_BUNDLE_DIR}"
  COMMAND ${CMAKE_COMMAND} -E copy "$<TARGET_FILE:Rotoist>" "${ROTOIST_BUNDLE_DIR}/Rotoist.ofx"
  ${_stage_cmds}
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ROTOIST_ORT_ROOT}/lib/rotoist_ort.dll" "${ROTOIST_BUNDLE_DIR}/"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ROTOIST_ORT_ROOT}/lib/onnxruntime_providers_cuda.dll" "${ROTOIST_BUNDLE_DIR}/"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ROTOIST_ORT_ROOT}/lib/onnxruntime_providers_shared.dll" "${ROTOIST_BUNDLE_DIR}/"
  # bundle licence/notice resources (M4): Contents/Resources/Licenses/
  COMMAND ${CMAKE_COMMAND} -E make_directory "${ROTOIST_BUNDLE_LICENSES}"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ROTOIST_ROOT}/LICENSE" "${ROTOIST_BUNDLE_LICENSES}/LICENSE.txt"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ROTOIST_ROOT}/NOTICE" "${ROTOIST_BUNDLE_LICENSES}/NOTICE.txt"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ROTOIST_ROOT}/THIRD_PARTY_NOTICES.md" "${ROTOIST_BUNDLE_LICENSES}/THIRD_PARTY_NOTICES.md"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ROTOIST_ROOT}/docs/LICENSES.md" "${ROTOIST_BUNDLE_LICENSES}/LICENSES.md"
  COMMAND ${CMAKE_COMMAND} -E copy_directory "${ROTOIST_ROOT}/licenses" "${ROTOIST_BUNDLE_LICENSES}"
)

# dev-only console test for the CorridorKey worker client (spawn hygiene, protocol) — not shipped
add_executable(ck_probe ck_probe.cpp ck_client.cpp)
target_include_directories(ck_probe PRIVATE "${ROTOIST_OFX_INCLUDE}")
target_compile_definitions(ck_probe PRIVATE _CRT_SECURE_NO_WARNINGS UNICODE _UNICODE NOMINMAX)
if(MSVC)
  target_compile_options(ck_probe PRIVATE /W3 /O2 /EHsc /utf-8)
endif()
set_target_properties(ck_probe PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${ROTOIST_ROOT}/build/core/bin")

# =================================================================================================
# M0 probe plugins (development only, NOT shipped)
# =================================================================================================
set(PROBE_BUNDLE "${ROTOIST_ROOT}/dist/ofx_probe/RotoistProbe.ofx.bundle/Contents/Win64")
add_library(RotoistProbe MODULE probe/rotoist_probe.cpp)
target_include_directories(RotoistProbe PRIVATE "${ROTOIST_OFX_INCLUDE}" "${ROTOIST_ORT_ROOT}/include")
target_compile_definitions(RotoistProbe PRIVATE _CRT_SECURE_NO_WARNINGS UNICODE _UNICODE NOMINMAX)
target_link_libraries(RotoistProbe PRIVATE "${ROTOIST_ORT_ROOT}/lib/rotoist_ort.lib" delayimp)
if(MSVC)
  target_compile_options(RotoistProbe PRIVATE /W3 /O2 /EHsc /utf-8)
  target_link_options(RotoistProbe PRIVATE "/DELAYLOAD:rotoist_ort.dll")
endif()
set_target_properties(RotoistProbe PROPERTIES PREFIX "" SUFFIX ".ofx")
add_custom_command(TARGET RotoistProbe POST_BUILD
  COMMAND ${CMAKE_COMMAND} -E make_directory "${PROBE_BUNDLE}"
  COMMAND ${CMAKE_COMMAND} -E copy "$<TARGET_FILE:RotoistProbe>" "${PROBE_BUNDLE}/RotoistProbe.ofx"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ROTOIST_ORT_ROOT}/lib/rotoist_ort.dll" "${PROBE_BUNDLE}/"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ROTOIST_ORT_ROOT}/lib/onnxruntime_providers_cuda.dll" "${PROBE_BUNDLE}/"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ROTOIST_ORT_ROOT}/lib/onnxruntime_providers_shared.dll" "${PROBE_BUNDLE}/"
)

set(MIN_BUNDLE_DIR "${ROTOIST_ROOT}/dist/ofx_min/RotoistProbe.ofx.bundle/Contents/Win64")
add_library(RotoistProbeMin MODULE probe/rotoist_probe.cpp)
target_include_directories(RotoistProbeMin PRIVATE "${ROTOIST_OFX_INCLUDE}")
target_compile_definitions(RotoistProbeMin PRIVATE _CRT_SECURE_NO_WARNINGS UNICODE _UNICODE NOMINMAX ROTOIST_NO_ORT)
if(MSVC)
  target_compile_options(RotoistProbeMin PRIVATE /W3 /O2 /EHsc /utf-8)
endif()
set_target_properties(RotoistProbeMin PROPERTIES PREFIX "" SUFFIX ".ofx")
add_custom_command(TARGET RotoistProbeMin POST_BUILD
  COMMAND ${CMAKE_COMMAND} -E make_directory "${MIN_BUNDLE_DIR}"
  COMMAND ${CMAKE_COMMAND} -E copy "$<TARGET_FILE:RotoistProbeMin>" "${MIN_BUNDLE_DIR}/RotoistProbe.ofx"
)
