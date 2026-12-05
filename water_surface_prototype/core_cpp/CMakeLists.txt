cmake_minimum_required(VERSION 3.20)
project(water_flow_core LANGUAGES CXX)

option(FLOW_USE_OPENCV "Use OpenCV for contiguous image NCC" ON)
option(FLOW_BUILD_REPLAY "Build the desktop JSON replay program" OFF)

add_library(water_flow_core STATIC
    src/geometry.cpp src/timing.cpp src/ncc.cpp src/aggregate.cpp src/engine.cpp
    src/ortho.cpp src/ptv.cpp src/flow_regime.cpp)
target_include_directories(water_flow_core PUBLIC include)
target_compile_features(water_flow_core PUBLIC cxx_std_17)
set_target_properties(water_flow_core PROPERTIES POSITION_INDEPENDENT_CODE ON)
if(MSVC)
    target_compile_options(water_flow_core PRIVATE /fp:strict)
else()
    target_compile_options(water_flow_core PRIVATE -ffp-contract=off)
endif()

if(FLOW_USE_OPENCV)
    find_package(OpenCV 5.1.0 EXACT REQUIRED COMPONENTS core imgproc)
    target_compile_definitions(water_flow_core PRIVATE FLOW_OPENCV)
    target_link_libraries(water_flow_core PRIVATE ${OpenCV_LIBS})
endif()

if(FLOW_BUILD_REPLAY)
    find_path(FLOW_JSON_INCLUDE_DIR nlohmann/json.hpp REQUIRED)
    add_subdirectory("${CMAKE_CURRENT_SOURCE_DIR}/../desktop_eval/replay_cli" replay_cli)
    add_executable(flow_ortho_replay src/ortho_replay.cpp)
    target_include_directories(flow_ortho_replay PRIVATE "${FLOW_JSON_INCLUDE_DIR}")
    target_link_libraries(flow_ortho_replay PRIVATE water_flow_core)
    target_compile_definitions(flow_ortho_replay PRIVATE
        FLOW_BUILD_ID="${CMAKE_CXX_COMPILER_ID}-${CMAKE_CXX_COMPILER_VERSION}-opencv-${FLOW_USE_OPENCV}")
endif()

include(CTest)
if(BUILD_TESTING)
    foreach(module geometry timing ncc ortho flow_regime ptv)
        add_executable(${module}_test tests/${module}_test.cpp)
        target_link_libraries(${module}_test PRIVATE water_flow_core)
        add_test(NAME ${module} COMMAND ${module}_test)
    endforeach()
endif()
