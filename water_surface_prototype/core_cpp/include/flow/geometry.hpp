#pragma once

#include "flow/types.hpp"

namespace flow {

struct Homography {
    std::array<double, 9> coefficients{};

    std::optional<Point> project(Point image_px) const;
    std::optional<double> distance(Point first_px, Point second_px) const;
};

struct CalibrationResult {
    Reason reason;
    std::optional<Homography> image_to_world;
};

CalibrationResult calibrate(const Calibration& calibration, int width, int height);

}  // namespace flow
