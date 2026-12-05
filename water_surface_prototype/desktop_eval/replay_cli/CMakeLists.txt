find_path(FLOW_JSON_INCLUDE_DIR nlohmann/json.hpp REQUIRED)
add_executable(flow_replay main.cpp)
target_include_directories(flow_replay PRIVATE "${FLOW_JSON_INCLUDE_DIR}")
target_link_libraries(flow_replay PRIVATE water_flow_core)
target_compile_definitions(flow_replay PRIVATE
    FLOW_BUILD_ID="${CMAKE_CXX_COMPILER_ID}-${CMAKE_CXX_COMPILER_VERSION}-opencv-${FLOW_USE_OPENCV}")
