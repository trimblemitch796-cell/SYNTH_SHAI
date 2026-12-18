# Host build of the phone's generation path for model replays (not built by the app or CI).
# Same pinned llama.cpp as app/src/main/cpp/CMakeLists.txt (URL and SHA-256 must match; a Python test checks).
# Offline: pass -DFETCHCONTENT_SOURCE_DIR_LLAMA_SRC=<an already-extracted copy of that tarball>.
cmake_minimum_required(VERSION 3.22.1)
project(shai_host_chat_runner LANGUAGES C CXX)
include(FetchContent)
set(BUILD_SHARED_LIBS OFF CACHE BOOL "")
set(GGML_NATIVE OFF CACHE BOOL "")
set(GGML_OPENMP OFF CACHE BOOL "")
set(LLAMA_BUILD_COMMON OFF CACHE BOOL "")
set(LLAMA_CURL OFF CACHE BOOL "")
FetchContent_Declare(llama_src
    URL https://codeload.github.com/ggml-org/llama.cpp/tar.gz/74d4f5b041ad837153b0e90fc864b8290e01d8d5
    URL_HASH SHA256=8dd9fcc7c17f972673960ffdcc7521f52de5a9ec594aa6acebd9dfd8c17c0a5c)
FetchContent_MakeAvailable(llama_src)
add_executable(host_chat_runner host_chat_runner.cpp)
target_compile_features(host_chat_runner PRIVATE cxx_std_17)
target_link_libraries(host_chat_runner PRIVATE llama)
