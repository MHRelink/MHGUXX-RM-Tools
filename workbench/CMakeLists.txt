cmake_minimum_required(VERSION 3.20)
project(rmworkbench LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

set(RM_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/..")

option(RM_USE_SYSTEM_SDL3 "Use an installed SDL3 (CMake package) instead of FetchContent" OFF)

if(RM_USE_SYSTEM_SDL3)
    find_package(SDL3 CONFIG REQUIRED)
    set(RM_SDL3_TARGET SDL3::SDL3)
else()
    include(FetchContent)
    set(SDL_SHARED OFF CACHE BOOL "" FORCE)
    set(SDL_STATIC ON CACHE BOOL "" FORCE)
    set(SDL_TEST_LIBRARY OFF CACHE BOOL "" FORCE)
    set(SDL_TESTS OFF CACHE BOOL "" FORCE)
    set(SDL_EXAMPLES OFF CACHE BOOL "" FORCE)
    FetchContent_Declare(
        SDL3
        URL https://github.com/libsdl-org/SDL/releases/download/release-3.4.18/SDL3-3.4.18.tar.gz
        URL_HASH SHA256=9c75cf16330322c217dedd2e0609f1124f1b54b8633e763467b4684d0f4334a3
        DOWNLOAD_EXTRACT_TIMESTAMP TRUE
    )
    FetchContent_MakeAvailable(SDL3)
    set(RM_SDL3_TARGET SDL3::SDL3-static)
endif()

add_executable(rmworkbench
    src/main.cpp
    src/locale_panel.cpp
    src/deps_panel.cpp
    src/create_panel.cpp
    src/model_panel.cpp
    src/ml_ai_panel.cpp
    src/install.cpp
    src/rmtool_bridge.cpp
    ${RM_ROOT}/third_party/imgui/imgui.cpp
    ${RM_ROOT}/third_party/imgui/imgui_draw.cpp
    ${RM_ROOT}/third_party/imgui/imgui_tables.cpp
    ${RM_ROOT}/third_party/imgui/imgui_widgets.cpp
    ${RM_ROOT}/third_party/imgui/backends/imgui_impl_sdl3.cpp
    ${RM_ROOT}/third_party/imgui/backends/imgui_impl_sdlrenderer3.cpp
    ${RM_ROOT}/third_party/imgui/misc/cpp/imgui_stdlib.cpp
)

target_include_directories(rmworkbench PRIVATE
    src
    ${RM_ROOT}/third_party/imgui
    ${RM_ROOT}/third_party/imgui/backends
    ${RM_ROOT}/third_party/imgui/misc/cpp
    ${RM_ROOT}/third_party
)

target_compile_definitions(rmworkbench PRIVATE
    RMTOOL_SOURCE_DIR="${RM_ROOT}"
)

if(MSVC)
    target_compile_definitions(rmworkbench PRIVATE _CRT_SECURE_NO_WARNINGS)
    target_compile_options(rmworkbench PRIVATE /utf-8)
endif()

target_link_libraries(rmworkbench PRIVATE ${RM_SDL3_TARGET})

if(WIN32)
    target_compile_definitions(rmworkbench PRIVATE NOMINMAX)
    # SDL3 static on Windows needs the usual system libs (handled by the SDL3 CMake
    # target); keep the console subsystem so --self-test prints to stdout.
    target_link_libraries(rmworkbench PRIVATE winmm imm32 setupapi version shell32)
endif()
