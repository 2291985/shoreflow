#pragma once

#include "flow/types.hpp"

namespace flow {

struct FlowField {
    int rows = 0;
    int columns = 0;
    double spacing_m = 0;
    // Row-major. Increasing row/column means increasing world Y/X respectively.
    std::vector<std::optional<Point>> velocities;
};

// The history contains preceding, independently accepted fields on the same grid.
// Supplying no published speed withdraws the hydraulic classification.
FlowRegimeResult analyze_flow_regime(const FlowField& field, const std::vector<FlowField>& history = {},
                                    std::optional<double> water_depth_m = std::nullopt,
                                    std::optional<double> speed_m_s = std::nullopt);

// epsilon_m_s is the 0.1 px/reference step offset converted to m/s.
std::vector<bool> normalized_median_outliers(const FlowField& field, double epsilon_m_s);

FlowField flow_field_from_result(const PairResult& result);

}  // namespace flow
