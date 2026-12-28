add_executable(rotoist_cli main.cpp)
target_link_libraries(rotoist_cli PRIVATE rotoist_core)
set_target_properties(rotoist_cli PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")
if(MSVC)
  target_compile_options(rotoist_cli PRIVATE /W3 /O2 /EHsc /utf-8)
endif()
# stage runtime DLLs next to the exe (OIIO + deps from vcpkg, our renamed ORT core + providers)
add_custom_command(TARGET rotoist_cli POST_BUILD
  COMMAND ${CMAKE_COMMAND} -E copy_directory "${ROTOIST_VCPKG}/bin" "$<TARGET_FILE_DIR:rotoist_cli>"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ROTOIST_ORT_ROOT}/lib/rotoist_ort.dll" "$<TARGET_FILE_DIR:rotoist_cli>/"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ROTOIST_ORT_ROOT}/lib/onnxruntime_providers_cuda.dll" "$<TARGET_FILE_DIR:rotoist_cli>/"
  COMMAND ${CMAKE_COMMAND} -E copy_if_different "${ROTOIST_ORT_ROOT}/lib/onnxruntime_providers_shared.dll" "$<TARGET_FILE_DIR:rotoist_cli>/"
)
