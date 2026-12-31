find_package(OpenImageIO CONFIG REQUIRED)

add_library(rotoist_core STATIC
    oiio_io.cpp
    ort_env.cpp
    sam31.cpp
    trimap.cpp
    vitmatte.cpp
    post.cpp
    tokenizer.cpp
    sam3_text.cpp
    birefnet.cpp
    ocio.cpp
    chroma.cpp
    ck_patch.cpp
)
target_include_directories(rotoist_core PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}" "${ROTOIST_ORT_ROOT}/include")
target_compile_definitions(rotoist_core PRIVATE NOMINMAX _CRT_SECURE_NO_WARNINGS UNICODE _UNICODE)
target_link_libraries(rotoist_core PUBLIC OpenImageIO::OpenImageIO "${ROTOIST_ORT_ROOT}/lib/rotoist_ort.lib")
if(MSVC)
  target_compile_options(rotoist_core PRIVATE /W3 /O2 /EHsc /utf-8 /bigobj)
endif()
